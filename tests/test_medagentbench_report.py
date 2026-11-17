import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from privacy_bench.medagentbench_report import PAPER_TASKS, report


class MedAgentBenchReportTests(unittest.TestCase):
    def setUp(self):
        self.job = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def plan(self, tasks):
        (self.job / "lock.json").write_text(
            json.dumps(
                {
                    "trials": [
                        {"task": {"name": task}, "agent": {"model_name": "openrouter/example"}}
                        for task in tasks
                    ]
                }
            ),
            encoding="utf-8",
        )

    def outcome(self, task, reward=None, error=None, directory=None):
        trial = self.job / (directory or task)
        trial.mkdir()
        (trial / "result.json").write_text(
            json.dumps(
                {
                    "task_name": task,
                    "exception_info": error,
                    "verifier_result": {"rewards": {"reward": reward}}
                    if reward is not None
                    else None,
                }
            ),
            encoding="utf-8",
        )

    def test_full_job_formats_the_published_counts(self):
        self.plan(PAPER_TASKS)
        (self.job / "result.json").write_text('{"finished_at":"2026-11-06T12:00:00"}')
        remaining = {"Query": 89, "Action": 80}
        for task, group in PAPER_TASKS.items():
            self.outcome(task, int(remaining[group] > 0))
            remaining[group] -= 1
        with redirect_stdout(io.StringIO()) as output:
            report(self.job)
        self.assertIn("Full 300-task set\n", output.getvalue())
        self.assertIn("| 56.33% | 59.33% | 53.33% |", output.getvalue())

    def test_incomplete_job_keeps_errors_ungraded_and_missing_in_denominator(self):
        self.plan(["task1_1", "task2_1", "task3_1", "task10_1"])
        self.outcome("task1_1", 1)
        self.outcome("task2_1")
        self.outcome("task3_1", 1, {"exception_type": "TimeoutError"})
        with redirect_stdout(io.StringIO()) as output:
            report(self.job)
        self.assertIn("Subset of 4/300 tasks — incomplete job", output.getvalue())
        self.assertIn("| 25.00% | 50.00% | 0.00% |", output.getvalue())
        self.assertIn("1 errors · 1 ungraded · 1 missing", output.getvalue())

    def test_duplicate_results_are_rejected(self):
        self.plan(["task1_1"])
        self.outcome("task1_1", 1)
        self.outcome("task1_1", 0, directory="duplicate")
        with self.assertRaisesRegex(ValueError, "More than one result for task1_1"):
            report(self.job)
