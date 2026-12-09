"""Telegram handlers and conversation for personal task management."""

from datetime import date
import logging
import re
import sqlite3

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from database.task_repository import Task, TaskRepository
from services.task_service import TaskService


logger = logging.getLogger(__name__)
task_service = TaskService(TaskRepository())
TITLE, DESCRIPTION, DUE_DATE, CONFIRM = range(4)
PAGE_SIZE = 5
STATUS_LABELS = {"pending": "انجام‌نشده", "completed": "انجام‌شده"}
LIST_LABELS = {
    "all": "همه وظایف",
    "pending": "وظایف انجام‌نشده",
    "completed": "وظایف انجام‌شده",
}


def _user_id(update: Update) -> int | None:
    user = update.effective_user
    return user.id if user is not None else None


def _task_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("➕ افزودن وظیفه", callback_data="tasks:add")],
            [InlineKeyboardButton("📋 همه وظایف", callback_data="tasks:list:all:0")],
            [InlineKeyboardButton("⏳ انجام‌نشده", callback_data="tasks:list:pending:0")],
            [InlineKeyboardButton("✅ انجام‌شده", callback_data="tasks:list:completed:0")],
        ]
    )


def _cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("لغو", callback_data="tasks:cancel_add")]]
    )


def _main_menu_text() -> str:
    return "مدیریت وظایف شخصی\nیکی از گزینه‌های زیر را انتخاب کنید:"


async def tasks_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    await update.effective_message.reply_text(
        _main_menu_text(), reply_markup=_task_menu()
    )


async def begin_add_task(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    context.user_data["new_task"] = {}
    message = update.effective_message
    query = update.callback_query
    if query is not None:
        await query.answer()
        await query.edit_message_text(
            "عنوان وظیفه را وارد کنید؛ برای لغو از دکمه زیر استفاده کنید.",
            reply_markup=_cancel_keyboard(),
        )
    elif message is not None:
        await message.reply_text(
            "عنوان وظیفه را وارد کنید؛ برای لغو /cancel را بفرستید.",
            reply_markup=_cancel_keyboard(),
        )
    return TITLE


async def receive_title(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    title = update.effective_message.text.strip()
    try:
        context.user_data["new_task"]["title"] = TaskService.validate_title(title)
    except ValueError as error:
        await update.effective_message.reply_text(
            f"{error}\nعنوان را دوباره وارد کنید.", reply_markup=_cancel_keyboard()
        )
        return TITLE
    await update.effective_message.reply_text(
        "توضیحات وظیفه را وارد کنید یا برای رد کردن «رد» را بفرستید.",
        reply_markup=InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("رد کردن", callback_data="tasks:skip_description")],
                [InlineKeyboardButton("لغو", callback_data="tasks:cancel_add")],
            ]
        ),
    )
    return DESCRIPTION


async def receive_description(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    description = update.effective_message.text.strip()
    if description.lower() not in ("رد", "skip", "-"):
        if len(description) > 2000:
            await update.effective_message.reply_text(
                "توضیحات نباید بیشتر از ۲۰۰۰ نویسه باشد؛ دوباره وارد کنید یا رد کنید.",
                reply_markup=_cancel_keyboard(),
            )
            return DESCRIPTION
        context.user_data["new_task"]["description"] = description
    else:
        context.user_data["new_task"]["description"] = ""
    await update.effective_message.reply_text(
        "تاریخ سررسید را با قالب YYYY-MM-DD وارد کنید یا «رد» را بفرستید.",
        reply_markup=InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("بدون سررسید", callback_data="tasks:skip_due")],
                [InlineKeyboardButton("لغو", callback_data="tasks:cancel_add")],
            ]
        ),
    )
    return DUE_DATE


def _confirmation_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("ذخیره وظیفه", callback_data="tasks:confirm_add")],
            [InlineKeyboardButton("لغو", callback_data="tasks:cancel_add")],
        ]
    )


def _summary_text(task_data: dict[str, str]) -> str:
    due_date = task_data.get("due_date") or "ندارد"
    description = task_data.get("description") or "ندارد"
    return (
        "پیش‌نمایش وظیفه:\n"
        f"عنوان: {task_data['title']}\n"
        f"توضیحات: {description}\n"
        f"تاریخ سررسید: {due_date}\n\n"
        "برای ذخیره تأیید کنید."
    )


