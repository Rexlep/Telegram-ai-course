from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai.errors import APIError

try:
    from httpx2 import TransportError as HttpTransportError
except ImportError:
    from httpx import TransportError as HttpTransportError


NETWORK_ERRORS = (HttpTransportError, TimeoutError, ConnectionError, OSError)

RESET = "\033[0m"
CYAN = "\033[36m"
GREEN = "\033[32m"
RED = "\033[31m"


def use_colors() -> bool:
    if os.getenv("NO_COLOR"):
        return False
    if os.name != "nt":
        return True
    return bool(os.getenv("WT_SESSION") or os.getenv("ANSICON") or os.getenv("TERM"))


def paint(text: str, color: str, enabled: bool) -> str:
    if not enabled:
        return text
    return f"{color}{text}{RESET}"


def show_help() -> None:
    print(
        "\nدستورات:\n"
        "  help   نمایش این راهنما\n"
        "  clear  شروع یک گفت‌وگوی تازه\n"
        "  exit   خروج از برنامه\n"
        "  quit   خروج از برنامه\n"
    )


def report_api_error(error: APIError) -> None:
    status_code = getattr(error, "code", None)
    if status_code in (401, 403):
        message = "کلید API نامعتبر است یا دسترسی لازم را ندارد."
    elif status_code == 429:
        message = "محدودیت درخواست‌های Gemini برقرار شده است؛ کمی بعد دوباره تلاش کنید."
    elif status_code is not None and status_code >= 500:
        message = "سرویس Gemini موقتاً در دسترس نیست؛ بعداً دوباره تلاش کنید."
    else:
        message = "Gemini نتوانست به این درخواست پاسخ دهد؛ پیام را بررسی و دوباره تلاش کنید."
    print(f"\n{paint('خطا:', RED, use_colors())} {message}\n")


def report_connection_error() -> None:
    print(
        f"\n{paint('خطا:', RED, use_colors())} "
        "ارتباط با Gemini برقرار نشد. اینترنت را بررسی و دوباره تلاش کنید.\n"
    )


def run() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    load_dotenv(Path(__file__).with_name(".env"))

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.casefold() in {
        "your_gemini_api_key",
        "your-api-key",
        "your_api_key",
    }:
        print(
            "کلید GEMINI_API_KEY تنظیم نشده است. "
            "آن را در فایل .env قرار دهید و دوباره اجرا کنید."
        )
        return 1

    model = (
        os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
        or "gemini-2.5-flash"
    )
    bot_name = os.getenv("BOT_NAME", "Gemini Assistant").strip() or "Gemini Assistant"

    client = None
    try:
        client = genai.Client(api_key=api_key)
        chat = client.chats.create(model=model)
    except APIError as error:
        if client is not None:
            client.close()
        report_api_error(error)
        return 1
    except NETWORK_ERRORS:
        if client is not None:
            client.close()
        report_connection_error()
        return 1

    colored = use_colors()
    print("=" * 32)
    print(paint(f"       {bot_name.upper()}", CYAN, colored))
    print("=" * 32)
    print("\nربات آماده گفت‌وگو است! برای دیدن دستورات، help را وارد کنید.\n")

    try:
        while True:
            try:
                message = input(paint("You: ", GREEN, colored)).strip()
            except (EOFError, KeyboardInterrupt):
                print("\nخدانگهدار!")
                break

            if not message:
                continue
            command = message.casefold()

            if command in {"exit", "quit"}:
                print("\nخدانگهدار!")
                break
            if command == "help":
                show_help()
                continue
            if command == "clear":
                try:
                    chat = client.chats.create(model=model)
                except APIError as error:
                    report_api_error(error)
                    continue
                except NETWORK_ERRORS:
                    report_connection_error()
                    continue
                print("تاریخچه پاک شد؛ گفت‌وگوی تازه شروع شد.\n")
                continue

            try:
                response = chat.send_message(message)
            except APIError as error:
                report_api_error(error)
                continue
            except NETWORK_ERRORS:
                report_connection_error()
                continue

            answer = (response.text or "").strip()
            if not answer:
                print(
                    f"\n{paint('Gemini:', CYAN, colored)} "
                    "پاسخ متنی دریافت نشد؛ لطفاً پیام دیگری امتحان کنید.\n"
                )
                continue
            print(f"\n{paint('Gemini:', CYAN, colored)} {answer}\n")
    finally:
        client.close()

    return 0


if __name__ == "__main__":
    sys.exit(run())
