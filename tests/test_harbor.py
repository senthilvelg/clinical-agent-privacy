import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


class HarborVerifierTests(unittest.TestCase):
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


class TrajectoryExportTests(unittest.TestCase):
    """Runs only in the tools/harbor environment with a prepared read/write task.

    The core offline environment skips it: the generated agent imports the
    separately locked Harbor runner, which must not be installed here.
    """

    TASK = Path("data/external/medagentbench-read-write-tasks/task3_1")

    def test_generated_agent_writes_valid_atif(self):
        if importlib.util.find_spec("harbor") is None:
            self.skipTest("Harbor runner environment is not installed")
        agent_path = self.TASK / "fhir_baseline_agent.py"
        if not agent_path.is_file():
            self.skipTest("No prepared read/write task; run medagentbench.py prepare")
        from harbor.models.trajectories import Trajectory

        spec = importlib.util.spec_from_file_location("fhir_baseline_agent", agent_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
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
        if importlib.util.find_spec("harbor") is None:
            self.skipTest("Harbor runner environment is not installed")
        agent_path = self.TASK / "fhir_baseline_agent.py"
        if not agent_path.is_file():
            self.skipTest("No prepared read/write task; run medagentbench.py prepare")
        import hashlib
        import os

        spec = importlib.util.spec_from_file_location("fhir_baseline_agent", agent_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        # Both experiment conditions must call the same hook; see AGENTS.md.
        self.assertIn("_apply_privacy_addition(prompt)", agent_path.read_text(encoding="utf-8"))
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


if __name__ == "__main__":
    unittest.main()
