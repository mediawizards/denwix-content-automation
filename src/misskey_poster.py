"""Misskey: shares the articles already published on Denwix's own blogs and guide sites, a few a day.

Every article link is posted once. Sites take turns, so WordPress, the GitHub blog, Tumblr and the rest all get
their share. Text = the article's own title and description. Settings: publishing.misskey. Log: data/misskey.json.
Secret: MISSKEY_TOKEN (Settings -> API; permissions read:account, write:account, write:notes).
misskey.io requires the Bot flag on accounts that post automatically: it is switched on before the first post.

    python -m src.misskey_poster [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from datetime import timedelta
from typing import Callable
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from .common import DATA_DIR, HISTORY_PATH, ROOT, load_settings, parse_iso, read_json, utc_now, utc_now_iso, write_json

log = logging.getLogger("misskey")
LOG_PATH = DATA_DIR / "misskey.json"
UA = {"User-Agent": "denwix-content-automation/1.0 (+https://denwix.com/)"}
SOCIAL = {"mastodon", "bluesky"}


def from_history(history: dict, skip: set[str]) -> list[dict]:
    """Published articles on the blogs, with title, description and tags from their own files."""
    out = []
    for entry in history.get("articles", []):
        if entry.get("dry_run"):
            continue
        meta = read_json(ROOT / entry["path"] / "meta.json", {}) if entry.get("path") else {}
        for group in ("destinations", "syndication"):
            for site, rec in (entry.get(group) or {}).items():
                if site in SOCIAL | skip or (rec or {}).get("status") != "published" or not rec.get("url"):
                    continue
                out.append({"site": site, "url": rec["url"], "title": meta.get("title") or entry.get("title") or "",
                            "description": meta.get("description") or "", "tags": meta.get("tags") or [],
                            "date": (rec.get("at") or entry.get("published_at") or "")[:19]})
    return out


def from_sitemaps(sitemaps: dict[str, dict], get: Callable) -> list[dict]:
    """Guide pages of the static sites; title and description are read from the page when it is its turn."""
    out = []
    for site, conf in sitemaps.items():
        try:
            resp = get(conf["url"])
            resp.raise_for_status()
        except requests.RequestException as exc:
            log.warning("%s: sitemap not readable (%s)", site, exc.__class__.__name__)
            continue
        for block in re.findall(r"<url>.*?</url>", resp.text, re.S):
            loc = re.search(r"<loc>\s*([^<\s]+)", block)
            if loc and re.search(conf["match"], loc.group(1)):
                mod = re.search(r"<lastmod>\s*([^<\s]+)", block)
                out.append({"site": site, "url": loc.group(1), "title": "", "description": "", "tags": [],
                            "date": mod.group(1)[:19] if mod else ""})
    return out


def queue(items: list[dict], posts: list[dict]) -> list[dict]:
    """Links never shared yet: the site that waited longest first, then its newest article."""
    done = {p["url"].rstrip("/") for p in posts}
    last = {}
    for p in posts:
        last[p["site"]] = max(last.get(p["site"], ""), p["at"])
    seen, fresh = set(), []
    for item in sorted(items, key=lambda i: i["date"], reverse=True):
        key = item["url"].rstrip("/")
        if key not in done and key not in seen:
            seen.add(key)
            fresh.append(item)
    fresh.sort(key=lambda i: last.get(i["site"], ""))  # stable: newest first inside a site
    turn: dict[str, int] = {}
    order = []
    for item in fresh:  # one per site before any site gets a second try
        turn[item["site"]] = turn.get(item["site"], 0) + 1
        order.append((turn[item["site"]], item))
    return [i for _, i in sorted(order, key=lambda x: x[0])]


def read_page(item: dict, get: Callable) -> dict | None:
    """Check that the article is really online; fill in a missing title or description from the page."""
    try:
        resp = get(item["url"])
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    soup = BeautifulSoup(resp.text, "html.parser")

    def meta(*names: str) -> str:
        for n in names:
            tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if tag and (tag.get("content") or "").strip():
                return tag["content"].strip()
        return ""
    title = item["title"] or meta("og:title") or (soup.title.get_text(strip=True) if soup.title else "")
    title = re.split(r"\s+[|–—]\s+", title)[0].strip()
    return {**item, "title": title, "description": item["description"] or meta("description", "og:description")} if title else None


def note_text(item: dict) -> str:
    # "@" would mention a stranger, "$[" starts a Misskey effect
    clean = [re.sub(r"\s+", " ", t).replace("@", "＠").replace("$[", "[").strip() for t in (item["title"], item["description"])]
    tags = []
    for t in item["tags"]:
        tag = "#" + re.sub(r"[^A-Za-z0-9]", "", t.title() if t.islower() else t)
        if len(tag) > 2 and tag not in tags:
            tags.append(tag)
    parts = [f"**{clean[0]}**", clean[1], item["url"], " ".join(tags[:3])]
    return "\n\n".join(p for p in parts if p)


def due(posts: list[dict], conf: dict, tz: ZoneInfo, now=None) -> bool:
    now = now or utc_now()
    times = [parse_iso(p["at"]) for p in posts]
    today = sum(t.astimezone(tz).date() == now.astimezone(tz).date() for t in times)
    return today < int(conf["per_day"]) and (not times or now - max(times) >= timedelta(hours=float(conf["min_gap_hours"])))


class Misskey:
    def __init__(self, base: str, token: str, session: requests.Session | None = None):
        self.base, self.token, self.s = base.rstrip("/"), token, session or requests.Session()

    def call(self, endpoint: str, **body) -> requests.Response:
        return self.s.post(f"{self.base}/api/{endpoint}", json={"i": self.token, **body}, headers=UA, timeout=40)


def problem(resp: requests.Response) -> str:
    try:
        err = resp.json().get("error", {})
        return f"HTTP {resp.status_code} {err.get('code', '')} {err.get('message', '')}".strip()[:200]
    except (ValueError, AttributeError):
        return f"HTTP {resp.status_code}"


def ready(api: Misskey) -> str:
    """'' when the account may post, else the reason. Switches on the Bot flag that the server's rules ask for."""
    me = api.call("i")
    if not me.ok:
        return f"MISSKEY_TOKEN was not accepted: {problem(me)}"
    if me.json().get("isBot"):
        return ""
    res = api.call("i/update", isBot=True)
    if res.ok and res.json().get("isBot"):
        log.info("Bot flag switched on")
        return ""
    return f"the Bot flag is off and could not be switched on ({problem(res)}); turn it on in Settings -> Profile"


