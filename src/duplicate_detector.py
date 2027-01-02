"""History-based duplicate detection: tool cooldowns, angle reuse, title and content similarity."""
from __future__ import annotations

import hashlib
import logging
import random
import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from .common import parse_iso, utc_now

log = logging.getLogger("duplicates")

STOPWORDS = set(
    "a an the and or of to for in on with by from how what why when your you is are be use using guide "
    "tool tools free online denwix best way ways step steps into vs can it its this that".split()
)
LIVE_STATUSES = {"generated", "published", "medium_draft", "draft_created", "check_failed", "publish_unavailable", "publish_failed"}


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOPWORDS and len(w) > 1}


def title_similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    jac = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    seq = SequenceMatcher(None, a.lower(), b.lower()).ratio()
    return max(jac, seq)


def minhash(text: str, num: int = 64, shingle: int = 5) -> list[int]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    shingles = {" ".join(words[i:i + shingle]) for i in range(max(1, len(words) - shingle + 1))}
    sig = []
    for seed in range(num):
        salt = seed.to_bytes(2, "big")
        sig.append(min(int.from_bytes(hashlib.blake2b(salt + s.encode(), digest_size=8).digest(), "big") for s in shingles))
    return sig


def minhash_similarity(a: list[int], b: list[int]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


class DuplicateDetector:
    def __init__(self, settings: dict, history: dict, site_titles: list[str] | None = None):
        self.cfg = settings["duplicates"]
        self.history = history
        self.site_titles = site_titles or []

    @property
    def entries(self) -> list[dict]:
        return [e for e in self.history.get("articles", []) if e.get("status") in LIVE_STATUSES]

    def previous_titles(self) -> list[str]:
        return [e["title"] for e in self.entries if e.get("title")] + list(self.site_titles)

    def tool_on_cooldown(self, tool_url: str, now: datetime | None = None) -> bool:
        now = now or utc_now()
        days = self.cfg.get("tool_cooldown_days", 21)
        for e in self.entries:
            if e.get("tool_url") == tool_url:
                created = parse_iso(e.get("created_at"))
                if created and now - created < timedelta(days=days):
                    return True
        return False

    def used_angles(self, tool_url: str) -> set[str]:
        return {e.get("angle") for e in self.entries if e.get("tool_url") == tool_url}

    def duplicate_title(self, title: str) -> str | None:
        threshold = self.cfg.get("title_similarity_threshold", 0.62)
        for prev in self.previous_titles():
            if title_similarity(title, prev) >= threshold:
                return prev
        return None

    def duplicate_content(self, markdown: str) -> str | None:
        threshold = self.cfg.get("content_similarity_threshold", 0.45)
        sig = minhash(markdown)
        for e in self.entries:
            if e.get("minhash") and minhash_similarity(sig, e["minhash"]) >= threshold:
                return e.get("title")
        return None

    def pick(self, tools: dict, n: int, angles: list[str], rng: random.Random, now: datetime | None = None) -> list[tuple[dict, str]]:
        """Pick n (tool, angle) pairs: least recently covered tools first, distinct topics within a run."""
        now = now or utc_now()
        eligible = [
            t for t in tools.values()
            if t.get("kind", "tool") in ("tool", "article", "page") and t.get("in_sitemap", True)
            and len(t.get("summary") or "") >= 300
            and t.get("last_http_status", 200) == 200 and not self.tool_on_cooldown(t["url"], now)
        ]
        rng.shuffle(eligible)
        eligible.sort(key=lambda t: (t.get("last_article_date") or "", t.get("article_count", 0)))
        same_day = self.cfg.get("same_day_tool_similarity_threshold", 0.6)
        chosen: list[tuple[dict, str]] = []
        for tool in eligible:
            if len(chosen) >= n:
                break
            if any(title_similarity(tool.get("name", ""), c[0].get("name", "")) >= same_day for c in chosen):
                continue  # e.g. "PNG to JPG" and "JPG to PNG" on the same day
            free = [a for a in angles if a not in self.used_angles(tool["url"])]
            if not free:  # every angle had its turn: a new round, so the daily articles never stop (the text must still be new)
                log.info("All angles used for %s; new round", tool.get("name"))
                free = angles
            chosen.append((tool, rng.choice(free)))
        if len(chosen) < n:
            log.warning("Only %d of %d requested topics available (cooldown/duplicates)", len(chosen), n)
        return chosen
