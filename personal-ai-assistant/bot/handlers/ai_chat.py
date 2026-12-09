"""Telegram commands and message handling for Gemini conversations."""

import logging
import sqlite3
from uuid import uuid4

from telegram import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    Update,
)
from telegram.constants import ChatAction
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from agent.agent import Agent
from agent.schemas import AgentConfirmation, AgentResult
from integrations.gemini_client import (
    GeminiAuthenticationError,
    GeminiClientError,
    GeminiNetworkError,
    GeminiNotConfiguredError,
    GeminiRateLimitError,
    GeminiServiceError,
    GeminiTimeoutError,
)
from services.ai_service import AIInputTooLongError, AIService, EmptyAIResponseError
from services.memory_service import MemoryBatchResult, MemoryConflict, MemoryService


logger = logging.getLogger(__name__)
TELEGRAM_MESSAGE_LIMIT = 4096
WAITING_MESSAGE = "در حال آماده‌سازی پاسخ..."


def split_telegram_message(
    text: str, max_length: int = TELEGRAM_MESSAGE_LIMIT
) -> list[str]:
    """Split text at whitespace when possible without exceeding Telegram limits."""
    if max_length < 1:
        raise ValueError("max_length must be positive.")
    remaining = text.strip()
    chunks: list[str] = []
    while remaining:
        if len(remaining) <= max_length:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, max_length + 1)
        if split_at <= 0:
            split_at = remaining.rfind(" ", 0, max_length + 1)
        if split_at <= 0:
            split_at = max_length
        chunk = remaining[:split_at].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[split_at:].lstrip()
    return chunks


def _service(context: ContextTypes.DEFAULT_TYPE) -> AIService:
    return context.application.bot_data["ai_service"]


def _agent(context: ContextTypes.DEFAULT_TYPE) -> Agent:
    return context.application.bot_data["agent"]


def _memory_service(context: ContextTypes.DEFAULT_TYPE) -> MemoryService:
    return context.application.bot_data["memory_service"]


def _user_id(update: Update) -> int | None:
    user = update.effective_user
    return user.id if user is not None else None


async def ai_chat_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if service.is_configured:
        text = (
            "سلام! مکالمه با دستیار هوشمند آماده است. پیام متنی‌ات را بفرست؛ "
            "برای شروع گفت‌وگوی تازه /newchat را بزن."
        )
    else:
        text = (
            "دستیار آماده است، اما کلید Gemini تنظیم نشده. مقدار "
            "GEMINI_API_KEY را در فایل .env قرار بده و ربات را دوباره اجرا کن."
        )
    await update.effective_message.reply_text(text)


async def new_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    user_id = _user_id(update)
    if user_id is None:
        await update.effective_message.reply_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    await update.effective_message.reply_text(
        "برای شروع گفت‌وگوی تازه، پاک‌شدن تاریخچه را تأیید کن. "
        "حافظه بلندمدتت باقی می‌ماند.",
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "تأیید پاک‌کردن تاریخچه",
                        callback_data="memory:history_yes",
                    ),
                    InlineKeyboardButton(
                        "انصراف", callback_data="memory:history_no"
                    ),
                ]
            ]
        ),
    )


async def ai_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    service = _service(context)
    if service.is_configured:
        text = f"وضعیت Gemini: فعال\nمدل تنظیم‌شده: {service.model}"
    else:
        text = (
            "وضعیت Gemini: غیرفعال؛ کلید API تنظیم نشده است.\n"
            "مقدار GEMINI_API_KEY را در فایل .env قرار بده."
        )
    await update.effective_message.reply_text(text)


async def _notify_memory_result(
    message: Message, context: ContextTypes.DEFAULT_TYPE, result: MemoryBatchResult
) -> None:
    if result.created:
        await message.reply_text(
            f"{len(result.created)} نکته مهم را برای گفتگوهای بعدی ذخیره کردم."
        )
    pending = context.user_data.setdefault("pending_memory_updates", {})
    for conflict in result.conflicts:
        token = uuid4().hex
        pending[token] = conflict
        await message.reply_text(
            f"مقدار تازه‌ای برای «{conflict.existing.key}» دریافت شد.\n"
            f"مقدار قبلی: {conflict.existing.value}\n"
            f"مقدار جدید: {conflict.candidate.value}\n"
            "مقدار قبلی را فقط با تأیید شما جایگزین می‌کنم.",
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            "جایگزینی با تأیید",
                            callback_data=f"memory:replace:{token}",
                        ),
                        InlineKeyboardButton(
                            "نگه‌داشتن قبلی",
                            callback_data=f"memory:ignore:{token}",
                        ),
                    ]
                ]
            ),
        )


