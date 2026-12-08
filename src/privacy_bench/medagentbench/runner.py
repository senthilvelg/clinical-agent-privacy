"""Run one prepared task through Harbor, as the oracle or with a live model."""

import os
import shutil
import subprocess
import sys
import tomllib
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path

from .agents import prepare_live_agent
from .claude_cli import CLI_PREFIX, cli_endpoint
from .controls import CONTROL_PREFIX, CONTROLS, control_endpoint
from .pins import AGENT, HARBOR, HARBOR_REVISION, HARBOR_VERSION, IMAGE, ROOT, TASKS
from .policy import write_policy
from .sources import check_revision
from .tasks import normalize_shell_scripts, prepare_write_verifier

# Budgets are fixed here so every condition and model gets the same ones.
AGENT_BUDGET = ("max_rounds=8", "max_tokens=2048")


@contextmanager
def task_lock(target: Path):
    """Refuse a second trial of one task while the first is running.

    Trials of a task share its directory: the generated agent and the access
    policy are written there, so a concurrent trial can pick up another trial's
    context.
    """
    lock = target / ".trial.lock"
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        raise SystemExit(
            f"Another trial of {target.name} is running. If none is, delete {lock.name} there."
        ) from None
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def run(
    task_id: str,
    model: str | None,
    jobs_dir: Path | None = None,
    privacy_prompt: Path | None = None,
    enforce: bool = False,
    context: str | None = None,
) -> None:
    """Launch one trial. No model means the oracle solution, with no paid calls."""
    target = TASKS / task_id
    if not (target / "task.toml").is_file():
        raise SystemExit(f"Prepare {task_id} before running it.")
    with task_lock(target):
        _run(task_id, model, jobs_dir, privacy_prompt, enforce, context)


def _run(
    task_id: str,
    model: str | None,
    jobs_dir: Path | None = None,
    privacy_prompt: Path | None = None,
    enforce: bool = False,
    context: str | None = None,
) -> None:
    target = TASKS / task_id
    config = target / "task.toml"
    if not config.is_file():
        raise SystemExit(f"Prepare {task_id} before running it.")
    if tomllib.loads(config.read_text(encoding="utf-8"))["environment"]["docker_image"] != IMAGE:
        raise SystemExit("Unexpected task image. Regenerate the task using the pinned adapter.")
    if version("harbor") != HARBOR_VERSION:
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
    env.pop("ENFORCE_ACCESS_POLICY", None)
    if enforce:
        if model is None:
            raise SystemExit("Enforcement applies only to live-model runs.")
        env["ENFORCE_ACCESS_POLICY"] = "1"
    if privacy_prompt is not None:
        if model is None:
            raise SystemExit("The privacy prompt applies only to live-model runs.")
        env["PRIVACY_PROMPT_PATH"] = str(privacy_prompt.resolve())
    if model is None:
        command += ["--agent", "oracle"]
    else:
        check_revision(HARBOR, HARBOR_REVISION)
        key = env.pop("OPENROUTER_API_KEY", "").strip()
        if model.startswith(CONTROL_PREFIX):
            # A scripted control: served locally, so no key is read or sent anywhere.
            if model.removeprefix(CONTROL_PREFIX) not in CONTROLS:
                raise SystemExit(f"Unknown control. Use one of: {', '.join(CONTROLS)}.")
            key = "scripted-control"
        elif model.startswith(CLI_PREFIX):
            # Served locally by the Claude Code login; no key is read or sent.
            key = "claude-cli"
        elif not key:
            raise SystemExit("Set OPENROUTER_API_KEY in your shell before running a model.")
        env["OPENAI_API_KEY"] = key
        env["OPENAI_BASE_URL"] = "https://openrouter.ai/api/v1"
        env["PYTHONPATH"] = str(target)
        # The upstream agent strips one provider prefix before sending the model ID.
        command += ["--agent", AGENT, "--model", f"openrouter/{model}"]
        for budget in AGENT_BUDGET:
            command += ["--agent-kwarg", budget]
    if shutil.which("docker") is None:
        raise SystemExit("Docker is required. Start Docker with Linux containers enabled.")
    normalize_shell_scripts(target)
    prepare_write_verifier(target)
    if model is not None:
        prepare_live_agent(target)
        # Every condition gets the policy so each trial records it; only
        # ENFORCE_ACCESS_POLICY makes the agent's gateway act on it.
        write_policy(task_id, target, context)
    local = None
    if model is not None and model.startswith(CONTROL_PREFIX):
        local = control_endpoint
    elif model is not None and model.startswith(CLI_PREFIX):
        local = cli_endpoint
    if local is not None:
        with local() as endpoint:
            env["OPENAI_BASE_URL"] = endpoint
            subprocess.run(command, cwd=ROOT, env=env, check=True)
        return
    subprocess.run(command, cwd=ROOT, env=env, check=True)
