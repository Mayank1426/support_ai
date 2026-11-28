"""
SupportDeskAI - Automated Tests: Gemini LLM Grounding Service
-------------------------------------------------------------
Tests 18 to 24:
18. Successful response generation using mocked SDK.
19. Missing API key handling.
20. API error handling.
21. Timeout handling.
22. Empty response handling.
23. Grounding instructions included in the request.
24. No unnecessary customer personal information sent.

Uses mocked Gemini client to avoid live API calls and costs during tests.
"""

import unittest
from unittest.mock import patch, MagicMock
from app import create_app
from app.services.llm_service import generate_grounded_response, GROUNDING_SYSTEM_INSTRUCTION


class TestGemini(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")

    @patch("app.services.llm_service.get_gemini_client")
    def test_18_successful_response_generation_mocked(self, mock_get_client):
        with self.app.app_context():
            mock_client = MagicMock()
            mock_response = MagicMock()
            mock_response.text = "Please update to app version 3.2.1 and clear your cache."
            mock_client.models.generate_content.return_value = mock_response
            mock_get_client.return_value = mock_client

            resp = generate_grounded_response(
                query="App crashes after update",
                retrieved_context="Clear application cache and upgrade to v3.2.1.",
                article_title="Post-Update App Crashes",
            )
            self.assertTrue(resp.success)
            self.assertEqual(resp.text, "Please update to app version 3.2.1 and clear your cache.")
            self.assertTrue(resp.is_grounded)

    @patch("app.services.llm_service.Config")
    def test_19_missing_api_key_handling(self, mock_config):
        with self.app.app_context():
            mock_config.GEMINI_API_KEY = ""
            resp = generate_grounded_response("query", "context")
            self.assertFalse(resp.success)
            self.assertIn("not configured", resp.error_message.lower())

    @patch("app.services.llm_service.get_gemini_client")
    def test_20_api_error_handling(self, mock_get_client):
        with self.app.app_context():
            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = Exception("Quota exceeded 429")
            mock_get_client.return_value = mock_client

            resp = generate_grounded_response("query", "context")
            self.assertFalse(resp.success)
            self.assertIn("Gemini API error", resp.error_message)

    @patch("app.services.llm_service.get_gemini_client")
    def test_21_timeout_handling(self, mock_get_client):
        with self.app.app_context():
            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = TimeoutError("Request timed out")
            mock_get_client.return_value = mock_client

            resp = generate_grounded_response("query", "context")
            self.assertFalse(resp.success)
            self.assertIn("TimeoutError", resp.error_message)

    @patch("app.services.llm_service.get_gemini_client")
    def test_22_empty_response_handling(self, mock_get_client):
        with self.app.app_context():
            mock_client = MagicMock()
            mock_response = MagicMock()
            mock_response.text = ""  # Empty string returned from model
            mock_client.models.generate_content.return_value = mock_response
            mock_get_client.return_value = mock_client

            resp = generate_grounded_response("query", "context")
            self.assertFalse(resp.success)
            self.assertIn("Empty response", resp.error_message)

    @patch("app.services.llm_service.get_gemini_client")
    def test_23_grounding_instructions_included_in_request(self, mock_get_client):
        with self.app.app_context():
            mock_client = MagicMock()
            mock_response = MagicMock()
            mock_response.text = "Grounded response"
            mock_client.models.generate_content.return_value = mock_response
            mock_get_client.return_value = mock_client

            generate_grounded_response("query", "context", "Title")

            # Verify call arguments
            call_kwargs = mock_client.models.generate_content.call_args.kwargs
            config = call_kwargs.get("config")
            self.assertIsNotNone(config)
            self.assertIn("Answer the customer's question using ONLY the provided Knowledge-Base context", config.system_instruction)

    @patch("app.services.llm_service.get_gemini_client")
    def test_24_no_unnecessary_customer_pii_sent(self, mock_get_client):
        with self.app.app_context():
            mock_client = MagicMock()
            mock_response = MagicMock()
            mock_response.text = "Answer"
            mock_client.models.generate_content.return_value = mock_response
            mock_get_client.return_value = mock_client

            generate_grounded_response(
                query="How to reset password?",
                retrieved_context="Use security settings to reset password.",
                article_title="Password Reset",
            )

            call_kwargs = mock_client.models.generate_content.call_args.kwargs
            prompt_content = call_kwargs.get("contents")
            # Verify customer email or sensitive tokens are not inadvertently embedded
            self.assertNotIn("password_hash", prompt_content)
            self.assertNotIn("csrf_token", prompt_content)


if __name__ == "__main__":
    unittest.main()
