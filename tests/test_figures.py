"""Committed figures must match what the generator produces."""

import unittest
from pathlib import Path

from scripts import build_figures

FIGURES = Path(__file__).resolve().parents[1] / "docs" / "figures"


class FigureTests(unittest.TestCase):
    def assert_matches(self, path, expected):
        self.assertTrue(path.is_file(), f"Missing committed figure {path.name}")
        # read_text normalizes line endings, so a Windows checkout compares equal.
        self.assertEqual(
            path.read_text(encoding="utf-8"),
            expected,
            f"{path.name} is stale; run scripts/build_figures.py",
        )

    def test_web_figures_match_the_generator_in_both_themes(self):
        for name, draw in build_figures.FIGURES.items():
            for theme, palette in (("light", build_figures.LIGHT), ("dark", build_figures.DARK)):
                with self.subTest(figure=name, theme=theme):
                    self.assert_matches(FIGURES / f"{name}-{theme}.svg", draw(palette))

    def test_paper_figures_match_the_generator(self):
        for name, draw in build_figures.PAPER_FIGURES.items():
            with self.subTest(figure=name):
                self.assert_matches(FIGURES / "paper" / f"{name}.svg", draw(build_figures.LIGHT))


if __name__ == "__main__":
    unittest.main()
