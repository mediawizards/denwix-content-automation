"""The Denwix Guides blog on Wix hosting: our own pages, built here and uploaded as one ZIP.

Wix serves static files at a *.wix-site-host.com address (headless site). Each upload replaces the whole site, so
the site is always rebuilt from data/wix/posts/*.json. Wix writes robots.txt and sitemap.xml itself from
_wix/pages.json. It serves files, not folders: every page is a .html file in the root. Limit: 20 MiB per site.
"""
from __future__ import annotations

import html
import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

import markdown as md_lib
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont

from .common import DATA_DIR, ROOT

NAME = "Denwix Guides"
TAGLINE = "Clear, step-by-step guides to free online tools"
INTRO = ("Learn how to use each tool on Denwix.com, fix common problems and get a clean result the first time. "
         "Every guide is short and free to read.")
HOME_TITLE = "Denwix Guides: How to Use Free Online Tools"
HOME_DESC = "Short, step-by-step guides to free online tools for SEO, code, images, text and networks. Learn how each tool works and fix common problems fast."
MAIN = "https://denwix.com/"
STORE = DATA_DIR / "wix"
BUDGET = 17 * 1024 * 1024  # Wix allows 20 MiB for all files; older pictures then come from GitHub

CATEGORIES = [  # slug, name, colours of the cover, line on the category page, words in the tool address or name
    ("seo", "SEO", ("#0b3b8c", "#2f7df6"), "Guides to checking pages, links, titles and rankings.",
     "seo|serp|meta|keyword|sitemap|robots|backlink|schema|redirect|canonical|crawler|rank|og-|open-graph|broken|link|index|utm|cpm|ads"),
    ("images", "Images", ("#7a2e0e", "#f0743e"), "Guides to converting, resizing and making pictures.",
     "image|jpg|png|webp|gif|avif|heic|svg|favicon|photo|picture|qr|color|colour|contrast|ascii|gradient|screenshot"),
    ("network", "Network and security", ("#064e4a", "#14a394"), "Guides to IP addresses, DNS, passwords and safe browsing.",
     "ip-|ip address|dns|whois|proxy|port|ssl|password|hash|md5|sha|encrypt|user-agent|http|ping|mac-|vpn|security|headers"),
    ("audio-video", "Audio and video", ("#6b1240", "#d94682"), "Guides to microphones, cameras, sound and speech.",
     "audio|video|mic|webcam|camera|speech|voice|sound|decibel|mp3|wav|noise|youtube|tone"),
    ("text", "Text and writing", ("#3d1d80", "#8656ee"), "Guides to checking, comparing and cleaning up text.",
     "text|word|character|plagiarism|readab|grammar|diff|case|lorem|paste|typing|summar|sentence|slug|emoji"),
    ("developer", "Developer tools", ("#111c33", "#4a628f"), "Guides to formatting, testing and converting code.",
     "json|css|html|javascript|js|php|sql|xml|yaml|regex|base64|minif|format|code|cron|gzip|uuid|api|url|htaccess|hex|binary|timestamp"),
    ("everyday", "Everyday tools", ("#14532d", "#2ba85a"), "Guides to calculators, units, dates and daily jobs.", ""),
]


def category(tool: str, tool_url: str) -> tuple:
    where = f"{tool_url.rstrip('/').rsplit('/', 1)[-1]} {tool}".lower()
    for c in CATEGORIES[:-1]:
        if re.search(rf"(?<![a-z])(?:{c[4]})", where):
            return c
    return CATEGORIES[-1]


def esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def nice_date(iso: str) -> str:
    d = datetime.fromisoformat(iso[:10])
    return f"{d:%B} {d.day}, {d.year}"


