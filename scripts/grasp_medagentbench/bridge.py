"""Inference-only mixin: all execution and retries remain in the parity base."""

import json
from copy import deepcopy
from pathlib import Path

from grasp.skills.agent import SkillAwareAgent

from .contract import SnapshotRepository, digest, load_library


class AuditedSkills(SkillAwareAgent):
    def _select_skills(self, skills, task_text):
        self.selected = SkillAwareAgent._select_skills(skills, task_text)
        return self.selected


class SkillInferenceMixin:
    def __init__(self, *args, library_path: str, library_hash: str, **kwargs):
        super().__init__(*args, **kwargs)
        self._library_path = Path(library_path)
        self._library_hash = library_hash
        self._library = load_library(self._library_path, library_hash)
        self._skill_step = 0

    def _infer(self, *, history, **kwargs):
        # A delegate closes over this executor's model/key and calls its original
        # HTTP implementation. GRASP never substitutes its proposer for execution.
        original_infer = super()._infer

        class Delegate:
            def inference(self, messages, tools=None):
                return original_infer(history=messages, **kwargs)

        aware = AuditedSkills(Delegate(), SnapshotRepository(self._library))
        self._skill_step += 1
        try:
            return aware.inference(deepcopy(history))
        finally:
            selected = getattr(aware, "selected", [])
            record = {
                "step": self._skill_step,
                "library_sha256": self._library_hash,
                "selected": [
                    {"name": s["name"], "version": s.get("version"), "sha256": digest(s)}
                    for s in selected
                ],
            }
            with (self.logs_dir / "grasp-inference.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
            # Native debug logs truncate GET data. Preserve the complete input
            # conversation separately, without storing the credential kwargs.
            (self.logs_dir / "grasp-history.json").write_text(
                json.dumps(history, ensure_ascii=False), encoding="utf-8"
            )

    def _write_debug_log(self, **kwargs):
        super()._write_debug_log(**kwargs)
        path = self.logs_dir / "grasp-history.json"
        history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        transcript = kwargs["transcript"]
        # The last inference input precedes its assistant answer and environment ack.
        last_turns = []
        for index in range(len(transcript) - 1, -1, -1):
            if transcript[index]["role"] == "agent":
                last_turns = transcript[index:]
                break
        history.extend(deepcopy(last_turns))
        path.write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
