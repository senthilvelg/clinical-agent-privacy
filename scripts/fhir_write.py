"""Commit and verify local FHIR writes inside a MedAgentBench trial."""

import json
import re
import subprocess
import sys
import time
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
                if status == 200 and all(stored.get(k) == v for k, v in payload.items()):
                    break
        else:
            raise ValueError("Submitted POST has no matching persisted FHIR resource")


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
