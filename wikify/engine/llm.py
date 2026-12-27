from __future__ import annotations

import threading
import time

import requests
from frappe import _

from wikify.engine import claude_cli, settings, spend
from wikify.errors import KeyRejectedError, ReadableError

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
RETRIES = 3
BACKOFF_SECONDS = 2.0


def has_openrouter() -> bool:
	return claude_cli.is_enabled() or bool(settings.openrouter_key())


# Per thread, so pages read concurrently each see only their own calls.
_local = threading.local()


def metrics() -> list[dict]:
	if not hasattr(_local, "metrics"):
		_local.metrics = []
	return _local.metrics


def reset_metrics() -> None:
	metrics().clear()


def get_metrics() -> list[dict]:
	return list(metrics())


def chat_completion(
	model: str,
	messages: list,
	label: str = "",
	*,
	temperature: float = 0,
	response_format: dict | None = None,
	max_tokens: int | None = None,
	timeout: int = 120,
	api_key: str = "",
	provider: dict | None = None,
) -> dict:
	if claude_cli.is_enabled():
		t0 = time.monotonic()
		data = claude_cli.chat_completion(messages, response_format, timeout)
		record_metrics(label, f"claude-cli/{claude_cli.MODEL}", time.monotonic() - t0, data["usage"])
		return data

	key = api_key or settings.openrouter_key()
	if not key:
		raise ReadableError("OPENROUTER key not set; cloud features unavailable.")

	body: dict = {
		"model": model,
		"messages": messages,
		"temperature": temperature,
		"usage": {"include": True},
	}
	if response_format is not None:
		body["response_format"] = response_format
	if max_tokens is not None:
		body["max_tokens"] = max_tokens
	if provider:
		body["provider"] = provider

	for attempt in range(RETRIES + 1):
		try:
			return post(key, body, label, timeout)
		except requests.RequestException as error:
			if attempt == RETRIES or not is_transient(error):
				raise
			time.sleep(BACKOFF_SECONDS * 2**attempt)


def post(key: str, body: dict, label: str, timeout: int) -> dict:
	t0 = time.monotonic()
	resp = requests.post(
		f"{OPENROUTER_BASE_URL}/chat/completions",
		headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
		json=body,
		timeout=timeout,
	)
	dt = time.monotonic() - t0
	if not resp.ok:
		details = error_message(resp).replace(key, "[key]")
		error = requests.HTTPError(
			f"{body['model']} failed with {resp.status_code}: {details}", response=resp
		)
		if resp.status_code == 401:
			raise KeyRejectedError(
				_(
					"The AI service rejected the OpenRouter key. A Wikify Admin must check the key in "
					"Wikify Settings. Then try again."
				)
			) from error
		raise error
	data = resp.json()

	record_metrics(label, body["model"], dt, data.get("usage") or {})
	return data


def is_transient(error: requests.RequestException) -> bool:
	"""Network failures, timeouts, rate limits and server errors are worth another try."""
	response = getattr(error, "response", None)
	return response is None or response.status_code == 429 or response.status_code >= 500


def error_message(resp) -> str:
	try:
		message = resp.json()["error"]["message"]
	except (ValueError, KeyError, TypeError):
		message = None
	return str(message or resp.reason or "no details")


def record_metrics(label: str, model: str, seconds: float, usage: dict) -> None:
	metrics().append(
		{
			"label": label,
			"model": model,
			"seconds": round(seconds, 3),
			"prompt_tokens": usage.get("prompt_tokens"),
			"completion_tokens": usage.get("completion_tokens"),
			"cost": usage.get("cost"),
		}
	)
	if usage.get("cost"):
		spend.add(usage["cost"])
