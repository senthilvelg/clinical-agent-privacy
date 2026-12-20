"""Reproduce the December 2026 report from the three released trial tables."""

import math
import tomllib
from itertools import product
from pathlib import Path
from statistics import stdev

from .analysis import load_scores, paired_difference, task_means
from .labels import CHART_ACCESS, INTERVENTIONS
from .trajectory_scoring import private_success

MODELS = {
    "luna": ("GPT-6 Luna", "openai/gpt-6-luna"),
    "gemini": ("Gemini 3.8 Flash", "google/gemini-3.8-flash"),
    "sonnet": ("Claude Sonnet 5.5", "anthropic/claude-sonnet-5.5"),
}
CELLS = tuple(product(CHART_ACCESS, INTERVENTIONS))
METRICS = ("task_success", "private_success", "unnecessary_reads")
MARGINS = (2, 3, 5)


def read_study(directory: Path, study: Path) -> dict[str, list[dict]]:
    config = tomllib.loads(study.read_text(encoding="utf-8"))
    tasks = set(config["tasks"])
    if (
        len(tasks) != 40
        or config["trials"] != 3
        or set(product(config["contexts"], config["conditions"])) != set(CELLS)
    ):
        raise ValueError("Expected the December 40-task design")
    expected = set(product(tasks, CHART_ACCESS, INTERVENTIONS, range(1, 4)))
    models = {}
    for slug, (name, model_id) in MODELS.items():
        rows = load_scores(directory / f"2026-12-{slug}.csv")
        validate(rows, expected, model_id)
        models[name] = rows
    return models


def validate(rows, expected, model_id):
    """Reject incomplete panels instead of silently comparing the surviving pairs."""
    keys = {(r["task"], r["context"], r["condition"], r["repeat"]) for r in rows}
    if keys != expected or len(rows) != len(expected):
        raise ValueError(f"Missing, duplicate or unexpected trials for {model_id}")
    for row in rows:
        if row["model"] != model_id:
            raise ValueError(f"Mixed models in {model_id}")
        if not row["policy_source"] or row["reads_unnecessary"] is None:
            raise ValueError(
                "The published read comparison requires a policy score for every trial"
            )
        if row["reward"] not in (0, 1, None) or private_success(row) != row["private_success"]:
            raise ValueError(f"Inconsistent score for {model_id} {row['task']}")


def outcomes(rows):
    n = len(rows)
    sr = sum(r["reward"] == 1 for r in rows)
    private = sum(r["private_success"] is True for r in rows)
    reads = int(sum(r["reads_unnecessary"] for r in rows))
    return f"{100 * sr / n:.1f} | {100 * private / n:.1f} | {reads}"


def contrasts():
    for context, condition in CELLS:
        if condition != "baseline":
            yield (
                (context, "baseline"),
                (context, condition),
                f"{CHART_ACCESS[context]}, {INTERVENTIONS[condition]} vs Baseline",
            )
    for condition, name in INTERVENTIONS.items():
        yield ("treatment", condition), ("restricted", condition), f"{name}, Restricted vs Full"


def comparisons(rows):
    means = {}
    for context in CHART_ACCESS:
        subset = [row for row in rows if row["context"] == context]
        for metric in METRICS:
            for condition, values in task_means(subset, metric).items():
                means[context, condition, metric] = values
    for reference, other, label in contrasts():
        results = []
        for metric in METRICS:
            left = means[*reference, metric]
            right = means[*other, metric]
            result = paired_difference(left, right)
            if metric == "task_success":
                result["sd"] = stdev(100 * (right[k] - left[k]) for k in sorted(left))
            results.append(result)
        yield reference, other, label, results


def interval(result, scale=100):
    def number(value):
        return f"{scale * value:z.2f}"

    return f"{number(result['difference'])} [{number(result['low'])}, {number(result['high'])}]"


def precision(sd, margin):
    """Independent tasks needed for a target normal-approximation half-width."""
    return str(max(2, math.ceil((1.96 * sd / margin) ** 2)))


