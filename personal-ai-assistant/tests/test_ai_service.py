"""Tests for AI conversation history, memory context, and response splitting."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from bot.handlers.ai_chat import new_chat, split_telegram_message
from bot.handlers.memory import _handle_memory_callback
from database.connection import initialize_database
from database.conversation_repository import ConversationRepository
from database.memory_repository import MemoryRepository
from integrations.gemini_client import GeminiNotConfiguredError, GeminiRateLimitError
from services.ai_service import AIInputTooLongError, AIService, EmptyAIResponseError
from services.memory_retriever import MemoryRetriever


class AIServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "assistant.db"
        initialize_database(self.database_path)
        self.conversations = ConversationRepository(self.database_path)
        self.memories = MemoryRepository(self.database_path)
        self.client = Mock()
        self.client.model = "test-model"
        self.client.is_configured = True
        self.client.generate_reply.return_value = "A helpful answer"
        self.service = AIService(
            self.client,
            self.conversations,
            MemoryRetriever(self.memories),
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    async def test_sends_message_and_returns_model_response(self) -> None:
        response = await self.service.chat(101, "Hello")
        self.assertEqual(response, "A helpful answer")
        self.client.generate_reply.assert_called_once()
        messages, instruction = self.client.generate_reply.call_args.args
        self.assertEqual(messages, [("user", "Hello")])
        self.assertIn("دستیار هوشمند شخصی", instruction)
        self.assertIn("هیچ اطلاعات مرتبطی", instruction)

    async def test_history_is_persistent_and_isolated_between_users(self) -> None:
        await self.service.chat(101, "My name is Sara")
        await self.service.chat(202, "Hello")
        restarted_service = AIService(
            self.client,
            ConversationRepository(self.database_path),
            MemoryRetriever(self.memories),
        )

        await restarted_service.chat(101, "Do you remember my name?")
        messages = self.client.generate_reply.call_args_list[-1].args[0]
        self.assertEqual(
            messages,
            [
                ("user", "My name is Sara"),
                ("model", "A helpful answer"),
                ("user", "Do you remember my name?"),
            ],
        )
        self.assertEqual(
            [
                item.content
                for item in self.conversations.get_recent_messages(202, 12)
            ],
            ["Hello", "A helpful answer"],
        )

    async def test_retrieves_relevant_memory_without_unrelated_records(self) -> None:
        self.memories.save_memory(
            101, "skills", "programming_language", "Python", "manual", 1.0
        )
        self.memories.save_memory(
            101, "interests", "hobby", "Hiking", "manual", 1.0
        )

        await self.service.chat(101, "What programming language do I know?")
        instruction = self.client.generate_reply.call_args.args[1]
        self.assertIn("Python", instruction)
        self.assertNotIn("Hiking", instruction)
        self.assertIn("فقط از همین موارد مرتبط", instruction)

    async def test_newchat_confirmation_clears_only_history(self) -> None:
        await self.service.chat(101, "First user")
        await self.service.chat(202, "Second user")
        self.memories.save_memory(
            101, "skills", "programming_language", "Python", "manual", 1.0
        )
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=101),
            effective_message=SimpleNamespace(reply_text=AsyncMock()),
        )
        context = SimpleNamespace(
            application=SimpleNamespace(bot_data={"ai_service": self.service})
        )
        await new_chat(update, context)

        markup = update.effective_message.reply_text.await_args.kwargs["reply_markup"]
        self.assertEqual(
            markup.inline_keyboard[0][0].callback_data,
            "memory:history_yes",
        )
        self.assertEqual(len(self.conversations.get_recent_messages(101, 12)), 2)

        query = SimpleNamespace(
            data="memory:history_yes",
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
        )
        await _handle_memory_callback(
            SimpleNamespace(
                callback_query=query,
                effective_user=SimpleNamespace(id=101),
            ),
            context,
        )

        self.assertEqual(self.conversations.get_recent_messages(101, 12), [])
        self.assertEqual(
            len(self.conversations.get_recent_messages(202, 12)),
            2,
        )
        self.assertEqual(self.memories.list_memories(101)[0].value, "Python")
        update.effective_message.reply_text.assert_awaited_once()
        query.answer.assert_awaited_once()

    async def test_api_errors_are_propagated_without_storing_failed_turn(self) -> None:
        self.client.generate_reply.side_effect = GeminiRateLimitError()
        with self.assertRaises(GeminiRateLimitError):
            await self.service.chat(101, "Please answer")
        self.assertEqual(self.conversations.get_recent_messages(101, 12), [])

    async def test_empty_model_response_is_rejected(self) -> None:
        self.client.generate_reply.return_value = "   "
        with self.assertRaises(EmptyAIResponseError):
            await self.service.chat(101, "Hello")
        self.assertEqual(self.conversations.get_recent_messages(101, 12), [])

    async def test_sensitive_turn_is_not_persisted_in_conversation_history(self) -> None:
        response = await self.service.chat(101, "My password is secret123")
        self.assertEqual(response, "A helpful answer")
        self.assertEqual(self.conversations.get_recent_messages(101, 12), [])

    async def test_missing_api_key_and_oversized_input_are_reported(self) -> None:
        self.client.is_configured = False
        with self.assertRaises(GeminiNotConfiguredError):
            await self.service.chat(101, "Hello")
        self.client.is_configured = True
        with self.assertRaises(AIInputTooLongError):
            await self.service.chat(101, "x" * 8001)

    async def test_conversation_history_is_trimmed_to_configured_limit(self) -> None:
        service = AIService(
            self.client,
            self.conversations,
            MemoryRetriever(self.memories),
            max_history_messages=4,
        )
        await service.chat(101, "one")
        await service.chat(101, "two")
        await service.chat(101, "three")
        self.assertEqual(
            [
                (item.role, item.content)
                for item in self.conversations.get_recent_messages(101, 10)
            ],
            [
                ("user", "two"),
                ("model", "A helpful answer"),
                ("user", "three"),
                ("model", "A helpful answer"),
            ],
        )


class TelegramMessageSplitTests(unittest.TestCase):
    def test_long_text_splits_at_word_boundaries_within_limit(self) -> None:
        text = ("A useful answer with words. " * 20).strip()
        chunks = split_telegram_message(text, max_length=50)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(0 < len(chunk) <= 50 for chunk in chunks))
        self.assertEqual(" ".join(chunks), text)

    def test_long_unbroken_text_is_split_and_empty_text_is_ignored(self) -> None:
        chunks = split_telegram_message("x" * 25, max_length=10)
        self.assertEqual(chunks, ["x" * 10, "x" * 10, "x" * 5])
        self.assertEqual(split_telegram_message("  "), [])


if __name__ == "__main__":
    unittest.main()
