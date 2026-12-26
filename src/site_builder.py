"""Build the static GitHub Pages blog from published articles.

Only articles that went live on dev.to (or passed the pre-publish check) are listed, so the blog never
shows a draft that failed verification. Output: site/ with index, one page per post, feed.xml,
sitemap.xml and robots.txt.
"""
from __future__ import annotations

import html
import json
import logging
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import markdown

from .cover_image import COVER_NAME

from .common import ARTICLES_DIR, HISTORY_PATH, ROOT, load_settings, read_json, word_count

log = logging.getLogger("site")

SITE_DIR = ROOT / "site"

CSS = """
:root{--ink:#0f172a;--muted:#475569;--line:#e2e8f0;--brand:#1d4ed8;--soft:#f1f5f9;--accent:#f59e0b}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;font:18px/1.7 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--ink);background:#fff}
a{color:var(--brand)}a:hover{text-decoration:none}
.top{background:#0b1220;color:#fff}.top .in{display:flex;align-items:center;justify-content:space-between;gap:16px}
.top a{color:#fff;text-decoration:none;font-weight:700}.top nav a{font-weight:500;margin-left:20px;opacity:.9}
.in{max-width:780px;margin:0 auto;padding:18px 24px}
.hero{background:linear-gradient(135deg,#0f1f4d,#1d4ed8);color:#fff}.hero .in{padding:56px 24px}
.hero h1{margin:0 0 10px;font-size:40px;line-height:1.2}.hero p{margin:0;opacity:.9}
.list{list-style:none;margin:0;padding:0}.card{display:grid;grid-template-columns:240px 1fr;gap:20px;
padding:24px 0;border-bottom:1px solid var(--line)}.card img{width:100%;height:auto;border-radius:10px;border:1px solid var(--line)}
.card h2{margin:0 0 6px;font-size:22px;line-height:1.3}.card h2 a{color:var(--ink);text-decoration:none}
.card h2 a:hover{color:var(--brand)}.meta{color:var(--muted);font-size:15px}.card p{margin:6px 0 0;color:var(--muted);font-size:16px}
article h1{font-size:38px;line-height:1.2;margin:8px 0 10px}.sub{font-size:20px;color:var(--muted);margin:0 0 14px}
.cover{width:100%;height:auto;border-radius:12px;margin:18px 0 6px;border:1px solid var(--line)}
article h2{font-size:27px;line-height:1.3;margin:44px 0 12px}article h3{font-size:21px;margin:30px 0 8px}
article img{max-width:100%;height:auto;border-radius:10px;border:1px solid var(--line);display:block;margin:26px auto 6px}
article img+em,article p>em:only-child{display:block;text-align:center;color:var(--muted);font-size:15px}
table{width:100%;border-collapse:collapse;margin:22px 0;font-size:16px;display:block;overflow-x:auto}
th,td{border:1px solid var(--line);padding:10px 12px;text-align:left;vertical-align:top}th{background:var(--soft)}
code{background:var(--soft);padding:2px 6px;border-radius:5px;font-size:.9em}
pre{background:#0b1220;color:#e2e8f0;padding:16px;border-radius:10px;overflow-x:auto}pre code{background:none;padding:0}
blockquote{margin:20px 0;padding:4px 18px;border-left:4px solid var(--accent);background:#fffbeb}
.cta{margin:40px 0;padding:22px;border-radius:12px;background:var(--soft);border:1px solid var(--line)}
.note{color:var(--muted);font-size:15px;border-top:1px solid var(--line);margin-top:40px;padding-top:16px}
footer{border-top:1px solid var(--line);margin-top:56px}footer .in{color:var(--muted);font-size:15px}
@media (max-width:640px){body{font-size:17px}.card{grid-template-columns:1fr}.hero h1,article h1{font-size:30px}
article h2{font-size:23px}.top nav a{margin-left:12px}}
"""


def esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def page(title: str, description: str, url: str, body: str, settings: dict, extra_head: str = "",
         image: str = "", og_type: str = "website") -> str:
    blog = settings["blog"]
    og_image = f'<meta property="og:image" content="{esc(image)}">\n<meta name="twitter:card" content="summary_large_image">' if image else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(url)}">
<link rel="alternate" type="application/rss+xml" title="{esc(blog['title'])}" href="{esc(blog['url'])}feed.xml">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(url)}">
{og_image}
{extra_head}
<style>{CSS}</style>
</head>
<body>
<header class="top"><div class="in"><a href="{esc(blog['url'])}">{esc(blog['title'])}</a>
<nav><a href="{esc(blog['url'])}">Articles</a><a href="{esc(settings['site']['base_url'])}">Free tools</a></nav></div></header>
{body}
<footer><div class="in">Guides to the free online tools on <a href="{esc(settings['site']['base_url'])}">Denwix.com</a>.
<a href="{esc(blog['url'])}feed.xml">RSS</a></div></footer>
</body>
</html>
"""


def published_posts(settings: dict) -> list[dict]:
    history = read_json(HISTORY_PATH, {"articles": []})
    posts, seen = [], set()
    for entry in history.get("articles", []):
        path = entry.get("path")
        if not path or entry.get("dry_run") or path in seen:
            continue
        article_dir = ROOT / path
        meta = read_json(article_dir / "meta.json", {})
        check = meta.get("prepublish_check") or {}
        if entry.get("status") != "published" and not check.get("ok"):
            continue
        if not (article_dir / "article.md").exists():
            continue
        seen.add(path)
        posts.append({"dir": article_dir, "meta": meta, "entry": entry,
                      "slug": article_dir.name[11:] or article_dir.name,
                      "date": (entry.get("published_at") or entry.get("created_at") or "")[:10]})
    posts.sort(key=lambda p: p["entry"].get("published_at") or p["entry"].get("created_at") or "", reverse=True)
    return posts


def body_markdown(article_dir: Path) -> str:
    text = (article_dir / "article.md").read_text(encoding="utf-8").split("---", 2)[2]
    return re.sub(r"^\s*# [^\n]*\n+\*[^\n]*\*\n+", "", text.lstrip(), count=1)


def render_markdown(md_text: str) -> str:
    from .syndication import fix_lists

    out = markdown.markdown(fix_lists(md_text), extensions=["tables", "fenced_code", "sane_lists"], output_format="html")
    # Links to other sites open in a new tab.
    return re.sub(r'<a href="(https?://[^"]+)"', r'<a href="\1" rel="noopener" target="_blank"', out)


def build(settings: dict | None = None, out_dir: Path = SITE_DIR) -> int:
    settings = settings or load_settings()
    blog = settings["blog"]
    base = blog["url"].rstrip("/") + "/"
    a = settings["articles"]
    disclosure = a.get("ai_disclosure_text") if a.get("ai_disclosure", True) else None
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "posts").mkdir(parents=True)
    posts = published_posts(settings)

    cards = []
    for post in posts:
        meta, slug = post["meta"], post["slug"]
        url = f"{base}posts/{slug}/"
        # The same text is on dev.to; point search engines at that copy so it never counts as duplicate content.
        dests = post["entry"].get("destinations") or {}
        if settings["publishing"].get("devto", {}).get("account_closed"):
            dests = {k: v for k, v in dests.items() if k != "devto"}  # those pages answer 404: never a canonical
        live_urls = [d.get("url") for d in ([dests.get("devto") or {}] + list(dests.values())) if d.get("url")]
        canonical = live_urls[0] if live_urls else url
        dest = out_dir / "posts" / slug
        dest.mkdir(parents=True)
        shots = post["dir"] / "screenshots"
        if shots.exists():
            shutil.copytree(shots, dest / "screenshots")
        has_cover = (dest / "screenshots" / COVER_NAME).exists()
        cover_url = f"{url}screenshots/{COVER_NAME}" if has_cover else ""
        content = render_markdown(body_markdown(post["dir"]))
        tool_url = meta.get("tool_url", settings["site"]["base_url"])
        tool = meta.get("tool", "this tool")
        ld = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": meta.get("title", ""),
              "description": meta.get("description", ""), "datePublished": post["date"], "dateModified": post["date"],
              "mainEntityOfPage": url, "author": {"@type": "Organization", "name": "Denwix", "url": settings["site"]["base_url"]},
              "publisher": {"@type": "Organization", "name": "Denwix", "url": settings["site"]["base_url"]},
              "keywords": ", ".join(meta.get("tags", [])), "wordCount": word_count(body_markdown(post["dir"]))}
        if cover_url:
            ld["image"] = cover_url
        body = f"""<main class="in"><article>
