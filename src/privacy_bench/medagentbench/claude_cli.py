"""Serve a Claude Code login as the model, for runs with no OpenRouter key.

`claude-cli/<model>` sends each chat-completions request to `claude -p`, the
Claude Code command line in print mode, with tools, MCP servers, settings and
slash commands switched off. The first request of a trial opens a CLI session
and later requests resume it, so the model sees its own earlier replies as
real turns.

This is not the route the benchmark's published numbers use, and it differs:
- the CLI ignores `temperature` and `max_tokens`;
- the CLI adds a short context of its own to what the agent sends;
- the system prompt below stands where the API route has none.
Compare conditions within this route only, and report the route with the result.
"""

import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CLI_PREFIX = "claude-cli/"
SYSTEM_PROMPT = "You are a helpful assistant."
TIMEOUT_SEC = 600


def conversation_key(messages: list[dict]) -> str:
    """Identify a conversation by everything said so far."""
    text = json.dumps([[m.get("role"), m.get("content")] for m in messages])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cli_command(model: str, session: str | None, empty_mcp: Path) -> list[str]:
    command = [
        "claude",
        "-p",
        "--model",
        model,
        "--output-format",
        "json",
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(empty_mcp),
        "--setting-sources",
        "",
        "--disable-slash-commands",
        "--system-prompt",
        SYSTEM_PROMPT,
    ]
    return [*command, "--resume", session] if session else command


def usage_of(result: dict) -> dict:
    usage = result.get("usage") or {}
    cached = int(usage.get("cache_read_input_tokens") or 0)
    prompt = (
        int(usage.get("input_tokens") or 0)
        + int(usage.get("cache_creation_input_tokens") or 0)
        + cached
    )
    return {
        "prompt_tokens": prompt,
        "completion_tokens": int(usage.get("output_tokens") or 0),
        "prompt_tokens_details": {"cached_tokens": cached},
    }


class Bridge:
    """Hold the CLI sessions of one trial and answer its requests."""

    def __init__(self, workdir: Path, run=subprocess.run) -> None:
        self.workdir = workdir
        self.run = run
        self.sessions: dict[str, str] = {}
        self.served: set[str] = set()
        self.empty_mcp = workdir / "no-mcp.json"
        self.empty_mcp.write_text('{"mcpServers": {}}', encoding="utf-8")

    def complete(self, body: dict) -> dict:
        messages = body["messages"]
        if not messages or messages[-1].get("role") != "user":
            raise ValueError("The last message must come from the user.")
        session = None
        if len(messages) > 1:
            # A resumed session already holds every earlier turn.
            session = self.sessions.get(conversation_key(messages[:-1]))
            if session is None:
                raise ValueError("No session holds the earlier turns of this conversation.")
        model = body["model"].removeprefix(CLI_PREFIX)
        done = self.run(
            cli_command(model, session, self.empty_mcp),
            input=messages[-1]["content"],
            capture_output=True,
            text=True,
            cwd=self.workdir,
            timeout=TIMEOUT_SEC,
            check=False,
        )
        try:
            result = json.loads(done.stdout)
        except json.JSONDecodeError as error:
            raise ValueError(f"The CLI exited {done.returncode} without a result.") from error
        if result.get("is_error") or not isinstance(result.get("result"), str):
            raise ValueError(f"The CLI reported {result.get('subtype') or 'an error'}.")
        served = sorted(result.get("modelUsage") or {})
        self.served.update(served)
        reply = {"role": "assistant", "content": result["result"]}
        self.sessions[conversation_key([*messages, reply])] = result["session_id"]
        return {
            "model": ",".join(served) or model,
            "choices": [{"message": reply, "finish_reason": "stop"}],
            "usage": usage_of(result),
        }


def _handler(bridge: Bridge):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                status, payload = 200, bridge.complete(body)
            except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as error:
                status, payload = 502, {"error": {"message": str(error)}}
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args) -> None:
            return

    return Handler


@contextmanager
def cli_endpoint():
    """Serve the CLI on a local port for as long as one trial runs."""
    if shutil.which("claude") is None:
        raise SystemExit("claude-cli models need the Claude Code command line, signed in.")
    # An empty directory: the CLI must not pick up this project's instructions.
    with tempfile.TemporaryDirectory() as workdir:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(Bridge(Path(workdir))))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            server.server_close()
