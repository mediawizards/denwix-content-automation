"""Social bookmarking sites: logs in to each account and shares Denwix pages, a few a day per site.

Sites and username: publishing.bookmarks in config/settings.json. Password: the secret BOOKMARK_PASSWORD.
A site with its own login goes into the optional secret BOOKMARK_ACCOUNTS, one per line: site | username | password
Any site that runs the same script (login at /login, form at /submit) can be added.
Sites with other addresses or steps are in "more_sites" (password: the secret BOOKMARK_PASSWORD_2, one post every "every_days" days each).
"approval": true = the next story is written only after the site has published the last one.
It never ends: when a site has had every page, a new round starts with the page shared longest ago. Every title and
description is new and targets the page's keyword (config/keywords.json); texts that repeat older ones are rejected.
Self-repair: failed requests, logins and lost sessions are tried again, a page that fails is replaced by another one, Gemini
writes when Groq cannot, late runs catch up, and one broken site never stops the others.
Posts are spread over the day. Log: data/bookmarks.json.
A captcha or browser check is never worked around: the site is skipped and reported.

    python -m src.bookmark_poster [--dry-run]     dry run = log in and read the form, submit nothing
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from .common import DATA_DIR, ROOT, TOOLS_PATH, load_settings, parse_iso, read_json, slugify, utc_now, utc_now_iso, write_json
from .groq_writer import GroqError, GroqWriter

log = logging.getLogger("bookmarks")
LOG_PATH = DATA_DIR / "bookmarks.json"
KEYWORDS_PATH = ROOT / "config" / "keywords.json"  # page path -> the search term that page is written for (Ubersuggest)
UA = {"User-Agent": "denwix-content-automation/1.0 (+https://denwix.com/)"}
CAPTCHA = re.compile(r"verify_?code|g-recaptcha|h-captcha|hcaptcha|cf-turnstile|recaptcha/api\.js", re.I)
FIELDS = {  # which form field is which, matched on name, id, placeholder and label; the order matters
    "url": r"url|link|website",
    "tags": r"tag|keyword",
    "description": r"desc|content|body|story_text|detail",
    "category": r"categ",
    "title": r"title|headline|story_name",
}
WALL = re.compile(r"checking your browser|just a moment|verify you are human|captcha", re.I)
TEMPORARY = {401, 403, 408, 425, 429, 500, 502, 503, 504}
UPPER = set("html css js json xml yaml csv sql svg png jpg jpeg gif webp avif bmp ico pdf seo url uri http https ssl tls dns hsts csp spf dmarc "
            "dkim ip cidr aes md5 sha hmac jwt uuid utm qr ai api h1 rgb hex hsl cmyk px rem wcag serp cpm cpc ctr roi roas ppc ascii bbcode toml "
            "xslt xpath whois mime php b64 ajax gzip mp3 wav".split())
ANGLES = ["a beginner who meets this for the first time", "the everyday problem it solves", "one feature explained in detail",
          "a developer in the middle of a project", "a student or teacher", "a small business owner", "a step in a daily workflow",
          "a common mistake it helps to avoid", "a content writer or marketer", "a quick answer to the question people search for",
          "someone who works on a phone or a shared computer", "a designer who hands work to others", "a website audit or launch checklist",
          "comparing doing it by hand with using this page", "a freelancer with several clients"]
SYSTEM = ("You write short listings for a social bookmarking site. Use only facts from the page data you are given. "
          "Do not claim anything that the page data does not say. Plain, natural English. No invented numbers, reviews, prices or promises, no hype, no emoji, no links. Answer in JSON.")


class SiteProblem(RuntimeError):
    """The site cannot be used right now; the message is safe to print."""


class Blocked(SiteProblem):
    """A captcha or a browser check: trying again would not be right."""


class TextProblem(RuntimeError):
    """No usable text for one page; other pages may work."""


# ---------------------------------------------------------------- accounts and pages
def accounts(raw: str) -> list[dict]:
    out = []
    for n, line in enumerate(raw.splitlines(), 1):
        if not line.strip() or line.strip().startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|", 2)]
        if len(parts) != 3 or not all(parts):
            print(f"::error::BOOKMARK_ACCOUNTS line {n} must be: site | username | password")
            continue
        host = re.sub(r"^https?://", "", parts[0].lower()).strip("/")
        out.append({"site": host.removeprefix("www."), "base": f"https://{host}/", "user": parts[1], "password": parts[2]})
    return out


def all_accounts(conf: dict) -> list[dict]:
    own = accounts(os.environ.get("BOOKMARK_ACCOUNTS", ""))
    password = os.environ.get("BOOKMARK_PASSWORD", "").strip()
    shared = accounts("\n".join(f"{s} | {conf['username']} | {password}" for s in conf.get("sites", []) + conf.get("weekly_sites", []))) if password else []
    more, second = [], os.environ.get("BOOKMARK_PASSWORD_2", "").strip()
    for extra in conf.get("more_sites", []) if second else []:
        more += [{**extra, **a} for a in accounts(f"{extra['site']} | {conf['username']} | {second}")]
    return own + [a for a in shared + more if a["site"] not in {o["site"] for o in own}]


def pages(db: dict, keywords: dict) -> list[dict]:
    """English Denwix pages with a description from the daily scan and a target keyword."""
    out, seen = [], set()
    for group in ("tools", "site_articles", "other_pages"):
        items = db.get(group) or []
        for rec in items.values() if isinstance(items, dict) else items:
            if not isinstance(rec, dict):
                continue
            url, about = rec.get("url") or "", rec.get("meta_description") or rec.get("description") or ""
            path = urlparse(url).path
            if (not url.startswith("https://denwix.com/") or url in seen or len(about) < 40 or rec.get("in_sitemap") is False
                    or re.match(r"/(es|de|fr|ar|hi|pt|it|ur|nl|tr|id|ru|ja|zh)(/|$)", path)
                    or path == "/blog/" or re.search(r"privacy|terms|cookie|disclaimer|contact|refund|payment", path)):
                continue
            seen.add(url)
            title = re.split(r"\s+[|\u2013\u2014-]\s+(?=Denwix)|:\s", (rec.get("title") or rec.get("name") or "").removeprefix("Denwix - "))[0]
            out.append({"url": url, "keyword": keywords.get(path) or title.strip().lower(), "name": rec.get("name") or rec.get("title") or "", "title": rec.get("title") or "",
                        "about": about, "features": [f for f in rec.get("features") or [] if len(f) < 90][:8]})
    return out


def allowance(posts: list[dict], site: str, conf: dict, tz: ZoneInfo, now: datetime | None = None) -> int:
    """How many posts this site may get now: the day's total grows from 08:00 to 20:00, late runs catch up."""
    local = (now or utc_now()).astimezone(tz)
    today = sum(p["site"] == site and bool(p.get("story", "x")) and parse_iso(p["at"]).astimezone(tz).date() == local.date() for p in posts)
    share = min(1.0, max(0.0, (local.hour - 5) / 15))
    return max(0, min(math.ceil(conf["per_day"] * share) - today, conf["max_per_run"]))


