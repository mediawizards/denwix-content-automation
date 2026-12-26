"""One designed Mastodon post a day that links straight to a Denwix tool page.

The tool is the one promoted least recently. Gemini writes a short, original hook and three benefit lines
from the scanned facts (never the page's own sentences); without Gemini the post is built from the facts.
The page's own preview card (title, image) shows under the post.
"""
from __future__ import annotations

import json
import logging
import re

from .common import local_now, utc_now_iso
from .scheduler import last_post_day
from .syndication import Mastodon, clip, first_sentence

log = logging.getLogger("promo")

PROMPT = """Write a short social media post that invites people to try a free online tool.
Use ONLY these facts. Do not invent numbers, features or claims. Do not copy sentences from the facts; use your own words.
Tool: {name}
Facts:
{facts}

Return JSON only: {{"hook": "one friendly sentence, max 110 characters, no hashtags, no emoji",
"points": ["three short benefits, max 70 characters each, no emoji"],
"hashtags": ["three relevant one-word hashtags without #, CamelCase"]}}"""


def pick_tool(tools_db: dict, history: dict, settings: dict) -> dict | None:
    done = {p.get("url"): p.get("date", "") for p in history.get("daily_promos", []) if p.get("status") == "published"}
    tools = [t for t in tools_db.get("tools", {}).values()
             if t.get("url") and t.get("name") and len(t.get("summary", "")) >= 200]
    if not tools:
        return None
    # never promoted first, then the longest ago; ties broken by name for a stable order
    return sorted(tools, key=lambda t: (done.get(t["url"], ""), t["name"]))[0]


def facts_for(tool: dict) -> str:
    parts = [tool.get("meta_description", ""), tool.get("description", "")] + list(tool.get("features", []) or [])[:6]
    parts.append(tool.get("summary", "")[:600])
    return "\n".join(f"- {p}" for p in parts if p)


def fallback_copy(tool: dict) -> dict:
    """Clean copy from the scanned facts: whole short sentences only, nothing cut mid-thought."""
    points = []
    for f in (tool.get("features") or []):
        head = re.split(r"(?<=[a-z])\s+(?=[A-Z])|[.:]\s", f.strip(), maxsplit=1)[0].strip(" .")
        if 8 <= len(head) <= 70:
            points.append(head)
    return {"hook": first_sentence(tool.get("meta_description") or tool.get("description", ""), 140),
            "points": points[:3], "hashtags": ["FreeTools", "WebTools", "Denwix"], "source": "facts"}


def write_copy(tool: dict, writer) -> dict | None:
    """Gemini copy, or None when Gemini is unavailable (the post then waits for a later run)."""
    if writer is None:
        return None
    try:
        text = writer._call(PROMPT.format(name=tool["name"], facts=facts_for(tool)))
        data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
        hook = clip(str(data.get("hook", "")), 120)
        points = [clip(str(p), 75) for p in data.get("points", [])][:3]
        tags = [re.sub(r"[^A-Za-z0-9]", "", str(h)) for h in data.get("hashtags", [])][:3]
        if hook and len(points) >= 2:
            return {"hook": hook, "points": points, "hashtags": [t for t in tags if t] or ["FreeTools"],
                    "source": "gemini"}
    except Exception as exc:  # noqa: BLE001
        log.warning("Promo copy from Gemini failed (%s)", exc.__class__.__name__)
    return None


def promo_text(tool: dict, copy: dict, limit: int = 490) -> str:
    icons = ["⚡", "🔒", "🎯"]
    for count in (3, 2, 1, 0):
        lines = [f"🧰 {tool['name']}: free on Denwix", copy["hook"],
                 "\n".join(f"{icons[i]} {p}" for i, p in enumerate(copy["points"][:count])),
                 f"👉 Try it now: {tool['url']}",
                 "No sign-up needed.",
                 " ".join("#" + h for h in copy["hashtags"])]
        text = "\n\n".join(x for x in lines if x)
        if len(text) <= limit:
            return text
    return clip(f"🧰 {tool['name']}: free on Denwix\n\n👉 {tool['url']}", limit)


def post_daily_promo(settings: dict, tools_db: dict, history: dict, get_writer=None) -> None:
    cfg = settings["publishing"].get("syndication", {})
    if not cfg.get("daily_tool_post", True):
        return
    mastodon = Mastodon()
    if not mastodon.available():
        return
    today = local_now(settings).strftime("%Y-%m-%d")
    promos = history.setdefault("daily_promos", [])
    mine = [p for p in promos if p.get("date") == today]
    posted = next((p for p in mine if p.get("status") == "published"), None)
    if posted and posted.get("copy") == "gemini":
        return
    if posted:  # went out with plain copy (or an older layout): improve it in place once Gemini answers
        tool = next((t for t in tools_db.get("tools", {}).values() if t.get("url") == posted.get("url")), None)
        copy = write_copy(tool, _writer(get_writer)) if tool and posted.get("id") else None
        if copy:
            res = mastodon.update(posted["id"], {"text": promo_text(tool, copy), "link": tool["url"]})
            if res.success:
                posted["copy"] = "gemini"
                log.info("Daily tool post improved: %s", posted.get("post_url"))
        return
    last = last_post_day(history, "mastodon", local_now(settings).tzinfo)
    if last and last.isoformat() == today:
        return  # one Mastodon post a day: today's was the article
    tries = sum(1 for p in mine if p.get("status") == "waiting")
    tool = pick_tool(tools_db, history, settings)
    if tool is None:
        return
    copy = write_copy(tool, _writer(get_writer))
    if copy is None:
        if tries < 2:  # the publisher runs 3 times a day; give Gemini two more chances
            promos.append({"date": today, "url": tool["url"], "status": "waiting", "at": utc_now_iso()})
            log.info("Daily tool post waits for Gemini (try %d)", tries + 1)
            return
        copy = fallback_copy(tool)
    res = mastodon.publish({"title": tool["name"], "description": "", "tags": [], "link": tool["url"],
                            "tool_url": tool["url"], "cover_url": "", "takeaways": [], "text": promo_text(tool, copy)})
    promos.append({"date": today, "url": tool["url"], "name": tool["name"], "status": res.status, "id": res.post_id,
                   "post_url": res.url, "copy": copy["source"], "reason": res.reason or None, "at": utc_now_iso()})
    if res.success:
        log.info("Daily tool post on Mastodon: %s -> %s", tool["name"], res.url)
    else:
        log.warning("Daily tool post failed: %s", res.reason)


def _writer(get_writer):
    if get_writer is None:
        return None
    try:
        return get_writer()
    except Exception:  # noqa: BLE001
        return None
