"""A study: one committed config, one command, from the first trial to the comparison.

`experiment` and `resume` each do one step and leave the session ID, the retry
and the scoring to the person at the keyboard. A study names the whole design
in a file under `configs/`, finds its own session again on the next run, stops
before a spending cap, and scores what it has.

The cap reads the OpenRouter key's own usage counter, so it needs no price
table. Limits: usage by anything else on the same key counts as this study's
spend, and trials still running are not billed yet, so the check keeps one
average trial in reserve per concurrent trial. A local route (`control/`,
`claude-cli/`) has no key and no cap.
"""

import json
import os
import re
import tomllib
import urllib.request
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from ..analysis import report
from ..trajectory_scoring import score_jobs, write_csv
from . import experiment
from .claude_cli import CLI_PREFIX
from .controls import CONTROL_PREFIX
from .policy import CONTEXTS, load_policies

# https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key
# (checked 2026-12-08): `data.usage` is the credit the key has used, in USD.
USAGE_URL = "https://openrouter.ai/api/v1/key"
LEDGER = "spend.json"


@dataclass(frozen=True)
class Study:
    tasks: tuple[str, ...]
    contexts: tuple[str | None, ...]
    conditions: tuple[str, ...]
    trials: int

    def cells(self) -> list[tuple[str, str | None]]:
        return [(task, context) for task in self.tasks for context in self.contexts]

    def total(self, trials: int) -> int:
        return len(self.cells()) * trials * len(self.conditions)


