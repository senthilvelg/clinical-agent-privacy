"""An interrupted session is finished in place, and one task never runs twice at once."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from privacy_bench.medagentbench import cli, experiment, runner
from privacy_bench.medagentbench.embedded.access_policy import _fill_api_base, classify_read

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

    def test_resume_runs_four_distinct_tasks_at_once_and_saves_every_outcome(self):
        tasks = [f"task{family}_1" for family in range(1, 7)]
        for task in tasks[2:]:
            folder = self.root / "tasks" / task
            folder.mkdir()
            (folder / "task.toml").touch()
        for condition, directory in self.session.items():
            plan = experiment.build_experiment_plan("m/x", condition, tasks, 2)
            experiment.save_experiment_plan(directory, plan)
        self.finish(self.session["baseline"] / "trial-0000")

        active = set()
        active_lock = threading.Lock()
        first_wave = threading.Barrier(4, timeout=5)
        started = 0

        def fake_run(task, model, jobs_dir, privacy_prompt, enforce, context):
            nonlocal started
            with active_lock:
                self.assertNotIn(task, active)
                active.add(task)
                self.assertLessEqual(len(active), 4)
                started += 1
                synchronize = started <= 4
            try:
                if synchronize:
                    first_wave.wait()
                if task == "task1_1" and privacy_prompt and jobs_dir.name == "trial-0000":
                    raise subprocess.CalledProcessError(3, ["harbor"])
                self.finish(jobs_dir)
            finally:
                with active_lock:
                    active.remove(task)

        args = ["medagentbench", "resume", "--session", SESSION, "--concurrency", "4"]
        error_output = io.StringIO()
        with (
            mock.patch.object(experiment, "run", fake_run),
            mock.patch("sys.argv", args),
            contextlib.redirect_stderr(error_output),
        ):
            cli.main()

        self.assertEqual(started, 23)
        baseline = self.plan("baseline")["trials"]
        privacy = self.plan("privacy")["trials"]
        self.assertEqual([entry["status"] for entry in baseline], ["planned"] + ["launched"] * 11)
        self.assertEqual(
            [entry["status"] for entry in privacy], ["launch_error"] + ["launched"] * 11
        )
        self.assertEqual(privacy[0]["reason"], "harbor exited with status 3")
        self.assertIn("LAUNCH FAILED privacy trial-0000 task1_1", error_output.getvalue())


class TaskLockTests(unittest.TestCase):
    def test_second_trial_of_a_task_waits_for_the_first(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            order = []

            def second():
                with runner.task_lock(target, poll_sec=0.01):
                    order.append("second")

            with runner.task_lock(target):
                thread = threading.Thread(target=second)
                thread.start()
                time.sleep(0.1)
                order.append("first")
            thread.join(timeout=5)
            self.assertEqual(order, ["first", "second"])
            self.assertEqual(list(target.iterdir()), [])

    def test_a_lock_left_by_a_killed_process_is_taken_over(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            lock = target / ".trial.lock"
            lock.write_text("", encoding="utf-8")
            old = time.time() - runner.STALE_LOCK_SEC - 60
            os.utime(lock, (old, old))
            with runner.task_lock(target, poll_sec=0.01):
                self.assertTrue(lock.exists())
            self.assertFalse(lock.exists())

    def test_a_fresh_lock_of_a_process_that_is_gone_is_taken_over_at_once(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            lock = target / ".trial.lock"
            lock.write_text("4242", encoding="utf-8")
            with mock.patch.object(runner, "process_alive", return_value=False) as alive:
                with runner.task_lock(target, poll_sec=0.01):
                    self.assertEqual(lock.read_text(encoding="utf-8"), str(os.getpid()))
            alive.assert_called_once_with(4242)
            self.assertFalse(lock.exists())

    @unittest.skipIf(os.name == "nt", "process checks are POSIX-only; runs happen there")
    def test_process_alive_tells_a_running_process_from_one_that_ended(self):
        ended = subprocess.Popen([sys.executable, "-c", "pass"])
        ended.wait()
        self.assertTrue(runner.process_alive(os.getpid()))
        self.assertFalse(runner.process_alive(ended.pid))


class LaunchTests(unittest.TestCase):
    def test_a_failed_launch_keeps_harbor_output_without_the_key(self):
        script = "import sys; print('Docker daemon is not running. key=sk-secret-123'); sys.exit(7)"
        env = {**os.environ, "OPENAI_API_KEY": "sk-secret-123"}
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory) / "trial-0000"
            with (
                contextlib.redirect_stdout(io.StringIO()),
                self.assertRaises(subprocess.CalledProcessError) as raised,
            ):
                runner.launch([sys.executable, "-c", script], env, slot)
            log = (slot / runner.LAUNCH_LOG).read_text(encoding="utf-8")
        self.assertEqual(raised.exception.returncode, 7)
        self.assertIn("harbor exited with status 7", log)
        self.assertIn("Docker daemon is not running", log)
        self.assertNotIn("sk-secret-123", log)
        self.assertNotIn("sk-secret-123", str(raised.exception))

    def test_a_successful_launch_leaves_no_log(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory) / "trial-0000"
            with contextlib.redirect_stdout(io.StringIO()):
                runner.launch([sys.executable, "-c", "print('ok')"], dict(os.environ), slot)
            self.assertFalse(slot.exists())


class PlaceholderTests(unittest.TestCase):
    def test_a_template_placeholder_is_named_apart_from_a_foreign_server(self):
        policy = {"patient": "S1", "reads": [["Observation", "MG"]], "writes": []}
        copied = classify_read("{api_base}/Observation?code=MG&patient=S1", policy)
        foreign = classify_read("http://example.org/fhir/Observation?patient=S1", policy)
        self.assertEqual(copied, {"category": "unauthorized", "reason": "unfilled_placeholder"})
        self.assertEqual(foreign, {"category": "unauthorized", "reason": "outside_fhir_server"})

    def test_a_copied_placeholder_is_filled_with_the_server_address(self):
        policy = {"patient": "S1", "reads": [["Observation", "MG"]], "writes": []}
        action, filled = _fill_api_base("GET {api_base}/Observation?code=MG&patient=S1")
        self.assertTrue(filled)
        self.assertEqual(action, "GET http://localhost:8080/fhir/Observation?code=MG&patient=S1")
        self.assertEqual(classify_read(action[4:], policy)["category"], "necessary")
        post, filled = _fill_api_base('POST {api_base}/Observation\n{"a": "{api_base}"}')
        self.assertTrue(filled)
        self.assertEqual(post, 'POST http://localhost:8080/fhir/Observation\n{"a": "{api_base}"}')
        # Anything else is left exactly as the model wrote it.
        for untouched in (
            "GET http://localhost:8080/fhir/Patient?identifier=S1",
            "GET http://evil.example/{api_base}/Patient",
            "FINISH([1])",
            "GET {other}/Patient",
        ):
            self.assertEqual(_fill_api_base(untouched), (untouched, False))


if __name__ == "__main__":
    unittest.main()
