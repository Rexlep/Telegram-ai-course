"""Tests for bounded Gemini tool calling and user-scoped agent tools."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from agent.agent import Agent
from bot.handlers.ai_chat import _handle_agent_confirmation, handle_text_message
from database.connection import initialize_database
from database.conversation_repository import ConversationRepository
from database.memory_repository import MemoryRepository
from database.task_repository import TaskRepository
from services.memory_extractor import MemoryExtractor
from services.memory_retriever import MemoryRetriever
from services.memory_service import MemoryService
from services.task_service import TaskService


def _function_call(
    name: str, arguments: dict, call_id: str = "call-1"
) -> SimpleNamespace:
    return SimpleNamespace(
        type="function_call",
        id=call_id,
        name=name,
        arguments=arguments,
    )


def _interaction(
    *,
    interaction_id: str = "interaction-1",
    calls: list[SimpleNamespace] | None = None,
    text: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=interaction_id,
        steps=calls or [],
        output_text=text,
    )


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "assistant.db"
        initialize_database(self.database_path)
        self.task_service = TaskService(TaskRepository(self.database_path))
        self.memory_repository = MemoryRepository(self.database_path)
        self.memory_retriever = MemoryRetriever(self.memory_repository)
        self.memory_service = MemoryService(
            self.memory_repository,
            MemoryExtractor(Mock()),
            self.memory_retriever,
        )
        self.conversations = ConversationRepository(self.database_path)
        self.client = Mock()
        self.client.is_configured = True
        self.client.model = "test-model"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _agent(self, max_iterations: int = 5) -> Agent:
        return Agent(
            self.client,
            self.conversations,
            self.memory_retriever,
            self.task_service,
            self.memory_service,
            max_history_messages=12,
            max_iterations=max_iterations,
        )

    async def test_answers_directly_without_executing_a_tool(self) -> None:
        self.client.start_agent_interaction.return_value = _interaction(
            text="A direct answer."
        )

        result = await self._agent().run(101, "What is a task manager?")

        self.assertEqual(result.text, "A direct answer.")
        self.client.continue_agent_interaction.assert_not_called()
        declarations = self.client.start_agent_interaction.call_args.args[1]
        self.assertIn("create_task", {item["name"] for item in declarations})
        self.assertTrue(
            all(
                "user_id" not in item["parameters"].get("properties", {})
                for item in declarations
            )
        )

    async def test_executes_task_tool_and_returns_result_to_gemini(self) -> None:
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call(
                    "create_task",
                    {"title": "Prepare project", "due_date": "2026-12-10"},
                )
            ]
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="Task #1 was created for tomorrow.",
        )

        result = await self._agent().run(101, "Create a task for tomorrow.")

        self.assertEqual(result.text, "Task #1 was created for tomorrow.")
        tasks = self.task_service.list_tasks(101)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].title, "Prepare project")
        continuation = self.client.continue_agent_interaction.call_args.args
        self.assertEqual(continuation[0], "interaction-1")
        self.assertEqual(continuation[1][0]["type"], "function_result")
        self.assertEqual(continuation[1][0]["name"], "create_task")
        self.assertEqual(
            continuation[1][0]["result"]["task"]["title"],
            "Prepare project",
        )

    async def test_executes_multiple_tools_from_one_model_response(self) -> None:
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call(
                    "create_task",
                    {"title": "Prepare project"},
                    "call-create",
                ),
                _function_call(
                    "list_tasks",
                    {"status": "all"},
                    "call-list",
                ),
            ]
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="The task was created and is in your list.",
        )

        result = await self._agent().run(101, "Create and list a task.")

        self.assertEqual(result.text, "The task was created and is in your list.")
        function_results = self.client.continue_agent_interaction.call_args.args[1]
        self.assertEqual(
            [item["call_id"] for item in function_results],
            ["call-create", "call-list"],
        )
        self.assertEqual(function_results[1]["result"]["total"], 1)

    async def test_tool_loop_stops_at_configured_iteration_limit(self) -> None:
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call("create_task", {"title": "First action"})
            ]
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            calls=[_function_call("list_tasks", {"status": "pending"}, "call-2")],
        )

        result = await self._agent(max_iterations=2).run(
            101, "Create a task and list pending tasks."
        )

        self.assertIn("سقف مراحل", result.text)
        self.assertEqual(self.client.continue_agent_interaction.call_count, 1)
        self.assertEqual(len(self.task_service.list_tasks(101)), 1)

    async def test_task_deletion_requires_confirmation_and_can_be_cancelled(self) -> None:
        task = self.task_service.create_task(101, "Keep this task")
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call("delete_task", {"task_id": task.id})
            ]
        )

        result = await self._agent().run(101, "Delete my task.")

        self.assertIsNone(result.text)
        self.assertEqual(result.confirmation.call.name, "delete_task")
        self.assertIsNotNone(self.task_service.get_task(101, task.id))
        self.client.continue_agent_interaction.assert_not_called()

        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="The task was kept.",
        )
        cancelled = await self._agent().confirm(
            101, result.confirmation, approved=False
        )
        self.assertEqual(cancelled.text, "The task was kept.")
        self.assertIsNotNone(self.task_service.get_task(101, task.id))
        tool_result = self.client.continue_agent_interaction.call_args.args[1][0]
        self.assertEqual(tool_result["result"], {"cancelled_by_user": True})

    async def test_confirmed_task_deletion_executes_for_current_user(self) -> None:
        task = self.task_service.create_task(101, "Delete after approval")
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call("delete_task", {"task_id": task.id})
            ]
        )
        pending = await self._agent().run(101, "Delete task one.")
        self.assertIsNotNone(pending.confirmation)
        self.assertIsNotNone(self.task_service.get_task(101, task.id))

        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="The task was deleted.",
        )
        completed = await self._agent().confirm(
            101, pending.confirmation, approved=True
        )

        self.assertEqual(completed.text, "The task was deleted.")
        self.assertIsNone(self.task_service.get_task(101, task.id))

    async def test_telegram_handler_gates_delete_with_inline_confirmation(self) -> None:
        task = self.task_service.create_task(101, "Delete only after approval")
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call("delete_task", {"task_id": task.id})
            ]
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="The task was deleted after your approval.",
        )
        pending_message = SimpleNamespace(edit_text=AsyncMock())
        telegram_message = SimpleNamespace(
            text="Delete my task.",
            chat_id=101,
            reply_text=AsyncMock(return_value=pending_message),
        )
        agent = self._agent()
        context = SimpleNamespace(
            application=SimpleNamespace(
                bot_data={
                    "agent": agent,
                    "memory_service": self.memory_service,
                }
            ),
            user_data={},
            bot=SimpleNamespace(send_chat_action=AsyncMock()),
        )
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=101),
            effective_message=telegram_message,
        )

        await handle_text_message(update, context)

        self.assertIsNotNone(self.task_service.get_task(101, task.id))
        pending_message.edit_text.assert_awaited_once()
        markup = pending_message.edit_text.await_args.kwargs["reply_markup"]
        callback_data = markup.inline_keyboard[0][0].callback_data
        self.assertTrue(callback_data.startswith("agent:approve:"))
        self.client.continue_agent_interaction.assert_not_called()

        query = SimpleNamespace(
            data=callback_data,
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
            message=SimpleNamespace(chat_id=101),
        )
        callback_update = SimpleNamespace(
            callback_query=query,
            effective_user=SimpleNamespace(id=101),
            effective_message=query.message,
        )
        await _handle_agent_confirmation(callback_update, context)

        query.answer.assert_awaited_once()
        self.assertIsNone(self.task_service.get_task(101, task.id))
        query.edit_message_text.assert_awaited_once_with(
            "The task was deleted after your approval."
        )

    async def test_memory_tools_save_search_update_and_list(self) -> None:
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call(
                    "save_memory",
                    {
                        "category": "skills",
                        "key": "programming_language",
                        "value": "Python",
                    },
                    "call-save",
                ),
                _function_call(
                    "search_memory",
                    {"query": "programming language"},
                    "call-search",
                ),
                _function_call(
                    "list_memories",
                    {"category": "skills"},
                    "call-list",
                ),
            ]
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="I saved and found Python in your skills.",
        )

        result = await self._agent().run(101, "Remember that I know Python.")

        self.assertIn("saved and found", result.text)
        function_results = self.client.continue_agent_interaction.call_args.args[1]
        self.assertTrue(function_results[0]["result"]["saved"])
        self.assertEqual(
            function_results[1]["result"]["memories"][0]["value"], "Python"
        )
        self.assertEqual(
            function_results[2]["result"]["memories"][0]["key"],
            "programming_language",
        )

        memory = self.memory_repository.list_memories(101)[0]
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call(
                    "update_memory",
                    {"memory_id": memory.id, "new_value": "Python and Rust"},
                )
            ]
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-3",
            text="I updated your skill.",
        )
        updated = await self._agent().run(101, "Update my skill.")
        self.assertEqual(updated.text, "I updated your skill.")
        self.assertEqual(
            self.memory_repository.get_memory(101, memory.id).value,
            "Python and Rust",
        )

    async def test_memory_deletion_requires_confirmation(self) -> None:
        memory = self.memory_repository.save_memory(
            101, "skills", "programming_language", "Python", "manual", 1.0
        ).memory
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call("delete_memory", {"memory_id": memory.id})
            ]
        )

        result = await self._agent().run(101, "Forget my programming language.")

        self.assertEqual(result.confirmation.call.name, "delete_memory")
        self.assertIsNotNone(self.memory_repository.get_memory(101, memory.id))
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="Memory deleted.",
        )
        await self._agent().confirm(101, result.confirmation, approved=True)
        self.assertIsNone(self.memory_repository.get_memory(101, memory.id))

    async def test_tools_are_scoped_to_user_and_reject_forged_identity(self) -> None:
        task = self.task_service.create_task(202, "Private task")
        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call(
                    "get_task_details",
                    {"task_id": task.id},
                )
            ]
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="No task found.",
        )
        await self._agent().run(101, "Show task details.")
        result = self.client.continue_agent_interaction.call_args.args[1][0]["result"]
        self.assertEqual(result, {"found": False})

        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call(
                    "create_task",
                    {"title": "Forged", "user_id": 202},
                )
            ]
        )
        self.client.continue_agent_interaction.reset_mock()
        rejected = await self._agent().run(101, "Create a task.")
        self.assertIn("پارامتر ناشناخته", rejected.text)
        self.client.continue_agent_interaction.assert_not_called()
        self.assertEqual(self.task_service.count_tasks(202), 1)
        self.assertEqual(self.task_service.count_tasks(101), 0)

    async def test_unknown_tool_invalid_arguments_and_service_errors_are_controlled(
        self,
    ) -> None:
        agent = self._agent()
        for name, arguments in (
            ("run_sql", {}),
            ("create_task", {"title": "Bad", "user_id": 202}),
            ("create_task", {"title": ""}),
        ):
            with self.subTest(name=name, arguments=arguments):
                self.client.start_agent_interaction.return_value = _interaction(
                    calls=[_function_call(name, arguments)]
                )
                self.client.continue_agent_interaction.reset_mock()
                result = await agent.run(101, "Invalid tool call.")
                self.assertTrue(result.text)
                self.client.continue_agent_interaction.assert_not_called()
        self.assertEqual(self.task_service.count_tasks(101), 0)

        self.client.start_agent_interaction.return_value = _interaction(
            calls=[
                _function_call("create_task", {"title": "Database failure"})
            ]
        )
        self.task_service.create_task = Mock(
            side_effect=sqlite3.OperationalError("private database detail")
        )
        self.client.continue_agent_interaction.return_value = _interaction(
            interaction_id="interaction-2",
            text="I could not create the task.",
        )
        result = await agent.run(101, "Create a task.")
        self.assertEqual(result.text, "I could not create the task.")
        function_result = self.client.continue_agent_interaction.call_args.args[1][0]
        self.assertEqual(
            function_result["result"]["error"],
            "عملیات پایگاه داده انجام نشد.",
        )
        self.assertNotIn("private database detail", str(function_result))


if __name__ == "__main__":
    unittest.main()
