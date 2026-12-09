"""User-scoped orchestration for Gemini, persistent context, and local tools."""

import asyncio
from datetime import datetime
import logging
import sqlite3
from dataclasses import replace
from uuid import uuid4
from zoneinfo import ZoneInfo

from agent.agent_loop import AgentLoop
from agent.schemas import AgentConfirmation, AgentResult
from agent.tool_executor import ToolExecutor
from agent.tool_registry import ToolRegistry
from database.conversation_repository import ConversationRepository
from integrations.gemini_client import GeminiClient, GeminiNotConfiguredError
from services.ai_service import (
    AIInputTooLongError,
    EmptyAIResponseError,
    MAX_USER_MESSAGE_LENGTH,
    build_system_instruction,
)
from services.memory_extractor import MemoryExtractor
from services.memory_retriever import MemoryRetriever
from services.memory_service import MemoryService
from services.finance_service import FinanceService
from services.file_service import FileService
from services.note_service import NoteService
from services.reminder_service import ReminderService
from services.report_service import ReportService
from services.settings_service import SettingsService
from services.task_service import TaskService
from tools.file_tools import create_file_tools
from tools.finance_tools import create_finance_tools
from tools.memory_tools import create_memory_tools
from tools.note_tools import create_note_tools
from tools.reminder_tools import create_reminder_tools
from tools.report_tools import create_report_tools
from tools.settings_tools import create_settings_tools
from tools.task_tools import create_task_tools


AGENT_INSTRUCTIONS = (
    "برای پاسخ عمومی که به داده یا تغییری نیاز ندارد، مستقیم پاسخ بده. "
    "برای درخواست‌های مربوط به وظایف، یادآورها، گزارش‌ها، یادداشت‌ها، فایل‌ها، "
    "دخل‌وخرج یا تنظیمات از ابزار مناسب استفاده کن و "
    "نتیجه واقعی ابزار را مبنای پاسخ قرار بده. فقط برای ذخیره یا ویرایش حافظه "
    "وقتی کاربر صریحاً درخواست کرده اقدام کن. هیچ‌گاه شناسه user_id را درخواست "
    "یا از متن مدل تولید نکن؛ هویت کاربر توسط برنامه اعمال می‌شود. ابزار حذف "
    "پیش از اجرا در تلگرام تأیید می‌خواهد؛ تا دریافت نتیجه، حذف را انجام‌شده "
    "اعلام نکن. برای یادآور، تاریخ/ساعت مبهم را حدس نزن و سؤال تکمیلی بپرس؛ "
    "تکرار فقط none، daily، weekly یا monthly است. مبلغ و جمع‌های مالی را فقط "
    "از ابزار و محاسبات واقعی گزارش کن. اگر برای پارامتر لازم مطمئن نیستی، "
    "از کاربر سؤال کن. "
    "از ابزار، فایل، SQL، سیستم‌عامل یا سرویس دیگری استفاده نکن."
)
logger = logging.getLogger(__name__)


