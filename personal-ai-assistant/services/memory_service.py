"""Validated long-term memory operations and conflict-safe writes."""

import asyncio
from dataclasses import dataclass
import re

from database.memory_repository import (
    Memory,
    MemoryRepository,
    MemorySaveResult,
    MemorySaveStatus,
)
from services.memory_extractor import (
    MEMORY_CATEGORIES,
    MemoryCandidate,
    MemoryExtractor,
)
from services.memory_retriever import MemoryRetriever


_KEY_FORMAT = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_ALLOWED_SOURCES = {"conversation", "manual"}


@dataclass(frozen=True)
class MemoryConflict:
    candidate: MemoryCandidate
    existing: Memory


@dataclass(frozen=True)
class MemoryBatchResult:
    created: tuple[Memory, ...]
    duplicates: tuple[Memory, ...]
    conflicts: tuple[MemoryConflict, ...]


class MemoryService:
    """Own memory validation, Gemini extraction, CRUD, and safe conflict handling."""

    def __init__(
        self,
        repository: MemoryRepository,
        extractor: MemoryExtractor,
        retriever: MemoryRetriever | None = None,
    ) -> None:
        self.repository = repository
        self.extractor = extractor
        self.retriever = retriever or MemoryRetriever(repository)

    @staticmethod
    def _validate_user_id(user_id: int) -> None:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("شناسه کاربر معتبر نیست.")

    def should_extract(self, message: str) -> bool:
        return self.extractor.should_extract(message)

    async def extract_and_save(
        self, user_id: int, message: str, source: str
    ) -> MemoryBatchResult:
        self._validate_user_id(user_id)
        if source not in _ALLOWED_SOURCES:
            raise ValueError("Invalid memory source.")
        candidates = await self.extractor.extract(message)
        created: list[Memory] = []
        duplicates: list[Memory] = []
        conflicts: list[MemoryConflict] = []
        for candidate in candidates:
            result = await asyncio.to_thread(
                self.repository.save_memory,
                user_id,
                candidate.category,
                candidate.key,
                candidate.value,
                source,
                candidate.confidence if source == "conversation" else 1.0,
            )
            if result.status == MemorySaveStatus.CREATED:
                created.append(result.memory)
            elif result.status == MemorySaveStatus.DUPLICATE:
                duplicates.append(result.memory)
            else:
                conflicts.append(MemoryConflict(candidate, result.memory))
        return MemoryBatchResult(
            tuple(created), tuple(duplicates), tuple(conflicts)
        )

    async def save_memory(
        self, user_id: int, category: str, key: str, value: str
    ) -> MemorySaveResult:
        self._validate_user_id(user_id)
        category = category.strip().casefold()
        normalized_key = key.strip().casefold()
        normalized_value = value.strip()
        if category not in MEMORY_CATEGORIES:
            raise ValueError("دسته‌بندی حافظه معتبر نیست.")
        if not _KEY_FORMAT.fullmatch(normalized_key):
            raise ValueError("کلید باید با قالب انگلیسی snake_case باشد.")
        if not normalized_value:
            raise ValueError("مقدار حافظه نمی‌تواند خالی باشد.")
        if len(normalized_value) > 500:
            raise ValueError("مقدار حافظه نباید بیشتر از ۵۰۰ نویسه باشد.")
        if self.extractor.is_sensitive(
            f"{category}\n{normalized_key}\n{normalized_value}"
        ):
            raise ValueError("ذخیره اطلاعات حساس مجاز نیست.")
        return await asyncio.to_thread(
            self.repository.save_memory,
            user_id,
            category,
            normalized_key,
            normalized_value,
            "manual",
            1.0,
        )

    async def list_memories(
        self,
        user_id: int,
        limit: int = 50,
        offset: int = 0,
        category: str | None = None,
    ) -> list[Memory]:
        self._validate_user_id(user_id)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 100
        ):
            raise ValueError("اندازه فهرست حافظه معتبر نیست.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("شماره صفحه حافظه معتبر نیست.")
        if category is not None and category not in MEMORY_CATEGORIES:
            raise ValueError("دسته‌بندی حافظه معتبر نیست.")
        return await asyncio.to_thread(
            self.repository.list_memories, user_id, limit, offset, category
        )

    async def search_memories(self, user_id: int, query: str) -> list[Memory]:
        self._validate_user_id(user_id)
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("عبارت جست‌وجو نمی‌تواند خالی باشد.")
        if len(normalized_query) > 1000:
            raise ValueError("عبارت جست‌وجو بیش از حد طولانی است.")
        return await asyncio.to_thread(
            self.retriever.retrieve, user_id, normalized_query
        )

    async def get_memory(self, user_id: int, memory_id: int) -> Memory | None:
        self._validate_user_id(user_id)
        self._validate_memory_id(memory_id)
        return await asyncio.to_thread(self.repository.get_memory, user_id, memory_id)

    @staticmethod
    def _validate_memory_id(memory_id: int) -> None:
        if (
            isinstance(memory_id, bool)
            or not isinstance(memory_id, int)
            or memory_id <= 0
        ):
            raise ValueError("شناسه حافظه باید یک عدد صحیح مثبت باشد.")

    async def update_memory(
        self, user_id: int, memory_id: int, value: str
    ) -> Memory | None:
        self._validate_user_id(user_id)
        self._validate_memory_id(memory_id)
        normalized = value.strip()
        if not normalized:
            raise ValueError("مقدار حافظه نمی‌تواند خالی باشد.")
        if len(normalized) > 500:
            raise ValueError("مقدار حافظه نباید بیشتر از ۵۰۰ نویسه باشد.")
        if self.extractor.is_sensitive(normalized):
            raise ValueError("ذخیره اطلاعات حساس مانند رمز یا اطلاعات بانکی مجاز نیست.")
        return await asyncio.to_thread(
            self.repository.update_memory, user_id, memory_id, normalized
        )

    async def delete_memory(self, user_id: int, memory_id: int) -> bool:
        self._validate_user_id(user_id)
        self._validate_memory_id(memory_id)
        return await asyncio.to_thread(
            self.repository.delete_memory, user_id, memory_id
        )

    async def clear_memories(self, user_id: int) -> int:
        self._validate_user_id(user_id)
        return await asyncio.to_thread(self.repository.clear_memories, user_id)
