import shutil

import pytest

from src import readability_check as rc
from src.gemini_writer import validate_article

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

HARD = ("The implementation of the revised documentation standards, which was approved by the committee following "
        "an extended period of consultation with stakeholders across every department, is expected to result in a "
        "measurable improvement in the overall comprehensibility of technical material published on the intranet. ")
EASY = ("Open the tool in your browser. Paste your text into the box and press the button. "
        "The score shows up right away, so you can see how easy your words are to read. ")


def on(settings):
    settings["articles"]["readability"]["enabled"] = True
    return settings


def test_plain_text_drops_code_tables_headings():
    md = "## Steps\n\nRead [the guide](https://x.y) now.\n\n```\ncode here\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- item one\n![img](u.png)\n*Figure 1: Tool.*"
    t = rc.plain_text(md)
    assert "Steps" not in t and "code here" not in t and "|" not in t and "Figure" not in t
    assert "Read the guide now." in t and "item one" in t


@needs_node
def test_site_script_scores_like_the_tool(settings):
    hard = rc.score(HARD * 5, on(settings))
    easy = rc.score(EASY * 5, settings)
    assert hard["ok"] and hard["ease"] < 30 and hard["long"]
    assert easy["ease"] >= 60 and not rc.problems(easy, settings)
    probs = rc.problems(hard, settings)
    assert any("Flesch Reading Ease" in p for p in probs) and any("past 25 words" in p for p in probs)
    assert "Sentences to split" in rc.feedback(hard, settings)


@needs_node
def test_chopped_text_is_not_good(settings):
    res = rc.score("Open it. Paste text. Press go. See score. Done now. " * 20, on(settings))
    assert any("chopped" in p for p in rc.problems(res, settings))


@needs_node
def test_hard_draft_goes_back_to_gemini(settings):
    hard, _ = validate_article({"title": "x", "subtitle": "y", "markdown": HARD * 40}, on(settings))
    assert any(h.startswith("readability:") for h in hard)


def test_disabled_or_no_node_skips(settings):
    assert rc.problems(None, on(settings)) == []
    settings["articles"]["readability"]["enabled"] = False
    assert rc.problems({"ok": True, "ease": 10, "wps": 40, "long": [{}] * 9, "band": "x", "poly_pct": 30}, settings) == []
