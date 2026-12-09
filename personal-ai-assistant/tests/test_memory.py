"""Tests for persistent memory, extraction, retrieval, and additive migration."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from database.connection import get_connection, initialize_database
from database.conversation_repository import ConversationRepository
from database.memory_repository import MemoryRepository
from services.memory_extractor import MemoryExtractor
from services.memory_retriever import MemoryRetriever
from services.memory_service import MemoryService


class MemoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "assistant.db"
        initialize_database(self.database_path)
        self.repository = MemoryRepository(self.database_path)
        self.client = Mock()
        self.extractor = MemoryExtractor(self.client)
        self.service = MemoryService(self.repository, self.extractor)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    async def test_extracts_valid_facts_and_saves_them(self) -> None:
        message = "I am a Python developer and I work on AI projects."
        self.client.generate_reply.return_value = json.dumps(
            {
                "memories": [
                    {
                        "category": "skills",
                        "key": "programming_language",
                        "value": "Python",
                        "evidence": "Python developer",
                        "confidence": 0.96,
                    },
                    {
                        "category": "interests",
                        "key": "work_field",
                        "value": "Artificial Intelligence",
                        "evidence": "AI projects",
                        "confidence": 0.91,
                    },
                ]
            }
        )

        result = await self.service.extract_and_save(101, message, "conversation")

        self.assertEqual(len(result.created), 2)
        self.assertEqual(
            {(item.category, item.key, item.value) for item in result.created},
            {
                ("skills", "programming_language", "Python"),
                ("interests", "work_field", "Artificial Intelligence"),
            },
        )
        self.assertEqual(
            self.client.generate_reply.call_args.args[0], [("user", message)]
        )

    async def test_invalid_json_and_sensitive_or_unverified_data_are_ignored(self) -> None:
        self.client.generate_reply.return_value = "not json"
        result = await self.service.extractor.extract("I like Python.")
        self.assertEqual(result, [])

        self.client.generate_reply.return_value = json.dumps(
            {
                "memories": [
                    {
                        "category": "skills",
                        "key": "programming_language",
                        "value": "Python",
                        "evidence": "not in original message",
                        "confidence": 0.99,
                    }
                ]
            }
        )
        self.assertEqual(
            await self.service.extractor.extract("I like JavaScript."),
            [],
        )

        self.client.generate_reply.reset_mock()
        self.assertEqual(
            await self.service.extractor.extract(
                "My password is not safe to remember."
            ),
            [],
        )
        self.client.generate_reply.assert_not_called()

    async def test_duplicate_is_skipped_and_conflict_waits_for_explicit_update(self) -> None:
        message = "I work with Python."
        first_candidate = {
            "category": "skills",
            "key": "programming_language",
            "value": "Python",
            "evidence": "Python",
            "confidence": 0.95,
        }
        self.client.generate_reply.return_value = json.dumps(
            {"memories": [first_candidate]}
        )
        first = await self.service.extract_and_save(101, message, "conversation")
        duplicate = await self.service.extract_and_save(101, message, "conversation")
        self.assertEqual(first.created[0].value, "Python")
        self.assertEqual(duplicate.duplicates[0].value, "Python")
        self.assertEqual(duplicate.created, ())

        changed_candidate = dict(first_candidate, value="Java", evidence="Java")
        self.client.generate_reply.return_value = json.dumps(
            {"memories": [changed_candidate]}
        )
        conflict = await self.service.extract_and_save(
            101, "I work with Java.", "conversation"
        )
        self.assertEqual(conflict.conflicts[0].existing.value, "Python")
        self.assertEqual(self.repository.list_memories(101)[0].value, "Python")

        updated = await self.service.update_memory(
            101, conflict.conflicts[0].existing.id, "Java"
        )
        self.assertEqual(updated.value, "Java")

    async def test_memory_is_user_scoped_and_can_be_deleted(self) -> None:
        saved = self.repository.save_memory(
            101, "interests", "favorite_language", "Python", "manual", 1.0
        ).memory
        self.assertEqual(await self.service.list_memories(202), [])
        self.assertIsNone(await self.service.get_memory(202, saved.id))
        self.assertIsNone(await self.service.update_memory(202, saved.id, "Rust"))
        self.assertFalse(await self.service.delete_memory(202, saved.id))
        self.assertTrue(await self.service.delete_memory(101, saved.id))
        self.assertIsNone(await self.service.get_memory(101, saved.id))

    async def test_clear_memory_and_history_are_independent(self) -> None:
        self.repository.save_memory(
            101, "skills", "programming_language", "Python", "manual", 1.0
        )
        conversations = ConversationRepository(self.database_path)
        conversations.add_turn(101, "Hello", "Hi", max_messages=12)

        self.assertEqual(await self.service.clear_memories(101), 1)
        self.assertEqual(conversations.get_recent_messages(101, 12)[0].content, "Hello")

        self.repository.save_memory(
            101, "skills", "programming_language", "Python", "manual", 1.0
        )
        self.assertEqual(conversations.clear_history(101), 2)
        self.assertEqual(conversations.get_recent_messages(101, 12), [])
        self.assertEqual(len(self.repository.list_memories(101)), 1)

    async def test_manual_edit_rejects_empty_or_sensitive_values(self) -> None:
        saved = self.repository.save_memory(
            101, "skills", "programming_language", "Python", "manual", 1.0
        ).memory
        for value in ("  ", "my password is secret"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                await self.service.update_memory(101, saved.id, value)
        self.assertEqual(self.repository.get_memory(101, saved.id).value, "Python")


class MemoryRetrieverTests(unittest.TestCase):
    def test_search_is_keyword_based_and_scoped_to_user(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "assistant.db"
            initialize_database(path)
            repository = MemoryRepository(path)
            repository.save_memory(
                101, "skills", "programming_language", "Python", "manual", 1.0
            )
            repository.save_memory(
                101, "interests", "hobby", "Hiking", "manual", 1.0
            )
            repository.save_memory(
                202, "skills", "programming_language", "Python", "manual", 1.0
            )
            retriever = MemoryRetriever(repository)

            relevant = retriever.retrieve(101, "What programming language do I know?")
            self.assertEqual([item.value for item in relevant], ["Python"])
            self.assertEqual(retriever.retrieve(202, "programming language")[0].user_id, 202)


class DatabaseMigrationTests(unittest.TestCase):
    def test_additive_migration_preserves_existing_task_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "assistant.db"
            initialize_database(path)
            with get_connection(path) as connection:
                connection.execute(
                    """
                    INSERT INTO tasks
                        (user_id, title, description, status, created_at, due_date)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (101, "Keep this task", "", "pending", "2026-01-01T00:00:00+00:00", None),
                )
                connection.commit()

            initialize_database(path)

            with get_connection(path) as connection:
                task = connection.execute(
                    "SELECT title FROM tasks WHERE user_id = ?", (101,)
                ).fetchone()
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
            self.assertEqual(task["title"], "Keep this task")
            self.assertTrue({"tasks", "memories", "conversation_history"} <= tables)


if __name__ == "__main__":
    unittest.main()