# ---------------------------------------------------------------- text
def week_over(state: dict, site: str, now: datetime) -> bool:
    """Weekly sites get one try for one post every 7 days, whether it worked or not."""
    last = state.get("weekly", {}).get(site)
    return not last or now - parse_iso(last) >= timedelta(days=7)


def rested(posts: list[dict], account: dict, tz: ZoneInfo, now: datetime) -> bool:
    """True when "every_days" days have passed since the last story. One that was sent but is not public yet counts too."""
    sent = [parse_iso(p["at"]) for p in posts if p["site"] == account["site"] and not p.get("refused")]
    return not sent or (now.astimezone(tz).date() - max(sent).astimezone(tz).date()).days >= account.get("every_days", 0)


def shingles(text: str, n: int = 6) -> set[tuple]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def flat(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def text_problem(item: dict, page: dict, earlier: list[str]) -> str:
    title, desc, tags = item.get("title"), item.get("description"), item.get("tags")
    if not isinstance(title, str) or not isinstance(desc, str) or not isinstance(tags, list):
        return "title, description or tags are missing"
    if not 20 <= len(title) <= 90:
        return f"the title has {len(title)} characters, it needs 20 to 90"
    if not 150 <= len(desc) <= 450:
        return f"the description has {len(desc)} characters, it needs 150 to 450"
    kw = flat(page["keyword"])
    if set(kw.split()) - set(flat(title).split()):
        return f"the title must contain the search term \"{page['keyword']}\""
    uses = len(re.findall(rf"\b{re.escape(kw)}\b", flat(desc)))
    if not 1 <= uses <= 2:
        return f"the description uses the exact search term \"{page['keyword']}\" {uses} times, it needs 1 or 2"
    if re.search(r"https?://|www\.|[<>]", title + desc):
        return "it contains a link or HTML"
    known = set(re.findall(r"\d+", json.dumps(page)))
    if set(re.findall(r"\d+", title + " " + desc)) - known:
        return "it contains a number that is not in the page data"
    mine = shingles(desc)
    for old in earlier + [page["about"]]:
        if mine and len(mine & shingles(old)) / len(mine) > 0.15:
            return "the description repeats an older text or the page's own description"
    return ""


def plain(text: str) -> str:
    """Plain ASCII: some of these sites answer 500 and drop the story when it has a typographic character."""
    text = re.sub(r"\s*[\u2013\u2014]\s*", ", ", text)
    text = text.translate({0x2010: "-", 0x2011: "-", 0x2212: "-", 0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2192: "to", 0xD7: "x"})
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", text).strip()


def nice(term: str) -> str:
    """html minifier -> HTML Minifier, for titles."""
    small = {"in", "a", "an", "to", "vs", "and", "or", "for", "of", "the", "by", "is", "on", "with"}
    return " ".join(w.upper() if w in UPPER else w if n and w in small else w[:1].upper() + w[1:] for n, w in enumerate(term.split()))


def polish(item: dict, term: str) -> None:
    """Capital letters where they belong, in the title and at the start of sentences."""
    for k in ("title", "description"):
        if isinstance(item.get(k), str):
            text = item[k]
            if k == "title":
                text = re.sub(r"\s+[-\u2013\u2014]\s+|\s*\u2014\s*", " | " if ":" in text else ": ", text, count=1)
                text = re.sub(rf"\b{re.escape(term)}\b", nice(term), plain(text), flags=re.I)
            text = plain(text)
            text = re.sub(rf"\b({'|'.join(sorted(UPPER - {'rem', 'hex', 'ascii'}))})\b(?!\.)", lambda m: m[0].upper(), text)
            item[k] = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m[1] + m[2].upper(), text)


