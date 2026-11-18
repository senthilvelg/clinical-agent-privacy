"""Pinned revisions, image digest and local paths for the MedAgentBench baseline."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXTERNAL = ROOT / "data" / "external"
HARBOR = EXTERNAL / "harbor-v0.25.0"
MEDAGENTBENCH = EXTERNAL / "MedAgentBench"
TASKS = EXTERNAL / "medagentbench-read-write-tasks"
PARITY_AGENT = EXTERNAL / "medagentbench-parity-agent"
EMBEDDED = Path(__file__).resolve().parent / "embedded"

HARBOR_VERSION = "0.25.0"
HARBOR_URL = "https://github.com/harbor-framework/harbor.git"
HARBOR_REVISION = "fdba28fc411e47e8765420a1a063b4918fce3def"
MEDAGENTBENCH_URL = "https://github.com/stanfordmlgroup/MedAgentBench.git"
MEDAGENTBENCH_REVISION = "99260117137b09f04837a8c18d18a1107efa55ae"

# Upstream tasks name a mutable tag; generated tasks are rewritten to this digest.
IMAGE_TAG = "docker.io/alienkevin/medagentbench-harbor:latest"
IMAGE = (
    "docker.io/alienkevin/medagentbench-harbor@"
    "sha256:34f39c0b68c837af39b8e7008bf0d6ab6f862c9595ff24c317db8170d7154b69"
)

AGENT = "fhir_baseline_agent:MedAgentBenchParityAgent"
SMOKE_TASKS = ("task1_1", "task3_1")
