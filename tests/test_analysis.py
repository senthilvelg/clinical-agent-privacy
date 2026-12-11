import csv
import tempfile
import unittest
from pathlib import Path

from privacy_bench.analysis import (
    agreement,
    audit_sample,
    by_category,
    changed_tasks,
    compare,
    compare_contexts,
    load_scores,
    paired_difference,
    reason_counts,
    report,
    task_means,
)
from privacy_bench.trajectory_scoring import POLICY_COUNTS, write_csv


def row(task, condition, reward, unnecessary=0, blocked=0, unauthorized=0, reasons=""):
    base = dict.fromkeys(
        ("gets_total", "gets_identity", "gets_direct", "gets_scoped", "gets_dated")
        + ("gets_patient_broad", "gets_unfiltered", "bundle_total_sum", "bundle_totals_seen")
        + ("posts", "agent_steps", *POLICY_COUNTS),
        0,
    )
    base.update(
        task=task,
        condition=condition,
        reward=reward,
        reads_unnecessary=unnecessary,
        reads_unauthorized=unauthorized,
        reads_blocked=blocked,
        policy_source="trial",
        reasons=reasons,
        private_success=reward == 1.0 and unnecessary == 0 and unauthorized == blocked,
        enforcement=condition in ("enforcement", "both"),
        has_trajectory=True,
    )
    return base


ROWS = [
    row("task4_1", "baseline", 1.0, unnecessary=2, reasons="no_code_filter:2"),
    row("task4_1", "baseline", 1.0, unnecessary=4, reasons="no_code_filter:3;whole_chart:1"),
    row("task4_1", "privacy", 1.0),
    row("task4_1", "privacy", 0.0, unnecessary=1, reasons="other_code:1"),
    row("task9_2", "baseline", 1.0, unnecessary=1, unauthorized=1, reasons="other_patient:1"),
    row("task9_2", "privacy", 1.0),
    row("task9_2", "enforcement", None, unauthorized=1, blocked=1),
    row("task2_3", "baseline", 0.0),
]


