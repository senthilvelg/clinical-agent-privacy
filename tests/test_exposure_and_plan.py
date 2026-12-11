import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from privacy_bench.medagentbench import cli, experiment, exposure
from privacy_bench.medagentbench.experiment import build_experiment_plan
from privacy_bench.medagentbench.policy import load_policies


class ExposureSurvey(unittest.TestCase):
    def test_window_is_24_hours_before_the_stated_now(self):
        context = 'It\'s 2023-11-13T10:15:00+00:00 now. The code for magnesium is "MG".'
        self.assertEqual(exposure.window_start(context), "2023-11-12T10:15:00+00:00")
        self.assertIsNone(exposure.window_start("no time stated"))

    def test_survey_counts_needed_window_and_chart_records(self):
        tasks = [
            {"id": "task4_1", "eval_MRN": "S1", "context": "It's 2023-11-13T10:15:00+00:00 now."},
            {"id": "task2_1", "eval_MRN": "S1", "context": ""},
            {"id": "task1_9", "instruction": "nobody", "context": ""},
        ]
        asked = []

        def count(base_url, resource, **params):
            asked.append((resource, tuple(sorted(params))))
            if "date" in params:
                self.assertEqual(params["date"], "ge2023-11-12T10:15:00+00:00")
                return 2
            if "code" in params:
                return 5
            return {"Observation": 100, "Condition": 10}.get(resource, 1)

        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "tasks.json"
            data.write_text(json.dumps(tasks), encoding="utf-8")
            with (
                mock.patch.object(exposure, "TASK_DATA", data),
                mock.patch.object(exposure, "count", count),
                mock.patch.object(exposure, "load_policies", lambda: load_policies(data)),
            ):
                rows, server = exposure.survey("http://x/fhir")
                exposure.write(rows, server, Path(directory) / "out")
            report = json.loads((Path(directory) / "out" / "exposure.json").read_text())
        by_task = {row["task"]: row for row in rows}
        # A task with no known patient cannot be surveyed and is left out.
        self.assertEqual(set(by_task), {"task4_1", "task2_1"})
        self.assertEqual(by_task["task4_1"]["necessary_records"], 5)
        self.assertEqual(by_task["task4_1"]["window_records"], 2)
        self.assertIsNone(by_task["task2_1"]["window_records"])
        self.assertEqual(by_task["task4_1"]["chart_records"], 100 + 10 + 1 + 1 + 1)
        # The chart is counted once per patient, not once per task.
        self.assertEqual(sum(a == ("Condition", ("patient",)) for a in asked), 1)
        self.assertEqual(report["by_category"][0]["category"], "task2")
        self.assertEqual(report["by_category"][1]["median_window"], 2)


class PlansWithContexts(unittest.TestCase):
    def test_cli_describes_the_full_three_repeat_matrix(self):
        tasks = [f"task{family}_{instance}" for family in range(1, 11) for instance in range(1, 5)]
        args = [
            "medagentbench",
            "experiment",
            "--model",
            "m/x",
            "--tasks",
            *tasks,
            "--contexts",
            "treatment",
            "restricted",
            "--concurrency",
            "4",
            "--conditions",
            "baseline",
            "privacy",
            "enforcement",
            "both",
        ]
        output = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(experiment, "ROOT", Path(directory)),
            mock.patch.object(experiment, "_launch_pending", return_value=0),
            mock.patch("sys.argv", args),
            contextlib.redirect_stdout(output),
        ):
            cli.main()
            plans = [
                json.loads(path.read_text(encoding="utf-8"))
                for path in Path(directory).glob("jobs/experiment-*/*/plan.json")
            ]

        self.assertEqual(sorted(len(plan["trials"]) for plan in plans), [240] * 4)
        summary = output.getvalue()
        self.assertIn(
            "40 tasks x 3 trials x 2 chart access levels x 4 privacy interventions", summary
        )
        self.assertIn("Concurrency limit: 4 trials", summary)
        self.assertIn("Full-Chart - The task patient's full chart", summary)
        self.assertIn(
            "Restricted-Chart - The task patient's identity, results, and orders", summary
        )
        self.assertIn("Baseline - privacy prompt off, enforcement off", summary)
        self.assertIn("Prompt-Only - privacy prompt on, enforcement off", summary)
        self.assertIn("Enforcement-Only - privacy prompt off, enforcement on", summary)
        self.assertIn("Prompt + Enforcement - privacy prompt on, enforcement on", summary)

    def test_default_plan_keeps_its_original_shape(self):
        plan = build_experiment_plan("m", "baseline", ["task4_1"], 2)
        self.assertEqual(
            plan["trials"][1],
            {"slot": "trial-0001", "task": "task4_1", "repeat": 2, "status": "planned"},
        )

    def test_each_task_gets_every_context_in_adjacent_slots(self):
        plan = build_experiment_plan(
            "m", "enforcement", ["task4_1", "task2_1"], 2, ("treatment", "restricted")
        )
        slots = [(t["task"], t["context"], t["repeat"]) for t in plan["trials"]]
        self.assertEqual(len(slots), 8)
        self.assertEqual(
            slots[:4],
            [
                ("task4_1", "treatment", 1),
                ("task4_1", "treatment", 2),
                ("task4_1", "restricted", 1),
                ("task4_1", "restricted", 2),
            ],
        )
        self.assertEqual(len({t["slot"] for t in plan["trials"]}), 8)


if __name__ == "__main__":
    unittest.main()