async def _capture_explicit_memory(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    text: str,
    message: Message | None = None,
) -> None:
    memory_service = _memory_service(context)
    if not memory_service.should_extract(text):
        return
    target_message = message or update.effective_message
    if target_message is None:
        return
    try:
        result = await memory_service.extract_and_save(
            user_id, text, source="conversation"
        )
        await _notify_memory_result(target_message, context, result)
    except (GeminiClientError, sqlite3.Error) as error:
        logger.warning(
            "Automatic memory extraction failed (%s).", type(error).__name__
        )
    except Exception as error:
        logger.error(
            "Unexpected memory extraction failure (%s).", type(error).__name__
        )


def _confirmation_prompt(confirmation: AgentConfirmation) -> str:
    call = confirmation.call
    labels = {
        "delete_task": ("وظیفه", "task_id"),
        "delete_memory": ("حافظه", "memory_id"),
        "cancel_reminder": ("یادآور", "reminder_id"),
        "delete_note": ("یادداشت", "note_id"),
        "delete_file": ("فایل", "file_id"),
        "delete_transaction": ("تراکنش مالی", "transaction_id"),
    }
    label, id_key = labels.get(call.name, ("مورد", "id"))
    identifier = call.arguments.get(id_key, "?")
    verb = "لغو" if call.name == "cancel_reminder" else "حذف"
    return (
        f"دستیار درخواست {verb} {label} شماره {identifier} را دارد. "
        "برای ادامه تأیید یا انصراف را انتخاب کن."
    )


def _confirmation_keyboard(token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "تأیید حذف", callback_data=f"agent:approve:{token}"
                ),
                InlineKeyboardButton(
                    "انصراف", callback_data=f"agent:cancel:{token}"
                ),
            ]
        ]
    )


def _store_pending_turn(
    context: ContextTypes.DEFAULT_TYPE, confirmation: AgentConfirmation
) -> str:
    token = uuid4().hex
    pending = context.user_data.setdefault("pending_agent_actions", {})
    pending[token] = confirmation
    return token


async def _show_agent_result(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    result: AgentResult,
    pending_message: Message | None = None,
    callback_query: CallbackQuery | None = None,
) -> None:
    if result.confirmation is not None:
        token = _store_pending_turn(context, result.confirmation)
        text = _confirmation_prompt(result.confirmation)
        markup = _confirmation_keyboard(token)
        if pending_message is not None:
            await pending_message.edit_text(text, reply_markup=markup)
        elif callback_query is not None:
            await callback_query.edit_message_text(text, reply_markup=markup)
        return

    text = result.text or "درخواست قابل پردازشی دریافت نشد."
    chunks = split_telegram_message(text)
    if not chunks:
        chunks = ["پاسخی برای نمایش دریافت نشد."]
    if pending_message is not None:
        await pending_message.edit_text(chunks[0])
    elif callback_query is not None:
        await callback_query.edit_message_text(chunks[0])
    message = update.effective_message
    for chunk in chunks[1:]:
        if callback_query is not None and callback_query.message is not None:
            await context.bot.send_message(
                chat_id=callback_query.message.chat_id,
                text=chunk,
            )
        elif message is not None:
            await message.reply_text(chunk)


