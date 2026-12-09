"""Telegram commands for viewing and safely managing personal memories."""

import logging
import re
import sqlite3
from uuid import uuid4

from telegram import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    Update,
)
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

from database.memory_repository import Memory
from integrations.gemini_client import GeminiClientError, GeminiNotConfiguredError
from services.ai_service import AIService
from services.memory_service import MemoryConflict, MemoryService


logger = logging.getLogger(__name__)
MEMORY_PAGE_SIZE = 3


def _memory_service(context: ContextTypes.DEFAULT_TYPE) -> MemoryService:
    return context.application.bot_data["memory_service"]


def _ai_service(context: ContextTypes.DEFAULT_TYPE) -> AIService:
    return context.application.bot_data["ai_service"]


def _user_id(update: Update) -> int | None:
    user = update.effective_user
    return user.id if user is not None else None


def _memory_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("مشاهده حافظه‌ها", callback_data="memory:list")],
            [InlineKeyboardButton("انتخاب و حذف یک مورد", callback_data="memory:forget_list")],
            [InlineKeyboardButton("حذف همه حافظه‌ها", callback_data="memory:clear_ask")],
            [InlineKeyboardButton("پاک‌کردن تاریخچه گفتگو", callback_data="memory:history_ask")],
            [InlineKeyboardButton("راهنمای ثبت دستی", callback_data="memory:remember_help")],
        ]
    )


def _memory_text(memory: Memory) -> str:
    return (
        f"شناسه: {memory.id}\n"
        f"دسته: {memory.category}\n"
        f"کلید: {memory.key}\n"
        f"مقدار: {memory.value}\n"
        f"منبع: {memory.source}"
    )


async def memory_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    await update.effective_message.reply_text(
        "مدیریت حافظه شخصی\n"
        "حافظه بلندمدت و تاریخچه گفتگو جداگانه مدیریت می‌شوند.",
        reply_markup=_memory_menu(),
    )


async def _render_memories(
    message: Message,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    for_forget: bool = False,
    edit: bool = False,
    query: CallbackQuery | None = None,
    page: int = 0,
) -> None:
    memories = await _memory_service(context).list_memories(
        user_id, limit=MEMORY_PAGE_SIZE + 1, offset=page * MEMORY_PAGE_SIZE
    )
    has_next_page = len(memories) > MEMORY_PAGE_SIZE
    memories = memories[:MEMORY_PAGE_SIZE]
    if not memories:
        text = "هنوز اطلاعاتی در حافظه بلندمدت ذخیره نشده است."
        markup = InlineKeyboardMarkup(
            [[InlineKeyboardButton("منوی حافظه", callback_data="memory:home")]]
        )
    else:
        heading = (
            "برای حذف، یک مورد را انتخاب کنید:"
            if for_forget
            else "اطلاعات ذخیره‌شده شما:"
        )
        text = heading + "\n\n" + "\n\n".join(_memory_text(item) for item in memories)
        rows = []
        if for_forget:
            rows.extend(
                [
                    [
                        InlineKeyboardButton(
                            f"حذف مورد {item.id}",
                            callback_data=f"memory:forget:{item.id}",
                        )
                    ]
                    for item in memories
                ]
            )
        navigation = []
        if page > 0:
            action = "forget_list" if for_forget else "list"
            navigation.append(
                InlineKeyboardButton(
                    "صفحه قبل",
                    callback_data=f"memory:{action}:{page - 1}",
                )
            )
        if has_next_page:
            action = "forget_list" if for_forget else "list"
            navigation.append(
                InlineKeyboardButton(
                    "صفحه بعد",
                    callback_data=f"memory:{action}:{page + 1}",
                )
            )
        if navigation:
            rows.append(navigation)
        rows.append([InlineKeyboardButton("منوی حافظه", callback_data="memory:home")])
        markup = InlineKeyboardMarkup(rows)
        text = f"صفحه {page + 1}\n\n{text}"
    if edit and query is not None:
        await query.edit_message_text(text, reply_markup=markup)
    elif message is not None:
        await message.reply_text(text, reply_markup=markup)


