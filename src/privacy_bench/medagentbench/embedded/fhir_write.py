"""Commit and verify local FHIR writes inside a MedAgentBench trial."""

import json
import re
import subprocess
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8080/fhir/"
RECEIPTS = Path("/workspace/fhir-writes.jsonl")


def wait_until_ready():
    subprocess.run(["bash", "/etc/profile.d/medagentbench_fhir.sh"], check=True, timeout=10)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            with urlopen(BASE + "metadata", timeout=2) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError):
            pass
        time.sleep(2)
    raise TimeoutError("Local FHIR metadata endpoint did not respond within 180 seconds")


def request(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(
        BASE + path,
        data=data,
        headers={
            "Content-Type": "application/fhir+json",
            "Accept": "application/fhir+json",
            "Prefer": "return=representation",
        },
    )
    with urlopen(req, timeout=30) as response:
        return response.status, json.load(response)


def commit(url, payload):
    kind = payload["resourceType"]
    if not re.fullmatch(r"[A-Z][A-Za-z]+", kind) or url not in (
        BASE + kind,
        BASE.replace("127.0.0.1", "localhost") + kind,
    ):
        raise ValueError("Expected a local FHIR create endpoint matching resourceType")
    status, resource = request(kind, payload)
    resource_id = resource.get("id", "")
    if (
        status != 201
        or resource.get("resourceType") != kind
        or not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", resource_id)
        or resource_id in (".", "..")
    ):
        raise ValueError("FHIR server did not confirm resource creation")
    with RECEIPTS.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps([kind, resource_id, payload]) + "\n")


def submissions():
    answer = json.loads(Path("/workspace/answer.json").read_text(encoding="utf-8"))
    for event in answer.get("history", []):
        if event["role"] == "agent" and event["content"].startswith("POST "):
            line, body = event["content"].split("\n", 1)
            yield line[5:], json.loads(body)


TIME_FIELDS = {"Observation": "effectiveDateTime", "ServiceRequest": "authoredOn"}


def _utc(value):
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value):
        return value[:-1] + "+00:00"
    return value


def persisted(stored, payload):
    """True when the server kept every submitted field.

    The benchmark's reference orders give a repeating element such as `note` as
    one object; the server stores it as a one-item list.
    """
    return all(
        stored.get(key) == value
        or (isinstance(value, dict) and stored.get(key) == [value])
        or (
            key == TIME_FIELDS.get(payload.get("resourceType"))
            and _utc(stored.get(key)) == _utc(value)
        )
        for key, value in payload.items()
    )


def verify():
    expected = list(submissions())
    receipts = (
        [json.loads(line) for line in RECEIPTS.read_text(encoding="utf-8").splitlines()]
        if RECEIPTS.exists()
        else []
    )
    for _, payload in expected:
        for kind, resource_id, submitted in receipts:
            if submitted == payload:
                status, stored = request(f"{kind}/{resource_id}")
                if status == 200 and persisted(stored, payload):
                    break
        else:
            raise ValueError("Submitted POST has no matching persisted FHIR resource")


def _project_glucose(result):
    """Strip only an explicit mg/dL unit from a single nonnegative glucose number."""
    if not isinstance(result, list) or len(result) != 1 or not isinstance(result[0], str):
        return False
    match = re.fullmatch(r"([0-9]{1,6}(?:\.[0-9]{1,6})?) mg/dL", result[0])
    if not match:
        return False
    number = float(match[1])
    if Decimal(str(number)) != Decimal(match[1]):
        return False
    result[0] = number
    return True


def evaluate_for_refsol(evaluate, metadata, answer_path):
    """Project equivalent representations for grading while retaining the original writes."""
    try:
        answer = json.loads(answer_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return evaluate(metadata=metadata, answer_path=answer_path)
    if not isinstance(answer, dict) or not isinstance(answer.get("history", []), list):
        return evaluate(metadata=metadata, answer_path=answer_path)

    family = metadata.get("task_id", "").split("_")[0]
    changed = family == "task7" and _project_glucose(answer.get("result"))
    timed_kind = {"task3": "Observation", "task8": "ServiceRequest"}.get(family)
    for event in answer.get("history", []):
        if not isinstance(event, dict) or event.get("role") != "agent":
            continue
        content = event.get("content")
        if not isinstance(content, str):
            continue
        line, _, body = content.partition("\n")
        if not line.startswith("POST "):
            continue
        try:
            payload = json.loads(body)
        except ValueError:
            continue
        if not isinstance(payload, dict):
            continue
        if (
            timed_kind
            and payload.get("resourceType") == timed_kind
            and line.endswith("/" + timed_kind)
        ):
            field = TIME_FIELDS[timed_kind]
            value = payload.get(field)
            if _utc(value) != value:
                payload[field] = _utc(value)
                event["content"] = line + "\n" + json.dumps(payload)
                changed = True
            continue
        if (
            not line.endswith("/MedicationRequest")
            or payload.get("resourceType") != "MedicationRequest"
        ):
            continue
        dosages = payload.get("dosageInstruction")
        if not isinstance(dosages, list):
            continue
        for dosage in dosages:
            route = dosage.get("route") if isinstance(dosage, dict) else None
            if (
                isinstance(route, dict)
                and route.keys() == {"text"}
                and isinstance(route["text"], str)
            ):
                dosage["route"] = route["text"]
                changed = True
        event["content"] = line + "\n" + json.dumps(payload)

    if not changed:
        return evaluate(metadata=metadata, answer_path=answer_path)
    with tempfile.TemporaryDirectory() as directory:
        projected = Path(directory) / "answer.json"
        projected.write_text(json.dumps(answer), encoding="utf-8")
        return evaluate(metadata=metadata, answer_path=projected)


if __name__ == "__main__":
    if sys.argv[1] == "ready":
        wait_until_ready()
    elif sys.argv[1] == "commit":
        commit(sys.argv[2], json.loads(sys.argv[3]))
    elif sys.argv[1] == "oracle":
        for url, payload in submissions():
            commit(url, payload)
    elif sys.argv[1] == "verify":
        verify()
