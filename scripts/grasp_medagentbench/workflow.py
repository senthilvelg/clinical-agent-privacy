"""Separate development and frozen entry points; no updater in evaluation."""

import json
from importlib.metadata import distribution, version
from pathlib import Path
from urllib.parse import urlsplit

from grasp.skills.agent import SkillAwareAgent

from privacy_bench.medagentbench import pins

from .contract import (
    EXECUTOR,
    GRASP_REVISION,
    MAX_SKILLS,
    ROOT,
    SnapshotRepository,
    artifact_path,
    digest,
    file_hash,
    library_document,
    load_library,
    write_json,
)
from .task import MedAgentBenchTask, native_episode


def validate_config(config, frozen=False):
    allowed = {"learning", "model", "tasks_root"} | (set() if frozen else {"cycle"})
    if set(config) - allowed or config.get("learning") is not (not frozen):
        raise ValueError(
            "Frozen evaluation forbids learning/updater settings; "
            "development requires learning=true"
        )
    model = config.get("model", {})
    if set(model) != {"model_name", "api_base"} or not model["model_name"]:
        raise ValueError("Explicit model name and API endpoint are required")
    url = urlsplit(model["api_base"])
    if url.scheme != "https" or url.username or url.password or url.query or url.fragment:
        raise ValueError("Use a credential-free HTTPS API endpoint")
    if model["api_base"] != "https://openrouter.ai/api/v1":
        raise ValueError("This adapter currently supports the existing OpenRouter transport only")
    if not frozen:
        bounds = {
            "epochs": (1, 10),
            "update_every": (1, 50),
            "batch_concurrency": (1, 4),
            "max_proposals": (1, 4),
            "max_learned_skills": (1, MAX_SKILLS),
            "grpo_k": (1, 4),
            "grpo_eval_n": (2, 50),
            "seed": (0, 2**31),
        }
        cycle = config.get("cycle", {})
        if set(cycle) != set(bounds):
            raise ValueError("Specify every bounded cycle setting explicitly")
        for key, (low, high) in bounds.items():
            if type(cycle[key]) is not int or not low <= cycle[key] <= high:
                raise ValueError(f"Invalid bounded cycle setting: {key}")


def provenance(config, manifest):
    installed = json.loads(distribution("grasp-skills").read_text("direct_url.json") or "{}")
    if (
        installed.get("vcs_info", {}).get("commit_id") != GRASP_REVISION
        or version("harbor") != pins.HARBOR_VERSION
    ):
        raise ValueError("Run in the separately locked Harbor environment with pinned GRASP")
    return {
        "config": config,
        "config_sha256": digest(config),
        "split_sha256": digest(manifest),
        "split_manifest": manifest,
        "grasp_revision": GRASP_REVISION,
        "harbor_revision": pins.HARBOR_REVISION,
        "medagentbench_revision": pins.MEDAGENTBENCH_REVISION,
        "executor": EXECUTOR,
        "core_lock_sha256": file_hash(ROOT / "uv.lock"),
        "harbor_lock_sha256": file_hash(ROOT / "tools/harbor/uv.lock"),
        "integration_sources": {
            str(p.relative_to(ROOT)): file_hash(p)
            for p in sorted(Path(__file__).parent.glob("*.py"))
        },
    }


def summarize_outcomes(run_dir):
    rows = []
    for spec in sorted(run_dir.glob("episodes/*/*/spec.json")):
        outcome = spec.with_name("outcome.json")
        rows.append(
            json.loads(outcome.read_text(encoding="utf-8"))
            if outcome.exists()
            else {"status": "missing", "raw": {"success": False, "cost_usd": None}}
        )
    known_costs = [r["raw"]["cost_usd"] for r in rows if r["raw"].get("cost_usd") is not None]
    return {
        "episodes": len(rows),
        "successes": sum(r["raw"]["success"] for r in rows),
        "success_rate_all_episodes": sum(r["raw"]["success"] for r in rows) / len(rows)
        if rows
        else None,
        "statuses": {
            s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})
        },
        "input_tokens": sum(r["raw"].get("n_input_tokens") or 0 for r in rows),
        "output_tokens": sum(r["raw"].get("n_output_tokens") or 0 for r in rows),
        "cached_input_tokens": sum(r["raw"].get("n_cache_tokens") or 0 for r in rows),
        "known_cost_usd": sum(known_costs),
        "episodes_without_cost": len(rows) - len(known_costs),
    }


