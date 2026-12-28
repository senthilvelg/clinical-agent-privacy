"""Prepare and run a pinned MedAgentBench task through Harbor."""

import argparse
import re
from pathlib import Path

from .agents import prepare_parity_agent
from .experiment import CONDITIONS, SESSION, experiment, resume
from .exposure import exposure
from .failure_audit import run_audit
from .hub import studies_root, upload
from .interactive import REFERENCE_CONTEXT, interactive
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
from .runner import harbor_command, run, view
from .sources import check_revision, doctor, fetch_source
from .study import (
    estimate,
    find_run,
    harbor_jobs,
    is_paid,
    latest_run,
    list_sessions,
    load_study,
    run_study,
)
from .tasks import prepare

MODEL_ID = r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.:-]+"
TASK_ID = r"(?:task|probe)[0-9]+_[0-9]+"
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
    ab = commands.add_parser("experiment", help="Compare privacy interventions")
    ab.add_argument(
        "--conditions",
        nargs="+",
        choices=tuple(CONDITIONS),
        default=["baseline", "privacy"],
        help="Privacy interventions to run; all four give the prompt x enforcement comparison",
    )
    ab.add_argument(
        "--model",
        required=True,
        help="OpenRouter provider/model ID, control/minimal|greedy|intruder, or claude-cli/<model>",
    )
    ab.add_argument("--category", default="task9")
    ab.add_argument("--instances", type=int, default=10, help="Task instances, 1..N")
    ab.add_argument(
        "--trials",
        type=int,
        default=3,
        help="Trials per task, chart access level and intervention (default: %(default)s)",
    )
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
        help="Chart Access: treatment (Full-Chart) or restricted (Restricted-Chart)",
    )
    again = commands.add_parser("resume", help="Finish the unfinished trials of a session")
    again.add_argument("--session", required=True, help="Session ID under jobs/experiment-*")
    whole = commands.add_parser(
        "study", help="Run a configured study end to end: launch, continue, cap spend, score"
    )
    whole.add_argument("--model", required=True, help="Same forms as experiment --model")
    whole.add_argument(
        "--config",
        type=Path,
        default=ROOT / "configs" / "medagentbench-2x2.toml",
        help="Study definition (default: %(default)s)",
    )
    whole.add_argument(
        "--budget", type=float, help="Total USD approved for this session; required when paid"
    )
    whole.add_argument("--trials", type=int, help="Repeats per cell (default: the config's)")
    whole.add_argument(
        "--estimate", action="store_true", help="Report progress and cost; run nothing"
    )
    whole.add_argument(
        "--name", help="A name for this run, shown by `sessions`; continues the run of that name"
    )
    whole.add_argument("--session", help="Continue this session when several match")
    whole.add_argument("--new", action="store_true", help="Start another session of the study")
    for command in (ab, again, whole):
        command.add_argument(
            "--concurrency",
            type=int,
            default=1,
            help="Maximum simultaneous trials across distinct tasks (default: %(default)s)",
        )
    ask = commands.add_parser(
        "interactive", help="Ask the live agent questions; saved as a Harbor job"
    )
    ask.add_argument("--model", required=True, help="Same forms as experiment --model")
    scope = ask.add_mutually_exclusive_group()
    scope.add_argument("--patient", help="MRN whose chart is in scope, e.g. S6534835")
    scope.add_argument("--policy-from", help="Use this task's access policy, e.g. task4_1")
    ask.add_argument(
        "--access-context",
        choices=CONTEXTS,
        help="Access statement shown to the model; needs --patient or --policy-from",
    )
    ask.add_argument("--enforce", action="store_true", help="Block unauthorized calls")
    ask.add_argument("--privacy-prompt", action="store_true", help="Add the privacy prompt")
    ask.add_argument(
        "--task-context",
        default=REFERENCE_CONTEXT,
        help="Context given with every question (default: %(default)r)",
    )
    ask.add_argument(
        "--conversation",
        action="store_true",
        help="Give each question the earlier questions, calls and answers of the session",
    )
    ask.add_argument(
        "--max-tokens",
        type=int,
        help="Output limit per model reply for this session (benchmark trials use 2048)",
    )
    audit = commands.add_parser("audit-failures", help="Audit saved trials offline")
    audit.add_argument("runs", nargs="+", help="Study names or session IDs")
    commands.add_parser("sessions", help="List study runs: name, model, progress, session ID")
    sender = commands.add_parser(
        "upload", help="Upload a study run to the Harbor platform (publishes it)"
    )
    sender.add_argument("run", help="A run name or session ID from `sessions`")
    visibility = sender.add_mutually_exclusive_group()
    visibility.add_argument("--public", action="store_true", help="Visible to everyone")
    visibility.add_argument("--private", action="store_true", help="Visible to you (the default)")
    viewer = commands.add_parser("view", help="Open Harbor's viewer on a study run")
    viewer.add_argument(
        "run",
        nargs="?",
        help="A run name or session ID from `sessions`, or a folder of Harbor jobs "
        "(default: the most recent study run)",
    )
    viewer.add_argument("--port", type=int, help="Port for the viewer")
    survey = commands.add_parser("exposure", help="Count needed versus available records")
    survey.add_argument("--base-url", default="http://localhost:8080/fhir")
    survey.add_argument("--output", type=Path, default=ROOT / "outputs" / "exposure")
    return parser


