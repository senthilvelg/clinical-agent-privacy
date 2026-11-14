"""Development-only proposal client; executor inference stays in parity code."""

import json
import os
from pathlib import Path

import requests


class ProposalClient:
    def __init__(self, model_name, api_base, usage_path, temperature=0.0):
        self.model_name = model_name
        self.api_base = api_base
        self.usage_path = Path(usage_path)
        self.temperature = temperature

    def inference(self, history, tools=None):
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is required in the shell")
        usage, status = {}, "error"
        try:
            response = requests.post(
                self.api_base + "/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={
                    "model": self.model_name,
                    "messages": history,
                    "temperature": self.temperature,
                    "max_tokens": 2048,
                },
                timeout=120,
            )
            response.raise_for_status()
            payload = response.json()
            usage = payload.get("usage") or {}
            if not isinstance(usage, dict):
                usage = {}
            text = payload["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Empty proposal")
            status = "completed"
            return text
        except Exception:
            # GRASP prints exceptions from proposal clients. Never propagate a
            # backend exception body/header which could contain credentials.
            raise RuntimeError("Proposal API request failed; see usage counters") from None
        finally:
            safe_usage = {
                k: usage.get(k) if type(usage.get(k)) in (int, float) else None
                for k in ("prompt_tokens", "completion_tokens", "cost")
            }
            safe_usage["status"] = status
            with self.usage_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(safe_usage) + "\n")
