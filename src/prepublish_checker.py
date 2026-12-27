"""Pre-publish checker: verifies everything about a finished article before it goes live.

Errors block publishing; warnings are logged and stored in meta.json.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests

from .readability_check import problems as readability_problems, score as readability_score
from .common import word_count
from .duplicate_detector import title_similarity

log = logging.getLogger("checker")

PLACEHOLDERS = re.compile(r"\[insert|lorem ipsum|\bTODO\b|\bTBD\b|as an ai\b|\[\[|@@IMG|\{\{|\}\}", re.I)
CODE_PLACEHOLDERS = re.compile(r"\[insert|lorem ipsum|as an ai\b|@@IMG", re.I)
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
LINK_RE = re.compile(r"(?<!!)\[([^\]\n]+)\]\(([^)\s]+)\)")


WORD_RE = re.compile(r"[a-z0-9']+")


def plain_words(markdown_text: str) -> list[str]:
    """Words of the prose only: no images, URLs, code, table pipes or markdown symbols."""
    text = re.sub(r"(?m)^\*Figure \d+:.*\*\s*$", " ", markdown_text)  # our own caption template
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    text = re.sub(r"https?://\S+", " ", text)
    return WORD_RE.findall(text.lower())


def shingles(words: list[str], n: int = 8) -> set[tuple]:
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def copied_share(words: list[str], other: list[str], n: int = 8) -> float:
    """Share of this text's 8-word phrases that also appear in the other text."""
    mine = shingles(words, n)
    return len(mine & shingles(other, n)) / len(mine) if mine else 0.0


def longest_shared_run(words: list[str], other: list[str], floor: int = 12) -> int:
    """Length of the longest run of identical consecutive words (only runs >= floor are measured)."""
    index = {}
    for i in range(len(other) - floor + 1):
        index.setdefault(tuple(other[i:i + floor]), []).append(i)
    best = 0
    for i in range(len(words) - floor + 1):
        for j in index.get(tuple(words[i:i + floor]), []):
            k = floor
            while i + k < len(words) and j + k < len(other) and words[i + k] == other[j + k]:
                k += 1
            best = max(best, k)
    return best


@dataclass
class CheckReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)
    originality: dict = field(default_factory=dict)
    yoast: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings, "checked": self.checked,
                "originality": self.originality, "yoast": self.yoast}


def url_ok(url: str, want_image: bool = False, session: requests.Session | None = None,
           tries: int = 3, sleep: Callable[[float], None] = time.sleep) -> bool:
    session = session or requests
    for attempt in range(tries):
        try:
            resp = session.get(url, timeout=30, stream=True, headers={"User-Agent": "DenwixSeoChecker/1.0"})
            ctype = resp.headers.get("Content-Type", "")
            resp.close()
            if resp.status_code == 200 and (not want_image or ctype.startswith("image/")):
                return True
        except requests.RequestException:
            pass
        if attempt < tries - 1:
            sleep(10)
    return False