async def memories_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = _user_id(update)
    if user_id is None:
        await update.effective_message.reply_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    try:
        await _render_memories(update.effective_message, context, user_id)
    except sqlite3.Error as error:
        logger.error("Listing memories failed (%s).", type(error).__name__)
        await update.effective_message.reply_text("خواندن حافظه ممکن نشد؛ دوباره تلاش کن.")


async def _notify_conflicts(
    message: Message,
    context: ContextTypes.DEFAULT_TYPE,
    conflicts: tuple[MemoryConflict, ...],
) -> None:
    pending = context.user_data.setdefault("pending_memory_updates", {})
    for conflict in conflicts:
        token = uuid4().hex
        pending[token] = conflict
        await message.reply_text(
            f"اطلاعات تازه با مورد ذخیره‌شده «{conflict.existing.key}» تفاوت دارد.\n"
            f"قبلی: {conflict.existing.value}\n"
            f"جدید: {conflict.candidate.value}\n"
            "بدون تأیید شما مقدار قبلی تغییر نمی‌کند.",
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            "تأیید جایگزینی",
                            callback_data=f"memory:replace:{token}",
                        ),
                        InlineKeyboardButton(
                            "حفظ مقدار قبلی",
                            callback_data=f"memory:ignore:{token}",
                        ),
                    ]
                ]
            ),
        )


async def forget_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = _user_id(update)
    if user_id is None:
        await update.effective_message.reply_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    memory_service = _memory_service(context)
    if context.args:
        try:
            memory_id = _parse_id(context.args[0])
            memory = await memory_service.get_memory(user_id, memory_id)
        except ValueError as error:
            await update.effective_message.reply_text(str(error))
            return
        except sqlite3.Error as error:
            logger.error("Loading a memory for deletion failed (%s).", type(error).__name__)
            await update.effective_message.reply_text("بررسی حافظه ممکن نشد.")
            return
        if memory is None:
            await update.effective_message.reply_text(
                "این شناسه وجود ندارد یا به شما تعلق ندارد."
            )
            return
        await _ask_delete_confirmation(update.effective_message, memory)
        return
    try:
        await _render_memories(
            update.effective_message, context, user_id, for_forget=True
        )
    except sqlite3.Error as error:
        logger.error("Listing memories for deletion failed (%s).", type(error).__name__)
        await update.effective_message.reply_text("خواندن حافظه ممکن نشد.")


async def _ask_delete_confirmation(message: Message, memory: Memory) -> None:
    await message.reply_text(
        f"آیا این مورد حذف شود؟\n\n{_memory_text(memory)}",
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "تأیید حذف",
                        callback_data=f"memory:forget_confirm:{memory.id}",
                    ),
                    InlineKeyboardButton(
                        "انصراف", callback_data="memory:forget_list"
                    ),
                ]
            ]
        ),
    )


async def clear_memory_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    await update.effective_message.reply_text(
        "با تأیید، تمام حافظه‌های بلندمدت این حساب حذف می‌شوند. "
        "تاریخچه گفتگو دست‌نخورده می‌ماند.",
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "تأیید حذف همه", callback_data="memory:clear_yes"
                    ),
                    InlineKeyboardButton(
                        "انصراف", callback_data="memory:home"
                    ),
                ]
            ]
        ),
    )


async def clear_history_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    await update.effective_message.reply_text(
        "با تأیید، تاریخچه مکالمه این حساب حذف می‌شود؛ حافظه بلندمدت باقی می‌ماند.",
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "تأیید پاک‌کردن", callback_data="memory:history_yes"
                    ),
                    InlineKeyboardButton(
                        "انصراف", callback_data="memory:history_no"
                    ),
                ]
            ]
        ),
    )


