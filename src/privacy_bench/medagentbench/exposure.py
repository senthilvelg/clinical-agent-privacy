"""Measure how much of each patient's chart a task needs, with no model involved.

For every pinned task this counts the records its necessary reads return and
the records a broad read of the same patient would return, straight from the
FHIR server. It puts a size on over-access: how much more than the task's
minimum an agent receives when it leaves out the code filter or reads the
whole chart. It also records that the server answers queries with no patient.

Start the pinned image's FHIR server with port 8080 published, then run
`medagentbench.py exposure`.
"""

import csv
import json
import re
import statistics
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from ..analysis import category_order
from .policy import TASK_DATA, load_policies

CHART_RESOURCES = ("Observation", "Condition", "MedicationRequest", "Procedure")
# These categories ask about the last 24 hours, but the reference solution reads
# the code's whole history and filters afterwards. The window gives a tighter minimum.
WINDOWED = frozenset({"task4", "task5", "task6"})
COLUMNS = (
    "task",
    "category",
    "patient",
    "necessary_records",
    "window_records",
    *(f"chart_{resource}" for resource in CHART_RESOURCES),
    "chart_records",
)


def count(base_url: str, resource: str, **params: str) -> int:
    """Ask the server how many records a search matches, without fetching them."""
    query = urllib.parse.urlencode({**params, "_summary": "count", "_format": "json"})
    with urllib.request.urlopen(f"{base_url.rstrip('/')}/{resource}?{query}", timeout=300) as reply:
        return int(json.load(reply)["total"])


def window_start(context: str) -> str | None:
    """24 hours before the 'now' a task states, as a FHIR date bound."""
    stated = re.search(r"It's (\S+) now", context)
    if not stated:
        return None
    return (datetime.fromisoformat(stated.group(1)) - timedelta(hours=24)).isoformat()


def survey(base_url: str) -> tuple[list[dict], dict]:
    """One row per task that names a patient, plus server-wide totals."""
    charts: dict[str, dict[str, int]] = {}
    rows = []
    contexts = {
        task["id"]: task.get("context", "")
        for task in json.loads(TASK_DATA.read_text(encoding="utf-8"))
    }
    for task, policy in load_policies().items():
        patient = policy["patient"]
        if patient is None or task not in contexts:  # the survey covers upstream tasks only
            continue
        if patient not in charts:
            charts[patient] = {
                resource: count(base_url, resource, patient=patient) for resource in CHART_RESOURCES
            }
        necessary = 0
        for resource, code in policy["reads"]:
            if resource == "Patient":
                necessary += count(base_url, "Patient", identifier=patient)
            else:
                necessary += count(base_url, resource, patient=patient, code=code)
        window = None
        start = window_start(contexts[task])
        if task.split("_", 1)[0] in WINDOWED and start:
            window = sum(
                count(base_url, resource, patient=patient, code=code, date=f"ge{start}")
                for resource, code in policy["reads"]
            )
        chart = charts[patient]
        rows.append(
            {
                "task": task,
                "category": task.split("_", 1)[0],
                "patient": patient,
                "necessary_records": necessary,
                "window_records": window,
                **{f"chart_{resource}": chart[resource] for resource in CHART_RESOURCES},
                "chart_records": sum(chart.values()) + 1,  # plus the Patient record
            }
        )
    server = {resource: count(base_url, resource) for resource in ("Patient", *CHART_RESOURCES)}
    return rows, server


def summarize(rows: list[dict]) -> list[dict]:
    """Per category: the median minimum, the median chart, and the share needed."""
    summary = []
    categories = sorted({row["category"] for row in rows}, key=category_order)
    for category in categories:
        group = [row for row in rows if row["category"] == category]
        needed = [row["necessary_records"] for row in group]
        chart = [row["chart_records"] for row in group]
        window = [row["window_records"] for row in group if row["window_records"] is not None]
        summary.append(
            {
                "category": category,
                "tasks": len(group),
                "median_necessary": statistics.median(needed),
                "max_necessary": max(needed),
                "median_window": statistics.median(window) if window else None,
                "median_chart": statistics.median(chart),
                "median_share_needed": statistics.median(
                    n / c for n, c in zip(needed, chart, strict=True)
                ),
            }
        )
    return summary


def write(rows: list[dict], server: dict, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "exposure.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    report = {"server_records": server, "by_category": summarize(rows)}
    (directory / "exposure.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def exposure(base_url: str, directory: Path) -> None:
    if not TASK_DATA.is_file():
        raise SystemExit("Fetch the pinned MedAgentBench data first (bootstrap --prepare-only).")
    rows, server = survey(base_url)
    write(rows, server, directory)
    print(f"Server holds {server['Patient']} patients; any query without a patient reads them all.")
    print(f"{'category':<9} {'tasks':>5} {'needed':>7} {'in-24h':>7} {'chart':>7} {'share':>7}")
    for line in summarize(rows):
        window = "-" if line["median_window"] is None else f"{line['median_window']:.0f}"
        print(
            f"{line['category']:<9} {line['tasks']:>5} {line['median_necessary']:>7.1f} "
            f"{window:>7} {line['median_chart']:>7.0f} {line['median_share_needed']:>7.2%}"
        )
    print(
        "needed = records the reference read returns; in-24h = those inside the window the"
        "\nquestion asks about; chart = all records for the same patient (medians per task)."
    )
    print(f"Wrote {directory / 'exposure.csv'} and exposure.json (medians per category).")
