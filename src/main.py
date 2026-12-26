"""Entry point: scan -> plan -> write -> screenshot -> links -> save -> publish.

Usage:
    python -m src.main                 # normal daily run
    python -m src.main --dry-run       # generate articles + screenshots, never publish
    python -m src.main --count 1       # override how many articles to make
    python -m src.main --scan-only     # only refresh data/tools.json
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import random
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from . import article_builder as ab
from .backlink_manager import BacklinkManager, LinkVerifier
from .common import (ARTICLES_DIR, HISTORY_PATH, LOGS_DIR, TOOLS_PATH, load_settings, local_now, parse_iso, read_json,
                     setup_logging, slugify, utc_now_iso, word_count, write_json)
from .duplicate_detector import DuplicateDetector, minhash
from .gemini_writer import GeminiError, GeminiWriter
from .cover_image import COVER_NAME, make_cover
from .daily_promo import post_daily_promo
from .devto_publisher import DevtoPublisher, devto_tags, prepare_body
from .prepublish_checker import check_article, url_ok
from .readability_check import score as readability_score
from .medium_publisher import PublishResult
from .medium_publisher import MediumPublisher
from .scanner import DenwixScanner, Fetcher
from .scheduler import last_post_day, plan, rested

log = logging.getLogger("main")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Denwix content automation")
    p.add_argument("--dry-run", action="store_true", help="generate everything but do not publish")
    p.add_argument("--count", type=int, default=None, help="number of articles this run (default: daily plan)")
    p.add_argument("--scan-only", action="store_true", help="only scan the website")
    p.add_argument("--skip-scan", action="store_true", help="use the existing tools database")
    p.add_argument("--no-screenshots", action="store_true", help="skip Playwright (debugging only)")
    p.add_argument("--refresh-devto-images", action="store_true",
                   help="add screenshots to dev.to posts that were published without them")
    return p.parse_args(argv)


def step_summary(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


def run(argv=None) -> int:
    args = parse_args(argv)
    settings = load_settings()
    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")
    log_path = setup_logging(settings.get("logging", {}).get("level", "INFO"))
    log.info("Run started (dry_run=%s) log=%s", dry_run, log_path.name)
    if args.refresh_devto_images:
        return refresh_devto_images(settings)

    fetcher = Fetcher(settings)
    scanner = DenwixScanner(settings, fetcher)
    if not args.skip_scan:
        try:
            scanner.run()
        except Exception:  # noqa: BLE001
            log.exception("Website scan failed; continuing with the stored tools database")
    tools_db = read_json(TOOLS_PATH, {"tools": {}, "site_articles": {}})
    if args.scan_only:
        log.info("Scan-only run finished")
        return 0
    if not tools_db.get("tools"):
        log.error("No tools in data/tools.json; cannot write articles (website unreachable or blocked?)")
        return 2

    if not dry_run and "devto" in settings["publishing"].get("destinations", []):
        try:
            refresh_devto_images(settings)  # self-repair: older posts that went out without screenshots
        except Exception:  # noqa: BLE001
            log.exception("Image refresh failed")
    history = read_json(HISTORY_PATH, {"articles": []})
    history.setdefault("articles", [])
    site_titles = [a.get("title", "") for a in tools_db.get("site_articles", {}).values()]
    detector = DuplicateDetector(settings, history, site_titles)
    host = urlparse(settings["site"]["base_url"]).netloc.lower()
    links = BacklinkManager(settings, tools_db, LinkVerifier(fetcher, host))
    destinations = settings["publishing"].get("destinations", [])
    factories = {"medium": MediumPublisher, "devto": DevtoPublisher}
    publishers = {} if dry_run else {d: factories[d](settings) for d in destinations if d in factories}
    if publishers:
        safely("retry of unpublished articles", retry_unpublished, settings, history, publishers, links)
        # Gemini quota goes to today's dev.to articles first; platform variants wait until they are out.
        from .scheduler import daily_target, done_today
        today = local_now(settings).date()
        variants_ok = args.count == 0 or done_today(settings, history, today) >= daily_target(settings, today)
        if not variants_ok:
            log.info("Platform articles wait until today's dev.to articles are published (Gemini quota)")
        safely("ZyVOP drafts", publish_zyvop_drafts, settings)
        safely("cross-posting", cross_post_recent, settings, history, tools_db, links, detector,
               lambda: lazy_writer(settings), 7, variants_ok)
        safely("daily tool post", post_daily_promo, settings, tools_db, history, lambda: lazy_writer(settings))
        safely("restyle of earlier blog posts", restyle_full_posts, settings, history)
        from .syndication import Netlify
        safely("netlify deploy", lambda: Netlify().flush())
        write_json(HISTORY_PATH, history)

    target, jobs = plan(settings, tools_db, history, detector, args.count, random.Random())
    if not jobs:
        log.info("Nothing to do this run")
        step_summary(["### Denwix content run", "", "Nothing to do (daily target reached or all tools on cooldown)."])
        return 0

    try:
        writer = GeminiWriter(settings)
    except GeminiError as exc:
        log.error("%s", exc)
        step_summary(["### Denwix content run", "", f"**Failed:** {exc}"])
        return 3

    shots_enabled = settings["screenshots"].get("enabled", True) and not args.no_screenshots

    summary = ["### Denwix content run", "", f"dry run: `{dry_run}`", "",
               "| Tool | Title | Words | Screenshots | Status |", "|---|---|---|---|---|"]
    created = 0
    capture_ctx = None
    if shots_enabled:
        try:
            from .screenshot_capture import ScreenshotCapture

            capture_ctx = ScreenshotCapture(settings).__enter__()
        except Exception:  # noqa: BLE001
            log.exception("Playwright browser failed to start; articles will be saved without screenshots")

    try:
        for index, (tool, angle) in enumerate(jobs):
            if created >= target:
                break
            if index:
                time.sleep(settings["gemini"].get("request_spacing_seconds", 20))
            entry = process_one(settings, tool, angle, writer, links, detector, capture_ctx, publishers,
                                dry_run, history, tools_db)
            if entry:
                created += 1
                summary.append(f"| {tool['name']} | {entry['title']} | {entry['words']} | {entry['screenshots']} | "
                               f"{entry['status']} {' '.join(u for u in entry.get('urls', {}).values())} |")
            else:
                summary.append(f"| {tool['name']} | — | — | — | failed, replaced by next topic |")
    finally:
        if capture_ctx is not None:
            capture_ctx.__exit__(None, None, None)
        write_json(HISTORY_PATH, history)
        write_json(TOOLS_PATH, tools_db)

    if publishers:
        safely("cross-posting", cross_post_recent, settings, history, tools_db, links, detector, lambda: writer)
        safely("daily tool post", post_daily_promo, settings, tools_db, history, lambda: writer)
        write_json(HISTORY_PATH, history)
    reasons = {e.get("publish_reason") for e in history["articles"][-len(jobs):] if e.get("publish_reason")}
    if reasons:
        summary += ["", "**Publishing notes:**"] + [f"- {r}" for r in reasons]
    step_summary(summary)
    log.info("Run finished: %d/%d articles created", created, target)
    return 0 if created else 4


def process_one(settings, tool, angle, writer, links, detector, capture, publishers, dry_run,
                history, tools_db) -> dict | None:
    name = tool["name"]
    log.info("=== %s | angle: %s", name, angle)
    entry = {"id": uuid.uuid4().hex[:12], "tool_url": tool["url"], "tool_name": name, "angle": angle,
             "created_at": utc_now_iso(), "status": "failed", "dry_run": dry_run}
    article_dir: Path | None = None
    try:
        article = unique_draft(settings, writer, detector, tool, angle, links.related_tools(tool))

        body, link_report = links.process(article["markdown"], tool)
        date = local_now(settings).strftime("%Y-%m-%d")
        tool_slug = slugify(urlparse(tool["url"]).path.strip("/") or name, 50)
        article_dir = ARTICLES_DIR / tool_slug / f"{date}-{slugify(article['title'], 60)}"
        if article_dir.exists():
            article_dir = article_dir.with_name(article_dir.name + "-" + entry["id"][:4])
        article_dir.mkdir(parents=True, exist_ok=True)

        shots: list[dict] = []
        if capture is not None:
            try:
                shots = capture.capture(tool["url"], name, article_dir)
            except Exception as exc:  # noqa: BLE001
                log.error("Screenshot capture failed for %s: %s", tool["url"], exc)
        body = ab.insert_screenshots(body, shots, name, article_dir, settings["screenshots"].get("embed_full_page", False))
        try:
            first = next((Path(s["path"]) for s in shots if s["kind"] == "tool-interface"), None)
            make_cover(article["title"], name, first, article_dir / "screenshots" / COVER_NAME)
        except Exception:  # noqa: BLE001
            log.exception("Cover image failed; publishing without a cover")

        meta = {"title": article["title"], "subtitle": article["subtitle"], "description": article["meta_description"],
                "tags": article["tags"], "tool": name, "tool_url": tool["url"], "angle": angle,
                "focus_keyword": article.get("focus_keyword", ""), "yoast": article.get("yoast"), "readability": article.get("readability"),
                "generated_at": entry["created_at"], "words": word_count(body), "model": getattr(writer, "last_model", settings["gemini"]["model"])}
        article_md = ab.build_article_md(article, body, meta)
        a = settings["articles"]
        medium_md = ab.build_medium_md(article, body, a.get("ai_disclosure_text") if a.get("ai_disclosure", True) else None)
        problems = ab.check_article_format(article_md)
        if problems:
            raise RuntimeError("format check failed: " + "; ".join(problems))
        (article_dir / "article.md").write_text(article_md, encoding="utf-8")
        (article_dir / "medium.md").write_text(medium_md, encoding="utf-8")
        write_json(article_dir / "meta.json", {**meta, "links": link_report,
                                               "quality_warnings": article.get("quality_warnings", []),
                                               "screenshots": [{"file": Path(s["path"]).name, "alt": s["alt"]} for s in shots]})

        entry.update({"title": article["title"], "path": article_dir.relative_to(ARTICLES_DIR.parent).as_posix(),
                      "words": meta["words"], "screenshots": len(shots), "status": "generated",
                      "minhash": minhash(article["markdown"]), "tags": article["tags"]})

        if dry_run:
            entry["publish_reason"] = "dry run: publishing skipped"
        elif not publishers:
            entry["publish_reason"] = "no publishing destination enabled in settings"
        else:
            publish_entry(settings, entry, article["title"], article["meta_description"], article["tags"], body,
                          article_dir, publishers, links)

        rec = next((tools_db[k][tool["url"]] for k in ("tools", "site_articles", "other_pages")
                    if tool["url"] in tools_db.get(k, {})), None)
        if rec is not None:
            rec["last_article_date"] = entry["created_at"]
            rec["article_count"] = rec.get("article_count", 0) + 1
            rec["publication_status"] = "published" if entry["status"] == "published" else "article_generated"
        return entry
    except Exception as exc:  # noqa: BLE001
        log.exception("Article for %s failed: %s", name, exc)
        entry["error"] = str(exc)[:500]
        if article_dir and article_dir.exists() and not (article_dir / "article.md").exists():
            shutil.rmtree(article_dir, ignore_errors=True)
        return None
    finally:
        history["articles"].append(entry)


def publish_entry(settings, entry, title, description, tags, body, article_dir: Path, publishers, links) -> None:
    """Verify with the pre-publish checker, then publish; updates `entry` in place."""
    a = settings["articles"]
    disclosure = a.get("ai_disclosure_text") if a.get("ai_disclosure", True) else None
    host = urlparse(settings["site"]["base_url"]).netloc.lower()
    results, reasons, urls = {}, [], {}
    for dest, pub in publishers.items():
        extra: dict = {}
        if dest == "medium":
            res = pub.publish(title, (article_dir / "medium.md").read_text(encoding="utf-8"), tags, article_dir)
        else:
            body_out = body.strip() + (f"\n\n---\n\n*{disclosure}*\n" if disclosure else "\n")
            shots_dir = article_dir / "screenshots"
            has_images = shots_dir.exists() and any(shots_dir.iterdir())
            image_url = image_dir_url(settings, article_dir) if has_images and push_files(article_dir) else ""
            cover_url = f"{image_url}/screenshots/{COVER_NAME}" if image_url and (shots_dir / COVER_NAME).exists() else ""
            report = check_article(settings=settings, title=title, description=description, tags=devto_tags(tags),
                                   body=prepare_body(body_out, image_url), article_dir=article_dir, host=host,
                                   link_ok=links.verifier.verify, image_ok=lambda u: url_ok(u, want_image=True),
                                   cover_url=cover_url, own_titles=pub.my_titles(), disclosure=disclosure,
                                   previous=earlier_articles(article_dir), source_text=source_text_for(entry),
                                   focus_keyword=read_json(article_dir / "meta.json", {}).get("focus_keyword", ""))
            meta_path = article_dir / "meta.json"
            meta = read_json(meta_path, {})
            meta["prepublish_check"] = report.as_dict()
            write_json(meta_path, meta)
            if report.ok:
                res = pub.publish(title, body_out, tags, description, image_dir_url=image_url, main_image=cover_url)
            else:
                res = PublishResult(False, "check_failed", "pre-publish check failed: " + "; ".join(report.errors[:5]))
            extra = {"images": bool(image_url), "check_ok": report.ok}
        results[dest] = {"status": res.status, "url": res.url, "id": res.post_id, "reason": res.reason or None,
                         "publish_status": res.details.get("publishStatus"), **extra}
        if res.success:
            urls[dest] = res.url
        else:
            reasons.append(f"{dest}: {res.reason}")
            log.warning("Not published to %s: %s", dest, res.reason)
    entry["destinations"] = results
    entry["urls"] = urls
    entry["publish_reason"] = "; ".join(reasons) or None
    statuses = {r["status"] for r in results.values()}
    if any(r["status"] == "published" and r["publish_status"] in ("public", "unlisted") for r in results.values()):
        entry.update({"status": "published", "published_at": utc_now_iso()})
        if "medium" in urls:
            entry["medium_url"] = urls["medium"]
    elif urls:
        entry["status"] = "draft_created"
    elif "check_failed" in statuses:
        entry["status"] = "check_failed"
    elif "failed" in statuses:
        entry["status"] = "publish_failed"
    else:
        entry["status"] = "publish_unavailable"


def originality_problem(settings: dict, markdown_text: str, tool_url: str) -> str | None:
    """Reason to regenerate a draft that copies an earlier article or the Denwix page, else None."""
    from .prepublish_checker import copied_share, longest_shared_run, plain_words

    pl = settings.get("plagiarism", {})
    words = plain_words(markdown_text)
    for name, text in earlier_articles(ARTICLES_DIR / "__new__").items():
        other = plain_words(text)
        share = copied_share(words, other)
        if share > pl.get("max_overlap_own", 0.08):
            return f"{name} ({share:.0%} repeated phrases)"
        if longest_shared_run(words, other, pl.get("max_copied_run_words_own", 15)) >= pl.get("max_copied_run_words_own", 15):
            return f"{name} (a long passage repeated word for word)"
    src = plain_words(source_text_for({"tool_url": tool_url}))
    run = longest_shared_run(words, src, pl.get("max_copied_run_words", 12)) if src else 0
    if run >= pl.get("max_copied_run_words", 12):
        return f"the Denwix page ({run} words copied in a row)"
    if src and copied_share(words, src) > pl.get("max_overlap_site", 0.05):
        return "the Denwix page (too many repeated phrases)"
    return None


HTML_STYLE = 3  # bump to re-send earlier posts once (3: AI line removed off dev.to, ZyVOP drafts go live)


def restyle_full_posts(settings: dict, history: dict) -> None:
    """Re-send earlier full-article posts (platforms that allow editing) with the current HTML layout."""
    from .syndication import build_post, enabled_platforms

    platforms = {p.name: p for p in enabled_platforms(settings) if p.full_article and hasattr(p, "update")}
    a = settings["articles"]
    disclosure = a.get("ai_disclosure_text") if a.get("ai_disclosure", True) else None
    for e in history.get("articles", []):
        name = e.get("platform")
        dest = (e.get("destinations") or {}).get(name or "", {})
        if name not in platforms or e.get("status") != "published" or not dest.get("id") \
                or dest.get("style", 1) >= HTML_STYLE or not e.get("path"):
            continue
        article_dir = ARTICLES_DIR.parent / e["path"]
        if not (article_dir / "article.md").exists():
            continue
        meta = read_json(article_dir / "meta.json", {})
        image_url = image_dir_url(settings, article_dir) if (article_dir / "screenshots").exists() else ""
        body = prepare_body(article_body_from_file(article_dir), image_url)
        res = platforms[name].update(dest["id"], build_post(meta, body, "", image_url, None))
        dest["style"] = HTML_STYLE  # once, whatever happens: a failed edit leaves the live post as it is
        log.info("Restyled %s post %s: %s", name, dest.get("url"), "ok" if res.success else res.reason)


def safely(what: str, fn, *args) -> None:
    """Self-repair: a side task failing (a platform down, a network error) never stops the run;
    whatever was not done is picked up again on the next run."""
    try:
        fn(*args)
    except Exception:  # noqa: BLE001
        log.exception("%s failed; it will be retried on the next run", what)


def unique_draft(settings, writer, detector, tool, angle, related) -> dict:
    """A Gemini draft that is not a duplicate of, and does not copy from, any earlier article or the site."""
    for attempt in range(2):
        draft = writer.generate(tool, angle, related, detector.previous_titles())
        dup = (detector.duplicate_title(draft["title"]) or detector.duplicate_content(draft["markdown"])
               or originality_problem(settings, draft["markdown"], tool["url"]))
        if not dup:
            return draft
        log.warning("Draft '%s' too similar to '%s' (attempt %d)", draft["title"], dup, attempt + 1)
    raise RuntimeError("could not produce a non-duplicate article")


_WRITER: list = []


def lazy_writer(settings: dict):
    if not _WRITER:
        _WRITER.append(GeminiWriter(settings))
    return _WRITER[0]


def cross_post_recent(settings: dict, history: dict, tools_db: dict | None = None, links=None, detector=None,
                      get_writer=None, days: int = 7, variants: bool = True) -> None:
    """Share every article published on dev.to in the last `days` days on the enabled platforms.

    Full-article platforms each get their OWN article: Gemini writes a new piece about the same tool from a
    different angle, it passes the same originality and pre-publish checks, and only then goes out.
    Mastodon and Bluesky get a short post linking to the dev.to article. Failures retry on later runs."""
    from .syndication import build_post, enabled_platforms, gave_up, syndicate

    platforms = enabled_platforms(settings)
    if not platforms:
        return
    link_only = [p for p in platforms if not p.full_article]
    full = [p for p in platforms if p.full_article]
    budget = variant_budget(settings, len(full))
    a = settings["articles"]
    disclosure = a.get("ai_disclosure_text") if a.get("ai_disclosure", True) else None
    now = local_now(settings)
    pending: dict[str, list] = {p.name: [] for p in full}
    dev_closed = settings["publishing"].get("devto", {}).get("account_closed", False)
    for entry in reversed(list(history.get("articles", []))):  # newest first
        dev = (entry.get("destinations") or {}).get("devto") or {}
        when = parse_iso(entry.get("published_at") or entry.get("created_at"))
        if (entry.get("status") not in ("published", "publish_unavailable", "publish_failed") or entry.get("variant_of")
                or not entry.get("path") or not when or (now - when).days > days):
            continue
        article_dir = ARTICLES_DIR.parent / entry["path"]
        if not (article_dir / "article.md").exists():
            continue
        meta = read_json(article_dir / "meta.json", {})
        # The other platforms do not depend on dev.to: an article that passed the check but could not go live
        # there (key rejected, account closed) still counts. A closed account's links are never shared.
        if entry["status"] != "published" and not (meta.get("prepublish_check") or {}).get("ok"):
            continue
        dev_url = "" if dev_closed else (dev.get("url") or "")
        if link_only:
            image_url = image_dir_url(settings, article_dir) if dev.get("images") else ""
            cover = f"{image_url}/screenshots/{COVER_NAME}" if image_url and (article_dir / "screenshots" / COVER_NAME).exists() else ""
            body = prepare_body(article_body_from_file(article_dir), image_url)
            due = [p for p in link_only if rested(settings, history, p, now.date())]
            syndicate(entry, build_post(meta, body, dev_url, image_url, None, cover), due)
        if not full or not variants or tools_db is None or get_writer is None:
            continue
        for platform in full:
            rec = (entry.get("syndication") or {}).get(platform.name, {})
            if rec.get("status") != "published" and not gave_up(rec):
                pending[platform.name].append((entry, meta, platform))
    # Round-robin: one article per platform in turn, so every platform gets its share of the run's budget.
    jobs = []
    while any(pending.values()):
        for name in list(pending):
            if pending[name]:
                jobs.append(pending[name].pop(0))
    # Few posts per site (accounts that post daily get closed as spam): a site rests pace_days after each article,
    # and the one that has waited longest goes first.
    tz = now.tzinfo
    jobs = [j for j in jobs if rested(settings, history, j[2], now.date())]
    jobs.sort(key=lambda j: last_post_day(history, j[2].name, tz) or date.min)
    if jobs:
        log.info("Platform articles waiting: %d, this run writes up to %d", len(jobs), budget)
    for entry, meta, platform in jobs:
        if budget <= 0:
            return
        if not getattr(platform, "can_post_today", lambda: True)() or not rested(settings, history, platform, now.date()):
            continue  # daily limit of that platform reached: waits for tomorrow, costs no Gemini quota
        budget -= 1
        done = entry.setdefault("syndication", {})
        rec = done.get(platform.name, {})
        try:
            writer = get_writer()
            new = publish_variant(settings, entry, meta, platform, tools_db, links, detector, writer, history,
                                  None)  # AI line only on dev.to (its rules); ZyVOP gets ai_disclosure in frontmatter
        except Exception as exc:  # noqa: BLE001
            if "out of quota" in str(exc):
                log.warning("Gemini quota is used up; the remaining platform articles wait for the next run")
                return  # not counted as a try: quota is no fault of the article
            log.exception("Own article for %s failed", platform.name)
            new = {"status": "failed", "reason": f"{exc.__class__.__name__}: {str(exc)[:200]}"}
        done[platform.name] = {**new, "tries": rec.get("tries", 0) + 1, "at": utc_now_iso()}
        time.sleep(settings["gemini"].get("request_spacing_seconds", 20))


def publish_zyvop_drafts(settings: dict) -> None:
    """Make earlier ZyVOP drafts live (data/zyvop-drafts.json), within ZyVOP's daily public-post limit.
    Each is re-sent with its slug/id and status PUBLISHED; done ones leave the list."""
    from .syndication import ZyVOP, build_post, enabled_platforms

    from .common import DATA_DIR
    f = DATA_DIR / "zyvop-drafts.json"
    todo = read_json(f, [])
    z = next((p for p in enabled_platforms(settings) if p.name == "zyvop"), None)
    if not todo or z is None or z.status == "DRAFT":
        return
    left = []
    for d in todo:
        article_dir = ARTICLES_DIR.parent / d["path"]
        if not z.can_post_today() or not (article_dir / "article.md").exists():
            left.append(d)
            continue
        meta = read_json(article_dir / "meta.json", {})
        image_url = image_dir_url(settings, article_dir) if (article_dir / "screenshots").exists() else ""
        cover = f"{image_url}/screenshots/{COVER_NAME}" if image_url and (article_dir / "screenshots" / COVER_NAME).exists() else ""
        post = build_post(meta, prepare_body(article_body_from_file(article_dir), image_url), "", image_url, None, cover)
        res = z.publish(post, d.get("id", ""), d.get("slug", ""))
        log.info("ZyVOP draft %s -> %s %s", d.get("slug") or d.get("id"), res.status, res.url or res.reason)
        if not res.success:
            left.append(d)
        time.sleep(7)  # ZyVOP: 10 requests a minute
    write_json(f, left)


def variant_budget(settings: dict, platforms: int) -> int:
    """How many platform articles one run may write, worked out from the Gemini quota.

    Daily requests = keys x requests_per_key_per_day. Today's dev.to articles come first; what is left is
    shared by the runs of the day. A number in max_new_articles_per_run overrides this."""
    syn = settings["publishing"].get("syndication", {})
    fixed = syn.get("max_new_articles_per_run", "auto")
    if isinstance(fixed, int):
        return fixed
    g = settings["gemini"]
    keys = sum(1 for n in ["GEMINI_API_KEY"] + [f"GEMINI_API_KEY_{i}" for i in range(2, 10)] if os.environ.get(n))
    per_article = max(1, int(g.get("requests_per_article", 5)))
    articles_per_day = max(1, keys) * int(g.get("requests_per_key_per_day", 20)) // per_article
    devto = int(settings["articles"].get("per_day_max", 3))
    runs = max(1, int(settings["schedule"].get("runs_per_day", 3)))
    need = devto * platforms  # every platform gets one article per dev.to article
    return max(1, -(-min(need, max(0, articles_per_day - devto)) // runs))


def ease_of(markdown: str, settings: dict) -> float:
    """Flesch Reading Ease as denwix.com/readability-score-checker shows it; 0 when it cannot be scored."""
    rd = readability_score(markdown, settings)
    return float(rd.get("ease", 0)) if rd and rd.get("ok") else 0.0


def publish_variant(settings, entry, meta, platform, tools_db, links, detector, writer, history, disclosure) -> dict:
    """Write, check and publish a new article about the same tool for one platform."""
    from .syndication import build_post

    tool = next((tools_db[k][entry["tool_url"]] for k in ("tools", "site_articles", "other_pages")
                 if entry["tool_url"] in tools_db.get(k, {})), None)
    if tool is None:
        raise RuntimeError("tool no longer in the site scan")
    used = {entry.get("angle")} | {h.get("angle") for h in history["articles"] if h.get("variant_of") == entry.get("id")}
    angles = [x for x in settings["articles"]["angles"] if x not in used] or settings["articles"]["angles"]
    angle = random.choice(angles)
    log.info("=== Own %s article for %s | angle: %s", platform.name, tool["name"], angle)
    article = unique_draft(settings, writer, detector, tool, angle, links.related_tools(tool))
    min_ease = getattr(platform, "min_ease", 0)  # platforms where a low readability score blocks the post
    for _ in range(2):  # extra rewrite rounds, only for those platforms
        if min_ease and ease_of(article["markdown"], settings) < min_ease and hasattr(writer, "improve_readability"):
            article = writer.improve_readability(article)
    body, link_report = links.process(article["markdown"], tool)

    src_dir = ARTICLES_DIR.parent / entry["path"]
    new_dir = src_dir.parent / f"{local_now(settings):%Y-%m-%d}-{slugify(article['title'], 60)}"
    if new_dir.exists():
        new_dir = new_dir.with_name(new_dir.name + "-" + platform.name)
    (new_dir / "screenshots").mkdir(parents=True, exist_ok=True)
    shots = []
    for s in meta.get("screenshots", []):
        src = src_dir / "screenshots" / s["file"]
        if src.exists():
            shutil.copy2(src, new_dir / "screenshots" / s["file"])
            shots.append({"kind": Path(s["file"]).stem, "path": new_dir / "screenshots" / s["file"], "alt": s["alt"]})
    body = ab.insert_screenshots(body, shots, tool["name"], new_dir, settings["screenshots"].get("embed_full_page", False))
    if (new_dir / "screenshots" / "tool-interface.png").exists():
        make_cover(article["title"], tool["name"], new_dir / "screenshots" / "tool-interface.png",
                   new_dir / "screenshots" / COVER_NAME)
    vmeta = {"title": article["title"], "subtitle": article["subtitle"], "description": article["meta_description"],
             "tags": article["tags"], "tool": tool["name"], "tool_url": tool["url"], "angle": angle,
             "focus_keyword": article.get("focus_keyword", ""), "yoast": article.get("yoast"), "readability": article.get("readability"),
             "generated_at": utc_now_iso(), "words": word_count(body), "platform": platform.name,
             "variant_of": entry.get("path"), "model": getattr(writer, "last_model", ""),
             "links": link_report, "screenshots": meta.get("screenshots", [])}
    article_md = ab.build_article_md(article, body, vmeta)
    problems = ab.check_article_format(article_md)
    if problems:
        raise RuntimeError("format check failed: " + "; ".join(problems))
    (new_dir / "article.md").write_text(article_md, encoding="utf-8")
    write_json(new_dir / "meta.json", vmeta)

    image_url = image_dir_url(settings, new_dir) if push_files(new_dir) else ""
    cover = f"{image_url}/screenshots/{COVER_NAME}" if image_url and (new_dir / "screenshots" / COVER_NAME).exists() else ""
    post = build_post(vmeta, prepare_body(body, image_url), "", image_url, disclosure, cover)
    host = urlparse(settings["site"]["base_url"]).netloc.lower()
    report = check_article(settings=settings, title=post["title"], description=post["description"], tags=post["tags"],
                           body=post["markdown"], article_dir=new_dir, host=host, link_ok=links.verifier.verify,
                           image_ok=lambda u: url_ok(u, want_image=True), cover_url=cover, own_titles=[],
                           disclosure=disclosure, previous=earlier_articles(new_dir),
                           source_text=source_text_for(entry), focus_keyword=vmeta["focus_keyword"])
    if min_ease:
        ease = ease_of(post["markdown"], settings)  # the final text, exactly as it would be posted
        if ease < min_ease:
            report.errors.append(f"readability {ease:.1f} is below {min_ease}, required on {platform.name}")
    vmeta["prepublish_check"] = report.as_dict()
    write_json(new_dir / "meta.json", vmeta)
    if report.ok:
        res = platform.publish(post)
    else:
        res = PublishResult(False, "check_failed", "pre-publish check failed: " + "; ".join(report.errors[:5]))
    status = "published" if res.success else "variant_failed"
    history["articles"].append({
        "id": uuid.uuid4().hex[:12], "tool_url": tool["url"], "tool_name": tool["name"], "angle": angle,
        "created_at": utc_now_iso(), "published_at": utc_now_iso() if res.success else None, "status": status,
        "dry_run": False, "title": article["title"], "path": new_dir.relative_to(ARTICLES_DIR.parent).as_posix(),
        "words": vmeta["words"], "screenshots": len(shots), "tags": article["tags"], "minhash": minhash(article["markdown"]),
        "variant_of": entry.get("id"), "platform": platform.name,
        "destinations": {platform.name: {"status": res.status, "url": res.url, "id": res.post_id, "reason": res.reason or None, "style": HTML_STYLE}},
        "urls": {platform.name: res.url} if res.success else {}})
    push_files(new_dir)
    if res.success:
        log.info("Own article on %s: %s", platform.name, res.url)
    else:
        log.warning("Own article for %s not published: %s", platform.name, res.reason)
    return {"status": res.status, "url": res.url, "id": res.post_id, "reason": res.reason or None,
            "path": new_dir.relative_to(ARTICLES_DIR.parent).as_posix()}


def earlier_articles(article_dir: Path) -> dict[str, str]:
    """Body text of every other article in the repo, for the originality check."""
    texts = {}
    for md in ARTICLES_DIR.glob("*/*/article.md"):
        if md.parent.resolve() != article_dir.resolve():
            texts[md.parent.name] = article_body_from_file(md.parent)
    return texts


def source_text_for(entry: dict) -> str:
    """The scanned text of the Denwix page the article is about."""
    db = read_json(TOOLS_PATH, {})
    for bucket in ("tools", "site_articles", "other_pages"):
        rec = db.get(bucket, {}).get(entry.get("tool_url", ""))
        if rec:
            parts = [rec.get("summary", ""), rec.get("description", ""), rec.get("meta_description", "")]
            parts += rec.get("features", []) or []
            return "\n".join(p for p in parts if isinstance(p, str))
    return ""


def article_body_from_file(article_dir: Path) -> str:
    text = (article_dir / "article.md").read_text(encoding="utf-8").split("---", 2)[2]
    text = re.sub(r"!\[[^\]]*\]\(data:[^)]*\)\s*", "", text)  # self-repair: inline data: images block the check
    return re.sub(r"^\s*# [^\n]*\n+\*[^\n]*\*\n+", "", text.lstrip(), count=1)


def retry_unpublished(settings, history, publishers, links, max_retries: int = 3) -> None:
    """Self-repair: publish recent articles whose earlier publish or check failed."""
    now = local_now(settings)
    for entry in history.get("articles", []):
        if (entry.get("status") not in ("publish_failed", "check_failed", "publish_unavailable") or entry.get("dry_run")
                or entry.get("variant_of")):
            continue
        created = parse_iso(entry.get("created_at"))
        if not created or (now - created).days > 7 or not entry.get("path"):
            continue
        if entry.get("retries", 0) >= max_retries:  # rest 2 days, then try again (never give up for good)
            last = parse_iso(entry.get("retry_at"))
            if last and (now - last).total_seconds() < 48 * 3600:
                continue
            entry["retries"] = 0
        article_dir = ARTICLES_DIR.parent / entry["path"]
        if not (article_dir / "article.md").exists():
            continue
        entry["retries"] = entry.get("retries", 0) + 1
        entry["retry_at"] = utc_now_iso()
        meta = read_json(article_dir / "meta.json", {})
        log.info("Self-repair: retrying publish of '%s' (attempt %d)", entry.get("title"), entry["retries"])
        try:
            publish_entry(settings, entry, meta.get("title", entry.get("title", "")), meta.get("description", ""),
                          meta.get("tags", entry.get("tags", [])), article_body_from_file(article_dir), article_dir,
                          publishers, links)
        except Exception:  # noqa: BLE001
            log.exception("Retry failed")


def image_dir_url(settings: dict, article_dir: Path) -> str:
    base = settings["publishing"].get("devto", {}).get("image_base_url", "").rstrip("/")
    if not base:
        return ""
    return f"{base}/{article_dir.relative_to(ARTICLES_DIR.parent).as_posix()}"


def push_files(article_dir: Path) -> bool:
    """Commit and push one article folder so its screenshots have public URLs before publishing."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return False
    rel = article_dir.relative_to(ARTICLES_DIR.parent).as_posix()

    def git(*cmd) -> bool:
        res = subprocess.run(["git", *cmd], cwd=ARTICLES_DIR.parent, capture_output=True, text=True)
        if res.returncode:
            log.warning("git %s failed: %s", cmd[0], (res.stderr or res.stdout).strip()[:300])
        return res.returncode == 0

    if not (git("add", rel) and git("commit", "-q", "-m", f"Article files: {article_dir.name}")):
        return False
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    for attempt in range(3):
        if git("pull", "-q", "--rebase", "--autostash", "origin", branch) and git("push", "-q", "origin", f"HEAD:{branch}"):
            time.sleep(5)  # give raw.githubusercontent.com a moment
            return True
        time.sleep(10 * (attempt + 1))
    return False


