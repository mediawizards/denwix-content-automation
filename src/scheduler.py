"""Decides how many articles to write today and which (tool, angle) pairs to use."""
from __future__ import annotations

import logging
import random
from datetime import date

from .common import local_now, parse_iso
from .duplicate_detector import DuplicateDetector

log = logging.getLogger("scheduler")


def daily_target(settings: dict, today: date) -> int:
    a = settings["articles"]
    lo, hi = int(a.get("per_day_min", 2)), int(a.get("per_day_max", 3))
    return random.Random(f"denwix-{today.isoformat()}").randint(min(lo, hi), max(lo, hi))


def last_post_day(history: dict, platform: str, tz) -> date | None:
    """The day the last article went live on a platform."""
    days = [parse_iso(rec.get("at") or e.get("published_at") or e.get("created_at"))
            for e in history.get("articles", [])
            if (rec := (e.get("syndication") or {}).get(platform) or {}).get("status") == "published"]
    return max((d.astimezone(tz).date() for d in days if d), default=None)


def rested(settings: dict, history: dict, platform, today: date) -> bool:
    """True when the platform's pause since its last article is over (publishing.syndication.pace_days)."""
    from zoneinfo import ZoneInfo

    pace = settings["publishing"].get("syndication", {}).get("pace_days", {})
    gap = int(pace.get(platform.name, pace.get("articles" if platform.full_article else "social", 0)))
    last = last_post_day(history, platform.name, ZoneInfo(settings["schedule"].get("timezone", "UTC")))
    return last is None or (today - last).days >= gap


def done_today(settings: dict, history: dict, today: date) -> int:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(settings["schedule"].get("timezone", "UTC"))
    count = 0
    for e in history.get("articles", []):
        created = parse_iso(e.get("created_at"))
        # Only the day's own main articles count: a platform variant (variant_of) or a draft that never went
        # out must not use up the daily target, or no main article is written that day.
        if (created and created.astimezone(tz).date() == today and not e.get("variant_of")
                and e.get("status") not in ("failed", "check_failed", "variant_failed")):
            count += 1
    return count


def plan(settings: dict, tools_db: dict, history: dict, detector: DuplicateDetector, requested: int | None = None,
         rng: random.Random | None = None, spares: int = 4) -> tuple[int, list[tuple[dict, str]]]:
    """Return (articles needed, candidates). Spare candidates replace any article that fails."""
    today = local_now(settings).date()
    if requested is not None:
        n = requested
    else:
        n = max(0, daily_target(settings, today) - done_today(settings, history, today))
    log.info("Articles to create this run: %d", n)
    if n == 0:
        return 0, []
    pool = {}
    for key in ("tools", "site_articles", "other_pages"):
        pool.update(tools_db.get(key, {}))
    return n, detector.pick(pool, n + spares, settings["articles"]["angles"], rng or random.Random())
