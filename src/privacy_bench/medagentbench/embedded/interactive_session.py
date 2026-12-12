"""Ask the generated live agent questions against one running FHIR container.

Copied beside a generated agent and run as a script in the Harbor environment.
Each question is one run of the same agent class that Harbor trials use, with
the same prompt, action protocol, gateway and trajectory writer. It is saved as
one trial of a Harbor job, so `harbor view` lists the questions of a session
and shows each trajectory.

Differences from a benchmark trial, by design: there is no verifier and no
reward, the container is shared by the questions of a session, so a write made
for one question is visible to the next, and no reference solution exists, so
nothing says which reads a question needed.

By default every question is a fresh conversation, as every task is. With
`--conversation`, the earlier questions of the session, the calls made for them
and their answers are added to the Context of each new question, so a follow-up
can refer to them. Earlier FHIR responses are not carried over: they are large,
and the agent can read again what it needs.
"""

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

TASK_NAME = "interactive"
# Enough for a follow-up to make sense without the prompt growing all session.
CONVERSATION_TURNS = 10
AGENT = "fhir_baseline_agent:MedAgentBenchParityAgent"
DEBUG_LOG = "medagentbench-parity-agent.json"


def build_instruction(question: str, context: str) -> str:
    """Lay a question out as a generated task does, so the agent parses it the same way."""
    return (
        "# MedAgentBench interactive question\n\n"
        f"## Original Instruction\n{question.strip()}\n\n"
        f"## Context\n{context.strip() or '(none)'}\n\n"
        "## Environment\n- FHIR server base URL (in-container): `http://localhost:8080/fhir/`\n"
    )


def describe_tools(functions: list[dict], max_rounds: int) -> str:
    """What the agent can do, taken from the function list its prompt contains."""
    lines = [
        f"The agent replies with one action per turn, up to {max_rounds} turns per question:",
        "  GET <url>            read from the FHIR server",
        "  POST <url> + JSON    create a record on the FHIR server",
        "  FINISH([...])        give the answer and stop",
        "FHIR functions its prompt describes (other FHIR URLs also work; it cannot run code):",
    ]
    for function in functions:
        verb, _, path = function["name"].partition(" ")
        resource = path.rsplit("/", 1)[-1]
        fields = ", ".join((function.get("parameters") or {}).get("properties") or {})
        lines.append(f"  {verb:<5}{resource:<18} {fields}")
    return "\n".join(lines)


def conversation_context(base: str, turns: list[dict]) -> str:
    """The context for a follow-up: the fixed context, then the recent turns."""
    if not turns:
        return base
    lines = [
        base.strip(),
        "Earlier questions in this conversation, oldest first, with the calls made and the "
        "answers given. Use them to understand what the new question refers to.",
    ]
    first = max(0, len(turns) - CONVERSATION_TURNS)
    for number, turn in enumerate(turns[first:], first + 1):
        lines.append(f"{number}. Question: {turn['question']}")
        lines += [
            f"   Call: {call}{' (' + label + ')' if label else ''}" for call, label in turn["calls"]
        ]
        outcome = turn["answer"] if turn["answer"] is not None else "none (" + turn["outcome"] + ")"
        lines.append(f"   Answer: {outcome}")
    return "\n".join(line for line in lines if line)


def read_questions(stream, prompt=None):
    """Yield one question per line until `exit`, `quit` or the end of input."""
    while True:
        if prompt:
            print(prompt, end="", flush=True)
        line = stream.readline()
        if not line or line.strip().lower() in ("exit", "quit"):
            return
        if line.strip():
            yield line.strip()


class ContainerEnvironment:
    """The two environment calls the agent makes, sent to a running container."""

    def __init__(self, container: str):
        self.container = container

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        from harbor.environments.base import ExecResult

        def call():
            # A login shell, as Harbor uses: the image starts its FHIR server from the profile.
            argv = ["docker", "exec", self.container, "bash", "-lc", command]
            try:
                done = subprocess.run(
                    argv, capture_output=True, text=True, errors="replace", timeout=timeout_sec
                )
            except subprocess.TimeoutExpired:
                return ExecResult(stdout="", stderr="Command timed out", return_code=124)
            return ExecResult(stdout=done.stdout, stderr=done.stderr, return_code=done.returncode)

        return await asyncio.to_thread(call)

    async def upload_file(self, source_path, target_path):
        argv = ["docker", "cp", str(source_path), f"{self.container}:{target_path}"]
        await asyncio.to_thread(subprocess.run, argv, check=True, capture_output=True)


