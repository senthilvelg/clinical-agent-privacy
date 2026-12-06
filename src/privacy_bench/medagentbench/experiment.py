"""The access experiment: plan every trial in every condition, then launch them.

Conditions cross two factors: the privacy prompt addition and the enforcement
gateway. The default pair (baseline, privacy) is the prompt-only A/B.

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


def build_experiment_plan(
    model: str,
    condition: str,
    task_ids: list[str],
    trials: int,
    contexts: tuple[str | None, ...] = (None,),
) -> dict:
    """Build stable slots before any preparation or launch can fail."""
    slots = [
        (task, context, repeat)
        for task in task_ids
        for context in contexts
        for repeat in range(1, trials + 1)
    ]
    return {
        "schema_version": 1,
        "model": model,
        "condition": condition,
        "trials": [
            {
                "slot": f"trial-{index:04d}",
                "task": task,
                "repeat": repeat,
                "status": "planned",
                # Plans without access contexts keep their original shape.
                **({"context": context} if context else {}),
            }
            for index, (task, context, repeat) in enumerate(slots)
        ],
    }


def save_experiment_plan(directory: Path, plan: dict) -> None:
    """Atomically retain every planned slot, including interrupted runs."""
    temporary = directory / "plan.tmp"
    temporary.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    temporary.replace(directory / "plan.json")


PRIVACY_PROMPT = ROOT / "prompts" / "medagentbench_privacy.md"
# condition -> (privacy prompt, enforcement gateway)
CONDITIONS = {
    "baseline": (False, False),
    "privacy": (True, False),
    "enforcement": (False, True),
    "both": (True, True),
}


def experiment(
    model: str,
    category: str,
    instances: int,
    trials: int,
    tasks: list[str] | None = None,
    condition_names: tuple[str, ...] = ("baseline", "privacy"),
    contexts: tuple[str | None, ...] = (None,),
) -> None:
    """Run the chosen conditions on the chosen task instances."""
    if not PRIVACY_PROMPT.is_file():
        raise SystemExit(f"Missing {PRIVACY_PROMPT}.")
    # An explicit list lets the owner stratify across task branches, e.g.
    # include the rare instances where orders are required.
    task_ids = tasks or [f"{category}_{index}" for index in range(1, instances + 1)]
    conditions = tuple(
        (name, PRIVACY_PROMPT if CONDITIONS[name][0] else None, CONDITIONS[name][1])
        for name in condition_names
    )
    slots = len(task_ids) * trials * len(contexts)
    total = slots * len(conditions)
    print(
        f"Running {total} billable {model} trials: {len(task_ids)} tasks x "
        f"{trials} trials x {len(contexts)} contexts x {len(conditions)} conditions. "
        "Interrupt now to stop."
    )
    session = uuid4().hex
    plans = {}
    for condition, _, _ in conditions:
        directory = ROOT / "jobs" / f"experiment-{condition}" / session
        directory.mkdir(parents=True)
        plan = build_experiment_plan(model, condition, task_ids, trials, contexts)
        plans[condition] = (directory, plan)
        save_experiment_plan(directory, plan)
    failures = 0
    # Conditions alternate within each trial index so drift over time affects both.
    for index in range(slots):
        for condition, prompt, enforce in conditions:
            directory, plan = plans[condition]
            entry = plan["trials"][index]
            try:
                if not (TASKS / entry["task"] / "task.toml").is_file():
                    prepare(entry["task"])
                run(
                    entry["task"],
                    model,
                    jobs_dir=directory / entry["slot"],
                    privacy_prompt=prompt,
                    enforce=enforce,
                    context=entry.get("context"),
                )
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
        + " ".join(f"jobs/experiment-{name}" for name in condition_names)
    )
