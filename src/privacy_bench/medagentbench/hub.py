"""Keep every study run readable by Harbor's viewer and uploader while it runs.

The study runner launches every trial as its own one-trial Harbor job, nested
under jobs/experiment-<condition>/<session>/trial-NNNN/. Harbor's viewer and
uploader expect a job folder that holds its trials directly. This module keeps
such a folder for each run, condition and access context under jobs/studies/:

    jobs/studies/<run>-<condition>-<context>/
        config.json, result.json     the job summary Harbor reads
        <trial name> -> the trial's own folder (a link, not a copy)

The study calls `refresh_job` whenever a trial finishes, so the viewer shows
progress as it happens. The trial folders stay where the runner wrote them and
remain the only copy; the scorer and `resume` read those, never this index.

Uploading publishes the trajectories to the Harbor platform. It happens only
when `upload` is run.
"""

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from uuid import NAMESPACE_URL, uuid5

from . import experiment

_WRITE = Lock()


def studies_root() -> Path:
    return experiment.ROOT / "jobs" / "studies"


def _finished_trial(slot: Path) -> Path | None:
    """The newest trial folder in a slot that has a reward and a result."""
    finished = [
        reward.parent.parent
        for reward in slot.glob("*/*/verifier/reward.txt")
        if (reward.parent.parent / "result.json").is_file()
    ]
    return max(finished, key=lambda trial: trial.parent.name) if finished else None


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
    temporary.replace(path)


def _job_result(job_id: str, results: list[dict], planned: int) -> dict:
    """The job summary Harbor writes for a multi-trial job, rebuilt from its trials."""
    evals: dict[str, dict] = {}
    totals = {"n_input_tokens": 0, "n_output_tokens": 0, "n_cache_tokens": 0}
    errors = 0
    for result in results:
        agent = result.get("agent_info") or {}
        model = (agent.get("model_info") or {}).get("name") or "unknown"
        key = f"{agent.get('name') or 'agent'}__{model}__{result.get('source') or 'adhoc'}"
        entry = evals.setdefault(
            key,
            {
                "n_trials": 0,
                "n_errors": 0,
                "rewards": [],
                "reward_stats": {},
                "exception_stats": {},
            },
        )
        entry["n_trials"] += 1
        name = result["trial_name"]
        exception = result.get("exception_info")
        if exception:
            errors += 1
            entry["n_errors"] += 1
            kind = exception.get("exception_type") or "Exception"
            entry["exception_stats"].setdefault(kind, []).append(name)
        rewards = (result.get("verifier_result") or {}).get("rewards") or {}
        for metric, value in rewards.items():
            entry["reward_stats"].setdefault(metric, {}).setdefault(str(float(value)), []).append(
                name
            )
        entry["rewards"].append(float(rewards.get("reward", 0.0)))
        usage = result.get("agent_result") or {}
        for field in totals:
            totals[field] += usage.get(field) or 0
    for entry in evals.values():
        rewards = entry.pop("rewards")
        entry["metrics"] = [{"mean": sum(rewards) / len(rewards)}]
    finished = max(result["finished_at"] for result in results)
    return {
        "id": job_id,
        "started_at": min(result["started_at"] for result in results),
        "updated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "finished_at": finished if len(results) >= planned else None,
        "n_total_trials": max(planned, len(results)),
        "stats": {
            "n_completed_trials": len(results),
            "n_errored_trials": errors,
            "n_running_trials": 0,
            "n_pending_trials": max(planned - len(results), 0),
            "n_cancelled_trials": 0,
            "n_retries": 0,
            "evals": evals,
            **totals,
            "cost_usd": None,
        },
    }


def job_name(label: str, condition: str, context: str | None) -> str:
    return "-".join(part for part in (label, condition, context) if part)


def refresh_job(session: str, label: str, condition: str, context: str | None) -> Path | None:
    """Bring one Harbor job folder up to date; None while it has no finished trial."""
    plans = experiment.session_plans(session)
    if condition not in plans:
        return None
    directory, plan = plans[condition]
    entries = [entry for entry in plan["trials"] if entry.get("context") == context]
    trials = [
        trial
        for trial in (_finished_trial(directory / entry["slot"]) for entry in entries)
        if trial is not None
    ]
    if not trials:
        return None
    name = job_name(label, condition, context)
    job = studies_root() / name
    with _WRITE:
        job.mkdir(parents=True, exist_ok=True)
        wanted = {trial.name: trial for trial in trials}
        for link in job.iterdir():
            # A slot that was run again has a new trial folder; drop the old link.
            if link.is_symlink() and (link.name not in wanted or not link.exists()):
                link.unlink()
        for trial_name, trial in wanted.items():
            link = job / trial_name
            if not link.is_symlink():
                try:
                    os.symlink(os.path.relpath(trial, job), link, target_is_directory=True)
                except FileExistsError:
                    pass  # `view` and the running study may link the same trial at once
        results, tasks = [], []
        for trial in trials:
            results.append(_load(trial / "result.json"))
            for task in _load(trial.parent / "config.json").get("tasks", []):
                if task not in tasks:
                    tasks.append(task)
        config = _load(trials[0].parent / "config.json")
        config.update(job_name=name, jobs_dir=str(studies_root()), tasks=tasks)
        _save(job / "config.json", config)
        job_id = str(
            uuid5(NAMESPACE_URL, f"clinical-agent-privacy/{session}/{condition}/{context}")
        )
        _save(job / "result.json", _job_result(job_id, results, len(entries)))
    return job


def refresh_run(session: str, label: str) -> list[Path]:
    """Bring every Harbor job folder of a run up to date; return those that exist."""
    jobs = []
    for condition, (_, plan) in experiment.session_plans(session).items():
        contexts = list(dict.fromkeys(entry.get("context") for entry in plan["trials"]))
        for context in contexts:
            job = refresh_job(session, label, condition, context)
            if job is not None:
                jobs.append(job)
    return jobs


def upload(harbor: Path, jobs: list[Path], extra: list[str]) -> int:
    """Run `harbor upload` on each job folder of a run."""
    if not jobs:
        raise SystemExit("This run has no finished trial to upload.")
    failures = 0
    for job in jobs:
        print(f"Uploading {job.name}", flush=True)
        status = subprocess.run([str(harbor), "upload", str(job), *extra], check=False).returncode
        failures += status != 0
    if failures:
        print(f"{failures} of {len(jobs)} uploads failed. Run the same command again to retry.")
    return 1 if failures else 0
