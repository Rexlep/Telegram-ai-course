"""Google Gen AI SDK adapter for Gemini text generation."""

import logging
from typing import Any, Callable, NoReturn, Sequence

from google import genai
from google.genai import errors, types


logger = logging.getLogger(__name__)
REQUEST_TIMEOUT_MS = 45_000
MAX_OUTPUT_TOKENS = 4096


class GeminiClientError(Exception):
    """Base class for sanitized Gemini integration errors."""


class GeminiNotConfiguredError(GeminiClientError):
    """Raised when no Gemini API key is configured."""


class GeminiAuthenticationError(GeminiClientError):
    """Raised when Gemini rejects the configured API key."""


class GeminiRateLimitError(GeminiClientError):
    """Raised when Gemini rate or quota limits are reached."""


class GeminiTimeoutError(GeminiClientError):
    """Raised when a Gemini request times out."""


class GeminiNetworkError(GeminiClientError):
    """Raised when a request cannot reach the Gemini service."""


class GeminiServiceError(GeminiClientError):
    """Raised for other Gemini API or SDK failures."""


class GeminiClient:
    """Small adapter that isolates the application from the Google SDK."""

    def __init__(
        self,
        api_key: str | None,
        model: str,
        timeout_ms: int = REQUEST_TIMEOUT_MS,
    ) -> None:
        self.model = model
        self._client = (
            genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=timeout_ms),
            )
            if api_key
            else None
        )

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def close(self) -> None:
        """Release the SDK's HTTP resources when the bot shuts down."""
        if self._client is not None:
            self._client.close()

    def generate_reply(
        self,
        messages: Sequence[tuple[str, str]],
        system_instruction: str,
    ) -> str:
        """Generate a response from the full, bounded conversation history."""
        client = self._configured_client()
        if not messages:
            raise ValueError("At least one conversation message is required.")

        contents = [
            types.Content(
                role=role,
                parts=[types.Part.from_text(text=text)],
            )
            for role, text in messages
        ]
        response = self._request(
            lambda: client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                ),
            )
        )

        return response.text or ""

    def start_agent_interaction(
        self,
        input_steps: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        system_instruction: str,
    ) -> Any:
        """Start a Gemini Interactions turn with real function declarations."""
        client = self._configured_client()
        return self._request(
            lambda: client.interactions.create(
                model=self.model,
                input=input_steps,
                tools=tools,
                system_instruction=system_instruction,
                store=True,
            )
        )

    def continue_agent_interaction(
        self,
        interaction_id: str,
        function_results: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        system_instruction: str,
    ) -> Any:
        """Send executed function results back to the same Gemini interaction."""
        client = self._configured_client()
        return self._request(
            lambda: client.interactions.create(
                model=self.model,
                previous_interaction_id=interaction_id,
                input=function_results,
                tools=tools,
                system_instruction=system_instruction,
                store=True,
            )
        )

    def _configured_client(self) -> Any:
        if self._client is None:
            raise GeminiNotConfiguredError("Gemini API key is not configured.")
        return self._client

    @classmethod
    def _request(cls, request: Callable[[], Any]) -> Any:
        try:
            return request()
        except errors.APIError as error:
            cls._raise_api_error(error)
        except Exception as error:
            cls._raise_transport_error(error)

    @staticmethod
    def _raise_api_error(error: errors.APIError) -> NoReturn:
        code = getattr(error, "code", None)
        message = str(getattr(error, "message", "")).casefold()
        if code in (401, 403) or "api key not valid" in message:
            raise GeminiAuthenticationError(
                "Gemini rejected the configured API key."
            ) from None
        if code == 429:
            raise GeminiRateLimitError("Gemini rate or quota limit reached.") from None
        raise GeminiServiceError("Gemini API request failed.") from None

    @staticmethod
    def _raise_transport_error(error: Exception) -> NoReturn:
        error_name = type(error).__name__.casefold()
        if "timeout" in error_name:
            raise GeminiTimeoutError("Gemini request timed out.") from None
        if any(part in error_name for part in ("connect", "network", "transport")):
            raise GeminiNetworkError("Could not connect to Gemini.") from None
        logger.warning("Gemini SDK request failed (%s).", type(error).__name__)
        raise GeminiServiceError("Gemini request failed.") from None