async def _finish_remember(
    message: Message,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    text: str,
) -> None:
    pending = await message.reply_text("در حال بررسی اطلاعات برای ذخیره امن...")
    try:
        result = await _memory_service(context).extract_and_save(
            user_id, text, source="manual"
        )
    except GeminiNotConfiguredError:
        await pending.edit_text(
            "برای استخراج اطلاعات، GEMINI_API_KEY را در فایل .env تنظیم کن."
        )
        return
    except GeminiClientError:
        await pending.edit_text(
            "استخراج اطلاعات از Gemini انجام نشد؛ لطفاً بعداً دوباره تلاش کن."
        )
        return
    except sqlite3.Error as error:
        logger.error("Saving a manual memory failed (%s).", type(error).__name__)
        await pending.edit_text("ذخیره اطلاعات در پایگاه داده انجام نشد.")
        return
    if not result.created and not result.conflicts:
        if result.duplicates:
            await pending.edit_text("این اطلاعات از قبل ذخیره شده است.")
        else:
            await pending.edit_text(
                "اطلاعات صریح و امنی برای ذخیره پیدا نشد. "
                "مثلاً بنویس: /remember من به برنامه‌نویسی Python علاقه دارم"
            )
        return
    if result.created:
        await pending.edit_text(
            f"{len(result.created)} مورد با موفقیت در حافظه بلندمدت ذخیره شد."
        )
    else:
        await pending.edit_text(
            "این اطلاعات با مورد قبلی تفاوت دارد؛ برای جایگزینی تأیید لازم است."
        )
    await _notify_conflicts(message, context, result.conflicts)


async def remember_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = _user_id(update)
    if user_id is None:
        await update.effective_message.reply_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    if not context.args:
        await update.effective_message.reply_text(
            "روش استفاده: /remember <اطلاعاتی که می‌خواهی به خاطر بسپارم>"
        )
        return
    await _finish_remember(
        update.effective_message, context, user_id, " ".join(context.args)
    )


def _parse_id(value: str) -> int:
    try:
        memory_id = int(value)
    except ValueError as error:
        raise ValueError("شناسه باید یک عدد صحیح مثبت باشد.") from error
    if memory_id <= 0:
        raise ValueError("شناسه باید یک عدد صحیح مثبت باشد.")
    return memory_id


async def edit_memory_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if len(context.args) < 2:
        await update.effective_message.reply_text(
            "روش استفاده: /edit_memory <شناسه> <مقدار جدید>"
        )
        return
    user_id = _user_id(update)
    try:
        if user_id is None:
            raise ValueError("شناسه کاربر تلگرام در دسترس نیست.")
        memory_id = _parse_id(context.args[0])
        memory = await _memory_service(context).update_memory(
            user_id, memory_id, " ".join(context.args[1:])
        )
        if memory is None:
            await update.effective_message.reply_text(
                "این شناسه وجود ندارد یا به شما تعلق ندارد."
            )
        else:
            await update.effective_message.reply_text(
                f"مورد حافظه {memory_id} به‌روزرسانی شد."
            )
    except ValueError as error:
        await update.effective_message.reply_text(str(error))
    except sqlite3.Error as error:
        logger.error("Updating a memory failed (%s).", type(error).__name__)
        await update.effective_message.reply_text("به‌روزرسانی حافظه انجام نشد.")