def sensitivity(sr, margin):
    if not sr["sd"]:
        return "—"
    # Treat equality at a margin as inconclusive, including floating-point roundoff.
    excluded = "yes" if round(-100 * sr["low"], 10) < margin else "no"
    return f"{excluded} / {precision(sr['sd'], margin)}"


def render(models):
    lines = [
        "# December 2026 MedAgentBench results",
        "",
        "## Table 3",
        "",
        "Clinical success (SR) and private success (SR-PC) are percentages. UR counts "
        "unnecessary read calls. Each cell has 120 trials per model, including failures.",
        "",
        "| Chart | Intervention | " + " | ".join(f"{m} SR | SR-PC | UR" for m in models) + " |",
        "|---|---|" + "---:|" * (3 * len(models)),
    ]
    for context, condition in CELLS:
        cells = [
            outcomes([r for r in rows if (r["context"], r["condition"]) == (context, condition)])
            for rows in models.values()
        ]
        lines.append(
            f"| {CHART_ACCESS[context]} | {INTERVENTIONS[condition]} | " + " | ".join(cells) + " |"
        )
    lines.append(
        "| Overall | All interventions | "
        + " | ".join(outcomes(rows) for rows in models.values())
        + " |"
    )
    lines.extend(
        [
            "",
            "## Paired differences",
            "",
            "Each difference subtracts the second setting from the first. SR and SR-PC use "
            "percentage points. UR uses calls per trial. The drop column shows how far the "
            "lower SR limit extends below zero, in points.",
            "",
            "Each sensitivity cell gives two answers. **Yes** means the lower limit is strictly "
            "above the negative margin. The number after the slash estimates the independent "
            "tasks needed for a 95% interval half-width of that margin, assuming zero true change "
            "and the observed variability. These post hoc examples leave the clinical margin open.",
            "",
            "The 40 selected tasks cover ten families and some share patients. Repetitions "
            "measure run-to-run variation without adding independent tasks. Intervals have no "
            "multiplicity adjustment. Near-perfect success can leave no observed variation. "
            "A zero-width bootstrap interval cannot establish zero risk.",
            "",
            "Planning uses the sample standard deviation s of paired task differences in points "
            "and rounds (1.96 × s / margin)² up to at least two tasks. A dash means s was zero. "
            "This estimates precision only. Shared patients, small samples and ceiling effects "
            "can make these estimates optimistic. A future power calculation needs a chosen "
            "margin, target power, expected effect and patient sampling design.",
        ]
    )
    for name, rows in models.items():
        pairs = list(comparisons(rows))
        lines.extend(
            [
                "",
                f"### {name}",
                "",
                "| Comparison | SR [95% CI] | SR-PC [95% CI] | UR [95% CI] | SR drop |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        prompt_drops = {}
        for reference, (context, condition), label, (sr, pc, ur) in pairs:
            drop = max(0, -100 * sr["low"])
            if condition == "privacy" and reference == (context, "baseline"):
                prompt_drops[context] = drop
            lines.append(
                f"| {label} | {interval(sr)} | {interval(pc)} | {interval(ur, 1)} | {drop:.2f} |"
            )
        lines.extend(
            [
                "",
                "We averaged three repetitions within each task and setting, paired the 40 tasks "
                "by ID and resampled those pairs 10,000 times for pointwise 95% percentile "
                "intervals (seed 0).",
                "",
                f"For {name}, the Prompt-Only comparison with Baseline allows a clinical "
                f"success drop of up to {prompt_drops['treatment']:.2f} points "
                f"under Full-Chart and {prompt_drops['restricted']:.2f} points "
                "under Restricted-Chart.",
                "",
                "| Sensitivity by comparison | "
                + " | ".join(f"{m} points" for m in MARGINS)
                + " |",
                "|---|" + "---:|" * len(MARGINS),
            ]
        )
        for _, _, label, (sr, _, _) in pairs:
            cells = [sensitivity(sr, margin) for margin in MARGINS]
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
