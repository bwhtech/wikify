from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

import frappe

from wikify.engine import settings

MODEL = "sonnet"
MIN_TIMEOUT = 300
ANY_OBJECT_SCHEMA = {"type": "object"}


def is_enabled() -> bool:
	return (
		bool(frappe.conf.get("developer_mode"))
		and bool(settings.get("use_local_models"))
		and not frappe.flags.in_test
	)


def chat_completion(messages: list, response_format: dict | None = None, timeout: int = 120) -> dict:
	result = run(messages, schema=ANY_OBJECT_SCHEMA if response_format else None, timeout=timeout)
	content = json.dumps(result["structured_output"]) if response_format else result["result"]
	return {
		"choices": [{"message": {"role": "assistant", "content": content}}],
		"usage": read_usage(result),
	}


def run(messages: list, schema: dict | None = None, timeout: int = 120) -> dict:
	content = [block for message in messages for block in content_blocks(message["content"])]
	user_message = {"type": "user", "message": {"role": "user", "content": content}}

	command = [
		shutil.which("claude") or os.path.expanduser("~/.local/bin/claude"),
		"-p",
		"--model",
		MODEL,
		"--tools",
		"",
		"--strict-mcp-config",
		"--setting-sources",
		"",
		"--no-session-persistence",
		"--system-prompt",
		"You are a helpful assistant.",
		"--input-format",
		"stream-json",
		"--output-format",
		"stream-json",
		"--verbose",
	]
	if schema:
		command += ["--json-schema", json.dumps(schema)]

	# Without this the CLI bills the API key instead of the logged-in subscription.
	env = {key: value for key, value in os.environ.items() if key != "ANTHROPIC_API_KEY"}
	completed = subprocess.run(
		command,
		input=json.dumps(user_message),
		capture_output=True,
		text=True,
		timeout=max(timeout, MIN_TIMEOUT),
		cwd=tempfile.gettempdir(),
		env=env,
	)
	events = [parse_event(line) for line in completed.stdout.splitlines()]
	results = [event for event in events if event.get("type") == "result"]
	result = results[-1] if results else None
	if not result or result.get("is_error"):
		detail = (result or {}).get("result") or completed.stderr.strip() or completed.stdout[-500:]
		raise RuntimeError(f"claude CLI failed: {detail}")
	return result


def parse_event(line: str) -> dict:
	try:
		return json.loads(line)
	except ValueError:
		return {}


def content_blocks(content) -> list:
	if not content:
		return []
	if isinstance(content, str):
		return [{"type": "text", "text": content}]
	blocks = []
	for part in content:
		if part["type"] == "text":
			blocks.append({"type": "text", "text": part["text"]})
		elif part["type"] == "image_url":
			header, data = part["image_url"]["url"].split(",", 1)
			media_type = header.removeprefix("data:").split(";")[0]
			blocks.append(
				{"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}
			)
	return blocks


def read_usage(result: dict) -> dict:
	usage = result.get("usage") or {}
	return {
		"prompt_tokens": sum(
			usage.get(key) or 0
			for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
		),
		"completion_tokens": usage.get("output_tokens"),
		"cost": 0,
	}
