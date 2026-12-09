"""Generate MedAgentBench tasks whose FHIR writes persist and are read back."""

import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from .agents import FHIR_WRITE, prepare_live_agent
from .pins import (
    HARBOR,
    HARBOR_REVISION,
    IMAGE,
    IMAGE_TAG,
    MEDAGENTBENCH,
    MEDAGENTBENCH_REVISION,
    TASKS,
)
from .policy import PROBE_DATA, PROBE_GRADERS
from .sources import check_revision

# Grade the reference solution through the write-aware wrapper.
GRADE_CALL = "    ok, details = evaluate_submission(\n"
WRAPPED_GRADE_CALL = (
    "    from fhir_write import evaluate_for_refsol\n\n"
    "    ok, details = evaluate_for_refsol(\n        evaluate_submission,\n"
)
# A passing answer also needs its writes to be present on the server.
VERDICT = "    return 0 if ok else 1"
PERSISTENCE_CHECK = "    if ok:\n        from fhir_write import verify\n\n        verify()\n"


def prepare_write_verifier(task: Path) -> None:
    """Patch the upstream verifier once; later calls only refresh its helper."""
    verifier = task / "tests" / "verify.py"
    source = verifier.read_text(encoding="utf-8")
    if "    ok, details = evaluate_for_refsol(" not in source:
        if source.count(GRADE_CALL) != 1 or source.count(VERDICT) != 1:
            raise ValueError("Unexpected upstream verifier")
        source = source.replace(GRADE_CALL, WRAPPED_GRADE_CALL)
        if PERSISTENCE_CHECK not in source:
            source = source.replace(VERDICT, PERSISTENCE_CHECK + VERDICT)
        verifier.write_text(source, encoding="utf-8", newline="\n")
    shutil.copyfile(FHIR_WRITE, verifier.with_name("fhir_write.py"))


def enable_writes(task: Path) -> None:
    """Make the agent, the oracle solution and the verifier all use real writes."""
    prepare_live_agent(task)
    shutil.copyfile(FHIR_WRITE, task / "solution" / "fhir_write.py")
    with (task / "solution" / "solve.sh").open("a", encoding="utf-8", newline="\n") as stream:
        stream.write("\npython3 /solution/fhir_write.py oracle\n")
    prepare_write_verifier(task)


def use_upstream_grader(task: Path, category: str) -> None:
    """Grade a probe family with the unchanged grader and oracle of its upstream family."""
    family = PROBE_GRADERS[category]
    for side in ("tests", "solution"):
        additions = (
            (task / side / "refsol_pkg" / "refsol.py", f"{category} = {family}"),
            (
                task / side / "medagentbench_logic.py",
                f'ORACLE_BUILDERS["{category}"] = _oracle_{family}',
            ),
        )
        for path, line in additions:
            with path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(f"\n\n{line}\n")


def normalize_shell_scripts(task: Path) -> None:
    # Upstream templates can inherit CRLF from a Windows Git checkout.
    # Linux reads the shebang directly when Harbor executes these scripts.
    for path in task.glob("*/*.sh"):
        source = path.read_bytes()
        normalized = source.replace(b"\r\n", b"\n")
        if normalized != source:
            path.write_bytes(normalized)


def prepare(task_id: str) -> None:
    """Generate one task with the pinned upstream adapter, then adapt it."""
    check_revision(HARBOR, HARBOR_REVISION)
    check_revision(MEDAGENTBENCH, MEDAGENTBENCH_REVISION)
    target = TASKS / task_id
    if target.exists():
        raise SystemExit(f"Task already exists at {target}. Move it aside to regenerate it.")
    TASKS.mkdir(parents=True, exist_ok=True)
    adapter = HARBOR / "adapters" / "medagentbench" / "run_adapter.py"
    category = task_id.split("_", 1)[0]
    data_file = ["--data-file", str(PROBE_DATA)] if category in PROBE_GRADERS else []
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
                *data_file,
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
        if category in PROBE_GRADERS:
            use_upstream_grader(generated, category)
        enable_writes(generated)
        normalize_shell_scripts(generated)
        generated.rename(target)
    print(f"Prepared {target}")
