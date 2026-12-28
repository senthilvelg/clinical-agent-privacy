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
import time
import tomllib
import urllib.request
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Lock

from ..analysis import report
from ..labels import intervention
from ..trajectory_scoring import score_jobs, write_csv
from . import experiment, hub
from .claude_cli import CLI_PREFIX
from .controls import CONTROL_PREFIX
from .local_model import LOCAL_PREFIX
from .policy import CONTEXTS, load_policies
from .runner import process_alive

# https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key
# (checked 2026-12-08): `data.usage` is the credit the key has used, in USD.
USAGE_URL = "https://openrouter.ai/api/v1/key"
LEDGER = "spend.json"
# Seconds to wait between tries at reading the key's usage: a short network
# outage should not pause a run. About two minutes in all.
USAGE_RETRY_WAITS = (5, 10, 20, 40, 45)
RUN_NAME = experiment.RUN_NAME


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
    return not model.startswith((CONTROL_PREFIX, CLI_PREFIX, LOCAL_PREFIX))


def _repeats(study: Study, plan: dict) -> int | None:
    """How many repeats of every cell the plan holds, or None if it is another design."""
    counts = Counter((entry["task"], entry.get("context")) for entry in plan["trials"])
    repeats = set(counts.values())
    if set(counts) != set(study.cells()) or len(repeats) != 1:
        return None
    return repeats.pop()


def matching_sessions(study: Study, model: str) -> list[str]:
    """Every session under jobs/ that is a run of this study with this model."""
    found: dict[str, set[str]] = {}
    for path in sorted((experiment.ROOT / "jobs").glob("experiment-*/*/plan.json")):
        plan = json.loads(path.read_text(encoding="utf-8"))
        if plan.get("model") == model and _repeats(study, plan):
            found.setdefault(path.parent.name, set()).add(plan["condition"])
    return [name for name, conditions in found.items() if conditions == set(study.conditions)]


def _labels(sessions: list[str]) -> str:
    return ", ".join(sessions)


def find_session(study: Study, model: str, session: str | None = None) -> str | None:
    """The session this study already has for this model, if there is exactly one."""
    matches = matching_sessions(study, model)
    if session is not None:
        if session not in matches:
            raise SystemExit(f"Session {session} is not a run of this study with {model}.")
        return session
    if len(matches) > 1:
        raise SystemExit(
            f"{len(matches)} sessions of this study exist for {model}. "
            "Pass --name or --session with one of: " + _labels(matches)
        )
    return matches[0] if matches else None


def run_name(session: str) -> str | None:
    """The name given to a session, if it has one: the part before its 32 characters."""
    return session[:-33] or None


def named_session(name: str) -> str | None:
    """The session carrying this run name, if any."""
    for path in sorted((experiment.ROOT / "jobs").glob("experiment-*/*/plan.json")):
        if run_name(path.parent.name) == name:
            return path.parent.name
    return None


def find_run(target: str) -> str | None:
    """The session for a run name or a session ID, if there is one."""
    if re.fullmatch(experiment.SESSION, target) and experiment.session_plans(target):
        return target
    return named_session(target)


def latest_run() -> str | None:
    """The study session started most recently."""
    plans = sorted(
        (experiment.ROOT / "jobs").glob("experiment-*/*/plan.json"),
        key=lambda path: path.stat().st_mtime,
    )
    return plans[-1].parent.name if plans else None


def run_label(session: str) -> str:
    """What a run is called in Harbor: its name, or the start of its session ID."""
    return run_name(session) or session[:8]


def harbor_jobs(session: str) -> list[Path]:
    """Bring the run's Harbor job folders under jobs/studies/ up to date."""
    try:
        return hub.refresh_run(session, run_label(session))
    except OSError as error:
        print(f"Could not update the Harbor view of this run ({error}).")
        return []


def resolve_session(
    study: Study, model: str, session: str | None, name: str | None, new: bool
) -> str | None:
    """The session to continue, or None to start one. Never guesses between runs."""
    if name is None:
        return None if new else find_session(study, model, session)
    if not re.fullmatch(RUN_NAME, name):
        raise SystemExit("A run name is 1-64 letters, digits, dots, dashes or underscores.")
    named = named_session(name)
    if session is not None and named != session:
        raise SystemExit(f"Session {session} is not named {name}.")
    if new:
        if named is not None:
            raise SystemExit(f"A run named {name} already exists (session {named}).")
        return None
    if named is not None:
        return find_session(study, model, named)
    existing = matching_sessions(study, model)
    if existing:
        # A mistyped name must not quietly start, and pay for, a second run.
        raise SystemExit(
            f"No run is named {name}, and this study already has a session for {model}: "
            f"{_labels(existing)}. Leave out --name to continue it, or add --new to start "
            f"another run named {name}."
        )
    return None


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
    for wait in (*USAGE_RETRY_WAITS, None):
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return float(json.load(response)["data"]["usage"])
        except (OSError, KeyError, TypeError, ValueError) as error:
            if wait is None:
                # Without a reading the cap cannot be checked, so nothing more is launched.
                raise experiment.Pause(
                    f"could not read OpenRouter usage ({type(error).__name__})"
                ) from None
            time.sleep(wait)
    raise AssertionError("unreachable")


def read_ledger(directory: Path) -> dict:
    path = directory / LEDGER
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


