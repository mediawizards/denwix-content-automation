"""Internet Archive (archive.org) publisher: uploads Denwix's own tutorial videos, one every few days.

Each tool page names its video in its VideoObject markup. That English cut is uploaded as one archive.org item
whose description uses the page's own published text and links back to the page. Nothing is generated.
Pace and order: config/settings.json -> publishing.archive_org. Log: data/archive-org.json.
Secrets: IA_ACCESS_KEY, IA_SECRET_KEY (from https://archive.org/account/s3.php).

    python -m src.archive_publisher [--dry-run] [--force]
"""
from __future__ import annotations

import argparse
import html
import json
import logging
import os
import re
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import requests
from bs4 import BeautifulSoup

from .common import DATA_DIR, TOOLS_PATH, load_settings, parse_iso, read_json, utc_now, utc_now_iso, write_json
from .scanner import Fetcher

log = logging.getLogger("archive_org")
LOG_PATH = DATA_DIR / "archive-org.json"
S3 = "https://s3.us.archive.org"
MAX_BYTES = 300 * 1024 * 1024


class Busy(Exception):
    """archive.org asked us to slow down: try again at the next run."""


def slug_of(url: str) -> str:
    return urlparse(url).path.strip("/").split("/")[-1]


def identifier_for(url: str) -> str:
    return f"denwix-{slug_of(url)}-tutorial"[:80].strip("-")


def _nodes(data: Any):
    if isinstance(data, list):
        for item in data:
            yield from _nodes(item)
    elif isinstance(data, dict):
        yield data
        yield from _nodes(data.get("@graph", []))


def find_video(page_html: str) -> dict | None:
    """The page's English VideoObject whose file is on a denwix.com host."""
    for tag in BeautifulSoup(page_html, "html.parser").find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        for node in _nodes(data):
            kind = node.get("@type")
            if "VideoObject" not in (kind if isinstance(kind, list) else [kind]):
                continue
            parts = urlparse(node.get("contentUrl") or "")
            host = parts.hostname or ""
            if (parts.scheme == "https" and (host == "denwix.com" or host.endswith(".denwix.com"))
                    and parts.path.endswith(".mp4") and str(node.get("inLanguage") or "en").lower().startswith("en")):
                return node
    return None


def own_text(text: str | None) -> str:
    """The video text without sentences about the player on denwix.com or the same line used on every page."""
    parts = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", html.unescape(text or "")).strip())
    return " ".join(p for p in parts if not re.search(
        r"\b(below|above|captions?|subtitles?|your language|on this page|(short|brief|quick) video)\b", p, re.I))


def summary_text(tool: dict) -> str:
    """First paragraph of the page's own introduction, cut at a sentence end."""
    for line in (tool.get("summary") or "").split("\n"):
        line = own_text(line)
        if len(line) < 60 or re.match(r"By [A-Z]", line) or not re.search(r"[.!?]$", line):
            continue
        out = ""
        for part in re.split(r"(?<=[.!?])\s+", line):
            if out and len(out) + len(part) > 500:
                break
            out = f"{out} {part}".strip()
        return out
    return ""


def build_metadata(tool: dict, video: dict) -> dict[str, Any]:
    name, url = tool["name"], tool["url"]
    texts: list[str] = []
    for text in (own_text(video.get("description")), tool.get("meta_description"), summary_text(tool)):
        text = re.sub(r"\s+", " ", html.unescape(text or "")).strip()
        if text and text not in texts:
            texts.append(text)
    body = "".join(f"<p>{html.escape(t, quote=False)}</p>" for t in texts)
    body += f'<p>Tool shown in the video: <a href="{html.escape(url)}">{html.escape(name)}</a></p>'
    return {
        "mediatype": "movies",
        "collection": "opensource_movies",
        "title": html.unescape(video.get("name") or f"{name} tutorial").strip(),
        "description": body,
        "creator": "Denwix",
        "language": "eng",
        "date": str(video.get("uploadDate") or utc_now_iso())[:10],
        "subject": [name.lower(), "tutorial", "web tools", "denwix"],
    }


