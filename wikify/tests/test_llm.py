# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
import os
from unittest.mock import MagicMock, Mock, patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from wikify.engine import llm, settings
from wikify.errors import KeyRejectedError, reader_message


def response(status, body=None, reason="Not Found"):
	resp = MagicMock(ok=status < 400, status_code=status, reason=reason)
	resp.json.side_effect = (lambda: body) if body is not None else ValueError
	return resp


class TestChatCompletionErrors(IntegrationTestCase):
	def call(self, resp):
		with (
			patch("wikify.engine.llm.settings.openrouter_key", return_value="key"),
			patch("wikify.engine.llm.claude_cli.is_enabled", return_value=False),
			patch("wikify.engine.llm.requests.post", return_value=resp),
			patch("wikify.engine.llm.time.sleep"),
			self.assertRaises(requests.HTTPError) as caught,
		):
			llm.chat_completion("gone/model", [{"role": "user", "content": "hi"}])
		return str(caught.exception)

	def test_error_names_the_model_and_the_provider_message(self):
		body = {"error": {"message": "No endpoints found for gone/model.", "code": 404}}
		self.assertEqual(
			self.call(response(404, body)), "gone/model failed with 404: No endpoints found for gone/model."
		)

	def test_error_without_a_json_body_uses_the_reason(self):
		self.assertEqual(
			self.call(response(502, reason="Bad Gateway")), "gone/model failed with 502: Bad Gateway"
		)

	def test_a_rejected_key_gives_readers_a_plain_message_without_the_key(self):
		key = "sk-or-v1-secret"
		answer = response(401, {"error": {"message": f"User not found for {key}.", "code": 401}})
		with (
			patch("wikify.engine.llm.settings.openrouter_key", return_value=key),
			patch("wikify.engine.llm.claude_cli.is_enabled", return_value=False),
			patch("wikify.engine.llm.requests.post", return_value=answer) as post,
		):
			try:
				llm.chat_completion("some/model", [])
			except KeyRejectedError as error:
				shown, traceback = reader_message(error), frappe.get_traceback()
		self.assertEqual(post.call_count, 1)
		self.assertIn("rejected the OpenRouter key", shown)
		self.assertIn("Wikify Settings", shown)
		self.assertNotIn("User not found", shown)
		self.assertIn("failed with 401: User not found", traceback)
		self.assertNotIn(key, shown + traceback)


class TestChatCompletionRetries(IntegrationTestCase):
	def call(self, *outcomes):
		post = MagicMock(side_effect=outcomes)
		with (
			patch("wikify.engine.llm.settings.openrouter_key", return_value="key"),
			patch("wikify.engine.llm.claude_cli.is_enabled", return_value=False),
			patch("wikify.engine.llm.requests.post", post),
			patch("wikify.engine.llm.time.sleep") as sleep,
		):
			try:
				result = llm.chat_completion("m/model", [{"role": "user", "content": "hi"}])
			except requests.RequestException as error:
				result = error
		return result, post.call_count, [c.args[0] for c in sleep.call_args_list]

	def test_network_blip_is_retried_with_backoff(self):
		ok = response(200, {"choices": [{"message": {"content": "hi"}}], "usage": {}})
		result, calls, sleeps = self.call(
			requests.ConnectionError("Failed to resolve 'openrouter.ai'"), requests.ReadTimeout(), ok
		)
		self.assertEqual(result["choices"][0]["message"]["content"], "hi")
		self.assertEqual(calls, 3)
		self.assertEqual(sleeps, [2.0, 4.0])

	def test_rate_limit_and_server_errors_are_retried_then_raised(self):
		result, calls, _ = self.call(*[response(429, reason="Too Many Requests")] * 3, response(503))
		self.assertIsInstance(result, requests.HTTPError)
		self.assertEqual(calls, llm.RETRIES + 1)

	def test_client_error_is_not_retried(self):
		result, calls, sleeps = self.call(response(404))
		self.assertIsInstance(result, requests.HTTPError)
		self.assertEqual((calls, sleeps), (1, []))


class TestOpenRouterKey(IntegrationTestCase):
	def key_from_env_file(self, developer_mode):
		with (
			patch(
				"wikify.engine.settings.get_settings",
				return_value=Mock(**{"get_password.return_value": None}),
			),
			patch("wikify.engine.settings._dotenv_key", return_value="env-file-key"),
			patch.dict(frappe.conf, {"openrouter_key": None, "developer_mode": developer_mode}),
			patch.dict(os.environ, {"OPENROUTER_KEY": "", "OPENROUTER_API_KEY": ""}),
		):
			return settings.openrouter_key()

	def test_env_file_is_read_only_in_developer_mode(self):
		self.assertEqual(self.key_from_env_file(1), "env-file-key")
		self.assertEqual(self.key_from_env_file(0), "")
