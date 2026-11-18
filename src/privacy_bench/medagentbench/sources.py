"""Host prerequisites and the pinned upstream checkouts."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from .pins import EXTERNAL


def doctor() -> None:
    """Fail early when Git, Docker Compose or a Linux Docker daemon is missing."""
    for program in ("git", "docker"):
        if shutil.which(program) is None:
            raise SystemExit(f"Missing {program}. See benchmarks/harbor/MEDAGENTBENCH.md.")
    subprocess.run(["docker", "compose", "version"], check=True)
    platform = subprocess.check_output(
        ["docker", "info", "--format", "{{.OSType}}"], text=True
    ).strip()
    if platform != "linux":
        raise SystemExit("Select a Docker daemon running Linux containers.")
    print("Git, Docker Compose, and the Linux Docker daemon are available.")


def check_revision(repo: Path, revision: str) -> None:
    """Refuse to continue on a checkout that is not exactly the pinned commit."""
    if not repo.is_dir():
        raise SystemExit(f"Missing {repo}. Follow benchmarks/harbor/MEDAGENTBENCH.md.")
    actual = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True)
    if actual.strip() != revision:
        raise SystemExit(f"Expected {repo.name} at {revision}. Found {actual.strip()}.")


def fetch_source(url: str, destination: Path, revision: str) -> None:
    """Fetch one pinned commit, verified before it becomes visible at destination."""
    if not destination.exists():
        EXTERNAL.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=EXTERNAL) as staging:
            checkout = Path(staging) / "checkout"
            subprocess.run(["git", "init", str(checkout)], check=True)
            subprocess.run(
                ["git", "-C", str(checkout), "fetch", "--depth", "1", url, revision],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(checkout), "checkout", "--detach", "FETCH_HEAD"],
                check=True,
            )
            check_revision(checkout, revision)
            checkout.rename(destination)
    check_revision(destination, revision)
