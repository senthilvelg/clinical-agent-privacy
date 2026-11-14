"""Synthetic acceptance demo: real parity loop/HTTP bridge, stub environment/grader."""

import asyncio
import importlib.util
import json
import re
import sys
from copy import deepcopy
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from harbor.agents.factory import AgentFactory

from .bridge import SkillInferenceMixin
from .contract import ROOT, write_json
from .episode import agent_config, prepare_executor


class FakeProposalClient:
    """Controlled model replies parsed by the real GRASP SkillUpdater."""

    def __init__(self, **kwargs):
        self.proposals = 0

    def inference(self, history, tools=None):
        prompt = history[0]["content"]
        if prompt.startswith("Classify each failing"):
            return json.dumps(
                {
                    "labels": {
                        sid: "missing_general_rule"
                        for sid in re.findall(r'  "([a-z_0-9]+)": instruction=', prompt)
                    },
                    "new_labels": {"missing_general_rule": "Missing reusable guidance"},
                }
            )
        if prompt.startswith("You are diagnosing"):
            return "{}"
        self.proposals += 1
        bad = self.proposals % 2 == 0
        return json.dumps(
            [
                {
                    "action": "ADD",
                    "name": "regression" if bad else "improvement",
                    "description": "Synthetic protocol instruction",
                    "tags": ["synthetic"],
                    "content": "REGRESS_ALWAYS" if bad else "USE_CORRECT_ANSWER",
                }
            ]
        )


class FakeHarborEpisodes:
    def __init__(self, responses=None):
        self.specs = []
        self.inputs = []
        self.responses = iter(responses) if responses is not None else None
        self.submissions = []
        self.environment_calls = []

    def __call__(self, spec):
        from harbor.models.agent.context import AgentContext

        directory = Path(spec["episode_dir"])
        source_dir = directory / "executor"
        prepare_executor(source_dir)
        module_name = "offline_parity_" + uuid4().hex
        module_spec = importlib.util.spec_from_file_location(
            module_name, source_dir / "medagentbench_parity_agent.py"
        )
        module = importlib.util.module_from_spec(module_spec)
        sys.modules[module_name] = module
        module_spec.loader.exec_module(module)
        wrapper_name = "offline_bridge_" + uuid4().hex
        wrapper = ModuleType(wrapper_name)
        wrapper.GraspParityAgent = type(
            "GraspParityAgent", (SkillInferenceMixin, module.MedAgentBenchParityAgent), {}
        )
        sys.modules[wrapper_name] = wrapper
        config = agent_config(spec)
        config.import_path = (
            module_name + ":MedAgentBenchParityAgent"
            if spec["baseline"]
            else wrapper_name + ":GraspParityAgent"
        )
        logs = directory / "trials" / spec["trial_name"] / "agent"
        logs.mkdir(parents=True)
        agent = AgentFactory.create_agent_from_config(config, logs_dir=logs)
        # Only environment boundaries and HTTP are stubbed. Agent.run, parsing,
        # simulated writes, retry implementation and constructor kwargs are real.
        agent._load_task_metadata = AsyncMock(return_value={})
        submitted = {}

        async def capture_answer(environment, payload):
            submitted.update(payload)

        agent._write_answer_json = capture_answer
        environment = SimpleNamespace(
            exec=AsyncMock(
                return_value=SimpleNamespace(
                    return_code=0, stdout='{"resourceType":"Bundle","total":0}', stderr=""
                )
            )
        )
        calls = []

        def post(url, *, json, **kwargs):
            calls.append(deepcopy(json))
            text = " ".join(str(m.get("content", "")) for m in json["messages"])
            # No task ID or evaluator answer is given to the skill writer/model.
            content = (
                'FINISH(["correct"])'
                if ("USE_CORRECT_ANSWER" in text or "Already solved synthetic control" in text)
                and "REGRESS_ALWAYS" not in text
                else 'FINISH(["wrong"])'
            )
            if self.responses is not None:
                content = next(self.responses)
            response = Mock()
            response.json.return_value = {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            }
            return response

        context = AgentContext()
        instruction = (
            "## Original Instruction\n"
            + (
                "Already solved synthetic control."
                if spec["sample_id"] == "synthetic_control"
                else "Synthetic task."
            )
            + "\n## Context\nsynthetic\n## Environment\n"
        )
        with (
            patch.object(module.requests, "post", side_effect=post),
            patch.object(module.time, "sleep"),
            patch.dict("os.environ", {"OPENAI_API_KEY": "offline-placeholder"}),
        ):
            asyncio.run(agent.run(instruction, environment, context))
        self.specs.append(deepcopy(spec))
        self.inputs.extend(calls)
        self.submissions.append(deepcopy(submitted))
        self.environment_calls.append(environment.exec.call_args_list)
        reward = float(submitted.get("result") == ["correct"])
        result = {
            "task_name": spec["sample_id"],
            "agent_result": {
                "metadata": context.metadata,
                "n_input_tokens": context.n_input_tokens,
                "n_output_tokens": context.n_output_tokens,
                "cost_usd": 0.0,
            },
            "verifier_result": {"rewards": {"reward": reward}},
        }
        reference = logs.parent / "result.json"
        write_json(reference, result)
        debug = json.loads((logs / "medagentbench-parity-agent.json").read_text())
        full = logs / "grasp-history.json"
        history = json.loads(full.read_text()) if full.exists() else None
        # Keep the synthetic stub's outcome distinct from actual benchmark grades.
        write_json(directory / "offline-stub.json", {"synthetic_grader": True})
        del sys.modules[module_name], sys.modules[wrapper_name]
        return result, debug, history, str(reference)


