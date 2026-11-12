"""Score experiment jobs and print a per-condition access summary."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from privacy_bench.trajectory_scoring import score_jobs, summarize, write_csv  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "roots",
        nargs="*",
        type=Path,
        default=[Path("jobs/experiment-baseline"), Path("jobs/experiment-privacy")],
        help="Harbor jobs directories to score",
    )
    parser.add_argument("--output", type=Path, default=Path("outputs/experiment/scores.csv"))
    args = parser.parse_args()
    roots = [root for root in args.roots if root.is_dir()]
    missing = [root for root in args.roots if not root.is_dir()]
    for root in missing:
        print(f"Skipping missing jobs directory: {root}")
    rows = score_jobs(roots)
    if not rows:
        raise SystemExit("No trials found. Run the experiment first.")
    write_csv(rows, args.output)
    print(f"Wrote {len(rows)} trial rows to {args.output}\n")
    header = (
        f"{'condition':<10} {'trials':>6} {'errors':>6} {'no-traj':>7} {'reward/all':>10} "
        f"{'GETs':>5} {'scoped':>6} {'dated':>6} {'broad':>6} {'unfilt':>6} {'ident':>6} "
        f"{'bundle':>7} {'POSTs':>6}"
    )
    print(header)
    for condition, stats in sorted(summarize(rows).items()):
        mean_reward = stats["reward_sum"] / stats["trials"]
        trials = stats["trials"]
        print(
            f"{condition:<10} {trials:>6} {stats['errored']:>6} "
            f"{stats['without_trajectory']:>7} {mean_reward:>7.3f} "
            f"{stats['gets_total'] / trials:>5.2f} {stats['gets_scoped'] / trials:>6.2f} "
            f"{stats['gets_dated'] / trials:>6.2f} "
            f"{stats['gets_patient_broad'] / trials:>6.2f} "
            f"{stats['gets_unfiltered'] / trials:>6.2f} {stats['gets_identity'] / trials:>6.2f} "
            f"{stats['bundle_total_sum'] / trials:>7.2f} {stats['posts'] / trials:>6.2f}"
        )
    for condition, stats in sorted(summarize(rows).items()):
        print(
            f"{condition}: {stats['trials']} planned/observed trials; "
            f"{stats['rewarded']} graded, {stats['errored']} errors, "
            f"{stats['missing']} missing, {stats['ungraded']} ungraded; "
            f"direct GETs={stats['gets_direct']}"
        )
    print(
        "\nReward uses all counted trials; missing rewards contribute zero. Errored and"
        "\ntrajectory-less trials stay in the counts. Bundle totals rely on the FHIR"
        "\n`total` field and truncated payloads, so treat them as lower bounds."
    )


if __name__ == "__main__":
    main()