CSS = """
:root{--ink:#0d1b33;--text:#2b3a52;--muted:#55637a;--line:#dfe5ee;--soft:#f4f7fb;--brand:#1558d6;--deep:#0a1f44}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%;scroll-behavior:smooth;scroll-padding-top:88px}
body{margin:0;font:400 17px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;color:var(--text);background:#fff}
a{color:var(--brand)}img{max-width:100%;height:auto;display:block}
h1,h2,h3{color:var(--ink);line-height:1.22;letter-spacing:-.018em;text-wrap:balance}
:focus-visible{outline:3px solid #f5a524;outline-offset:3px;border-radius:4px}
.w{max-width:1160px;margin:0 auto;padding:0 24px}
.skip{position:absolute;left:-999px;top:8px;background:#fff;padding:10px 16px;z-index:9}.skip:focus{left:16px}
.top{position:sticky;top:0;z-index:5;background:#fff;border-bottom:1px solid var(--line)}
.top .w{display:flex;align-items:center;gap:24px;min-height:68px}
.logo{display:flex;align-items:center;gap:10px;font-weight:700;font-size:19px;color:var(--ink);text-decoration:none;white-space:nowrap}
.top nav{display:flex;gap:4px;margin-left:auto;align-items:center}
.top nav a{color:var(--text);text-decoration:none;font-size:16px;padding:10px 12px;border-radius:8px}
.top nav a:hover{background:var(--soft);color:var(--ink)}.top nav .btn{margin-left:8px}
.btn,.top nav .btn{display:inline-block;background:var(--brand);color:#fff;text-decoration:none;font-weight:600;padding:11px 20px;border-radius:9px}
.btn:hover,.top nav .btn:hover{background:#0f47b0;color:#fff}
.hero{background:var(--deep);color:#d5e0f4}.hero .w{padding-top:72px;padding-bottom:72px}
.hero .w{display:grid;grid-template-columns:1.05fr 1fr;gap:56px;align-items:center}.nb{white-space:nowrap}
.hero h1{color:#fff;font-size:clamp(34px,4.4vw,50px);margin:0 0 16px}
.hero p{font-size:19px;margin:0;max-width:52ch}
.new{color:#d5e0f4}.new .pic{border:0;margin-bottom:16px}.new h2{color:#fff;font-size:22px;margin:4px 0 6px}.new h2 a{color:inherit;text-decoration:none}.new h2 a:hover{text-decoration:underline}
.new .tag{color:#a9c6ff}.new .meta{color:#b4c4e2}
.chips{display:flex;flex-wrap:wrap;gap:10px;margin:28px 0 0;padding:0;list-style:none}
.chips a{display:block;color:#fff;text-decoration:none;border:1px solid #4c6799;border-radius:99px;padding:7px 16px;font-size:15px}
.chips a:hover{background:#fff;color:var(--ink);border-color:#fff}
.sec{padding-top:56px}.sec>h2,.more h2{font-size:28px;margin:0 0 24px}
.card h3 a{color:inherit;text-decoration:none}.card h3 a:hover{color:var(--brand)}
.pic{border-radius:14px;overflow:hidden;border:1px solid var(--line);display:block;background:var(--soft)}
.pic img{width:100%;aspect-ratio:1200/630;object-fit:cover}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:36px 28px}
.card h3{font-size:20px;margin:8px 0 8px}.card p{margin:0 0 10px;font-size:16px}.card .pic{margin-bottom:16px}
.tag{font-size:14px;font-weight:600;color:var(--brand);text-decoration:none}.tag:hover{text-decoration:underline}
.meta{color:var(--muted);font-size:15px}
.crumb{font-size:15px;color:var(--muted);padding:28px 0 0}.crumb a{color:var(--muted)}
.head{max-width:820px;padding:16px 0 24px}.head h1{font-size:clamp(31px,4.4vw,46px);margin:0 0 14px}
.head .sub{font-size:20px;line-height:1.55;margin:0 0 16px}
.body{display:grid;grid-template-columns:minmax(0,720px) 280px;gap:64px;justify-content:space-between;padding-top:4px}
.toc{position:sticky;top:96px;font-size:15px;line-height:1.45}.toc b{color:var(--ink);display:block;margin-bottom:10px}
.toc ol{list-style:none;margin:0;padding:0;border-left:2px solid var(--line)}
.toc a{display:block;color:var(--muted);text-decoration:none;padding:6px 0 6px 16px}.toc a:hover{color:var(--brand)}
.art>:first-child{margin-top:0}.art h2{font-size:28px;margin:48px 0 14px}.art h3{font-size:21px;margin:32px 0 8px}
.art p,.art ul,.art ol{margin:0 0 20px}.art li{margin-bottom:8px}.art li::marker{color:var(--brand)}
.art figure{margin:32px 0}.art figure img{border:1px solid var(--line);border-radius:12px}
figcaption{font-size:15px;color:var(--muted);margin-top:10px}
.key{background:var(--soft);border-radius:14px;padding:24px 28px;margin:0 0 32px}.key p{margin:0 0 10px;color:var(--ink);font-size:18px}
.key ul{margin:0;padding-left:20px}.key li:last-child{margin:0}
.tbl{overflow-x:auto;margin:28px 0;border:1px solid var(--line);border-radius:12px}
table{border-collapse:collapse;width:100%;font-size:16px;line-height:1.5}th,td{padding:12px 16px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line)}
th{background:var(--soft);color:var(--ink)}tr:last-child td{border-bottom:0}
code{background:#eaf0f9;color:var(--ink);padding:2px 6px;border-radius:5px;font:.9em/1.5 ui-monospace,SFMono-Regular,Consolas,Menlo,monospace;overflow-wrap:anywhere}
pre{background:var(--deep);color:#e4ecfa;padding:20px;border-radius:12px;overflow-x:auto;margin:0 0 24px}
pre code{background:none;color:inherit;padding:0;overflow-wrap:normal}
blockquote{margin:0 0 24px;padding:16px 24px;background:var(--soft);border-radius:12px}blockquote p:last-child{margin:0}
.cta{background:var(--deep);color:#d5e0f4;border-radius:16px;padding:32px;margin:48px 0 0}
.cta h2{color:#fff;font-size:25px;margin:0 0 8px}.cta p{margin:0 0 20px}.cta .btn{background:#fff;color:var(--ink)}.cta .btn:hover{background:#dbe7ff;color:var(--ink)}
.more{border-top:1px solid var(--line);margin-top:64px;padding-top:48px}
.prose{max-width:720px;padding-top:32px}.prose h2{font-size:26px;margin:36px 0 10px}
footer{background:var(--soft);margin-top:80px;padding:44px 0;font-size:16px}
footer .w{display:flex;flex-wrap:wrap;gap:20px 48px;justify-content:space-between}
footer p{margin:8px 0 0;max-width:46ch}footer ul{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:4px 22px}
footer li a{color:var(--text);display:inline-block;padding:6px 0}
@media(max-width:960px){.body{grid-template-columns:minmax(0,1fr);gap:32px}.toc{position:static;order:-1;background:var(--soft);border-radius:12px;padding:20px 24px}
.toc ol{border:0}.toc a{padding-left:0}.grid{grid-template-columns:repeat(2,1fr)}.hero .w{grid-template-columns:1fr;gap:40px}}
@media(max-width:640px){.w{padding:0 18px}.grid{grid-template-columns:1fr}.hero .w{padding-top:48px;padding-bottom:48px}.top .w{gap:8px;min-height:60px}
.top nav a:not(.btn){display:none}.sec{padding-top:44px}.art h2{font-size:25px}.key,.cta{padding:22px 20px}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
"""
LOGO = ('<svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#1558d6"/>'
        '<path d="M10 8h6a8 8 0 0 1 0 16h-6z" fill="none" stroke="#fff" stroke-width="3.4" stroke-linejoin="round"/></svg>')
ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#1558d6"/>'
        '<path d="M10 8h6a8 8 0 0 1 0 16h-6z" fill="none" stroke="#fff" stroke-width="3.4" stroke-linejoin="round"/></svg>')