async def _show_summary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    task_data = context.user_data.get("new_task", {})
    if query is not None:
        await query.answer()
        await query.edit_message_text(
            _summary_text(task_data), reply_markup=_confirmation_keyboard()
        )
    else:
        await update.effective_message.reply_text(
            _summary_text(task_data), reply_markup=_confirmation_keyboard()
        )
    return CONFIRM


async def receive_due_date(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    value = update.effective_message.text.strip()
    if value.lower() in ("رد", "skip", "-"):
        context.user_data["new_task"]["due_date"] = ""
        return await _show_summary(update, context)
    try:
        parsed_date = date.fromisoformat(value)
        if parsed_date.isoformat() != value:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text(
            "تاریخ معتبر نیست. آن را با قالب YYYY-MM-DD وارد کنید یا رد کنید.",
            reply_markup=_cancel_keyboard(),
        )
        return DUE_DATE
    context.user_data["new_task"]["due_date"] = value
    return await _show_summary(update, context)


async def skip_optional_field(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    query = update.callback_query
    data = query.data if query is not None else ""
    await query.answer()
    task_data = context.user_data.setdefault("new_task", {})
    if data == "tasks:skip_description":
        task_data["description"] = ""
        await query.edit_message_text(
            "تاریخ سررسید را با قالب YYYY-MM-DD وارد کنید یا «رد» را بفرستید.",
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("بدون سررسید", callback_data="tasks:skip_due")],
                    [InlineKeyboardButton("لغو", callback_data="tasks:cancel_add")],
                ]
            ),
        )
        return DUE_DATE
    task_data["due_date"] = ""
    await query.edit_message_text(
        _summary_text(task_data), reply_markup=_confirmation_keyboard()
    )
    return CONFIRM


async def confirm_add_task(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    query = update.callback_query
    await query.answer()
    user_id = _user_id(update)
    task_data = context.user_data.get("new_task", {})
    try:
        if user_id is None:
            await query.edit_message_text("شناسه کاربر تلگرام در دسترس نیست.")
        else:
            task = task_service.create_task(
                user_id,
                task_data.get("title", ""),
                task_data.get("description", ""),
                task_data.get("due_date") or None,
            )
            await query.edit_message_text(
                f"وظیفه «{task.title}» با شناسه {task.id} ذخیره شد.",
                reply_markup=_task_menu(),
            )
    except ValueError as error:
        await query.edit_message_text(f"اطلاعات وظیفه معتبر نیست: {error}")
    except sqlite3.Error:
        logger.exception("Could not save a task.")
        await query.edit_message_text(
            "ذخیره وظیفه به‌دلیل خطای پایگاه داده انجام نشد. دوباره تلاش کنید."
        )
    context.user_data.pop("new_task", None)
    return ConversationHandler.END


async def cancel_add_task(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    context.user_data.pop("new_task", None)
    query = update.callback_query
    if query is not None:
        await query.answer()
        await query.edit_message_text(_main_menu_text(), reply_markup=_task_menu())
    else:
        await update.effective_message.reply_text(
            "فرایند افزودن وظیفه لغو شد.", reply_markup=_task_menu()
        )
    return ConversationHandler.END


def build_task_conversation_handler() -> ConversationHandler:
    """Build the multi-step add-task flow and its cancellation paths."""
    cancel_callback = CallbackQueryHandler(
        cancel_add_task, pattern="^tasks:cancel_add$"
    )
    optional_callback = CallbackQueryHandler(
        skip_optional_field, pattern="^tasks:skip_(description|due)$"
    )
    return ConversationHandler(
        entry_points=[
            CommandHandler("addtask", begin_add_task),
            CallbackQueryHandler(begin_add_task, pattern="^tasks:add$"),
        ],
        states={
            TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_title), cancel_callback],
            DESCRIPTION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_description),
                optional_callback,
                cancel_callback,
            ],
            DUE_DATE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_due_date),
                optional_callback,
                cancel_callback,
            ],
            CONFIRM: [
                CallbackQueryHandler(confirm_add_task, pattern="^tasks:confirm_add$"),
                cancel_callback,
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_add_task)],
        allow_reentry=True,
    )


def _format_task(task: Task) -> str:
    text = (
        f"#{task.id} — {task.title}\n"
        f"وضعیت: {STATUS_LABELS[task.status]}\n"
        f"ایجاد: {task.created_at}"
    )
    if task.due_date:
        text += f"\nسررسید: {task.due_date}"
    return text


