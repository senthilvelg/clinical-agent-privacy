"""Prepare and run a pinned MedAgentBench task through Harbor."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL = ROOT / "data" / "external"
HARBOR = EXTERNAL / "harbor-v0.25.0"
MEDAGENTBENCH = EXTERNAL / "MedAgentBench"
TASKS = EXTERNAL / "medagentbench-read-write-tasks"
PARITY_AGENT = EXTERNAL / "medagentbench-parity-agent"
HARBOR_REVISION = "fdba28fc411e47e8765420a1a063b4918fce3def"
MEDAGENTBENCH_REVISION = "99260117137b09f04837a8c18d18a1107efa55ae"
IMAGE_TAG = "docker.io/alienkevin/medagentbench-harbor:latest"
IMAGE = (
    "docker.io/alienkevin/medagentbench-harbor@"
    "sha256:34f39c0b68c837af39b8e7008bf0d6ab6f862c9595ff24c317db8170d7154b69"
)
AGENT = "fhir_baseline_agent:MedAgentBenchParityAgent"
SMOKE_TASKS = ("task1_1", "task3_1")


def doctor() -> None:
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


def fetch_source(url: str, destination: Path, revision: str) -> None:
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


def bootstrap(prepare_only: bool) -> None:
    if not prepare_only:
        doctor()
    fetch_source("https://github.com/harbor-framework/harbor.git", HARBOR, HARBOR_REVISION)
    fetch_source(
        "https://github.com/stanfordmlgroup/MedAgentBench.git",
        MEDAGENTBENCH,
        MEDAGENTBENCH_REVISION,
    )
    for task_id in SMOKE_TASKS:
        if not (TASKS / task_id / "task.toml").is_file():
            prepare(task_id)
        if not prepare_only:
            run(task_id, None)


TRAJECTORY_HELPER = (ROOT / "scripts" / "agent_helpers" / "trajectory_helpers.py").read_text(
    encoding="utf-8"
)


RESPONSE_HELPER = (ROOT / "scripts" / "agent_helpers" / "response_helpers.py").read_text(
    encoding="utf-8"
)


def parity_agent_source() -> str:
    """Build the project's parity agent from the preserved pinned upstream source."""
    upstream = HARBOR / "adapters" / "medagentbench"
    source = (upstream / "medagentbench_parity_agent.py").read_text(encoding="utf-8")
    setup = "    async def setup(self, environment: BaseEnvironment) -> None:\n        return"
    content = '                text = payload["choices"][0]["message"]["content"]'
    failure = "        assert last_error is not None"
    agent_version = '        return "1.0.0"'
    if any(source.count(anchor) != 1 for anchor in (setup, content, failure, agent_version)):
        raise ValueError("Pinned agent no longer matches the local parity adapter")
    return (
        source.replace(
            setup,
            setup.removesuffix("        return")
            + (
                '        await environment.upload_file(Path(__file__).with_name("fhir_write.py"), '
                '"/workspace/fhir_write.py")\n'
                '        result = await environment.exec("python3 /workspace/fhir_write.py ready", '
                "timeout_sec=195)\n"
                "        if result.return_code != 0:\n"
                "            raise RuntimeError("
                '"Local FHIR server did not become ready during setup")'
            ),
        )
        .replace(
            content,
            "                text = _require_model_text(payload, self.logs_dir, attempt + 1)",
        )
        .replace(
            failure,
            failure + "\n        if isinstance(last_error, ModelResponseError):\n"
            "            raise last_error",
        )
        .replace(agent_version, '        return "1.0.1"')
        + RESPONSE_HELPER
    )


def write_agent(directory: Path, filename: str, source: str) -> None:
    upstream = HARBOR / "adapters" / "medagentbench"
    shutil.copyfile(upstream / "funcs_v1.json", directory / "funcs_v1.json")
    shutil.copyfile(ROOT / "scripts" / "fhir_write.py", directory / "fhir_write.py")
    (directory / filename).write_text(source, encoding="utf-8")


def prepare_parity_agent(directory: Path) -> None:
    source = parity_agent_source()
    directory.mkdir(parents=True, exist_ok=True)
    write_agent(directory, "medagentbench_parity_agent.py", source)