def metadata_headers(meta: dict[str, Any]) -> dict[str, str]:
    headers = {}
    for key, value in meta.items():
        for i, v in enumerate(value if isinstance(value, list) else [value], 1):
            headers[f"x-archive-meta{i:02d}-{key}"] = f"uri({quote(v, safe='')})"
    return headers


def due(state: dict, every_days: int, now=None) -> bool:
    dates = [parse_iso(i["uploaded_at"]) for i in state["items"].values() if i.get("uploaded_at")]
    # Three hours of slack: the daily cron does not start at the same minute each day.
    return not dates or (now or utc_now()) - max(dates) >= timedelta(days=every_days) - timedelta(hours=3)


def candidates(tools: dict, state: dict, priority: list[str], now=None) -> list[dict]:
    """Tools not uploaded yet, priority slugs first; pages without a video are looked at again after 60 days."""
    now = now or utc_now()
    out = []
    for tool in tools.values():
        slug = slug_of(tool.get("url", ""))
        seen = state["no_video"].get(slug)
        if not slug or not tool.get("name") or slug in state["items"] or tool.get("kind", "tool") != "tool":
            continue
        if seen and now - parse_iso(seen) < timedelta(days=60):
            continue
        out.append(tool)
    rank = {s: i for i, s in enumerate(priority)}
    return sorted(out, key=lambda t: rank.get(slug_of(t["url"]), len(rank)))


class Archive:
    def __init__(self, access: str, secret: str, session: requests.Session | None = None):
        self.access, self.auth = access, {"authorization": f"LOW {access}:{secret}"}
        self.session = session or requests.Session()

    def item(self, identifier: str) -> dict:
        resp = self.session.get(f"https://archive.org/metadata/{identifier}", timeout=40)
        resp.raise_for_status()
        return resp.json() or {}

    def check_limit(self, identifier: str) -> None:
        resp = self.session.get(S3, params={"check_limit": 1, "accesskey": self.access, "bucket": identifier}, timeout=40)
        if resp.status_code == 503 or (resp.ok and resp.json().get("over_limit")):
            raise Busy("archive.org upload queue is full")

    def upload(self, identifier: str, path: Path, meta: dict[str, Any]) -> None:
        size = path.stat().st_size
        headers = {**self.auth, **metadata_headers(meta), "x-archive-auto-make-bucket": "1",
                   "x-archive-size-hint": str(size), "Content-Type": "video/mp4"}
        with open(path, "rb") as fh:
            resp = self.session.put(f"{S3}/{identifier}/{identifier}.mp4", data=fh, headers=headers, timeout=(30, 900))
        if resp.status_code == 503:
            raise Busy("archive.org answered SlowDown")
        if resp.status_code != 200:
            code = re.search(r"<Code>([^<]+)</Code>", resp.text or "")
            raise RuntimeError(f"archive.org refused the upload: HTTP {resp.status_code} {code.group(1) if code else ''}")


def download(url: str, path: Path, user_agent: str) -> int:
    """Fetch the video and make sure it really is a complete MP4."""
    size = 0
    with requests.get(url, stream=True, timeout=60, headers={"User-Agent": user_agent}) as resp:
        resp.raise_for_status()
        expected = int(resp.headers.get("Content-Length") or 0)
        with open(path, "wb") as fh:
            for chunk in resp.iter_content(1 << 20):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise RuntimeError("video is too large")
                fh.write(chunk)
    with open(path, "rb") as fh:
        head = fh.read(12)
    if head[4:8] != b"ftyp" or (expected and size != expected):
        raise RuntimeError(f"not a complete MP4: {url}")
    return size


def confirm(state: dict, archive: Archive) -> None:
    """archive.org builds the page some minutes after the upload: note it once it is public."""
    for item in state["items"].values():
        if item.get("status") != "uploaded":
            continue
        try:
            found = archive.item(item["identifier"])
        except (requests.RequestException, ValueError):
            continue
        if found.get("is_dark"):
            item["status"] = "removed"
            log.error("archive.org took down %s", item["identifier"])
        elif found.get("metadata"):
            item["status"] = "live"
            log.info("Live: %s", item["page"])


