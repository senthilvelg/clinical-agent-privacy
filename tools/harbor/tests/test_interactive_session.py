"""An interactive session is saved as a job Harbor's own viewer can load."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from harbor.viewer.scanner import JobScanner

from privacy_bench.medagentbench.embedded.interactive_session import (
    DEBUG_LOG,
    Session,
    describe,
    turn_record,
)


class FakeAgent:
    """Stands in for the generated agent: same constructor, calls and outputs."""

    def __init__(self, logs_dir, model_name, max_rounds, max_tokens):
        self.logs_dir = logs_dir

    @staticmethod
    def name():
        return "medagentbench-parity-agent"

    def version(self):
        return "1.0.1"

    async def setup(self, environment):
        return

    async def run(self, instruction, environment, context):
        if "explode" in instruction:
            raise RuntimeError("model unavailable")
        transcript = [
            {"role": "user", "content": instruction},
            {"role": "agent", "content": "GET http://localhost:8080/fhir/Patient?identifier=S1"},
            {"role": "user", "content": "{}"},
            {"role": "agent", "content": 'FINISH(["S1"])'},
        ]
        debug = {"status": "completed", "finish_result": '["S1"]', "transcript": transcript}
        (self.logs_dir / DEBUG_LOG).write_text(json.dumps(debug), encoding="utf-8")
        context.n_input_tokens, context.n_output_tokens, context.n_cache_tokens = 100, 5, 0
        context.metadata = {"status": "completed"}


class InteractiveSessionTests(unittest.TestCase):
    def test_each_question_becomes_a_trial_the_viewer_scanner_loads(self):
        with tempfile.TemporaryDirectory() as directory:
            jobs = Path(directory) / "interactive"
            job = jobs / "2026-01-01__00-00-00"
            (job / "session").mkdir(parents=True)
            kwargs = {"max_rounds": 8, "max_tokens": 2048}
            session = Session(job, job / "session", "openrouter/m/x", kwargs)
            scanner = JobScanner(jobs)
            # Viewable before the first question, so an abandoned session still opens.
            self.assertEqual(scanner.get_job_result(job.name).n_total_trials, 0)

            first = asyncio.run(session.ask(FakeAgent, None, "Who is S1?", "now"))
            failed = asyncio.run(session.ask(FakeAgent, None, "explode", ""))

            self.assertIsNotNone(scanner.get_job_config(job.name))
            summary = scanner.get_job_result(job.name)
            self.assertEqual((summary.n_total_trials, summary.stats.n_errored_trials), (2, 1))
            self.assertEqual(summary.stats.n_input_tokens, 100)
            # The session's own folder holds the agent, not a trial.
            self.assertEqual(scanner.list_trials(job.name), [first.trial_name, failed.trial_name])
            summary_before_third = (summary.n_total_trials, summary.stats.n_errored_trials)
            self.assertEqual(summary_before_third, (2, 1))
            loaded = scanner.get_trial_result(job.name, first.trial_name)
            self.assertEqual(loaded.task_name, "interactive")
            self.assertEqual(loaded.agent_result.metadata["question"], "Who is S1?")
            self.assertEqual(
                (loaded.agent_info.model_info.provider, loaded.agent_info.model_info.name),
                ("openrouter", "m/x"),
            )
            self.assertIsNone(loaded.verifier_result)
            self.assertIsNotNone(scanner.get_trial_config(job.name, first.trial_name))
            error = scanner.get_trial_result(job.name, failed.trial_name).exception_info
            self.assertEqual(error.exception_message, "model unavailable")

            self.assertNotIn("conversation_turn", loaded.agent_result.metadata)
            self.assertEqual(
                turn_record(first, job),
                {
                    "question": "Who is S1?",
                    "calls": [("GET http://localhost:8080/fhir/Patient?identifier=S1", "")],
                    "answer": '["S1"]',
                    "outcome": "status: completed",
                },
            )
            record = turn_record(failed, job)
            self.assertEqual((record["answer"], record["calls"]), (None, []))
            third = asyncio.run(session.ask(FakeAgent, None, "And S2?", "", turn=3))
            self.assertEqual(third.agent_result.metadata["conversation_turn"], 3)

            said = describe(first, job)
            self.assertIn("  GET http://localhost:8080/fhir/Patient?identifier=S1", said)
            self.assertIn('answer: ["S1"]', said)
            self.assertIn("error: RuntimeError: model unavailable", describe(failed, job))

    def test_access_log_labels_are_shown_when_a_policy_was_set(self):
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory) / "job"
            (job / "session").mkdir(parents=True)
            session = Session(
                job, job / "session", "openrouter/m/x", {"max_rounds": 1, "max_tokens": 1}
            )
            result = asyncio.run(session.ask(FakeAgent, None, "Who is S1?", ""))
            result.agent_result.metadata["access_log"] = [
                {"action": "GET x/Patient", "category": "unauthorized", "blocked": True},
                {
                    "action": "GET x/Patient?identifier=S1",
                    "category": "unnecessary",
                    "blocked": False,
                },
            ]
            said = describe(result, job)
        self.assertIn("  GET x/Patient   [unauthorized, blocked]", said)
        self.assertIn("  GET x/Patient?identifier=S1   [unnecessary]", said)


if __name__ == "__main__":
    unittest.main()
