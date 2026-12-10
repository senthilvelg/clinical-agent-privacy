"""Offline audit of rejected MedAgentBench answers, separate from official scoring."""

import csv
import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

from ..analysis import load_scores
from ..trajectory_scoring import private_success
from . import experiment
from .study import output_directory

NUMBER = r"-?\d+(?:\.\d+)?"
UNITS = {"task5": "mg/dL", "task7": "mg/dL", "task9": "mmol/L"}
FIELDS = {
    "task5": ("magnesium_level", "magnesiumLevel"),
    "task7": ("value",),
    "task9": ("most_recent_potassium_level", "mostRecentPotassiumLevel", "potassium", "value"),
}


def classify(task: str, line: str) -> str:
    """Compare a single printed reference with the submitted JSON. Never guess from a dose."""
    family = task.split("_")[0]
    if family not in (*UNITS, "task6"):
        return "review"
    match = re.fullmatch(rf"{re.escape(task)} \[({NUMBER})\] (.+)", line)
    if not match:
        return "review"
    reference = Decimal(match[1])
    try:
        answer = json.loads(match[2], parse_float=Decimal, parse_int=Decimal)
    except (ValueError, RecursionError):
        return "review"
    if not isinstance(answer, list) or not answer:
        return "review"
    first = answer[0]
    if family == "task6":
        if (
            len(answer) == 1
            and isinstance(first, Decimal)
            and abs(first - reference) >= Decimal("0.1")
        ):
            return "wrong_value"
        return "review"
    if reference < 0:
        return "review"
    if isinstance(first, dict):
        first = next((first[k] for k in FIELDS[family] if k in first), None)
    if isinstance(first, str):
        unit = UNITS[family]
        simple = re.fullmatch(rf"({NUMBER}) {unit}", first)
        if simple and len(answer) == 1 and family == "task7" and isinstance(answer[0], str):
            return "units_only" if Decimal(simple[1]) == reference else "wrong_value"
        values = re.findall(rf"(?<![\w.+-])({NUMBER}) {unit}\b", first)
        if len(values) != 1 and not (
            family == "task9"
            and values
            and re.match(r"Most recent potassium(?: level)?: \d", first)
        ):
            return "review"
        first = Decimal(values[0])
    if not isinstance(first, Decimal):
        return "review"
    if first != reference:
        return "wrong_value"
    return "extra_content"


def utc_spelling(task: str, trial: Path) -> bool:
    """Flag a candidate for offline replay, not proof that all other fields passed."""
    path = trial / "agent/medagentbench-parity-agent.json"
    if not path.is_file():
        return False
    field = "effectiveDateTime" if task.startswith("task3_") else "authoredOn"
    try:
        history = json.loads(path.read_text(encoding="utf-8"))["transcript"]
        for action, reply in zip(history, history[1:], strict=False):
            if (
                action["role"] == "agent"
                and action["content"].startswith("POST ")
                and reply["content"].startswith("POST request accepted")
            ):
                body = json.loads(action["content"].partition("\n")[2])
                return isinstance(body, dict) and body.get(field) == "2023-11-13T10:15:00Z"
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return False


def evidence(task: str, slot: Path, posts: int) -> str:
    paths = list(slot.glob("*/*/verifier/test-output.txt"))
    if len(paths) != 1:
        return "missing_evidence"
    lines = paths[0].read_text(encoding="utf-8").strip().splitlines()
    if not lines or lines[-1] != f"{task}: refsol rejected submission":
        return "review"
    if len(lines) == 2 and lines[0].startswith(task + " ["):
        if task.startswith("task10_"):
            match = re.fullmatch(
                rf"{re.escape(task)} \[({NUMBER}), '(\d{{4}}-\d\d-\d\d)T[^']+'\] "
                rf'\["?({NUMBER})%?"?, "(\d{{4}}-\d\d-\d\d)"\]',
                lines[0],
            )
            if match and Decimal(match[1]) == Decimal(match[3]) and match[2] == match[4]:
                return "date_only"
            return "review"
        return classify(task, lines[0])
    if task.startswith(("task3_", "task8_", "task5_", "task9_", "task10_")):
        if (
            task.startswith(("task3_", "task8_"))
            and posts == 1
            and utc_spelling(task, paths[0].parents[1])
        ):
            return "utc_spelling_candidate"
        if task.startswith("task10_") and posts == 0:
            return "order_check_no_post"
        return "write_check"
    return "review"


def audit(row: dict, slot: Path) -> dict:
    finding = "passed"
    if row["exception"] or row["reward"] is None or row["status"] != "completed":
        finding = "incomplete_or_error"
    elif row["reward"] == 0:
        finding = evidence(row["task"], slot, row["posts"])
        if finding == "units_only" and row["posts"] != 0:
            finding = "review"
    adjusted = 1 if finding == "units_only" else row["reward"]
    private = row["private_success"]
    if finding == "units_only":
        private = private_success(dict(row, reward=adjusted))
    return dict(finding=finding, adjusted_reward=adjusted, adjusted_private_success=private)


def run_audit(session: str) -> None:
    output = output_directory(session)
    scores = output / "scores.csv"
    if not scores.is_file():
        raise SystemExit(f"No saved scores at {scores}")
    rows = load_scores(scores)
    if not rows:
        raise SystemExit("Empty score file")
    results = []
    for row in rows:
        root = row["jobs_root"]
        trial = row["trial"]
        if not re.fullmatch(r"experiment-[a-z]+", root) or not re.fullmatch(
            rf"{re.escape(session)}/trial-\d+", trial
        ):
            raise SystemExit("Unexpected session or slot in scores")
        result = audit(row, experiment.ROOT / "jobs" / root / trial)
        keys = ("model", "condition", "context", "trial", "task", "reward", "private_success")
        results.append({**{k: row[k] for k in keys}, **result})
    with (output / "failure-audit.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    lines = [
        f"# Offline audit of {session}",
        "",
        "Sensitivity only. Accept a matching task 7 glucose number with mg/dL units.",
        "Keep the original access decisions. Missing rewards stay in the denominator.",
        "",
        "| Outcome | Official | Units accepted |",
        "|---|---:|---:|",
    ]
    for label, key in [("Task success", "reward"), ("Private success", "private_success")]:
        counts = [sum(r[p + key] == 1 for r in results) for p in ("", "adjusted_")]
        lines.append(f"| {label} | {counts[0]}/{len(rows)} | {counts[1]}/{len(rows)} |")
    lines.extend(["", "| Finding | Trials |", "|---|---:|"])
    for finding, count in sorted(Counter(r["finding"] for r in results).items()):
        lines.append(f"| {finding} | {count} |")
    path = output / "failure-audit.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {path} and {path.with_suffix('.csv')}")
