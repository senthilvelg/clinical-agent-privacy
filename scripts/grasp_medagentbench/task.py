"""GRASP Task contract backed by isolated native Harbor episodes."""

import ast
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from grasp import Rollout, Task

from privacy_bench.medagentbench import pins
from privacy_bench.medagentbench.agents import parity_agent_source

from .contract import (
    EXECUTOR,
    GRASP_REVISION,
    ROOT,
    artifact_path,
    digest,
    file_hash,
    library_document,
    validate_manifest,
    write_json,
)


def decode_episode(result: dict, debug: dict, reference: str, history=None) -> Rollout:
    exception = (result.get("exception_info") or {}).get("exception_type")
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    agent_result = result.get("agent_result") or {}
    status = (agent_result.get("metadata") or {}).get("status") or debug.get("status", "completed")
    if exception:
        status = "timeout" if "timeout" in exception.lower() else "infrastructure_error"
    elif reward is None:
        status = "ungraded"
    transcript = history if history is not None else debug.get("transcript", [])
    transcript = deepcopy(transcript)
    for message in transcript:
        if message.get("role") == "assistant":
            message["role"] = "agent"
    termination_status = status
    if status == "invalid_action":
        status = "agent invalid action"  # GRASP's extra invalid-action regression penalty
    if status == "completed" and reward == 0:
        status = "failed"
    success = reward == 1 and not exception
    return Rollout(
        history=transcript,
        agent_actions=[m.get("content", "") for m in transcript if m.get("role") == "agent"],
        answer=debug.get("finish_result") or "",
        status=status,
        raw={
            "success": success,
            "reward": reward,
            "exception_type": exception,
            "termination_status": termination_status,
            "result_path": reference,
            "n_input_tokens": agent_result.get("n_input_tokens"),
            "n_output_tokens": agent_result.get("n_output_tokens"),
            "n_cache_tokens": agent_result.get("n_cache_tokens"),
            "cost_usd": agent_result.get("cost_usd"),
        },
    )


def native_episode(spec: dict) -> tuple[dict, dict, list | None, str]:
    """A new host process and Harbor Trial/container for every invocation."""
    directory = Path(spec["episode_dir"])
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    # Never share the prior prompt-only experiment's addition with this ablation.
    env.pop("PRIVACY_PROMPT_PATH", None)
    with (directory / "launcher.log").open("w", encoding="utf-8") as log:
        process = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "scripts.grasp_medagentbench.episode",
                str(directory / "spec.json"),
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=log,
        )
    result_path = directory / "trials" / spec["trial_name"] / "result.json"
    if not result_path.exists():
        return (
            {"exception_info": {"exception_type": "HarborLaunchError"}},
            {},
            None,
            str(result_path),
        )
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if process.returncode and not result.get("exception_info"):
        result["exception_info"] = {"exception_type": "HarborLaunchError"}
    agent_dir = result_path.parent / "agent"
    debug_path = agent_dir / "medagentbench-parity-agent.json"
    history_path = agent_dir / "grasp-history.json"
    debug = json.loads(debug_path.read_text(encoding="utf-8")) if debug_path.exists() else {}
    history = (
        json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else None
    )
    return result, debug, history, str(result_path)


class MedAgentBenchTask(Task):
    name = "medagentbench-harbor-parity"
    updater_task_family = "MedAgentBench simulated-write FHIR parity"
    updater_guidance = (
        "Learn general instructions from development traces only. Do not encode patient IDs, "
        "answers, or task IDs. Keep the existing GET/POST/FINISH protocol unchanged."
    )

    def __init__(
        self,
        manifest: dict,
        run_dir: Path,
        model: dict,
        tasks_root: Path,
        episode_runner=native_episode,
    ):
        self.manifest = validate_manifest(deepcopy(manifest))
        self.run_dir = artifact_path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.model = dict(model)
        self.tasks_root = tasks_root.resolve()
        self.episode_runner = episode_runner
        # Grader-side identities are used only for split validation, never copied
        # to the executor prompt or library. Do not rely on omitted manifest IDs.
        patients = {}
        for split, samples in self.manifest["splits"].items():
            for sample in samples:
                metadata = self.tasks_root / sample["id"] / "tests/task_metadata.json"
                if metadata.exists():
                    value = json.loads(metadata.read_text(encoding="utf-8")).get("eval_MRN")
                    if value and patients.setdefault(value, split) != split:
                        raise ValueError("Task metadata patient identity crosses splits")

    def samples(self, split):
        return deepcopy(self.manifest["splits"][split])

    def rollout(self, sample, agent):
        if sample not in sum(self.manifest["splits"].values(), []):
            raise ValueError("Sample is not in the explicit split manifest")
        # This is the lifecycle bridge: snapshot the SUPPLIED agent, not a
        # configured global library. A GRASP candidate uses a forked repository.
        repo = getattr(agent, "skill_repo", None)
        document = library_document(repo.load_all() if repo is not None else [])
        library_hash = digest(document)
        directory = self.run_dir / "episodes" / library_hash / uuid4().hex
        directory.mkdir(parents=True)
        write_json(directory / "library.json", document)
        task_path = self.tasks_root / sample["id"]
        task_hashes = {
            str(p.relative_to(task_path)): file_hash(p)
            for p in sorted(task_path.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts
        }
        spec = {
            "schema_version": 1,
            "episode_dir": str(directory),
            "trial_name": "grasp-" + directory.name,
            "task_path": str(task_path),
            "sample_id": sample["id"],
            "model": self.model,
            "executor": EXECUTOR,
            "baseline": repo is None,
            "library_path": str(directory / "library.json"),
            "library_sha256": library_hash,
            "split_sha256": digest(self.manifest),
            "task_hashes": task_hashes,
            "grasp_revision": GRASP_REVISION,
            "harbor_revision": pins.HARBOR_REVISION,
            "medagentbench_revision": pins.MEDAGENTBENCH_REVISION,
            "harbor_lock_sha256": file_hash(ROOT / "tools/harbor/uv.lock"),
            "core_lock_sha256": file_hash(ROOT / "uv.lock"),
            "parity_source_sha256": digest(parity_agent_source()),
        }
        tree = ast.parse(parity_agent_source())
        prompt = next(
            ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "MEDAGENTBENCH_PROMPT"
        )
        spec["prompt_template_sha256"] = digest(prompt)
        spec["tool_schema_sha256"] = file_hash(pins.HARBOR / "adapters/medagentbench/funcs_v1.json")
        write_json(directory / "spec.json", spec)
        try:
            result, debug, history, reference = self.episode_runner(spec)
            rollout = decode_episode(result, debug, reference, history)
        except Exception as error:
            # Report a safe category. Do not let request headers/keys in an
            # exception message reach GRASP's updater or run logs.
            kind = "AgentTimeoutError" if isinstance(error, TimeoutError) else type(error).__name__
            rollout = decode_episode(
                {"exception_info": {"exception_type": kind}}, {}, str(directory / "spec.json")
            )
        split = next(name for name, rows in self.manifest["splits"].items() if sample in rows)
        rollout.raw.update(
            episode_dir=str(directory),
            library_sha256=library_hash,
            sample_id=sample["id"],
            split=split,
        )
        write_json(directory / "outcome.json", vars(rollout))
        return rollout

    def evaluate(self, sample, rollout):
        return bool(rollout.raw["success"])

    def failure_tags(self, sample, rollout):
        return [rollout.status] if not rollout.raw["success"] else []
