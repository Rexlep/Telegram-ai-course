"""Tests for the Google Gen AI SDK adapter without network access."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from google.genai import errors

from integrations.gemini_client import (
    GeminiAuthenticationError,
    GeminiClient,
    GeminiNetworkError,
    GeminiNotConfiguredError,
    GeminiRateLimitError,
    GeminiTimeoutError,
)


class GeminiClientTests(unittest.TestCase):
    @patch("integrations.gemini_client.genai.Client")
    def test_sends_conversation_and_system_instruction_to_sdk(
        self, client_factory
    ) -> None:
        sdk_client = client_factory.return_value
        sdk_client.models.generate_content.return_value = SimpleNamespace(
            text="A Gemini response"
        )
        client = GeminiClient("test-api-key", "test-model", timeout_ms=1000)

        response = client.generate_reply(
            [("user", "Hello"), ("model", "Hi"), ("user", "How are you?")],
            "Be helpful.",
        )

        self.assertEqual(response, "A Gemini response")
        client_factory.assert_called_once()
        request = sdk_client.models.generate_content.call_args.kwargs
        self.assertEqual(request["model"], "test-model")
        self.assertEqual(
            [content.role for content in request["contents"]],
            ["user", "model", "user"],
        )
        self.assertEqual(
            request["config"].system_instruction,
            "Be helpful.",
        )

    @patch("integrations.gemini_client.genai.Client")
    def test_function_calling_uses_interactions_api_and_registered_schemas(
        self, client_factory
    ) -> None:
        sdk_client = client_factory.return_value
        interaction = SimpleNamespace(id="interaction-1")
        sdk_client.interactions.create.return_value = interaction
        client = GeminiClient("test-api-key", "test-model", timeout_ms=1000)
        input_steps = [{"type": "user_input", "content": [{"type": "text", "text": "Hi"}]}]
        tools = [
            {
                "type": "function",
                "name": "list_tasks",
                "description": "List tasks.",
                "parameters": {
                    "type": "object",
                    "properties": {"status": {"type": "string"}},
                    "required": ["status"],
                },
            }
        ]

        response = client.start_agent_interaction(
            input_steps, tools, "Use tools when needed."
        )

        self.assertIs(response, interaction)
        sdk_client.interactions.create.assert_called_once_with(
            model="test-model",
            input=input_steps,
            tools=tools,
            system_instruction="Use tools when needed.",
            store=True,
        )

    @patch("integrations.gemini_client.genai.Client")
    def test_function_results_continue_the_existing_interaction(
        self, client_factory
    ) -> None:
        sdk_client = client_factory.return_value
        client = GeminiClient("test-api-key", "test-model")
        function_results = [
            {
                "type": "function_result",
                "call_id": "call-1",
                "name": "list_tasks",
                "result": {"tasks": []},
            }
        ]
        tools = [{"type": "function", "name": "list_tasks"}]

        client.continue_agent_interaction(
            "interaction-1",
            function_results,
            tools,
            "Use tools when needed.",
        )

        sdk_client.interactions.create.assert_called_once_with(
            model="test-model",
            previous_interaction_id="interaction-1",
            input=function_results,
            tools=tools,
            system_instruction="Use tools when needed.",
            store=True,
        )

    def test_missing_api_key_is_reported_without_sdk_request(self) -> None:
        client = GeminiClient(None, "test-model")
        with self.assertRaises(GeminiNotConfiguredError):
            client.generate_reply([("user", "Hello")], "Be helpful.")
        with self.assertRaises(GeminiNotConfiguredError):
            client.start_agent_interaction([], [], "Be helpful.")

    @patch("integrations.gemini_client.genai.Client")
    def test_rate_limit_and_invalid_key_errors_are_sanitized(
        self, client_factory
    ) -> None:
        sdk_client = client_factory.return_value
        rate_limit = errors.APIError(
            code=429,
            response_json={
                "error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}
            },
        )
        sdk_client.models.generate_content.side_effect = rate_limit
        client = GeminiClient("test-api-key", "test-model")
        with self.assertRaises(GeminiRateLimitError) as rate_error:
            client.generate_reply([("user", "Hello")], "Be helpful.")
        self.assertNotIn("test-api-key", str(rate_error.exception))

        invalid_key = errors.APIError(
            code=400,
            response_json={
                "error": {
                    "code": 400,
                    "message": "API key not valid. Please pass a valid API key.",
                    "status": "INVALID_ARGUMENT",
                }
            },
        )
        sdk_client.models.generate_content.side_effect = invalid_key
        with self.assertRaises(GeminiAuthenticationError) as auth_error:
            client.generate_reply([("user", "Hello")], "Be helpful.")
        self.assertNotIn("test-api-key", str(auth_error.exception))

    @patch("integrations.gemini_client.genai.Client")
    def test_timeout_and_network_errors_are_reported(self, client_factory) -> None:
        sdk_client = client_factory.return_value
        client = GeminiClient("test-api-key", "test-model")

        sdk_client.models.generate_content.side_effect = TimeoutError()
        with self.assertRaises(GeminiTimeoutError):
            client.generate_reply([("user", "Hello")], "Be helpful.")

        class ConnectError(Exception):
            pass

        sdk_client.models.generate_content.side_effect = ConnectError()
        with self.assertRaises(GeminiNetworkError):
            client.generate_reply([("user", "Hello")], "Be helpful.")


if __name__ == "__main__":
    unittest.main()
