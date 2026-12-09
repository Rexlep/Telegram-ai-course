"""Validation and user-scoped operations for personal notes."""

from database.note_repository import Note, NoteRepository
from services.settings_service import SettingsService


class NoteService:
    def __init__(self, repository: NoteRepository) -> None:
        self.repository = repository

    @staticmethod
    def _validate_id(note_id: int) -> None:
        if isinstance(note_id, bool) or not isinstance(note_id, int) or note_id <= 0:
            raise ValueError("شناسه یادداشت باید عدد صحیح مثبت باشد.")

    @staticmethod
    def _validate_fields(
        title: str, content: str, category: str
    ) -> tuple[str, str, str]:
        title = title.strip()
        content = content.strip()
        category = category.strip() or "general"
        if not title or len(title) > 200:
            raise ValueError("عنوان یادداشت باید بین ۱ تا ۲۰۰ نویسه باشد.")
        if not content or len(content) > 20000:
            raise ValueError("متن یادداشت باید بین ۱ تا ۲۰۰۰۰ نویسه باشد.")
        if len(category) > 80:
            raise ValueError("دسته‌بندی یادداشت نباید بیشتر از ۸۰ نویسه باشد.")
        return title, content, category

    def create_note(
        self, user_id: int, title: str, content: str, category: str = "general"
    ) -> Note:
        SettingsService.validate_user_id(user_id)
        values = self._validate_fields(title, content, category)
        return self.repository.create(user_id, *values)

    def get_note(self, user_id: int, note_id: int) -> Note | None:
        SettingsService.validate_user_id(user_id)
        self._validate_id(note_id)
        return self.repository.get(user_id, note_id)

    def list_notes(
        self, user_id: int, category: str | None = None, limit: int = 50
    ) -> list[Note]:
        SettingsService.validate_user_id(user_id)
        if isinstance(limit, bool) or not 1 <= limit <= 200:
            raise ValueError("تعداد یادداشت‌ها باید بین ۱ تا ۲۰۰ باشد.")
        return self.repository.list_for_user(user_id, category, limit)

    def search_notes(self, user_id: int, query: str, limit: int = 50) -> list[Note]:
        SettingsService.validate_user_id(user_id)
        normalized = query.strip()
        if not normalized or len(normalized) > 500:
            raise ValueError("عبارت جست‌وجو باید بین ۱ تا ۵۰۰ نویسه باشد.")
        return self.repository.search(user_id, normalized, limit)

    def update_note(
        self,
        user_id: int,
        note_id: int,
        *,
        title: str | None = None,
        content: str | None = None,
        category: str | None = None,
    ) -> Note | None:
        SettingsService.validate_user_id(user_id)
        self._validate_id(note_id)
        current = self.repository.get(user_id, note_id)
        if current is None:
            return None
        if title is None and content is None and category is None:
            raise ValueError("حداقل یک بخش از یادداشت را برای ویرایش بفرست.")
        values = self._validate_fields(
            title if title is not None else current.title,
            content if content is not None else current.content,
            category if category is not None else current.category,
        )
        return self.repository.update(user_id, note_id, *values)

    def delete_note(self, user_id: int, note_id: int) -> bool:
        SettingsService.validate_user_id(user_id)
        self._validate_id(note_id)
        return self.repository.delete(user_id, note_id)