def run(settings: dict, dry_run: bool = False, get: Callable | None = None, api: Misskey | None = None) -> int:
    conf = settings["publishing"]["misskey"]
    state = read_json(LOG_PATH, {})
    posts = state.setdefault("posts", [])
    token = os.environ.get("MISSKEY_TOKEN", "").strip()
    if api is None and not token and not dry_run:
        print("::notice::Misskey is waiting for the secret MISSKEY_TOKEN")
        return 0
    tz = ZoneInfo(settings["schedule"].get("timezone", "UTC"))
    if not dry_run and (not conf.get("enabled", True) or not due(posts, conf, tz)):
        log.info("Nothing due now")
        return 0
    session = requests.Session()
    get = get or (lambda url: session.get(url, headers=UA, timeout=30))

    items = from_history(read_json(HISTORY_PATH, {}), set(conf.get("skip_sites", []))) + from_sitemaps(conf["sitemaps"], get)
    waiting = queue(items, posts)
    log.info("%d article links not shared yet", len(waiting))
    item = None
    for candidate in waiting[:12]:
        item = read_page(candidate, get)
        if item:
            break
        log.warning("Not online, skipped: %s", candidate["url"])
    if not item:
        log.info("No new article to share")
        return 0
    text = note_text(item)
    if dry_run:
        counts: dict[str, int] = {}
        for w in waiting:
            counts[w["site"]] = counts.get(w["site"], 0) + 1
        print("Waiting per site:", counts)
        print("NEXT NOTE:\n" + text)
        print("AFTER THAT:", [w["site"] for w in waiting[1:9]])
        return 0

    api = api or Misskey(conf["instance"], token)
    reason = ready(api)
    if reason:
        print(f"::error::Misskey: {reason}")
        return 1
    resp = api.call("notes/create", text=text, visibility="public")
    if resp.status_code == 429:
        log.warning("Misskey asked us to slow down; the next run tries again")
        return 0
    if not resp.ok:
        print(f"::error::Misskey refused the note: {problem(resp)}")
        return 1
    note = f"{api.base}/notes/{resp.json()['createdNote']['id']}"
    posts.append({"site": item["site"], "url": item["url"], "title": item["title"], "note": note, "at": utc_now_iso()})
    write_json(LOG_PATH, state)
    log.info("Shared %s -> %s", item["url"], note)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    return run(load_settings(), args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
