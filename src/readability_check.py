"""Readability gate: the same five formulas as https://denwix.com/readability-score-checker/.

The scoring is the site's own text-kit.js (copied to src/readability/text-kit.mjs) run with Node, so an
article scores here exactly what it would score when pasted into the tool."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).parent / "readability" / "score.mjs"
DEFAULTS = {"enabled": True, "min_ease": 60, "max_ease": 90, "max_avg_sentence_words": 20,
            "long_sentence_words": 25, "max_long_sentences": 3, "max_attempts": 2}


def cfg(settings: dict) -> dict:
    return {**DEFAULTS, **(settings.get("articles", {}).get("readability") or {})}


def plain_text(markdown: str) -> str:
    """Prose only: what a reader reads as sentences. Code, tables, images, headings and captions are left out."""
    t = re.sub(r"```.*?```", " ", markdown, flags=re.S)
    t = re.sub(r"^\s*\|.*$", "", t, flags=re.M)                 # tables
    t = re.sub(r"^\s*#{1,6}\s.*$", "", t, flags=re.M)            # headings
    t = re.sub(r"^\s*\*Figure \d+:.*$", "", t, flags=re.M)       # figure captions
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)                  # images
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)               # links -> text
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", t, flags=re.M)     # list markers (items stay sentences)
    t = re.sub(r"[*_]{1,3}", "", t)
    t = re.sub(r"^\s*(?:-{3,}|>)\s*", "", t, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def score(markdown: str, settings: dict) -> dict | None:
    """Scores from the site's script, or None when Node is not installed (gate then skipped, logged by caller)."""
    node = shutil.which("node")
    if not node:
        return None
    c = cfg(settings)
    out = subprocess.run([node, str(SCRIPT), str(c["long_sentence_words"])], input=plain_text(markdown),
                         capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def problems(result: dict | None, settings: dict) -> list[str]:
    """What keeps the text out of a good score; empty list = good."""
    c = cfg(settings)
    if not c["enabled"] or result is None:
        return []
    if not result.get("ok"):
        return ["readability: no full sentences found"]
    out = []
    ease, wps, long = result["ease"], result["wps"], result["long"]
    if ease < c["min_ease"]:
        why = (f"average sentence is {wps:.0f} words" if wps > c["max_avg_sentence_words"]
               else f"{result['poly_pct']:.0f}% of words have 3+ syllables")
        out.append(f"readability: Flesch Reading Ease {ease:.0f} ({result['band']}), needs {c['min_ease']}+; {why}")
    elif wps > c["max_avg_sentence_words"]:
        out.append(f"readability: average sentence is {wps:.0f} words, keep it at {c['max_avg_sentence_words']} or less")
    if ease > c["max_ease"] or (ease >= 80 and wps < 9):
        out.append(f"readability: score {ease:.0f} with {wps:.0f}-word sentences reads chopped; join some short sentences")
    if len(long) > c["max_long_sentences"]:
        out.append(f"readability: {len(long)} sentences run past {c['long_sentence_words']} words (max {c['max_long_sentences']})")
    return out


def feedback(result: dict | None, settings: dict) -> str:
    """Instructions for Gemini: the problems plus the longest sentences to split."""
    probs = problems(result, settings)
    if not probs:
        return ""
    lines = ["; ".join(probs), "Fix by splitting long sentences and using plain, short words; keep every fact, "
             "section, table, link and the keyphrase. Sentences to split:"]
    for item in (result or {}).get("long", [])[:6]:
        lines.append(f'- ({item["words"]} words) "{item["text"][:220]}"')
    return "\n".join(lines)
