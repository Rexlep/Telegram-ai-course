"""Tests for task persistence and business rules."""

import tempfile
import unittest
from pathlib import Path

from database.connection import initialize_database
from database.task_repository import TaskRepository
from services.task_service import TaskService


class TaskServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "assistant.db"
        initialize_database(self.database_path)
        self.service = TaskService(TaskRepository(self.database_path))

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_create_and_list_tasks_by_status(self) -> None:
        pending = self.service.create_task(101, "Buy groceries", "Milk", "2026-12-31")
        completed = self.service.create_task(101, "Read a book")
        self.assertEqual(pending.status, "pending")
        self.assertEqual(pending.due_date, "2026-12-31")
        self.assertTrue(self.service.complete_task(101, completed.id))
        self.assertEqual(
            [task.id for task in self.service.list_tasks(101)],
            [completed.id, pending.id],
        )
        self.assertEqual(
            [task.id for task in self.service.list_tasks(101, "pending")],
            [pending.id],
        )
        self.assertEqual(
            [task.id for task in self.service.list_tasks(101, "completed")],
            [completed.id],
        )

    def test_delete_task(self) -> None:
        task = self.service.create_task(101, "Delete me")
        self.assertTrue(self.service.delete_task(101, task.id))
        self.assertIsNone(self.service.get_task(101, task.id))
        self.assertFalse(self.service.delete_task(101, task.id))

    def test_user_cannot_access_another_users_task(self) -> None:
        task = self.service.create_task(101, "Private task")
        self.assertIsNone(self.service.get_task(202, task.id))
        self.assertFalse(self.service.complete_task(202, task.id))
        self.assertFalse(self.service.delete_task(202, task.id))
        self.assertIsNotNone(self.service.get_task(101, task.id))

    def test_invalid_task_ids_are_rejected(self) -> None:
        for task_id in (0, -1, "not-an-id"):
            with self.subTest(task_id=task_id):
                with self.assertRaises(ValueError):
                    self.service.get_task(101, task_id)

    def test_empty_title_and_invalid_due_date_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.service.create_task(101, "   ")
        with self.assertRaises(ValueError):
            self.service.create_task(101, "Task", due_date="31-12-2026")


if __name__ == "__main__":
    unittest.main()