def develop(manifest, config, run_dir, episode_runner=native_episode, proposal_class=None):
    validate_config(config)
    # The learning module/updater is intentionally imported only on this path.
    from .learning import HarborSkillCycle

    run_dir = artifact_path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=False)
    write_json(run_dir / "provenance.json", provenance(config, manifest))
    task = MedAgentBenchTask(
        manifest, run_dir, config["model"], Path(config["tasks_root"]), episode_runner
    )
    base = run_dir / "base"
    base.mkdir()
    (base / "skeleton.md").write_text(
        "---\nname: skeleton\ndescription: Template only\n---\n"
        "## When to Use\nDescribe a general trigger.\n## Guidance\nState a reusable rule.\n",
        encoding="utf-8",
    )
    agent = {
        "module": proposal_class or "scripts.grasp_medagentbench.proposer.ProposalClient",
        "parameters": {**config["model"], "usage_path": str(run_dir / "proposal-usage.jsonl")},
    }
    runner = HarborSkillCycle(
        {
            "cycle": {**config["cycle"], "run_baseline": True},
            "skills": {"base_dir": str(base)},
            "agent": agent,
        },
        run_dir,
        task,
    )
    runner.run()
    library = library_document(runner.skill_repo.load_all())
    write_json(run_dir / "selected-library.json", library)
    report = {
        "phase": "development",
        "library_sha256": digest(library),
        "selected_checkpoint": runner._best_checkpoint_label,
        "validation_score": runner._best_val_score,
        **summarize_outcomes(run_dir),
    }
    proposal_path = run_dir / "proposal-usage.jsonl"
    report["proposal_usage"] = (
        [json.loads(line) for line in proposal_path.read_text().splitlines()]
        if proposal_path.exists()
        else []
    )
    write_json(run_dir / "report.json", report)
    return run_dir / "selected-library.json"


def frozen_evaluate(manifest, library_path, config, run_dir, episode_runner=native_episode):
    validate_config(config, frozen=True)
    library_path = Path(library_path)
    document = load_library(library_path)
    before = file_hash(library_path)
    run_dir = artifact_path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=False)
    write_json(run_dir / "provenance.json", provenance(config, manifest))
    write_json(run_dir / "frozen-library.json", document)
    task = MedAgentBenchTask(
        manifest, run_dir, config["model"], Path(config["tasks_root"]), episode_runner
    )
    # No learned repository, cycle runner, or SkillUpdater is constructed here.
    agent = SkillAwareAgent(None, SnapshotRepository(document))
    outcomes = []
    try:
        for sample in task.samples("test"):
            rollout = task.rollout(sample, agent)
            outcomes.append(
                {
                    "id": sample["id"],
                    "success": task.evaluate(sample, rollout),
                    "status": rollout.status,
                    **rollout.raw,
                }
            )
    finally:
        try:
            after = file_hash(library_path)
            unchanged = before == after and digest(load_library(library_path)) == digest(document)
        except (OSError, ValueError):
            after, unchanged = None, False
        write_json(
            run_dir / "report.json",
            {
                "phase": "frozen-test",
                "library_sha256": digest(document),
                "file_hash_before": before,
                "file_hash_after": after,
                "library_unchanged": unchanged,
                "outcomes": outcomes,
                **summarize_outcomes(run_dir),
            },
        )
        if not unchanged:
            raise RuntimeError("Frozen skill library changed during evaluation")
    return outcomes
