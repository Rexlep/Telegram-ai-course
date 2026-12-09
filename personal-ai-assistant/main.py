"""Application entry point."""

import logging

from bot.application import create_application
from config.settings import get_settings
from core.logging_config import configure_logging


logger = logging.getLogger(__name__)


def main() -> None:
    """Load configuration and run the bot using Telegram polling."""
    configure_logging()

    try:
        settings = get_settings()
    except ValueError as error:
        logger.error("%s", error)
        raise SystemExit(1) from error

    application = create_application(
        settings.telegram_bot_token,
        gemini_api_key=settings.gemini_api_key,
        gemini_model=settings.gemini_model,
        conversation_history_limit=settings.conversation_history_limit,
        max_agent_iterations=settings.max_agent_iterations,
        default_timezone=settings.default_timezone,
        default_currency=settings.default_currency,
    )
    logger.info("ربات در حال اجرا است. برای توقف Ctrl+C را بزنید.")

    try:
        application.run_polling()
    except KeyboardInterrupt:
        logger.info("ربات متوقف شد.")
    except Exception:
        logger.exception("اجرای ربات با خطا متوقف شد.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
