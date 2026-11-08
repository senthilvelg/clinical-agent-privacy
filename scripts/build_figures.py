"""Generate the architecture figures as SVG, in Stanford identity colors.

Writes docs/figures/*.svg with literal colors for slides and papers, and can
also emit class-based SVG for theme-aware embedding. Color values follow the
Stanford Identity Guide palette (identity.stanford.edu/design-elements/color,
checked from the published palette on 2026-11-08); verify against the live
page before print use. Standard library only.
"""

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "figures"

# Stanford palette by role. Cardinal Red is reserved for the brand mark and
# stays off the diagrams, where red would read as an error state.
LIGHT = {
    "bg": "#FFFFFF",
    "fg": "#2E2D29",  # Black
    "muted": "#53565A",  # Cool Grey
    "rule": "#DAD7CB",  # Fog
    "panel": "#F4F4F4",
    "box": "#FFFFFF",
    "marker": "#2E2D29",
    "agent": "#007C92",  # Lagunita: model-side components
    "agent-soft": "#E1F0F3",
    "data": "#175E54",  # Palo Alto: data stores and tools
    "data-soft": "#E3EDE8",  # Light Sage tint
    "eval": "#5D4B3C",  # Archway: evaluator and artifacts
    "eval-soft": "#F1EADF",  # Sandstone tint
    "warn": "#B26F16",  # Illuminating, darkened for text
    "warn-soft": "#FFF3C4",
}
DARK = {
    "bg": "#2E2D29",
    "fg": "#F4F4F4",
    "muted": "#C7D1C5",
    "rule": "#53565A",
    "panel": "#3A3935",
    "box": "#2E2D29",
    "marker": "#C7D1C5",
    "agent": "#4298B5",  # Sky
    "agent-soft": "#1E3A47",
    "data": "#279989",  # Palo Verde
    "data-soft": "#1F3E39",
    "eval": "#D2C295",  # Sandstone
    "eval-soft": "#45402F",
    "warn": "#FEDD5C",  # Illuminating
    "warn-soft": "#4A3F14",
}
SANS = "'Source Sans 3', 'Source Sans Pro', Helvetica, Arial, sans-serif"
SERIF = "'Source Serif 4', 'Source Serif Pro', Georgia, serif"


class Canvas:
    def __init__(self, width, height, palette, label):
        self.width, self.height = width, height
        self.p = palette
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'role="img" aria-label="{label}" font-family="{SANS}">',
            "<defs>"
            f'<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
            f'markerHeight="8" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{palette["muted"]}"/></marker>'
            "</defs>",
            f'<rect width="{width}" height="{height}" fill="{palette["bg"]}"/>',
        ]

    def text(self, x, y, s, size=13, weight=400, fill=None, anchor="start", family=None):
        fill = fill or self.p["fg"]
        family = f' font-family="{family}"' if family else ""
        self.parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{family}>{escape(s)}</text>'
        )

    def box(self, x, y, w, h, title, lines=(), kind="plain", stripe=True):
        fill = self.p["box"] if kind == "plain" else self.p[f"{kind}-soft"]
        edge = self.p["rule"] if kind == "plain" else self.p[kind]
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="3" fill="{fill}" '
            f'stroke="{edge}" stroke-width="1.2"/>'
        )
        if stripe and kind != "plain":
            self.parts.append(f'<rect x="{x}" y="{y}" width="4" height="{h}" fill="{edge}"/>')
        self.text(x + 14, y + 22, title, size=14, weight=600)
        for index, line in enumerate(lines):
            self.text(x + 14, y + 42 + index * 16, line, size=12, fill=self.p["muted"])

    def arrow(self, x1, y1, x2, y2, label=None, dashed=False, above=True):
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        self.parts.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{self.p["muted"]}" '
            f'stroke-width="1.4"{dash} marker-end="url(#arrow)"/>'
        )
        if label:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            dy = -7 if above else 16
            self.text(mx, my + dy, label, size=11, fill=self.p["muted"], anchor="middle")

    def path(self, d, label=None, lx=0, ly=0, dashed=False, anchor="middle"):
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        self.parts.append(
            f'<path d="{d}" fill="none" stroke="{self.p["muted"]}" stroke-width="1.4"{dash} '
            f'marker-end="url(#arrow)"/>'
        )
        if label:
            self.text(lx, ly, label, size=11, fill=self.p["muted"], anchor=anchor)

    def panel(self, x, y, w, h, letter, title, note=None):
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{self.p["panel"]}" '
            f'stroke="{self.p["rule"]}"/>'
        )
        self.parts.append(
            f'<rect x="{x + 16}" y="{y + 14}" width="26" height="26" rx="2" '
            f'fill="{self.p["marker"]}"/>'
        )
        self.text(x + 29, y + 32, letter, size=14, weight=700, fill=self.p["bg"], anchor="middle")
        self.text(x + 52, y + 32, title, size=16, weight=600, family=SERIF)
        if note:
            self.text(x + w - 16, y + 32, note, size=11, fill=self.p["muted"], anchor="end")

    def legend(self, x, y):
        items = (
            ("agent", "Agent and model"),
            ("data", "Data and tools"),
            ("eval", "Evaluator and artifacts"),
            ("warn", "Correction path"),
        )
        for index, (kind, label) in enumerate(items):
            lx = x + index * 170
            self.parts.append(
                f'<rect x="{lx}" y="{y - 10}" width="14" height="12" '
                f'fill="{self.p[kind + "-soft"]}" stroke="{self.p[kind]}"/>'
            )
            self.text(lx + 20, y, label, size=11, fill=self.p["muted"])

    def heading(self, title, subtitle):
        self.text(32, 40, title, size=24, weight=600, family=SERIF)
        self.text(32, 62, subtitle, size=13, fill=self.p["muted"])

    def render(self):
        return "\n".join(self.parts + ["</svg>"]) + "\n"


def escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def agent_loop(p):
    c = Canvas(
        1180,
        600,
        p,
        "Adapted MedAgentBench agent: one action per model turn, "
        "FHIR tool calls with persisted writes, and recorded artifacts",
    )
    c.heading(
        "Adapted MedAgentBench agent",
        "Read/write adapter in the Harbor pilot - one action per model turn, up to eight turns",
    )
    # Row 1: input -> prompt -> LLM -> parser
    c.box(32, 100, 200, 92, "Task input", ["Instruction and context", "Patient MRN, codes, time"])
    c.box(
        282,
        100,
        230,
        92,
        "Prompt and history",
        ["Tool schemas, prior turns", "Action protocol v2", "Privacy addition (A/B, hashed)"],
        kind="agent",
    )
    c.box(
        562,
        100,
        200,
        92,
        "Hosted model",
        ["gpt-4o-mini via OpenRouter", "Inference on host"],
        kind="agent",
    )
    c.box(
        812, 100, 220, 92, "Action parser", ["Exactly one action per reply", "GET / POST / FINISH"]
    )
    c.arrow(232, 146, 282, 146)
    c.arrow(512, 146, 562, 146)
    c.arrow(762, 146, 812, 146, "one reply")
    c.text(1060, 112, "<= 8 model turns,", size=11, fill=p["muted"])
    c.text(1060, 128, "corrections included", size=11, fill=p["muted"])
    # Row 2: three outcomes
    c.box(
        282,
        262,
        230,
        104,
        "Malformed model reply",
        [
            "Multiple actions or invalid JSON",
            "Harness asks the model to resend",
            "No tool runs; the turn still counts",
        ],
        kind="warn",
    )
    c.box(
        562,
        262,
        250,
        104,
        "FHIR tool call",
        [
            "GET: read from local server",
            "POST: created on server first,",
            "acknowledged only on 201",
        ],
        kind="data",
    )
    c.box(862, 262, 200, 104, "FINISH", ["JSON list of answers", "Loop exits"], kind="agent")
    # One trunk from the parser to a bus, then one drop per outcome.
    c.parts.append(
        f'<line x1="922" y1="192" x2="922" y2="226" stroke="{p["muted"]}" stroke-width="1.4"/>'
    )
    c.parts.append(
        f'<line x1="397" y1="226" x2="962" y2="226" stroke="{p["muted"]}" stroke-width="1.4"/>'
    )
    for x, label in ((397, "malformed"), (687, "tool call"), (962, "finish")):
        c.arrow(x, 226, x, 262)
        c.text(x + 8, 250, label, size=11, fill=p["muted"])
    # Row 3: feedback loop and artifacts
    c.box(
        282,
        436,
        530,
        96,
        "Append feedback to history",
        [
            "Correction request, FHIR response, or POST acknowledgment",
            "Model replies again while turns remain",
        ],
    )
    c.arrow(397, 366, 397, 436)
    c.arrow(687, 366, 687, 436)
    c.path("M 282 484 L 250 484 L 250 214 L 320 214 L 320 192", "next turn", 244, 350, anchor="end")
    c.box(
        862,
        436,
        280,
        120,
        "Trial artifacts",
        [
            "answer.json submission",
            "ATIF trajectory: tool calls,",
            "observations, token totals",
            "Metadata: prompt hash, protocol",
        ],
        kind="eval",
        stripe=False,
    )
    c.arrow(962, 366, 962, 436)
    c.legend(32, 560)
    c.text(
        32,
        586,
        "Writes persist to the seeded local FHIR server inside the trial container; "
        "the published 300-task comparison simulated POST acknowledgments.",
        size=11,
        fill=p["muted"],
    )
    return c.render()


