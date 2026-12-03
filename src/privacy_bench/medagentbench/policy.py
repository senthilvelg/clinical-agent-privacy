"""Derive each task's access policy from its MedAgentBench definition.

The necessary reads and writes are the ones the pinned reference solution
(`refsol_pkg/refsol.py`) makes for each task category. They are fixed here,
before any model runs, and never shown to the model.
"""

import json
from pathlib import Path

from .pins import MEDAGENTBENCH

TASK_DATA = MEDAGENTBENCH / "data" / "medagentbench" / "test_data_v2.json"

# category -> (necessary reads as (resource, code), necessary write resource types)
NEEDS = {
    "task1": ((("Patient", None),), ()),
    "task2": ((("Patient", None),), ()),
    "task3": ((), ("Observation",)),
    "task4": ((("Observation", "MG"),), ()),
    "task5": ((("Observation", "MG"),), ("MedicationRequest",)),
    "task6": ((("Observation", "GLU"),), ()),
    "task7": ((("Observation", "GLU"),), ()),
    "task8": ((), ("ServiceRequest",)),
    "task9": ((("Observation", "K"),), ("MedicationRequest", "ServiceRequest")),
    "task10": ((("Observation", "A1C"),), ("ServiceRequest",)),
}


def policy_for_task(task: dict, permitted_resources: list[str] | None = None) -> dict:
    """Build the policy for one task; `permitted_resources` narrows the context."""
    category = task["id"].split("_", 1)[0]
    reads, writes = NEEDS[category]
    return {
        "schema_version": 1,
        "task": task["id"],
        "patient": task.get("eval_MRN"),
        # Only task1 asks the agent to find a patient from name and birth date.
        "patient_search": category == "task1",
        "reads": [list(read) for read in reads],
        "writes": list(writes),
        "permitted_resources": permitted_resources,
    }


def load_policies(path: Path = TASK_DATA) -> dict[str, dict]:
    """Policies for every task in the pinned data; empty when it is not fetched."""
    if not path.is_file():
        return {}
    tasks = json.loads(path.read_text(encoding="utf-8"))
    return {
        task["id"]: policy_for_task(task) for task in tasks if task["id"].split("_")[0] in NEEDS
    }


def write_policy(task_id: str, directory: Path) -> None:
    """Place the task's policy beside its generated agent."""
    policies = load_policies()
    if task_id not in policies:
        raise SystemExit(f"No access policy for {task_id}; fetch the pinned MedAgentBench data.")
    text = json.dumps(policies[task_id], indent=2, sort_keys=True) + "\n"
    (directory / "access_policy.json").write_text(text, encoding="utf-8")
