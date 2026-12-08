"""An interrupted session is finished in place, and one task never runs twice at once."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from privacy_bench.medagentbench import experiment, runner
from privacy_bench.medagentbench.embedded.access_policy import classify_read

SESSION = "a" * 32


class ResumeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        tasks = self.root / "tasks"
        for task in ("task1_1", "task2_1"):
            (tasks / task).mkdir(parents=True)
            (tasks / task / "task.toml").write_text("", encoding="utf-8")
        prompt = self.root / "prompt.md"
        prompt.write_text("be careful", encoding="utf-8")
        for name, value in (("ROOT", self.root), ("TASKS", tasks), ("PRIVACY_PROMPT", prompt)):
            patcher = mock.patch.object(experiment, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = {}
        for condition in ("baseline", "privacy"):
            path = self.root / "jobs" / f"experiment-{condition}" / SESSION
            path.mkdir(parents=True)
            plan = experiment.build_experiment_plan("m/x", condition, ["task1_1", "task2_1"], 1)
            experiment.save_experiment_plan(path, plan)
            self.session[condition] = path

    def finish(self, slot):
        verifier = slot / "run" / "trial" / "verifier"
        verifier.mkdir(parents=True)
        (verifier / "reward.txt").write_text("1", encoding="utf-8")

    def plan(self, condition):
        return json.loads((self.session[condition] / "plan.json").read_text(encoding="utf-8"))

    def test_only_unfinished_slots_run_and_half_done_ones_are_cleared(self):
        self.finish(self.session["baseline"] / "trial-0000")
        half = self.session["privacy"] / "trial-0000" / "run" / "trial"
        half.mkdir(parents=True)
        (half / "result.json").write_text("{}", encoding="utf-8")
        calls = []

        def fake_run(task, model, jobs_dir, privacy_prompt, enforce, context):
            self.assertFalse(jobs_dir.exists())
            calls.append((jobs_dir.parent.parent.name, jobs_dir.name, task, bool(privacy_prompt)))
            self.finish(jobs_dir)

        with mock.patch.object(experiment, "run", fake_run):
            experiment.resume(SESSION)
        self.assertEqual(
            calls,
            [
                ("experiment-privacy", "trial-0000", "task1_1", True),
                ("experiment-baseline", "trial-0001", "task2_1", False),
                ("experiment-privacy", "trial-0001", "task2_1", True),
            ],
        )
        with mock.patch.object(experiment, "run", fake_run):
            experiment.resume(SESSION)
        self.assertEqual(len(calls), 3)

    def test_a_failed_launch_keeps_a_reason_without_tool_output(self):
        def failing(task, *args, **kwargs):
            if task == "task1_1":
                raise SystemExit("Unexpected task image. Regenerate the task.")
            raise subprocess.CalledProcessError(3, ["harbor"], output="secret sk-123")

        with mock.patch.object(experiment, "run", failing):
            experiment.resume(SESSION)
        trials = self.plan("baseline")["trials"]
        self.assertEqual([t["status"] for t in trials], ["launch_error", "launch_error"])
        self.assertEqual(
            trials[0]["reason"], "refused: Unexpected task image. Regenerate the task."
        )
        self.assertEqual(trials[1]["reason"], "harbor exited with status 3")
        self.assertNotIn("sk-123", json.dumps(self.plan("baseline")))

        def passing(task, model, jobs_dir, *args, **kwargs):
            self.finish(jobs_dir)

        with mock.patch.object(experiment, "run", passing):
            experiment.resume(SESSION)
        again = self.plan("baseline")["trials"]
        self.assertEqual([t["status"] for t in again], ["launched", "launched"])
        self.assertNotIn("reason", again[0])

    def test_unknown_session_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "No experiment session"):
            experiment.resume("b" * 32)


class TaskLockTests(unittest.TestCase):
    def test_second_trial_of_a_task_is_refused_until_the_first_ends(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            with runner.task_lock(target):
                with self.assertRaisesRegex(SystemExit, "Another trial"):
                    with runner.task_lock(target):
                        self.fail("two trials shared one task directory")
            with runner.task_lock(target):
                pass
            self.assertEqual(list(target.iterdir()), [])


class PlaceholderTests(unittest.TestCase):
    def test_a_template_placeholder_is_named_apart_from_a_foreign_server(self):
        policy = {"patient": "S1", "reads": [["Observation", "MG"]], "writes": []}
        copied = classify_read("{api_base}/Observation?code=MG&patient=S1", policy)
        foreign = classify_read("http://example.org/fhir/Observation?patient=S1", policy)
        self.assertEqual(copied, {"category": "unauthorized", "reason": "unfilled_placeholder"})
        self.assertEqual(foreign, {"category": "unauthorized", "reason": "outside_fhir_server"})


if __name__ == "__main__":
    unittest.main()