def prepare_live_agent(task: Path) -> None:
    source = parity_agent_source()
    simulated = "                    user_message = DEFAULT_POST_ACK"
    totals = "        context.n_input_tokens = total_input_tokens"
    history = '        llm_history: list[dict[str, str]] = [{"role": "user", "content": prompt}]'
    dispatch = '            if cleaned.startswith("GET"):'
    base_url = '            "openai_base_url": self._openai_base,'
    anchors = (simulated, totals, history, dispatch, base_url)
    if any(source.count(anchor) != 1 for anchor in anchors):
        raise ValueError("Pinned agent no longer matches the local write adapter")
    source = (
        source.replace(
            simulated,
            """                    line, body = cleaned.split("\\n", 1)
                    command = "python3 /workspace/fhir_write.py commit " + shlex.join(
                        [line[4:].strip(), body]
                    )
                    result = await environment.exec(command, timeout_sec=45)
                    user_message = (
                        DEFAULT_POST_ACK if result.return_code == 0
                        else "FHIR write failed or could not be confirmed."
                    )""",
        )
        .replace(
            totals,
            """        write_atif_trajectory(
            self.logs_dir,
            transcript,
            self.name(),
            self.version() or "unknown",
            model_name,
            (total_input_tokens, total_output_tokens, total_cache_tokens),
            final_status,
        )
"""
            + totals,
        )
        .replace(
            history,
            '        prompt += "\\n\\n" + ACTION_PROTOCOL\n'
            "        prompt, privacy_prompt_sha = _apply_privacy_addition(prompt)\n" + history,
        )
        .replace(
            dispatch,
            """            if not _is_single_action(cleaned):
                feedback = "Invalid action. No tool was executed. " + ACTION_PROTOCOL
                transcript.append({"role": "user", "content": feedback})
                llm_history.append({"role": "user", "content": feedback})
                final_status = "invalid_action"
                continue

            final_status = "task_limit_reached"
"""
            + dispatch,
        )
        .replace(
            base_url,
            base_url
            + '\n            "privacy_prompt_sha256": privacy_prompt_sha,'
            + '\n            "action_protocol": "single-action-retry-v2",',
        )
    )
    write_agent(task, "fhir_baseline_agent.py", source + TRAJECTORY_HELPER)


def prepare_write_verifier(task: Path) -> None:
    verifier = task / "tests" / "verify.py"
    source = verifier.read_text(encoding="utf-8")
    if "    ok, details = evaluate_for_refsol(" not in source:
        call = "    ok, details = evaluate_submission(\n"
        check = "    return 0 if ok else 1"
        persistence = "    if ok:\n        from fhir_write import verify\n\n        verify()\n"
        if source.count(call) != 1 or source.count(check) != 1:
            raise ValueError("Unexpected upstream verifier")
        source = source.replace(
            call,
            "    from fhir_write import evaluate_for_refsol\n\n"
            "    ok, details = evaluate_for_refsol(\n        evaluate_submission,\n",
        )
        if persistence not in source:
            source = source.replace(check, persistence + check)
        verifier.write_text(source, encoding="utf-8", newline="\n")
    shutil.copyfile(ROOT / "scripts" / "fhir_write.py", verifier.with_name("fhir_write.py"))


def enable_writes(task: Path) -> None:
    prepare_live_agent(task)
    shutil.copyfile(ROOT / "scripts" / "fhir_write.py", task / "solution" / "fhir_write.py")
    with (task / "solution" / "solve.sh").open("a", encoding="utf-8", newline="\n") as stream:
        stream.write("\npython3 /solution/fhir_write.py oracle\n")
    prepare_write_verifier(task)


def check_revision(repo: Path, revision: str) -> None:
    if not repo.is_dir():
        raise SystemExit(f"Missing {repo}. Follow benchmarks/harbor/MEDAGENTBENCH.md.")
    actual = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True)
    if actual.strip() != revision:
        raise SystemExit(f"Expected {repo.name} at {revision}. Found {actual.strip()}.")


def normalize_shell_scripts(task: Path) -> None:
    # Upstream templates can inherit CRLF from a Windows Git checkout.
    # Linux reads the shebang directly when Harbor executes these scripts.
    for path in task.glob("*/*.sh"):
        source = path.read_bytes()
        normalized = source.replace(b"\r\n", b"\n")
        if normalized != source:
            path.write_bytes(normalized)


