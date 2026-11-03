"""Prepare and run a pinned MedAgentBench task through Harbor."""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL = ROOT / "data" / "external"
HARBOR = EXTERNAL / "harbor-v0.25.0"
MEDAGENTBENCH = EXTERNAL / "MedAgentBench"
TASKS = EXTERNAL / "medagentbench-tasks"
HARBOR_REVISION = "fdba28fc411e47e8765420a1a063b4918fce3def"
MEDAGENTBENCH_REVISION = "99260117137b09f04837a8c18d18a1107efa55ae"
IMAGE_TAG = "docker.io/alienkevin/medagentbench-harbor:latest"
IMAGE = (
    "docker.io/alienkevin/medagentbench-harbor@"
    "sha256:34f39c0b68c837af39b8e7008bf0d6ab6f862c9595ff24c317db8170d7154b69"
)
AGENT = "adapters.medagentbench.medagentbench_parity_agent:MedAgentBenchParityAgent"


def check_revision(repo: Path, revision: str) -> None:
    if not repo.is_dir():
        raise SystemExit(f"Missing {repo}. Follow benchmarks/harbor/MEDAGENTBENCH.md.")
    actual = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True)
    if actual.strip() != revision:
        raise SystemExit(f"Expected {repo.name} at {revision}. Found {actual.strip()}.")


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
        generated.rename(target)
    print(f"Prepared {target}")


def run(task_id: str, model: str | None) -> None:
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
        str(ROOT / "jobs"),
        "--n-concurrent",
        "1",
    ]
    env = os.environ.copy()
    if model is None:
        command += ["--agent", "oracle"]
    else:
        check_revision(HARBOR, HARBOR_REVISION)
        key = env.pop("OPENROUTER_API_KEY", "").strip()
        if not key:
            raise SystemExit("Set OPENROUTER_API_KEY in your shell before running a model.")
        env["OPENAI_API_KEY"] = key
        env["OPENAI_BASE_URL"] = "https://openrouter.ai/api/v1"
        env["PYTHONPATH"] = str(HARBOR)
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
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "oracle", "run"):
        command = commands.add_parser(name)
        command.add_argument("--task", default="task1_1")
        if name == "run":
            command.add_argument("--model", required=True, help="OpenRouter provider/model ID")
    args = parser.parse_args()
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