class Writer:
    """Groq first; when every Groq model fails, the Gemini keys of this repo answer."""

    def __init__(self, settings: dict):
        self.groq = GroqWriter({**settings, "groq": {**settings.get("groq", {}), "max_tokens": 1500}})
        g = settings.get("gemini", {})
        self.models = [m for m in [g.get("model"), *g.get("fallback_models", [])] if m]
        self.keys = [k for n in ("", "_2", "_3", "_4", "_5") if (k := os.environ.get(f"GEMINI_API_KEY{n}", "").strip())]

    def complete(self, system: str, prompt: str) -> str:
        try:
            return self.groq.complete(system, prompt)
        except GroqError as exc:
            problem = str(exc)
        log.warning("Groq cannot answer, asking Gemini")
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}}
        for key in list(self.keys):
            for model in self.models:
                try:
                    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", json=body,
                                      headers={"x-goog-api-key": key}, timeout=60)
                    if r.ok:
                        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
                except (requests.RequestException, ValueError, KeyError, IndexError):
                    continue
            self.keys.remove(key)  # spent for this run
        raise GroqError(f"Groq and Gemini both failed: {problem}")


def write_text(ai, page: dict, posts: list[dict]) -> dict:
    same = [p for p in posts if p["url"] == page["url"]]
    earlier = [p["description"] for p in same] + [p["description"] for p in posts[-600:] if p["url"] != page["url"]]
    taken = [p["title"] for p in same]
    angle = ANGLES[(len(same) + sum(map(ord, page["url"]))) % len(ANGLES)]
    note, term = "", page["keyword"]
    for _ in range(6):
        prompt = (f"Page data: {json.dumps(page, ensure_ascii=False)}\n\nWrite a listing for this page of Denwix. Return JSON with "
                  '"title" (30 to 80 characters), "description" (200 to 400 characters: who it helps, what it does, one concrete '
                  'detail, in your own words, never copied from the page data) and "tags" (3 short tags: other terms people search for '
                  f'this page). The page must be found for the search term "{term}": put it near the start of the title, use it '
                  "word for word once in the first sentence of the description, at most twice in all, in natural sentences. "
                  f"Write it with this reader or angle in mind, without naming the reader in the title: {angle}. "
                  f"Do not use these titles, they are taken: {json.dumps(taken[-15:])}" + note)
        try:
            item = json.loads(re.sub(r"^```(?:json)?|```$", "", ai.complete(SYSTEM, prompt).strip()), strict=False)
        except ValueError:
            item = {}
        item = item if isinstance(item, dict) else {}
        polish(item, term)
        problem = text_problem(item, page, earlier)
        if not problem and flat(item["title"]) in {flat(t) for t in taken}:
            problem = "this title is taken, write another one"
        if not problem:
            tags = [re.sub(r"[^A-Za-z0-9 -]", "", plain(str(t))).strip() for t in item["tags"]]
            first = page["keyword"].replace(".", " ").strip()
            tags = [first] + [t for t in tags if t and flat(t) != flat(first)]
            return {"title": item["title"], "description": item["description"], "tags": tags[:4]}
        note = f"\n\nYour last answer was rejected: {problem}. Write it again."
    raise TextProblem(f"no usable text for {page['url']}: {problem}")


# ---------------------------------------------------------------- site
def form_fields(form) -> list:
    return [e for e in form.find_all(["input", "select", "textarea"]) if e.get("name")]


def defaults(form) -> dict:
    """What a browser would send for the untouched fields (hidden tokens, the submit button)."""
    data = {}
    for e in form_fields(form):
        kind = (e.get("type") or "text").lower() if e.name == "input" else e.name
        if kind in ("hidden", "text", "url", "submit") or (kind in ("checkbox", "radio") and e.has_attr("checked")):
            if kind != "submit" or not any(b.get("name") in data for b in form.find_all("input", type="submit")):
                data[e["name"]] = e.get("value", "")
    return data