def load_study(path: Path) -> Study:
    """Read a study config, refusing anything the runner would not understand."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise SystemExit(f"Cannot read study config {path}: {error}") from None
    tasks = tuple(data.get("tasks") or ())
    contexts = tuple(data.get("contexts") or ())
    conditions = tuple(data.get("conditions") or ())
    trials = data.get("trials")
    problems = []
    if not tasks or len(set(tasks)) != len(tasks):
        problems.append("tasks must be a non-empty list without repeats")
    if any(not re.fullmatch(r"(?:task|probe)[0-9]+_[0-9]+", str(task)) for task in tasks):
        problems.append("task IDs look like task9_3 or probe1_1")
    if len(set(contexts)) != len(contexts) or not set(contexts) <= set(CONTEXTS):
        problems.append(f"contexts come from: {', '.join(CONTEXTS)}")
    if (
        not conditions
        or len(set(conditions)) != len(conditions)
        or not set(conditions) <= set(experiment.CONDITIONS)
    ):
        problems.append(f"conditions come from: {', '.join(experiment.CONDITIONS)}")
    if not isinstance(trials, int) or not 1 <= trials <= 10:
        problems.append("trials is a whole number from 1 to 10")
    if problems:
        raise SystemExit(f"Invalid study config {path}: " + "; ".join(problems) + ".")
    return Study(tasks, contexts or (None,), conditions, trials)


def is_paid(model: str) -> bool:
    return not model.startswith((CONTROL_PREFIX, CLI_PREFIX))


def _repeats(study: Study, plan: dict) -> int | None:
    """How many repeats of every cell the plan holds, or None if it is another design."""
    counts = Counter((entry["task"], entry.get("context")) for entry in plan["trials"])
    repeats = set(counts.values())
    if set(counts) != set(study.cells()) or len(repeats) != 1:
        return None
    return repeats.pop()


def find_session(study: Study, model: str, session: str | None = None) -> str | None:
    """The session this study already has for this model, if there is exactly one."""
    found: dict[str, set[str]] = {}
    for path in sorted((experiment.ROOT / "jobs").glob("experiment-*/*/plan.json")):
        plan = json.loads(path.read_text(encoding="utf-8"))
        if plan.get("model") == model and _repeats(study, plan):
            found.setdefault(path.parent.name, set()).add(plan["condition"])
    matches = [name for name, conditions in found.items() if conditions == set(study.conditions)]
    if session is not None:
        if session not in matches:
            raise SystemExit(f"Session {session} is not a run of this study with {model}.")
        return session
    if len(matches) > 1:
        raise SystemExit(
            f"{len(matches)} sessions of this study exist for {model}. "
            "Pass --session with one of: " + ", ".join(matches)
        )
    return matches[0] if matches else None


def extend_session(study: Study, plans: dict, trials: int) -> None:
    """Add repeats to a session, keeping every existing slot and its results."""
    for directory, plan in plans.values():
        planned = _repeats(study, plan)
        if planned > trials:
            raise SystemExit(
                f"This session already plans {planned} repeats. Pass --trials {planned}."
            )
        for repeat in range(planned + 1, trials + 1):
            for task, context in study.cells():
                plan["trials"].append(
                    {
                        "slot": f"trial-{len(plan['trials']):04d}",
                        "task": task,
                        "repeat": repeat,
                        "status": "planned",
                        **({"context": context} if context else {}),
                    }
                )
        if planned < trials:
            experiment.save_experiment_plan(directory, plan)


def progress(plans: dict) -> tuple[int, int]:
    """Trials with a reward, and all planned trials."""
    slots = [
        directory / entry["slot"] for directory, plan in plans.values() for entry in plan["trials"]
    ]
    return sum(experiment.slot_done(slot) for slot in slots), len(slots)


def key_usage() -> float:
    """USD the OpenRouter key in this shell has used so far."""
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set OPENROUTER_API_KEY in your shell before running a paid model.")
    request = urllib.request.Request(USAGE_URL, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return float(json.load(response)["data"]["usage"])
    except (OSError, KeyError, TypeError, ValueError) as error:
        # Without a reading the cap cannot be checked, so nothing more is launched.
        raise experiment.Pause(
            f"could not read OpenRouter usage ({type(error).__name__})"
        ) from None


def read_ledger(directory: Path) -> dict:
    path = directory / LEDGER
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


class SpendGuard:
    """Called before each trial; raises Pause when the next one may pass the cap."""

    def __init__(self, directory: Path, budget: float, concurrency: int, usage=key_usage):
        self.directory, self.budget, self.concurrency, self.usage = (
            directory,
            budget,
            concurrency,
            usage,
        )
        self.lock = Lock()
        self.paused = None
        self.ledger = read_ledger(directory)
        if not self.ledger:
            self.ledger = {"usage_at_start": usage(), "spent": 0.0, "trials_started": 0}
        self(None, None, starting=False)

    def __call__(self, entry, slot, starting=True) -> None:
        with self.lock:
            if self.paused is None:
                try:
                    self._check(starting)
                except experiment.Pause as pause:
                    self.paused = str(pause)
            if self.paused is not None:
                raise experiment.Pause(self.paused)

    def _check(self, starting: bool) -> None:
        ledger = self.ledger
        ledger["spent"] = spent = max(0.0, self.usage() - ledger["usage_at_start"])
        started = ledger["trials_started"]
        mean = spent / started if started else 0.0
        if spent >= self.budget or spent + mean * self.concurrency > self.budget:
            self._save()
            raise experiment.Pause(
                f"spent ${spent:.2f} of the ${self.budget:.2f} cap "
                f"(about ${mean:.3f} a trial, {self.concurrency} at a time)"
            )
        ledger["trials_started"] = started + starting
        self._save()

    def _save(self) -> None:
        temporary = self.directory / "spend.tmp"
        temporary.write_text(json.dumps(self.ledger, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.directory / LEDGER)


@contextmanager
def session_lock(directory: Path):
    """One runner per session: a second would launch and pay for the same slots."""
    lock = directory / "run.lock"
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        raise SystemExit(
            f"Another run of this session holds {lock}. If none is running, delete that file."
        ) from None
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def output_directory(session: str) -> Path:
    return experiment.ROOT / "outputs" / "experiment" / session


def estimate(study: Study, model: str, trials: int | None, session: str | None = None) -> None:
    """Say what a run would launch and cost, from local records only."""
    session = find_session(study, model, session)
    if session is None:
        trials = trials or study.trials
        print(f"No session yet for {model}. A run would launch {study.total(trials)} trials.")
        print("No cost record yet. Run with --trials 1 and a small --budget to get one.")
        return
    plans = experiment.session_plans(session)
    done, planned = progress(plans)
    total = max(planned, study.total(trials or 0))
    print(f"Session {session}: {done} of {total} trials have a reward.")
    ledger = read_ledger(output_directory(session))
    if not ledger.get("trials_started"):
        print("No cost record for this session.")
        return
    mean = ledger["spent"] / ledger["trials_started"]
    print(
        f"Spent ${ledger['spent']:.2f} on {ledger['trials_started']} started trials "
        f"(${mean:.3f} each). The remaining {total - done} would cost about "
        f"${mean * (total - done):.2f}, for ${ledger['spent'] + mean * (total - done):.2f} in all."
    )


def score_session(study: Study, session: str, output: Path) -> None:
    """Score this session only and write its comparison beside the scores."""
    roots = [experiment.ROOT / "jobs" / f"experiment-{name}" for name in study.conditions]
    rows = [
        row for row in score_jobs(roots, load_policies()) if row["trial"].startswith(session + "/")
    ]
    write_csv(rows, output / "scores.csv")
    print(f"Wrote {len(rows)} trial rows to {output / 'scores.csv'}")
    try:
        text = report(rows)
    except ValueError as error:
        print(f"No comparison written: {error}")
        return
    (output / "analysis.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {output / 'analysis.md'}")


def run_study(
    study: Study,
    model: str,
    *,
    budget: float | None = None,
    trials: int | None = None,
    concurrency: int = 1,
    session: str | None = None,
    new: bool = False,
    usage=key_usage,
) -> None:
    """Start or continue the study's session, stop at the cap, then score it."""
    if is_paid(model) and budget is None:
        raise SystemExit("A paid model needs --budget, the total USD you approve for this session.")
    session = None if new else find_session(study, model, session)
    if session is None:
        trials = trials or study.trials
        session = experiment.new_session(
            model, study.conditions, list(study.tasks), trials, study.contexts
        )
        print(f"Started session {session}.")
    else:
        print(f"Continuing session {session}.")
    output = output_directory(session)
    output.mkdir(parents=True, exist_ok=True)
    with session_lock(output):
        plans = experiment.session_plans(session)
        if trials is not None:
            extend_session(study, plans, trials)
        done, planned = progress(plans)
        print(
            f"{planned} trials planned: {len(study.tasks)} tasks x {len(study.contexts)} contexts"
            f" x {len(study.conditions)} conditions x {planned // study.total(1)} repeats. "
            f"{done} already have a reward."
        )
        try:
            if done < planned:
                guard = SpendGuard(output, budget, concurrency, usage) if is_paid(model) else None
                experiment.resume(session, concurrency=concurrency, before_trial=guard)
        except experiment.Pause as pause:
            print(f"PAUSED: {pause}. Nothing is lost; rerun with a higher --budget to continue.")
        done, planned = progress(experiment.session_plans(session))
        if not done:
            raise SystemExit("No trial has a reward yet, so there is nothing to score.")
        score_session(study, session, output)
        if done < planned:
            print(
                f"INCOMPLETE: {planned - done} of {planned} trials have no reward. The tables "
                "above count them as failures. Rerun the same command to run them."
            )
        else:
            print(f"Complete: all {planned} trials have a reward.")
