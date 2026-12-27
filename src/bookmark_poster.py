"""Social bookmarking sites: logs in to each account and shares Denwix pages, up to 10 a day per site.

Sites and username: publishing.bookmarks in config/settings.json. Password: the secret BOOKMARK_PASSWORD.
A site with its own login goes into the optional secret BOOKMARK_ACCOUNTS, one per line: site | username | password
Any site that runs the same script (login at /login, form at /submit) can be added.
Every page is shared once per site, and Groq writes a new title and description each time (secret GROQ_API_KEY).
Posts are spread over the day. Log: data/bookmarks.json.
A captcha is never worked around: the site is skipped and reported.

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
from datetime import datetime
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
CAPTCHA = re.compile(r"g-recaptcha|h-captcha|hcaptcha|cf-turnstile|recaptcha/api\.js", re.I)
FIELDS = {  # which form field is which, matched on name, id, placeholder and label; the order matters
    "url": r"url|link|website",
    "tags": r"tag|keyword",
    "description": r"desc|content|body|story_text|detail",
    "category": r"categ",
    "title": r"title|headline|story_name",
}
SYSTEM = ("You write short listings for a social bookmarking site. Use only facts from the page data you are given. "
          "Plain, natural English. No invented numbers, reviews, prices or promises, no hype, no emoji, no links. Answer in JSON.")


class SiteProblem(RuntimeError):
    """The site cannot be used in this run; the message is safe to print."""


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
    shared = accounts("\n".join(f"{s} | {conf['username']} | {password}" for s in conf.get("sites", []))) if password else []
    return own + [a for a in shared if a["site"] not in {o["site"] for o in own}]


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
    today = sum(p["site"] == site and parse_iso(p["at"]).astimezone(tz).date() == local.date() for p in posts)
    share = min(1.0, max(0.0, (local.hour - 5) / 15))
    return max(0, min(math.ceil(conf["per_day"] * share) - today, conf["max_per_run"]))


# ---------------------------------------------------------------- text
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


def write_text(ai: GroqWriter, page: dict, posts: list[dict]) -> dict:
    earlier = [p["description"] for p in posts]
    taken = [p["title"] for p in posts if p["url"] == page["url"]]
    note, term = "", page["keyword"]
    for _ in range(6):
        prompt = (f"Page data: {json.dumps(page, ensure_ascii=False)}\n\nWrite a listing for this page of Denwix. Return JSON with "
                  '"title" (30 to 80 characters), "description" (200 to 400 characters: who it helps, what it does, one concrete '
                  'detail, in your own words, never copied from the page data) and "tags" (3 short tags: other terms people search for '
                  f'this page). The page must be found for the search term "{term}": put it near the start of the title, use it '
                  "word for word once in the first sentence of the description, at most twice in all, in natural sentences. "
                  f"Do not use these titles, they are taken: {json.dumps(taken[-15:])}" + note)
        try:
            item = json.loads(re.sub(r"^```(?:json)?|```$", "", ai.complete(SYSTEM, prompt).strip()), strict=False)
        except ValueError:
            item = {}
        item = item if isinstance(item, dict) else {}
        for k in ("title", "description"):
            if isinstance(item.get(k), str):
                item[k] = plain(item[k])
        problem = text_problem(item, page, earlier)
        if not problem and flat(item["title"]) in {flat(t) for t in taken}:
            problem = "this title is taken, write another one"
        if not problem:
            tags = [re.sub(r"[^A-Za-z0-9 -]", "", plain(str(t))).strip() for t in item["tags"]]
            first = page["keyword"].replace(".", " ").strip()
            tags = [first] + [t for t in tags if t and flat(t) != flat(first)]
            return {"title": item["title"], "description": item["description"], "tags": tags[:4]}
        note = f"\n\nYour last answer was rejected: {problem}. Write it again."
    raise GroqError(f"no usable text for {page['url']}: {problem}")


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
    for rx in wanted + [r"technolog", r"internet|web", r"software|computer", r"search engine|^seo\b", r"business"]:
        for value, text in options:
            if re.search(rx, text, re.I):
                return value
    raise SiteProblem("no fitting category in the form")


class Site:
    wait = 3

    def __init__(self, account: dict, session: requests.Session | None = None):
        self.a, self.s = account, session or requests.Session()
        self.s.headers.update(UA)

    def open(self, method: str, url: str, **kw) -> tuple[requests.Response, BeautifulSoup]:
        if urlparse(url).scheme != "https" or urlparse(url).netloc.removeprefix("www.") != self.a["site"]:
            raise SiteProblem("a form points to another address, nothing was sent")
        try:
            r = self.s.request(method, url, timeout=40, **kw)
        except requests.RequestException as exc:
            raise SiteProblem(f"no answer on {method} {urlparse(url).path} ({exc.__class__.__name__})") from None
        if r.status_code >= 400:
            said = " ".join(BeautifulSoup(r.text, "html.parser").get_text(" ").split())[:160]
            raise SiteProblem(f"HTTP {r.status_code} on {method} {urlparse(url).path}, server {r.headers.get('server', '?')}: {said}")
        return r, BeautifulSoup(r.text, "html.parser")

    @staticmethod
    def login_form(soup):
        return next((f for f in soup.find_all("form") if f.find("input", type="password")
                     and not f.find("input", attrs={"name": "password_confirmation"})), None)

    def login(self) -> None:
        r, soup = self.open("GET", urljoin(self.a["base"], "login"))
        form = self.login_form(soup)
        if not form:
            raise SiteProblem("no login form at /login")
        if CAPTCHA.search(str(form)):
            raise SiteProblem("the login has a captcha, this site cannot be automated")
        user = form.find("input", attrs={"name": re.compile("user|email|login", re.I)})
        if not user:
            raise SiteProblem("no username field in the login form")
        data = {**defaults(form), user["name"]: self.a["user"], form.find("input", type="password")["name"]: self.a["password"]}
        self.open("POST", urljoin(r.url, form.get("action") or r.url), data=data, headers={"Referer": r.url})

    def submit_form(self) -> tuple[str, object, dict]:
        r, soup = self.open("GET", urljoin(self.a["base"], "submit"))
        if self.login_form(soup):
            raise SiteProblem("login refused, check the username and password")
        best, fields = None, {}
        for form in soup.find_all("form"):
            found = map_form(form)
            if len(found) > len(fields):
                best, fields = form, found
        names = [f"{e.name}:{e['name']}" for f in soup.find_all("form") for e in form_fields(f)]
        if best is None or not {"url", "title", "description"} <= set(fields):
            raise SiteProblem(f"the submit form is not understood, fields: {', '.join(names) or 'none'}")
        if CAPTCHA.search(str(best)):
            raise SiteProblem("the submit form has a captcha, this site cannot be automated")
        return r.url, best, fields

    def post(self, page: dict, text: dict) -> str:
        """Submits one story; returns its address, or '' when the site did not show it."""
        at, form, fields = self.submit_form()
        values = {"url": page["url"], "title": text["title"], "description": text["description"], "tags": ", ".join(text["tags"])}
        data = defaults(form)
        for b in form.find_all("input", type="submit"):
            data.pop(b.get("name"), None)  # the page sends the form by script, which leaves the button out
        for key, e in fields.items():
            data[e["name"]] = pick_category(e, page) if e.name == "select" else values.get(key, "")
        try:
            r, soup = self.open("POST", urljoin(at, form.get("action") or at), files={k: (None, v) for k, v in data.items()},
                                headers={"Referer": at, "X-Requested-With": "XMLHttpRequest", "Accept": "application/json, */*"})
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
        tries = [urljoin(self.a["base"], "story/" + slugify(title, 200))]
        try:
            tries.append(self.find_story(*self.open("GET", self.a["base"]), title))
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
        if "/story/" in r.url:
            return r.url
        for a in soup.find_all("a", href=re.compile("/story/")):
            if flat(title) in flat(a.get_text()) or flat(title)[:40] in flat(a["href"]):
                return urljoin(r.url, a["href"])
        return ""


# ---------------------------------------------------------------- run
def enter(accs: list[dict], make_site, show: bool = False) -> list[tuple]:
    """Logs in to all sites at the same time: (account, site, form fields, problem) for each."""
    def one(a: dict) -> tuple:
        try:
            site = make_site(a)
            site.login()
            _, form, fields = site.submit_form()
            if show and len(accs) == 1:
                print(f"{a['site']}: {outline(form)}")
            return a, site, fields, ""
        except SiteProblem as exc:
            return a, None, {}, str(exc)
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(one, accs))


def run(settings: dict, dry_run: bool = False, ai=None, make_site=Site, sleep=time.sleep, now: datetime | None = None,
        only: str = "") -> int:
    conf = settings["publishing"]["bookmarks"]
    accs = [a for a in all_accounts(conf) if only in ("", "all") or a["site"] in re.split(r"[\s,]+", only)]
    for a in accs:
        print(f"::add-mask::{a['password']}")
    state = read_json(LOG_PATH, {})
    posts = state.setdefault("posts", [])
    all_pages = pages(read_json(TOOLS_PATH, {}), read_json(KEYWORDS_PATH, {}))
    log.info("%d Denwix pages can be shared", len(all_pages))
    ai = ai or GroqWriter(settings)

    if dry_run:
        code = 0
        for a, _, fields, problem in enter(accs, make_site, show=bool(only)):
            if problem:
                print(f"::error::{a['site']}: {problem}")
                code = 1
            else:
                print(f"{a['site']}: login OK, form fields {({k: e['name'] for k, e in fields.items()})}")
        if not accs:
            print("::notice::No logins yet: add the secret BOOKMARK_PASSWORD")
        done = {p["url"] for p in posts}
        for page in [p for p in all_pages if p["url"] not in done][::27][:8]:
            print("SAMPLE", page["url"], "|", page["keyword"], "|", json.dumps(write_text(ai, page, posts)))
        return code

    if not conf.get("enabled", True):
        return 0
    if not accs:
        print("::notice::Bookmarks are waiting for the secret BOOKMARK_PASSWORD")
        return 0
    tz = ZoneInfo(settings["schedule"].get("timezone", "UTC"))
    code, live, plan = 0, [], {}
    for n, a in enumerate(accs):
        left = 1 if only else allowance(posts, a["site"], conf, tz, now)
        done = {p["url"] for p in posts if p["site"] == a["site"]}
        start = n * 19 % max(1, len(all_pages))  # each site starts at another page, so they never show the same ones together
        todo = [p for p in all_pages[start:] + all_pages[:start] if p["url"] not in done]
        if not todo:
            print(f"::notice::{a['site']}: every Denwix page is already shared there")
        if not left or not todo:
            continue
        plan[a["site"]] = todo[:left]
    for a, site, _, problem in enter([a for a in accs if a["site"] in plan], make_site):
        if problem:
            print(f"::error::{a['site']}: {problem}")
            code = 1
        else:
            live.append({"name": a["site"], "site": site, "todo": plan[a["site"]]})

    while live:  # one post per site, a pause, then the next round
        for item in list(live):
            page = item["todo"].pop(0)
            try:
                text = write_text(ai, page, posts)
                try:
                    story = item["site"].post(page, text)
                except SiteProblem as exc:
                    posts.append({"site": item["name"], "url": page["url"], **text, "story": "", "problem": str(exc), "at": utc_now_iso()})
                    write_json(LOG_PATH, state)
                    raise
                posts.append({"site": item["name"], "url": page["url"], **text, "story": story, "at": utc_now_iso()})
                write_json(LOG_PATH, state)
                if not story:
                    raise SiteProblem(f"sent {page['url']} but the story was not found on the site; stopped here for this run")
                log.info("%s: %s -> %s", item["name"], page["url"], story)
            except (SiteProblem, GroqError) as exc:
                print(f"::error::{item['name']}: {exc}")
                code = 1
                live.remove(item)
                continue
            if not item["todo"]:
                live.remove(item)
        if live:
            sleep(conf["pause_seconds"])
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