class Agent:
    """Build model context, run bounded tool calling, and persist final turns."""

    def __init__(
        self,
        client: GeminiClient,
        conversations: ConversationRepository,
        memory_retriever: MemoryRetriever,
        task_service: TaskService,
        memory_service: MemoryService,
        max_history_messages: int = 12,
        max_iterations: int = 5,
        reminder_service: ReminderService | None = None,
        report_service: ReportService | None = None,
        note_service: NoteService | None = None,
        file_service: FileService | None = None,
        finance_service: FinanceService | None = None,
        settings_service: SettingsService | None = None,
    ) -> None:
        if (
            isinstance(max_history_messages, bool)
            or not 2 <= max_history_messages <= 100
            or max_history_messages % 2
        ):
            raise ValueError("History limit must be an even number between 2 and 100.")
        self.client = client
        self.conversations = conversations
        self.memory_retriever = memory_retriever
        self.memory_service = memory_service
        self.settings_service = settings_service
        self.max_history_messages = max_history_messages
        self._user_locks: dict[int, asyncio.Lock] = {}

        registry = ToolRegistry()
        tools = create_task_tools(task_service) + create_memory_tools(memory_service)
        if reminder_service is not None:
            tools += create_reminder_tools(reminder_service)
        if report_service is not None:
            tools += create_report_tools(report_service)
        if note_service is not None:
            tools += create_note_tools(note_service)
        if file_service is not None:
            tools += create_file_tools(file_service)
        if finance_service is not None:
            tools += create_finance_tools(finance_service)
        if settings_service is not None:
            tools += create_settings_tools(settings_service)
        for tool in tools:
            registry.register(tool)
        executor = ToolExecutor(registry)
        self.loop = AgentLoop(client, registry, executor, max_iterations)

    @property
    def is_configured(self) -> bool:
        return self.client.is_configured

    @property
    def model(self) -> str:
        return self.client.model

    def close(self) -> None:
        self.client.close()

    async def run(
        self, user_id: int, message: str, request_id: str | None = None
    ) -> AgentResult:
        self._validate_user_id(user_id)
        if not self.is_configured:
            raise GeminiNotConfiguredError("Gemini API key is not configured.")
        normalized_message = message.strip()
        if not normalized_message:
            raise EmptyAIResponseError("The user's message is empty.")
        if len(normalized_message) > MAX_USER_MESSAGE_LENGTH:
            raise AIInputTooLongError("The user's message is too long.")

        request_id = request_id or uuid4().hex
        lock = self._user_locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            history, memories = await asyncio.gather(
                asyncio.to_thread(
                    self.conversations.get_recent_messages,
                    user_id,
                    self.max_history_messages,
                ),
                asyncio.to_thread(
                    self.memory_retriever.retrieve, user_id, normalized_message
                ),
            )
            input_steps = [
                self._history_step(item.role, item.content) for item in history
            ]
            input_steps.append(self._history_step("user", normalized_message))
            settings = (
                await asyncio.to_thread(
                    self.settings_service.get_settings, user_id
                )
                if self.settings_service is not None
                else None
            )
            instruction = self._system_instruction(memories, settings)
            result = await self.loop.run(
                user_id,
                normalized_message,
                input_steps,
                instruction,
                request_id,
            )
            return await self._persist_final_turn(user_id, result)

    async def confirm(
        self,
        user_id: int,
        confirmation: AgentConfirmation,
        approved: bool,
    ) -> AgentResult:
        turn = confirmation.turn
        self._validate_user_id(user_id)
        if user_id != turn.user_id:
            raise ValueError("This confirmation does not belong to this user.")
        if not self.is_configured:
            raise GeminiNotConfiguredError("Gemini API key is not configured.")

        lock = self._user_locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            result = await self.loop.resume(
                user_id,
                confirmation,
                approved,
            )
            return await self._persist_final_turn(user_id, result)

    async def _persist_final_turn(
        self, user_id: int, result: AgentResult
    ) -> AgentResult:
        if result.text is None:
            return result
        if MemoryExtractor.is_sensitive(result.user_message) or MemoryExtractor.is_sensitive(
            result.text
        ):
            return result
        try:
            await asyncio.to_thread(
                self.conversations.add_turn,
                user_id,
                result.user_message,
                result.text,
                self.max_history_messages,
            )
        except sqlite3.Error as error:
            logger.warning(
                "Agent request=%s response history was not saved (%s).",
                result.request_id,
                type(error).__name__,
            )
            return replace(
                result,
                text=(
                    f"{result.text}\n\n"
                    "یادآوری: ذخیره تاریخچه این گفتگو انجام نشد."
                ),
            )
        return result

    @staticmethod
    def _validate_user_id(user_id: int) -> None:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("شناسه کاربر معتبر نیست.")

    @staticmethod
    def _history_step(role: str, content: str) -> dict[str, object]:
        step_type = "user_input" if role == "user" else "model_output"
        return {
            "type": step_type,
            "content": [{"type": "text", "text": content}],
        }

    @staticmethod
    def _system_instruction(memories: list, settings=None) -> str:
        timezone_name = settings.timezone if settings is not None else "Asia/Tehran"
        now_local = datetime.now(ZoneInfo(timezone_name))
        preference_context = ""
        if settings is not None:
            preference_context = (
                f"\nنام دلخواه دستیار: {settings.assistant_name}؛ "
                f"نام کاربر: {settings.user_display_name or 'ثبت نشده'}؛ "
                f"زبان پاسخ: {settings.language}؛ ارز پیش‌فرض: {settings.currency}؛ "
                f"سبک پاسخ: {settings.response_style}."
            )
        return (
            f"{build_system_instruction(memories)}\n\n"
            f"زمان محلی اکنون {now_local.isoformat(timespec='minutes')} در منطقه "
            f"{timezone_name} است؛ تاریخ نسبی را بر همین اساس تفسیر کن."
            f"{preference_context}\n{AGENT_INSTRUCTIONS}"
        )
