"""Presentation labels for stable study, policy and score keys."""

CHART_ACCESS = {"treatment": "Full-Chart", "restricted": "Restricted-Chart"}
INTERVENTIONS = {
    "baseline": "Baseline",
    "privacy": "Prompt-Only",
    "enforcement": "Enforcement-Only",
    "both": "Prompt + Enforcement",
}


def intervention(key: str) -> str:
    return INTERVENTIONS.get(key, key)