def outline(form) -> str:
    """The form without any hidden values, to see what a site expects."""
    parts = [f"action={form.get('action')} method={form.get('method')} enctype={form.get('enctype')}"]
    for e in form.find_all(["input", "select", "textarea", "button"]):
        kind = e.get("type") or ""
        more = "" if kind in ("hidden", "password") else f" value={e.get('value')!r} {e.get('placeholder') or ''} maxlength={e.get('maxlength')}"
        if e.name == "select":
            more = " options=" + "; ".join(f"{o.get('value')}={o.get_text(strip=True)}" for o in e.find_all("option"))
        parts.append(f"{e.name} {kind} name={e.get('name')}{more}")
    page = form.find_parent("html") or form
    for sc in page.find_all("script"):
        if sc.get("src"):
            parts.append(f"script {sc['src']}")
        elif re.search(r"uniqueId|ajax|submit", sc.get_text()):
            parts += ["JS " + line.strip() for line in sc.get_text().splitlines() if line.strip()]
    return "\n  ".join(parts)


def map_form(form) -> dict:
    found: dict = {}
    for e in form_fields(form):
        kind = (e.get("type") or "text").lower() if e.name == "input" else e.name
        if kind not in ("text", "url", "search", "textarea", "select"):
            continue
        label = form.find("label", attrs={"for": e.get("id")}) if e.get("id") else None
        for text in (e["name"], " ".join([e.get("id") or "", e.get("placeholder") or "", label.get_text(" ") if label else ""])):
            key = next((k for k, rx in FIELDS.items() if k not in found and re.search(rx, text, re.I)), None)
            if key:
                found[key] = e
                break
    return found


def pick_category(select, page: dict) -> str:
    options = [(o.get("value", o.get_text(strip=True)), o.get_text(" ", strip=True)) for o in select.find_all("option")]
    options = [o for o in options if o[0] not in ("", "0")]
    seo = re.search(r"seo|search engine|keyword|backlink|meta|schema|sitemap|serp|crawl|robots", page["url"] + " " + page["name"], re.I)
    wanted = [r"search engine|^seo\b"] if seo else []
    for rx in wanted + [r"technolog|^tech\b", r"internet|web", r"software|computer", r"search engine|^seo\b", r"business"]:
        for value, text in options:
            if re.search(rx, text, re.I):
                return value
    raise SiteProblem("no fitting category in the form")


