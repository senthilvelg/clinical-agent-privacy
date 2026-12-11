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
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4

from ..labels import CHART_ACCESS, intervention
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
CONTEXT_DESCRIPTIONS = {
    None: "Original task text with no added access policy statement.",
    "treatment": "The task patient's full chart is permitted for treatment.",
    "restricted": "The task patient's identity, results, and orders are permitted. "
    "The problem list and procedure history are outside this scope.",
}


class Pause(Exception):
    """Raised by a `before_trial` check to stop launching; the session stays resumable."""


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


def _launch_pending(
    plans: dict, conditions: tuple, concurrency: int, before_trial=None, after_trial=None
) -> int:
    """Alternate conditions within a task and run distinct tasks in parallel.

    `before_trial(entry, slot)` runs before each launch and may raise Pause. No
    further trial starts then, and the slots not yet run stay as they were.
    `after_trial(condition, entry)` runs after each attempt, for reporting only:
    an error in it is printed and never stops the run.
    """
    plan_lock = Lock()
    stop = Event()

    def launch_slot(condition, prompt, enforce, entry):
        directory, plan = plans[condition]
        slot = directory / entry["slot"]
        if slot_done(slot):
            return 0
        if before_trial is not None:
            before_trial(entry, slot)
        if slot.is_dir():
            # Interrupted before grading: a second attempt must not be scored twice.
            shutil.rmtree(slot)
        reason = None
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
        except (subprocess.CalledProcessError, SystemExit, OSError) as error:
            reason = launch_failure(error)
            print(
                f"LAUNCH FAILED {condition} {entry['slot']} {entry['task']}: "
                f"{reason} ({type(error).__name__}: {error}). "
                f"See {slot / LAUNCH_LOG} if Harbor started.",
                file=sys.stderr,
            )
        with plan_lock:
            entry.pop("reason", None)
            entry["status"] = "launched" if reason is None else "launch_error"
            if reason is not None:
                entry["reason"] = reason
            save_experiment_plan(directory, plan)
        if after_trial is not None:
            try:
                after_trial(condition, entry)
            except Exception as error:  # reporting must never stop a paid run
                print(f"Progress report failed ({type(error).__name__}: {error}).", file=sys.stderr)
        return int(reason is not None)

    slots = len(next(iter(plans.values()))[1]["trials"])
    pending = (
        (condition, prompt, enforce, plans[condition][1]["trials"][index])
        for index in range(slots)
        for condition, prompt, enforce in conditions
    )
    if concurrency == 1:
        return sum(launch_slot(*trial) for trial in pending)

    by_task = defaultdict(list)
    for trial in pending:
        by_task[trial[3]["task"]].append(trial)

    def launch_task(trials):
        failures = 0
        for trial in trials:
            if stop.is_set():
                break
            failures += launch_slot(*trial)
        return failures

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        try:
            futures = [pool.submit(launch_task, trials) for trials in by_task.values()]
            return sum(future.result() for future in as_completed(futures))
        finally:
            stop.set()


def session_plans(session: str) -> dict:
    """condition -> (directory, plan) for every condition the session planned."""
    plans = {}
    for name in CONDITIONS:
        directory = ROOT / "jobs" / f"experiment-{name}" / session
        if (directory / "plan.json").is_file():
            plan = json.loads((directory / "plan.json").read_text(encoding="utf-8"))
            plans[name] = (directory, plan)
    return plans


# A session ID is 32 hexadecimal characters, after the run's name when it has one:
# luna-full-60ed1caca09b4ee7b5545c5ba1ca5a97. It is the folder name everywhere.
RUN_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
SESSION = rf"(?:{RUN_NAME}-)?[0-9a-f]{{32}}"


def new_session(
    model: str,
    condition_names: tuple[str, ...],
    task_ids: list[str],
    trials: int,
    contexts: tuple[str | None, ...] = (None,),
    name: str | None = None,
) -> str:
    """Write one plan per condition under a fresh session ID, before any launch."""
    session = uuid4().hex if name is None else f"{name}-{uuid4().hex}"
    for condition in condition_names:
        directory = ROOT / "jobs" / f"experiment-{condition}" / session
        directory.mkdir(parents=True)
        plan = build_experiment_plan(model, condition, task_ids, trials, contexts)
        save_experiment_plan(directory, plan)
    return session


def resume(session: str, *, concurrency: int = 1, before_trial=None, after_trial=None) -> None:
    """Finish an interrupted or partly failed session, keeping its plan and slots."""
    plans = session_plans(session)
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
    print(f"Running {pending} unfinished billable {model} trials.")
    print(f"Concurrency limit: {concurrency} trials. Interrupt now to stop.", flush=True)
    failures = _launch_pending(plans, conditions, concurrency, before_trial, after_trial)
    print(f"Finished with {failures} failed launches out of {pending}.")


def experiment(
    model: str,
    category: str,
    instances: int,
    trials: int,
    tasks: list[str] | None = None,
    condition_names: tuple[str, ...] = ("baseline", "privacy"),
    contexts: tuple[str | None, ...] = (None,),
    *,
    concurrency: int = 1,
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
        f"{trials} trials x {len(contexts)} chart access levels x "
        f"{len(conditions)} privacy interventions."
    )
    print("Chart Access")
    for context in contexts:
        print(f"  {CHART_ACCESS.get(context, 'none')} - {CONTEXT_DESCRIPTIONS[context]}")
    print("Privacy Intervention")
    for name, prompt, enforce in conditions:
        print(
            f"  {intervention(name)} - privacy prompt {'on' if prompt else 'off'}, "
            f"enforcement {'on' if enforce else 'off'}"
        )
    print(f"Concurrency limit: {concurrency} trials. Interrupt now to stop.", flush=True)
    plans = session_plans(new_session(model, condition_names, task_ids, trials, contexts))
    failures = _launch_pending(plans, conditions, concurrency)
    print(f"Finished with {failures} failed launches out of {total}.")
    print(
        "Score with: uv run --locked python scripts/score_trajectories.py "
        + " ".join(f"jobs/experiment-{name}" for name in condition_names)
    )
