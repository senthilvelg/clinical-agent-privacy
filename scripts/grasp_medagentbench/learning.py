"""Small artifact/budget adaptations to the pinned upstream learning loop."""

import shutil
from pathlib import Path
from uuid import uuid4

from grasp.cycle import SkillCycleRunner
from grasp.skills.repository import SkillRepository
from grasp.skills.updater import SkillUpdater

from .contract import MAX_SKILLS, artifact_path, library_document


class BoundedUpdater(SkillUpdater):
    def validate(self, proposals, skill_repo):
        valid = super().validate(proposals, skill_repo)
        bounded = []
        for proposal in valid:
            skills = {s["name"]: s for s in skill_repo.load_all()}
            if proposal["action"] == "REMOVE":
                skills.pop(proposal["name"], None)
            else:
                skills[proposal["name"]] = {
                    key: proposal[key] for key in ("name", "description", "content", "tags")
                }
            try:
                library_document(list(skills.values()))
            except ValueError:
                # This is a budget rejection before evaluation or execution.
                print("[BoundedUpdater] rejected proposal outside library budget")
                continue
            bounded.append(proposal)
        return bounded


class ArtifactRepository(SkillRepository):
    def __init__(self, base_dir, learned_dir, candidate_root):
        super().__init__(base_dir, learned_dir)
        self.candidate_root = artifact_path(candidate_root)

    def fork(self):
        directory = self.candidate_root / uuid4().hex
        shutil.copytree(self.learned_dir, directory / "learned")
        return ArtifactRepository(self.base_dir, directory / "learned", self.candidate_root)

    def cleanup(self):
        # Retain candidates for attribution/replay instead of deleting temp dirs.
        pass

    def load_all(self):
        skills = super().load_all()
        library_document(skills)
        return skills


class HarborSkillCycle(SkillCycleRunner):
    def __init__(self, config, run_dir: Path, task):
        super().__init__(config, run_dir, task)
        self.skill_repo = ArtifactRepository(
            self.skill_repo.base_dir, self.skill_repo.learned_dir, run_dir / "candidates"
        )
        self.skill_aware_agent.skill_repo = self.skill_repo
        self._best_val_score = -1.0
        self.max_learned_skills = min(self.max_learned_skills, MAX_SKILLS)
        self.updater = BoundedUpdater(
            self.updater.agent,
            max_proposals=self.max_proposals,
            max_learned_skills=self.max_learned_skills,
            task_family=getattr(task, "updater_task_family", None),
            task_guidance=getattr(task, "updater_guidance", None),
        )

    def _evaluate_val(self, epoch, epoch_dir, dev_score=None):
        score = super()._evaluate_val(epoch, epoch_dir, dev_score)
        # Upstream does not checkpoint its baseline and initializes the best
        # score at zero. Retain a real baseline/zero-score checkpoint as well.
        self._maybe_update_best_checkpoint(score, epoch)
        return score