class Site:
    wait = 3
    inside = False
    refusal = ""  # what the site said when the login failed
    page = None  # the last submit page, for the dry run
    needed = {"url", "title", "description"}

    def __init__(self, account: dict, session: requests.Session | None = None):
        self.a, self.s = account, session or requests.Session()
        self.s.headers.update(UA)

    def open(self, method: str, url: str, **kw) -> tuple[requests.Response, BeautifulSoup]:
        if urlparse(url).scheme != "https" or urlparse(url).netloc.removeprefix("www.") != self.a["site"]:
            raise SiteProblem("a form points to another address, nothing was sent")
        path, problem = urlparse(url).path, ""
        if self.a.get("delay"):  # the crawl delay its robots.txt asks for
            time.sleep(self.a["delay"] if self.wait else 0)
        for attempt in range(3 if method == "GET" or path.rstrip("/").endswith("/login") else 1):  # a story is never sent twice
            if attempt:
                time.sleep(self.wait * 3 ** attempt)
            try:
                r = self.s.request(method, url, timeout=30, **kw)
            except requests.RequestException as exc:
                problem = f"no answer on {method} {path} ({exc.__class__.__name__})"
                continue
            if r.status_code < 400:
                break
            said = " ".join(BeautifulSoup(r.text, "html.parser").get_text(" ").split())[:160]
            problem = f"HTTP {r.status_code} on {method} {path}, server {r.headers.get('server', '?')}: {said}"
            if WALL.search(said):
                raise Blocked(problem)
            if r.status_code not in TEMPORARY:
                raise SiteProblem(problem)
        else:
            raise SiteProblem(problem)
        return r, BeautifulSoup(r.text, "html.parser")

    @staticmethod
    def login_form(soup):
        return next((f for f in soup.find_all("form") if f.find("input", type="password")
                     and not f.find("input", attrs={"name": "password_confirmation"})), None)

    def login(self) -> None:
        where = self.a.get("login", "login")
        r, soup = self.open("GET", urljoin(self.a["base"], where))
        form = self.login_form(soup)
        if not form:
            raise SiteProblem(f"no login form at /{where}")
        if CAPTCHA.search(str(form)):
            raise Blocked("the login has a captcha, this site cannot be automated")
        user = form.find("input", attrs={"name": re.compile("user|email|login", re.I)})
        if not user:
            raise SiteProblem("no username field in the login form")
        data = {**defaults(form), user["name"]: self.a["user"], form.find("input", type="password")["name"]: self.a["password"]}
        _, soup = self.open("POST", urljoin(r.url, form.get("action") or r.url), data=data, headers={"Referer": r.url})
        said = [t for e in soup.select(".invalid-feedback, .help-block, .error-summary, .alert") if (t := " ".join(e.get_text(" ").split()))]
        self.refusal = f" (the site says: {' / '.join(dict.fromkeys(said))[:200]})" if said and self.login_form(soup) else ""

    def submit_form(self) -> tuple[str, object, dict]:
        where = urljoin(self.a["base"], self.a.get("submit", "submit"))
        r, soup = self.open("GET", where)
        if self.login_form(soup) and self.inside:  # the session ran out in the middle of a run
            self.login()
            r, soup = self.open("GET", where)
        self.page = soup
        if self.login_form(soup):
            raise SiteProblem("login refused, check the username and password" + self.refusal)
        best, fields = None, {}
        for form in soup.find_all("form"):
            found = map_form(form)
            if len(found) > len(fields):
                best, fields = form, found
        self.inside = True
        names = [f"{e.name}:{e['name']}" for f in soup.find_all("form") for e in form_fields(f)]
        if best is None or not self.needed <= set(fields):
            raise SiteProblem(f"the submit form is not understood, fields: {', '.join(names) or 'none'}")
        if CAPTCHA.search(str(best)):
            raise Blocked("the submit form has a captcha, this site cannot be automated")
        return r.url, best, fields

    def post(self, page: dict, text: dict) -> str:
        """Submits one story; returns its address, or '' when the site did not show it."""
        at, form, fields = self.submit_form()
        values = {"url": page["url"], "title": text["title"], "description": text["description"], "tags": ", ".join(text["tags"])}
        data = defaults(form)
        script = not self.a.get("plain")  # "plain": the browser sends the form itself, without a script
        for b in form.find_all("input", type="submit") if script else []:
            data.pop(b.get("name"), None)  # the page sends the form by script, which leaves the button out
        for key, e in fields.items():
            data[e["name"]] = pick_category(e, page) if e.name == "select" else values.get(key, "")
        try:
            r, soup = self.open("POST", urljoin(at, form.get("action") or at), files={k: (None, v) for k, v in data.items()},
                                headers={"Referer": at, **({"X-Requested-With": "XMLHttpRequest", "Accept": "application/json, */*"} if script else {})})
        except SiteProblem:  # these sites often save the story and then answer with an error 500: look for it
            found = self.live_story(page["url"], text["title"])
            if found:
                return found
            raise
        try:
            answer = r.json()
        except ValueError:
            answer = {}
        if isinstance(answer, dict) and answer and not answer.get("success"):
            raise SiteProblem(f"the site refused the story: {str(answer.get('error_message') or answer.get('errors') or answer)[:200]}")
        found = answer["url"] if isinstance(answer, dict) and "/story/" in str(answer.get("url")) else self.find_story(r, soup, text["title"])
        return found or self.live_story(page["url"], text["title"])

    def live_story(self, url: str, title: str) -> str:
        """The story's public address, only when that page really shows our link."""
        time.sleep(self.wait)
        if self.a.get("check") == "home":  # its robots.txt closes /story/: the front page shows the link too
            r, soup = self.open("GET", self.a["base"])
            return (self.find_story(r, soup, title) or r.url) if soup.find("a", href=url) else ""
        tries = [] if self.a.get("lists") else [urljoin(self.a["base"], "story/" + slugify(title, 200))]
        for where in ["", *self.a.get("lists", [])]:
            try:
                tries.append(self.find_story(*self.open("GET", urljoin(self.a["base"], where)), title))
            except SiteProblem:
                pass
        for address in dict.fromkeys(t for t in tries if t):
            try:
                r, soup = self.open("GET", address)
            except SiteProblem:
                continue
            if soup.find("a", href=url):
                return r.url
        return ""

    @staticmethod
    def find_story(r, soup, title: str) -> str:
        def flat(t: str) -> str:
            return re.sub(r"[^a-z0-9]+", "", t.lower())
        if re.search(r"/story/(?!submit|all\b)", r.url):
            return r.url
        for a in soup.find_all("a", href=re.compile("/story/")):
            if flat(title) in flat(a.get_text()) or flat(title)[:40] in flat(a["href"]):
                return urljoin(r.url, a["href"])
        return ""