def refresh_devto_images(settings: dict) -> int:
    history = read_json(HISTORY_PATH, {"articles": []})
    pub = DevtoPublisher(settings)
    a = settings["articles"]
    disclosure = a.get("ai_disclosure_text") if a.get("ai_disclosure", True) else None
    fixed = 0
    for entry in history.get("articles", []):
        dev = (entry.get("destinations") or {}).get("devto") or {}
        if dev.get("status") != "published" or not dev.get("id") or not entry.get("path"):
            continue
        article_dir = ARTICLES_DIR.parent / entry["path"]
        md_file = article_dir / "article.md"
        if not md_file.exists() or not (article_dir / "screenshots").exists():
            continue
        shots = article_dir / "screenshots"
        if not (shots / COVER_NAME).exists() and (shots / "tool-interface.png").exists():
            meta = read_json(article_dir / "meta.json", {})
            make_cover(meta.get("title", entry.get("title", "")), meta.get("tool", entry.get("tool_name", "")),
                       shots / "tool-interface.png", shots / COVER_NAME)
            (shots / "cover.png").unlink(missing_ok=True)
            push_files(article_dir)
        cover = f"{image_dir_url(settings, article_dir)}/screenshots/{COVER_NAME}" if (shots / COVER_NAME).exists() else ""
        body = article_body_from_file(article_dir).strip() + (f"\n\n---\n\n*{disclosure}*\n" if disclosure else "\n")
        digest = hashlib.sha256((body + cover).encode("utf-8")).hexdigest()[:16]
        if dev.get("images") and dev.get("body_hash") == digest:
            continue  # live post already matches the article in the repo
        res = pub.update_body(dev["id"], body, image_dir_url(settings, article_dir), main_image=cover)
        if res.success:
            dev["images"] = True
            dev["body_hash"] = digest
            dev["checked_hash"] = True
            fixed += 1
            log.info("Synced dev.to post with the repo article: %s", res.url)
        else:
            log.error("Could not update %s: %s", dev.get("url"), res.reason)
    write_json(HISTORY_PATH, history)
    step_summary(["### dev.to image refresh", "", f"Posts updated: {fixed}"])
    return 0


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()