def run(settings: dict, dry_run: bool = False, force: bool = False, fetcher: Fetcher | None = None,
        archive: Archive | None = None) -> int:
    conf = settings["publishing"]["archive_org"]
    state = read_json(LOG_PATH, {})
    state.setdefault("items", {})
    state.setdefault("no_video", {})
    access, secret = os.environ.get("IA_ACCESS_KEY", "").strip(), os.environ.get("IA_SECRET_KEY", "").strip()
    if archive is None:
        if not (access and secret) and not dry_run:
            print("::notice::archive.org is waiting for the secrets IA_ACCESS_KEY and IA_SECRET_KEY")
            return 0
        archive = Archive(access, secret)

    if not dry_run:
        confirm(state, archive)
        write_json(LOG_PATH, state)
        if any(i.get("status") == "removed" for i in state["items"].values()):
            print("::error::archive.org took an item down. Uploads are paused; see data/archive-org.json")
            return 1
    if not conf.get("enabled", True) or not (force or dry_run or due(state, int(conf["every_days"]))):
        log.info("Nothing due today")
        return 0

    fetcher = fetcher or Fetcher(settings)
    tools = read_json(TOOLS_PATH, {}).get("tools", {})
    for tool in candidates(tools, state, conf.get("priority", []))[: int(conf.get("max_pages_per_run", 10))]:
        slug, identifier = slug_of(tool["url"]), identifier_for(tool["url"])
        resp = fetcher.get(tool["url"])
        if resp is None or resp.status_code != 200:
            log.warning("Page not readable, skipped: %s", tool["url"])
            continue
        video = find_video(resp.text)
        if not video:
            state["no_video"][slug] = utc_now_iso()
            continue
        meta = build_metadata(tool, video)
        page = f"https://archive.org/details/{identifier}"
        entry = {"identifier": identifier, "page": page, "links_to": tool["url"], "title": meta["title"],
                 "uploaded_at": utc_now_iso(), "status": "uploaded"}
        found = archive.item(identifier)
        if found:
            # Uploaded by a run whose log was lost, or a taken name: never write into an existing item.
            log.warning("%s already exists, skipped", identifier)
            if not dry_run:
                state["items"][slug] = {**entry, "uploaded_at": "", "status": "exists"}
                write_json(LOG_PATH, state)
            continue
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{identifier}.mp4"
            size = download(video["contentUrl"], path, settings["site"]["user_agent"])
            if dry_run:
                print(json.dumps({"page": page, "video": video["contentUrl"], "bytes": size, "metadata": meta},
                                 indent=2, ensure_ascii=False))
                return 0
            # The queue is shared by everyone and opens for moments at a time, so keep asking for a while.
            tries = int(conf.get("busy_tries", 30))
            for attempt in range(1, tries + 1):
                try:
                    archive.check_limit(identifier)
                    archive.upload(identifier, path, meta)
                    break
                except Busy as exc:
                    if attempt == tries:
                        log.warning("%s; next run tries again", exc)
                        write_json(LOG_PATH, state)
                        return 0
                    log.info("%s (try %d of %d)", exc, attempt, tries)
                    time.sleep(30)
        state["items"][slug] = entry
        write_json(LOG_PATH, state)
        log.info("Uploaded %s", page)
        for _ in range(int(conf.get("confirm_tries", 8))):
            confirm(state, archive)
            if entry["status"] != "uploaded":
                break
            time.sleep(30)
        write_json(LOG_PATH, state)
        return 0
    if not dry_run:
        write_json(LOG_PATH, state)
    log.info("No new video found in this run")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="ignore the pause between uploads")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    return run(load_settings(), args.dry_run, args.force)


if __name__ == "__main__":
    sys.exit(main())
