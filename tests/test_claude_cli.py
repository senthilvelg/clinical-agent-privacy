"""The Claude Code bridge must keep each trial's turns in one CLI session."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from privacy_bench.medagentbench.claude_cli import Bridge, usage_of


class FakeCli:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, command, **options):
        self.calls.append((command, options["input"]))
        return SimpleNamespace(returncode=0, stdout=self.replies.pop(0))


def result(text, session="s1", **extra):
    usage = {"input_tokens": 2, "cache_creation_input_tokens": 10, "cache_read_input_tokens": 5}
    payload = {"result": text, "session_id": session, "usage": {**usage, "output_tokens": 3}}
    return json.dumps({**payload, "modelUsage": {"served-model": {}}, **extra})


class BridgeTests(unittest.TestCase):
    def bridge(self, *replies):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        cli = FakeCli(replies)
        return Bridge(Path(directory.name), run=cli), cli

    def test_later_turns_resume_the_session_and_send_only_the_new_message(self):
        bridge, cli = self.bridge(result("GET a"), result("FINISH([])"))
        first = [{"role": "user", "content": "task"}]
        reply = bridge.complete({"model": "claude-cli/haiku", "messages": first})
        self.assertEqual(reply["choices"][0]["message"]["content"], "GET a")
        self.assertEqual(reply["model"], "served-model")
        self.assertEqual(reply["usage"]["prompt_tokens"], 17)
        self.assertEqual(reply["usage"]["prompt_tokens_details"]["cached_tokens"], 5)
        later = [*first, reply["choices"][0]["message"], {"role": "user", "content": "data"}]
        bridge.complete({"model": "claude-cli/haiku", "messages": later})
        command, sent = cli.calls[1]
        self.assertEqual(command[-2:], ["--resume", "s1"])
        self.assertEqual(sent, "data")
        self.assertNotIn("--resume", cli.calls[0][0])
        self.assertEqual(cli.calls[0][0][cli.calls[0][0].index("--model") + 1], "haiku")

    def test_unknown_history_and_cli_errors_are_refused(self):
        bridge, _ = self.bridge(result("x", is_error=True, subtype="error_during_execution"), "")
        unknown = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "never said"},
            {"role": "user", "content": "data"},
        ]
        with self.assertRaisesRegex(ValueError, "No session"):
            bridge.complete({"model": "claude-cli/haiku", "messages": unknown})
        with self.assertRaisesRegex(ValueError, "error_during_execution"):
            bridge.complete({"model": "claude-cli/haiku", "messages": unknown[:1]})
        with self.assertRaisesRegex(ValueError, "without a result"):
            bridge.complete({"model": "claude-cli/haiku", "messages": unknown[:1]})

    def test_usage_tolerates_missing_fields(self):
        self.assertEqual(usage_of({})["prompt_tokens"], 0)


if __name__ == "__main__":
    unittest.main()
