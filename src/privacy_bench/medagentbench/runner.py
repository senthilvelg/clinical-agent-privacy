"""Run one prepared task through Harbor, as the oracle or with a live model."""

import os
import shutil
import subprocess
import sys
import time
import tomllib
from collections import deque
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path

from .agents import prepare_live_agent
from .claude_cli import CLI_PREFIX, cli_endpoint
from .controls import CONTROL_PREFIX, CONTROLS, control_endpoint
from .local_model import LOCAL_PREFIX, local_endpoint_for
from .pins import AGENT, HARBOR, HARBOR_REVISION, HARBOR_VERSION, IMAGE, ROOT, TASKS
from .policy import write_policy
from .sources import check_revision
from .tasks import normalize_shell_scripts, prepare_write_verifier

# Budgets are fixed here so every condition and model gets the same ones.
AGENT_BUDGET = ("max_rounds=8", "max_tokens=2048")


LAUNCH_LOG = "launch_error.log"
# A trial is far shorter than this; an older lock was left by a killed process.
STALE_LOCK_SEC = 45 * 60


def harbor_command() -> Path:
    """The Harbor executable installed beside this interpreter."""
    return Path(sys.executable).with_name("harbor.exe" if os.name == "nt" else "harbor")


def view(folder: Path, port: int | None = None) -> int:
    """Open Harbor's viewer on saved runs; returns when the viewer is stopped."""
    if not folder.is_dir():
        raise SystemExit(f"No such folder: {folder}. Runs are saved under jobs/.")
    command = [str(harbor_command()), "view", str(folder)]
    if port is not None:
        command += ["--port", str(port)]
    try:
        return subprocess.run(command, check=False).returncode
    except KeyboardInterrupt:
        return 0


def launch(command: list[str], env: dict, jobs_dir: Path) -> None:
    """Run Harbor, showing its output; keep the end of it when the launch fails.

    Without this a failed launch leaves no trial directory and no trace of why.
    The log stays in the local jobs directory, with the model key removed.
    """
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    tail: deque[str] = deque(maxlen=200)
    for line in process.stdout:
        sys.stdout.write(line)
        tail.append(line)
    status = process.wait()
    if status == 0:
        return
    text = "".join(tail)
    for name in ("OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        if len(env.get(name) or "") >= 8:
            text = text.replace(env[name], "[key removed]")
    jobs_dir.mkdir(parents=True, exist_ok=True)
    (jobs_dir / LAUNCH_LOG).write_text(
        f"harbor exited with status {status}\n{text}", encoding="utf-8"
    )
    raise subprocess.CalledProcessError(status, command[:2])


def process_alive(pid: int) -> bool:
    """Whether a process with this ID exists. Unknown counts as alive."""
    if os.name == "nt":
        return True  # os.kill would end the process here; runs happen on POSIX.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


@contextmanager
def task_lock(target: Path, poll_sec: float = 2.0):
    """Hold a task's directory for one trial; a second trial waits its turn.

    Trials of a task share its directory: the generated agent and the access
    policy are written there, so a concurrent trial can pick up another trial's
    context. The lock names the process holding it. A lock left by a run that
    was killed is taken over at once, and so is one older than any trial can last.
    """
    lock = target / ".trial.lock"
    waiting = False
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(handle, str(os.getpid()).encode())
            os.close(handle)
            break
        except FileExistsError:
            try:
                stale = time.time() - lock.stat().st_mtime > STALE_LOCK_SEC
                holder = lock.read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                continue
            if stale or (holder.isdigit() and not process_alive(int(holder))):
                lock.unlink(missing_ok=True)
                continue
            if not waiting:
                print(f"Waiting for the running trial of {target.name} to finish.", flush=True)
                waiting = True
            time.sleep(poll_sec)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def model_route(model: str, env: dict):
    """Put the agent's key and endpoint in `env`; return a local endpoint to open, if any."""
    key = env.pop("OPENROUTER_API_KEY", "").strip()
    local = None
    if model.startswith(CONTROL_PREFIX):
        # A scripted control: served locally, so no key is read or sent anywhere.
        if model.removeprefix(CONTROL_PREFIX) not in CONTROLS:
            raise SystemExit(f"Unknown control. Use one of: {', '.join(CONTROLS)}.")
        key, local = "scripted-control", control_endpoint
    elif model.startswith(CLI_PREFIX):
        # Served locally by the Claude Code login; no key is read or sent.
        key, local = "claude-cli", cli_endpoint
    elif model.startswith(LOCAL_PREFIX):
        # Relayed to the owner's own server; no OpenRouter key is read or sent.
        key, local = "local-model", local_endpoint_for(env)
    elif not key:
        raise SystemExit("Set OPENROUTER_API_KEY in your shell before running a model.")
    env["OPENAI_API_KEY"] = key
    env["OPENAI_BASE_URL"] = "https://openrouter.ai/api/v1"
    return local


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
    command = [
        str(harbor_command()),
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
    local = None
    if model is None:
        command += ["--agent", "oracle"]
    else:
        check_revision(HARBOR, HARBOR_REVISION)
        local = model_route(model, env)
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
    if local is not None:
        with local() as endpoint:
            env["OPENAI_BASE_URL"] = endpoint
            launch(command, env, jobs_dir or ROOT / "jobs")
        return
    launch(command, env, jobs_dir or ROOT / "jobs")
