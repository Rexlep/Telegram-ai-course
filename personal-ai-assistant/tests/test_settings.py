"""Tests for optional Gemini configuration."""

import os
import unittest
from unittest.mock import patch

from config.settings import (
    DEFAULT_CONVERSATION_HISTORY_LIMIT,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_MAX_AGENT_ITERATIONS,
    get_settings,
)


class SettingsTests(unittest.TestCase):
    def test_gemini_api_key_is_optional_and_model_is_environment_configurable(
        self,
    ) -> None:
        with patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": "test-telegram-token",
                "GEMINI_API_KEY": "",
                "GEMINI_MODEL": "",
                "CONVERSATION_HISTORY_LIMIT": "",
                "MAX_AGENT_ITERATIONS": str(DEFAULT_MAX_AGENT_ITERATIONS),
            },
        ):
            with self.assertRaises(ValueError):
                get_settings()

        with patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": "test-telegram-token",
                "GEMINI_API_KEY": "",
                "GEMINI_MODEL": "",
                "CONVERSATION_HISTORY_LIMIT": "12",
                "MAX_AGENT_ITERATIONS": str(DEFAULT_MAX_AGENT_ITERATIONS),
            },
        ):
            settings = get_settings()

        self.assertIsNone(settings.gemini_api_key)
        self.assertEqual(settings.gemini_model, DEFAULT_GEMINI_MODEL)
        self.assertEqual(
            settings.conversation_history_limit, DEFAULT_CONVERSATION_HISTORY_LIMIT
        )
        self.assertEqual(settings.max_agent_iterations, DEFAULT_MAX_AGENT_ITERATIONS)

        with patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": "test-telegram-token",
                "GEMINI_API_KEY": "test-gemini-api-key",
                "GEMINI_MODEL": "custom-gemini-model",
                "CONVERSATION_HISTORY_LIMIT": "20",
                "MAX_AGENT_ITERATIONS": "3",
            },
        ):
            configured_settings = get_settings()

        self.assertEqual(configured_settings.gemini_api_key, "test-gemini-api-key")
        self.assertEqual(configured_settings.gemini_model, "custom-gemini-model")
        self.assertEqual(configured_settings.conversation_history_limit, 20)
        self.assertEqual(configured_settings.max_agent_iterations, 3)

    def test_invalid_agent_iteration_limit_is_rejected(self) -> None:
        with patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": "test-telegram-token",
                "CONVERSATION_HISTORY_LIMIT": "12",
                "MAX_AGENT_ITERATIONS": "11",
            },
        ):
            with self.assertRaisesRegex(ValueError, "MAX_AGENT_ITERATIONS"):
                get_settings()


if __name__ == "__main__":
    unittest.main()
