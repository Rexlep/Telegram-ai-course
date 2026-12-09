"""Conservative, schema-validated extraction of user memories with Gemini."""

import asyncio
from dataclasses import dataclass
import json
import logging
import re

from integrations.gemini_client import GeminiClient


logger = logging.getLogger(__name__)
MEMORY_CATEGORIES = {
    "personal",
    "interests",
    "skills",
    "work",
    "education",
    "goals",
    "preferences",
    "projects",
    "notes",
}
CONFIDENCE_THRESHOLD = 0.85
MAX_EXTRACTED_MEMORIES = 8
MEMORY_INSTRUCTIONS = (
    "Extract only stable facts about the user that are explicitly stated in the "
    "user message, not guesses, advice requests, or facts about other people. "
    "Skip passwords, secrets, API keys, tokens, bank/card/account details, "
    "government identifiers, email addresses, and phone numbers. If no safe, "
    "explicit fact exists, return {\"memories\": []}. Return only valid JSON with "
    "this exact shape: {\"memories\": [{\"category\": \"skills\", "
    "\"key\": \"programming_language\", \"value\": \"Python\", "
    "\"evidence\": \"an exact quote from the user message\", "
    "\"confidence\": 0.95}]}. Categories must be one of personal, interests, "
    "skills, work, education, goals, preferences, projects, notes. Keys must be "
    "lowercase English snake_case. Evidence must be copied verbatim from the "
    "message. Confidence is a number from 0 to 1; do not include uncertain items."
)
_MEMORY_CUE = re.compile(
    r"(?i)(?:\bI(?:'m| am| work| like| love| prefer| study| want| aim| enjoy| have)\b"
    r"|(?:علاقه دارم|دوست دارم|ترجیح می‌دهم|هدف(?:م| من)|کار می‌کنم|"
    r"مشغول به کار هستم|تحصیل می‌کنم|دانشجو هستم|برنامه‌نویس|مهارت|"
    r"یادم باشد|به خاطر بسپار|نام من|اسم من|من اهل|من در))"
)
_SENSITIVE_TERMS = re.compile(
    r"(?i)(?:password|passcode|secret|api[\s_-]?key|access[\s_-]?token|"
    r"bearer\s+\S+|رمز\s*عبور|گذرواژه|کلید\s*(?:محرمانه|API)|"
    r"شماره\s*(?:کارت|حساب)|اطلاعات\s*بانکی|کد\s*ملی|"
    r"شماره\s*تلفن|ایمیل|home\s*address|آدرس\s*منزل|نشانی\s*منزل|"
    r"medical|diagnosis|بیماری|تشخیص\s*پزشکی|تاریخ\s*تولد|date\s*of\s*birth)"
)
_SECRET_TOKEN = re.compile(r"(?i)(?:AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{20,})")
_LONG_NUMBER = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_EMAIL = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s()-]{8,}\d(?!\w)")
_KEY_FORMAT = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


@dataclass(frozen=True)
class MemoryCandidate:
    category: str
    key: str
    value: str
    evidence: str
    confidence: float


class MemoryExtractor:
    """Request JSON candidates from Gemini and reject unsafe/unverifiable facts."""

    def __init__(self, client: GeminiClient) -> None:
        self.client = client

    @staticmethod
    def should_extract(message: str) -> bool:
        """Avoid a second Gemini call for messages unlikely to disclose a fact."""
        return bool(_MEMORY_CUE.search(message))

    @staticmethod
    def is_sensitive(text: str) -> bool:
        return bool(
            _SENSITIVE_TERMS.search(text)
            or _SECRET_TOKEN.search(text)
            or _LONG_NUMBER.search(text)
            or _EMAIL.search(text)
            or _PHONE.search(text)
        )

    async def extract(self, message: str) -> list[MemoryCandidate]:
        """Extract only high-confidence facts with exact evidence in the message."""
        if self.is_sensitive(message):
            return []
        response = await asyncio.to_thread(
            self.client.generate_reply,
            [("user", message)],
            MEMORY_INSTRUCTIONS,
        )
        return self.parse_response(response, message)

    @classmethod
    def parse_response(
        cls, response: str, original_message: str
    ) -> list[MemoryCandidate]:
        cleaned = response.strip()
        if cleaned.startswith("```") and cleaned.endswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I)
        try:
            data = json.loads(cleaned)
        except (json.JSONDecodeError, TypeError):
            logger.warning("Ignoring a malformed Gemini memory extraction response.")
            return []
        if not isinstance(data, dict) or not isinstance(data.get("memories"), list):
            logger.warning("Ignoring a memory extraction response with an invalid schema.")
            return []

        candidates: list[MemoryCandidate] = []
        normalized_message = original_message.casefold()
        for item in data["memories"][:MAX_EXTRACTED_MEMORIES]:
            if not isinstance(item, dict):
                continue
            category = item.get("category")
            key = item.get("key")
            value = item.get("value")
            evidence = item.get("evidence")
            confidence = item.get("confidence")
            if (
                not isinstance(category, str)
                or not isinstance(key, str)
                or not isinstance(value, str)
                or not isinstance(evidence, str)
                or isinstance(confidence, bool)
                or not isinstance(confidence, (int, float))
            ):
                continue
            category = category.strip().casefold()
            key = key.strip().casefold()
            value = value.strip()
            evidence = evidence.strip()
            if (
                category not in MEMORY_CATEGORIES
                or not _KEY_FORMAT.fullmatch(key)
                or not value
                or len(value) > 500
                or not evidence
                or evidence.casefold() not in normalized_message
                or not CONFIDENCE_THRESHOLD <= confidence <= 1
                or cls.is_sensitive(f"{original_message}\n{key}\n{value}")
            ):
                continue
            candidates.append(
                MemoryCandidate(
                    category=category,
                    key=key,
                    value=value,
                    evidence=evidence,
                    confidence=float(confidence),
                )
            )
        return candidates