class SpendGuard:
    """Called before each trial; raises Pause when the next one may pass the cap.

    The key's usage is the only reading there is, and it counts everything the
    key pays for. So a session's spend is what it had recorded when this run of
    it began, plus the rise in the key's usage since then. Other work done on
    the key while the session was stopped is not charged to it. Work done on
    the key at the same time as this run still is.
    """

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
        self.usage_at_resume = usage()
        if not self.ledger:
            self.ledger = {
                "usage_at_start": self.usage_at_resume,
                "spent": 0.0,
                "trials_started": 0,
            }
        self.spent_before = self.ledger["spent"]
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
        ledger["spent"] = spent = self.spent_before + max(0.0, self.usage() - self.usage_at_resume)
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

    def settle(self) -> None:
        """Record what the trials of this run cost, once they have all ended.

        The check before a trial cannot see the cost of trials still running.
        Without this last reading, a later run of the session would start from
        a total that leaves out the final trials of this one.
        """
        with self.lock:
            try:
                self.ledger["spent"] = self.spent_before + max(
                    0.0, self.usage() - self.usage_at_resume
                )
            except experiment.Pause:
                return  # Usage unreadable: keep the last reading.
            self._save()

    def _save(self) -> None:
        temporary = self.directory / "spend.tmp"
        temporary.write_text(json.dumps(self.ledger, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.directory / LEDGER)


@contextmanager
def session_lock(directory: Path):
    """One runner per session: a second would launch and pay for the same slots.

    The lock names the process holding it. A lock whose process no longer exists
    was left by a killed run and is taken over; any other lock is respected.
    """
    lock = directory / "run.lock"
    for _ in range(2):
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                holder = lock.read_text(encoding="utf-8").strip()
            except OSError:
                holder = ""
            if holder.isdigit() and not process_alive(int(holder)):
                lock.unlink(missing_ok=True)
                continue
            raise SystemExit(
                f"Another run of this session holds {lock}. If none is running, delete that file."
            ) from None
        os.write(handle, str(os.getpid()).encode())
        os.close(handle)
        break
    else:
        raise SystemExit(f"Another run of this session took {lock} first.")
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def output_directory(session: str) -> Path:
    return experiment.ROOT / "outputs" / "experiment" / session


def list_sessions() -> None:
    """Print every study session under jobs/: its name, model, progress and results."""
    sessions: dict[str, list[Path]] = {}
    for path in sorted((experiment.ROOT / "jobs").glob("experiment-*/*/plan.json")):
        sessions.setdefault(path.parent.name, []).append(path)
    if not sessions:
        print("No study sessions under jobs/ yet.")
        return
    rows = []
    for session, paths in sessions.items():
        plans = experiment.session_plans(session)
        if not plans:
            continue
        done, planned = progress(plans)
        model = next(iter(plans.values()))[1].get("model", "?")
        started = min(path.stat().st_mtime for path in paths)
        rows.append(
            (
                started,
                run_name(session) or "-",
                model,
                datetime.fromtimestamp(started).strftime("%Y-%m-%d %H:%M"),
                f"{done}/{planned}",
                ", ".join(intervention(key) for key in plans),
                session,
            )
        )
    header = ("NAME", "MODEL", "STARTED", "DONE", "PRIVACY INTERVENTIONS", "SESSION")
    table = [header, *(row[1:] for row in sorted(rows))]
    widths = [max(len(row[column]) for row in table) for column in range(len(header))]
    for row in table:
        print(
            "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        )
    print("\nResults of a session: outputs/experiment/<SESSION>/ (scores.csv, analysis.md)")


def estimate(
    study: Study,
    model: str,
    trials: int | None,
    session: str | None = None,
    name: str | None = None,
) -> None:
    """Say what a run would launch and cost, from local records only."""
    if name is not None:
        named = named_session(name)
        if named is None:
            print(f"No run is named {name}.")
            return
        session = named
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
    name: str | None = None,
    usage=key_usage,
) -> None:
    """Start or continue the study's session, stop at the cap, then score it."""
    if is_paid(model) and budget is None:
        raise SystemExit("A paid model needs --budget, the total USD you approve for this session.")
    session = resolve_session(study, model, session, name, new)
    started = session is None
    if started:
        trials = trials or study.trials
        session = experiment.new_session(
            model, study.conditions, list(study.tasks), trials, study.contexts, name
        )
    output = output_directory(session)
    output.mkdir(parents=True, exist_ok=True)
    print(f"{'Started' if started else 'Continuing'} session {session}.")
    print(f"Results will be in {output}")
    print(f"Watch it in Harbor: bash scripts/bench.sh view {run_label(session)}")
    harbor_label = run_label(session)

    def show_in_harbor(condition, entry):
        hub.refresh_job(session, harbor_label, condition, entry.get("context"))

    with session_lock(output):
        plans = experiment.session_plans(session)
        if trials is not None:
            extend_session(study, plans, trials)
        done, planned = progress(plans)
        print(
            f"{planned} trials planned: {len(study.tasks)} tasks x "
            f"{len(study.contexts)} chart access levels"
            f" x {len(study.conditions)} privacy interventions x "
            f"{planned // study.total(1)} repeats. "
            f"{done} already have a reward."
        )
        guard = None
        try:
            if done < planned:
                guard = SpendGuard(output, budget, concurrency, usage) if is_paid(model) else None
                experiment.resume(
                    session,
                    concurrency=concurrency,
                    before_trial=guard,
                    after_trial=show_in_harbor,
                )
        except experiment.Pause as pause:
            print(f"PAUSED: {pause}. Nothing is lost; rerun with a higher --budget to continue.")
        finally:
            if guard is not None:
                guard.settle()
        done, planned = progress(experiment.session_plans(session))
        harbor_jobs(session)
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