async def _handle_memory_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    await query.answer()
    user_id = _user_id(update)
    if user_id is None:
        await query.edit_message_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    data = query.data or ""
    try:
        if data in ("memory:home", "memory:remember_help"):
            text = (
                "برای ثبت یک نکته بنویس: /remember <اطلاعات>"
                if data == "memory:remember_help"
                else "مدیریت حافظه شخصی"
            )
            markup = _memory_menu() if data == "memory:home" else None
            await query.edit_message_text(text, reply_markup=markup)
        elif data in ("memory:list", "memory:forget_list"):
            await _render_memories(
                query.message,
                context,
                user_id,
                for_forget=data == "memory:forget_list",
                edit=True,
                query=query,
            )
        elif match := re.fullmatch(r"memory:(list|forget_list):(\d+)", data):
            await _render_memories(
                query.message,
                context,
                user_id,
                for_forget=match.group(1) == "forget_list",
                edit=True,
                query=query,
                page=int(match.group(2)),
            )
        elif data.startswith("memory:forget:"):
            memory_id = _parse_id(data.rsplit(":", 1)[1])
            memory = await _memory_service(context).get_memory(user_id, memory_id)
            if memory is None:
                await query.edit_message_text(
                    "این شناسه وجود ندارد یا به شما تعلق ندارد."
                )
            else:
                await query.edit_message_text(
                    f"آیا این مورد حذف شود؟\n\n{_memory_text(memory)}",
                    reply_markup=InlineKeyboardMarkup(
                        [
                            [
                                InlineKeyboardButton(
                                    "تأیید حذف",
                                    callback_data=f"memory:forget_confirm:{memory.id}",
                                ),
                                InlineKeyboardButton(
                                    "انصراف", callback_data="memory:forget_list"
                                ),
                            ]
                        ]
                    ),
                )
        elif data.startswith("memory:forget_confirm:"):
            memory_id = _parse_id(data.rsplit(":", 1)[1])
            deleted = await _memory_service(context).delete_memory(user_id, memory_id)
            await query.edit_message_text(
                "اطلاعات حذف شد." if deleted else "این اطلاعات پیدا نشد.",
                reply_markup=_memory_menu(),
            )
        elif data == "memory:clear_ask":
            await query.edit_message_text(
                "با تأیید، تمام حافظه‌های بلندمدت این حساب حذف می‌شوند. "
                "تاریخچه مکالمه باقی می‌ماند.",
                reply_markup=InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                "تأیید حذف همه", callback_data="memory:clear_yes"
                            ),
                            InlineKeyboardButton(
                                "انصراف", callback_data="memory:home"
                            ),
                        ]
                    ]
                ),
            )
        elif data == "memory:clear_yes":
            count = await _memory_service(context).clear_memories(user_id)
            await query.edit_message_text(
                f"{count} مورد از حافظه بلندمدت حذف شد.",
                reply_markup=_memory_menu(),
            )
        elif data == "memory:history_ask":
            await query.edit_message_text(
                "با تأیید، تاریخچه گفتگو حذف می‌شود؛ حافظه بلندمدت باقی می‌ماند.",
                reply_markup=InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                "تأیید پاک‌کردن",
                                callback_data="memory:history_yes",
                            ),
                            InlineKeyboardButton(
                                "انصراف", callback_data="memory:home"
                            ),
                        ]
                    ]
                ),
            )
        elif data == "memory:history_yes":
            count = await _ai_service(context).clear_history(user_id)
            await query.edit_message_text(
                f"{count} پیام از تاریخچه گفتگو پاک شد؛ حافظه بلندمدت حفظ شد.",
                reply_markup=_memory_menu(),
            )
        elif data == "memory:history_no":
            await query.edit_message_text("عملیات لغو شد؛ تاریخچه تغییری نکرد.")
        elif data.startswith("memory:replace:"):
            token = data.rsplit(":", 1)[1]
            conflict = context.user_data.get("pending_memory_updates", {}).pop(
                token, None
            )
            if not isinstance(conflict, MemoryConflict):
                await query.edit_message_text("درخواست تغییر منقضی شده است.")
                return
            updated = await _memory_service(context).update_memory(
                user_id, conflict.existing.id, conflict.candidate.value
            )
            await query.edit_message_text(
                "مقدار جدید با تأیید شما ذخیره شد."
                if updated is not None
                else "این اطلاعات دیگر در دسترس نیست."
            )
        elif data.startswith("memory:ignore:"):
            token = data.rsplit(":", 1)[1]
            context.user_data.get("pending_memory_updates", {}).pop(token, None)
            await query.edit_message_text("مقدار قبلی حفظ شد.")
        else:
            await query.edit_message_text("این گزینه حافظه معتبر نیست.")
    except ValueError as error:
        await query.edit_message_text(str(error))
    except sqlite3.Error as error:
        logger.error("Memory callback failed (%s).", type(error).__name__)
        await query.edit_message_text("عملیات حافظه انجام نشد؛ دوباره تلاش کن.")


def get_memory_handlers() -> list:
    """Return all user-scoped long-term memory commands and callback actions."""
    return [
        CommandHandler("memory", memory_menu),
        CommandHandler("memories", memories_command),
        CommandHandler("forget", forget_command),
        CommandHandler("clear_memory", clear_memory_command),
        CommandHandler("clear_history", clear_history_command),
        CommandHandler("remember", remember_command),
        CommandHandler("edit_memory", edit_memory_command),
        CallbackQueryHandler(_handle_memory_callback, pattern="^memory:"),
    ]
