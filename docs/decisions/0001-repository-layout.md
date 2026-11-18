# 0001: Repository layout and the two Python environments

Date: 2026-11-17. Status: accepted in part. Tracking: Linear CLI-72 and CLI-73.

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
- **Code that imports Harbor or GRASP stays outside the core package** until the
  open item below is settled. Today that is `scripts/medagentbench.py`,
  `scripts/fhir_write.py`, `scripts/agent_helpers/` and `scripts/grasp_medagentbench/`.
- **Generated files are checked against their generator.** The figure generator
  stays in `scripts/` as documentation tooling; a test fails when committed SVG
  figures no longer match it.
- **Decisions are recorded here**, one page each.

## Consequences

- Documented commands are unchanged. Scorer and report output are unchanged.
- Launchers still edit the import path. That is deliberate and confined to them.
- The largest script, `scripts/medagentbench.py`, is not yet split.

## Open items (owner decision needed)

1. **A home for Harbor-side code.** Splitting `scripts/medagentbench.py` by
   responsibility (setup, task preparation, agent preparation, running, experiment
   planning) needs an importable package in the Harbor environment. The clean
   route makes `tools/harbor` install a local package, which changes
   `tools/harbor/pyproject.toml` and regenerates its lockfile. That is a dependency
   change and needs approval.
2. **Renaming `scripts.grasp_medagentbench`.** It changes generated executor
   sources and recorded digests, so it is a provenance migration, not a refactor.
3. **Type checking and coverage in CI.** Both add development dependencies and a
   lockfile regeneration with the pinned uv version.