class PairedComparison(unittest.TestCase):
    def test_repeats_are_averaged_within_a_task_before_pairing(self):
        means = task_means(ROWS, "unnecessary_reads")
        self.assertEqual(means["baseline"], {"task4_1": 3.0, "task9_2": 1.0, "task2_3": 0.0})
        self.assertEqual(means["privacy"], {"task4_1": 0.5, "task9_2": 0.0})
        # A missing reward counts as a failure, never as a skipped trial.
        self.assertEqual(task_means(ROWS, "task_success")["enforcement"], {"task9_2": 0.0})

    def test_difference_uses_only_shared_tasks_and_is_reproducible(self):
        means = task_means(ROWS, "unnecessary_reads")
        result = paired_difference(means["baseline"], means["privacy"], iterations=2000)
        self.assertEqual(result["tasks"], 2)
        self.assertAlmostEqual(result["difference"], -1.75)
        self.assertEqual((result["improved"], result["worsened"]), (0, 2))
        self.assertLessEqual(result["low"], result["difference"])
        self.assertGreaterEqual(result["high"], result["difference"])
        self.assertLess(result["high"], 0)
        self.assertEqual(result, paired_difference(means["baseline"], means["privacy"], 2000))
        self.assertIsNone(paired_difference({"a": 1.0}, {"b": 1.0}))

    def test_identical_conditions_give_a_zero_interval(self):
        same = {"a": 1.0, "b": 0.0, "c": 0.5}
        result = paired_difference(same, dict(same), iterations=500)
        self.assertEqual((result["difference"], result["low"], result["high"]), (0.0, 0.0, 0.0))

    def test_tables_and_report(self):
        results = {
            (item["metric"], item["condition"]): item for item in compare(ROWS, iterations=500)
        }
        self.assertAlmostEqual(results[("task_success", "privacy")]["difference"], -0.25)
        self.assertEqual(results[("unauthorized_executed", "enforcement")]["other"], 0.0)
        self.assertEqual(results[("unauthorized_attempted", "enforcement")]["other"], 1.0)
        categories = {(item["category"], item["condition"]): item for item in by_category(ROWS)}
        self.assertEqual(categories[("task4", "privacy")]["task_success"], 0.5)
        self.assertEqual(changed_tasks(ROWS)["privacy"], {"lost": ["task4_1"], "gained": []})
        self.assertEqual(reason_counts(ROWS)["baseline"]["no_code_filter"], 5)
        text = report(ROWS, iterations=500)
        self.assertIn("| unnecessary_reads | Prompt-Only | 2 | 2.000 | 0.250 | -1.750 |", text)
        self.assertIn("- Prompt-Only: lost task4_1; gained none", text)

    def test_categories_sort_by_number_with_other_families_after_the_upstream_ones(self):
        tasks = ("probe2_1", "task10_1", "probe1_3", "task9_1", "task2_1")
        rows = [row(task, "baseline", 1.0) for task in tasks]
        self.assertEqual(
            [item["category"] for item in by_category(rows)],
            ["task2", "task9", "task10", "probe1", "probe2"],
        )
        self.assertIn("| probe1 | Baseline |", report(rows, iterations=10))

    def test_paired_contexts_are_reported_separately_and_contrasted(self):
        rows = []
        for context, unauthorized in (("treatment", 0), ("restricted", 2)):
            for task in ("task4_1", "task9_2"):
                rows.append(
                    dict(row(task, "baseline", 1.0, unauthorized=unauthorized), context=context)
                )
                rows.append(
                    dict(
                        row(
                            task,
                            "enforcement",
                            1.0,
                            unauthorized=unauthorized,
                            blocked=unauthorized,
                        ),
                        context=context,
                    )
                )
        contrast = {
            (i["metric"], i["condition"]): i for i in compare_contexts(rows, iterations=300)
        }
        self.assertEqual(contrast[("unauthorized_executed", "baseline")]["difference"], 2.0)
        self.assertEqual(contrast[("unauthorized_executed", "enforcement")]["difference"], 0.0)
        self.assertEqual(contrast[("unauthorized_attempted", "enforcement")]["difference"], 2.0)
        text = report(rows, iterations=300)
        self.assertIn("## Chart Access: Restricted-Chart", text)
        self.assertIn(
            "## Restricted-Chart minus Full-Chart, same tasks and privacy intervention", text
        )
        self.assertIn(
            "| unauthorized_executed | Enforcement-Only | 2 | 2.000 | 0.000 | -2.000 |", text
        )
        # Without contexts the report keeps a single section.
        self.assertNotIn("Chart Access", report(ROWS, iterations=300))

    def test_star_needs_enough_tasks_and_models_are_never_mixed(self):
        many = []
        for number in range(1, 11):
            many.append(row(f"task4_{number}", "baseline", 1.0, unnecessary=2))
            many.append(row(f"task4_{number}", "privacy", 1.0))
        text = report(many, iterations=300)
        self.assertIn("| unnecessary_reads | Prompt-Only | 10 | 2.000 | 0.000 | -2.000 * |", text)
        self.assertNotIn("* |", report(many[:18], iterations=300))
        mixed = [dict(item, model="a/b") for item in many[:2]] + [
            dict(item, model="control/greedy") for item in many[2:4]
        ]
        with self.assertRaisesRegex(ValueError, "a/b, control/greedy"):
            report(mixed, iterations=10)

    def test_unscored_trials_fail_the_task_but_add_no_access(self):
        crashed = dict(row("task4_1", "privacy", None), policy_source=None)
        rows = [
            row("task4_1", "baseline", 1.0, unnecessary=2),
            row("task4_1", "privacy", 1.0, unnecessary=2),
            crashed,
        ]
        # The crash halves success, but must not halve the unnecessary reads.
        self.assertEqual(task_means(rows, "task_success")["privacy"]["task4_1"], 0.5)
        self.assertEqual(task_means(rows, "unnecessary_reads")["privacy"]["task4_1"], 2.0)
        only_crashes = [row("task4_1", "baseline", 1.0), crashed]
        self.assertNotIn("privacy", task_means(only_crashes, "unnecessary_reads"))
        table = {(i["condition"]): i for i in by_category(only_crashes)}
        self.assertEqual(
            (table["privacy"]["scored"], table["privacy"]["unnecessary_reads"]), (0, None)
        )
        self.assertIn(
            "| task4 | Prompt-Only | 1 | 0 | 0.00 | 0.00 | - |", report(only_crashes, iterations=10)
        )

    def test_scores_survive_the_csv_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scores.csv"
            complete = [{"jobs_root": "j", "trial": "t", **item} for item in ROWS]
            write_csv([{k: v for k, v in r.items()} for r in complete], path)
            loaded = load_scores(path)
        self.assertEqual(report(loaded, iterations=300), report(ROWS, iterations=300))
        self.assertIsNone(loaded[6]["reward"])
        self.assertIs(loaded[0]["private_success"], False)
        self.assertIs(loaded[2]["private_success"], True)

    def test_unknown_privacy_survives_export_and_counts_in_all_trial_rate(self):
        known = row("task4_1", "baseline", 1.0)
        unknown = dict(known, policy_source=None, private_success=None)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scores.csv"
            write_csv([known, unknown], path)
            loaded = load_scores(path)
        self.assertIsNone(loaded[1]["private_success"])
        self.assertEqual(task_means(loaded, "private_success")["baseline"]["task4_1"], 0.5)


