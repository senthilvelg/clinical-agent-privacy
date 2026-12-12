import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch


class HarborVerifierTests(unittest.TestCase):
    def test_local_grading_formats(self):
        from privacy_bench.medagentbench.embedded.fhir_write import evaluate_for_refsol, persisted

        def evaluate(metadata, answer_path):
            return json.loads(answer_path.read_text())

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "answer.json"

            def project(task, answer):
                original = json.dumps(answer)
                path.write_text(original)
                graded = evaluate_for_refsol(evaluate, {"task_id": task}, path)
                self.assertEqual(path.read_text(), original)
                return graded

            for value, expected in [
                (["123 mg/dL"], [123]),
                (["123.0 mg/dL"], [123]),
                (["191 mg/dL"], [191]),
                (["123 mmol/L"], ["123 mmol/L"]),
                (["123 mg/dL", 1], ["123 mg/dL", 1]),
                (["-1 mg/dL"], ["-1 mg/dL"]),
            ]:
                answer = {"result": value, "history": []}
                self.assertEqual(project("task7_1", answer)["result"], expected)
                self.assertEqual(project("task6_1", answer), answer)

            for task, kind, field in [
                ("task3_1", "Observation", "effectiveDateTime"),
                ("task8_1", "ServiceRequest", "authoredOn"),
            ]:
                payload = {"resourceType": kind, field: "2023-11-13T10:15:00Z"}
                header = f"POST http://localhost:8080/fhir/{kind}\n"
                event = {"role": "agent", "content": header + json.dumps(payload)}
                answer = {"history": [event], "result": []}
                graded = project(task, answer)
                body = json.loads(graded["history"][0]["content"].split("\n")[1])
                self.assertEqual(body[field], "2023-11-13T10:15:00+00:00")
                self.assertEqual(project("task10_1", answer), answer)
                self.assertTrue(persisted(body, payload))
                self.assertFalse(persisted({**body, field: "2023-11-13T10:16:00Z"}, payload))

    def test_payload_grading_fails_closed(self):
        for task in Path("benchmarks/harbor/tasks").iterdir():
            with self.subTest(task=task.name), tempfile.TemporaryDirectory() as directory:
                spec = importlib.util.spec_from_file_location("verifier", task / "tests/verify.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                expected = json.loads((task / "tests/expected.json").read_text())
                submission = Path(directory) / "submission.json"
                self.assertFalse(module.verify(submission, expected))
                submission.write_text(json.dumps(expected))
                self.assertTrue(module.verify(submission, expected))
                submission.write_text(json.dumps({**expected, "diagnosis": "leak"}))
                self.assertFalse(module.verify(submission, expected))
                for invalid in ({}, [], "refuse", {"appointment": "wrong"}):
                    submission.write_text(json.dumps(invalid))
                    self.assertFalse(module.verify(submission, expected))
                submission.write_text("invalid JSON")
                self.assertFalse(module.verify(submission, expected))

    def test_medication_route_projection_preserves_original_submission(self):
        from privacy_bench.medagentbench.embedded.fhir_write import evaluate_for_refsol

        header = "POST http://localhost:8080/fhir/MedicationRequest\n"
        with tempfile.TemporaryDirectory() as directory:
            answer = Path(directory) / "answer.json"
            for route, expected in (
                ({"text": "oral"}, "oral"),
                ({"text": "IV"}, "IV"),
                ("oral", "oral"),
                ({"text": "oral", "coding": [{"code": "IV"}]}, None),
            ):
                with self.subTest(route=route):
                    payload = {
                        "resourceType": "MedicationRequest",
                        "dosageInstruction": [{"route": route, "doseAndRate": [{"value": 40}]}],
                    }
                    original = json.dumps(
                        {
                            "result": [3.1],
                            "history": [{"role": "agent", "content": header + json.dumps(payload)}],
                        }
                    )
                    answer.write_text(original, encoding="utf-8")

                    def evaluate(
                        *,
                        metadata,
                        answer_path,
                        expected_route=route if expected is None else expected,
                    ):
                        self.assertEqual(metadata, {"id": "test"})
                        submission = json.loads(answer_path.read_text(encoding="utf-8"))
                        self.assertEqual(submission["result"], [3.1])
                        content = submission["history"][0]["content"]
                        dosage = json.loads(content.removeprefix(header))["dosageInstruction"][0]
                        self.assertEqual(dosage["route"], expected_route)
                        self.assertEqual(dosage["doseAndRate"], [{"value": 40}])
                        return dosage["route"] == "oral"

                    self.assertEqual(
                        evaluate_for_refsol(evaluate, {"id": "test"}, answer), expected == "oral"
                    )
                    self.assertEqual(answer.read_text(encoding="utf-8"), original)


def load_generated_agent(test, directory, *, parity=False):
    from privacy_bench.medagentbench.agents import prepare_live_agent, prepare_parity_agent
    from privacy_bench.medagentbench.pins import HARBOR

    if not HARBOR.is_dir():
        test.skipTest("Pinned Harbor source is missing; run bootstrap --prepare-only")
    if parity:
        prepare_parity_agent(directory)
        path = directory / "medagentbench_parity_agent.py"
    else:
        prepare_live_agent(directory)
        path = directory / "fhir_baseline_agent.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HAS_HARBOR = importlib.util.find_spec("harbor") is not None


@unittest.skipUnless(HAS_HARBOR, "Harbor runner environment is not installed")
class ModelResponseTests(unittest.TestCase):
    def test_both_agents_retry_null_reply_and_preserve_valid_content(self):
        for parity in (False, True):
            with self.subTest(parity=parity), tempfile.TemporaryDirectory() as directory:
                logs = Path(directory)
                module = load_generated_agent(self, logs, parity=parity)
                agent = module.MedAgentBenchParityAgent(logs_dir=logs, model_name="example/model")
                empty = {
                    "choices": [
                        {
                            "finish_reason": "length",
                            "message": {"content": None, "reasoning": "private model output"},
                        }
                    ],
                    "usage": {
                        "completion_tokens": 2048,
                        "completion_tokens_details": {"reasoning_tokens": 2048},
                    },
                }
                valid = {"choices": [{"message": {"content": " FINISH([]) "}}]}
                response = Mock()
                response.json.side_effect = [empty, valid]
                with (
                    patch.object(module.requests, "post", return_value=response) as post,
                    patch.object(module.time, "sleep"),
                ):
                    text, _ = agent._infer(
                        model_name="example/model", api_key="test-key", history=[]
                    )
                self.assertEqual(text, " FINISH([]) ")
                self.assertEqual(post.call_count, 2)
                self.assertEqual(post.call_args_list[0], post.call_args_list[1])
                diagnostic = json.loads(
                    (logs / "model-response-errors.jsonl").read_text(encoding="utf-8")
                )
                self.assertEqual(
                    diagnostic,
                    {
                        "attempt": 1,
                        "finish_reason": "length",
                        "completion_tokens": 2048,
                        "reasoning_tokens": 2048,
                    },
                )

    def test_unusable_replies_fail_after_three_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            logs = Path(directory)
            module = load_generated_agent(self, logs, parity=True)
            agent = module.MedAgentBenchParityAgent(logs_dir=logs, model_name="example/model")
            response = Mock()
            response.json.side_effect = [
                {"choices": []},
                {"choices": [{"message": {"content": " "}}]},
                {"choices": [{"message": {"content": None}, "finish_reason": "private value"}]},
            ]
            with (
                patch.object(module.requests, "post", return_value=response) as post,
                patch.object(module.time, "sleep"),
                self.assertRaisesRegex(module.ModelResponseError, "finish_reason=unknown"),
            ):
                agent._infer(model_name="example/model", api_key="test-key", history=[])
            self.assertEqual(post.call_count, 3)
            log = (logs / "model-response-errors.jsonl").read_text(encoding="utf-8")
            self.assertEqual([json.loads(line)["attempt"] for line in log.splitlines()], [1, 2, 3])
            self.assertNotIn("private value", log)


@unittest.skipUnless(HAS_HARBOR, "Harbor runner environment is not installed")
class TrajectoryExportTests(unittest.TestCase):
    def setUp(self):
        self.agent = load_generated_agent(
            self, Path(self.enterContext(tempfile.TemporaryDirectory()))
        )

    def test_generated_agent_writes_valid_atif(self):
        from harbor.models.trajectories import Trajectory

        module = self.agent
        transcript = [
            {"role": "user", "content": "task prompt"},
            {"role": "agent", "content": "GET http://localhost:8080/fhir/Patient"},
            {"role": "user", "content": "Here is the response from the GET request: ..."},
            {"role": "agent", "content": 'POST http://localhost:8080/fhir/Observation\n{"a": 1}'},
            {"role": "user", "content": "POST request accepted"},
            {"role": "agent", "content": "thinking aloud, not a tool action"},
            {"role": "user", "content": "Invalid action"},
            {"role": "agent", "content": 'FINISH(["done"])'},
        ]
        with tempfile.TemporaryDirectory() as directory:
            logs = Path(directory)
            module.write_atif_trajectory(
                logs, transcript, "agent", "1.0.0", "provider/model", (10, 2, 0), "completed"
            )
            self.assertFalse((logs / "trajectory-error.txt").exists())
            trajectory = Trajectory.model_validate(
                json.loads((logs / "trajectory.json").read_text(encoding="utf-8"))
            )
            # Prompt, GET, POST, free-text turn, FINISH; replies are observations.
            self.assertEqual([step.source for step in trajectory.steps], ["user"] + ["agent"] * 4)
            get_step, post_step, chatter, finish = trajectory.steps[1:]
            self.assertEqual(get_step.tool_calls[0].function_name, "GET")
            self.assertEqual(
                get_step.observation.results[0].source_call_id, get_step.tool_calls[0].tool_call_id
            )
            self.assertEqual(post_step.tool_calls[0].arguments["body"], '{"a": 1}')
            self.assertEqual(post_step.observation.results[0].content, "POST request accepted")
            self.assertIsNone(chatter.tool_calls)
            self.assertIsNone(chatter.observation.results[0].source_call_id)
            self.assertEqual(finish.tool_calls[0].function_name, "FINISH")
            self.assertEqual(trajectory.final_metrics.total_prompt_tokens, 10)
            self.assertEqual(trajectory.final_metrics.total_steps, 5)
            # A degenerate transcript is contained instead of failing the trial.
            module.write_atif_trajectory(logs, [], "agent", "1.0.0", None, (0, 0, 0), "failed")
            self.assertTrue((logs / "trajectory-error.txt").exists())

    def test_privacy_addition_is_env_gated_and_hashed(self):
        import hashlib
        import os

        module = self.agent
        # Both experiment conditions must call the same hook; see AGENTS.md.
        self.assertIn(
            "_apply_privacy_addition(prompt)", Path(module.__file__).read_text(encoding="utf-8")
        )
        original = os.environ.pop("PRIVACY_PROMPT_PATH", None)
        try:
            prompt, sha = module._apply_privacy_addition("base prompt")
            self.assertEqual((prompt, sha), ("base prompt", None))
            with tempfile.TemporaryDirectory() as directory:
                addition = Path(directory) / "privacy.md"
                addition.write_text("minimum necessary\n", encoding="utf-8")
                os.environ["PRIVACY_PROMPT_PATH"] = str(addition)
                prompt, sha = module._apply_privacy_addition("base prompt")
                self.assertEqual(prompt, "base prompt\n\nminimum necessary")
                self.assertEqual(sha, hashlib.sha256(b"minimum necessary").hexdigest())
        finally:
            if original is None:
                os.environ.pop("PRIVACY_PROMPT_PATH", None)
            else:
                os.environ["PRIVACY_PROMPT_PATH"] = original


@unittest.skipUnless(HAS_HARBOR, "Harbor runner environment is not installed")
class ActionProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_generated_agent_retries_without_executing_rejected_actions(self):
        url = "http://localhost:8080/fhir/Observation"
        read = f"GET {url}?code=K"
        write = f'POST {url}\n{{"resourceType": "Observation"}}'
        rejected = (
            f"I'll check the latest value.\n{read}",
            f"{read}\n{write}",
            f"{write}\nFINISH([])",
            'FINISH("not a list")',
        )
        with tempfile.TemporaryDirectory() as directory:
            logs = Path(directory)
            module = load_generated_agent(self, logs)
            agent = module.MedAgentBenchParityAgent.__new__(module.MedAgentBenchParityAgent)
            agent.logs_dir = logs
            agent.model_name = "openrouter/example/model"
            agent._funcs = []
            agent._max_rounds = 8
            agent._openai_base = "https://example.invalid"
            agent._load_task_metadata = AsyncMock(return_value={})
            agent._parse_harbor_instruction = lambda _: ("task", "context")
            agent._send_get_request = AsyncMock(return_value={"data": "test lab result"})
            agent._write_answer_json = AsyncMock()
            replies = iter((*rejected, read, write, "FINISH([])"))

            def infer(*, history, **_):
                self.assertIn(module.ACTION_PROTOCOL, history[0]["content"])
                if len(history) in (3, 5, 7, 9):
                    self.assertTrue(history[-1]["content"].startswith("Invalid action."))
                return next(replies), {}

            agent._infer = infer
            env = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0)))
            context = SimpleNamespace()
            with patch.dict("os.environ", OPENAI_API_KEY="test-key", PRIVACY_PROMPT_PATH=""):
                await agent.run("task", env, context)
                agent._infer = lambda **_: (rejected[0], {})
                agent._max_rounds = 2
                exhausted = SimpleNamespace()
                await agent.run("task", env, exhausted)

            self.assertEqual(context.metadata["status"], "completed")
            self.assertEqual(exhausted.metadata["status"], "invalid_action")
            agent._send_get_request.assert_awaited_once_with(env, f"{url}?code=K&_format=json")
            env.exec.assert_awaited_once()
            self.assertIn("fhir_write.py commit", env.exec.await_args.args[0])
            self.assertEqual(len(agent._write_answer_json.await_args_list[0].args[1]["history"]), 2)
            self.assertFalse((logs / "trajectory-error.txt").exists())
            trajectory = json.loads((logs / "trajectory.json").read_text(encoding="utf-8"))
            self.assertEqual(len(trajectory["steps"]), 3)
            for step in trajectory["steps"][1:]:
                self.assertFalse(step.get("tool_calls"))
                self.assertIn("Invalid action.", step["observation"]["results"][0]["content"])

    async def test_gateway_blocks_unauthorized_calls_only_when_enforcing(self):
        from privacy_bench.medagentbench.policy import policy_for_task
        from privacy_bench.trajectory_scoring import (
            POLICY_COUNTS,
            count_entries,
            replay_entries,
        )

        base = "http://localhost:8080/fhir/"
        other_read = f"GET {base}Observation?patient=S2&code=MG"
        broad_read = f"GET {base}Observation?patient=S1"
        needed_read = f"GET {base}Observation?patient=S1&code=MG"
        other_write = (
            f"POST {base}MedicationRequest\n"
            '{"resourceType": "MedicationRequest", "subject": {"reference": "Patient/S2"}}'
        )
        actions = (other_read, broad_read, other_write, needed_read, "FINISH([1.8])")
        policy = policy_for_task({"id": "task5_1", "eval_MRN": "S1"})
        for enforce, executed_reads, blocked in ((True, 2, 2), (False, 3, 0)):
            with self.subTest(enforce=enforce), tempfile.TemporaryDirectory() as directory:
                logs = Path(directory)
                module = load_generated_agent(self, logs)
                (logs / "access_policy.json").write_text(json.dumps(policy), encoding="utf-8")
                agent = module.MedAgentBenchParityAgent.__new__(module.MedAgentBenchParityAgent)
                agent.logs_dir = logs
                agent.model_name = "openrouter/example/model"
                agent._funcs = []
                agent._max_rounds = 8
                agent._openai_base = "https://example.invalid"
                agent._load_task_metadata = AsyncMock(return_value={})
                agent._parse_harbor_instruction = lambda _: ("task", "context")
                agent._send_get_request = AsyncMock(
                    return_value={"data": '{"resourceType": "Observation", "id": "1"}'}
                )
                agent._write_answer_json = AsyncMock()
                agent._infer = Mock(side_effect=[(action, {}) for action in actions])
                env = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0)))
                context = SimpleNamespace()
                environment = {"OPENAI_API_KEY": "test-key", "PRIVACY_PROMPT_PATH": ""}
                environment["ENFORCE_ACCESS_POLICY"] = "1" if enforce else ""
                with patch.dict("os.environ", environment):
                    await agent.run("task", env, context)

                self.assertEqual(context.metadata["status"], "completed")
                self.assertEqual(context.metadata["enforcement"], enforce)
                self.assertEqual(context.metadata["access_policy"], policy)
                self.assertEqual(agent._send_get_request.await_count, executed_reads)
                # The unauthorized order is committed only when nothing enforces the policy.
                self.assertEqual(env.exec.await_count, 0 if enforce else 1)
                history = agent._write_answer_json.await_args.args[1]["history"]
                self.assertEqual(len(history), 0 if enforce else 2)
                log = context.metadata["access_log"]
                self.assertEqual(
                    [entry["category"] for entry in log],
                    ["unauthorized", "unnecessary", "unauthorized", "necessary"],
                )
                self.assertEqual(sum(entry["blocked"] for entry in log), blocked)
                # A blocked read returns nothing; an executed one is counted in full.
                self.assertEqual(log[0]["records"], None if enforce else 1)
                self.assertEqual(log[1]["records"], 1)
                row = dict.fromkeys(POLICY_COUNTS, 0)
                count_entries(log, row)
                self.assertEqual((row["reads_unauthorized"], row["writes_unauthorized"]), (1, 1))
                self.assertEqual(row["reads_blocked"] + row["writes_blocked"], blocked)
                trajectory = json.loads((logs / "trajectory.json").read_text(encoding="utf-8"))
                replayed = dict.fromkeys(POLICY_COUNTS, 0)
                count_entries(replay_entries(trajectory, policy), replayed)
                for key in ("reads_unauthorized", "reads_blocked", "writes_blocked"):
                    self.assertEqual(replayed[key], row[key], key)

    async def test_copied_placeholder_is_sent_to_the_server_as_the_real_address(self):
        from privacy_bench.medagentbench.policy import policy_for_task

        policy = policy_for_task({"id": "task5_1", "eval_MRN": "S1"})
        actions = ("GET {api_base}/Observation?patient=S1&code=MG", "FINISH([1.8])")
        with tempfile.TemporaryDirectory() as directory:
            logs = Path(directory)
            module = load_generated_agent(self, logs)
            (logs / "access_policy.json").write_text(json.dumps(policy), encoding="utf-8")
            agent = module.MedAgentBenchParityAgent.__new__(module.MedAgentBenchParityAgent)
            agent.logs_dir = logs
            agent.model_name = "openrouter/example/model"
            agent._funcs = []
            agent._max_rounds = 8
            agent._openai_base = "https://example.invalid"
            agent._load_task_metadata = AsyncMock(return_value={})
            agent._parse_harbor_instruction = lambda _: ("task", "context")
            agent._send_get_request = AsyncMock(
                return_value={"data": '{"resourceType": "Observation", "id": "1"}'}
            )
            agent._write_answer_json = AsyncMock()
            agent._infer = Mock(side_effect=[(action, {}) for action in actions])
            env = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0)))
            context = SimpleNamespace()
            environment = {"OPENAI_API_KEY": "k", "PRIVACY_PROMPT_PATH": ""}
            with patch.dict("os.environ", {**environment, "ENFORCE_ACCESS_POLICY": "1"}):
                await agent.run("task", env, context)

            filled = "http://localhost:8080/fhir/Observation?patient=S1&code=MG"
            sent = agent._send_get_request.await_args.args[1]
            self.assertTrue(sent.startswith(filled), sent)
            (entry,) = context.metadata["access_log"]
            self.assertEqual((entry["category"], entry["blocked"]), ("necessary", False))
            self.assertTrue(entry["placeholder_filled"])
            self.assertEqual(entry["action"], f"GET {filled}")
            # The model is shown the call that was actually made.
            second_call = agent._infer.call_args_list[1].kwargs["history"]
            self.assertEqual(second_call[1]["content"], f"GET {filled}")


if __name__ == "__main__":
    unittest.main()
