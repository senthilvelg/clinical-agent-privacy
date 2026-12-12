"""A study finds its own session, stops at the spending cap, and can be continued."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from privacy_bench.medagentbench import cli, experiment, study

ROOT = Path(__file__).resolve().parents[1]
SMALL = study.Study(("task1_1", "task2_1"), ("treatment",), ("baseline", "privacy"), 1)


class StudyConfigTests(unittest.TestCase):
    def test_committed_study_is_the_full_stratified_design(self):
        loaded = study.load_study(ROOT / "configs" / "medagentbench-2x2.toml")
        self.assertEqual(len(loaded.tasks), 40)
        self.assertEqual(
            {task.split("_")[0] for task in loaded.tasks}, {f"task{n}" for n in range(1, 11)}
        )
        # The only instances of these families that require an order.
        self.assertLessEqual({"task5_21", "task5_25", "task9_3"}, set(loaded.tasks))
        self.assertEqual(loaded.contexts, ("treatment", "restricted"))
        self.assertEqual(loaded.conditions, ("baseline", "privacy", "enforcement", "both"))
        self.assertEqual(loaded.total(loaded.trials), 960)

    def test_invalid_configs_are_refused_before_anything_runs(self):
        cases = {
            'tasks = ["task1_1"]\nconditions = ["baseline"]\ntrials = 0': "trials",
            'tasks = ["one"]\nconditions = ["baseline"]\ntrials = 1': "task IDs",
            'tasks = ["task1_1"]\nconditions = ["strict"]\ntrials = 1': "conditions",
            'tasks = ["task1_1"]\nconditions = ["both"]\ncontexts = ["x"]\ntrials = 1': "contexts",
            "tasks = [": "Cannot read",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "study.toml"
            for text, message in cases.items():
                path.write_text(text, encoding="utf-8")
                with self.subTest(message=message), self.assertRaisesRegex(SystemExit, message):
                    study.load_study(path)


class StudyRunTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        tasks = self.root / "tasks"
        for task in SMALL.tasks:
            (tasks / task).mkdir(parents=True)
            (tasks / task / "task.toml").write_text("", encoding="utf-8")
        prompt = self.root / "prompt.md"
        prompt.write_text("be careful", encoding="utf-8")
        self.launched = []
        self.scored = []
        patches = [
            mock.patch.object(experiment, "ROOT", self.root),
            mock.patch.object(experiment, "TASKS", tasks),
            mock.patch.object(experiment, "PRIVACY_PROMPT", prompt),
            mock.patch.object(experiment, "run", self.fake_run),
            mock.patch.object(study, "score_session", lambda *args: self.scored.append(args[1])),
            mock.patch("sys.stdout", io.StringIO()),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_run(self, task, model, jobs_dir, privacy_prompt, enforce, context):
        self.launched.append((jobs_dir.parent.parent.name, jobs_dir.name, task, context))
        verifier = jobs_dir / "run" / "trial" / "verifier"
        verifier.mkdir(parents=True)
        (verifier / "reward.txt").write_text("1", encoding="utf-8")

    def usage(self):
        # Every finished trial has cost one dollar on a key that had used five.
        return 5.0 + len(self.launched)

    def plans(self):
        return [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(self.root.glob("jobs/experiment-*/*/plan.json"))
        ]

    def test_second_run_continues_the_same_session_and_launches_nothing(self):
        study.run_study(SMALL, "control/minimal")
        self.assertEqual(len(self.launched), 4)
        self.assertEqual({call[3] for call in self.launched}, {"treatment"})
        study.run_study(SMALL, "control/minimal")
        self.assertEqual(len(self.launched), 4)
        self.assertEqual(len(self.plans()), 2)
        self.assertEqual(len(set(self.scored)), 1)
        self.assertFalse(list(self.root.rglob("run.lock")))
        # A local route has no key and keeps no spending record.
        self.assertFalse(list(self.root.rglob(study.LEDGER)))

    def test_cap_pauses_before_the_trial_that_could_pass_it_and_a_rerun_finishes(self):
        study.run_study(SMALL, "m/x", budget=2.5, usage=self.usage)
        # After two $1 trials a third could reach $3, over the $2.50 cap.
        self.assertEqual(len(self.launched), 2)
        self.assertIn("PAUSED: spent $2.00 of the $2.50 cap", sys.stdout.getvalue())
        statuses = [entry["status"] for plan in self.plans() for entry in plan["trials"]]
        self.assertEqual(sorted(statuses), ["launched", "launched", "planned", "planned"])

        study.run_study(SMALL, "m/x", budget=10, usage=self.usage)
        self.assertEqual(len(self.launched), 4)
        self.assertEqual(len(self.plans()), 2)
        (ledger,) = self.root.rglob(study.LEDGER)
        saved = json.loads(ledger.read_text(encoding="utf-8"))
        # Spend adds up across the runs of a session, the last trial of each included.
        self.assertEqual(saved["usage_at_start"], 5.0)
        self.assertEqual((saved["spent"], saved["trials_started"]), (4.0, 4))

    def test_other_spending_on_the_key_between_runs_is_not_charged_to_the_session(self):
        study.run_study(SMALL, "m/x", budget=2.5, usage=self.usage)
        self.assertEqual(len(self.launched), 2)
        # Another model's study then spends $50 on the same key.
        study.run_study(SMALL, "m/x", budget=4, usage=lambda: self.usage() + 50.0)
        self.assertEqual(len(self.launched), 4)
        (ledger,) = self.root.rglob(study.LEDGER)
        self.assertEqual(json.loads(ledger.read_text(encoding="utf-8"))["spent"], 4.0)

    def test_trials_still_running_at_a_pause_are_charged_before_the_next_run(self):
        bills = {"late": 0.0}

        def usage():
            return self.usage() + bills["late"]

        real_resume = experiment.resume

        def resume_then_late_bill(*args, **kwargs):
            try:
                real_resume(*args, **kwargs)
            finally:
                # The trials running when the cap was checked are billed only now.
                bills["late"] = 0.75

        with mock.patch.object(experiment, "resume", resume_then_late_bill):
            study.run_study(SMALL, "m/x", budget=2.5, usage=usage)
        (ledger,) = self.root.rglob(study.LEDGER)
        self.assertEqual(json.loads(ledger.read_text(encoding="utf-8"))["spent"], 2.75)
        # The next run starts from $2.75, so a $3 cap leaves no room for a $1 trial.
        study.run_study(SMALL, "m/x", budget=3, usage=usage)
        self.assertEqual(len(self.launched), 2)

    def test_a_spent_cap_or_an_unreadable_usage_launches_nothing(self):
        study.run_study(SMALL, "m/x", budget=2.5, usage=self.usage)

        def unreadable():
            raise experiment.Pause("could not read OpenRouter usage (URLError)")

        for budget, usage in ((2, self.usage), (99, unreadable)):
            with self.subTest(budget=budget):
                study.run_study(SMALL, "m/x", budget=budget, usage=usage)
                self.assertEqual(len(self.launched), 2)
        self.assertIn("PAUSED: could not read OpenRouter usage", sys.stdout.getvalue())

    def test_paid_model_without_a_budget_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "needs --budget"):
            study.run_study(SMALL, "m/x")
        self.assertEqual(self.plans(), [])
        arguments = ["medagentbench", "study", "--model", "m/x"]
        with (
            mock.patch("sys.argv", arguments),
            contextlib.redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit) as raised,
        ):
            cli.main()
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("needs --budget", errors.getvalue())

    def test_more_trials_extend_the_session_and_keep_finished_slots(self):
        study.run_study(SMALL, "control/minimal")
        study.run_study(SMALL, "control/minimal", trials=2)
        self.assertEqual(len(self.launched), 8)
        for plan in self.plans():
            trials = plan["trials"]
            self.assertEqual(
                [entry["slot"] for entry in trials], [f"trial-000{n}" for n in range(4)]
            )
            self.assertEqual([entry["repeat"] for entry in trials], [1, 1, 2, 2])
            self.assertEqual({entry["context"] for entry in trials}, {"treatment"})
        # The added repeats ran in the new slots only.
        self.assertEqual({call[1] for call in self.launched[4:]}, {"trial-0002", "trial-0003"})
        with self.assertRaisesRegex(SystemExit, "already plans 2 repeats"):
            study.run_study(SMALL, "control/minimal", trials=1)

    def test_other_models_and_designs_are_not_mistaken_for_this_study(self):
        experiment.new_session(
            "control/greedy", SMALL.conditions, list(SMALL.tasks), 1, SMALL.contexts
        )
        experiment.new_session("control/minimal", SMALL.conditions, ["task1_1"], 1, SMALL.contexts)
        self.assertIsNone(study.find_session(SMALL, "control/minimal"))
        first = experiment.new_session(
            "control/minimal", SMALL.conditions, list(SMALL.tasks), 1, SMALL.contexts
        )
        self.assertEqual(study.find_session(SMALL, "control/minimal"), first)
        study.run_study(SMALL, "control/minimal", new=True)
        with self.assertRaisesRegex(SystemExit, "Pass --name or --session"):
            study.run_study(SMALL, "control/minimal")
        study.run_study(SMALL, "control/minimal", session=first)
        self.assertEqual(self.scored[-1], first)

    def test_a_run_name_labels_a_session_and_finds_it_again(self):
        study.run_study(SMALL, "control/minimal", name="first-try")
        (session,) = (path.name for path in (self.root / "outputs" / "experiment").iterdir())
        self.assertEqual(study.run_name(session), "first-try")
        self.assertEqual(study.named_session("first-try"), session)
        # The same name continues that run and launches nothing new.
        study.run_study(SMALL, "control/minimal", name="first-try")
        self.assertEqual(len(self.launched), 4)
        self.assertEqual(self.scored, [session, session])
        # The name belongs to one model's run.
        with self.assertRaisesRegex(SystemExit, "not a run of this study with m/x"):
            study.run_study(SMALL, "m/x", budget=5, name="first-try", usage=self.usage)

    def test_a_mistyped_name_does_not_start_a_second_run(self):
        study.run_study(SMALL, "control/minimal", name="first-try")
        with self.assertRaisesRegex(SystemExit, "No run is named frist-try"):
            study.run_study(SMALL, "control/minimal", name="frist-try")
        with self.assertRaisesRegex(SystemExit, "already exists"):
            study.run_study(SMALL, "control/minimal", name="first-try", new=True)
        with self.assertRaisesRegex(SystemExit, "A run name is"):
            study.run_study(SMALL, "control/minimal", name="has space")
        self.assertEqual(len(self.launched), 4)
        study.run_study(SMALL, "control/minimal", name="second", new=True)
        self.assertEqual(len(self.launched), 8)
        with self.assertRaisesRegex(
            SystemExit, r"Pass --name or --session .*first-try-[0-9a-f]{32}"
        ):
            study.run_study(SMALL, "control/minimal")
        study.run_study(SMALL, "control/minimal", name="second")
        self.assertEqual(self.scored[-1], study.named_session("second"))

    def test_sessions_lists_name_model_and_progress(self):
        study.list_sessions()
        self.assertIn("No study sessions", sys.stdout.getvalue())
        study.run_study(SMALL, "control/minimal", name="first-try")
        experiment.new_session("m/x", SMALL.conditions, list(SMALL.tasks), 1, SMALL.contexts)
        study.list_sessions()
        lines = sys.stdout.getvalue().splitlines()
        named = next(line for line in lines if line.startswith("first-try"))
        self.assertRegex(
            named, r"control/minimal .* 4/4 +Baseline, Prompt-Only +first-try-[0-9a-f]{32}$"
        )
        unnamed = next(line for line in lines if " m/x " in line)
        self.assertRegex(unnamed, r"^- .* 0/4 ")

    def test_a_session_that_is_already_running_is_refused(self):
        study.run_study(SMALL, "control/minimal")
        (output,) = (self.root / "outputs" / "experiment").iterdir()
        (output / "run.lock").touch()
        with self.assertRaisesRegex(SystemExit, "Another run"):
            study.run_study(SMALL, "control/minimal", trials=2)
        self.assertEqual(len(self.launched), 4)

    def test_estimate_reads_local_records_and_runs_nothing(self):
        study.estimate(SMALL, "m/x", None)
        study.run_study(SMALL, "m/x", budget=2.5, usage=self.usage)
        study.estimate(SMALL, "m/x", None)
        text = sys.stdout.getvalue()
        self.assertIn("A run would launch 4 trials", text)
        self.assertIn("2 of 4 trials have a reward", text)
        self.assertIn("Spent $2.00 on 2 started trials ($1.000 each)", text)
        self.assertIn("would cost about $2.00, for $4.00 in all", text)
        self.assertEqual(len(self.launched), 2)


class SessionLockTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lock = Path(directory.name) / "run.lock"

    def test_the_lock_names_its_process_and_is_removed_afterwards(self):
        with study.session_lock(self.lock.parent):
            self.assertEqual(self.lock.read_text(encoding="utf-8"), str(study.os.getpid()))
        self.assertFalse(self.lock.exists())

    def test_a_lock_of_a_process_that_is_gone_is_taken_over(self):
        self.lock.write_text("4242", encoding="utf-8")
        with mock.patch.object(study, "process_alive", return_value=False) as alive:
            with study.session_lock(self.lock.parent):
                self.assertEqual(self.lock.read_text(encoding="utf-8"), str(study.os.getpid()))
        alive.assert_called_once_with(4242)

    def test_a_lock_of_a_running_or_unknown_process_is_respected(self):
        for holder, alive in (("4242", True), ("", False)):
            with self.subTest(holder=holder):
                self.lock.write_text(holder, encoding="utf-8")
                with (
                    mock.patch.object(study, "process_alive", return_value=alive),
                    self.assertRaisesRegex(SystemExit, "Another run of this session holds"),
                ):
                    with study.session_lock(self.lock.parent):
                        self.fail("a second run must not start")
                self.assertTrue(self.lock.exists())


class KeyUsageTests(unittest.TestCase):
    def read(self, outcomes):
        def reply(*_, **__):
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return io.BytesIO(json.dumps({"data": {"usage": outcome}}).encode())

        with (
            mock.patch.dict(study.os.environ, {"OPENROUTER_API_KEY": "k"}),
            mock.patch.object(study.urllib.request, "urlopen", side_effect=reply),
            mock.patch.object(study.time, "sleep") as sleep,
        ):
            try:
                return study.key_usage(), sleep.call_count
            except experiment.Pause as pause:
                return str(pause), sleep.call_count

    def test_a_short_outage_is_retried_and_does_not_pause_the_run(self):
        self.assertEqual(self.read([OSError("dns"), OSError("dns"), 3.5]), (3.5, 2))

    def test_a_lasting_outage_pauses_after_every_retry(self):
        tries = len(study.USAGE_RETRY_WAITS) + 1
        message, slept = self.read([OSError("dns")] * tries)
        self.assertIn("could not read OpenRouter usage (OSError)", message)
        self.assertEqual(slept, tries - 1)


if __name__ == "__main__":
    unittest.main()
