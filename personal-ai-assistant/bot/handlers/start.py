"""Handler for the /start command."""

from telegram import Update
from telegram.ext import ContextTypes


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Welcome the user and introduce the assistant."""
    del context
    user = update.effective_user
    name = f" {user.first_name}" if user and user.first_name else ""

    await update.effective_message.reply_text(
        f"سلام{name}! خوش آمدی.\n\n"
        "من دستیار شخصی تلگرام شما هستم. با دستور /tasks می‌توانی وظایف "
        "شخصی‌ات را مدیریت کنی، با /menu منوی امکانات را ببینی "
        "و با /ai مکالمه هوشمند را شروع کنی."
    )