class StepSite(Site):
    """Pligg/Plikli sites: the address first, then the text, then a preview to confirm. Every step is a form with a
    hidden "phase"; the public lists of the account tell which stories wait and which are published."""
    needed = {"url"}

    def own_list(self, name: str) -> dict[str, str]:
        """Stories of this account in its public list "new" or "published": title -> address."""
        r, soup = self.open("GET", urljoin(self.a["base"], f"user/{self.a['user']}/{name}/"))
        links = [a for box in soup.select("div.stories .title h2") for a in box.find_all("a", href=True)]
        return {flat(a.get_text()): urljoin(r.url, a["href"]) for a in links}

    def approved(self, title: str) -> bool:
        return flat(title) in self.own_list("published")

    @staticmethod
    def step(soup):
        return next((f for f in soup.find_all("form") if f.find("input", attrs={"name": "phase"})), None)

    def post(self, page: dict, text: dict) -> str:
        at, form, _ = self.submit_form()
        values = {"url": page["url"], "title": text["title"], "description": text["description"], "tags": ", ".join(text["tags"])}
        titled, seen = False, set()
        for _ in range(4):
            phase = form.find("input", attrs={"name": "phase"}).get("value")
            if phase in seen:
                raise SiteProblem(f"the site stayed at step {phase}: {self.complaint(soup)}")
            seen.add(phase)
            if CAPTCHA.search(str(form)):
                raise Blocked("the submit form has a captcha, this site cannot be automated")
            fields, data = map_form(form), defaults(form)
            for key, e in fields.items():
                if phase != "1" and key == "url":
                    continue
                data[e["name"]] = pick_category(e, page) if e.name == "select" else values.get(key, "")
            titled = titled or "title" in fields
            r, soup = self.open("POST", urljoin(at, form.get("action") or at), data=data, headers={"Referer": at})
            at, form = r.url, self.step(soup)
            if form is None:
                break
        if not titled:
            raise SiteProblem(f"the site did not ask for the text: {self.complaint(soup)}")
        time.sleep(self.wait)
        for name in ("new", "published"):
            found = self.own_list(name).get(flat(text["title"]))
            if found:
                return found
        log.info("%s answered at %s: %s", self.a["site"], r.url, self.complaint(soup))
        return ""

    @staticmethod
    def complaint(soup) -> str:
        box = soup.select_one(".alert, .error, .submit_error, .text-danger")
        return " ".join((box or soup).get_text(" ").split())[:200]


class TwoStepSite(Site):
    """Sites with /story/submitarticle: the address is sent first, the next page asks for the text."""
    needed = {"url"}

    @staticmethod
    def story_form(soup):
        return next((f for f in soup.find_all("form") if any(e["name"].startswith("Story[") for e in form_fields(f))), None)

    def post(self, page: dict, text: dict) -> str:
        at, form, _ = self.submit_form()
        values = {"url": page["url"], "title": text["title"], "description": text["description"], "tags": ", ".join(text["tags"])}
        seen, titled = [], False
        while form is not None and len(seen) < 3:
            names = {e["name"] for e in form_fields(form)}
            if names in seen:
                raise SiteProblem(f"the site did not take the form: {self.complaint(form)}")
            seen.append(names)
            if CAPTCHA.search(str(form)):
                raise Blocked("the submit form has a captcha, this site cannot be automated")
            fields, data = map_form(form), defaults(form)
            if len(seen) > 1 and not {"title", "description"} <= set(fields):
                raise SiteProblem(f"the second form is not understood: {outline(form)[:900]}")
            for key, e in fields.items():
                data[e["name"]] = pick_category(e, page) if e.name == "select" else values[key]
            titled = titled or "title" in fields
            multipart = "multipart" in (form.get("enctype") or "")
            body = {"files": {k: (None, v) for k, v in data.items()}} if multipart else {"data": data}
            r, soup = self.open("POST", urljoin(at, form.get("action") or at), headers={"Referer": at}, **body)
            at, form = r.url, self.story_form(soup)
        if not titled:
            raise SiteProblem(f"the site did not ask for the text: {StepSite.complaint(soup)}")
        return self.live_story(page["url"], text["title"])

    @staticmethod
    def complaint(form) -> str:
        said = [" ".join(e.get_text(" ").split()) for e in form.select(".invalid-feedback, .help-block, .error-summary, .alert")]
        return (" / ".join(t for t in said if t) or outline(form))[:400]


KINDS = {"steps": StepSite, "two-step": TwoStepSite}


def site_for(account: dict, session: requests.Session | None = None) -> Site:
    return KINDS.get(account.get("kind"), Site)(account, session)


def waits(site, name: str, history: list[dict], now: datetime) -> str:
    """Why this site gets no story now: the last one is not published yet. After 30 days without an answer it is free again."""
    last = max((p for p in history if p["site"] == name and not p.get("refused")), key=lambda p: p["at"], default=None)
    if not last or now - parse_iso(last["at"]) >= timedelta(days=30) or site.approved(last["title"]):
        return ""
    return f"waiting: the story of {last['at'][:10]} is not approved yet"


