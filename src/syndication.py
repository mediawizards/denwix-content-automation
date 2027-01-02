"""Cross-post published articles to other platforms through their official APIs.

Each platform switches itself on when its GitHub secrets exist; nothing else to configure.
Full articles go to Telegraph, Blogger, WordPress.com, Ghost, Tumblr, Write.as, Paragraph, Hashnode and an own Netlify blog,
each with its own article (and a canonical URL where the platform supports one).
Bluesky gets a short post that links to the article.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

import markdown as md_lib
import requests
from bs4 import BeautifulSoup, NavigableString, Tag

from .common import HISTORY_PATH, parse_iso, read_json
from .medium_publisher import PublishResult

log = logging.getLogger("syndication")
UA = {"User-Agent": "denwix-content-automation/1.0 (+https://denwix.com/)"}
TIMEOUT = 60


def env(name: str) -> str:
    return os.environ.get(name, "").strip()


LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def fix_lists(markdown_text: str) -> str:
    """Python-Markdown needs a blank line before a list; CommonMark does not. Add it."""
    out, in_code, prev = [], False, ""
    for line in markdown_text.split("\n"):
        if line.lstrip().startswith("```"):
            in_code = not in_code
        if (not in_code and LIST_ITEM.match(line) and prev.strip() and not LIST_ITEM.match(prev)
                and not prev.startswith((" ", "\t")) and not prev.lstrip().startswith("|")):
            out.append("")
        out.append(line)
        prev = line
    return "\n".join(out)


IMG_STYLE = "max-width:100%;height:auto;display:block;margin:0 auto;border-radius:6px;border:1px solid #e2e4e7"
CAP_STYLE = "font-size:0.9em;color:#646970;text-align:center;margin-top:0.5em"
TABLE_STYLE = "width:100%;border-collapse:collapse;margin:1.5em 0"
CELL_STYLE = "border:1px solid #dcdcde;padding:8px 10px;text-align:left;vertical-align:top"


def to_html(markdown_text: str) -> str:
    """Markdown to HTML that looks right in any blog theme: images never wider than the text column,
    screenshots as figures with their caption, tables with borders."""
    raw = md_lib.markdown(fix_lists(markdown_text), extensions=["tables", "fenced_code", "sane_lists"], output_format="html")
    soup = BeautifulSoup(raw, "html.parser")
    for p in soup.find_all("p"):
        img = p.find("img")
        if not img:
            continue
        img["style"] = IMG_STYLE
        img["loading"] = "lazy"
        fig = soup.new_tag("figure", style="margin:1.75em 0;max-width:100%")
        fig.append(img.extract())
        cap = p.find("em")
        if cap and cap.get_text(strip=True).lower().startswith("figure"):
            fc = soup.new_tag("figcaption", style=CAP_STYLE)
            fc.string = cap.get_text(" ", strip=True)
            fig.append(fc)
            cap.decompose()
        rest = p.get_text(strip=True)
        p.insert_before(fig)
        if not rest:
            p.decompose()
    for t in soup.find_all("table"):
        t["style"] = TABLE_STYLE
        for c in t.find_all(["th", "td"]):
            c["style"] = CELL_STYLE + (";background:#f6f7f7;font-weight:600" if c.name == "th" else "")
    return str(soup)


def fail(resp: requests.Response | None, what: str) -> PublishResult:
    if resp is None:
        return PublishResult(False, "failed", f"{what}: no response")
    detail = re.sub(r"\s+", " ", resp.text or "")[:200]
    return PublishResult(False, "failed", f"{what}: HTTP {resp.status_code} {detail}")


class Platform:
    name = ""

    def can_post_today(self) -> bool:  # platforms with a daily post limit override this
        return True
    needs: tuple[str, ...] = ()
    full_article = True

    def __init__(self, session: requests.Session | None = None):
        self.s = session or requests.Session()

    def available(self) -> bool:
        return all(env(n) for n in self.needs)

    def publish(self, post: dict) -> PublishResult:  # pragma: no cover - overridden
        raise NotImplementedError


# ---------------------------------------------------------------- Telegraph
TELEGRAPH_TAGS = {"a", "aside", "b", "blockquote", "br", "code", "em", "figcaption", "figure", "h3", "h4", "hr",
                  "i", "img", "li", "ol", "p", "pre", "s", "strong", "u", "ul"}


def telegraph_nodes(html: str) -> list:
    """Convert article HTML to Telegraph's node format (h2->h3, tables->lists, images->figures)."""
    soup = BeautifulSoup(html, "html.parser")

    def conv(el) -> list:
        if isinstance(el, NavigableString):
            text = str(el)
            if text.strip():
                return [text.replace("\n", " ")]
            inline = el.parent is not None and el.parent.name in ("p", "a", "strong", "em", "b", "i", "code", "li", "figcaption")
            return [" "] if text and inline else []
        if not isinstance(el, Tag):
            return []
        name = el.name
        if name == "table":
            # Telegraph has no tables: each row becomes a list item, "First cell — Header: value; ...".
            head = [c.get_text(" ", strip=True) for c in (el.find("tr").find_all(["th", "td"]) if el.find("tr") else [])]
            rows = []
            for tr in el.find_all("tr")[1:] if el.find("th") else el.find_all("tr"):
                cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                if not cells:
                    continue
                rest = [f"{h}: {v}" if h else v for h, v in zip(head[1:], cells[1:])] if head else cells[1:]
                item = [{"tag": "strong", "children": [cells[0]]}]
                if rest:
                    item.append(" — " + "; ".join(rest))
                rows.append({"tag": "li", "children": item})
            return [{"tag": "ul", "children": rows}]
        if name == "figure":
            img, cap = el.find("img"), el.find("figcaption")
            kids = [{"tag": "img", "attrs": {"src": img.get("src", "")}}] if img else []
            if cap and cap.get_text(strip=True):
                kids.append({"tag": "figcaption", "children": [cap.get_text(" ", strip=True)]})
            return [{"tag": "figure", "children": kids}] if kids else []
        if name == "img":
            return [{"tag": "figure", "children": [{"tag": "img", "attrs": {"src": el.get("src", "")}}]}]
        children = [n for c in el.children for n in conv(c)]
        mapped = {"h1": "h3", "h2": "h3", "h3": "h4", "h4": "h4", "h5": "h4", "h6": "h4"}.get(name, name)
        if mapped not in TELEGRAPH_TAGS:
            return children
        if mapped == "p" and any(isinstance(c, dict) and c.get("tag") == "figure" for c in children):
            figures = [c for c in children if isinstance(c, dict) and c.get("tag") == "figure"]
            rest = [c for c in children if c not in figures]
            while rest and isinstance(rest[0], str) and not rest[0].strip():
                rest.pop(0)
            if rest:  # the caption under the image becomes the figure's caption
                caption = [n for c in rest for n in (c.get("children", []) if isinstance(c, dict) and c.get("tag") == "em" else [c])]
                figures[-1]["children"].append({"tag": "figcaption", "children": caption})
            return figures
        if mapped == "li":  # Telegraph list items hold inline content only
            children = [n for c in children for n in (c.get("children", []) if isinstance(c, dict) and c.get("tag") == "p" else [c])]
        node: dict = {"tag": mapped}
        if mapped == "a" and el.get("href"):
            node["attrs"] = {"href": el["href"]}
        if children:
            node["children"] = children
        return [node]

    return [n for top in soup.children for n in conv(top) if not (isinstance(n, str) and not n.strip())]


class Telegraph(Platform):
    """Telegraph needs no sign-up: without a TELEGRAPH_TOKEN secret the run opens one author account
    (name Denwix) through the official createAccount call and uses it for that run."""
    name, needs = "telegraph", ()
    _run_token = ""

    def token(self) -> str:
        if env("TELEGRAPH_TOKEN"):
            return env("TELEGRAPH_TOKEN")
        if not Telegraph._run_token:
            resp = self.s.post("https://api.telegra.ph/createAccount", timeout=TIMEOUT, headers=UA, data={
                "short_name": "Denwix", "author_name": "Denwix", "author_url": "https://denwix.com/"})
            data = resp.json() if resp.ok else {}
            Telegraph._run_token = (data.get("result") or {}).get("access_token", "")
        return Telegraph._run_token

    def publish(self, post: dict) -> PublishResult:
        token = self.token()
        if not token:
            return PublishResult(False, "failed", "telegraph: could not open an author account")
        nodes = telegraph_nodes(post["html"])
        resp = self.s.post("https://api.telegra.ph/createPage", timeout=TIMEOUT, headers=UA, data={
            "access_token": token, "title": post["title"][:256], "author_name": "Denwix",
            "author_url": "https://denwix.com/", "content": json.dumps(nodes, ensure_ascii=False),
            "return_content": "false"})
        data = resp.json() if resp.ok else {}
        if data.get("ok"):
            return PublishResult(True, "published", url=data["result"]["url"], post_id=data["result"]["path"])
        return PublishResult(False, "failed", f"telegraph: {data.get('error') or resp.status_code}")