<p class="meta">{esc(post['date'])} · {esc(tool)}</p>
<h1>{esc(meta.get('title', ''))}</h1>
<p class="sub">{esc(meta.get('subtitle', ''))}</p>
{f'<img class="cover" src="screenshots/{COVER_NAME}" width="1000" height="420" alt="{esc(meta.get("title", ""))}">' if has_cover else ''}
{content}
<div class="cta"><strong>Try it yourself:</strong> <a href="{esc(tool_url)}">{esc(tool)} on Denwix</a>. It is free and runs in your browser.</div>
{f'<p class="note"><em>{esc(disclosure)}</em></p>' if disclosure else ''}
</article></main>"""
        head = f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>'
        (dest / "index.html").write_text(page(f"{meta.get('title', '')} | {blog['title']}", meta.get("description", ""),
                                              canonical, body, settings, head, cover_url, "article"), encoding="utf-8")
        thumb = f'<a href="posts/{slug}/"><img src="posts/{slug}/screenshots/{COVER_NAME}" width="1000" height="420" alt="" loading="lazy"></a>' if has_cover else "<span></span>"
        cards.append(f"""<li class="card">{thumb}<div><h2><a href="posts/{slug}/">{esc(meta.get('title', ''))}</a></h2>
<div class="meta">{esc(post['date'])} · {esc(tool)}</div><p>{esc(meta.get('description', ''))}</p></div></li>""")

    index_body = f"""<section class="hero"><div class="in"><h1>{esc(blog['title'])}</h1><p>{esc(blog['description'])}</p></div></section>
<main class="in"><ul class="list">{''.join(cards) or '<li>No articles yet.</li>'}</ul></main>"""
    (out_dir / "index.html").write_text(page(blog["title"], blog["description"], base, index_body, settings), encoding="utf-8")

    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    items = "".join(
        f"<item><title>{esc(p['meta'].get('title', ''))}</title><link>{base}posts/{p['slug']}/</link>"
        f"<guid>{base}posts/{p['slug']}/</guid><description>{esc(p['meta'].get('description', ''))}</description>"
        f"<pubDate>{datetime.fromisoformat(p['date']).strftime('%a, %d %b %Y 00:00:00 +0000') if p['date'] else now}</pubDate></item>"
        for p in posts[:30])
    (out_dir / "feed.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{esc(blog["title"])}</title>'
        f'<link>{base}</link><description>{esc(blog["description"])}</description><lastBuildDate>{now}</lastBuildDate>'
        f'{items}</channel></rss>', encoding="utf-8")
    urls = [base] + [f"{base}posts/{p['slug']}/" for p in posts]
    (out_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>", encoding="utf-8")
    (out_dir / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}sitemap.xml\n", encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    static = Path(__file__).resolve().parent.parent / "static"
    if static.is_dir():  # helper pages (not in the sitemap), e.g. wp-token/
        shutil.copytree(static, out_dir, dirs_exist_ok=True)
    log.info("Blog built: %d posts", len(posts))
    print(f"Blog built: {len(posts)} posts")
    return len(posts)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    build()
    sys.exit(0)