async def handle_text_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Send ordinary text to Gemini while keeping Telegram responsive."""
    message = update.effective_message
    if message is None or message.text is None:
        return
    pending = await message.reply_text(WAITING_MESSAGE)
    try:
        user_id = _user_id(update)
        if user_id is None:
            raise ValueError("Telegram user ID is unavailable.")
        await context.bot.send_chat_action(
            chat_id=message.chat_id, action=ChatAction.TYPING
        )
        result = await _agent(context).run(user_id, message.text)
        await _show_agent_result(update, context, result, pending_message=pending)
        if result.confirmation is None:
            await _capture_explicit_memory(update, context, user_id, message.text)
    except GeminiNotConfiguredError:
        await pending.edit_text(
            "کلید Gemini تنظیم نشده است. مقدار GEMINI_API_KEY را در فایل .env "
            "قرار بده و ربات را دوباره اجرا کن."
        )
    except GeminiAuthenticationError:
        await pending.edit_text(
            "کلید Gemini پذیرفته نشد. مقدار GEMINI_API_KEY را در AI Studio بررسی کن."
        )
    except GeminiRateLimitError:
        await pending.edit_text(
            "محدودیت درخواست یا سهمیه Gemini پر شده است؛ کمی بعد دوباره تلاش کن."
        )
    except GeminiTimeoutError:
        await pending.edit_text("پاسخ Gemini بیش از حد طول کشید؛ دوباره تلاش کن.")
    except GeminiNetworkError:
        await pending.edit_text(
            "ارتباط با Gemini برقرار نشد؛ اتصال اینترنت را بررسی و دوباره تلاش کن."
        )
    except AIInputTooLongError:
        await pending.edit_text("این پیام بیش از حد طولانی است؛ آن را کوتاه‌تر کن.")
    except EmptyAIResponseError:
        await pending.edit_text(
            "Gemini پاسخ متنی برنگرداند؛ لطفاً درخواست را دوباره بفرست."
        )
    except GeminiServiceError:
        await pending.edit_text(
            "سرویس Gemini نتوانست پاسخ دهد. مدل و وضعیت سرویس را بررسی و دوباره تلاش کن."
        )
    except Exception as error:
        logger.error("Unexpected AI chat failure (%s).", type(error).__name__)
        await pending.edit_text(
            "خطای داخلی هنگام آماده‌سازی پاسخ رخ داد؛ ربات همچنان فعال است."
        )


async def _handle_agent_confirmation(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if user is None:
        await query.edit_message_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    data = query.data or ""
    _, decision, token = data.split(":", 2)
    pending = context.user_data.get("pending_agent_actions", {})
    turn = pending.pop(token, None)
    if not isinstance(turn, AgentConfirmation):
        await query.edit_message_text(
            "این درخواست منقضی شده یا قبلاً پردازش شده است."
        )
        return
    if turn.turn.user_id != user.id:
        await query.edit_message_text("این تأیید متعلق به کاربر دیگری است.")
        return
    try:
        result = await _agent(context).confirm(
            user.id,
            turn,
            approved=decision == "approve",
        )
        await _show_agent_result(
            update,
            context,
            result,
            callback_query=query,
        )
        if result.confirmation is None and query.message is not None:
            await _capture_explicit_memory(
                update,
                context,
                user.id,
                result.user_message,
                message=query.message,
            )
    except GeminiNotConfiguredError:
        await query.edit_message_text(
            "Gemini در دسترس نیست؛ عملیات تأییدشده اجرا نشد."
        )
    except (GeminiClientError, AIInputTooLongError, EmptyAIResponseError):
        await query.edit_message_text(
            "ادامه پردازش درخواست ممکن نشد؛ عملیات تکمیل نشد."
        )
    except sqlite3.Error as error:
        logger.error(
            "Agent confirmation failed (%s).", type(error).__name__
        )
        await query.edit_message_text(
            "عملیات به‌دلیل خطای پایگاه داده انجام نشد."
        )
    except Exception as error:
        logger.error(
            "Unexpected agent confirmation failure (%s).",
            type(error).__name__,
        )
        await query.edit_message_text(
            "ادامه درخواست با خطای داخلی روبه‌رو شد."
        )


async def handle_non_text_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    message = update.effective_message
    if message is not None:
        await message.reply_text(
            "در این نسخه فقط پیام متنی برای دستیار هوشمند پشتیبانی می‌شود."
        )


def get_ai_handlers() -> list:
    """Return AI commands and handlers for text and unsupported message types."""
    return [
        CommandHandler("ai", ai_chat_start),
        CommandHandler("newchat", new_chat),
        CommandHandler("ai_status", ai_status),
        CallbackQueryHandler(
            _handle_agent_confirmation,
            pattern=r"^agent:(approve|cancel):[0-9a-f]{32}$",
        ),
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message),
        MessageHandler(filters.ALL & ~filters.TEXT, handle_non_text_message),
    ]
