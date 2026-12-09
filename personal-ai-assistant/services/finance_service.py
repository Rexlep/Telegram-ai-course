"""Exact decimal validation and user-scoped finance operations."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
from zoneinfo import ZoneInfo

from database.transaction_repository import Transaction, TransactionRepository
from services.settings_service import SettingsService


DEFAULT_CATEGORIES = {
    "food": "غذا",
    "transport": "حمل‌ونقل",
    "shopping": "خرید",
    "entertainment": "تفریح",
    "housing": "مسکن",
    "bills": "قبض",
    "health": "سلامت",
    "education": "آموزش",
    "income": "درآمد",
    "other": "سایر",
}
_AMOUNT_PATTERN = re.compile(r"^\d+(?:\.\d{1,2})?$")
_DIGIT_TRANSLATION = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
)


class FinanceService:
    def __init__(
        self,
        repository: TransactionRepository,
        settings_service: SettingsService,
    ) -> None:
        self.repository = repository
        self.settings_service = settings_service

    @staticmethod
    def _validate_id(transaction_id: int) -> None:
        if (
            isinstance(transaction_id, bool)
            or not isinstance(transaction_id, int)
            or transaction_id <= 0
        ):
            raise ValueError("شناسه تراکنش باید عدد صحیح مثبت باشد.")

    @staticmethod
    def normalize_amount(value: str) -> str:
        normalized = value.translate(_DIGIT_TRANSLATION).strip().replace(",", "")
        if not _AMOUNT_PATTERN.fullmatch(normalized):
            raise ValueError(
                "مبلغ باید عدد مثبت با حداکثر دو رقم اعشار باشد؛ نمونه: 250000 یا 12.50."
            )
        try:
            amount = Decimal(normalized)
        except InvalidOperation as error:
            raise ValueError("مبلغ معتبر نیست.") from error
        if not amount.is_finite() or amount <= 0 or amount > Decimal("999999999999999"):
            raise ValueError("مبلغ باید مثبت و در محدوده مجاز باشد.")
        return format(amount.quantize(Decimal("0.01")), "f")

    @staticmethod
    def _validate_date(value: str | None, timezone_name: str) -> str:
        if value is None or not value.strip():
            return datetime.now(ZoneInfo(timezone_name)).date().isoformat()
        normalized = value.strip()
        try:
            parsed = date.fromisoformat(normalized)
        except ValueError as error:
            raise ValueError("تاریخ تراکنش باید با قالب YYYY-MM-DD باشد.") from error
        if parsed.isoformat() != normalized:
            raise ValueError("تاریخ تراکنش باید با قالب YYYY-MM-DD باشد.")
        return normalized

    @staticmethod
    def _validate_type(transaction_type: str) -> str:
        if transaction_type not in {"income", "expense"}:
            raise ValueError("نوع تراکنش باید income یا expense باشد.")
        return transaction_type

    @staticmethod
    def _validate_category(category: str) -> str:
        normalized = category.strip() or "سایر"
        if len(normalized) > 80:
            raise ValueError("دسته‌بندی نباید بیشتر از ۸۰ نویسه باشد.")
        return normalized

    def add_transaction(
        self,
        user_id: int,
        transaction_type: str,
        amount: str,
        category: str,
        description: str = "",
        transaction_date: str | None = None,
        currency: str | None = None,
    ) -> Transaction:
        SettingsService.validate_user_id(user_id)
        settings = self.settings_service.get_settings(user_id)
        description = description.strip()
        if len(description) > 1000:
            raise ValueError("توضیحات تراکنش نباید بیشتر از ۱۰۰۰ نویسه باشد.")
        return self.repository.create(
            user_id,
            self._validate_type(transaction_type),
            self.normalize_amount(amount),
            SettingsService.validate_currency(currency or settings.currency),
            self._validate_category(category),
            description,
            self._validate_date(transaction_date, settings.timezone),
        )

    def get_transaction(
        self, user_id: int, transaction_id: int
    ) -> Transaction | None:
        SettingsService.validate_user_id(user_id)
        self._validate_id(transaction_id)
        return self.repository.get(user_id, transaction_id)

    def list_transactions(
        self,
        user_id: int,
        transaction_type: str | None = None,
        category: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> list[Transaction]:
        SettingsService.validate_user_id(user_id)
        if transaction_type not in {None, "income", "expense"}:
            raise ValueError("نوع تراکنش معتبر نیست.")
        if isinstance(limit, bool) or not 1 <= limit <= 500:
            raise ValueError("تعداد تراکنش‌ها باید بین ۱ تا ۵۰۰ باشد.")
        if start_date is not None:
            start_date = self._validate_date(start_date, "UTC")
        if end_date is not None:
            end_date = self._validate_date(end_date, "UTC")
        if start_date and end_date and start_date > end_date:
            raise ValueError("تاریخ شروع نباید بعد از تاریخ پایان باشد.")
        return self.repository.list_for_user(
            user_id, transaction_type, category, start_date, end_date, limit
        )

    def get_summary(
        self,
        user_id: int,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, dict[str, object]]:
        from decimal import Decimal

        SettingsService.validate_user_id(user_id)
        settings = self.settings_service.get_settings(user_id)
        end = self._validate_date(end_date, settings.timezone)
        start = self._validate_date(start_date, settings.timezone) if start_date else (
            date.fromisoformat(end).replace(day=1).isoformat()
        )
        if start > end:
            raise ValueError("تاریخ شروع نباید بعد از تاریخ پایان باشد.")
        items = self.repository.list_for_user(
            user_id, start_date=start, end_date=end, limit=None
        )
        totals: dict[str, dict[str, object]] = {}
        for item in items:
            entry = totals.setdefault(
                item.currency,
                {
                    "income": Decimal("0"),
                    "expense": Decimal("0"),
                    "expenses_by_category": {},
                },
            )
            amount = Decimal(item.amount)
            entry[item.transaction_type] = Decimal(entry[item.transaction_type]) + amount
            if item.transaction_type == "expense":
                categories = entry["expenses_by_category"]
                categories[item.category] = Decimal(
                    categories.get(item.category, Decimal("0"))
                ) + amount
        return {
            currency: {
                "income": format(values["income"], "f"),
                "expense": format(values["expense"], "f"),
                "net": format(values["income"] - values["expense"], "f"),
                "expenses_by_category": {
                    name: format(amount, "f")
                    for name, amount in values["expenses_by_category"].items()
                },
                "transaction_count": len(
                    [
                        item
                        for item in items
                        if item.currency == currency
                    ]
                ),
                "range_start": start,
                "range_end": end,
            }
            for currency, values in totals.items()
        }

    def update_transaction(
        self,
        user_id: int,
        transaction_id: int,
        *,
        transaction_type: str | None = None,
        amount: str | None = None,
        currency: str | None = None,
        category: str | None = None,
        description: str | None = None,
        transaction_date: str | None = None,
    ) -> Transaction | None:
        SettingsService.validate_user_id(user_id)
        self._validate_id(transaction_id)
        current = self.repository.get(user_id, transaction_id)
        if current is None:
            return None
        if all(
            value is None
            for value in (
                transaction_type,
                amount,
                currency,
                category,
                description,
                transaction_date,
            )
        ):
            raise ValueError("حداقل یک مقدار برای ویرایش تراکنش لازم است.")
        settings = self.settings_service.get_settings(user_id)
        return self.repository.update(
            user_id,
            transaction_id,
            self._validate_type(transaction_type or current.transaction_type),
            self.normalize_amount(amount or current.amount),
            SettingsService.validate_currency(currency or current.currency),
            self._validate_category(category or current.category),
            (description if description is not None else current.description).strip(),
            self._validate_date(
                transaction_date or current.transaction_date, settings.timezone
            ),
        )

    def delete_transaction(self, user_id: int, transaction_id: int) -> bool:
        SettingsService.validate_user_id(user_id)
        self._validate_id(transaction_id)
        return self.repository.delete(user_id, transaction_id)
