"""Validation and business rules for personal task management."""

from datetime import date

from database.task_repository import Task, TaskRepository


class TaskService:
    """Apply task validation and ownership-aware operations."""

    def __init__(self, repository: TaskRepository) -> None:
        self.repository = repository

    @staticmethod
    def _validate_user_id(user_id: int) -> None:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("شناسه کاربر معتبر نیست.")

    @staticmethod
    def _validate_task_id(task_id: int) -> None:
        if isinstance(task_id, bool) or not isinstance(task_id, int) or task_id <= 0:
            raise ValueError("شناسه وظیفه باید یک عدد صحیح مثبت باشد.")

    @staticmethod
    def validate_title(title: str) -> str:
        """Return a normalized, non-empty title within the supported size."""
        normalized = title.strip()
        if not normalized:
            raise ValueError("عنوان وظیفه نمی‌تواند خالی باشد.")
        if len(normalized) > 200:
            raise ValueError("عنوان وظیفه نباید بیشتر از ۲۰۰ نویسه باشد.")
        return normalized

    @staticmethod
    def validate_due_date(due_date: str | None) -> str | None:
        """Validate and normalize an optional ISO-8601 calendar date."""
        if due_date is None or not due_date.strip():
            return None
        normalized = due_date.strip()
        try:
            parsed_date = date.fromisoformat(normalized)
        except ValueError as error:
            raise ValueError("تاریخ باید با قالب YYYY-MM-DD وارد شود.") from error
        if parsed_date.isoformat() != normalized:
            raise ValueError("تاریخ باید با قالب YYYY-MM-DD وارد شود.")
        return normalized

    def create_task(
        self,
        user_id: int,
        title: str,
        description: str = "",
        due_date: str | None = None,
    ) -> Task:
        self._validate_user_id(user_id)
        normalized_title = self.validate_title(title)
        normalized_description = description.strip()
        if len(normalized_description) > 2000:
            raise ValueError("توضیحات نباید بیشتر از ۲۰۰۰ نویسه باشد.")
        normalized_due_date = self.validate_due_date(due_date)
        return self.repository.create_task(
            user_id,
            normalized_title,
            normalized_description,
            normalized_due_date,
        )

    def get_task(self, user_id: int, task_id: int) -> Task | None:
        self._validate_user_id(user_id)
        self._validate_task_id(task_id)
        return self.repository.get_task(user_id, task_id)

    def list_tasks(
        self,
        user_id: int,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Task]:
        self._validate_user_id(user_id)
        if status not in (None, "pending", "completed"):
            raise ValueError("وضعیت وظیفه معتبر نیست.")
        if limit is not None and (isinstance(limit, bool) or limit <= 0):
            raise ValueError("اندازه صفحه باید مثبت باشد.")
        if isinstance(offset, bool) or offset < 0:
            raise ValueError("شماره صفحه معتبر نیست.")
        return self.repository.list_tasks(user_id, status, limit, offset)

    def count_tasks(self, user_id: int, status: str | None = None) -> int:
        self._validate_user_id(user_id)
        if status not in (None, "pending", "completed"):
            raise ValueError("وضعیت وظیفه معتبر نیست.")
        return self.repository.count_tasks(user_id, status)

    def complete_task(self, user_id: int, task_id: int) -> bool:
        self._validate_user_id(user_id)
        self._validate_task_id(task_id)
        return self.repository.complete_task(user_id, task_id)

    def delete_task(self, user_id: int, task_id: int) -> bool:
        self._validate_user_id(user_id)
        self._validate_task_id(task_id)
        return self.repository.delete_task(user_id, task_id)