def check_article(*, settings: dict, title: str, description: str, tags: list[str], body: str,
                  article_dir: Path, host: str, link_ok: Callable[[str], bool],
                  image_ok: Callable[[str], bool], cover_url: str = "", own_titles: list[str] | None = None,
                  disclosure: str | None = None, previous: dict[str, str] | None = None,
                  source_text: str = "", focus_keyword: str = "") -> CheckReport:
    """`body` is the exact markdown that will be sent (image URLs already absolute when hosted)."""
    a = settings["articles"]
    r = CheckReport()

    # Title, description, tags
    r.checked.append("title/description/tags")
    if not 20 <= len(title) <= 128:
        r.errors.append(f"title length {len(title)} (needs 20-128)")
    if not description:
        r.warnings.append("no meta description")
    if not tags:
        r.errors.append("no tags")
    for own in own_titles or []:
        if title_similarity(title, own) >= 0.8:
            r.errors.append(f"already published a post with a near-identical title: {own}")
            break

    # Length and structure
    r.checked.append("length/structure")
    words = word_count(body)
    if words < a["min_words"] * 0.75:
        r.errors.append(f"too short: {words} words")
    elif words > a["max_words"] * 1.3:
        r.warnings.append(f"long: {words} words")
    h2 = re.findall(r"^##\s+(.+)$", body, re.M)
    if len(h2) < 4:
        r.errors.append(f"only {len(h2)} sections")
    if not any(re.search(r"faq|frequently asked|questions", h, re.I) for h in h2):
        r.warnings.append("no FAQ section")
    if not any(re.search(r"conclusion|final|wrapping up|summary|bottom line|takeaway", h, re.I) for h in h2):
        r.warnings.append("no conclusion section")
    if not re.search(r"^\|.*\|\s*\n\|\s*:?-{3,}", body, re.M):
        r.warnings.append("no table")
    # Readability: same score as denwix.com/readability-score-checker (fixed in Gemini passes; warning only here)
    rd = readability_score(body, settings)
    if rd is None:
        r.warnings.append("readability not checked (node missing)")
    else:
        r.checked.append(f"readability {rd.get('ease', 0):.0f}")
        r.warnings.extend(readability_problems(rd, settings))  # owner: never blocks a post
    if re.search(r"^#\s", body, re.M):
        r.errors.append("body contains an H1")
    if body.count("```") % 2:
        r.errors.append("unclosed code block")
    # Braces are normal in code samples (Java "}}"), so for those only the text around the code is searched.
    prose = re.sub(r"```.*?```|`[^`\n]*`", " ", body, flags=re.S)
    m = PLACEHOLDERS.search(prose) or CODE_PLACEHOLDERS.search(body)
    if m:
        r.errors.append(f"placeholder or leftover marker: '{m.group(0)}'")
    if disclosure and disclosure not in body:
        r.errors.append("AI-assistance disclosure missing")

    # Originality: no copying from our own earlier articles or from the Denwix page itself.
    r.checked.append("originality")
    pl = settings.get("plagiarism", {})
    words = plain_words(body.replace(disclosure, "") if disclosure else body)
    worst_name, worst, run_name, run_own = "", 0.0, "", 0
    run_floor = pl.get("max_copied_run_words_own", 15)
    for name, text in (previous or {}).items():
        other = plain_words(text)
        share = copied_share(words, other)
        if share > worst:
            worst_name, worst = name, share
        run = longest_shared_run(words, other, run_floor)
        if run > run_own:
            run_name, run_own = name, run
    if run_own >= run_floor:
        r.errors.append(f"{run_own} words in a row repeat the earlier article '{run_name}'")
    r.originality = {"max_overlap_with_own_articles": round(worst, 3), "closest": worst_name}
    if worst > pl.get("max_overlap_own", 0.08):
        r.errors.append(f"{worst:.0%} of the text repeats the earlier article '{worst_name}'")
    if source_text:
        src = plain_words(source_text)
        run = longest_shared_run(words, src, pl.get("max_copied_run_words", 12))
        r.originality["longest_run_copied_from_site"] = run
        if run >= pl.get("max_copied_run_words", 12):
            r.errors.append(f"{run} words in a row copied from the Denwix page text")
        share = copied_share(words, src)
        r.originality["overlap_with_site"] = round(share, 3)
        if share > pl.get("max_overlap_site", 0.05):
            r.errors.append(f"{share:.0%} of the text repeats the Denwix page text")

    # Images
    r.checked.append("images")
    images = IMAGE_RE.findall(body)
    if not images:
        r.warnings.append("no screenshots in the article")
    if re.search(r"!\[[^\]]*\]\([^)]*\)\s*\n(\*[^\n]*\*\s*\n)?\s*!\[", body):
        r.errors.append("two screenshots placed back to back")
    for alt, src in images:
        if not alt.strip() or len(alt) > 125:
            r.errors.append(f"bad alt text for {src}")
        if src.startswith("http"):
            if not image_ok(src):
                r.errors.append(f"image not reachable: {src}")
        elif not (article_dir / src).exists():
            r.errors.append(f"image file missing: {src}")
    if cover_url and not image_ok(cover_url):
        r.errors.append(f"cover image not reachable: {cover_url}")

    # Links
    r.checked.append("links")
    links = LINK_RE.findall(body)
    if not any(urlparse(u).netloc.lower() == host for _, u in links):
        r.errors.append("no link to Denwix")
    for anchor, url in links:
        if urlparse(url).netloc.lower() != host:
            r.errors.append(f"non-Denwix link: {url}")
        elif not link_ok(url):
            r.errors.append(f"dead link: {url}")
    if len(links) > a.get("max_links_per_article", 5) + 1:
        r.warnings.append(f"{len(links)} links")

    if focus_keyword:  # Yoast-style focus keyphrase rules (articles written before this rule have none)
        from .yoast_check import check as yoast_check
        y = yoast_check(focus_keyword, title, description, body)
        r.yoast = y
        r.checked.append(f"Yoast SEO for '{focus_keyword}': density {y['density']}%, {y['uses']} uses")
        # The writer already enforces density on its draft; screenshots, captions and the
        # disclosure added afterwards only dilute it, so here density is a note, not a block.
        r.errors += [f"Yoast SEO: {g.replace('_', ' ')}" for g in y["gaps"] if g != "density_ok"]
        r.warnings += y["warnings"] + (
            [f"Yoast SEO: density {y['density']}% after screenshots were added"] if "density_ok" in y["gaps"] else [])
    for e in r.errors:
        log.error("Check failed: %s", e)
    for w in r.warnings:
        log.info("Check note: %s", w)
    log.info("Pre-publish check %s (%d errors, %d warnings)", "PASSED" if r.ok else "FAILED", len(r.errors), len(r.warnings))
    return r