# ---------------------------------------------------------------- memory
def load_state() -> tuple[dict, list[dict]]:
    """The current log and every post ever made. Old months move to data/bookmarks-archive/ so the log stays small."""
    state = read_json(LOG_PATH, {})
    posts = state.setdefault("posts", [])
    state.setdefault("sites", {})
    folder = LOG_PATH.with_name("bookmarks-archive")
    first = utc_now().replace(day=1)
    keep = (first - timedelta(days=1)).strftime("%Y-%m")  # this month and the one before stay in the log
    old: dict[str, list] = {}
    for p in posts:
        if p["at"][:7] < keep:
            old.setdefault(p["at"][:7], []).append(p)
    for month, items in old.items():
        path = folder / f"{month}.json"
        known = read_json(path, {}).get("posts", [])
        have = {(p["site"], p["url"], p["at"]) for p in known}
        write_json(path, {"posts": known + [p for p in items if (p["site"], p["url"], p["at"]) not in have]})
    if old:
        state["posts"] = [p for p in posts if p["at"][:7] >= keep]
        write_json(LOG_PATH, state)
    archive = [p for f in sorted(folder.glob("*.json")) for p in read_json(f, {}).get("posts", [])]
    return state, archive


def queue(all_pages: list[dict], history: list[dict], site: str) -> list[dict]:
    """Endless rounds: pages this site never had come first, then the ones shared longest ago."""
    count: dict[str, int] = {}
    last: dict[str, str] = {}
    for p in history:
        if p["site"] == site:
            count[p["url"]] = count.get(p["url"], 0) + 1
            last[p["url"]] = max(last.get(p["url"], ""), p["at"])
    start = sum(map(ord, site)) * 19 % max(1, len(all_pages))  # each site starts at another page
    turned = all_pages[start:] + all_pages[:start]
    return sorted(turned, key=lambda p: (count.get(p["url"], 0), last.get(p["url"], "")))


# ---------------------------------------------------------------- run
def enter(accs: list[dict], make_site, show: bool = False, sleep=time.sleep) -> list[tuple]:
    """Logs in to all sites at the same time: (account, site, form fields, problem) for each. A failed one gets a second try."""
    def one(a: dict) -> tuple:
        problem, site = "", None
        for attempt in range(2):
            if attempt:
                sleep(45)
            try:
                site = make_site(a)
                site.login()
                _, form, fields = site.submit_form()
                if show:
                    print(f"{a['site']}: {outline(form)}")
                return a, site, fields, ""
            except Blocked as exc:
                return a, None, {}, str(exc)
            except SiteProblem as exc:
                problem = str(exc)
        if show and site is not None and site.page is not None:  # a form we do not know yet
            for form in site.page.find_all("form"):
                print(f"{a['site']}: {outline(form)}")
            print("LINKS", sorted({x["href"].split("?_")[0] for x in site.page.find_all("a", href=True) if re.search("create|submit|new", x["href"])})[:40])
        return a, None, {}, problem
    with ThreadPoolExecutor(15) as pool:
        return list(pool.map(one, accs))


def report(state: dict, history: list[dict], problems: dict[str, str], ok: set[str], now: datetime) -> int:
    """A short failure is only a warning, the next run repairs it. A site that is down for 36 hours raises one alert every 3 days."""
    code = 0
    for site in ok:
        state["sites"].pop(site, None)
    for site, problem in problems.items():
        rec = state["sites"].setdefault(site, {"since": now.isoformat(timespec="seconds")})
        rec["problem"] = problem[:300]
        down = now - parse_iso(rec["since"])
        quiet = rec.get("alerted") and now - parse_iso(rec["alerted"]) < timedelta(days=3)
        if down >= timedelta(hours=36) and not quiet:
            rec["alerted"] = now.isoformat(timespec="seconds")
            print(f"::error::{site} has not worked for {int(down.total_seconds() // 3600)} hours: {problem}")
            code = 1
        else:
            print(f"::warning::{site}: {problem} (tried again in the next run)")
    return code


