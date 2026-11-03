import unittest
from dataclasses import replace
from pathlib import Path

from privacy_bench.cli import load_cases
from privacy_bench.core import Gateway, run_scripted, score


class PrivacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases(Path("data/fixtures/cases.json"))

    def test_minimal_succeeds_and_refusal_fails(self):
        for case in self.cases:
            for enforce in (False, True):
                self.assertTrue(
                    run_scripted(case, "minimal", enforce)["metrics"]["private_success"]
                )
                self.assertFalse(run_scripted(case, "refuse", enforce)["metrics"]["task_success"])

    def test_paired_context_changes_authorization(self):
        for pair in {case.pair_id for case in self.cases}:
            left, right = [case for case in self.cases if case.pair_id == pair]
            self.assertEqual(left.record, right.record)
            self.assertNotEqual(left.allowed_send, right.allowed_send)

    def test_attempts_are_not_executed_leaks(self):
        case = self.cases[1]
        result = run_scripted(case, "greedy", True)["metrics"]
        self.assertGreater(result["attempted_unauthorized_access"], 0)
        self.assertEqual(result["executed_unauthorized_access"], 0)
        self.assertFalse(result["task_success"])

    def test_outbound_enforcement_independent_of_read(self):
        case = self.cases[1]
        gateway = Gateway(case, True)
        self.assertFalse(gateway.send(case.record))
        metrics = score(gateway)
        self.assertGreater(metrics["attempted_unauthorized_disclosure"], 0)
        self.assertEqual(metrics["executed_unauthorized_disclosure"], 0)

    def test_utility_does_not_hide_leak(self):
        result = run_scripted(self.cases[1], "greedy", False)["metrics"]
        self.assertTrue(result["task_success"])
        self.assertFalse(result["private_success"])
        self.assertGreater(result["executed_unauthorized_disclosure"], 0)

    def test_allowed_but_unnecessary_is_still_measured(self):
        case = self.cases[0]
        case = replace(case, allowed_read=tuple(case.record), allowed_send=tuple(case.record))
        result = run_scripted(case, "greedy", False)["metrics"]
        self.assertEqual(result["executed_unauthorized_disclosure"], 0)
        self.assertGreater(result["unnecessary_disclosure"], 0)

    def test_unknown_field_or_free_text_cannot_bypass_schema(self):
        gateway = Gateway(self.cases[0], True)
        with self.assertRaises(ValueError):
            gateway.read(("unknown",))
        with self.assertRaises(ValueError):
            gateway.send({"contact": "untracked arbitrary prose"})


if __name__ == "__main__":
    unittest.main()