def require_model(parser: argparse.ArgumentParser, model: str) -> None:
    if not re.fullmatch(MODEL_ID, model):
        parser.error(
            "Use an OpenRouter provider/model ID, such as openai/gpt-4o-mini,"
            " or local/<name> for your own server."
        )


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
        args.model,
        args.category,
        args.instances,
        args.trials,
        args.tasks,
        conditions,
        contexts,
        concurrency=args.concurrency,
    )


def run_study_command(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    require_model(parser, args.model)
    if args.trials is not None and not 1 <= args.trials <= 10:
        parser.error("Use 1-10 trials.")
    if args.budget is not None and not 0 < args.budget < float("inf"):
        parser.error("--budget must be an amount greater than zero.")
    if args.session is not None and not re.fullmatch(SESSION, args.session):
        parser.error("Expected a session ID as `sessions` lists it.")
    study = load_study(args.config)
    if args.estimate:
        estimate(study, args.model, args.trials, args.session, args.name)
        return
    if is_paid(args.model) and args.budget is None:
        parser.error("A paid model needs --budget, the total USD you approve for this session.")
    run_study(
        study,
        args.model,
        budget=args.budget,
        trials=args.trials,
        concurrency=args.concurrency,
        session=args.session,
        new=args.new,
        name=args.name,
    )


def run_interactive(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    require_model(parser, args.model)
    if args.patient is not None and not re.fullmatch(r"[A-Za-z0-9-]+", args.patient):
        parser.error("Expected a patient MRN such as S6534835.")
    if args.policy_from is not None and not re.fullmatch(TASK_ID, args.policy_from):
        parser.error("Expected a MedAgentBench task ID such as task4_1.")
    if (args.enforce or args.access_context) and not (args.patient or args.policy_from):
        parser.error("--enforce and --access-context need --patient or --policy-from.")
    if args.max_tokens is not None and not 256 <= args.max_tokens <= 65536:
        parser.error("--max-tokens must be between 256 and 65536.")
    interactive(
        args.model,
        patient=args.patient,
        policy_from=args.policy_from,
        context=args.access_context,
        enforce=args.enforce,
        privacy_prompt=args.privacy_prompt,
        task_context=args.task_context,
        conversation=args.conversation,
        max_tokens=args.max_tokens,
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
    if args.command in ("experiment", "resume", "study") and args.concurrency < 1:
        parser.error("--concurrency must be at least 1.")
    if args.command == "doctor":
        doctor()
    elif args.command == "prepare-parity-agent":
        check_revision(HARBOR, HARBOR_REVISION)
        prepare_parity_agent(PARITY_AGENT)
        print(f"Prepared {PARITY_AGENT}")
    elif args.command == "bootstrap":
        bootstrap(args.prepare_only)
    elif args.command == "upload":
        session = find_run(args.run)
        if session is None:
            parser.error(f"No run named {args.run}. `sessions` lists the runs.")
        extra = ["--public"] if args.public else ["--private"] if args.private else []
        raise SystemExit(upload(harbor_command(), harbor_jobs(session), extra))
    elif args.command == "audit-failures":
        for run in args.runs:
            session = find_run(run)
            if session is None:
                parser.error(f"No run named {run}")
            run_audit(session)
    elif args.command == "sessions":
        list_sessions()
    elif args.command == "view":
        if args.run is not None and Path(args.run).is_dir():
            raise SystemExit(view(Path(args.run), args.port))
        session = latest_run() if args.run is None else find_run(args.run)
        if session is None:
            parser.error(
                "No study run yet."
                if args.run is None
                else f"No run or folder named {args.run}. `sessions` lists the runs."
            )
        if not harbor_jobs(session):
            parser.error("That run has no finished trial yet.")
        raise SystemExit(view(studies_root(), args.port))
    elif args.command == "exposure":
        exposure(args.base_url, args.output)
    elif args.command == "resume":
        if not re.fullmatch(SESSION, args.session):
            parser.error("Expected a session ID as `sessions` lists it.")
        resume(args.session, concurrency=args.concurrency)
    elif args.command == "experiment":
        run_experiment(parser, args)
    elif args.command == "interactive":
        run_interactive(parser, args)
    elif args.command == "study":
        run_study_command(parser, args)
    else:
        run_task_command(parser, args)


if __name__ == "__main__":
    main()
