"""Compatibility launcher; the report lives in privacy_bench.medagentbench_report."""

import sys
from pathlib import Path

# Documented usage runs this file with a bare interpreter, without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from privacy_bench.medagentbench_report import PAPER_TASKS, main, report  # noqa: E402

__all__ = ["PAPER_TASKS", "main", "report"]

if __name__ == "__main__":
    main()
