"""The local route must relay to the owner's server and never reach OpenRouter."""

import json
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from privacy_bench.medagentbench.local_model import base_url, forward, local_endpoint_for
from privacy_bench.medagentbench.runner import model_route
from privacy_bench.medagentbench.study import is_paid


class FakeServer:
    """An OpenAI-compatible server that records what it was sent."""

    def __init__(self):
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.requests.append((self.path, self.headers.get("Authorization"), body))
                reply = {"choices": [{"message": {"role": "assistant", "content": "FINISH([])"}}]}
                data = json.dumps({**reply, "model": body["model"]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def post(endpoint, body):
    request = urllib.request.Request(
        endpoint + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


class LocalRoute(unittest.TestCase):
    def setUp(self):
        self.upstream = FakeServer()
        self.addCleanup(self.upstream.close)

    def test_relay_renames_only_the_model_and_keeps_the_request(self):
        env = {"LOCAL_MODEL_URL": self.upstream.url + "/", "LOCAL_MODEL_KEY": "secret-key-1"}
        body = {
            "model": "local/qwen4-35b-a3b",
            "messages": [{"role": "user", "content": "task"}],
            "temperature": 0,
            "max_tokens": 2048,
        }
        with local_endpoint_for(env)() as endpoint:
            reply = post(endpoint, body)
        self.assertEqual(reply["choices"][0]["message"]["content"], "FINISH([])")
        path, auth, sent = self.upstream.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer secret-key-1")
        self.assertEqual(sent, {**body, "model": "qwen4-35b-a3b"})
        # The key is taken out so the agent process never holds it.
        self.assertNotIn("LOCAL_MODEL_KEY", env)

    def test_route_reads_no_openrouter_key_and_points_the_agent_at_the_relay(self):
        env = {"OPENROUTER_API_KEY": "sk-or-real", "LOCAL_MODEL_URL": self.upstream.url}
        local = model_route("local/medgemma-2-26b", env)
        self.assertIsNotNone(local)
        self.assertNotIn("OPENROUTER_API_KEY", env)
        self.assertEqual(env["OPENAI_API_KEY"], "local-model")
        with local() as endpoint:
            post(endpoint, {"model": "local/medgemma-2-26b", "messages": []})
        self.assertEqual(self.upstream.requests[0][1], None)
        self.assertEqual(self.upstream.requests[0][2]["model"], "medgemma-2-26b")

    def test_a_missing_or_hosted_url_is_refused_before_a_trial_starts(self):
        for url in ("", "localhost:8000", "ftp://spark/v1", "https://openrouter.ai/api/v1"):
            with self.subTest(url=url), self.assertRaises(SystemExit):
                base_url({"LOCAL_MODEL_URL": url})
        with self.assertRaises(SystemExit):
            model_route("local/qwen", {})

    def test_local_runs_are_not_paid(self):
        self.assertFalse(is_paid("local/qwen4-35b-a3b"))
        self.assertTrue(is_paid("openai/gpt-4o-mini"))

    def test_upstream_errors_are_returned_as_errors(self):
        calls = []

        def failing(request, timeout):
            calls.append(timeout)
            raise OSError("connection refused")

        with self.assertRaises(OSError):
            forward({"model": "local/x"}, "http://127.0.0.1:9/v1", opener=failing)
        self.assertEqual(calls, [600])


if __name__ == "__main__":
    unittest.main()
