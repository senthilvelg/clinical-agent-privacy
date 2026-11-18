# 0001: Repository layout and the two Python environments

Date: 2026-11-17, revised 2026-11-18. Status: accepted; open items listed. Tracking: Linear CLI-72 and CLI-73.

## Context

The repository grew one working piece at a time. Analysis logic ended up in
`scripts/`, the package held only the offline simulator and the scorer, and no
document said where new code belongs. Three larger components are planned (tool
service, external FHIR backend, custom-agent interface).

Two constraints shape any layout:

1. There are two locked environments. The core environment (root `pyproject.toml`)
   has no runtime dependencies and installs `privacy_bench`. The Harbor environment
   (`tools/harbor/`) pins Harbor and GRASP and does **not** install `privacy_bench`.
   `AGENTS.md` forbids installing Harbor dependencies into the core environment.
2. Some module paths are part of recorded behaviour. Generated GRASP executors
   import `scripts.grasp_medagentbench.bridge` by name, and run manifests record
   digests of generated sources. Renaming those modules changes the generated
   files and their digests.

## Decision

- **Standard-library analysis code lives in `src/privacy_bench/`.** The scorer
  CLI and the MedAgentBench report moved there. Installed entry points are the
  preferred commands: `privacy-bench`, `privacy-bench-score`, `privacy-bench-report`.
- **Files under `scripts/` that only start packaged code are launchers.** They
  exist so documented commands keep working, add `src/` to the import path, and
  contain no logic. New logic does not go in a launcher.
- **The MedAgentBench runner is a package, `privacy_bench.medagentbench`,** split
  by job: `pins`, `sources`, `agents`, `tasks`, `runner`, `experiment`, `cli`. It is
  standard-library code that calls Harbor as a command, so it belongs in the core
  package. `scripts/medagentbench.py` is its launcher.
- **The Harbor environment installs the core package** as an editable path
  dependency (`tools/harbor/pyproject.toml`). The dependency runs one way only:
  the core environment never installs Harbor or GRASP.
- **Files that end up inside generated tasks and agents live in `embedded/`.**
  Their bytes are part of the generated output, so editing them is a behaviour
  change.
- **Upstream patches are named.** Each edit to the pinned upstream agent is an
  anchor constant and a replacement constant with a one-line reason, applied
  all-or-nothing.
- **Generated files are checked against their generator.** The figure generator
  stays in `scripts/` as documentation tooling; a test fails when committed SVG
  figures no longer match it.
- **Decisions are recorded here**, one page each.

## Consequences

- Documented commands are unchanged. Scorer and report output are unchanged.
  Generated tasks and agents are byte-identical.
- `tools/harbor/uv.lock` gained one entry for the local package. GRASP run
  manifests record that lockfile's hash and the integration sources' hashes, so
  new manifests carry new values for both.
- The report and scorer launchers still edit the import path so a bare
  interpreter works. The runner launcher does not; it needs the Harbor environment.

## Open items (owner decision needed)

1. **Renaming `scripts.grasp_medagentbench`.** Its module path is written into
   generated executors, so moving it changes generated sources. That is a
   provenance migration, not a refactor.
2. **Type checking and coverage in CI.** Both add development dependencies and a
   lockfile regeneration with the pinned uv version.