def shell(base: str, path: str, title: str, desc: str, body: str, ld: list, image: str = "", kind: str = "website",
          extra: str = "") -> str:
    url = base + path
    ld_json = json.dumps({"@context": "https://schema.org", "@graph": ld}, ensure_ascii=False).replace("</", "<\\/")
    img = (f'<meta property="og:image" content="{esc(image)}"><meta property="og:image:width" content="1200">'
           f'<meta property="og:image:height" content="630"><meta property="og:image:alt" content="{esc(title)}">'
           f'<meta name="twitter:card" content="summary_large_image">') if image else '<meta name="twitter:card" content="summary">'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title><meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}"><meta name="robots" content="index,follow,max-image-preview:large">
<meta name="theme-color" content="#0a1f44"><link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="alternate" type="application/rss+xml" title="{NAME}" href="/feed.xml">
<meta property="og:site_name" content="{NAME}"><meta property="og:locale" content="en_US"><meta property="og:type" content="{kind}"><meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}"><meta property="og:url" content="{esc(url)}">{img}{extra}
<link rel="stylesheet" href="/style.css"><script type="application/ld+json">{ld_json}</script></head>
<body><a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="w"><a class="logo" href="/">{LOGO}{NAME}</a>
<nav aria-label="Main"><a href="/">Guides</a><a href="/topics.html">Topics</a><a href="/about.html">About</a><a class="btn" href="{MAIN}">Open the tools</a></nav></div></header>
<main id="main">{body}</main>
<footer><div class="w"><div><a class="logo" href="/">{LOGO}{NAME}</a><p>{TAGLINE} on <a href="{MAIN}">Denwix.com</a>.</p></div>
<ul><li><a href="/">All guides</a></li><li><a href="/topics.html">Topics</a></li><li><a href="/about.html">About</a></li><li><a href="/feed.xml">RSS</a></li>
<li><a href="{MAIN}privacy-policy/">Privacy</a></li></ul></div></footer></body></html>"""


# ------------------------------------------------------------------ pictures
FONTS = ["/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/segoeuib.ttf"]


def font(size: int):
    path = next((f for f in FONTS if Path(f).exists()), None)
    return ImageFont.truetype(path, size) if path else ImageFont.load_default(size=size)


def rounded(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", (img.width * 2, img.height * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width * 2 - 1, img.height * 2 - 1), radius * 2, fill=255)
    img = img.convert("RGBA")
    img.putalpha(mask.resize(img.size, Image.LANCZOS))
    return img


def cover(title: str, cat: tuple, shot: Path | None) -> Image.Image:
    """1200x630: topic colour, big title on the left, the real tool screenshot on the right."""
    a, b = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in cat[2])
    small = Image.new("RGB", (120, 63))
    small.putdata([tuple(int(a[k] + (b[k] - a[k]) * min(1, (x / 120 * .7 + y / 63 * .3))) for k in range(3))
                   for y in range(63) for x in range(120)])
    img = small.resize((1200, 630), Image.BICUBIC).convert("RGBA")
    d = ImageDraw.Draw(img)
    width = 560 if shot else 1060
    for size in (62, 56, 50, 44, 38):
        f, lines, line = font(size), [], ""
        for word in title.split():
            t = f"{line} {word}".strip()
            if d.textlength(t, font=f) <= width:
                line = t
            else:
                lines.append(line)
                line = word
        lines = [x for x in lines + [line] if x]
        if len(lines) * size * 1.18 <= 370:
            break
    if shot:
        s = Image.open(shot).convert("RGB")
        k = max(700 / s.width, 480 / s.height)
        s = s.resize((round(s.width * k), round(s.height * k)), Image.LANCZOS).crop((0, 0, 700, 480))
        frame = Image.new("RGB", (716, 496), "white")
        frame.paste(s, (8, 8))
        frame = rounded(frame, 20)
        img.paste(frame, (700, 96), frame)
    d.text((70, 66), cat[1], font=font(28), fill="white")
    y = 140
    for x in lines:
        d.text((70, y), x, font=f, fill="white")
        y += size * 1.18
    d.text((70, 540), NAME, font=font(28), fill="white")
    return img.convert("RGB")


def encode(img: Image.Image, fmt: str, q: int) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, fmt, quality=q, **({"method": 6} if fmt == "WEBP" else {"optimize": True, "progressive": True}))
    return buf.getvalue()


def local_file(url: str) -> Path | None:
    """The picture behind a GitHub address of this repository, on disk."""
    m = re.search(r"/(articles/[^?#\s]+)$", url or "")
    p = ROOT / m.group(1) if m else None
    return p if p and p.exists() else None


# ------------------------------------------------------------------ article body
def slugify(text: str, n: int = 70) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower().replace("‑", "-").replace("’", "")).strip("-")
    return s if len(s) <= n else s[:n].rsplit("-", 1)[0]


def article_html(markdown_text: str, picture) -> tuple[str, list, list]:
    """Clean HTML for the article, its table of contents and its questions. `picture(url)` -> (src, w, h)."""
    from .syndication import fix_lists

    text = re.sub(r"\n+\*\*Try it yourself:\*\*.*\Z", "\n", markdown_text, flags=re.S)
    soup = BeautifulSoup(md_lib.markdown(fix_lists(text), extensions=["tables", "fenced_code", "sane_lists"]), "html.parser")
    for h in soup.find_all("h1"):
        h.name = "h2"
    for p in soup.find_all("p"):
        img = p.find("img")
        if not img:
            continue
        src, w, h = picture(img["src"])
        fig = soup.new_tag("figure")
        new = soup.new_tag("img", src=src, alt=(img.get("alt") or "")[:125], loading="lazy", decoding="async")
        if w:
            new["width"], new["height"] = w, h
        fig.append(new)
        cap = p.find("em")
        img.extract()
        if cap:
            fc = soup.new_tag("figcaption")
            fc.string = cap.get_text(" ", strip=True)
            fig.append(fc)
            cap.extract()
        p.insert_before(fig)
        if not p.get_text(strip=True):
            p.decompose()
    for t in soup.find_all("table"):
        t.wrap(soup.new_tag("div", attrs={"class": "tbl", "tabindex": "0", "role": "region", "aria-label": "Table"}))
    for p in soup.find_all(["p", "h2", "h3"]):
        if p.get_text(strip=True).lower().rstrip(":") == "key takeaways":
            ul = p.find_next_sibling()
            if ul is not None and ul.name in ("ul", "ol"):
                box = soup.new_tag("aside", attrs={"class": "key", "aria-label": "Key takeaways"})
                p.insert_before(box)
                title = soup.new_tag("p")
                title.append(soup.new_tag("strong"))
                title.strong.string = "Key takeaways"
                p.decompose()
                box.append(title)
                box.append(ul.extract())
            break
    toc, used = [], set()
    for h in soup.find_all(["h2", "h3"]):
        i = base = slugify(h.get_text(" ", strip=True), 60) or "part"
        n = 2
        while i in used:
            i, n = f"{base}-{n}", n + 1
        used.add(i)
        h["id"] = i
        if h.name == "h2":
            toc.append((i, h.get_text(" ", strip=True)))
    faq = []
    for h in soup.find_all("h3"):
        q = h.get_text(" ", strip=True)
        ans = []
        for s in h.find_next_siblings():
            if s.name in ("h2", "h3"):
                break
            ans.append(s.get_text(" ", strip=True))
        if q.endswith("?") and any(ans):
            faq.append((q, " ".join(ans)))
    return str(soup), toc, faq


# ------------------------------------------------------------------ the site
def load_posts() -> list[dict]:
    posts = [json.loads(f.read_text(encoding="utf-8")) for f in (STORE / "posts").glob("*.json")]
    return sorted(posts, key=lambda p: p["date"], reverse=True)


def build(base: str, posts: list[dict] | None = None) -> dict[str, bytes]:
    base = base.rstrip("/") + "/"
    posts = load_posts() if posts is None else posts
    files: dict[str, bytes] = {"style.css": re.sub(r"\n", "", CSS).encode(), "favicon.svg": ICON.encode()}
    room = [BUDGET]

    def add(path: str, data: bytes) -> bool:
        if len(data) > room[0]:
            return False
        room[0] -= len(data)
        files[path] = data
        return True

    org = {"@type": "Organization", "@id": MAIN + "#organization", "name": "Denwix", "url": MAIN}
    site = {"@type": "WebSite", "@id": base + "#website", "url": base, "name": NAME, "description": HOME_DESC,
            "inLanguage": "en", "publisher": {"@id": org["@id"]}}

    for p in posts:  # newest first: they get the room for pictures
        p["cat"] = category(p["tool"], p["tool_url"])
        p["path"] = p["slug"] + ".html"
        old = p.get("cover_url", "")
        folder = (local_file(old) or Path("/none")).parent
        shot = next((folder / n for n in ("tool-interface.png", "tool-panel.png") if (folder / n).exists()), None)
        c = cover(p["title"], p["cat"], shot)
        p["img"] = f"/img/{p['slug']}/cover.webp" if add(f"img/{p['slug']}/cover.webp", encode(c, "WEBP", 84)) else old
        p["card"] = (f"/img/{p['slug']}/card.webp" if add(f"img/{p['slug']}/card.webp", encode(c.resize((760, 399), Image.LANCZOS), "WEBP", 82))
                     else p["img"])
        p["og"] = f"{base}img/{p['slug']}/share.jpg" if add(f"img/{p['slug']}/share.jpg", encode(c, "JPEG", 82)) else old

        def picture(url, slug=p["slug"]):
            f = local_file(url)
            if not f:
                return url, 0, 0
            im = Image.open(f).convert("RGB")
            if im.width > 1280:
                im = im.resize((1280, round(im.height * 1280 / im.width)), Image.LANCZOS)
            path = f"img/{slug}/{f.stem}.webp"
            return (f"/{path}" if add(path, encode(im, "WEBP", 80)) else url), im.width, im.height

        p["html"], p["toc"], p["faq"] = article_html(p["markdown"], picture)
        p["words"] = len(re.sub(r"<[^>]+>", " ", p["html"]).split())
        p["mins"] = max(1, round(p["words"] / 220))

    def meta(p):
        return f'<div class="meta"><time datetime="{p["date"][:10]}">{nice_date(p["date"])}</time> · {p["mins"]} min read</div>'

    def card(p, h="h3"):
        return (f'<article class="card"><a class="pic" href="/{p["path"]}" tabindex="-1" aria-hidden="true"><img src="{esc(p["card"])}" width="760" height="399" alt="" loading="lazy" decoding="async"></a>'
                f'<a class="tag" href="/topic-{p["cat"][0]}.html">{esc(p["cat"][1])}</a><{h}><a href="/{p["path"]}">{esc(p["title"])}</a></{h}>'
                f'<p>{esc(p["description"])}</p>{meta(p)}</article>')

    def crumbs(*items):
        return {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": base + u} for i, (n, u) in enumerate(items)]}

    used = [c for c in CATEGORIES if any(p["cat"] is c for p in posts)]
    pages = ["/", "/topics.html", "/about.html"]

    # home
    chips = "".join(f'<li><a href="/topic-{c[0]}.html">{esc(c[1])}</a></li>' for c in used)
    new = ""
    if posts:
        p = posts[0]
        new = (f'<article class="new"><a class="pic" href="/{p["path"]}" tabindex="-1" aria-hidden="true"><img src="{esc(p["img"])}" width="1200" height="630" alt="" fetchpriority="high"></a>'
               f'<a class="tag" href="/topic-{p["cat"][0]}.html">{esc(p["cat"][1])}</a><h2><a href="/{p["path"]}">{esc(p["title"])}</a></h2>{meta(p)}</article>')
    h1 = esc(TAGLINE).replace("step-by-step", '<span class="nb">step-by-step</span>')
    body = (f'<section class="hero"><div class="w"><div><h1>{h1}</h1><p>{esc(INTRO)}</p>{f"<ul class=chips>{chips}</ul>" if chips else ""}</div>{new}</div></section>')
    if posts[1:]:
        body += f'<section class="w sec"><h2>Latest guides</h2><div class="grid">{"".join(card(p) for p in posts[1:])}</div></section>'
    ld = [org, site, {"@type": "Blog", "@id": base + "#blog", "url": base, "name": NAME, "description": HOME_DESC, "publisher": {"@id": org["@id"]},
                      "blogPost": [{"@type": "BlogPosting", "headline": p["title"], "url": base + p["path"], "datePublished": p["date"]} for p in posts[:20]]}]
    files["index.html"] = shell(base, "", HOME_TITLE, HOME_DESC, body, ld, posts[0]["og"] if posts else "").encode()

    # articles
    for p in posts:
        cat = p["cat"]
        others = [x for x in posts if x is not p]
        rel = ([x for x in others if x["cat"] is cat] + [x for x in others if x["cat"] is not cat])[:3]
        sub = "<p class=\"sub\">" + esc(p["sub"]) + "</p>" if p.get("sub") else ""
        toc = "".join(f'<li><a href="#{i}">{esc(t)}</a></li>' for i, t in p["toc"])
        full = f'{p["title"]} | {NAME}'
        img = {"@type": "ImageObject", "url": p["og"], "width": 1200, "height": 630, "caption": p["title"]}
        ld = [org, site, crumbs(("Guides", ""), (cat[1], f"topic-{cat[0]}.html"), (p["title"], p["path"])),
              {"@type": "BlogPosting", "@id": base + p["path"] + "#article", "mainEntityOfPage": base + p["path"], "headline": p["title"][:110],
               "description": p["description"], "image": img, "datePublished": p["date"], "dateModified": p.get("updated") or p["date"],
               "author": {"@id": org["@id"]}, "publisher": {"@id": org["@id"]}, "isPartOf": {"@id": base + "#website"}, "inLanguage": "en",
               "articleSection": cat[1], "keywords": ", ".join(p["tags"]), "wordCount": p["words"],
               "about": {"@type": "WebApplication", "name": p["tool"], "url": p["tool_url"], "applicationCategory": "UtilitiesApplication", "operatingSystem": "Any",
                         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}}}]
        if len(p["faq"]) >= 2:
            ld.append({"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in p["faq"]]})
        body = (f'<article class="w"><nav class="crumb" aria-label="Breadcrumb"><a href="/">Guides</a> / <a href="/topic-{cat[0]}.html">{esc(cat[1])}</a></nav>'
                f'<header class="head"><h1>{esc(p["title"])}</h1>{sub}{meta(p)}</header>'
                f'<div class="body"><div class="art">'
                f'<div class="pic" style="margin-bottom:32px"><img src="{esc(p["img"])}" width="1200" height="630" alt="{esc((p["title"] + ": cover with the " + p["tool"] + " screen")[:125])}" fetchpriority="high"></div>'
                f'{p["html"]}<section class="cta"><h2>Try it now</h2><p>The {esc(p["tool"])} is free and works in your browser.</p>'
                f'<a class="btn" href="{esc(p["tool_url"])}">Open the {esc(p["tool"])}</a></section></div>'
                f'<nav class="toc" aria-label="On this page"><b>On this page</b><ol>{toc}</ol></nav></div>'
                + (f'<section class="more"><h2>Keep reading</h2><div class="grid">{"".join(card(x) for x in rel)}</div></section>' if rel else "") + "</article>")
        extra = (f'<meta property="article:published_time" content="{p["date"]}"><meta property="article:section" content="{esc(cat[1])}">')
        files[p["path"]] = shell(base, p["path"], full if len(full) <= 60 else p["title"], p["description"], body, ld, p["og"], "article", extra).encode()
        pages.append("/" + p["path"])

    # topics
    for c in used:
        mine = [p for p in posts if p["cat"] is c]
        path = f"topic-{c[0]}.html"
        body = (f'<div class="w"><nav class="crumb" aria-label="Breadcrumb"><a href="/">Guides</a> / <a href="/topics.html">Topics</a></nav><header class="head"><h1>{esc(c[1])} guides</h1>'
                f'<p class="sub">{esc(c[3])}</p></header><div class="grid">{"".join(card(p, "h2") for p in mine)}</div></div>').replace("<h2><a", '<h2 style="font-size:20px;margin:8px 0"><a')
        files[path] = shell(base, path, f"{c[1]} Guides: Free Online Tools | {NAME}"[:60].rstrip(" |"), f"{c[3]} Free, step-by-step help from {NAME}, with screenshots of every tool.", body,
                            [org, site, crumbs(("Guides", ""), ("Topics", "topics.html"), (c[1], path)),
                             {"@type": "CollectionPage", "url": base + path, "name": f"{c[1]} guides", "isPartOf": {"@id": base + "#website"}}], mine[0]["og"]).encode()
        pages.append("/" + path)
    items = "".join(f'<article class="card"><h2 style="font-size:22px;margin:0 0 6px"><a href="/topic-{c[0]}.html">{esc(c[1])}</a></h2><p>{esc(c[3])}</p>'
                    f'<div class="meta">{(n := sum(p["cat"] is c for p in posts))} {"guide" if n == 1 else "guides"}</div></article>' for c in used)
    files["topics.html"] = shell(base, "topics.html", f"Browse Guides by Topic | {NAME}", "Find a guide by topic: SEO, images, code, text, audio, networks and everyday tools. Pick a topic to see each step-by-step guide.",
                                 f'<div class="w"><header class="head" style="padding-top:44px"><h1>Topics</h1><p class="sub">Pick a topic to see its guides.</p></header><div class="grid">{items}</div></div>',
                                 [org, site, crumbs(("Guides", ""), ("Topics", "topics.html"))], posts[0]["og"] if posts else "").encode()
    about = (f'<div class="w prose"><h1>About {NAME}</h1><p>{NAME} explains the free online tools on <a href="{MAIN}">Denwix.com</a>. Each guide covers one tool: '
             "what it does, how to use it and how to fix common problems.</p><h2>What you will find</h2><p>Guides come with steps, tables and screenshots of the real tool. "
             f'You can follow along in your browser as you read.</p><h2>Contact</h2><p>Found a mistake or have a question? Use the <a href="{MAIN}contact-us/">contact page on Denwix.com</a>.</p></div>')
    files["about.html"] = shell(base, "about.html", f"About {NAME}: Free Tool Tutorials", f"{NAME} explains the free online tools on Denwix.com with clear steps, tables and real screenshots. See what we cover and how to reach us.",
                                about, [org, site, {"@type": "AboutPage", "url": base + "about.html", "name": f"About {NAME}"}], posts[0]["og"] if posts else "").encode()
    files["404.html"] = shell(base, "404.html", f"Page not found | {NAME}", "This page does not exist.",
                              '<div class="w prose"><h1>Page not found</h1><p>This page has moved or never existed.</p><p><a class="btn" href="/">See all guides</a></p></div>', [org]).encode()
    rfc = lambda d: datetime.fromisoformat(d).strftime("%a, %d %b %Y %H:%M:%S +0000")  # noqa: E731
    files["feed.xml"] = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
                         f'<title>{NAME}</title><link>{base}</link><description>{esc(HOME_DESC)}</description><language>en</language><atom:link href="{base}feed.xml" rel="self" type="application/rss+xml"/>'
                         + "".join(f'<item><title>{esc(p["title"])}</title><link>{base}{p["path"]}</link><guid>{base}{p["path"]}</guid><description>{esc(p["description"])}</description>'
                                   f'<category>{esc(p["cat"][1])}</category><pubDate>{rfc(p["date"])}</pubDate></item>' for p in posts[:30]) + "</channel></rss>").encode()
    files["_wix/pages.json"] = json.dumps([{"path": u, "static": True} for u in pages], indent=1).encode()
    return files


def pack(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(path, data)
    return buf.getvalue()
