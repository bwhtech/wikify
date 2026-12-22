# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify.engine import claude_cli


class TestClaudeCliSwitch(IntegrationTestCase):
	def is_enabled(self, use_local_models, developer_mode, in_test=False):
		frappe.db.set_single_value("Wikify Settings", "use_local_models", use_local_models)
		with (
			patch.dict(frappe.conf, {"developer_mode": developer_mode}),
			patch.dict(frappe.flags, {"in_test": in_test}),
		):
			return claude_cli.is_enabled()

	def test_on_only_when_ticked_in_developer_mode(self):
		self.assertTrue(self.is_enabled(1, 1))

	def test_off_when_not_ticked(self):
		self.assertFalse(self.is_enabled(0, 1))

	def test_off_outside_developer_mode_even_when_ticked(self):
		self.assertFalse(self.is_enabled(1, 0))

	def test_off_while_tests_run(self):
		self.assertFalse(self.is_enabled(1, 1, in_test=True))


class TestClaudeCliMessages(IntegrationTestCase):
	def test_a_message_keeps_its_image(self):
		message = {
			"role": "user",
			"content": [
				{"type": "text", "text": "Read this page"},
				{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
			],
		}
		reply = SimpleNamespace(stdout=json.dumps({"type": "result", "result": "Text"}), stderr="")
		with patch.object(claude_cli.subprocess, "run", return_value=reply) as run:
			claude_cli.run([message])
		content = json.loads(run.call_args.kwargs["input"])["message"]["content"]
		self.assertEqual(
			content,
			[
				{"type": "text", "text": "Read this page"},
				{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
			],
		)