def _list_keyboard(
    tasks: list[Task], status: str, page: int, total: int
) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                f"#{task.id} {task.title[:35]}",
                callback_data=f"tasks:detail:{task.id}:{status}:{page}",
            )
        ]
        for task in tasks
    ]
    navigation: list[InlineKeyboardButton] = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton("⬅️ قبلی", callback_data=f"tasks:list:{status}:{page - 1}")
        )
    if (page + 1) * PAGE_SIZE < total:
        navigation.append(
            InlineKeyboardButton("بعدی ➡️", callback_data=f"tasks:list:{status}:{page + 1}")
        )
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton("بازگشت به منوی وظایف", callback_data="tasks:home")])
    return InlineKeyboardMarkup(rows)


async def _render_task_list(
    update: Update,
    user_id: int,
    status: str,
    page: int,
    edit: bool,
) -> None:
    task_status = None if status == "all" else status
    total = task_service.count_tasks(user_id, task_status)
    tasks = task_service.list_tasks(
        user_id, task_status, limit=PAGE_SIZE, offset=page * PAGE_SIZE
    )
    title = LIST_LABELS[status]
    if not tasks:
        text = f"{title}\nوظیفه‌ای برای نمایش وجود ندارد."
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton("بازگشت به منوی وظایف", callback_data="tasks:home")]]
        )
    else:
        text = f"{title} ({total}) — صفحه {page + 1}\n\n"
        text += "\n\n".join(_format_task(task) for task in tasks)
        keyboard = _list_keyboard(tasks, status, page, total)
    if edit:
        await update.callback_query.edit_message_text(text, reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, reply_markup=keyboard)


async def list_command(status: str, update: Update) -> None:
    user_id = _user_id(update)
    if user_id is None:
        await update.effective_message.reply_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    try:
        await _render_task_list(update, user_id, status, 0, edit=False)
    except sqlite3.Error:
        logger.exception("Could not list tasks.")
        await update.effective_message.reply_text(
            "دریافت وظایف به‌دلیل خطای پایگاه داده انجام نشد."
        )


async def my_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    await list_command("all", update)


async def pending_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    await list_command("pending", update)


async def completed_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    await list_command("completed", update)


def _parse_task_id(value: str) -> int:
    try:
        task_id = int(value)
    except ValueError as error:
        raise ValueError("شناسه وظیفه باید یک عدد صحیح مثبت باشد.") from error
    if task_id <= 0:
        raise ValueError("شناسه وظیفه باید یک عدد صحیح مثبت باشد.")
    return task_id


async def done_task(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.effective_message.reply_text("روش استفاده: /done <شناسه>")
        return
    user_id = _user_id(update)
    try:
        task_id = _parse_task_id(context.args[0])
        if user_id is None:
            raise ValueError("شناسه کاربر تلگرام در دسترس نیست.")
        changed = task_service.complete_task(user_id, task_id)
        if changed:
            await update.effective_message.reply_text(
                f"وظیفه {task_id} به‌عنوان انجام‌شده ثبت شد."
            )
        else:
            await update.effective_message.reply_text(
                "وظیفه انجام‌نشده‌ای با این شناسه برای شما پیدا نشد."
            )
    except ValueError as error:
        await update.effective_message.reply_text(str(error))
    except sqlite3.Error:
        logger.exception("Could not complete a task.")
        await update.effective_message.reply_text(
            "تکمیل وظیفه به‌دلیل خطای پایگاه داده انجام نشد."
        )


def _delete_confirmation(task: Task) -> tuple[str, InlineKeyboardMarkup]:
    return (
        f"آیا می‌خواهید وظیفه «{task.title}» (شناسه {task.id}) حذف شود؟",
        InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "تأیید حذف", callback_data=f"tasks:delete_yes:{task.id}"
                    ),
                    InlineKeyboardButton(
                        "انصراف", callback_data=f"tasks:detail:{task.id}:all:0"
                    ),
                ]
            ]
        ),
    )


async def delete_task_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "روش استفاده: /delete_task <شناسه>"
        )
        return
    user_id = _user_id(update)
    try:
        task_id = _parse_task_id(context.args[0])
        if user_id is None:
            raise ValueError("شناسه کاربر تلگرام در دسترس نیست.")
        task = task_service.get_task(user_id, task_id)
        if task is None:
            await update.effective_message.reply_text(
                "وظیفه‌ای با این شناسه برای شما پیدا نشد."
            )
            return
        text, keyboard = _delete_confirmation(task)
        await update.effective_message.reply_text(text, reply_markup=keyboard)
    except ValueError as error:
        await update.effective_message.reply_text(str(error))
    except sqlite3.Error:
        logger.exception("Could not load a task for deletion.")
        await update.effective_message.reply_text(
            "بررسی وظیفه به‌دلیل خطای پایگاه داده انجام نشد."
        )


