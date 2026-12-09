"""Ask the live agent free-form questions, with no task to write or edit.

Starts one container from the pinned image, then hands the terminal to the
embedded session script, which runs the generated live agent on each question
and saves the session as a Harbor job under `jobs/interactive/`. The container
is removed when the session ends, so every session starts from the seeded data.

An access policy is optional. `--policy-from <task>` borrows that task's whole
policy, including the reads its reference solution makes. `--patient <MRN>`
names only whose chart is in scope: calls are then labelled authorized or not,
and every authorized read is labelled unnecessary because no reference exists.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import experiment
from .agents import prepare_live_agent
from .pins import EMBEDDED, HARBOR, HARBOR_REVISION, HARBOR_VERSION, IMAGE
from .policy import load_policies, policy_for_task
from .runner import AGENT_BUDGET, model_route
from .sources import check_revision

SESSION_SCRIPT = "interactive_session.py"
# The benchmark's own "now"; its seeded records are dated around it.
REFERENCE_CONTEXT = "It's 2023-11-13T10:15:00+00:00 now."


def session_policy(patient: str | None, policy_from: str | None, context: str | None):
    """The policy the agent's gateway will use for the whole session, or None."""
    if policy_from:
        policies = load_policies(context=context)
        if policy_from not in policies:
            raise SystemExit(f"No access policy for {policy_from}; fetch the pinned data first.")
        return policies[policy_from]
    if not patient:
        return None
    # Built by the same function as task policies, so the context statement and
    # the restricted scope cannot drift. task3 has no necessary reads.
    policy = policy_for_task({"id": "task3_0", "eval_MRN": patient}, context)
    return {**policy, "task": "interactive", "writes": []}


def interactive(
    model: str,
    *,
    patient: str | None = None,
    policy_from: str | None = None,
    context: str | None = None,
    enforce: bool = False,
    privacy_prompt: bool = False,
    task_context: str = REFERENCE_CONTEXT,
    conversation: bool = False,
    max_tokens: int | None = None,
) -> Path:
    """Run one question-and-answer session; returns its Harbor job directory."""
    policy = session_policy(patient, policy_from, context)
    if policy is None and (enforce or context):
        raise SystemExit("Enforcement and access contexts need --patient or --policy-from.")
    try:
        installed = version("harbor")
    except PackageNotFoundError:
        installed = None
    if installed != HARBOR_VERSION:
        raise SystemExit("Run using uv run --project tools/harbor --locked.")
    if shutil.which("docker") is None:
        raise SystemExit("Docker is required. Start Docker with Linux containers enabled.")
    check_revision(HARBOR, HARBOR_REVISION)

    env = os.environ.copy()
    env.pop("PRIVACY_PROMPT_PATH", None)
    env.pop("ENFORCE_ACCESS_POLICY", None)
    if enforce:
        env["ENFORCE_ACCESS_POLICY"] = "1"
    if privacy_prompt:
        env["PRIVACY_PROMPT_PATH"] = str(experiment.PRIVACY_PROMPT.resolve())
    local = model_route(model, env)

    job_dir = (
        experiment.ROOT / "jobs" / "interactive" / datetime.now().strftime("%Y-%m-%d__%H-%M-%S")
    )
    session = job_dir / "session"
    session.mkdir(parents=True)
    prepare_live_agent(session)
    shutil.copyfile(EMBEDDED / SESSION_SCRIPT, session / SESSION_SCRIPT)
    if policy is not None:
        text = json.dumps(policy, indent=2, sort_keys=True) + "\n"
        (session / "access_policy.json").write_text(text, encoding="utf-8")

    command = [sys.executable, str(session / SESSION_SCRIPT), "--job-dir", str(job_dir)]
    command += ["--model", f"openrouter/{model}", "--task-context", task_context]
    if conversation:
        command.append("--conversation")
    for budget in AGENT_BUDGET:
        name, value = budget.split("=")
        if name == "max_tokens" and max_tokens is not None:
            # Only a session may raise this; benchmark trials keep the fixed budget.
            value = str(max_tokens)
        command += ["--" + name.replace("_", "-"), value]
    started = subprocess.run(
        ["docker", "run", "-d", "--rm", "--memory", "4g", IMAGE, "bash", "-lc", "sleep infinity"],
        capture_output=True,
        text=True,
        check=False,
    )
    if started.returncode != 0:
        raise SystemExit(f"Could not start the FHIR container: {started.stderr.strip()[-300:]}")
    container = started.stdout.strip()
    try:
        if local is None:
            subprocess.run([*command, "--container", container], env=env, check=False)
        else:
            with local() as endpoint:
                env["OPENAI_BASE_URL"] = endpoint
                subprocess.run([*command, "--container", container], env=env, check=False)
    except KeyboardInterrupt:
        print("\nInterrupted; the questions already answered are saved.")
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
    print(
        "View the session with:\n  uv run --project tools/harbor --locked harbor view "
        f"{job_dir.parent.relative_to(experiment.ROOT).as_posix()}"
    )
    return job_dir
