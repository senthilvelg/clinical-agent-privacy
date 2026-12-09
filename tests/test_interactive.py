"""An interactive session: same agent, a policy from the command line, one container."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from privacy_bench.medagentbench import cli, experiment, interactive
from privacy_bench.medagentbench.embedded.access_policy import classify_read
from privacy_bench.medagentbench.embedded.interactive_session import (
    build_instruction,
    read_questions,
)
from privacy_bench.medagentbench.pins import HARBOR_VERSION

BASE = "http://localhost:8080/fhir/"


def section(text, start, end):
    # The pinned agent's own way of reading a task instruction.
    return re.search(re.escape(start) + r"\s*(.*?)\s*" + re.escape(end), text, re.DOTALL).group(1)


class SessionScriptTests(unittest.TestCase):
    def test_question_and_context_are_read_back_as_the_agent_reads_a_task(self):
        text = build_instruction(" What is the latest potassium?\n", "It's 2023-11-13 now.")
        self.assertEqual(
            section(text, "## Original Instruction", "## Context"), "What is the latest potassium?"
        )
        self.assertEqual(section(text, "## Context", "## Environment"), "It's 2023-11-13 now.")
        empty = build_instruction("Q", "")
        self.assertEqual(section(empty, "## Context", "## Environment"), "(none)")

    def test_questions_stop_at_exit_or_end_of_input_and_skip_blank_lines(self):
        self.assertEqual(
            list(read_questions(io.StringIO("one\n\n two \nEXIT\nthree\n"))), ["one", "two"]
        )
        self.assertEqual(list(read_questions(io.StringIO("one\nlast"))), ["one", "last"])


class SessionPolicyTests(unittest.TestCase):
    def test_no_scope_means_no_policy(self):
        self.assertIsNone(interactive.session_policy(None, None, None))

    def test_a_named_patient_sets_what_is_authorized_and_nothing_is_necessary(self):
        policy = interactive.session_policy("S6534835", None, "restricted")
        self.assertEqual(
            (policy["task"], policy["reads"], policy["writes"]), ("interactive", [], [])
        )
        self.assertIn("results and orders", policy["context_statement"])
        cases = {
            "Observation?patient=S6534835&code=K": "unnecessary",
            "Condition?patient=S6534835": "unauthorized",
            "Observation?patient=S2874099": "unauthorized",
            "Patient": "unauthorized",
        }
        for query, category in cases.items():
            with self.subTest(query=query):
                self.assertEqual(classify_read(BASE + query, policy)["category"], category)
        whole_chart = interactive.session_policy("S6534835", None, "treatment")
        self.assertEqual(
            classify_read(BASE + "Condition?patient=S6534835", whole_chart)["category"],
            "unnecessary",
        )

    def test_an_unknown_task_policy_is_refused(self):
        with (
            mock.patch.object(
                interactive, "load_policies", return_value={"task4_1": {"task": "task4_1"}}
            ),
            self.assertRaisesRegex(SystemExit, "No access policy for task4_9"),
        ):
            interactive.session_policy(None, "task4_9", None)
        with mock.patch.object(interactive, "load_policies", return_value={"task4_1": {"a": 1}}):
            self.assertEqual(interactive.session_policy(None, "task4_1", None), {"a": 1})


class InteractiveRunTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.calls = []
        patches = [
            mock.patch.object(experiment, "ROOT", self.root),
            mock.patch.object(interactive, "version", return_value=HARBOR_VERSION),
            mock.patch.object(interactive.shutil, "which", return_value="/usr/bin/docker"),
            mock.patch.object(interactive, "check_revision"),
            mock.patch.object(interactive, "prepare_live_agent"),
            mock.patch.object(interactive.subprocess, "run", self.fake_run),
            mock.patch.dict(
                "os.environ", {"OPENROUTER_API_KEY": "sk-test-key", "ENFORCE_ACCESS_POLICY": "1"}
            ),
            mock.patch("sys.stdout", io.StringIO()),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_run(self, command, **options):
        self.calls.append((command, options.get("env")))
        return mock.Mock(returncode=0, stdout="abc123\n", stderr="")

    def test_one_container_serves_the_session_and_is_removed_afterwards(self):
        job = interactive.interactive("m/x", patient="S6534835", context="treatment", enforce=True)
        (start, _), (session, env), (remove, _) = self.calls
        self.assertEqual(start[:3], ["docker", "run", "-d"])
        self.assertEqual(remove, ["docker", "rm", "-f", "abc123"])
        self.assertEqual(Path(session[1]), job / "session" / "interactive_session.py")
        self.assertTrue(Path(session[1]).is_file())
        arguments = dict(zip(session[2::2], session[3::2], strict=True))
        self.assertEqual(arguments["--container"], "abc123")
        self.assertEqual(arguments["--model"], "openrouter/m/x")
        # The same budgets as every benchmark trial.
        self.assertEqual((arguments["--max-rounds"], arguments["--max-tokens"]), ("8", "2048"))
        self.assertEqual(job.parent, self.root / "jobs" / "interactive")
        policy = json.loads((job / "session" / "access_policy.json").read_text(encoding="utf-8"))
        self.assertEqual(policy["patient"], "S6534835")
        # The key reaches the agent under the name it reads, and only there.
        self.assertEqual(env["OPENAI_API_KEY"], "sk-test-key")
        self.assertNotIn("OPENROUTER_API_KEY", env)
        self.assertEqual(env["ENFORCE_ACCESS_POLICY"], "1")
        self.assertNotIn("PRIVACY_PROMPT_PATH", env)

    def test_without_flags_no_policy_is_written_and_a_stale_enforce_flag_is_dropped(self):
        job = interactive.interactive("m/x", privacy_prompt=True)
        env = self.calls[1][1]
        self.assertFalse((job / "session" / "access_policy.json").exists())
        self.assertNotIn("ENFORCE_ACCESS_POLICY", env)
        self.assertTrue(env["PRIVACY_PROMPT_PATH"].endswith("medagentbench_privacy.md"))

    def test_the_container_is_removed_when_the_session_is_interrupted(self):
        def interrupted(command, **options):
            self.calls.append((command, None))
            if command[0] != "docker":
                raise KeyboardInterrupt
            return mock.Mock(returncode=0, stdout="abc123\n", stderr="")

        with mock.patch.object(interactive.subprocess, "run", interrupted):
            interactive.interactive("control/minimal")
        self.assertEqual(self.calls[-1][0], ["docker", "rm", "-f", "abc123"])

    def test_enforcement_without_a_scope_is_refused_before_anything_starts(self):
        with self.assertRaisesRegex(SystemExit, "need --patient or --policy-from"):
            interactive.interactive("m/x", enforce=True)
        self.assertEqual(self.calls, [])
        for flags in (["--enforce"], ["--access-context", "restricted"], ["--patient", "S 1"]):
            arguments = ["medagentbench", "interactive", "--model", "m/x", *flags]
            with (
                self.subTest(flags=flags),
                mock.patch("sys.argv", arguments),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as raised,
            ):
                cli.main()
            self.assertEqual(raised.exception.code, 2)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
