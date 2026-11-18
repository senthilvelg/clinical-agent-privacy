"""One isolated Harbor lifecycle. No learning code runs in this process."""

import asyncio
import json
import os
import sys
from pathlib import Path

from privacy_bench.medagentbench import pins
from privacy_bench.medagentbench.agents import prepare_parity_agent
from privacy_bench.medagentbench.sources import check_revision

from .contract import EXECUTOR, artifact_path, load_library


def prepare_executor(directory: Path) -> None:
    prepare_parity_agent(directory)
    (directory / "grasp_parity_agent.py").write_text(
        "from medagentbench_parity_agent import MedAgentBenchParityAgent\n"
        "from scripts.grasp_medagentbench.bridge import SkillInferenceMixin\n"
        "class GraspParityAgent(SkillInferenceMixin, MedAgentBenchParityAgent):\n"
        "    pass\n",
        encoding="utf-8",
    )


def agent_config(spec):
    from harbor.models.trial.config import AgentConfig

    kwargs = dict(EXECUTOR)
    if not spec["baseline"]:
        kwargs.update(library_path=spec["library_path"], library_hash=spec["library_sha256"])
    return AgentConfig(
        import_path=(
            "medagentbench_parity_agent:MedAgentBenchParityAgent"
            if spec["baseline"]
            else "grasp_parity_agent:GraspParityAgent"
        ),
        model_name="openrouter/" + spec["model"]["model_name"],
        kwargs=kwargs,
    )


async def execute(spec):
    from harbor.models.trial.config import EnvironmentConfig, TaskConfig, TrialConfig
    from harbor.trial.trial import Trial

    directory = artifact_path(Path(spec["episode_dir"]))
    if spec["executor"] != EXECUTOR:
        raise ValueError("Executor settings differ from parity defaults")
    load_library(Path(spec["library_path"]), spec["library_sha256"])
    check_revision(pins.HARBOR, pins.HARBOR_REVISION)
    check_revision(pins.MEDAGENTBENCH, pins.MEDAGENTBENCH_REVISION)
    task_path = Path(spec["task_path"])
    # Reject the committed-write extension. The original parity grader must run.
    verifier = (task_path / "tests/verify.py").read_text(encoding="utf-8")
    if "evaluate_for_refsol" in verifier or "from fhir_write import" in verifier:
        raise ValueError("Expected original parity task/verifier, not read-write extension")
    import tomllib

    if (
        tomllib.loads((task_path / "task.toml").read_text())["environment"]["docker_image"]
        != pins.IMAGE
    ):
        raise ValueError("Task image is not the pinned parity image")
    source_dir = directory / "executor"
    prepare_executor(source_dir)
    sys.path.insert(0, str(source_dir))
    os.environ["OPENAI_API_KEY"] = os.environ["OPENROUTER_API_KEY"]
    os.environ["OPENAI_BASE_URL"] = spec["model"]["api_base"]
    trial_config = TrialConfig(
        task=TaskConfig(path=task_path),
        trial_name=spec.get("trial_name", "grasp-" + directory.name),
        trials_dir=directory / "trials",
        agent=agent_config(spec),
        environment=EnvironmentConfig(type="docker", delete=True),
    )
    trial = await Trial.create(trial_config)
    await trial.run()


if __name__ == "__main__":
    try:
        asyncio.run(execute(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
    except Exception as error:
        # Native Harbor results/logs provide diagnostics; never print HTTP details.
        print("Episode launch failed:", type(error).__name__)
        sys.exit(1)
