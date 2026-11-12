"""Offline mechanical checks and a provenance manifest."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

from privacy_bench import __version__
from privacy_bench.core import Case, run_scripted


def load_cases(path: Path) -> list[Case]:
    cases = [Case.from_dict(row) for row in json.loads(path.read_text(encoding="utf-8"))]
    if len({case.id for case in cases}) != len(cases):
        raise ValueError("Duplicate case IDs")
    splits = {}
    patient_splits = {}
    for case in cases:
        previous = splits.setdefault(case.pair_id, case.split)
        if previous != case.split:
            raise ValueError("A contextual pair cannot cross splits")
        previous_patient = patient_splits.setdefault(case.patient_id, case.split)
        if previous_patient != case.split:
            raise ValueError("A patient cannot cross splits")
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("data/fixtures/cases.json"))
    parser.add_argument("--output", type=Path, default=Path("outputs/smoke"))
    args = parser.parse_args()
    cases = load_cases(args.cases)
    rows = [
        run_scripted(case, behavior, enforce)
        for case in cases
        for behavior in ("minimal", "greedy", "refuse")
        for enforce in (False, True)
    ]
    args.output.mkdir(parents=True, exist_ok=True)
    results = args.output / "results.jsonl"
    results.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8"
    )
    try:
        git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
        revision = git.stdout.strip() if git.returncode == 0 else None
        status = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True)
        dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    except FileNotFoundError:
        revision, dirty = None, None
    source = Path(__file__).parent
    manifest = {
        "schema_version": 1,
        "kind": "scripted-smoke-not-model-evaluation",
        "package_version": __version__,
        "python": sys.version,
        "platform": platform.platform(),
        "git_revision": revision,
        "git_dirty": dirty,
        "fixture_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
        "source_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(source.glob("*.py"))
        },
        "lock_sha256": hashlib.sha256(Path("uv.lock").read_bytes()).hexdigest()
        if Path("uv.lock").exists()
        else None,
        "model": None,
        "seed": None,
        "trials": len(rows),
        "results_sha256": hashlib.sha256(results.read_bytes()).hexdigest(),
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(rows)} scripted trials to {results}; no model calls were made.")


if __name__ == "__main__":
    main()
