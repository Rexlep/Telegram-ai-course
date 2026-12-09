import os
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import errors
import httpx2


TEST_PROMPT = "سلام! خودت را معرفی کن و توضیح بده که چه کارهایی می‌توانی انجام بدهی."


def get_api_error_message(error: errors.APIError) -> str:
    status_code = getattr(error, "code", None)
    error_details = str(getattr(error, "message", "")).lower()

    if status_code == 429:
        return "محدودیت درخواست‌ها (Rate Limit) اعمال شده است. کمی بعد دوباره تلاش کنید."
    if any(
        phrase in error_details
        for phrase in ("api key not valid", "invalid api key", "api key is invalid")
    ):
        return "کلید API نامعتبر است. مقدار GEMINI_API_KEY را بررسی کنید."
    if status_code in (401, 403) and "model" not in error_details:
        return "کلید API نامعتبر است یا اجازهٔ دسترسی ندارد. مقدار GEMINI_API_KEY را بررسی کنید."
    if status_code == 404 or (
        "model" in error_details
        and any(
            term in error_details
            for term in ("not found", "not available", "unsupported", "not supported")
        )
    ):
        return (
            f"مدل «{os.getenv('GEMINI_MODEL', 'gemini-2.5-flash')}» در دسترس نیست. "
            "نام مدل یا دسترسی آن را بررسی کنید."
        )
    if status_code in (401, 403):
        return "دسترسی به مدل رد شد. کلید API و دسترسی آن به مدل را بررسی کنید."
    return "دریافت پاسخ از Gemini ناموفق بود. تنظیمات و وضعیت سرویس را بررسی کنید."


def generate_response(client: genai.Client, model: str, prompt: str) -> str | None:
    try:
        response = client.models.generate_content(model=model, contents=prompt)
        answer = response.text
    except errors.APIError as error:
        print(f"خطا: {get_api_error_message(error)}")
        return None
    except (httpx2.HTTPError, ConnectionError, TimeoutError, OSError):
        print("خطا: اتصال به اینترنت برقرار نشد یا درخواست بیش از حد طول کشید.")
        return None
    except Exception:
        print("خطا: هنگام ارسال درخواست یا دریافت پاسخ از Gemini مشکلی رخ داد.")
        return None

    if not answer or not answer.strip():
        print("خطا: Gemini پاسخ متنی خالی برگرداند.")
        return None
    return answer.strip()


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "YOUR_GEMINI_API_KEY":
        print("خطا: کلید API تنظیم نشده است. GEMINI_API_KEY را در فایل .env وارد کنید.")
        return

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not model:
        model = "gemini-2.5-flash"

    try:
        client = genai.Client(api_key=api_key)
    except Exception:
        print("خطا: ایجاد اتصال به Gemini ناموفق بود. کلید API را بررسی کنید.")
        return

    print(f"در حال ارسال پیام آزمایشی به مدل {model}...")
    answer = generate_response(client, model, TEST_PROMPT)
    if answer is None:
        return

    print(f"\nGemini: {answer}")
    print("\nگفت‌وگو آماده است. برای خروج، exit یا quit را وارد کنید.")

    while True:
        try:
            user_message = input("\nشما: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nبرنامه پایان یافت.")
            break

        if user_message.lower() in {"exit", "quit"}:
            print("خدانگهدار!")
            break
        if not user_message:
            continue

        answer = generate_response(client, model, user_message)
        if answer is not None:
            print(f"\nGemini: {answer}")


if __name__ == "__main__":
    main()
