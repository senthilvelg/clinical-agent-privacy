"""A study run stays readable by Harbor's viewer and uploader, without copies."""

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from privacy_bench.medagentbench import cli, experiment, hub, runner, study


def write_trial(slot: Path, job: str, name: str, reward: float | None, exception=None) -> None:
    trial = slot / job / name
    trial.mkdir(parents=True)
    (slot / job / "config.json").write_text(
        json.dumps(
            {
                "job_name": job,
                "jobs_dir": str(slot),
                "agents": [{"name": "agent", "model_name": "openrouter/m/x"}],
                "tasks": [{"path": f"/tasks/{name.split('__')[0]}"}],
            }
        ),
        encoding="utf-8",
    )
    result = {
        "trial_name": name,
        "source": None,
        "agent_info": {"name": "agent", "model_info": {"name": "m/x", "provider": "openrouter"}},
        "agent_result": {"n_input_tokens": 100, "n_output_tokens": 10, "n_cache_tokens": None},
        "verifier_result": None if reward is None else {"rewards": {"reward": reward}},
        "exception_info": exception,
        "started_at": f"2026-12-09T0{len(name) % 9}:00:00Z",
        "finished_at": "2026-12-09T09:00:00Z",
    }
    (trial / "result.json").write_text(json.dumps(result), encoding="utf-8")
    (trial / "lock.json").write_text("{}", encoding="utf-8")
    if reward is not None:
        (trial / "verifier").mkdir()
        (trial / "verifier" / "reward.txt").write_text(str(reward), encoding="utf-8")


class HarborIndexTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        tasks = self.root / "tasks"
        for task in ("task1_1", "task2_1"):
            (tasks / task).mkdir(parents=True)
            (tasks / task / "task.toml").write_text("", encoding="utf-8")
        self.stdout = io.StringIO()
        for patcher in (
            mock.patch.object(experiment, "ROOT", self.root),
            mock.patch.object(experiment, "TASKS", tasks),
            mock.patch("sys.stdout", self.stdout),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = experiment.new_session(
            "m/x",
            ("baseline", "both"),
            ["task1_1", "task2_1"],
            1,
            ("treatment", "restricted"),
            "demo",
        )
        self.studies = self.root / "jobs" / "studies"

    def slot(self, condition: str, number: int) -> Path:
        return self.root / "jobs" / f"experiment-{condition}" / self.session / f"trial-{number:04d}"

    def result(self, job: Path) -> dict:
        return json.loads((job / "result.json").read_text(encoding="utf-8"))

    def test_a_job_folder_links_its_trials_and_shows_progress(self):
        # baseline: slots 0,1 are task1_1 (treatment, restricted); 2,3 are task2_1.
        write_trial(self.slot("baseline", 0), "2026-12-09__01-00-00", "task1_1__aaa", 1.0)
        self.assertIsNone(hub.refresh_job(self.session, "demo", "both", "treatment"))
        job = hub.refresh_job(self.session, "demo", "baseline", "treatment")
        self.assertEqual(job, self.studies / "demo-full-chart-baseline")
        shown = job / "task1_1__aaa"
        # Harbor's viewer refuses a trial that resolves outside its job folder.
        self.assertEqual(shown.resolve().parent, job.resolve())
        original = self.slot("baseline", 0) / "2026-12-09__01-00-00" / "task1_1__aaa"
        self.assertTrue(
            os.path.samefile(
                shown / "verifier" / "reward.txt", original / "verifier" / "reward.txt"
            )
        )
        self.assertTrue(os.path.samefile(shown / "lock.json", original / "lock.json"))
        half = self.result(job)
        self.assertEqual((half["n_total_trials"], half["finished_at"]), (2, None))
        self.assertEqual(half["stats"]["n_completed_trials"], 1)
        self.assertEqual(half["stats"]["n_pending_trials"], 1)

        # The second trial of the job finishes: first a failed attempt, then a graded one.
        write_trial(self.slot("baseline", 2), "2026-12-09__01-00-00", "task2_1__failed", None)
        write_trial(self.slot("baseline", 2), "2026-12-09__02-00-00", "task2_1__bbb", 0.0)
        hub.refresh_job(self.session, "demo", "baseline", "treatment")
        self.assertEqual(
            sorted(path.name for path in job.iterdir()),
            ["config.json", "result.json", "task1_1__aaa", "task2_1__bbb"],
        )
        config = json.loads((job / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["job_name"], "demo-full-chart-baseline")
        self.assertEqual(config["tasks"], [{"path": "/tasks/task1_1"}, {"path": "/tasks/task2_1"}])
        done = self.result(job)
        self.assertEqual(done["id"], half["id"])
        self.assertEqual(done["finished_at"], "2026-12-09T09:00:00Z")
        self.assertEqual(done["started_at"], "2026-12-09T03:00:00Z")
        self.assertEqual(done["stats"]["n_pending_trials"], 0)
        self.assertEqual(done["stats"]["n_input_tokens"], 200)
        scores = done["stats"]["evals"]["agent__m/x__adhoc"]
        self.assertEqual(scores["metrics"], [{"mean": 0.5}])
        self.assertEqual(
            scores["reward_stats"], {"reward": {"1.0": ["task1_1__aaa"], "0.0": ["task2_1__bbb"]}}
        )

    def test_a_slot_run_again_replaces_its_link_and_errors_are_counted(self):
        write_trial(self.slot("both", 0), "2026-12-09__01-00-00", "task1_1__old", 0.0)
        (job,) = hub.refresh_run(self.session, "demo")
        self.assertTrue((job / "task1_1__old").is_dir())
        # The runner deletes a slot before running it again.
        import shutil

        shutil.rmtree(self.slot("both", 0))
        write_trial(
            self.slot("both", 0),
            "2026-12-09__03-00-00",
            "task1_1__new",
            0.0,
            {"exception_type": "AgentTimeoutError"},
        )
        hub.refresh_run(self.session, "demo")
        self.assertFalse((job / "task1_1__old").exists())
        self.assertTrue((job / "task1_1__new" / "result.json").is_file())
        self.assertEqual(self.result(job)["stats"]["n_errored_trials"], 1)

    def command(self, *arguments):
        with (
            mock.patch.object(sys, "argv", ["medagentbench", *arguments]),
            # runner and hub share the one subprocess module.
            mock.patch.object(runner.subprocess, "run") as started,
            self.assertRaises(SystemExit) as stopped,
        ):
            started.return_value.returncode = 0
            cli.main()
        self.assertEqual(stopped.exception.code, 0)
        return [call.args[0][1:] for call in started.call_args_list]

    def test_display_names_and_legacy_index(self):
        self.assertEqual(
            hub.job_name("luna-full", "both", "restricted"),
            "luna-restricted-chart-prompt-enforcement",
        )
        self.assertEqual(
            hub.job_name("demo", "privacy", "treatment"), "demo-full-chart-prompt-only"
        )
        self.assertEqual(hub.job_name("demo", "enforcement", None), "demo-enforcement-only")
        write_trial(self.slot("baseline", 0), "2026-12-09__01-00-00", "task1_1__aaa", 1.0)
        (job,) = hub.refresh_run(self.session, "demo")
        original = self.result(job)["id"]
        legacy = job.rename(self.studies / "demo-baseline-treatment")
        (job,) = hub.refresh_run(self.session, "demo")
        self.assertFalse(legacy.exists())
        self.assertEqual(self.result(job)["id"], original)

    def test_view_and_upload_take_a_run_name(self):
        write_trial(self.slot("baseline", 0), "2026-12-09__01-00-00", "task1_1__aaa", 1.0)
        self.assertRegex(self.session, r"^demo-[0-9a-f]{32}$")
        self.assertEqual(study.find_run("demo"), self.session)
        self.assertEqual(study.find_run(self.session), self.session)
        self.assertIsNone(study.find_run("0" * 32))
        self.assertIsNone(study.find_run("other"))
        self.assertEqual(study.latest_run(), self.session)

        self.assertEqual(self.command("view", "demo"), [["view", str(self.studies)]])
        self.assertTrue((self.studies / "demo-full-chart-baseline" / "task1_1__aaa").is_dir())
        # A later look shows trials that finished since, with no step by hand.
        write_trial(self.slot("baseline", 1), "2026-12-09__01-00-00", "task1_1__ccc", 1.0)
        self.assertEqual(self.command("view"), [["view", str(self.studies)]])
        self.assertTrue((self.studies / "demo-restricted-chart-baseline" / "task1_1__ccc").is_dir())
        self.assertEqual(
            self.command("upload", "demo", "--public"),
            [
                ["upload", str(self.studies / "demo-full-chart-baseline"), "--public"],
                ["upload", str(self.studies / "demo-restricted-chart-baseline"), "--public"],
            ],
        )

    def test_upload_reports_failures_and_an_empty_run(self):
        write_trial(self.slot("baseline", 0), "2026-12-09__01-00-00", "task1_1__aaa", 1.0)
        jobs = hub.refresh_run(self.session, "demo")
        with mock.patch.object(hub.subprocess, "run") as run:
            run.return_value.returncode = 1
            self.assertEqual(hub.upload(Path("harbor"), jobs, []), 1)
        self.assertIn("1 of 1 uploads failed", self.stdout.getvalue())
        with self.assertRaisesRegex(SystemExit, "no finished trial"):
            hub.upload(Path("harbor"), [], [])


if __name__ == "__main__":
    unittest.main()
