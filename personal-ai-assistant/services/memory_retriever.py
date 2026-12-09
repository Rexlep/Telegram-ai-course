"""Simple user-scoped SQL retrieval for relevant long-term memories."""

import re

from database.memory_repository import Memory, MemoryRepository


_STOP_WORDS = {
    "about",
    "are",
    "can",
    "did",
    "does",
    "for",
    "from",
    "have",
    "how",
    "i",
    "is",
    "it",
    "know",
    "me",
    "my",
    "of",
    "tell",
    "the",
    "to",
    "what",
    "which",
    "who",
    "you",
    "your",
    "از",
    "با",
    "برای",
    "به",
    "چه",
    "چطور",
    "چگونه",
    "در",
    "را",
    "من",
    "منو",
    "می",
    "و",
    "یک",
}


class MemoryRetriever:
    """Retrieve a small, keyword-matched subset; semantic search can replace it."""

    def __init__(self, repository: MemoryRepository, limit: int = 5) -> None:
        self.repository = repository
        self.limit = limit

    @staticmethod
    def _terms(query: str) -> list[str]:
        normalized = query.casefold().replace("ي", "ی").replace("ك", "ک")
        terms = [
            term
            for term in re.findall(r"\w+", normalized, flags=re.UNICODE)
            if len(term) > 1 and term not in _STOP_WORDS
        ]
        return list(dict.fromkeys(terms))[:8]

    def retrieve(self, user_id: int, query: str) -> list[Memory]:
        return self.repository.search_memories(
            user_id, self._terms(query), limit=self.limit
        )
