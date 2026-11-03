# Reproducing the starter

## Offline mechanics

Prerequisites: uv 0.12.18 and Python 3.12.10, or allow uv to provision that Python.
Run commands from the project root. Do not copy an existing virtual environment
between computers.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m unittest discover -s tests -v
uv run --locked privacy-bench --output outputs/reproduce-a
uv run --locked privacy-bench --output outputs/reproduce-b
```

Expected: 36 deterministic scripted trials (6 cases x 3 behaviors x 2 enforcement
settings). Minimal controls succeed privately, refusals never complete tasks, and
greedy controls expose over-access or are blocked. These are harness properties,
not research findings. Compare results files by SHA-256; they should be identical.
Manifests record platform and paths' content hashes, so cross-machine metadata differs.
No network is needed after environment/dependencies are provisioned.

Standard-library fallback, PowerShell:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
python -m privacy_bench.cli
```

On bash/zsh prefix the commands with `PYTHONPATH=src`, e.g.
`PYTHONPATH=src python -m privacy_bench.cli`. The fallback does not install lint tools
and does not substitute for validating the locked environment before a release.

If uv cannot access its default cache, set `UV_CACHE_DIR` to a writable local
directory such as `.uv-cache`. A locked-sync error means the project and lockfile
disagree; do not bypass it with an untracked dependency upgrade. Initial sync may
need internet for Python/build dependencies even though the runtime is stdlib-only.

## Harbor and benchmark reproduction

Follow benchmarks/harbor/README.md. Harbor has its own uv.lock and is optional for
offline checks. Begin with oracle and nop, then implement the trusted service and
custom agent adapter before running model comparisons.

Before a research release, record upstream benchmark version and terms, immutable
container digests/architecture, model snapshot availability, exact prompt/tool/policy
hashes, and the full experiment command/config. A new machine should be able to
rebuild fixtures, run a no-key oracle smoke, and reproduce the analysis from saved
traces even if a hosted model is no longer available. Fresh model outputs can vary.

## Artifacts and sharing

outputs/ and jobs/ are ignored to prevent accidental sharing of traces or large
artifacts. Publish an explicitly reviewed synthetic result bundle with provenance
and checksums when results exist. The original graded proposal contains identifying
information; choose what to distribute before making the repository public.
The current folder has no initial Git metadata. When ready, initialize a repository,
review files and choose a license. Publishing is not part of this scaffold setup.
