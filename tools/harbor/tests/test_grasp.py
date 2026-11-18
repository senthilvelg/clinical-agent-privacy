"""Offline acceptance at the GRASP -> Harbor -> parity HTTP boundary."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from scripts.grasp_medagentbench.contract import (
    ROOT,
    SnapshotRepository,
    library_document,
    write_json,
)
from scripts.grasp_medagentbench.offline import FakeHarborEpisodes, run_demo, synthetic_manifest


class GraspAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = ROOT / "outputs/grasp-tests" / uuid4().hex
        self.directory.mkdir(parents=True)
        self.model = {"model_name": "offline/fake", "api_base": "https://openrouter.ai/api/v1"}

    def task(self, runner):
        from scripts.grasp_medagentbench.task import MedAgentBenchTask

        return MedAgentBenchTask(
            synthetic_manifest(), self.directory, self.model, self.directory / "tasks", runner
        )

    def skill_agent(self, text):
        return SimpleNamespace(
            skill_repo=SnapshotRepository(
                library_document(
                    [
                        {
                            "name": "instruction",
                            "description": "synthetic",
                            "content": text,
                            "tags": [],
                        }
                    ]
                )
            )
        )

    def test_learning_exports_and_frozen_evaluation_never_updates(self):
        result = run_demo()
        self.assertTrue(result["accepted_improvement"])
        self.assertTrue(result["rejected_regression"])
        self.assertTrue(result["frozen_unchanged"])
        self.assertEqual(result["test_successes"], 1)
        self.assertEqual(result["baseline_successes"], 0)
        self.assertGreaterEqual(result["isolated_libraries"], 3)
        self.assertTrue(Path(result["report"]).is_file())

    def test_candidate_reaches_real_parity_http_and_preserves_tools_budgets_and_retries(self):
        replies = [
            None,
            "GET http://localhost:8080/fhir/Patient?name=synthetic",
            'POST http://localhost:8080/fhir/Observation\n{"resourceType":"Observation"}',
            'FINISH(["correct"])',
        ]
        baseline_runner, skill_runner = FakeHarborEpisodes(replies), FakeHarborEpisodes(replies)
        baseline_task, skill_task = self.task(baseline_runner), self.task(skill_runner)
        sample = baseline_task.samples("test")[0]
        baseline = baseline_task.rollout(sample, object())
        candidate = skill_task.rollout(sample, self.skill_agent("CANDIDATE_EXACT_TEXT"))
        self.assertTrue(candidate.raw["success"])
        self.assertEqual(candidate.raw["reward"], baseline.raw["reward"])
        self.assertEqual(baseline_runner.submissions, skill_runner.submissions)
        self.assertEqual(len(skill_runner.inputs), 4)  # null reply retried unchanged
        self.assertEqual(skill_runner.inputs[0], skill_runner.inputs[1])
        self.assertEqual(len(skill_runner.environment_calls[0]), 1)  # GET only, no POST commit
        self.assertEqual(baseline_runner.environment_calls, skill_runner.environment_calls)
        for index, body in enumerate(skill_runner.inputs):
            self.assertEqual(body["model"], baseline_runner.inputs[index]["model"])
            self.assertEqual(body["temperature"], 0.0)
            self.assertEqual(body["max_tokens"], 2048)
            self.assertEqual(str(body["messages"]).count("CANDIDATE_EXACT_TEXT"), 1)
            self.assertNotIn("CANDIDATE_EXACT_TEXT", str(baseline_runner.inputs[index]))
        # Function schemas stay embedded in the native prompt unchanged.
        for before, after in zip(baseline_runner.inputs, skill_runner.inputs, strict=True):
            original = before["messages"][0]["content"]
            self.assertTrue(after["messages"][0]["content"].endswith(original))
        self.assertEqual(candidate.raw["termination_status"], "completed")
        logs = Path(candidate.raw["result_path"]).parent / "agent"
        audit = [
            json.loads(line) for line in (logs / "grasp-inference.jsonl").read_text().splitlines()
        ]
        self.assertEqual(len(audit), 3)  # per inference, not per HTTP retry
        self.assertTrue(all(r["library_sha256"] == candidate.raw["library_sha256"] for r in audit))
        self.assertNotIn("offline-placeholder", json.dumps(audit))

    def test_selector_roles_tool_structure_and_nonaccumulating_copies(self):
        from scripts.grasp_medagentbench.bridge import AuditedSkills

        skills = [
            {
                "name": name,
                "description": "potassium",
                "content": "## When to Use\npotassium",
                "tags": ["potassium"],
            }
            for name in ("skeleton", "one", "two", "three", "four")
        ]
        captured = []

        class Delegate:
            def inference(self, history, tools=None):
                captured.append((deepcopy(history), deepcopy(tools)))
                return "answer"

        agent = AuditedSkills(Delegate(), SnapshotRepository(library_document(skills)))
        history = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "potassium task"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "GET", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call-1", "content": "potassium result"},
        ]
        original = deepcopy(history)
        tools = [{"type": "function", "function": {"name": "GET"}}]
        agent.inference(history, tools)
        agent.inference(history, tools)
        self.assertEqual(history, original)
        self.assertEqual(captured[0], captured[1])
        self.assertEqual(captured[0][0][2:], original[2:])
        self.assertEqual(captured[0][1], tools)
        self.assertEqual([s["name"] for s in agent.selected], ["one", "two", "three"])
        self.assertNotIn("### skeleton", captured[0][0][1]["content"])

    def test_concurrent_candidates_have_isolated_snapshots_and_artifacts(self):
        seen = []

        def episode(spec):
            document = json.loads(Path(spec["library_path"]).read_text())
            seen.append((spec["episode_dir"], document))
            return {"verifier_result": {"rewards": {"reward": 0}}}, {}, None, "native-result"

        task = self.task(episode)
        sample = task.samples("dev")[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(
                pool.map(
                    lambda text: task.rollout(sample, self.skill_agent(text)),
                    ["CANDIDATE_A", "CANDIDATE_B"],
                )
            )
        self.assertEqual(len({r.raw["episode_dir"] for r in outcomes}), 2)
        self.assertEqual(len({r.raw["library_sha256"] for r in outcomes}), 2)
        trial_names = {
            json.loads((Path(r.raw["episode_dir"]) / "spec.json").read_text())["trial_name"]
            for r in outcomes
        }
        self.assertEqual(len(trial_names), 2)  # Harbor derives container sessions from these
        self.assertEqual(
            {d["skills"][0]["content"] for _, d in seen}, {"CANDIDATE_A", "CANDIDATE_B"}
        )

    def test_frozen_detects_external_library_mutation(self):
        from scripts.grasp_medagentbench.workflow import frozen_evaluate

        path = self.directory / "library.json"
        write_json(path, library_document([]))

        def episode(spec):
            write_json(path, library_document([{"name": "changed", "content": "changed"}]))
            return {}, {}, None, "result"

        with self.assertRaisesRegex(RuntimeError, "library changed"):
            frozen_evaluate(
                synthetic_manifest(),
                path,
                {
                    "learning": False,
                    "model": self.model,
                    "tasks_root": str(self.directory / "tasks"),
                },
                self.directory / "frozen",
                episode,
            )

    def test_metadata_patient_overlap_is_checked_when_manifest_omits_identity(self):
        from scripts.grasp_medagentbench.task import MedAgentBenchTask

        for task_id in ("synthetic_dev", "synthetic_val"):
            write_json(
                self.directory / "tasks" / task_id / "tests/task_metadata.json",
                {"eval_MRN": "same-patient"},
            )
        with self.assertRaisesRegex(ValueError, "metadata patient"):
            MedAgentBenchTask(
                synthetic_manifest(),
                self.directory / "run",
                self.model,
                self.directory / "tasks",
                lambda _: None,
            )

    def test_manifest_rejects_task_and_patient_overlap(self):
        from scripts.grasp_medagentbench.contract import validate_manifest

        manifest = {
            "schema_version": 1,
            "version": "test",
            "splits": {
                "dev": [{"id": "a", "patient_id": "p"}],
                "val": [{"id": "a", "patient_id": "q"}],
                "test": [{"id": "c"}],
            },
        }
        with self.assertRaises(ValueError):
            validate_manifest(manifest)
        manifest["splits"]["val"][0] = {"id": "b", "patient_id": "p"}
        with self.assertRaises(ValueError):
            validate_manifest(manifest)

    def test_frozen_rejects_learning_before_constructing_updater(self):
        from scripts.grasp_medagentbench.workflow import frozen_evaluate

        with patch("grasp.cycle.SkillUpdater", side_effect=AssertionError("updater called")):
            with self.assertRaises(ValueError):
                frozen_evaluate(None, None, {"learning": True}, None)

    def test_failures_are_reported_not_dropped(self):
        from scripts.grasp_medagentbench.task import decode_episode

        for exception, expected in (
            ("AgentTimeoutError", "timeout"),
            ("RuntimeError", "infrastructure_error"),
        ):
            rollout = decode_episode({"exception_info": {"exception_type": exception}}, {}, "x")
            self.assertEqual(rollout.status, expected)
            self.assertFalse(rollout.raw["success"])
        rollout = decode_episode({}, {}, "x")
        self.assertEqual(rollout.status, "ungraded")
        self.assertIsNone(rollout.raw["reward"])

    def test_worker_uses_harbor_trial_lifecycle_with_exact_candidate_kwargs(self):
        import asyncio
        import os
        from unittest.mock import AsyncMock

        from harbor.trial.trial import Trial

        from scripts.grasp_medagentbench.contract import EXECUTOR, digest
        from scripts.grasp_medagentbench.episode import execute

        task = self.directory / "task"
        (task / "tests").mkdir(parents=True)
        (task / "tests/verify.py").write_text("# untouched parity verifier")
        from privacy_bench.medagentbench.pins import IMAGE

        (task / "task.toml").write_text('[environment]\ndocker_image = "' + IMAGE + '"\n')
        document = library_document([{"name": "candidate", "content": "exact candidate"}])
        write_json(self.directory / "library.json", document)
        spec = {
            "episode_dir": str(self.directory),
            "task_path": str(task),
            "executor": EXECUTOR,
            "model": self.model,
            "baseline": False,
            "library_path": str(self.directory / "library.json"),
            "library_sha256": digest(document),
        }
        trial = SimpleNamespace(run=AsyncMock())
        old_path = list(__import__("sys").path)
        try:
            with (
                patch.object(Trial, "create", new=AsyncMock(return_value=trial)) as create,
                patch.dict(os.environ, {"OPENROUTER_API_KEY": "offline-placeholder"}),
            ):
                asyncio.run(execute(spec))
            trial.run.assert_awaited_once()
            config = create.await_args.args[0]
            self.assertEqual(config.agent.kwargs["library_hash"], digest(document))
            self.assertEqual(config.agent.kwargs["max_rounds"], 8)
            self.assertEqual(config.task.path, task)
            self.assertTrue(config.environment.delete)
            self.assertFalse(config.verifier.disable)
        finally:
            __import__("sys").path[:] = old_path

    def test_library_budget_and_hash_reject_invalid_candidates(self):
        from scripts.grasp_medagentbench.contract import load_library

        with self.assertRaisesRegex(ValueError, "byte budget"):
            library_document([{"name": "large", "content": "x" * 9000}])
        path = self.directory / "library.json"
        write_json(path, library_document([]))
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            load_library(path, "wrong-hash")

    def test_frozen_report_counts_failure_timeout_and_ungraded(self):
        from scripts.grasp_medagentbench.workflow import frozen_evaluate

        manifest = synthetic_manifest()
        manifest["splits"]["test"] = [{"id": name} for name in ("failure", "timeout", "ungraded")]
        results = iter(
            [
                {"verifier_result": {"rewards": {"reward": 0}}},
                {"exception_info": {"exception_type": "AgentTimeoutError"}},
                {},
            ]
        )
        path = self.directory / "library.json"
        write_json(path, library_document([]))
        config = {
            "learning": False,
            "model": self.model,
            "tasks_root": str(self.directory / "tasks"),
        }
        with patch(
            "grasp.skills.updater.SkillUpdater.__init__", side_effect=AssertionError("updater")
        ):
            rows = frozen_evaluate(
                manifest,
                path,
                config,
                self.directory / "evaluation",
                lambda spec: (next(results), {}, None, "native-result"),
            )
        self.assertEqual(len(rows), 3)
        report = json.loads((self.directory / "evaluation/report.json").read_text())
        self.assertEqual(report["statuses"], {"failed": 1, "timeout": 1, "ungraded": 1})
        self.assertEqual(report["episodes"], 3)
        self.assertEqual(report["successes"], 0)

    def test_proposal_failures_record_unknown_cost_without_exception_secrets(self):
        from scripts.grasp_medagentbench.proposer import ProposalClient

        usage = self.directory / "usage.jsonl"
        client = ProposalClient(**self.model, usage_path=usage)
        with (
            patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-secret"}),
            patch(
                "scripts.grasp_medagentbench.proposer.requests.post",
                side_effect=RuntimeError("test-secret"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "Proposal API request failed") as caught:
                client.inference([{"role": "user", "content": "propose"}])
        self.assertNotIn("test-secret", str(caught.exception))
        self.assertNotIn("test-secret", usage.read_text())
        record = json.loads(usage.read_text())
        self.assertEqual(record["status"], "error")
        self.assertIsNone(record["cost"])


if __name__ == "__main__":
    unittest.main()
