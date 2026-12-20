"""Compare scored conditions, or prepare and check a manual audit of the scorer."""

import argparse
import csv
import json
from pathlib import Path

from privacy_bench.analysis import AUDIT_COLUMNS, agreement, audit_sample, load_scores, report
from privacy_bench.medagentbench.policy import TASK_DATA, load_policies
from privacy_bench.study_results import read_study, render
from privacy_bench.trajectory_scoring import condition_name, trial_entries


def collect_entries(roots: list[Path]) -> list[dict]:
    """Every logged call under the job roots, with its task text and condition."""
    policies = load_policies()
    instructions = {}
    if TASK_DATA.is_file():
        for task in json.loads(TASK_DATA.read_text(encoding="utf-8")):
            instructions[task["id"]] = (task["instruction"] + " " + task.get("context", "")).strip()
    entries = []
    for root in roots:
        for path in sorted(root.rglob("result.json")):
            result = json.loads(path.read_text(encoding="utf-8"))
            if "task_name" not in result or "agent_result" not in result:
                continue  # a job summary, not a trial
            metadata = (result.get("agent_result") or {}).get("metadata") or {}
            condition = condition_name(
                bool(metadata.get("privacy_prompt_sha256")), bool(metadata.get("enforcement"))
            )
            policy = metadata.get("access_policy") or {}
            for entry in trial_entries(path.parent, policies):
                entries.append(
                    {
                        **entry,
                        "access_context": policy.get("context_statement"),
                        "task": result["task_name"],
                        "instruction": instructions.get(result["task_name"], ""),
                        "condition": condition,
                        "trial": str(path.parent.relative_to(root)),
                    }
                )
    return entries


def write_rows(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    study = commands.add_parser("table3", help="Reproduce the December study and paired intervals")
    study.add_argument("--output", type=Path, default=Path("outputs/experiment/table3.md"))
    compare = commands.add_parser("compare", help="Paired differences against a reference")
    compare.add_argument(
        "scores", type=Path, nargs="?", default=Path("outputs/experiment/scores.csv")
    )
    compare.add_argument("--reference", default="baseline")
    compare.add_argument("--model", help="Required when the scores hold more than one model")
    compare.add_argument("--iterations", type=int, default=10000)
    compare.add_argument("--output", type=Path, default=Path("outputs/experiment/analysis.md"))
    sample = commands.add_parser("audit-sample", help="Draw calls for manual labelling")
    sample.add_argument("roots", type=Path, nargs="+", help="Harbor jobs directories")
    sample.add_argument("--size", type=int, default=40)
    sample.add_argument("--seed", type=int, default=0)
    sample.add_argument("--output", type=Path, default=Path("outputs/experiment/audit"))
    check = commands.add_parser("audit-agreement", help="Compare the labelled sheet to the scorer")
    check.add_argument("directory", type=Path, nargs="?", default=Path("outputs/experiment/audit"))
    args = parser.parse_args()

    if args.command == "table3":
        models = read_study(Path("docs/results"), Path("configs/medagentbench-2x2.toml"))
        table = render(models)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(table, encoding="utf-8", newline="\n")
        print(f"Wrote {args.output}")
    elif args.command == "compare":
        if not args.scores.is_file():
            raise SystemExit(f"Missing {args.scores}. Run the scorer first.")
        rows = load_scores(args.scores)
        if args.model:
            rows = [row for row in rows if row.get("model") == args.model]
        try:
            text = report(rows, args.reference, args.iterations)
        except ValueError as error:
            raise SystemExit(f"{error}. Pass --model.") from None
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(text)
        print(f"Wrote {args.output}")
    elif args.command == "audit-sample":
        entries = collect_entries([root for root in args.roots if root.is_dir()])
        if not entries:
            raise SystemExit("No scored calls found under those directories.")
        sheet, key = audit_sample(entries, args.size, args.seed)
        write_rows(args.output / "audit_sheet.csv", AUDIT_COLUMNS, sheet)
        write_rows(args.output / "audit_key.csv", tuple(key[0]), key)
        print(
            f"Wrote {len(sheet)} of {len(entries)} calls to {args.output / 'audit_sheet.csv'}.\n"
            "Fill human_category with necessary, unnecessary or unauthorized, without opening\n"
            "audit_key.csv, then run: analyze_experiment.py audit-agreement"
        )
    else:
        result = agreement(
            read_rows(args.directory / "audit_sheet.csv"),
            read_rows(args.directory / "audit_key.csv"),
        )
        if not result["labelled"]:
            raise SystemExit("No rows have human_category filled in yet.")
        print(
            f"{result['labelled']} calls labelled; agreement {result['agreement']:.1%}; "
            f"Cohen's kappa {result['kappa']:.2f}"
        )
        for item in result["disagreements"]:
            print(f"  id {item['id']}: reviewer {item['human']}, scorer {item['scorer']}")


if __name__ == "__main__":
    main()
