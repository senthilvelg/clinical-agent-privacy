"""Launcher; the comparison and audit CLI lives in privacy_bench.analysis_cli."""

import sys
from pathlib import Path

# Keeps the documented command working from either project environment.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from privacy_bench.analysis_cli import main  # noqa: E402

__all__ = ["main"]

if __name__ == "__main__":
    main()