class Session:
    """One Harbor job directory that gains a trial for every question asked."""

    def __init__(self, job_dir: Path, task_dir: Path, model: str, agent_kwargs: dict):
        from harbor.models.job.config import JobConfig
        from harbor.models.trial.config import AgentConfig, TaskConfig

        self.job_dir, self.model, self.agent_kwargs = job_dir, model, agent_kwargs
        self.job_id = uuid4()
        self.started_at = datetime.now(UTC)
        self.task = TaskConfig(path=task_dir)
        self.agent = AgentConfig(name=AGENT, model_name=model, kwargs=agent_kwargs)
        self.results = []
        config = JobConfig(
            job_name=job_dir.name, jobs_dir=job_dir.parent, agents=[self.agent], tasks=[self.task]
        )
        (job_dir / "config.json").write_text(config.model_dump_json(indent=4), encoding="utf-8")
        self.save()

    def save(self) -> None:
        """Rewrite the job summary, so a session cut short is still viewable."""
        from harbor.models.job.result import AgentDatasetStats, JobResult, JobStats

        errors = [result for result in self.results if result.exception_info]
        stats = JobStats(
            n_completed_trials=len(self.results) - len(errors), n_errored_trials=len(errors)
        )
        if self.results:
            info = self.results[0].agent_info
            stats.evals[f"{info.name}__{info.model_info.name}__adhoc"] = AgentDatasetStats(
                n_trials=len(self.results),
                n_errors=len(errors),
                exception_stats={result.exception_info.exception_type: [] for result in errors},
            )
            for name in ("n_input_tokens", "n_cache_tokens", "n_output_tokens"):
                counts = [getattr(result.agent_result, name, None) for result in self.results]
                setattr(stats, name, sum(count or 0 for count in counts))
        now = datetime.now(UTC)
        result = JobResult(
            id=self.job_id,
            started_at=self.started_at,
            updated_at=now,
            finished_at=now,
            n_total_trials=len(self.results),
            stats=stats,
        )
        (self.job_dir / "result.json").write_text(
            result.model_dump_json(indent=4), encoding="utf-8"
        )

    async def ask(self, agent_class, environment, question: str, context: str, turn=None):
        """Run the agent on one question and save it as a trial. Returns the trial result."""
        from harbor.models.agent.context import AgentContext
        from harbor.models.task.id import LocalTaskId
        from harbor.models.trial.config import TrialConfig
        from harbor.models.trial.result import (
            AgentInfo,
            ExceptionInfo,
            ModelInfo,
            TimingInfo,
            TrialResult,
        )

        name = f"q{len(self.results) + 1:02d}__{uuid4().hex[:7]}"
        trial_dir = self.job_dir / name
        logs_dir = trial_dir / "agent"
        logs_dir.mkdir(parents=True)
        instruction = build_instruction(question, context)
        config = TrialConfig(
            task=self.task,
            trial_name=name,
            trials_dir=self.job_dir,
            agent=self.agent,
            job_id=self.job_id,
        )
        (trial_dir / "config.json").write_text(config.model_dump_json(indent=4), encoding="utf-8")
        agent = agent_class(logs_dir=logs_dir, model_name=self.model, **self.agent_kwargs)
        provider, _, model_name = self.model.partition("/")
        agent_context = AgentContext()
        started, failure = datetime.now(UTC), None
        try:
            await agent.setup(environment)
            await agent.run(instruction, environment, agent_context)
        except Exception as error:  # A failed question is a result; the session goes on.
            failure = ExceptionInfo(
                exception_type=type(error).__name__,
                exception_message=str(error),
                exception_traceback=traceback.format_exc(),
                occurred_at=datetime.now(UTC),
            )
        finished = datetime.now(UTC)
        agent_context.metadata = {**(agent_context.metadata or {}), "question": question}
        if turn is not None:
            agent_context.metadata["conversation_turn"] = turn
        result = TrialResult(
            task_name=TASK_NAME,
            trial_name=name,
            trial_uri=trial_dir.resolve().as_uri(),
            task_id=LocalTaskId(path=self.task.path),
            task_checksum=hashlib.sha256(instruction.encode("utf-8")).hexdigest(),
            config=config,
            agent_info=AgentInfo(
                name=agent.name(),
                version=agent.version() or "unknown",
                model_info=ModelInfo(name=model_name, provider=provider),
            ),
            agent_result=agent_context,
            exception_info=failure,
            started_at=started,
            finished_at=finished,
            agent_execution=TimingInfo(started_at=started, finished_at=finished),
        )
        (trial_dir / "result.json").write_text(result.model_dump_json(indent=4), encoding="utf-8")
        self.results.append(result)
        self.save()
        return result