# ---------------------------------------------------------------- Blogger
class Blogger(Platform):
    name = "blogger"
    needs = ("BLOGGER_CLIENT_ID", "BLOGGER_CLIENT_SECRET", "BLOGGER_REFRESH_TOKEN", "BLOGGER_BLOG_ID")

    def publish(self, post: dict) -> PublishResult:
        tok = self.s.post("https://oauth2.googleapis.com/token", timeout=TIMEOUT, data={
            "client_id": env("BLOGGER_CLIENT_ID"), "client_secret": env("BLOGGER_CLIENT_SECRET"),
            "refresh_token": env("BLOGGER_REFRESH_TOKEN"), "grant_type": "refresh_token"})
        if not tok.ok:
            return fail(tok, "blogger token")
        resp = self.s.post(f"https://www.googleapis.com/blogger/v3/blogs/{env('BLOGGER_BLOG_ID')}/posts/",
                           timeout=TIMEOUT, headers={"Authorization": f"Bearer {tok.json()['access_token']}", **UA},
                           json={"kind": "blogger#post", "title": post["title"], "content": post["html"],
                                 "labels": post["tags"]})
        if resp.ok:
            data = resp.json()
            return PublishResult(True, "published", url=data.get("url"), post_id=data.get("id"))
        return fail(resp, "blogger")


# ---------------------------------------------------------------- WordPress.com
class WordPressCom(Platform):
    name, needs = "wordpress", ("WPCOM_TOKEN", "WPCOM_SITE")

    def publish(self, post: dict) -> PublishResult:
        resp = self.s.post(f"https://public-api.wordpress.com/rest/v1.1/sites/{env('WPCOM_SITE')}/posts/new",
                           timeout=TIMEOUT, headers={"Authorization": f"Bearer {env('WPCOM_TOKEN')}", **UA},
                           data={"title": post["title"], "content": post["html"], "excerpt": post["description"],
                                 "tags": ",".join(post["tags"]), "status": "publish", "format": "standard"})
        if resp.ok:
            data = resp.json()
            return PublishResult(True, "published", url=data.get("URL"), post_id=str(data.get("ID")))
        return fail(resp, "wordpress")

    def update(self, post_id: str, post: dict) -> PublishResult:
        resp = self.s.post(f"https://public-api.wordpress.com/rest/v1.1/sites/{env('WPCOM_SITE')}/posts/{post_id}",
                           timeout=TIMEOUT, headers={"Authorization": f"Bearer {env('WPCOM_TOKEN')}", **UA},
                           data={"content": post["html"]})
        if resp.ok:
            return PublishResult(True, "published", url=resp.json().get("URL"), post_id=post_id)
        return fail(resp, "wordpress edit")


