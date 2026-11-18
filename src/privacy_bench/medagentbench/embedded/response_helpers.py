"""Helpers embedded into generated MedAgentBench agents."""

import json


class ModelResponseError(RuntimeError):
    """The completion API did not supply a usable text reply."""


def _require_model_text(payload, logs_dir, attempt):
    response = payload if isinstance(payload, dict) else {}
    choices = response.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else None
    choice = choice if isinstance(choice, dict) else {}
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str) and content.strip():
        return content

    reason = choice.get("finish_reason")
    if reason not in ("stop", "length", "tool_calls", "content_filter", "error"):
        reason = "unknown"
    usage = response.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    details = usage.get("completion_tokens_details")
    details = details if isinstance(details, dict) else {}
    diagnostics = {"attempt": attempt, "finish_reason": reason}
    for key, value in (
        ("prompt_tokens", usage.get("prompt_tokens")),
        ("completion_tokens", usage.get("completion_tokens")),
        ("reasoning_tokens", details.get("reasoning_tokens")),
    ):
        if type(value) is int and value >= 0:
            diagnostics[key] = value
    with (logs_dir / "model-response-errors.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(diagnostics) + "\n")
    raise ModelResponseError(f"Model API returned no usable text (finish_reason={reason})")