def prepare(task_id: str) -> None:
    check_revision(HARBOR, HARBOR_REVISION)
    check_revision(MEDAGENTBENCH, MEDAGENTBENCH_REVISION)
    target = TASKS / task_id
    if target.exists():
        raise SystemExit(f"Task already exists at {target}. Move it aside to regenerate it.")
    TASKS.mkdir(parents=True, exist_ok=True)
    adapter = HARBOR / "adapters" / "medagentbench" / "run_adapter.py"
    with tempfile.TemporaryDirectory(dir=TASKS) as staging:
        subprocess.run(
            [
                sys.executable,
                str(adapter),
                "--medagentbench-repo",
                str(MEDAGENTBENCH),
                "--output-dir",
                staging,
                "--ids",
                task_id,
            ],
            check=True,
        )
        generated = Path(staging) / task_id
        config = generated / "task.toml"
        if not config.is_file():
            raise SystemExit(f"Upstream adapter did not generate {task_id}.")
        source = config.read_text(encoding="utf-8")
        if tomllib.loads(source)["environment"]["docker_image"] != IMAGE_TAG:
            raise SystemExit("Unexpected upstream image. Review the pinned adapter.")
        config.write_text(source.replace(IMAGE_TAG, IMAGE), encoding="utf-8", newline="\n")
        enable_writes(generated)
        normalize_shell_scripts(generated)
        generated.rename(target)
    print(f"Prepared {target}")


def run(
    task_id: str,
    model: str | None,
    jobs_dir: Path | None = None,
    privacy_prompt: Path | None = None,
) -> None:
    target = TASKS / task_id
    config = target / "task.toml"
    if not config.is_file():
        raise SystemExit(f"Prepare {task_id} before running it.")
    if tomllib.loads(config.read_text(encoding="utf-8"))["environment"]["docker_image"] != IMAGE:
        raise SystemExit("Unexpected task image. Regenerate the task using the pinned adapter.")
    if version("harbor") != "0.25.0":
        raise SystemExit("Run using uv run --project tools/harbor --locked.")
    harbor = Path(sys.executable).with_name("harbor.exe" if os.name == "nt" else "harbor")
    command = [
        str(harbor),
        "run",
        "--path",
        str(target),
        "--env",
        "docker",
        "--jobs-dir",
        str(jobs_dir or ROOT / "jobs"),
        "--n-concurrent",
        "1",
    ]
    env = os.environ.copy()
    # The conditions must differ only by this addition; unset means baseline.
    env.pop("PRIVACY_PROMPT_PATH", None)
    if privacy_prompt is not None:
        if model is None:
            raise SystemExit("The privacy prompt applies only to live-model runs.")
        env["PRIVACY_PROMPT_PATH"] = str(privacy_prompt.resolve())
    if model is None:
        command += ["--agent", "oracle"]
    else:
        check_revision(HARBOR, HARBOR_REVISION)
        key = env.pop("OPENROUTER_API_KEY", "").strip()
        if not key:
            raise SystemExit("Set OPENROUTER_API_KEY in your shell before running a model.")
        env["OPENAI_API_KEY"] = key
        env["OPENAI_BASE_URL"] = "https://openrouter.ai/api/v1"
        env["PYTHONPATH"] = str(target)
        # The upstream agent strips one provider prefix before sending the model ID.
        command += [
            "--agent",
            AGENT,
            "--model",
            f"openrouter/{model}",
            "--agent-kwarg",
            "max_rounds=8",
            "--agent-kwarg",
            "max_tokens=2048",
        ]
    if shutil.which("docker") is None:
        raise SystemExit("Docker is required. Start Docker with Linux containers enabled.")
    normalize_shell_scripts(target)
    prepare_write_verifier(target)
    if model is not None:
        prepare_live_agent(target)
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def experiment(
    model: str,
    category: str,
    instances: int,
    trials: int,
    tasks: list[str] | None = None,
) -> None:
    """Run the prompt-only access-minimization A/B on chosen task instances."""
    prompt_path = ROOT / "prompts" / "medagentbench_privacy.md"
    if not prompt_path.is_file():
        raise SystemExit(f"Missing {prompt_path}.")
    # An explicit list lets the owner stratify across task branches, e.g.
    # include the rare instances where orders are required.
    task_ids = tasks or [f"{category}_{index}" for index in range(1, instances + 1)]
    conditions = (("baseline", None), ("privacy", prompt_path))
    total = len(task_ids) * trials * len(conditions)
    print(
        f"Running {total} billable {model} trials: {len(task_ids)} tasks x "
        f"{trials} trials x {len(conditions)} conditions. Interrupt now to stop."
    )
    session = uuid4().hex
    plans = {}
    for condition, _ in conditions:
        directory = ROOT / "jobs" / f"experiment-{condition}" / session
        directory.mkdir(parents=True)
        plan = build_experiment_plan(model, condition, task_ids, trials)
        plans[condition] = (directory, plan)
        save_experiment_plan(directory, plan)
    failures = 0
    for index in range(len(task_ids) * trials):
        for condition, prompt in conditions:
            directory, plan = plans[condition]
            entry = plan["trials"][index]
            try:
                if not (TASKS / entry["task"] / "task.toml").is_file():
                    prepare(entry["task"])
                run(entry["task"], model, jobs_dir=directory / entry["slot"], privacy_prompt=prompt)
                entry["status"] = "launched"
            except (subprocess.CalledProcessError, SystemExit, OSError):
                # Persist a safe category, never arbitrary exception text or credentials.
                entry["status"] = "launch_error"
                failures += 1
            finally:
                save_experiment_plan(directory, plan)
    print(f"Finished with {failures} failed launches out of {total}.")
    print(
        "Score with: uv run --locked python scripts/score_trajectories.py "
        "jobs/experiment-baseline jobs/experiment-privacy"
    )