async def handle_task_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    del context
    query = update.callback_query
    await query.answer()
    user_id = _user_id(update)
    if user_id is None:
        await query.edit_message_text("شناسه کاربر تلگرام در دسترس نیست.")
        return
    data = query.data or ""
    try:
        if data == "tasks:home":
            await query.edit_message_text(_main_menu_text(), reply_markup=_task_menu())
            return
        match = re.fullmatch(r"tasks:list:(all|pending|completed):(\d+)", data)
        if match:
            await _render_task_list(
                update, user_id, match.group(1), int(match.group(2)), edit=True
            )
            return
        match = re.fullmatch(
            r"tasks:detail:(\d+):(all|pending|completed):(\d+)", data
        )
        if match:
            task_id, status, page = int(match.group(1)), match.group(2), int(match.group(3))
            task = task_service.get_task(user_id, task_id)
            if task is None:
                await query.edit_message_text(
                    "این وظیفه وجود ندارد یا به شما تعلق ندارد.",
                    reply_markup=InlineKeyboardMarkup(
                        [[InlineKeyboardButton("بازگشت", callback_data=f"tasks:list:{status}:{page}")]]
                    ),
                )
                return
            rows: list[list[InlineKeyboardButton]] = []
            if task.status == "pending":
                rows.append(
                    [
                        InlineKeyboardButton(
                            "علامت‌گذاری انجام‌شده",
                            callback_data=f"tasks:done:{task.id}:{status}:{page}",
                        )
                    ]
                )
            rows.extend(
                [
                    [
                        InlineKeyboardButton(
                            "حذف وظیفه", callback_data=f"tasks:delete:{task.id}:{status}:{page}"
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            "بازگشت به فهرست",
                            callback_data=f"tasks:list:{status}:{page}",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            "منوی اصلی وظایف", callback_data="tasks:home"
                        )
                    ],
                ]
            )
            text = _format_task(task)
            if task.description:
                text += f"\nتوضیحات: {task.description}"
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(rows))
            return
        match = re.fullmatch(
            r"tasks:done:(\d+):(all|pending|completed):(\d+)", data
        )
        if match:
            task_id, status, page = int(match.group(1)), match.group(2), int(match.group(3))
            if task_service.complete_task(user_id, task_id):
                await query.edit_message_text(
                    f"وظیفه {task_id} انجام شد.",
                    reply_markup=InlineKeyboardMarkup(
                        [[InlineKeyboardButton("بازگشت به فهرست", callback_data=f"tasks:list:{status}:{page}")]]
                    ),
                )
            else:
                await query.edit_message_text("وظیفه انجام‌نشده‌ای با این شناسه پیدا نشد.")
            return
        match = re.fullmatch(r"tasks:delete:(\d+):(all|pending|completed):(\d+)", data)
        if match:
            task_id = int(match.group(1))
            task = task_service.get_task(user_id, task_id)
            if task is None:
                await query.edit_message_text("این وظیفه وجود ندارد یا به شما تعلق ندارد.")
                return
            text, keyboard = _delete_confirmation(task)
            await query.edit_message_text(text, reply_markup=keyboard)
            return
        match = re.fullmatch(r"tasks:delete_yes:(\d+)", data)
        if match:
            task_id = int(match.group(1))
            if task_service.delete_task(user_id, task_id):
                await query.edit_message_text(f"وظیفه {task_id} حذف شد.")
            else:
                await query.edit_message_text("وظیفه‌ای با این شناسه پیدا نشد.")
            return
        await query.edit_message_text("این گزینه معتبر نیست.")
    except ValueError as error:
        await query.edit_message_text(str(error))
    except sqlite3.Error:
        logger.exception("Task callback failed.")
        await query.edit_message_text(
            "انجام عملیات به‌دلیل خطای پایگاه داده ممکن نشد. دوباره تلاش کنید."
        )


def get_task_handlers() -> list:
    """Return task handlers in priority order, with callbacks answered once."""
    return [
        CommandHandler("tasks", tasks_menu),
        build_task_conversation_handler(),
        CommandHandler("mytasks", my_tasks),
        CommandHandler("pending", pending_tasks),
        CommandHandler("completed", completed_tasks),
        CommandHandler("done", done_task),
        CommandHandler("delete_task", delete_task_command),
        CallbackQueryHandler(handle_task_callback, pattern="^tasks:"),
    ]
