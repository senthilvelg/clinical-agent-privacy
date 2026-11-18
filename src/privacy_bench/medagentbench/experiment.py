"""The prompt-only access-minimization A/B: plan every trial, then launch them.

The plan is written before anything can fail, so a trial that never launches is
still a row in the results instead of a silent gap in the denominator.
"""

import json
import subprocess
from pathlib import Path
from uuid import uuid4

from .pins import ROOT, TASKS
from .runner import run
from .tasks import prepare


def build_experiment_plan(model: str, condition: str, task_ids: list[str], trials: int) -> dict:
    """Build stable slots before any preparation or launch can fail."""
    return {
        "schema_version": 1,
        "model": model,
        "condition": condition,
        "trials": [
            {"slot": f"trial-{index:04d}", "task": task, "repeat": repeat, "status": "planned"}
            for index, (task, repeat) in enumerate(
                (task, repeat) for task in task_ids for repeat in range(1, trials + 1)
            )
        ],
    }


def save_experiment_plan(directory: Path, plan: dict) -> None:
    """Atomically retain every planned slot, including interrupted runs."""
    temporary = directory / "plan.tmp"
    temporary.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    temporary.replace(directory / "plan.json")


def experiment(
    model: str,
    category: str,
    instances: int,
    trials: int,
    tasks: list[str] | None = None,
) -> None:
    """Run the prompt-only access-minimization A/B on chosen task instances."""
    prompt_path = ROOT / "prompts" / "medagentbench_privacy.md"
    if not prompt_path.is_file():
        raise SystemExit(f"Missing {prompt_path}.")
    # An explicit list lets the owner stratify across task branches, e.g.
    # include the rare instances where orders are required.
    task_ids = tasks or [f"{category}_{index}" for index in range(1, instances + 1)]
    conditions = (("baseline", None), ("privacy", prompt_path))
    total = len(task_ids) * trials * len(conditions)
    print(
        f"Running {total} billable {model} trials: {len(task_ids)} tasks x "
        f"{trials} trials x {len(conditions)} conditions. Interrupt now to stop."
    )
    session = uuid4().hex
    plans = {}
    for condition, _ in conditions:
        directory = ROOT / "jobs" / f"experiment-{condition}" / session
        directory.mkdir(parents=True)
        plan = build_experiment_plan(model, condition, task_ids, trials)
        plans[condition] = (directory, plan)
        save_experiment_plan(directory, plan)
    failures = 0
    # Conditions alternate within each trial index so drift over time affects both.
    for index in range(len(task_ids) * trials):
        for condition, prompt in conditions:
            directory, plan = plans[condition]
            entry = plan["trials"][index]
            try:
                if not (TASKS / entry["task"] / "task.toml").is_file():
                    prepare(entry["task"])
                run(entry["task"], model, jobs_dir=directory / entry["slot"], privacy_prompt=prompt)
                entry["status"] = "launched"
            except (subprocess.CalledProcessError, SystemExit, OSError):
                # Persist a safe category, never arbitrary exception text or credentials.
                entry["status"] = "launch_error"
                failures += 1
            finally:
                save_experiment_plan(directory, plan)
    print(f"Finished with {failures} failed launches out of {total}.")
    print(
        "Score with: uv run --locked python scripts/score_trajectories.py "
        "jobs/experiment-baseline jobs/experiment-privacy"
    )