def synthetic_manifest():
    return json.loads((ROOT / "data/fixtures/grasp_splits.synthetic.json").read_text())


def run_demo(output=None):
    from .task import MedAgentBenchTask
    from .workflow import develop, frozen_evaluate

    output = Path(output) if output else ROOT / "outputs/grasp-offline" / uuid4().hex
    output.mkdir(parents=True, exist_ok=False)
    manifest = synthetic_manifest()
    config = {
        "learning": True,
        "model": {"model_name": "offline/fake", "api_base": "https://openrouter.ai/api/v1"},
        "tasks_root": str(output / "synthetic-tasks"),
        "cycle": {
            "epochs": 1,
            "update_every": 2,
            "batch_concurrency": 1,
            "max_proposals": 1,
            "max_learned_skills": 3,
            "grpo_k": 2,
            "grpo_eval_n": 4,
            "seed": 1,
        },
    }
    runner = FakeHarborEpisodes()
    library = develop(
        manifest,
        config,
        output / "development",
        runner,
        "scripts.grasp_medagentbench.offline.FakeProposalClient",
    )
    frozen_config = {k: v for k, v in config.items() if k != "cycle"}
    frozen_config["learning"] = False
    with patch("grasp.cycle.SkillUpdater", side_effect=AssertionError("Frozen updater invoked")):
        frozen = frozen_evaluate(manifest, library, frozen_config, output / "evaluation", runner)
    baseline_task = MedAgentBenchTask(
        manifest, output / "baseline", config["model"], Path(config["tasks_root"]), runner
    )
    baseline = baseline_task.rollout(manifest["splits"]["test"][0], object())
    updates = json.loads((output / "development/epoch_0/skill_updates.json").read_text())
    decisions = [item for event in updates for item in event["grpo"]]
    report = {
        "synthetic_offline_only": True,
        "accepted_improvement": any(
            p["name"] == "improvement" for e in updates for p in e["applied"]
        ),
        "rejected_regression": any(
            d["proposal"]["name"] == "regression" and d["regressions"] > 0 and d["score"] < 0
            for d in decisions
        ),
        "frozen_unchanged": json.loads((output / "evaluation/report.json").read_text())[
            "library_unchanged"
        ],
        "test_successes": sum(row["success"] for row in frozen),
        "baseline_successes": int(baseline.raw["success"]),
        "isolated_libraries": len({s["library_sha256"] for s in runner.specs}),
        "episodes": len(runner.specs),
        "report": str(output / "acceptance.json"),
    }
    write_json(output / "acceptance.json", report)
    return report
