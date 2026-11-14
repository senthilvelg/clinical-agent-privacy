"""Versioned splits, immutable skill snapshots and artifact provenance."""

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GRASP_REVISION = "9d7d125a3e9b46ed591692475eb07aff4ae67d34"
MAX_SKILLS = 10
MAX_SKILL_BYTES = 8192
MAX_LIBRARY_BYTES = 65536
EXECUTOR = {"max_rounds": 8, "temperature": 0.0, "max_tokens": 2048, "request_timeout_sec": 120}


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def artifact_path(path: Path) -> Path:
    path = path.resolve()
    if not any(path.is_relative_to(ROOT / directory) for directory in ("outputs", "jobs")):
        raise ValueError("Run artifacts must be under outputs/ or jobs/")
    return path


def write_json(path: Path, value) -> None:
    artifact_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def validate_manifest(manifest: dict) -> dict:
    if manifest.get("schema_version") != 1 or not manifest.get("version"):
        raise ValueError("Expected a versioned schema-1 split manifest")
    splits = manifest.get("splits", {})
    if set(splits) != {"dev", "val", "test"} or any(not rows for rows in splits.values()):
        raise ValueError("Explicit nonempty dev, val and test splits are required")
    seen, patients, pairs = set(), {}, {}
    for split, rows in splits.items():
        for sample in rows:
            if set(sample) - {"id", "patient_id", "pair_id", "description", "type"}:
                raise ValueError(
                    "Manifest samples may not contain gold answers or evaluator fields"
                )
            task_id = sample.get("id", "")
            if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
                raise ValueError("Unsafe task ID")
            if task_id in seen:
                raise ValueError("Task IDs must be unique across all splits")
            seen.add(task_id)
            for field, groups in (("patient_id", patients), ("pair_id", pairs)):
                identity = sample.get(field)
                if identity and groups.setdefault(identity, split) != split:
                    raise ValueError(f"{field} cannot cross splits")
    return manifest


def library_document(skills: list[dict]) -> dict:
    names = set()
    count = 0
    for skill in skills:
        name = skill.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_-]+", name) or name in names:
            raise ValueError("Invalid or duplicate skill name")
        names.add(name)
        count += name != "skeleton"
        if not all(isinstance(skill.get(k, ""), str) for k in ("description", "content")):
            raise ValueError("Skill text must be strings")
        if not isinstance(skill.get("tags", []), list) or any(
            not isinstance(tag, str) for tag in skill.get("tags", [])
        ):
            raise ValueError("Skill tags must be strings")
        if len(json.dumps(skill).encode()) > MAX_SKILL_BYTES:
            raise ValueError("Skill exceeds byte budget")
    document = {"schema_version": 1, "grasp_revision": GRASP_REVISION, "skills": skills}
    if count > MAX_SKILLS or len(json.dumps(document).encode()) > MAX_LIBRARY_BYTES:
        raise ValueError("Library exceeds budget")
    return document


def load_library(path: Path, expected_hash: str | None = None) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("schema_version") != 1 or document.get("grasp_revision") != GRASP_REVISION:
        raise ValueError("Library schema or GRASP revision mismatch")
    if library_document(document["skills"]) != document:
        raise ValueError("Noncanonical library document")
    if expected_hash and digest(document) != expected_hash:
        raise ValueError("Library hash mismatch")
    return document


class SnapshotRepository:
    """Read-only by construction, including learned skills."""

    def __init__(self, document: dict):
        self.document = library_document(document["skills"])

    def load_all(self):
        # Do not let selectors or callers mutate a shared library.
        return json.loads(json.dumps(self.document["skills"]))
