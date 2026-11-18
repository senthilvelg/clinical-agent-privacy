"""Print paper-style success rates for one single-model Harbor job."""

import argparse
import json
from pathlib import Path

QUERY_FAMILIES = {1, 2, 4, 6, 7}
PAPER_TASKS = {
    f"task{family}_{instance}": "Query" if family in QUERY_FAMILIES else "Action"
    for family in range(1, 11)
    for instance in range(1, 31)
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def report(job, *, size="N/A", form="API"):
    lock = read_json(job / "lock.json")
    planned = [trial["task"]["name"] for trial in lock["trials"]]
    models = {trial["agent"]["model_name"] for trial in lock["trials"]}
    if len(models) != 1 or not next(iter(models)):
        raise ValueError("Expected a single live model in the job lock.")
    if len(set(planned)) != len(planned):
        raise ValueError("Expected one planned trial per task.")
    if unknown := set(planned) - PAPER_TASKS.keys():
        raise ValueError(f"Unrecognized MedAgentBench task IDs: {', '.join(sorted(unknown))}")

    outcomes = dict.fromkeys(planned, "missing")
    for path in job.glob("*/result.json"):
        trial = read_json(path)
        task = trial["task_name"]
        if task not in outcomes:
            raise ValueError(f"Result for an unplanned task: {task}")
        if outcomes[task] != "missing":
            raise ValueError(f"More than one result for {task}.")
        reward = ((trial.get("verifier_result") or {}).get("rewards") or {}).get("reward")
        if trial.get("exception_info"):
            outcomes[task] = "error"
        elif type(reward) in (int, float) and reward in (0, 1):
            outcomes[task] = "passed" if reward == 1 else "failed"
        else:
            outcomes[task] = "ungraded"

    summary_path = job / "result.json"
    finished = summary_path.is_file() and read_json(summary_path).get("finished_at")
    incomplete = not finished or "missing" in outcomes.values()
    full_set = len(planned) == len(PAPER_TASKS)
    scope = "Full 300-task set" if full_set else f"Subset of {len(planned)}/300 tasks"
    print(f"{job.name} — {scope}" + (" — incomplete job" if incomplete else ""))

    scores = []
    details = []
    for group in ("Overall", "Query", "Action"):
        results = [
            outcome
            for task, outcome in outcomes.items()
            if group == "Overall" or PAPER_TASKS[task] == group
        ]
        passed = results.count("passed")
        scores.append(f"{passed / len(results):.2%}" if results else "—")
        details.append(
            f"{group} {passed}/{len(results)} passed"
            f" · {results.count('error')} errors"
            f" · {results.count('ungraded')} ungraded"
            f" · {results.count('missing')} missing"
        )
    print("\n| Model | Size | Form | Overall SR | Query SR | Action SR |")
    print("| --- | --- | --- | ---: | ---: | ---: |")
    print(f"| {next(iter(models))} | {size} | {form} | " + " | ".join(scores) + " |")
    print("\n" + "\n".join(details))
    print("\nSR uses all planned tasks in each group as the denominator.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path, help="Individual Harbor job directory with lock.json")
    parser.add_argument("--size", default="N/A", help="Model size to display (default: N/A)")
    parser.add_argument("--form", default="API", choices=("API", "open"), help="Model form")
    args = parser.parse_args()
    try:
        report(args.job, size=args.size, form=args.form)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Cannot report {args.job}: {error}\n")


if __name__ == "__main__":
    main()
