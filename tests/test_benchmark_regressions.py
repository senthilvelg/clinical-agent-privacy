# Regression coverage for fixture split validation, trajectory scoring, experiment
# failure accounting, and generated agent helpers. Run after changing these paths
# or refactoring their shared code, and as part of the full test suite before merge.
# From the repository root, run just this file with:
# uv run --locked python -m unittest discover -s tests -p test_benchmark_regressions.py -v

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from privacy_bench.cli import load_cases
from privacy_bench.medagentbench import agents, experiment
from privacy_bench.medagentbench.pins import EMBEDDED, HARBOR
from privacy_bench.trajectory_scoring import classify_get, score_jobs, score_trial, summarize


class BenchmarkRegressionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_patient_cannot_cross_splits_even_in_different_pairs(self):
        cases = json.loads(Path("data/fixtures/cases.json").read_text())
        cases[1].update(patient_id=cases[0]["patient_id"], pair_id="other", split="test")
        path = self.root / "cases.json"
        path.write_text(json.dumps(cases))
        with self.assertRaisesRegex(ValueError, "patient cannot cross"):
            load_cases(path)

    def test_direct_and_versioned_resource_reads(self):
        for suffix in ("Patient/123", "Patient/123/_history/2"):
            self.assertEqual(classify_get("http://localhost/fhir/" + suffix)["scope"], "identity")
        result = classify_get("http://localhost/fhir/Observation/abc")
        self.assertEqual((result["resource"], result["scope"]), ("Observation", "direct"))

    def trial(self, directory, condition="baseline"):
        (directory / "agent").mkdir(parents=True)
        metadata = {"privacy_prompt_sha256": "hash"} if condition == "privacy" else {}
        (directory / "result.json").write_text(
            json.dumps(
                {
                    "task_name": "task1_1",
                    "agent_result": {"metadata": metadata},
                    "verifier_result": {"rewards": {"reward": 1}},
                }
            )
        )

    def test_observations_match_calls_and_ambiguous_results_are_not_counted(self):
        self.trial(self.root)
        calls = [
            {
                "tool_call_id": f"c{i}",
                "function_name": "GET",
                "arguments": {"url": "http://localhost/fhir/Observation?patient=P&code=X"},
            }
            for i in (1, 2)
        ]
        results = [
            {"source_call_id": "c1", "content": '{"total":2}'},
            {"source_call_id": "c2", "content": '{"total":3}'},
            {"content": '{"total":99}'},
        ]
        (self.root / "agent/trajectory.json").write_text(
            json.dumps(
                {
                    "steps": [
                        {
                            "source": "agent",
                            "tool_calls": calls,
                            "observation": {"results": results},
                        }
                    ]
                }
            )
        )
        row = score_trial(self.root)
        self.assertEqual((row["bundle_total_sum"], row["bundle_totals_seen"]), (5, 2))

    def test_plan_keeps_missing_launch_error_and_success_once(self):
        session = self.root / "session"
        session.mkdir()
        plan = {
            "condition": "baseline",
            "trials": [
                {"slot": "trial-0000", "task": "task1_1", "status": "planned"},
                {"slot": "trial-0001", "task": "task1_1", "status": "launch_error"},
                {"slot": "trial-0002", "task": "task1_1", "status": "launched"},
            ],
        }
        experiment.save_experiment_plan(session, plan)
        self.trial(session / "trial-0002/job/trial")
        rows = score_jobs([self.root])
        self.assertEqual(len(rows), 3)
        self.assertEqual(score_jobs([session / "trial-0002/job", self.root]), rows)
        stats = summarize(rows)["baseline"]
        self.assertEqual(
            (stats["trials"], stats["missing"], stats["errored"], stats["reward_sum"]), (3, 1, 1, 1)
        )
        self.trial(session / "trial-0002/another/trial")
        with self.assertRaisesRegex(ValueError, "Multiple results"):
            score_jobs([self.root])

    def test_experiment_persists_all_launch_failures_without_secrets(self):
        (self.root / "prompts").mkdir()
        (self.root / "prompts/medagentbench_privacy.md").write_text("privacy")
        with (
            patch.object(experiment, "ROOT", self.root),
            patch.object(experiment, "prepare"),
            patch.object(experiment, "run", side_effect=OSError("secret-key")),
        ):
            experiment.experiment("fake/model", "task1", 1, 2)
        roots = list((self.root / "jobs").iterdir())
        rows = score_jobs(roots)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row["status"] == "launch_error" for row in rows))
        for path in self.root.rglob("plan.json"):
            self.assertNotIn("secret-key", path.read_text())

    def test_helper_protocol_is_directly_testable_without_harbor(self):
        path = EMBEDDED / "trajectory_helpers.py"
        spec = importlib.util.spec_from_file_location("helpers", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(module._is_single_action("FINISH([])"))
        self.assertFalse(module._is_single_action("GET http://localhost\nFINISH([])"))

    def test_generated_sources_compile_and_patch_drift_fails_closed(self):
        if not HARBOR.is_dir():
            self.skipTest("Pinned Harbor source is unavailable")
        agents.prepare_parity_agent(self.root)
        agents.prepare_live_agent(self.root)
        for name in ("medagentbench_parity_agent.py", "fhir_baseline_agent.py"):
            source = (self.root / name).read_text()
            compile(source, name, "exec")
            self.assertIn("_require_model_text(payload, self.logs_dir, attempt + 1)", source)
        with patch.object(Path, "read_text", return_value="unexpected upstream source"):
            with self.assertRaisesRegex(ValueError, "no longer matches"):
                agents.parity_agent_source()

    def test_failed_privacy_result_uses_trusted_plan_condition(self):
        session = self.root / "session"
        session.mkdir()
        plan = {
            "condition": "privacy",
            "trials": [{"slot": "trial-0000", "task": "task1_1", "status": "launch_error"}],
        }
        experiment.save_experiment_plan(session, plan)
        trial = session / "trial-0000/job/trial"
        trial.mkdir(parents=True)
        (trial / "result.json").write_text(
            json.dumps(
                {"task_name": "task1_1", "exception_info": {"exception_type": "AgentTimeout"}}
            )
        )
        rows = score_jobs([self.root])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["condition"], "privacy")
        self.assertEqual(summarize(rows)["privacy"]["errored"], 1)
