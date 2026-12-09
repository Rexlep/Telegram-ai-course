"""Centralized application settings."""

from dataclasses import dataclass
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_CONVERSATION_HISTORY_LIMIT = 12
DEFAULT_MAX_AGENT_ITERATIONS = 5
DEFAULT_TIMEZONE = "Asia/Tehran"
DEFAULT_CURRENCY = "IRR"


@dataclass(frozen=True)
class Settings:
    """Settings required to run the Telegram bot."""

    telegram_bot_token: str
    gemini_api_key: str | None = None
    gemini_model: str = DEFAULT_GEMINI_MODEL
    conversation_history_limit: int = DEFAULT_CONVERSATION_HISTORY_LIMIT
    max_agent_iterations: int = DEFAULT_MAX_AGENT_ITERATIONS
    default_timezone: str = DEFAULT_TIMEZONE
    default_currency: str = DEFAULT_CURRENCY


def get_settings() -> Settings:
    """Load settings from the project's .env file and validate them."""
    load_dotenv(PROJECT_ROOT / ".env")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise ValueError(
            "توکن ربات تنظیم نشده است. فایل .env را در پوشه پروژه بسازید "
            "و مقدار TELEGRAM_BOT_TOKEN را در آن وارد کنید."
        )

    api_key = os.getenv("GEMINI_API_KEY", "").strip() or None
    model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
    if not model:
        model = DEFAULT_GEMINI_MODEL
    raw_history_limit = os.getenv(
        "CONVERSATION_HISTORY_LIMIT",
        str(DEFAULT_CONVERSATION_HISTORY_LIMIT),
    ).strip()
    try:
        history_limit = int(raw_history_limit)
    except ValueError as error:
        raise ValueError(
            "CONVERSATION_HISTORY_LIMIT باید یک عدد زوج بین ۲ تا ۱۰۰ باشد."
        ) from error
    if history_limit < 2 or history_limit > 100 or history_limit % 2:
        raise ValueError(
            "CONVERSATION_HISTORY_LIMIT باید یک عدد زوج بین ۲ تا ۱۰۰ باشد."
        )

    raw_iterations = os.getenv(
        "MAX_AGENT_ITERATIONS", str(DEFAULT_MAX_AGENT_ITERATIONS)
    ).strip()
    try:
        max_iterations = int(raw_iterations)
    except ValueError as error:
        raise ValueError("MAX_AGENT_ITERATIONS باید عددی بین ۱ تا ۱۰ باشد.") from error
    if not 1 <= max_iterations <= 10:
        raise ValueError("MAX_AGENT_ITERATIONS باید عددی بین ۱ تا ۱۰ باشد.")

    default_timezone = os.getenv("DEFAULT_TIMEZONE", DEFAULT_TIMEZONE).strip()
    try:
        ZoneInfo(default_timezone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("DEFAULT_TIMEZONE باید یک منطقه زمانی معتبر باشد.") from error
    default_currency = os.getenv("DEFAULT_CURRENCY", DEFAULT_CURRENCY).strip().upper()
    if len(default_currency) != 3 or not default_currency.isalpha():
        raise ValueError("DEFAULT_CURRENCY باید کد سه‌حرفی ارز باشد.")

    return Settings(
        telegram_bot_token=token,
        gemini_api_key=api_key,
        gemini_model=model,
        conversation_history_limit=history_limit,
        max_agent_iterations=max_iterations,
        default_timezone=default_timezone,
        default_currency=default_currency,
    )