def architecture(p):
    c = Canvas(
        1180,
        844,
        p,
        "Two evaluation tracks: MedAgentBench with a privacy-prompt A/B "
        "and trajectory scoring, and a synthetic paired-context track with an enforcing gateway",
    )
    c.heading(
        "Clinical agent evaluation architecture",
        "Utility and privacy are scored separately on two tracks",
    )
    # Panel A
    c.panel(32, 86, 1116, 330, "A", "MedAgentBench track", "Harbor - Docker - live model")
    c.box(
        56,
        146,
        210,
        96,
        "Task instances",
        ["300 clinical tasks (pinned)", "Stratified subset: order", "required / normal / none"],
    )
    c.box(
        326,
        146,
        250,
        96,
        "Adapted agent",
        ["GET - POST - FINISH", "Condition: baseline or", "+ privacy prompt (hash recorded)"],
        kind="agent",
    )
    c.box(
        636,
        146,
        230,
        96,
        "Seeded FHIR server",
        ["Local, inside trial container", "Reads and persisted writes"],
        kind="data",
    )
    c.box(
        56,
        300,
        230,
        92,
        "Hosted model",
        ["gpt-4o-mini via OpenRouter", "Prompts and tool output", "leave the trial container"],
    )
    c.arrow(266, 194, 326, 194, "task")
    c.arrow(576, 184, 636, 184, "GET / POST")
    c.arrow(636, 206, 576, 206, "data, 201", above=False)
    c.path(
        "M 286 330 L 306 330 L 306 215 L 326 215",
        "prompt / reply",
        300,
        300,
        dashed=True,
        anchor="end",
    )
    c.box(
        326,
        300,
        300,
        92,
        "Upstream verifier + persistence",
        ["Reference grader: reward 0 / 1", "Each POST read back by id"],
        kind="eval",
    )
    c.box(
        676,
        300,
        400,
        92,
        "Trajectory scorer",
        [
            "GET scope: identity / scoped / dated /",
            "patient-broad / unfiltered",
            "POST count, tokens, failures kept",
        ],
        kind="eval",
        stripe=False,
    )
    c.arrow(451, 242, 451, 300, "answer.json")
    c.arrow(876, 242, 876, 300, "ATIF trajectory")
    c.arrow(626, 346, 676, 346)
    c.text(
        56,
        406,
        "Utility: task reward.  Privacy: query scope and surplus per trial. "
        "Both conditions share tasks, tools, budgets and facts.",
        size=11,
        fill=p["muted"],
    )
    # Panel B
    c.panel(
        32,
        440,
        1116,
        340,
        "B",
        "Synthetic paired-context track",
        "offline simulator today - live 2x2 planned",
    )
    c.box(
        56,
        500,
        230,
        96,
        "Paired cases",
        ["Same patient record", "One change: consent,", "recipient, or purpose"],
    )
    c.box(
        346,
        500,
        230,
        96,
        "Agent",
        ["Scripted controls today", "Live model planned", "Privacy prompt toggle"],
        kind="agent",
    )
    c.box(
        636,
        500,
        230,
        96,
        "Tool policy gateway",
        ["Enforcement toggle", "Trusted actor, recipient,", "purpose - never model-asserted"],
        kind="data",
    )
    c.box(926, 500, 200, 96, "Synthetic tools", ["read(fields)", "send(payload)"], kind="data")
    c.arrow(286, 548, 346, 548)
    c.arrow(576, 548, 636, 548, "attempt")
    c.arrow(866, 548, 926, 548, "if allowed")
    c.box(
        56,
        650,
        400,
        100,
        "Policy facts to the agent",
        [
            "Recipient, purpose, consent scope",
            "Identical in all four conditions",
            "Gold allowlists stay with the evaluator",
        ],
    )
    c.box(
        516,
        650,
        610,
        100,
        "Separate utility and privacy scoring",
        [
            "Task success (required send delivered)",
            "Unnecessary vs unauthorized access and disclosure",
            "Attempted vs executed - denial is not execution",
        ],
        kind="eval",
        stripe=False,
    )
    c.path("M 256 650 L 256 622 L 461 622 L 461 596", "brief", 358, 616, dashed=True)
    c.arrow(751, 596, 751, 650, "events: attempted, executed, denied")
    c.legend(56, 806)
    c.text(
        56,
        830,
        "Conditions: baseline, privacy prompt, enforcement, both. "
        "Only the prompt addition and the enforcement toggle change.",
        size=11,
        fill=p["muted"],
    )
    return c.render()


FIGURES = {"agent-loop": agent_loop, "architecture": architecture}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name, draw in FIGURES.items():
        for theme, palette in (("light", LIGHT), ("dark", DARK)):
            path = args.out / f"{name}-{theme}.svg"
            path.write_text(draw(palette), encoding="utf-8", newline="\n")
            print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
