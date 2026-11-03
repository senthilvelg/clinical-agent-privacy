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


if __name__ == "__main__":
    unittest.main()
