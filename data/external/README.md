# External Data

Everything in this directory except this file is ignored by Git. Do not check
downloaded patient records or benchmark datasets in.

`bash scripts/bench.sh bootstrap` fills it:

- `harbor-v0.25.0/` and `MedAgentBench/`: upstream checkouts at the revisions
  pinned in `src/privacy_bench/medagentbench/pins.py`. A checkout at any other
  revision is refused.
- `medagentbench-read-write-tasks/`: Harbor tasks generated from those sources,
  one directory per task ID. To regenerate one, move its directory aside and run
  `bash scripts/bench.sh prepare --task <id>`. Do not edit generated tasks by
  hand; change the generator in `src/privacy_bench/medagentbench/`.
- `medagentbench-parity-agent/`: the generated paper-parity agent.

The patient data comes inside the pinned Docker image, not from files here. It
is de-identified, not synthetic ([MedAgentBench paper, section 2.2](https://arxiv.org/html/2501.14654),
read 2026-12-08). Older `medagentbench-tasks/` and `medagentbench-parity-tasks/`
directories may also be present from earlier versions of the runner.
Before adding any other external source, inspect its provenance, license and
distribution terms, and record the exact upstream commit, image digest, artifact
hashes, retrieval commands and access requirements.