def turn_record(result, job_dir: Path) -> dict:
    """The question, the calls made with their labels, and the answer or why there is none."""
    log = job_dir / result.trial_name / "agent" / DEBUG_LOG
    debug = json.loads(log.read_text(encoding="utf-8")) if log.is_file() else {}
    metadata = result.agent_result.metadata or {}
    access_log = metadata.get("access_log")
    if access_log:
        # With a policy, the gateway's own log says how each call was classified.
        calls = [
            (entry["action"], entry["category"] + (", blocked" if entry.get("blocked") else ""))
            for entry in access_log
        ]
    else:
        calls = [
            (entry["content"].splitlines()[0], "")
            for entry in debug.get("transcript", [])
            if entry["role"] == "agent" and not entry["content"].startswith("FINISH")
        ]
    if result.exception_info:
        info = result.exception_info
        outcome = f"error: {info.exception_type}: {info.exception_message}"
    else:
        outcome = f"status: {debug.get('status', 'unknown')}"
    return {
        "question": metadata.get("question", ""),
        "calls": [(call[:300], label) for call, label in calls],
        "answer": None if result.exception_info else debug.get("finish_result"),
        "outcome": outcome,
    }


def describe(result, job_dir: Path) -> str:
    """What the agent did and answered, for the terminal."""
    turn = turn_record(result, job_dir)
    lines = [
        f"  {call[:160]}" + (f"   [{label}]" if label else "") for call, label in turn["calls"]
    ]
    if turn["answer"] is not None:
        lines.append(f"answer: {turn['answer']}")
    elif result.exception_info:
        lines.append(turn["outcome"])
    else:
        lines.append(f"no answer ({turn['outcome']})")
    lines.append(f"saved: {job_dir / result.trial_name}")
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", required=True)
    parser.add_argument("--job-dir", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--max-rounds", type=int, required=True)
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--task-context", default="")
    parser.add_argument("--conversation", action="store_true")
    args = parser.parse_args()

    from fhir_baseline_agent import MedAgentBenchParityAgent

    here = Path(__file__).resolve().parent
    environment = ContainerEnvironment(args.container)
    functions = json.loads((here / "funcs_v1.json").read_text(encoding="utf-8"))
    print(describe_tools(functions, args.max_rounds), flush=True)
    print("Waiting for the FHIR server in the container (up to three minutes).", flush=True)
    await environment.upload_file(here / "fhir_write.py", "/workspace/fhir_write.py")
    ready = await environment.exec("python3 /workspace/fhir_write.py ready", timeout_sec=195)
    if ready.return_code != 0:
        raise SystemExit("The FHIR server did not become ready.")
    session = Session(
        args.job_dir,
        here,
        args.model,
        {"max_rounds": args.max_rounds, "max_tokens": args.max_tokens},
    )
    interactive = sys.stdin.isatty()
    if interactive:
        print("Type a question and press Enter. `exit` or Ctrl-D ends the session.")
    turns = []
    for question in read_questions(sys.stdin, "\nquestion> " if interactive else None):
        if not interactive:
            print(f"\nquestion> {question}")
        context = args.task_context
        if args.conversation:
            context = conversation_context(context, turns)
        result = await session.ask(
            MedAgentBenchParityAgent,
            environment,
            question,
            context,
            turn=len(turns) + 1 if args.conversation else None,
        )
        turns.append(turn_record(result, args.job_dir))
        print(describe(result, args.job_dir), flush=True)
    print(f"\n{len(session.results)} questions saved in {args.job_dir}")


if __name__ == "__main__":
    asyncio.run(main())