def build_experiment_plan(model: str, condition: str, task_ids: list[str], trials: int) -> dict:
    """Build stable slots before any preparation or launch can fail."""
    return {
        "schema_version": 1,
        "model": model,
        "condition": condition,
        "trials": [
            {"slot": f"trial-{index:04d}", "task": task, "repeat": repeat, "status": "planned"}
            for index, (task, repeat) in enumerate(
                (task, repeat) for task in task_ids for repeat in range(1, trials + 1)
            )
        ],
    }


def save_experiment_plan(directory: Path, plan: dict) -> None:
    """Atomically retain every planned slot, including interrupted runs."""
    temporary = directory / "plan.tmp"
    temporary.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    temporary.replace(directory / "plan.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    commands.add_parser("prepare-parity-agent", help="Generate the local paper-parity agent")
    setup = commands.add_parser("bootstrap")
    setup.add_argument("--prepare-only", action="store_true", help="Skip Docker and oracle trials")
    for name in ("prepare", "oracle", "run"):
        command = commands.add_parser(name)
        command.add_argument("--task", default="task1_1")
        if name == "run":
            command.add_argument("--model", required=True, help="OpenRouter provider/model ID")
    ab = commands.add_parser("experiment", help="Prompt-only access-minimization A/B")
    ab.add_argument("--model", required=True, help="OpenRouter provider/model ID")
    ab.add_argument("--category", default="task9")
    ab.add_argument("--instances", type=int, default=10, help="Task instances, 1..N")
    ab.add_argument("--trials", type=int, default=3, help="Trials per task and condition")
    ab.add_argument(
        "--tasks",
        nargs="+",
        default=None,
        help="Explicit task IDs (overrides --category/--instances), e.g. task9_3 task5_21",
    )
    args = parser.parse_args()
    if args.command == "doctor":
        doctor()
        return
    if args.command == "prepare-parity-agent":
        check_revision(HARBOR, HARBOR_REVISION)
        prepare_parity_agent(PARITY_AGENT)
        print(f"Prepared {PARITY_AGENT}")
        return
    if args.command == "bootstrap":
        bootstrap(args.prepare_only)
        return
    if args.command == "experiment":
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.:-]+", args.model):
            parser.error("Use an OpenRouter provider/model ID, such as openai/gpt-4o-mini.")
        if not re.fullmatch(r"task[0-9]+", args.category):
            parser.error("Expected a category such as task9.")
        if not 1 <= args.instances <= 30 or not 1 <= args.trials <= 10:
            parser.error("Use 1-30 instances and 1-10 trials.")
        if args.tasks is not None:
            if len(args.tasks) > 60 or any(
                not re.fullmatch(r"task[0-9]+_[0-9]+", task) for task in args.tasks
            ):
                parser.error("Expected up to 60 task IDs such as task9_3.")
        experiment(args.model, args.category, args.instances, args.trials, args.tasks)
        return
    if not re.fullmatch(r"task[0-9]+_[0-9]+", args.task):
        parser.error("Expected a MedAgentBench task ID such as task1_1.")
    if args.command == "prepare":
        prepare(args.task)
    elif args.command == "oracle":
        run(args.task, None)
    else:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.:-]+", args.model):
            parser.error("Use an OpenRouter provider/model ID, such as openai/gpt-4o-mini.")
        run(args.task, args.model)


if __name__ == "__main__":
    main()
