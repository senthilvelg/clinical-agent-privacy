"""Documented script paths must keep working after logic moves into the package."""

import csv
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from privacy_bench.medagentbench import cli, runner

ROOT = Path(__file__).resolve().parents[1]


def launch(script, *arguments):
    # -I ignores PYTHONPATH and the working directory, as a bare interpreter would.
    return subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts" / script), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )


class LauncherTests(unittest.TestCase):
    def test_report_launcher_reaches_the_packaged_report(self):
        result = launch("report_medagentbench.py", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: report_medagentbench.py", result.stdout)
        self.assertIn("Print paper-style success rates", result.stdout)

    def test_report_launcher_reports_unreadable_jobs_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            result = launch("report_medagentbench.py", directory)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Cannot report", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_score_launcher_reaches_the_packaged_scorer(self):
        result = launch("score_trajectories.py", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: score_trajectories.py", result.stdout)

    def test_score_launcher_accepts_a_single_job_or_its_parent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = root / "baseline-job"
            trial = job / "example-trial"
            trial.mkdir(parents=True)
            (job / "result.json").write_text('{"n_total_trials": 1}', encoding="utf-8")
            (trial / "result.json").write_text('{"task_name": "task1_1"}', encoding="utf-8")
            output = root / "scores.csv"
            for roots in ([job], [root], [job, root]):
                with self.subTest(roots=roots):
                    result = launch(
                        "score_trajectories.py", *map(str, roots), "--output", str(output)
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    with output.open(encoding="utf-8", newline="") as stream:
                        trials = [row["trial"] for row in csv.DictReader(stream)]
                    self.assertEqual(trials, [trial.name])

    def test_score_launcher_refuses_to_report_when_no_trials_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            result = launch("score_trajectories.py", directory, "--output", directory + "/s.csv")
            self.assertFalse(Path(directory, "s.csv").exists())
        self.assertEqual(result.returncode, 1)
        self.assertIn("No trials found", result.stderr)

    def test_analysis_launcher_compares_scores_and_reports_missing_input(self):
        result = launch("analyze_experiment.py", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("audit-sample", result.stdout)
        with tempfile.TemporaryDirectory() as directory:
            missing = launch("analyze_experiment.py", "compare", directory + "/none.csv")
            empty = launch("analyze_experiment.py", "audit-sample", directory)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("Run the scorer first", missing.stderr)
        self.assertIn("No scored calls found", empty.stderr)

    def test_runner_launcher_reaches_the_packaged_cli(self):
        # Runs in an environment that installs the package, as documented.
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "medagentbench.py"), "run", "--model", "bad"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage: medagentbench.py", result.stderr)
        self.assertIn("Use an OpenRouter provider/model ID", result.stderr)


class ViewCommandTests(unittest.TestCase):
    """`bench.sh view` must not need a second uv or environment on any platform."""

    def run_view(self, *arguments):
        with (
            mock.patch.object(sys, "argv", ["medagentbench", "view", *arguments]),
            mock.patch.object(runner.subprocess, "run") as run,
            self.assertRaises(SystemExit) as stopped,
        ):
            run.return_value.returncode = 0
            cli.main()
        return run, stopped.exception.code

    def test_view_runs_the_harbor_beside_this_interpreter(self):
        with tempfile.TemporaryDirectory() as directory:
            run, code = self.run_view(directory, "--port", "8090")
            command = run.call_args.args[0]
            self.assertEqual(code, 0)
            self.assertEqual(Path(command[0]).parent, Path(sys.executable).parent)
            self.assertEqual(command[1:], ["view", directory, "--port", "8090"])

    def test_a_missing_folder_is_reported_without_starting_the_viewer(self):
        with mock.patch("sys.stderr", io.StringIO()) as stderr:
            run, code = self.run_view(str(ROOT / "no-such-folder"))
        run.assert_not_called()
        self.assertEqual(code, 2)
        self.assertIn("No run or folder named", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