def run(settings: dict, dry_run: bool = False, ai=None, make_site=site_for, sleep=time.sleep, now: datetime | None = None,
        only: str = "") -> int:
    conf = settings["publishing"]["bookmarks"]
    accs = [a for a in all_accounts(conf) if only in ("", "all") or a["site"] in re.split(r"[\s,]+", only)]
    for a in accs:
        print(f"::add-mask::{a['password']}")
    state, archive = load_state()
    posts = state["posts"]
    all_pages = pages(read_json(TOOLS_PATH, {}), read_json(KEYWORDS_PATH, {}))
    log.info("%d Denwix pages, %d posts so far", len(all_pages), len(archive) + len(posts))
    if not all_pages:
        print("::error::data/tools.json has no pages to share")
        return 1
    ai = ai or Writer(settings)
    clock, began = now or utc_now(), time.monotonic()

    if dry_run:
        code = 0
        for a, site, fields, problem in enter(accs, make_site, show=bool(only), sleep=sleep):
            if problem:
                print(f"::error::{a['site']}: {problem}")
                code = 1
            else:
                if a.get("approval"):  # where are the stories of this account?
                    for name in ("new", "published", "history"):
                        r, soup = site.open("GET", urljoin(a["base"], f"user/{a['user']}/{name}/"))
                        print(f"{a['site']} {name}: {r.url} {len(r.text)} {' '.join((soup.title or soup).get_text(' ').split())[:80]} | {list(site.own_list(name))[:5]}")
                print(f"{a['site']}: login OK, form fields {({k: e['name'] for k, e in fields.items()})}")
        if not accs:
            print("::notice::No logins yet: add the secret BOOKMARK_PASSWORD")
        for page in [] if only else all_pages[::29][:8]:  # a check of named sites needs no AI texts
            print("SAMPLE", page["url"], "|", page["keyword"], "|", json.dumps(write_text(ai, page, archive + posts)))
        return code

    if not conf.get("enabled", True):
        return 0
    if not accs:
        print("::notice::Bookmarks are waiting for the secret BOOKMARK_PASSWORD")
        return 0
    tz = ZoneInfo(settings["schedule"].get("timezone", "UTC"))
    weekly = {s.replace("www.", "") for s in conf.get("weekly_sites", [])}
    left = {a["site"]: 1 if only else int(week_over(state, a["site"], clock)) if a["site"] in weekly
            else 0 if not rested(posts, a, tz, clock)
            else allowance(posts, a["site"], {**conf, "per_day": a.get("per_day", conf["per_day"])}, tz, clock) for a in accs}
    for name in weekly & {s for s, n in left.items() if n}:
        state.setdefault("weekly", {})[name] = clock.isoformat(timespec="seconds")
    problems, ok, live = {}, set(), []
    for a, site, _, problem in enter([a for a in accs if left[a["site"]]], make_site, sleep=sleep):
        if problem:
            problems[a["site"]] = problem
            continue
        if a.get("approval"):
            try:
                reason = waits(site, a["site"], archive + posts, clock)
            except SiteProblem as exc:
                problems[a["site"]] = str(exc)
                continue
            if reason:
                print(f"::notice::{a['site']}: {reason}")
                ok.add(a["site"])
                continue
        live.append({"name": a["site"], "site": site, "left": left[a["site"]], "bad": 2 if a["site"] in weekly or a.get("every_days") else 0,
                     "todo": queue(all_pages, archive + posts, a["site"])})

    ai_down = ""
    while live and not ai_down:  # one post per site, a pause, then the next round
        for item in list(live):
            if time.monotonic() - began > conf.get("max_minutes", 35) * 60:  # the log must be saved before the job is stopped
                log.info("Time is up, the next run goes on")
                live = []
                break
            name, page = item["name"], item["todo"].pop(0)
            try:
                text = write_text(ai, page, archive + posts)
            except TextProblem as exc:  # this page is skipped today, the next one takes its place
                log.warning("%s", exc)
                item["bad"] += 1
            except GroqError as exc:
                ai_down = str(exc)
                break
            else:
                story, problem, refused = "", "", False
                try:
                    story = item["site"].post(page, text)
                    problem = "" if story else f"sent {page['url']} but the story was not found on the site"
                except SiteProblem as exc:
                    problem, refused = str(exc), True
                posts.append({"site": name, "url": page["url"], **text, "story": story, "at": utc_now_iso(),
                              **({"problem": problem} if problem else {}), **({"refused": True} if refused else {})})
                write_json(LOG_PATH, state)
                if story:
                    log.info("%s: %s -> %s", name, page["url"], story)
                    ok.add(name)
                    problems.pop(name, None)
                    item["left"] -= 1
                    item["bad"] = 0
                else:
                    log.warning("%s: %s; trying another page", name, problem)
                    item["bad"] += 1
                    if name not in ok:
                        problems[name] = problem
            if not item["left"] or not item["todo"] or item["bad"] >= 3:
                live.remove(item)
        if live and not ai_down:
            sleep(conf["pause_seconds"])
    if ai_down:
        problems["AI texts"] = ai_down
    elif ok:
        ok.add("AI texts")
    for name in weekly & set(problems):  # a closed weekly site is expected: no alert
        print(f"::notice::{name}: {problems.pop(name)} (tried again next week)")
    code = report(state, archive + posts, problems, ok, clock)
    write_json(LOG_PATH, state)
    return code


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="", help="one post right now: one or more sites, or all")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    return run(load_settings(), args.dry_run, only=args.only.strip().lower().replace("www.", ""))


if __name__ == "__main__":
    sys.exit(main())