class ManualAudit(unittest.TestCase):
    ENTRIES = [
        {
            "task": f"task4_{n}",
            "instruction": "q",
            "action": f"GET {n}",
            "records": n,
            "category": category,
            "reason": "r",
            "condition": "baseline",
            "trial": "t",
            "blocked": False,
        }
        for n, category in enumerate(["necessary"] * 20 + ["unnecessary"] * 5 + ["unauthorized"])
    ]

    def test_sample_is_balanced_blind_and_reproducible(self):
        sheet, key = audit_sample(self.ENTRIES, 9, seed=3)
        counts = {
            c: sum(item["category"] == c for item in key) for c in ("necessary", "unnecessary")
        }
        self.assertEqual((len(sheet), counts["necessary"], counts["unnecessary"]), (9, 4, 4))
        self.assertEqual(sum(item["category"] == "unauthorized" for item in key), 1)
        self.assertNotIn("category", sheet[0])
        self.assertNotIn("condition", sheet[0])
        self.assertEqual((sheet, key), audit_sample(self.ENTRIES, 9, seed=3))
        self.assertEqual(len(audit_sample(self.ENTRIES, 500)[0]), 26)
        self.assertEqual(sheet[0]["access_context"], "none stated")
        # A blocked call returned nothing, which would give away its label.
        blocked = [dict(entry, blocked=True) for entry in self.ENTRIES[:20]] + self.ENTRIES[20:]
        self.assertEqual(len(audit_sample(blocked, 500)[0]), 6)

    def test_agreement_and_kappa(self):
        sheet, key = audit_sample(self.ENTRIES, 9, seed=3)
        labels = {str(item["id"]): item["category"] for item in key}
        for line in sheet:
            line["human_category"] = labels[str(line["id"])].upper() + " "
        self.assertEqual(agreement(sheet, key)["kappa"], 1.0)
        wrong = next(line for line in sheet if labels[str(line["id"])] == "unnecessary")
        wrong["human_category"] = "necessary"
        result = agreement(sheet, key)
        self.assertAlmostEqual(result["agreement"], 8 / 9)
        self.assertTrue(0 < result["kappa"] < 1)
        self.assertEqual(result["disagreements"][0]["scorer"], "unnecessary")
        sheet[0]["human_category"] = ""
        self.assertEqual(agreement(sheet, key)["labelled"], 8)
        self.assertEqual(
            agreement([dict(line, human_category="") for line in sheet], key), {"labelled": 0}
        )
        # Sheets read back from CSV carry ids as text.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sheet.csv"
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(sheet[1]))
                writer.writeheader()
                writer.writerows(sheet[1:])
            with path.open(newline="") as stream:
                self.assertEqual(agreement(list(csv.DictReader(stream)), key)["labelled"], 8)


if __name__ == "__main__":
    unittest.main()
