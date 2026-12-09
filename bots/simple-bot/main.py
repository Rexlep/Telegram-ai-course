from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes


BOT_TOKEN = "9289342607:AAHakqRRYEUb-ay3M7ihaDpuYMdE4Ix_gWg"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("سلام خوش اومدید به ربات.")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("این ربات برای پاسخگویی به دستورات شما طراحی شده است.")


def main():
    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))

    print("Bot is running...")

    application.run_polling()


if __name__ == "__main__":
    main()