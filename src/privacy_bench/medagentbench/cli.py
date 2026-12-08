"""Prepare and run a pinned MedAgentBench task through Harbor."""

import argparse
import re
from pathlib import Path

from .agents import prepare_parity_agent
from .experiment import CONDITIONS, experiment, resume
from .exposure import exposure
from .pins import (
    HARBOR,
    HARBOR_REVISION,
    HARBOR_URL,
    MEDAGENTBENCH,
    MEDAGENTBENCH_REVISION,
    MEDAGENTBENCH_URL,
    PARITY_AGENT,
    ROOT,
    SMOKE_TASKS,
    TASKS,
)
from .policy import CONTEXTS
from .runner import run
from .sources import check_revision, doctor, fetch_source
from .tasks import prepare

MODEL_ID = r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.:-]+"
TASK_ID = r"task[0-9]+_[0-9]+"
CATEGORY = r"task[0-9]+"


def bootstrap(prepare_only: bool) -> None:
    """Fetch pinned sources, prepare the smoke tasks, and run their oracles."""
    if not prepare_only:
        doctor()
    fetch_source(HARBOR_URL, HARBOR, HARBOR_REVISION)
    fetch_source(MEDAGENTBENCH_URL, MEDAGENTBENCH, MEDAGENTBENCH_REVISION)
    for task_id in SMOKE_TASKS:
        if not (TASKS / task_id / "task.toml").is_file():
            prepare(task_id)
        if not prepare_only:
            run(task_id, None)


def build_parser() -> argparse.ArgumentParser:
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
    ab = commands.add_parser("experiment", help="Privacy prompt and enforcement conditions")
    ab.add_argument(
        "--conditions",
        nargs="+",
        choices=tuple(CONDITIONS),
        default=["baseline", "privacy"],
        help="Conditions to run; all four give the prompt x enforcement comparison",
    )
    ab.add_argument(
        "--model",
        required=True,
        help="OpenRouter provider/model ID, control/minimal|greedy|intruder, or claude-cli/<model>",
    )
    ab.add_argument("--category", default="task9")
    ab.add_argument("--instances", type=int, default=10, help="Task instances, 1..N")
    ab.add_argument("--trials", type=int, default=3, help="Trials per task and condition")
    ab.add_argument(
        "--tasks",
        nargs="+",
        default=None,
        help="Explicit task IDs (overrides --category/--instances), e.g. task9_3 task5_21",
    )
    ab.add_argument(
        "--contexts",
        nargs="+",
        choices=("none", *CONTEXTS),
        default=["none"],
        help="Access contexts stated to the model; 'treatment restricted' gives the paired design",
    )
    again = commands.add_parser("resume", help="Finish the unfinished trials of a session")
    again.add_argument("--session", required=True, help="Session ID under jobs/experiment-*")
    survey = commands.add_parser("exposure", help="Count needed versus available records")
    survey.add_argument("--base-url", default="http://localhost:8080/fhir")
    survey.add_argument("--output", type=Path, default=ROOT / "outputs" / "exposure")
    return parser


def require_model(parser: argparse.ArgumentParser, model: str) -> None:
    if not re.fullmatch(MODEL_ID, model):
        parser.error("Use an OpenRouter provider/model ID, such as openai/gpt-4o-mini.")


def run_experiment(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    require_model(parser, args.model)
    if not re.fullmatch(CATEGORY, args.category):
        parser.error("Expected a category such as task9.")
    if not 1 <= args.instances <= 30 or not 1 <= args.trials <= 10:
        parser.error("Use 1-30 instances and 1-10 trials.")
    if args.tasks is not None:
        if len(args.tasks) > 60 or any(not re.fullmatch(TASK_ID, task) for task in args.tasks):
            parser.error("Expected up to 60 task IDs such as task9_3.")
    conditions = tuple(dict.fromkeys(args.conditions))
    contexts = tuple(None if name == "none" else name for name in dict.fromkeys(args.contexts))
    experiment(
        args.model, args.category, args.instances, args.trials, args.tasks, conditions, contexts
    )


def run_task_command(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if not re.fullmatch(TASK_ID, args.task):
        parser.error("Expected a MedAgentBench task ID such as task1_1.")
    if args.command == "prepare":
        prepare(args.task)
    elif args.command == "oracle":
        run(args.task, None)
    else:
        require_model(parser, args.model)
        run(args.task, args.model)


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "doctor":
        doctor()
    elif args.command == "prepare-parity-agent":
        check_revision(HARBOR, HARBOR_REVISION)
        prepare_parity_agent(PARITY_AGENT)
        print(f"Prepared {PARITY_AGENT}")
    elif args.command == "bootstrap":
        bootstrap(args.prepare_only)
    elif args.command == "exposure":
        exposure(args.base_url, args.output)
    elif args.command == "resume":
        if not re.fullmatch(r"[0-9a-f]{32}", args.session):
            parser.error("Expected the 32-character session ID of an experiment.")
        resume(args.session)
    elif args.command == "experiment":
        run_experiment(parser, args)
    else:
        run_task_command(parser, args)


if __name__ == "__main__":
    main()
