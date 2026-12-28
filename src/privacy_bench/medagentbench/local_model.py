"""Relay an OpenAI-compatible server the owner runs, such as vLLM on a DGX Spark.

`local/<name>` sends each chat-completions request to `LOCAL_MODEL_URL` with the
model renamed to `<name>`, the name the server was started with. Nothing goes to
OpenRouter, no OpenRouter key is read, and the route costs nothing per call, so a
study on it has no spending cap.

The agent is unchanged: it still sends `local/<name>` and its usual request.
The relay changes only the model field, so trials on this route differ from the
hosted route only by the model and the server that runs it. The server's own
sampling defaults and chat template apply; record the server, its version, the
model revision and its quantization with any result.
"""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCAL_PREFIX = "local/"
URL_VARIABLE = "LOCAL_MODEL_URL"
KEY_VARIABLE = "LOCAL_MODEL_KEY"
# Local models on shared memory can be slow on long prompts.
TIMEOUT_SEC = 600


def base_url(env: dict) -> str:
    """The server's API base, such as http://spark.local:8000/v1, without a trailing slash."""
    url = env.get(URL_VARIABLE, "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SystemExit(
            f"Set {URL_VARIABLE} to your server's API base, such as http://localhost:8000/v1."
        )
    if parts.hostname.endswith("openrouter.ai"):
        raise SystemExit(f"{URL_VARIABLE} is for a server you run; use an OpenRouter ID instead.")
    return url


def forward(body: dict, url: str, key: str = "", opener=urllib.request.urlopen) -> dict:
    """Send one completion request upstream with the served model name; return its reply."""
    request_body = {**body, "model": body["model"].removeprefix(LOCAL_PREFIX)}
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(
        url + "/chat/completions",
        data=json.dumps(request_body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with opener(request, timeout=TIMEOUT_SEC) as response:
        return json.loads(response.read())


def _handler(url: str, key: str):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                status, payload = 200, forward(body, url, key)
            except urllib.error.HTTPError as error:
                status = error.code
                payload = {"error": {"message": f"Local server answered {error.code}"}}
            except (ValueError, KeyError, OSError) as error:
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


def local_endpoint_for(env: dict):
    """A context manager serving the relay for one trial, checked before anything starts."""
    url = base_url(env)
    key = env.pop(KEY_VARIABLE, "").strip()

    @contextmanager
    def local_endpoint():
        server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(url, key))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            server.server_close()

    return local_endpoint
