import logging
import os

import httpx
from dotenv import load_dotenv
from telegram import Message, Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters


load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

REQUEST_TIMEOUT = 20.0
N8N_ERROR_MESSAGE = "در ارتباط با n8n مشکلی پیش آمد. لطفاً کمی بعد دوباره تلاش کنید."
INVALID_RESPONSE_MESSAGE = "پاسخ دریافتی از n8n معتبر نیست."


async def send_message(message: Message, text: str) -> None:
    """Send a Telegram message and log delivery failures without exposing details."""
    try:
        await message.reply_text(text)
    except TelegramError as error:
        logger.error("Could not send a message to Telegram (%s).", type(error).__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send a welcome message when the user starts the bot."""
    del context
    message = update.effective_message
    if message is not None:
        await send_message(
            message,
            "سلام! 👋\n"
            "به ربات تلگرامی متصل به n8n خوش آمدید.\n\n"
            "پیام خودت را ارسال کن تا از طریق Workflow در n8n پردازش شود."
        )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Forward a regular text message to n8n and return its reply."""
    del context
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    webhook_url = os.getenv("N8N_WEBHOOK_URL", "").strip()

    if message is None or message.text is None or user is None or chat is None:
        return

    if not webhook_url or webhook_url == "YOUR_N8N_WEBHOOK_URL":
        logger.error("N8N_WEBHOOK_URL is missing or still has its example value.")
        await send_message(message, "تنظیم آدرس Webhook مربوط به n8n کامل نیست.")
        return

    payload = {
        "message": message.text,
        "user_id": user.id,
        "chat_id": chat.id,
    }

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            response = await client.post(webhook_url, json=payload)
            response.raise_for_status()
    except httpx.InvalidURL as error:
        logger.error("The configured n8n webhook URL is invalid (%s).", type(error).__name__)
        await send_message(message, "آدرس Webhook مربوط به n8n معتبر نیست.")
        return
    except httpx.TimeoutException as error:
        logger.error("The request to n8n timed out (%s).", type(error).__name__)
        await send_message(message, N8N_ERROR_MESSAGE)
        return
    except httpx.HTTPStatusError as error:
        logger.error(
            "n8n returned an unsuccessful HTTP status: %d.",
            error.response.status_code,
        )
        await send_message(message, N8N_ERROR_MESSAGE)
        return
    except httpx.RequestError as error:
        logger.error("Could not reach n8n (%s).", type(error).__name__)
        await send_message(message, N8N_ERROR_MESSAGE)
        return

    try:
        data = response.json()
    except ValueError as error:
        logger.error("n8n returned invalid JSON (%s).", type(error).__name__)
        await send_message(message, INVALID_RESPONSE_MESSAGE)
        return

    if not isinstance(data, dict):
        logger.error("n8n response JSON is not an object.")
        await send_message(message, INVALID_RESPONSE_MESSAGE)
        return

    reply_text = data.get("reply_text")
    if not isinstance(reply_text, str) or not reply_text.strip():
        logger.error("n8n response is missing a non-empty reply_text field.")
        await send_message(message, INVALID_RESPONSE_MESSAGE)
        return

    await send_message(message, reply_text)


def main() -> None:
    """Validate configuration and start the bot with long polling."""
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    webhook_url = os.getenv("N8N_WEBHOOK_URL", "").strip()

    if not bot_token or bot_token == "YOUR_TELEGRAM_BOT_TOKEN":
        raise RuntimeError("BOT_TOKEN is missing. Set it in the .env file.")
    if not webhook_url or webhook_url == "YOUR_N8N_WEBHOOK_URL":
        raise RuntimeError("N8N_WEBHOOK_URL is missing. Set it in the .env file.")

    application = Application.builder().token(bot_token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    )
    application.run_polling()


if __name__ == "__main__":
    main()