# ---------------------------------------------------------------- Ghost
def ghost_token(admin_key: str, now: int | None = None) -> str:
    key_id, secret = admin_key.split(":")
    now = now or int(time.time())

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": key_id}, separators=(",", ":")).encode())
    payload = b64(json.dumps({"iat": now, "exp": now + 300, "aud": "/admin/"}, separators=(",", ":")).encode())
    sig = hmac.new(bytes.fromhex(secret), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{b64(sig)}"


class Ghost(Platform):
    name, needs = "ghost", ("GHOST_ADMIN_URL", "GHOST_ADMIN_KEY")

    def publish(self, post: dict) -> PublishResult:
        url = env("GHOST_ADMIN_URL").rstrip("/") + "/ghost/api/admin/posts/?source=html"
        body = {"title": post["title"], "html": post["html"], "status": "published",
                "custom_excerpt": post["description"][:300], "tags": [{"name": t} for t in post["tags"]]}
        if post.get("canonical"):
            body["canonical_url"] = post["canonical"]
        if post.get("cover_url"):
            body["feature_image"] = post["cover_url"]
        resp = self.s.post(url, timeout=TIMEOUT, json={"posts": [body]},
                           headers={"Authorization": f"Ghost {ghost_token(env('GHOST_ADMIN_KEY'))}", **UA})
        if resp.ok:
            data = resp.json()["posts"][0]
            return PublishResult(True, "published", url=data.get("url"), post_id=data.get("id"))
        return fail(resp, "ghost")


# ---------------------------------------------------------------- Tumblr
class Tumblr(Platform):
    name = "tumblr"
    needs = ("TUMBLR_CONSUMER_SECRET", "TUMBLR_TOKEN", "TUMBLR_TOKEN_SECRET")

    @staticmethod
    def key() -> str:
        return env("TUMBLR_CONSUMER_KEY") or env("TUMBLR_API_KEY") or env("OAUTH_CONSUMER_KEY")

    def available(self) -> bool:
        return bool(self.key()) and super().available()

    def publish(self, post: dict) -> PublishResult:
        from requests_oauthlib import OAuth1

        auth = OAuth1(self.key(), env("TUMBLR_CONSUMER_SECRET"),
                      env("TUMBLR_TOKEN"), env("TUMBLR_TOKEN_SECRET"))
        blog = env("TUMBLR_BLOG") or "denwix.tumblr.com"
        resp = self.s.post(f"https://api.tumblr.com/v2/blog/{blog}/post", auth=auth, timeout=TIMEOUT, headers=UA,
                           data={"type": "text", "format": "html", "title": post["title"], "body": post["html"],
                                 "tags": ",".join(post["tags"]), "state": "published"})
        if resp.ok:
            pid = str(resp.json().get("response", {}).get("id_string") or resp.json().get("response", {}).get("id"))
            host = blog if "." in blog else f"{blog}.tumblr.com"
            return PublishResult(True, "published", url=f"https://{host}/post/{pid}", post_id=pid)
        return fail(resp, "tumblr")


# ---------------------------------------------------------------- Write.as
class WriteAs(Platform):
    name, needs = "writeas", ("WRITEAS_TOKEN",)

    def publish(self, post: dict) -> PublishResult:
        alias = env("WRITEAS_COLLECTION")
        url = f"https://write.as/api/collections/{alias}/posts" if alias else "https://write.as/api/posts"
        tags = " ".join("#" + re.sub(r"[^A-Za-z0-9]", "", t) for t in post["tags"])
        resp = self.s.post(url, timeout=TIMEOUT, headers={"Authorization": f"Token {env('WRITEAS_TOKEN')}", **UA},
                           json={"title": post["title"], "body": post["markdown"] + f"\n\n{tags}\n"})
        if resp.ok:
            data = resp.json().get("data", {})
            link = data.get("url") or (f"https://write.as/{alias}/{data.get('slug')}" if alias else
                                       f"https://write.as/{data.get('id')}")
            return PublishResult(True, "published", url=link, post_id=data.get("id"))
        return fail(resp, "writeas")


# ---------------------------------------------------------------- Paragraph
PARAGRAPH_API = "https://public.api.paragraph.com/api/v1"


def slugify(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")[:80] or "post"


class Paragraph(Platform):
    name, needs = "paragraph", ("PARAGRAPH_API_KEY",)
    _pub_slug = ""

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {env('PARAGRAPH_API_KEY')}", **UA}

    def pub_slug(self) -> str:
        if not Paragraph._pub_slug:
            resp = self.s.get(f"{PARAGRAPH_API}/me", timeout=TIMEOUT, headers=self.headers())
            if resp.ok:
                Paragraph._pub_slug = (resp.json() or {}).get("slug") or ""
        return Paragraph._pub_slug

    def publish(self, post: dict) -> PublishResult:
        slug = f"{slugify(post['title'])}-{int(time.time()) % 100000}"
        body = {"title": post["title"][:200], "markdown": post["markdown"], "status": "published",
                "sendNewsletter": False, "slug": slug, "postPreview": post["description"][:500],
                "categories": post["tags"]}
        if post.get("canonical"):
            body["canonicalUrl"] = post["canonical"]
        if post.get("cover_url"):
            body["imageUrl"], body["imageAlt"] = post["cover_url"], post["title"][:1000]
        resp = self.s.post(f"{PARAGRAPH_API}/posts", timeout=TIMEOUT, headers=self.headers(), json=body)
        if not resp.ok:
            return fail(resp, "paragraph")
        pid = str((resp.json() or {}).get("id") or "")
        pub = self.pub_slug()
        url = f"https://paragraph.com/@{pub}/{slug}" if pub else None
        return PublishResult(True, "published", url=url, post_id=pid)

    def update(self, post_id: str, post: dict) -> PublishResult:
        resp = self.s.put(f"{PARAGRAPH_API}/posts/{post_id}", timeout=TIMEOUT, headers=self.headers(),
                          json={"markdown": post["markdown"]})
        if resp.ok:
            return PublishResult(True, "published", post_id=post_id)
        return fail(resp, "paragraph edit")


# ---------------------------------------------------------------- Hashnode
HASHNODE_API = "https://gql.hashnode.com"


class Hashnode(Platform):
    name, needs = "hashnode", ("HASHNODE_API_KEY",)
    _pub_id = ""

    def gql(self, query: str, variables: dict | None = None) -> tuple[dict | None, str]:
        resp = self.s.post(HASHNODE_API, timeout=TIMEOUT, json={"query": query, "variables": variables or {}},
                           headers={"Authorization": env("HASHNODE_API_KEY"), **UA})
        if not resp.ok:
            return None, fail(resp, "hashnode").reason
        data = resp.json() or {}
        if data.get("errors"):
            return None, "hashnode: " + json.dumps(data["errors"])[:300]
        return data.get("data"), ""

    def publication(self) -> str:
        if not Hashnode._pub_id:
            Hashnode._pub_id = env("HASHNODE_PUBLICATION_ID")
        if not Hashnode._pub_id:
            data, _ = self.gql("query { me { publications(first: 1) { edges { node { id } } } } }")
            edges = (((data or {}).get("me") or {}).get("publications") or {}).get("edges") or []
            Hashnode._pub_id = edges[0]["node"]["id"] if edges else ""
        return Hashnode._pub_id

    def publish(self, post: dict) -> PublishResult:
        pub = self.publication()
        if not pub:
            return PublishResult(False, "failed", "hashnode: no publication on this account")
        tags = [{"name": t, "slug": slugify(t)} for t in post["tags"] if slugify(t) != "post"]
        inp = {"title": post["title"][:250], "subtitle": post["description"][:150], "publicationId": pub,
               "contentMarkdown": post["markdown"], "tags": tags}
        if post.get("canonical"):
            inp["originalArticleURL"] = post["canonical"]
        if post.get("cover_url"):
            inp["coverImageOptions"] = {"coverImageURL": post["cover_url"]}
        data, err = self.gql("mutation P($input: PublishPostInput!) { publishPost(input: $input) "
                              "{ post { id url } } }", {"input": inp})
        p = ((data or {}).get("publishPost") or {}).get("post")
        if not p:
            return PublishResult(False, "failed", err or "hashnode: no post returned")
        return PublishResult(True, "published", url=p.get("url"), post_id=p.get("id"))

    def update(self, post_id: str, post: dict) -> PublishResult:
        data, err = self.gql("mutation U($input: UpdatePostInput!) { updatePost(input: $input) { post { id url } } }",
                              {"input": {"id": post_id, "contentMarkdown": post["markdown"]}})
        p = ((data or {}).get("updatePost") or {}).get("post")
        if not p:
            return PublishResult(False, "failed", err or "hashnode edit: no post returned")
        return PublishResult(True, "published", url=p.get("url"), post_id=post_id)


# ---------------------------------------------------------------- ZyVOP
ZYVOP_API = "https://zyvop.com/api/v1/articles"


class ZyVOP(Platform):
    """zyvop.com REST API: one POST with Markdown + YAML frontmatter; the same POST with `id` updates."""
    name, needs = "zyvop", ("ZYVOP_TOKEN",)
    status = "DRAFT"  # settings publishing.syndication.zyvop_status; PUBLISHED also sends ai_review_confirmed

    def frontmatter(self, post: dict, post_id: str = "", slug: str = "") -> str:
        q = json.dumps
        lines = [f"title: {q(post['title'][:200])}", f"excerpt: {q(post['description'][:300])}",
                 f"tags: {q([t for t in post['tags'] if t])}", f"status: {self.status}",
                 f"ai_disclosure: ai_generated"]
        if post_id:
            lines.append(f"id: {q(post_id)}")
        if slug:
            lines.append(f"slug: {q(slug)}")  # matches an existing ZyVOP article (e.g. a draft) by its slug
        if post.get("canonical"):
            lines.append(f"canonical_url: {q(post['canonical'])}")
        if post.get("cover_url"):
            lines.append(f"cover_image: {q(post['cover_url'])}")
        if self.status != "DRAFT":
            lines.append("ai_review_confirmed: true")
        return "---\n" + "\n".join(lines) + "\n---\n\n"

    def send(self, post: dict, post_id: str = "", slug: str = "") -> PublishResult:
        resp = self.s.post(ZYVOP_API, timeout=TIMEOUT, json={"content": self.frontmatter(post, post_id, slug) + post["markdown"]},
                           headers={"Authorization": f"Bearer {env('ZYVOP_TOKEN')}", **UA})
        data = (resp.json() or {}) if resp.ok else {}
        if not resp.ok or not data.get("success"):
            return fail(resp, "zyvop")
        d = data.get("data") or {}
        return PublishResult(True, "published", url=d.get("url"), post_id=str(d.get("id") or post_id))

    per_day = 1  # owner 2026-12-19: 1 public post a day (3 a day got 2 posts "hidden from discovery"; ZyVOP itself allows 10)

    @staticmethod
    def log_path():
        from .common import DATA_DIR
        return DATA_DIR / "zyvop-published.json"

    def can_post_today(self) -> bool:
        if self.status == "DRAFT":
            return True
        f, today = self.log_path(), datetime.now(timezone.utc).date().isoformat()
        days = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        return sum(1 for d in days if d.startswith(today)) < self.per_day

    def publish(self, post: dict, post_id: str = "", slug: str = "") -> PublishResult:
        res = self.send(post, post_id, slug)
        if res.success and self.status != "DRAFT":
            f = self.log_path()
            days = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
            f.write_text(json.dumps((days + [datetime.now(timezone.utc).isoformat()])[-50:], indent=1), encoding="utf-8")
        return res

    def update(self, post_id: str, post: dict) -> PublishResult:
        return self.send(post, post_id)


# ---------------------------------------------------------------- Whiz
WHIZ_API = "https://api.whiz.pub/v1/posts"


class Whiz(Platform):
    """whiz.pub REST API: POST /v1/posts is an upsert by slug (Markdown content), so an update is the same POST."""
    name, needs = "whiz", ("WHIZ_API_KEY",)
    per_day = 1  # owner 2026-12-20: 1 post a day

    @staticmethod
    def slugify(title: str) -> str:
        return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", title.lower())).strip("-")[:90] or "post"

    @staticmethod
    def log_path():
        from .common import DATA_DIR
        return DATA_DIR / "whiz-published.json"

    def can_post_today(self) -> bool:
        f, today = self.log_path(), datetime.now(timezone.utc).date().isoformat()
        days = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        return sum(1 for d in days if d.startswith(today)) < self.per_day

    def send(self, post: dict, slug: str = "") -> PublishResult:
        slug = slug or self.slugify(post["title"])
        body = {"title": post["title"][:200], "slug": slug, "content": post["markdown"][:100000],
                "summary": post["description"][:500], "tags": [t[:50] for t in post["tags"] if t][:10],
                "status": "published", "post_type": "post"}
        if post.get("cover_url", "").startswith("https://"):
            body["featured_image"] = post["cover_url"]
        resp = self.s.post(WHIZ_API, timeout=TIMEOUT, json=body,
                           headers={"Authorization": f"Bearer {env('WHIZ_API_KEY')}", **UA})
        if not resp.ok:
            return fail(resp, "whiz")
        d = resp.json() or {}
        return PublishResult(True, "published", url=d.get("url"), post_id=str(d.get("slug") or slug))

    def publish(self, post: dict) -> PublishResult:
        res = self.send(post)
        if res.success:
            f = self.log_path()
            days = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
            f.write_text(json.dumps((days + [datetime.now(timezone.utc).isoformat()])[-50:], indent=1), encoding="utf-8")
        return res

    def update(self, post_id: str, post: dict) -> PublishResult:
        return self.send(post, post_id)


# ---------------------------------------------------------------- Mataroa
MATAROA_API = "https://mataroa.blog/api/posts/"


class Mataroa(Platform):
    """mataroa.blog REST API (Markdown). It deletes "low quality content not designed to be read by humans"
    (mataroa.blog/about/methodology/), so this posts seldom: one article every `every_days` days."""
    name, needs = "mataroa", ("MATAROA_API_KEY",)
    every_days = 3
    min_ease = 60  # owner 2026-12-26: Flesch Reading Ease must be 60 or more here, else the article is not posted

    @staticmethod
    def log_path():
        from .common import DATA_DIR
        return DATA_DIR / "mataroa-published.json"

    def posted_days(self) -> list[str]:
        f = self.log_path()
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def can_post_today(self) -> bool:
        days = self.posted_days()
        if not days:
            return True
        last = datetime.fromisoformat(max(days)).date()
        return (datetime.now(timezone.utc).date() - last).days >= self.every_days

    @staticmethod
    def body(post: dict) -> str:
        text, cover = fix_lists(post["markdown"]), post.get("cover_url", "")
        if cover.startswith("https://") and cover not in text:
            alt = re.sub(r"[\[\]]", "", post["title"])
            text = f"![{alt}]({cover})\n\n{text}"
        return text

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {env('MATAROA_API_KEY')}", **UA}

    def publish(self, post: dict) -> PublishResult:
        now = datetime.now(timezone.utc)
        resp = self.s.post(MATAROA_API, timeout=TIMEOUT, headers=self.headers(),
                           json={"title": post["title"][:300], "body": self.body(post), "published_at": now.date().isoformat()})
        d = (resp.json() or {}) if resp.ok else {}
        if not d.get("ok"):
            return fail(resp, "mataroa")
        self.log_path().write_text(json.dumps((self.posted_days() + [now.isoformat()])[-50:], indent=1), encoding="utf-8")
        return PublishResult(True, "published", url=d.get("url"), post_id=str(d.get("slug") or ""))

    def update(self, post_id: str, post: dict) -> PublishResult:
        resp = self.s.patch(f"{MATAROA_API}{post_id}/", timeout=TIMEOUT, headers=self.headers(),
                            json={"title": post["title"][:300], "body": self.body(post)})
        d = (resp.json() or {}) if resp.ok else {}
        if not d.get("ok"):
            return fail(resp, "mataroa edit")
        return PublishResult(True, "published", url=d.get("url"), post_id=str(d.get("slug") or post_id))


# ---------------------------------------------------------------- Wix (own blog on Wix hosting)
WIX_API = "https://www.wixapis.com"


def set_tool_links(html: str, name: str, url: str, want: int = 3) -> str:
    """Exactly `want` links to the tool: extra ones become plain text; missing ones go on other mentions of its name,
    spread over the article, then on the screenshots."""
    soup = BeautifulSoup(html, "html.parser")
    links = [a for a in soup.find_all("a", href=True) if a["href"].rstrip("/") == url.rstrip("/")]
    while len(links) > want:
        links.pop(len(links) // 2).unwrap()  # the first and the last one stay
    missing = want - len(links)
    if missing > 0 and name:
        word = re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", re.I)
        skip = {"a", "code", "pre", "h1", "h2", "h3", "h4", "figcaption", "th"}
        taken = {id(b) for a in links if (b := a.find_parent(["p", "li", "td"]))}
        spots = []
        for t in soup.find_all(string=word):
            block = t.find_parent(["p", "li", "td"])
            if block and id(block) not in taken and not any(x.name in skip for x in t.parents):
                taken.add(id(block))
                spots.append(t)
        step = max(1, len(spots) // missing)
        for t in spots[::step][:missing]:
            m = word.search(t)
            a = soup.new_tag("a", href=url)
            a.string = m[0]
            before, after = str(t)[:m.start()], str(t)[m.end():]
            t.replace_with(NavigableString(before), a, NavigableString(after))
            missing -= 1
    for img in [i for i in soup.find_all("img") if not i.find_parent("a")][:max(0, missing)]:
        img.wrap(soup.new_tag("a", href=url))
    return str(soup)


class ArticlesHubb(Platform):
    """articleshubb.web.app: an open guest-post site on Firebase. Signs in with the owner's own account and saves the
    post exactly as the site's "Create Post" form does. Links stay normal (dofollow) links there."""
    name, needs = "articleshubb", ("ARTICLESHUBB_EMAIL", "ARTICLESHUBB_PASSWORD")
    SITE = "https://articleshubb.web.app"
    conf: dict | None = None
    auth: dict | None = None

    def config(self) -> dict:
        """Public settings of the web app, read from its own script, so a new build of the site needs no change here."""
        if not self.conf:
            page = self.s.get(self.SITE + "/", timeout=TIMEOUT, headers=UA).text
            js = self.s.get(f"{self.SITE}/{re.search(r'main-[A-Za-z0-9]+[.]js', page)[0]}", timeout=TIMEOUT, headers=UA).text
            part = js[js.index("firebaseConfig:{"):][:1500]
            self.conf = {k: re.search(k + r':"([^"]+)"', part)[1]
                         for k in ("apiKey", "projectId")}
        return self.conf

    def login(self) -> str:
        """Empty when signed in, otherwise the reason."""
        if self.auth:
            return ""
        try:
            resp = self.s.post("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword", timeout=TIMEOUT,
                               params={"key": self.config()["apiKey"]},
                               json={"email": env("ARTICLESHUBB_EMAIL"), "password": env("ARTICLESHUBB_PASSWORD"), "returnSecureToken": True})
            data = resp.json()
        except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
            return f"site not reachable or changed ({exc.__class__.__name__})"
        if not resp.ok:
            return f"login failed: {(data.get('error') or {}).get('message', resp.status_code)}"
        self.auth = {"uid": data["localId"], "token": data["idToken"]}
        return ""

    def can_post_today(self) -> bool:  # checked before the article is written: a dead login costs no Gemini quota
        problem = self.login()
        if problem:
            print(f"::warning::articleshubb: {problem} (tried again in the next run)")
        return not problem

    def docs(self) -> str:
        return f"projects/{self.config()['projectId']}/databases/(default)/documents"

    def find(self, slug: str) -> bool:
        """Is there a public post with this address?"""
        resp = self.s.post(f"https://firestore.googleapis.com/v1/{self.docs()}:runQuery", timeout=TIMEOUT, json={"structuredQuery": {
            "from": [{"collectionId": "posts"}], "limit": 1,
            "where": {"fieldFilter": {"field": {"fieldPath": "slug"}, "op": "EQUAL", "value": {"stringValue": slug}}}}})
        resp.raise_for_status()
        return any("document" in r for r in resp.json())

    def publish(self, post: dict) -> PublishResult:
        problem = self.login()
        if problem:
            return PublishResult(False, "failed", f"articleshubb: {problem}")
        slug = slugify(post["title"])[:80].strip("-")
        if self.find(slug):
            slug = f"{slug}-{datetime.now(timezone.utc):%Y%m%d}"
        content = post["html"]
        if post.get("tool_url"):  # owner 2027-01-02: 3 backlinks to the tool in every article
            content = set_tool_links(content, post.get("tool", ""), post["tool_url"])
        # The site's styles show h2/h3 like normal text and drop style attributes: bold keeps them visible as headings.
        content = re.sub(r"<(h[23])>(.*?)</\1>", r"<\1><strong>\2</strong></\1>", content, flags=re.S)
        image = post.get("cover_url", "") if post.get("cover_url", "").startswith("https://") else ""
        if image:  # the site's own picture store refuses scripts, so the cover stays on the Denwix repo
            content = to_html(f"![{re.sub(r'[][]', '', post['title'])}]({post['cover_url']})") + content
        text = {"title": post["title"], "slug": slug, "content": content, "authorId": self.auth["uid"],
                "categoryName": "Technology", "categorySlug": "technology"}
        fields = {k: {"stringValue": v} for k, v in text.items()}
        fields |= {k: {"stringValue": v} if v else {"nullValue": None} for k, v in (("imageFileId", ""), ("imageUrl", image))}
        doc = f"{self.docs()}/posts/{secrets.token_hex(10)}"
        resp = self.s.post(f"https://firestore.googleapis.com/v1/{self.docs()}:commit", timeout=TIMEOUT,
                           headers={"Authorization": f"Bearer {self.auth['token']}"},
                           json={"writes": [{"update": {"name": doc, "fields": fields}, "currentDocument": {"exists": False},
                                             "updateTransforms": [{"fieldPath": f, "setToServerValue": "REQUEST_TIME"}
                                                                  for f in ("createdAt", "updatedAt")]}]})
        if not resp.ok:
            return fail(resp, "articleshubb")
        if not self.find(slug):
            return PublishResult(False, "failed", "articleshubb: saved, but the post is not public")
        return PublishResult(True, "published", url=f"{self.SITE}/post/{slug}", post_id=doc.rsplit("/", 1)[-1])


class Wix(Platform):
    """Denwix Guides: our own pages (src/wix_site.py) on a Wix headless site. Posts live in data/wix/posts; every
    publish rebuilds the whole site and uploads it as one ZIP (Wix replaces all files on each upload)."""
    name, needs = "wix", ("WIX_API_KEY",)
    min_ease = 60   # owner 2026-12-26: readability 60 or more, else the article is not posted
    per_day = 1
    start_posts = 4  # a new blog fills up to this many guides first, then per_day applies

    @staticmethod
    def store():
        from .wix_site import STORE
        (STORE / "posts").mkdir(parents=True, exist_ok=True)
        return STORE

    def available(self) -> bool:
        return super().available() and (self.store() / "site.json").exists()

    def can_post_today(self) -> bool:
        dates = [json.loads(f.read_text(encoding="utf-8"))["date"] for f in (self.store() / "posts").glob("*.json")]
        today = datetime.now(timezone.utc).date().isoformat()
        return len(dates) < self.start_posts or sum(d.startswith(today) for d in dates) < self.per_day

    @staticmethod
    def account_id() -> str:
        """The key is IST.<jwt>; the jwt payload names the account."""
        for part in env("WIX_API_KEY").split("."):
            try:
                d = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
                d = json.loads(d["data"]) if isinstance(d.get("data"), str) else d
            except (ValueError, AttributeError):
                continue
            if (d.get("tenant") or {}).get("type") == "account":
                return d["tenant"]["id"]
        return ""

    def headers(self) -> dict:
        return {"Authorization": env("WIX_API_KEY"), "wix-account-id": self.account_id(), **UA}

    def deploy(self) -> requests.Response:
        from .wix_site import build, pack
        site = json.loads((self.store() / "site.json").read_text(encoding="utf-8"))
        return self.s.post(f"{WIX_API}/headless-business-setup/v1/headless-business/{site['id']}/drop", timeout=240,
                           headers=self.headers(), files={"files": ("site.zip", pack(build(site["url"])), "application/zip")})

    def publish(self, post: dict) -> PublishResult:
        from .wix_site import slugify
        site = json.loads((self.store() / "site.json").read_text(encoding="utf-8"))
        slug = slugify(post["title"])
        path = self.store() / "posts" / f"{slug}.json"
        if path.exists() or slug in ("index", "topics", "about", "404"):
            slug = f"{slug}-{int(time.time()) % 100000}"
            path = self.store() / "posts" / f"{slug}.json"
        rec = {"slug": slug, "title": post["title"], "sub": post.get("subtitle", ""), "description": post["description"],
               "tags": [t for t in post["tags"] if t], "tool": post.get("tool", "Denwix"), "tool_url": post["tool_url"],
               "cover_url": post.get("cover_url", ""), "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "markdown": post["markdown"]}
        path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            resp = self.deploy()
        except Exception:
            path.unlink(missing_ok=True)  # not live: the next run tries again
            raise
        if not resp.ok:
            path.unlink(missing_ok=True)
            return fail(resp, "wix")
        return PublishResult(True, "published", url=f"{site['url'].rstrip('/')}/{slug}.html", post_id=slug)


# ---------------------------------------------------------------- Netlify (own static blog)
NETLIFY_API = "https://api.netlify.com/api/v1"


class Netlify(Platform):
    """Own blog on Netlify: every article is saved under data/netlify/posts and the whole site is redeployed."""
    name = "netlify"
    site_name = "denwix-tools-blog"

    @staticmethod
    def token() -> str:
        return env("NETLIFY_TOKEN") or env("NETLIFY_AUTH_TOKEN")

    def available(self) -> bool:
        return bool(self.token())

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}", **UA}

    @staticmethod
    def store():
        from .common import DATA_DIR
        d = DATA_DIR / "netlify"
        (d / "posts").mkdir(parents=True, exist_ok=True)
        return d

    def site(self) -> dict:
        path = self.store() / "site.json"
        if env("NETLIFY_SITE_ID"):
            resp = self.s.get(f"{NETLIFY_API}/sites/{env('NETLIFY_SITE_ID')}", timeout=TIMEOUT, headers=self.headers())
            if resp.ok:
                d = resp.json()
                return {"id": d["id"], "url": (d.get("ssl_url") or d.get("url")).rstrip("/") + "/"}
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        for name in (self.site_name, f"{self.site_name}-{int(time.time()) % 100000}"):
            resp = self.s.post(f"{NETLIFY_API}/sites", timeout=TIMEOUT, headers=self.headers(), json={"name": name})
            if resp.ok:
                d = resp.json()
                site = {"id": d["id"], "url": (d.get("ssl_url") or d.get("url") or f"https://{name}.netlify.app").rstrip("/") + "/"}
                path.write_text(json.dumps(site, indent=2), encoding="utf-8")
                return site
        raise RuntimeError(f"netlify site create failed: HTTP {resp.status_code} {(resp.text or '')[:150]}")

    def build_zip(self, site: dict) -> bytes:
        import io
        import zipfile
        from .common import load_settings
        from .site_builder import esc, page

        settings = json.loads(json.dumps(load_settings()))
        settings["blog"] = {**settings.get("blog", {}), "url": site["url"],
                            "title": settings.get("blog", {}).get("title") or "Denwix Tools Blog"}
        posts = sorted((json.loads(f.read_text(encoding="utf-8")) for f in (self.store() / "posts").glob("*.json")),
                       key=lambda x: x["date"], reverse=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            items = []
            for p in posts:
                url = f"{site['url']}{p['slug']}/"
                cover = f'<img src="{esc(p["cover"])}" alt="{esc(p["title"])}" style="max-width:100%;height:auto">' if p.get("cover") else ""
                body = (f'<main class="in"><article><h1>{esc(p["title"])}</h1><p><time>{p["date"][:10]}</time></p>'
                        f'{cover}{p["html"]}</article></main>')
                z.writestr(f"{p['slug']}/index.html", page(p["title"], p["description"], url, body, settings,
                                                           image=p.get("cover", ""), og_type="article"))
                items.append(f'<li><a href="{esc(url)}">{esc(p["title"])}</a><br><small>{esc(p["description"])}</small></li>')
            blog = settings["blog"]
            index = f'<main class="in"><h1>{esc(blog["title"])}</h1><ul class="posts">{"".join(items)}</ul></main>'
            z.writestr("index.html", page(blog["title"], "Guides to the free online tools on Denwix.com.",
                                          site["url"], index, settings))
            urls = "".join(f"<url><loc>{site['url']}{p['slug']}/</loc><lastmod>{p['date'][:10]}</lastmod></url>" for p in posts)
            z.writestr("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                      f"<url><loc>{site['url']}</loc></url>{urls}</urlset>")
            z.writestr("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {site['url']}sitemap.xml\n")
        return buf.getvalue()

    def deploy(self, site: dict) -> requests.Response:
        return self.s.post(f"{NETLIFY_API}/sites/{site['id']}/deploys", timeout=180, data=self.build_zip(site),
                           headers={**self.headers(), "Content-Type": "application/zip"})

    def save(self, slug: str, post: dict, date: str) -> None:
        rec = {"slug": slug, "title": post["title"], "description": post["description"], "html": post["html"],
               "cover": post.get("cover_url", ""), "date": date}
        (self.store() / "posts" / f"{slug}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")

    # Free plan: 300 credits a month, a production deploy costs 15. publish/update only save the post; flush()
    # at the end of a run makes at most ONE deploy, rationed over the billing cycle. Waiting posts go in the next one.
    cycle_day = 13          # billing cycle starts on this day of the month (Netlify email: Dec 13 - Jan 12)
    max_deploys = 16        # 16 x 15 = 240 credits, the rest stays for bandwidth and requests

    def deploy_log(self) -> list[str]:
        f = self.store() / "deploys.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def cycle_start(self, now: datetime) -> datetime:
        y, m = (now.year, now.month) if now.day >= self.cycle_day else ((now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1))
        return datetime(y, m, self.cycle_day, tzinfo=timezone.utc)

    def can_deploy(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        start = self.cycle_start(now)
        used = sum(1 for t in self.deploy_log() if datetime.fromisoformat(t) >= start)
        # pace: by day d of the ~30-day cycle, at most max_deploys * (d+1)/30 deploys
        allowed = min(self.max_deploys, int(self.max_deploys * ((now - start).days + 1) / 30) + 1)
        return used < allowed

    def deploy_now(self, site: dict) -> requests.Response | None:
        """Deploy if the credit budget allows; otherwise mark the site as waiting and return None."""
        flag = self.store() / "pending"
        if not self.can_deploy():
            flag.write_text("1", encoding="utf-8")
            log.info("netlify: deploy waits for credit budget; post goes live with the next deploy")
            return None
        resp = self.deploy(site)
        if resp.ok:
            (self.store() / "deploys.json").write_text(
                json.dumps(self.deploy_log() + [datetime.now(timezone.utc).isoformat()], indent=1), encoding="utf-8")
            flag.unlink(missing_ok=True)
        return resp

    def flush(self) -> None:
        """Deploy posts that were saved while the budget was used up, once it allows again."""
        if self.available() and (self.store() / "pending").exists() and self.can_deploy():
            resp = self.deploy_now(self.site())
            if resp is not None and not resp.ok:
                log.warning("netlify deploy failed: HTTP %s %s", resp.status_code, (resp.text or "")[:150])
            elif resp is not None:
                log.info("netlify: saved posts deployed in one deploy")

    def publish(self, post: dict) -> PublishResult:
        site = self.site()
        slug = slugify(post["title"])
        if (self.store() / "posts" / f"{slug}.json").exists():
            slug = f"{slug}-{int(time.time()) % 100000}"
        self.save(slug, post, datetime.now(timezone.utc).isoformat())
        (self.store() / "pending").write_text("1", encoding="utf-8")  # one deploy at the end of the run (flush)
        return PublishResult(True, "published", url=f"{site['url']}{slug}/", post_id=slug)

    def update(self, post_id: str, post: dict) -> PublishResult:
        f = self.store() / "posts" / f"{post_id}.json"
        date = json.loads(f.read_text(encoding="utf-8"))["date"] if f.exists() else datetime.now(timezone.utc).isoformat()
        self.save(post_id, post, date)
        site = self.site()
        (self.store() / "pending").write_text("1", encoding="utf-8")
        return PublishResult(True, "published", url=f"{site['url']}{post_id}/", post_id=post_id)


# ---------------------------------------------------------------- social posts (shared helpers)
POST_STYLE = 4  # bump to re-edit earlier social posts into a new layout


def plain(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return re.sub(r"[*_`#>]", "", text).strip()


def takeaways(markdown_text: str, n: int = 3) -> list[str]:
    """The article's own 'Key takeaways' bullets, cleaned."""
    m = re.search(r"Key takeaways\**\s*\n((?:\s*[-*]\s+.+\n?)+)", markdown_text, re.I)
    if not m:
        return []
    return [plain(re.sub(r"^\s*[-*]\s+", "", line)) for line in m.group(1).strip().splitlines()][:n]


def clip(text: str, n: int) -> str:
    text = text.strip()
    if len(text) <= n:
        return text
    cut = text[:n - 1].rsplit(" ", 1)[0].rstrip(",;:.-—")
    return cut + "…"


def first_sentence(text: str, n: int = 130) -> str:
    m = re.match(r"(.+?[.!?])(\s|$)", text.strip())
    return clip(m.group(1) if m and len(m.group(1)) >= 40 else text, n)


def post_length(text: str, url_len: int | None) -> int:
    """Some sites count every link as a fixed number of characters, whatever its real length."""
    if url_len is None:
        return len(text)
    return len(re.sub(r"https?://\S+", "x" * url_len, text))


def social_text(post: dict, limit: int, hashtags: bool = True, url_len: int | None = None) -> str:
    """A designed social post: title, short hook, the article's key takeaways, links, a few hashtags.
    Shrinks takeaways (then drops them one by one) until it fits `limit` characters."""
    tags = " ".join("#" + re.sub(r"[^A-Za-z0-9]", "", t.title()) for t in post["tags"][:3]) if hashtags else ""
    points = list(post.get("takeaways", []))
    head = f"📘 {post['title']}"
    tail = f"📖 Full guide: {post['link']}"
    if post.get("tool_url") and post["tool_url"] != post["link"]:
        tail += f"\n🛠️ Free tool: {post['tool_url']}"
    for width in (120, 100, 80, 65):
        for count in range(len(points), -1, -1):
            hook = first_sentence(post["description"], width + 20)
            body = "\n".join(f"✅ {clip(x, width)}" for x in points[:count])
            parts = [head, hook, body, tail, tags]
            text = "\n\n".join(x for x in parts if x)
            if post_length(text, url_len) <= limit:
                return text
    return clip("\n\n".join(x for x in (head, tail) if x), limit)


def fetch_image(session, url: str) -> bytes | None:
    if not url:
        return None
    try:
        r = session.get(url, timeout=TIMEOUT, headers=UA)
        return r.content if r.ok and len(r.content) < 950_000 else None
    except requests.RequestException:
        return None


# ---------------------------------------------------------------- Leaflet (blog on the owner's Bluesky account)
def leaflet_text(el, skip: tuple = ()) -> dict:
    """Plain text of an element plus its links, bold, italic and code as byte ranges (the AT Protocol way)."""
    text, facets = "", []
    kinds = {"strong": "bold", "b": "bold", "em": "italic", "i": "italic", "code": "code"}

    def walk(node) -> None:
        nonlocal text
        if isinstance(node, NavigableString):
            part = re.sub(r"\s+", " ", str(node))
            text += part.lstrip() if not text or text.endswith((" ", "\n")) else part
            return
        if node.name in skip:
            return
        if node.name == "br":
            text = text.rstrip() + "\n"
            return
        start = len(text.encode("utf-8"))
        for child in node.children:
            walk(child)
        end = len(text.encode("utf-8"))
        feature = {"$type": f"pub.leaflet.richtext.facet#{kinds[node.name]}"} if node.name in kinds else None
        if node.name == "a" and str(node.get("href", "")).startswith("http"):
            feature = {"$type": "pub.leaflet.richtext.facet#link", "uri": node["href"]}
        if feature and end > start and node is not el:
            facets.append({"index": {"byteStart": start, "byteEnd": end}, "features": [feature]})

    walk(el)
    text = text.rstrip()
    size = len(text.encode("utf-8"))
    for f in facets:
        f["index"]["byteEnd"] = min(f["index"]["byteEnd"], size)
    facets = sorted((f for f in facets if f["index"]["byteEnd"] > f["index"]["byteStart"]), key=lambda f: f["index"]["byteStart"])
    return {"plaintext": text, **({"facets": facets} if facets else {})}


def leaflet_blocks(html: str, upload) -> list[dict]:
    """Article HTML to Leaflet blocks. `upload(src)` gives (blob, width, height), or None to leave the picture out."""
    kind = "pub.leaflet.blocks."
    out: list[dict] = []

    def add(name: str, **fields) -> None:
        out.append({"$type": "pub.leaflet.pages.linearDocument#block", "block": {"$type": kind + name, **fields}})

    def items(lst, name: str) -> list[dict]:
        rows = []
        for li in lst.find_all("li", recursive=False):
            row = {"$type": f"{kind}{name}#listItem", "content": {"$type": kind + "text", **leaflet_text(li, ("ul", "ol"))}}
            sub = li.find(["ul", "ol"])
            if sub:
                sub_name = "orderedList" if sub.name == "ol" else "unorderedList"
                kids = items(sub, sub_name)
                if sub_name == name:
                    row["children"] = kids
                else:
                    row[f"{sub_name}Children"] = {"$type": kind + sub_name, "children": kids}
            rows.append(row)
        return rows

    def block(el) -> None:
        if isinstance(el, NavigableString):
            if el.strip():
                add("text", plaintext=re.sub(r"\s+", " ", str(el)).strip())
            return
        if re.fullmatch(r"h[1-6]", el.name):
            add("header", level=int(el.name[1]), **leaflet_text(el))
        elif el.name in ("ul", "ol"):
            name = "orderedList" if el.name == "ol" else "unorderedList"
            add(name, children=items(el, name))
        elif el.name == "table":
            rows = [{"cells": [leaflet_text(c) for c in tr.find_all(["th", "td"])]} for tr in el.find_all("tr")]
            add("table", rows=[r for r in rows if r["cells"]], headerRow=bool(el.find("th")), borders=True)
        elif el.name == "pre":
            lang = re.search(r"language-([\w+-]+)", " ".join((el.find("code") or el).get("class", [])))
            add("code", plaintext=el.get_text().rstrip("\n"), **({"language": lang[1]} if lang else {}))
        elif el.name == "blockquote":
            add("blockquote", **leaflet_text(el))
        elif el.name == "hr":
            add("horizontalRule")
        elif el.name == "img" or el.name == "figure" or el.find("img"):
            for img in [el] if el.name == "img" else el.find_all("img"):
                done = upload(img.get("src", ""))
                if done:
                    blob, width, height = done
                    add("image", image=blob, alt=img.get("alt", "")[:300], aspectRatio={"width": width, "height": height})
            words = leaflet_text(el) if el.name != "img" else {"plaintext": ""}
            if words["plaintext"]:
                add("text", **words, **({"textSize": "small"} if el.name == "figure" else {}))
        elif el.name in ("div", "section", "article"):
            for child in el.children:
                block(child)
        else:
            words = leaflet_text(el)
            if words["plaintext"]:
                add("text", **words)

    for top in BeautifulSoup(html, "html.parser").children:
        block(top)
    return out


class A1Articles(Platform):
    """a1articles.com: an open article site. Signs in with the owner's account and sends the article as the site's own
    "Create" page does: one text entry, a cover from its picture upload, links stay normal (dofollow) links."""
    name, needs = "a1articles", ("A1ARTICLES_EMAIL", "BOOKMARK_PASSWORD_2")
    SITE = "https://www.a1articles.com"
    inside = False

    def page(self, path: str) -> BeautifulSoup:
        resp = self.s.get(f"{self.SITE}/{path}", timeout=TIMEOUT, headers=UA)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "html.parser")

    def login(self) -> str:
        """Empty when signed in, otherwise the reason."""
        if self.inside:
            return ""
        try:
            soup = self.page("login")
            form = next(f for f in soup.find_all("form") if f.find("input", type="password"))
            if re.search("captcha|turnstile", str(form), re.I):
                return "the login has a captcha, this site cannot be automated"
            resp = self.s.post(f"{self.SITE}/login", timeout=TIMEOUT, headers={**UA, "Referer": f"{self.SITE}/login"}, data={
                "_token": form.find("input", attrs={"name": "_token"})["value"],
                "user_email": env("A1ARTICLES_EMAIL"), "user_password": env("BOOKMARK_PASSWORD_2")})
            self.inside = resp.ok and "/logout" in resp.text
        except (requests.RequestException, StopIteration, TypeError, KeyError) as exc:
            return f"site not reachable or changed ({exc.__class__.__name__})"
        return "" if self.inside else "login refused, check the email and password"

    def can_post_today(self) -> bool:  # checked before the article is written: a dead login costs no Gemini quota
        problem = self.login()
        if problem:
            print(f"::warning::a1articles: {problem} (tried again in the next run)")
            return False
        last = self.last_article()
        if last and datetime.now(timezone.utc) - parse_iso(last["at"]) < timedelta(days=30) \
                and requests.get(last["url"], timeout=TIMEOUT, headers=UA).status_code == 404:
            print(f"::notice::a1articles: waiting, the article of {last['at'][:10]} is not approved yet")
            return False
        return True

    @staticmethod
    def last_article() -> dict:
        """The newest article sent there. The site shows it to visitors only after its own approval."""
        sent = [{"url": d["url"], "at": d.get("at") or a.get("published_at") or a["created_at"]}  # both forms of the log
                for a in read_json(HISTORY_PATH, {}).get("articles", []) if (d := (a.get("destinations") or {}).get("a1articles") or {}).get("url")]
        return max(sent, key=lambda d: d["at"], default={})

    def cover(self, src: str, token: str, kind: str) -> str:
        """Puts the cover in the site's own picture store (it takes jpg, png and gif); returns its path there."""
        from io import BytesIO

        from PIL import Image
        pic = self.s.get(src, timeout=TIMEOUT, headers=UA)
        pic.raise_for_status()
        buf = BytesIO()
        Image.open(BytesIO(pic.content)).convert("RGB").save(buf, "JPEG", quality=88)
        resp = self.s.post(f"{self.SITE}/upload-a-image", params={"type": kind}, timeout=TIMEOUT, headers={**UA, "X-Requested-With": "XMLHttpRequest"},
                           data={"_token": token}, files={"file": ("cover.jpg", buf.getvalue(), "image/jpeg")})
        resp.raise_for_status()
        answer = resp.json()
        if not answer.get("path"):
            raise ValueError(f"the picture was refused: {str(answer.get('error'))[:150]}")
        return answer["path"]

    def publish(self, post: dict) -> PublishResult:
        problem = self.login()
        if problem:
            return PublishResult(False, "failed", f"a1articles: {problem}")
        html = set_tool_links(post["html"], post.get("tool", ""), post["tool_url"]) if post.get("tool_url") else post["html"]
        try:
            soup = self.page("create?new=news")
            form = next(f for f in soup.find_all("form") if f.find("input", attrs={"name": "headline"}))
            token = form.find("input", attrs={"name": "_token"})["value"]
            box, button, pick = form.select_one(".question-post-form"), form.select_one(".PostAction"), form.select_one("input.preview[data-target]")
            category = next(o["value"] for o in form.find("select", attrs={"name": "category"}).find_all("option") if o.get("value"))
            thumb = self.cover(post["cover_url"], token, pick["data-target"] if pick else "preview") if post.get("cover_url", "").startswith("https://") else ""
        except (requests.RequestException, StopIteration, TypeError, KeyError, ValueError, OSError) as exc:
            return PublishResult(False, "failed", f"a1articles: nothing sent, {exc.__class__.__name__}: {str(exc)[:200]}")
        # the site's script sends the text with its first "=" and "<" written like this, and the server turns them back
        body = html.replace("=", "##", 1).replace("<", "%#", 1)
        data = {"post_status": (button.get("data-post-t") if button else "") or "", "published_at": "", "language": "", "slug": slugify(post["title"])[:80].strip("-"),
                "title": post["title"], "description": post["description"], "tags": ",".join(post["tags"]), "category": category,
                "pagination": "0", "type": (box.get("data-type") if box else "") or "news", "ordertype": "", "thumb": thumb, "_token": token,
                "entries[0][id]": "", "entries[0][type]": "text", "entries[0][title]": "", "entries[0][body]": body, "entries[0][source]": ""}
        resp = self.s.post(form.get("action") or f"{self.SITE}/create", timeout=TIMEOUT, data=data,
                           headers={**UA, "X-Requested-With": "XMLHttpRequest", "Accept": "application/json, */*"})
        try:
            answer = resp.json()
        except ValueError:
            answer = {}
        if not resp.ok or not isinstance(answer, dict) or answer.get("status") == "error" or not answer.get("url"):
            said = answer.get("message") or answer.get("errors") if isinstance(answer, dict) else ""
            return PublishResult(False, "failed", f"a1articles: {str(said)[:250]}") if said else fail(resp, "a1articles")
        url = answer["url"]
        page = requests.get(url, timeout=TIMEOUT, headers=UA)  # without the login: what visitors see
        if not (page.ok and BeautifulSoup(page.text, "html.parser").find("a", href=post.get("tool_url") or True)):
            print(f"::notice::a1articles: saved, it waits for the site's approval: {url}")
        return PublishResult(True, "published", url=url)  # saved for good: a retry would make a copy


class Leaflet(Platform):
    """leaflet.pub blog posts. Leaflet has no posting API of its own: it shows the `site.standard.document` records in
    a Bluesky account's repository, so this uses the Bluesky login and needs no new secret. Links stay normal there.
    Its terms (read 2027-01-02) have no rule against scripts or business content; every post still passes our checks."""
    name = "leaflet"
    COLLECTION = "site.standard.document"

    def available(self) -> bool:
        return bool(Bluesky.password())

    def picture(self, src: str, auth: dict):
        """Upload one picture to the account; Leaflet takes up to 1 MB, so a bigger one is saved smaller."""
        from io import BytesIO

        from PIL import Image
        try:
            resp = self.s.get(src, timeout=TIMEOUT, headers=UA)
            if not resp.ok:
                raise ValueError(f"HTTP {resp.status_code}")
            data = resp.content
            pic = Image.open(BytesIO(data))
            size, mime = pic.size, Image.MIME[pic.format]
            if len(data) > 950_000:
                pic = pic.convert("RGB")
                pic.thumbnail((1600, 1600))
                buf = BytesIO()
                pic.save(buf, "WEBP", quality=82)
                data, size, mime = buf.getvalue(), pic.size, "image/webp"
            blob = self.s.post(f"{Bluesky.API}/com.atproto.repo.uploadBlob", timeout=TIMEOUT, data=data,
                               headers={**auth, "Content-Type": mime})
            if not blob.ok:
                raise ValueError(f"upload HTTP {blob.status_code}")
            return blob.json()["blob"], *size
        except (requests.RequestException, OSError, ValueError, KeyError) as exc:
            log.warning("leaflet: picture left out (%s): %s", exc, src)
            return None

    def record(self, post: dict, auth: dict, did: str) -> dict:
        html = set_tool_links(post["html"], post.get("tool", ""), post["tool_url"]) if post.get("tool_url") else post["html"]
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        blocks = leaflet_blocks(html, lambda src: self.picture(src, auth))
        rec = {"$type": self.COLLECTION, "site": f"https://leaflet.pub/p/{did}", "title": post["title"][:300],
               "description": post["description"][:500], "publishedAt": now, "tags": [t[:50] for t in post["tags"] if t],
               "textContent": BeautifulSoup(html, "html.parser").get_text(" ", strip=True),
               "content": {"$type": "pub.leaflet.content", "pages": [
                   {"$type": "pub.leaflet.pages.linearDocument", "id": secrets.token_hex(8), "blocks": blocks}]}}
        cover = self.picture(post["cover_url"], auth) if post.get("cover_url", "").startswith("https://") else None
        if cover:
            rec["coverImage"] = cover[0]
            blocks.insert(0, {"$type": "pub.leaflet.pages.linearDocument#block", "block": {
                "$type": "pub.leaflet.blocks.image", "image": cover[0], "alt": post["title"][:300],
                "aspectRatio": {"width": cover[1], "height": cover[2]}}})
        return rec

    def publish(self, post: dict) -> PublishResult:
        auth, did, sess = Bluesky(self.s)._session()
        if not auth:
            return fail(sess, "leaflet login (Bluesky)")
        resp = self.s.post(f"{Bluesky.API}/com.atproto.repo.createRecord", timeout=TIMEOUT, headers=auth,
                           json={"repo": did, "collection": self.COLLECTION, "record": self.record(post, auth, did)})
        if not resp.ok:
            return fail(resp, "leaflet")
        uri = resp.json()["uri"]
        url = f"https://leaflet.pub/p/{did}/{uri.rsplit('/', 1)[-1]}"
        for _ in range(6):  # Leaflet picks the record up from the network within seconds
            page = self.s.get(url, timeout=TIMEOUT, headers=UA)
            if page.ok and BeautifulSoup(page.text, "html.parser").find("a", href=post.get("tool_url") or True):
                return PublishResult(True, "published", url=url, post_id=uri)
            time.sleep(10)
        print(f"::warning::leaflet: saved, but the page does not show the article yet: {url}")
        return PublishResult(True, "published", url=url, post_id=uri)  # saved for good: a retry would make a copy


# ---------------------------------------------------------------- Bluesky (link post with card)
class Bluesky(Platform):
    """App password from BLUESKY_APP_PASSWORD or BSKY_API_KEY; handle from BLUESKY_HANDLE (default denwix.bsky.social)."""
    name, full_article = "bluesky", False
    API = "https://bsky.social/xrpc"

    @staticmethod
    def password() -> str:
        return env("BLUESKY_APP_PASSWORD") or env("BSKY_API_KEY")

    @staticmethod
    def handle() -> str:
        return (env("BLUESKY_HANDLE") or env("BSKY_HANDLE") or "denwix.bsky.social").lstrip("@")

    def available(self) -> bool:
        return bool(self.password())

    def _session(self):
        sess = self.s.post(f"{self.API}/com.atproto.server.createSession", timeout=TIMEOUT, headers=UA,
                           json={"identifier": self.handle(), "password": self.password()})
        if not sess.ok:
            return None, None, sess
        return {"Authorization": f"Bearer {sess.json()['accessJwt']}", **UA}, sess.json()["did"], sess

    def _record(self, post: dict, auth: dict) -> dict:
        """Designed post: compact link text with real link facets, takeaways, and a card with the cover."""
        text = social_text(post, 295, hashtags=False, url_len=30)
        facets = []
        for url in re.findall(r"https?://\S+", text):
            short = re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
            short = short if len(short) <= 30 else short[:28] + "…"
            text = text.replace(url, short, 1)
            start = text.encode("utf-8").index(short.encode("utf-8"))
            facets.append({"index": {"byteStart": start, "byteEnd": start + len(short.encode("utf-8"))},
                           "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]})
        record = {"$type": "app.bsky.feed.post", "text": text, "langs": ["en"], "facets": facets,
                  "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                  "embed": {"$type": "app.bsky.embed.external",
                            "external": {"uri": post["link"], "title": post["title"],
                                         "description": post["description"][:300]}}}
        img = fetch_image(self.s, post.get("cover_url", ""))
        if not img:
            log.warning("bluesky: cover not downloaded (%s)", post.get("cover_url") or "no cover")
        else:
            mime = "image/jpeg" if img[:3] == b"\xff\xd8\xff" else "image/png"
            blob = self.s.post(f"{self.API}/com.atproto.repo.uploadBlob", timeout=TIMEOUT, data=img,
                               headers={**auth, "Content-Type": mime})
            if blob.ok:
                record["embed"]["external"]["thumb"] = blob.json()["blob"]
            else:
                log.warning("bluesky: cover upload failed (HTTP %s)", blob.status_code)
        return record

    def publish(self, post: dict) -> PublishResult:
        auth, did, sess = self._session()
        if not auth:
            return fail(sess, "bluesky login")
        resp = self.s.post(f"{self.API}/com.atproto.repo.createRecord", timeout=TIMEOUT, headers=auth,
                           json={"repo": did, "collection": "app.bsky.feed.post", "record": self._record(post, auth)})
        if resp.ok:
            rkey = resp.json()["uri"].rsplit("/", 1)[-1]
            return PublishResult(True, "published", post_id=resp.json()["uri"],
                                 url=f"https://bsky.app/profile/{self.handle()}/post/{rkey}")
        return fail(resp, "bluesky")

    def update(self, post_id: str, post: dict) -> PublishResult:
        """Rewrite our own earlier post in place (same address) with the current layout."""
        auth, did, sess = self._session()
        if not auth:
            return fail(sess, "bluesky login")
        rkey = post_id.rsplit("/", 1)[-1]
        old = self.s.get(f"{self.API}/com.atproto.repo.getRecord", timeout=TIMEOUT, headers=auth,
                         params={"repo": did, "collection": "app.bsky.feed.post", "rkey": rkey})
        record = self._record(post, auth)
        if old.ok:
            record["createdAt"] = old.json()["value"].get("createdAt", record["createdAt"])
        resp = self.s.post(f"{self.API}/com.atproto.repo.putRecord", timeout=TIMEOUT, headers=auth,
                           json={"repo": did, "collection": "app.bsky.feed.post", "rkey": rkey, "record": record})
        if resp.ok:
            return PublishResult(True, "published", post_id=post_id,
                                 url=f"https://bsky.app/profile/{self.handle()}/post/{rkey}")
        return fail(resp, "bluesky edit")


PLATFORMS = [Telegraph, Blogger, WordPressCom, Ghost, Tumblr, WriteAs, Paragraph, Hashnode, ZyVOP, Whiz, Mataroa, ArticlesHubb, A1Articles, Leaflet, Wix, Netlify, Bluesky]
SECRET_NAMES = sorted({n for p in PLATFORMS for n in p.needs} | {"WRITEAS_COLLECTION", "HASHNODE_PUBLICATION_ID", "NETLIFY_TOKEN", "NETLIFY_AUTH_TOKEN", "NETLIFY_SITE_ID",
                                                                 "BLUESKY_HANDLE", "BLUESKY_APP_PASSWORD", "BSKY_API_KEY", "BSKY_HANDLE",
                                                                 "TUMBLR_CONSUMER_KEY", "TUMBLR_API_KEY", "OAUTH_CONSUMER_KEY"})


def enabled_platforms(settings: dict, session: requests.Session | None = None) -> list[Platform]:
    syn = settings["publishing"].get("syndication", {})
    off = set(syn.get("disabled", []))
    ZyVOP.status = str(syn.get("zyvop_status", "DRAFT")).upper()
    only = {x.strip() for x in env("ONLY_PLATFORMS").split(",") if x.strip()}  # one-off test runs
    return [p for cls in PLATFORMS if cls.name not in off and (not only or cls.name in only)
            and (p := cls(session)).available()]


def build_post(meta: dict, body_markdown: str, canonical_url: str, image_url: str, disclosure: str | None,
               cover_url: str = "") -> dict:
    """Everything a platform needs. `body_markdown` already has absolute image URLs."""
    tool, tool_url = meta.get("tool", "Denwix"), meta.get("tool_url", "https://denwix.com/")
    tail = f"\n\n**Try it yourself:** [{tool} on Denwix]({tool_url}). It is free and runs in your browser.\n"
    if disclosure:
        tail += f"\n---\n\n*{disclosure}*\n"
    full_md = body_markdown.strip() + tail
    return {"title": meta.get("title", ""), "description": meta.get("description", ""),
            "tags": [re.sub(r"[^a-z0-9 ]", "", t.lower()).strip() for t in meta.get("tags", []) if t][:5],
            "markdown": full_md, "html": to_html(full_md), "canonical": canonical_url,
            "link": canonical_url or tool_url, "cover_url": cover_url, "tool_url": tool_url, "tool": tool,
            "subtitle": meta.get("subtitle", ""),
            "takeaways": takeaways(body_markdown)}


def gave_up(rec: dict, max_tries: int = 3, rest_hours: int = 48) -> bool:
    """Self-repair: after max_tries failures a platform rests for rest_hours, then its tries reset and it is
    tried again (an expired token, a site outage or a full quota is usually fixed by then). Never gives up for good."""
    if rec.get("tries", 0) < max_tries:
        return False
    at = rec.get("at")
    try:
        last = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        last = None
    if last is None or (datetime.now(timezone.utc) - last).total_seconds() >= rest_hours * 3600:
        rec["tries"] = 0
        return False
    return True


def syndicate(entry: dict, post: dict, platforms: list[Platform], max_tries: int = 3) -> None:
    """Publish to every enabled platform that does not have this article yet; result kept in entry."""
    done = entry.setdefault("syndication", {})
    for p in platforms:
        rec = done.get(p.name, {})
        restyle = (rec.get("status") == "published" and not p.full_article and hasattr(p, "update")
                   and rec.get("id") and rec.get("style", 1) < POST_STYLE)
        if not restyle and (rec.get("status") == "published" or gave_up(rec, max_tries)):
            continue
        try:
            res = p.update(rec["id"], post) if restyle else p.publish(post)
        except Exception as exc:  # noqa: BLE001
            res = PublishResult(False, "failed", f"{p.name}: {exc.__class__.__name__}: {str(exc)[:150]}")
        if restyle and not res.success:
            log.warning("Could not restyle %s post: %s", p.name, res.reason)
            rec["style"] = POST_STYLE  # keep the live post as it is; do not retry every run
            continue
        done[p.name] = {"status": res.status, "url": res.url, "id": res.post_id, "reason": res.reason or None,
                        "tries": rec.get("tries", 0) + (0 if restyle else 1), "at": datetime.now(timezone.utc).isoformat(),
                        "style": POST_STYLE}
        if res.success:
            log.info("Cross-posted to %s: %s", p.name, res.url)
        else:
            log.warning("Cross-post to %s failed: %s", p.name, res.reason)
