"""Build and configure the Telegram application."""

import asyncio
import logging

from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from agent.agent import Agent
from bot.handlers.ai_chat import get_ai_handlers
from bot.handlers.files import get_file_handlers
from bot.handlers.finance import get_finance_handlers
from bot.handlers.memory import get_memory_handlers
from bot.handlers.menu import get_menu_handlers
from bot.handlers.notes import get_note_handlers
from bot.handlers.reminders import get_reminder_handlers
from bot.handlers.reports import get_report_handlers
from bot.handlers.settings import get_settings_handlers
from bot.handlers.start import start
from bot.handlers.tasks import get_task_handlers
from bot.jobs import start_scheduler
from config.settings import (
    DEFAULT_CONVERSATION_HISTORY_LIMIT,
    DEFAULT_CURRENCY,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_MAX_AGENT_ITERATIONS,
    DEFAULT_TIMEZONE,
)
from database.connection import initialize_database
from database.conversation_repository import ConversationRepository
from database.file_repository import FileRepository
from database.memory_repository import MemoryRepository
from database.note_repository import NoteRepository
from database.reminder_repository import ReminderRepository
from database.report_repository import ReportDispatchRepository
from database.settings_repository import SettingsRepository
from database.task_repository import TaskRepository
from database.transaction_repository import TransactionRepository
from integrations.gemini_client import GeminiClient
from services.ai_service import AIService
from services.file_service import FileService
from services.finance_service import FinanceService
from services.memory_extractor import MemoryExtractor
from services.memory_retriever import MemoryRetriever
from services.memory_service import MemoryService
from services.note_service import NoteService
from services.reminder_service import ReminderService
from services.report_service import ReportService
from services.scheduler_service import SchedulerService
from services.settings_service import SettingsService
from services.task_service import TaskService


logger = logging.getLogger(__name__)


async def close_ai_client(application: Application) -> None:
    """Close the Gemini SDK's synchronous HTTP client during shutdown."""
    service: AIService = application.bot_data["ai_service"]
    await asyncio.to_thread(service.close)


async def handle_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log errors raised while processing Telegram updates."""
    del update
    error = context.error
    if error is not None:
        logger.error(
            "Unhandled error while processing a Telegram update.",
            exc_info=(type(error), error, error.__traceback__),
        )


def create_application(
    token: str,
    gemini_api_key: str | None = None,
    gemini_model: str = DEFAULT_GEMINI_MODEL,
    conversation_history_limit: int = DEFAULT_CONVERSATION_HISTORY_LIMIT,
    max_agent_iterations: int = DEFAULT_MAX_AGENT_ITERATIONS,
    default_timezone: str = DEFAULT_TIMEZONE,
    default_currency: str = DEFAULT_CURRENCY,
) -> Application:
    """Create the bot application and register its handlers."""
    initialize_database()
    application = (
        Application.builder()
        .token(token)
        .post_init(start_scheduler)
        .post_shutdown(close_ai_client)
        .build()
    )
    gemini_client = GeminiClient(gemini_api_key, gemini_model)
    memory_repository = MemoryRepository()
    memory_retriever = MemoryRetriever(memory_repository)
    conversation_repository = ConversationRepository()
    application.bot_data["ai_service"] = AIService(
        gemini_client,
        conversation_repository,
        memory_retriever,
        conversation_history_limit,
    )
    memory_service = MemoryService(
        memory_repository,
        MemoryExtractor(gemini_client),
        memory_retriever,
    )
    application.bot_data["memory_service"] = memory_service
    settings_repository = SettingsRepository()
    settings_service = SettingsService(
        settings_repository,
        default_timezone,
        default_currency,
    )
    reminder_repository = ReminderRepository()
    reminder_service = ReminderService(reminder_repository, settings_service)
    note_repository = NoteRepository()
    note_service = NoteService(note_repository)
    file_repository = FileRepository()
    file_service = FileService(file_repository)
    transaction_repository = TransactionRepository()
    finance_service = FinanceService(transaction_repository, settings_service)
    report_service = ReportService(
        settings_service,
        TaskRepository(),
        reminder_repository,
        note_repository,
        transaction_repository,
        file_repository,
    )
    report_repository = ReportDispatchRepository()
    application.bot_data.update(
        {
            "settings_service": settings_service,
            "reminder_service": reminder_service,
            "note_service": note_service,
            "file_service": file_service,
            "finance_service": finance_service,
            "report_service": report_service,
            "scheduler_service": SchedulerService(
                reminder_repository,
                reminder_service,
                settings_repository,
                report_repository,
                report_service,
            ),
        }
    )
    application.bot_data["agent"] = Agent(
        gemini_client,
        conversation_repository,
        memory_retriever,
        TaskService(TaskRepository()),
        memory_service,
        conversation_history_limit,
        max_agent_iterations,
        reminder_service=reminder_service,
        report_service=report_service,
        note_service=note_service,
        file_service=file_service,
        finance_service=finance_service,
        settings_service=settings_service,
    )

    application.add_handler(CommandHandler("start", start))
    for handler in get_task_handlers():
        application.add_handler(handler)
    for handler in get_file_handlers():
        application.add_handler(handler)
    for handler in get_ai_handlers():
        application.add_handler(handler)
    for handler in get_memory_handlers():
        application.add_handler(handler)
    for handler in (
        get_menu_handlers()
        + get_reminder_handlers()
        + get_report_handlers()
        + get_note_handlers()
        + get_finance_handlers()
        + get_settings_handlers()
    ):
        application.add_handler(handler)
    application.add_error_handler(handle_error)

    return application
