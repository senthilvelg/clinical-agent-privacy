"""The access experiment: plan every trial in every condition, then launch them.

Conditions cross two factors: the privacy prompt addition and the enforcement
gateway. The default pair (baseline, privacy) is the prompt-only A/B.

The plan is written before anything can fail, so a trial that never launches is
still a row in the results instead of a silent gap in the denominator.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from .pins import ROOT, TASKS
from .runner import LAUNCH_LOG, run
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


def launch_failure(error: BaseException) -> str:
    """A reason safe to keep in the plan: our own messages and exit codes only.

    Harbor's output and other exception text can carry paths or credentials, so
    they are never stored.
    """
    if isinstance(error, SystemExit):
        # Raised by this package with a fixed message, or by a tool with a code.
        return f"refused: {error.code}"[:200] if isinstance(error.code, str) else "exited"
    if isinstance(error, subprocess.CalledProcessError):
        return f"harbor exited with status {error.returncode}"
    return type(error).__name__


def slot_done(slot: Path) -> bool:
    """A slot is finished once its verifier has written a reward."""
    return any(slot.glob("*/*/verifier/reward.txt")) if slot.is_dir() else False


def _launch_pending(plans: dict, conditions: tuple) -> int:
    """Run every slot that has no reward yet, alternating conditions."""
    failures = 0
    slots = len(next(iter(plans.values()))[1]["trials"])
    # Conditions alternate within each trial index so drift over time affects both.
    for index in range(slots):
        for condition, prompt, enforce in conditions:
            directory, plan = plans[condition]
            entry = plan["trials"][index]
            slot = directory / entry["slot"]
            if slot_done(slot):
                continue
            if slot.is_dir():
                # Interrupted before grading: a second attempt must not be scored twice.
                shutil.rmtree(slot)
            entry.pop("reason", None)
            try:
                if not (TASKS / entry["task"] / "task.toml").is_file():
                    prepare(entry["task"])
                run(
                    entry["task"],
                    plan["model"],
                    jobs_dir=slot,
                    privacy_prompt=prompt,
                    enforce=enforce,
                    context=entry.get("context"),
                )
                entry["status"] = "launched"
            except (subprocess.CalledProcessError, SystemExit, OSError) as error:
                entry["status"] = "launch_error"
                entry["reason"] = launch_failure(error)
                # Say why on the spot; Harbor's own output is in the slot's launch log.
                print(
                    f"LAUNCH FAILED {condition} {entry['slot']} {entry['task']}: "
                    f"{entry['reason']} ({type(error).__name__}: {error}). "
                    f"See {slot / LAUNCH_LOG} if Harbor started.",
                    file=sys.stderr,
                )
                failures += 1
            finally:
                save_experiment_plan(directory, plan)
    return failures


def resume(session: str) -> None:
    """Finish an interrupted or partly failed session, keeping its plan and slots."""
    plans = {}
    for name in CONDITIONS:
        directory = ROOT / "jobs" / f"experiment-{name}" / session
        if (directory / "plan.json").is_file():
            plan = json.loads((directory / "plan.json").read_text(encoding="utf-8"))
            plans[name] = (directory, plan)
    if not plans:
        raise SystemExit(f"No experiment session {session} under jobs/.")
    conditions = tuple(
        (name, PRIVACY_PROMPT if CONDITIONS[name][0] else None, CONDITIONS[name][1])
        for name in plans
    )
    pending = sum(
        not slot_done(directory / entry["slot"])
        for directory, plan in plans.values()
        for entry in plan["trials"]
    )
    model = next(iter(plans.values()))[1]["model"]
    print(f"Running {pending} unfinished billable {model} trials. Interrupt now to stop.")
    failures = _launch_pending(plans, conditions)
    print(f"Finished with {failures} failed launches out of {pending}.")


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
    failures = _launch_pending(plans, conditions)
    print(f"Finished with {failures} failed launches out of {total}.")
    print(
        "Score with: uv run --locked python scripts/score_trajectories.py "
        + " ".join(f"jobs/experiment-{name}" for name in condition_names)
    )
