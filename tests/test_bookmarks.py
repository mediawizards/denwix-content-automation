import json
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from src import bookmark_poster as bp
from src.common import read_json, write_json

LOGIN = ('<form action="https://b.example/login" method="post"><input name="username"><input type="hidden" name="resubmit" value="">'
         '<input type="password" name="password"><input type="submit" name="submit" value="Login"></form>')
SUBMIT = ('<form action="/submit" method="post"><input type="hidden" name="tok" value="t1"><input name="title"><input name="url">'
          '<select name="category"><option value="">Pick</option><option value="2">Search Engine Optimization</option>'
          '<option value="4">Technology</option></select><input name="tag"><textarea name="description"></textarea>'
          '<input type="submit" name="submit" value="Go"></form>')
PAGES = {"tools": [{"url": f"https://denwix.com/{n}/", "name": n, "title": n, "meta_description": "about " * 10 + n} for n in ("seo-checker", "json-viewer", "qr", "gzip", "b64")]
         + [{"url": "https://denwix.com/de/x/", "meta_description": "x" * 60}, {"url": "https://denwix.com/privacy-policy/", "meta_description": "x" * 60}]}
CONF = {"publishing": {"bookmarks": {"per_day": 10, "max_per_run": 4, "pause_seconds": 0}}, "schedule": {"timezone": "Asia/Karachi"}}
NOON = datetime.now(timezone.utc).replace(hour=9, minute=0)


class Web:
    answer = None
    crash = wall = False
    logout_after = down = calls = 0
    """A small copy of the bookmarking site."""

    def __init__(self, password="pw", submit=SUBMIT, show=True):
        self.headers, self.password, self.submit, self.show, self.ok, self.sent = {}, password, submit, show, False, []

    def request(self, method, url, data=None, files=None, **kw):
        text, at = "<p>home</p>", url
        self.calls += 1
        if self.wall:
            return SimpleNamespace(status_code=403, text="Checking your browser", url=at, headers={})
        if self.down:
            self.down -= 1
            return SimpleNamespace(status_code=401, text="", url=at, headers={})
        if method == "POST" and url.endswith("/login"):
            self.ok = data["password"] == self.password and data["resubmit"] == "" and data["submit"] == "Login"
        elif url.endswith("/login"):
            text = LOGIN
        elif "/story/" in url:
            if any(url.endswith(bp.slugify(d["title"], 200)) for d in self.sent) and self.show:
                text = f'<a href="{self.sent[-1]["url"]}">x</a>'
        elif url.endswith("/submit"):
            text = self.submit if self.ok else LOGIN
            if method == "POST":
                data = {k: v[1] for k, v in files.items()}
                assert "submit" not in data and kw["headers"]["X-Requested-With"] == "XMLHttpRequest"
                self.sent.append(data)
                if len(self.sent) == self.logout_after:
                    self.ok = False
                if self.crash:
                    return SimpleNamespace(status_code=500, text="", url=at, headers={})
                if self.answer:
                    text = json.dumps(self.answer)
                    return SimpleNamespace(status_code=200, text=text, url=at, headers={}, json=lambda: self.answer)
                text = f'<a href="/story/s{len(self.sent)}">{data["title"]}</a>' if self.show else "<p>?</p>"
        return SimpleNamespace(status_code=200, text=text, url=at, headers={}, json=lambda: json.loads(text))


class AI:
    n = 0

    def complete(self, system, prompt):
        AI.n += 1
        words = " ".join(f"w{chr(97 + AI.n % 26)}{chr(97 + AI.n // 26)}{chr(97 + i)}" for i in range(25)).replace("0", "")
        kw = re.search(r'search term "([^"]+)"', prompt)[1]
        return json.dumps({"title": f"{kw}: listing title number {words[:4]}", "description": f"This {kw} helps. " + words + " " + words[:40], "tags": ["seo", "web, tools"]})


@pytest.fixture
def go(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "LOG_PATH", tmp_path / "b.json")
    monkeypatch.setattr(bp, "TOOLS_PATH", tmp_path / "t.json")
    write_json(bp.TOOLS_PATH, PAGES)
    monkeypatch.setattr(bp, "KEYWORDS_PATH", tmp_path / "k.json")
    monkeypatch.setattr(bp.Site, "wait", 0)
    monkeypatch.setenv("BOOKMARK_ACCOUNTS", "https://b.example/ | me | pw")

    def call(web, **kw):
        return bp.run(CONF, ai=AI(), make_site=lambda a: bp.Site(a, web), sleep=lambda s: None, now=NOON, **kw)
    return call


def test_accounts():
    got = bp.accounts("www.b.example | me | p|w\n\nbroken line")
    assert [(a["site"], a["base"], a["password"]) for a in got] == [("b.example", "https://www.b.example/", "p|w")]


def test_shared_password_and_own_login(monkeypatch):
    monkeypatch.setenv("BOOKMARK_ACCOUNTS", "b.example | other | x")
    monkeypatch.setenv("BOOKMARK_PASSWORD", "pw")
    got = bp.all_accounts({"username": "me", "sites": ["www.b.example", "c.example"]})
    assert [(a["site"], a["user"], a["password"]) for a in got] == [("b.example", "other", "x"), ("c.example", "me", "pw")]


def test_pages_skip_languages_and_legal():
    assert len(bp.pages(PAGES, {})) == 5


def test_posts_each_page_once_and_then_starts_again(go, monkeypatch):
    monkeypatch.setattr(bp, "allowance", lambda *a: 4)
    web = Web()
    for _ in range(3):
        assert go(web) == 0
    urls = [x["url"] for x in web.sent]
    assert len(urls) == 12 and len(set(urls[:5])) == 5 and urls[5:10] == urls[:5]  # a new round in the same order, never stops
    assert len({x["description"] for x in web.sent}) == len({x["title"] for x in web.sent}) == 12
    seo = next(x for x in web.sent if "seo-checker" in x["url"])
    assert seo["category"] == "2" and seo["tok"] == "t1" and seo["tag"].startswith("seo-checker, ")
    assert next(x for x in web.sent if "gzip" in x["url"])["category"] == "4"


def test_old_months_move_to_the_archive_and_still_count(go):
    old = [{"site": "b.example", "url": f"https://denwix.com/{n}/", "title": n, "description": "d " + n, "tags": [], "story": "x",
            "at": "2020-01-05T00:00:00+00:00"} for n in ("seo-checker", "json-viewer", "qr", "gzip")]
    write_json(bp.LOG_PATH, {"posts": old})
    web = Web()
    assert go(web, only="all") == 0
    assert web.sent[0]["url"] == "https://denwix.com/b64/"
    assert len(read_json(bp.LOG_PATH, {})["posts"]) == 1
    assert len(read_json(bp.LOG_PATH.with_name("bookmarks-archive") / "2020-01.json", {})["posts"]) == 4


def test_lost_session_and_short_outage_are_repaired(go):
    web = Web()
    web.logout_after, web.down = 1, 2
    assert go(web) == 0 and len(web.sent) == 4


def test_browser_check_is_not_retried(go):
    web = Web()
    web.wall = True
    assert go(web) == 0 and web.calls == 1 and not web.sent


def test_alert_after_36_hours_once(capsys):
    state, t = {"sites": {}}, datetime(2026, 12, 27, tzinfo=timezone.utc)
    at = [bp.report(state, [], {"b": "HTTP 500"}, set(), t + bp.timedelta(hours=h)) for h in (0, 35, 37, 43, 37 + 73)]
    assert at == [0, 0, 1, 0, 1]
    bp.report(state, [], {}, {"b"}, t)
    assert state["sites"] == {}


def test_gemini_writes_when_groq_is_down(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    w = bp.Writer({"gemini": {"model": "g"}})
    monkeypatch.setattr(w.groq, "complete", lambda *a: (_ for _ in ()).throw(bp.GroqError("quota")))
    answer = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
    monkeypatch.setattr(bp.requests, "post", lambda *a, **k: SimpleNamespace(ok=True, json=lambda: answer))
    assert w.complete("s", "p") == "{}"
    monkeypatch.setattr(bp.requests, "post", lambda *a, **k: SimpleNamespace(ok=False))
    with pytest.raises(bp.GroqError):
        w.complete("s", "p")


def test_titles_look_right():
    item = {"title": "html minifier \u2014 free html tool", "description": "html minifier for css files. it works."}
    bp.polish(item, "html minifier")
    assert item == {"title": "HTML Minifier: free HTML tool", "description": "HTML minifier for CSS files. It works."}


def test_refused_story_is_not_sent_again(go, capsys):
    web = Web()
    web.answer = {"success": False, "error_message": "Url already exists"}
    assert go(web, only="b.example") == 0 and "already exists" in capsys.readouterr().out
    assert len({x["url"] for x in web.sent}) == 3  # three pages tried, none of them twice
    web.answer = {"success": True, "url": "https://b.example/story/x"}
    assert go(web, only="b.example") == 0
    assert len({x["url"] for x in web.sent}) == 4
    assert read_json(bp.LOG_PATH, {})["posts"][3]["story"] == "https://b.example/story/x"


def test_error_500_after_saving(go):
    web = Web()
    web.crash = True
    assert go(web, only="all") == 0
    assert read_json(bp.LOG_PATH, {})["posts"][0]["story"].startswith("https://b.example/story/")
    web.show = False
    go(web, only="all")
    assert not read_json(bp.LOG_PATH, {})["posts"][-1]["story"]


def test_text_is_plain_ascii():
    assert bp.plain("SHA\u2011256 \u2013 it\u2019s caf\u00e9\u202fok \u2705") == "SHA-256, it's cafe ok"


def test_only_sends_one(go):
    web = Web()
    assert go(web, only="b.example") == 0 and len(web.sent) == 1
    assert go(web, only="other.example") == 0 and len(web.sent) == 1


def test_dry_run_sends_nothing(go):
    web = Web()
    assert go(web, dry_run=True) == 0 and not web.sent and not bp.LOG_PATH.exists()


def test_wrong_password_captcha_and_missing_story(go, capsys):
    assert go(Web(password="other")) == 0
    assert "login refused" in capsys.readouterr().out
    web = Web(submit=SUBMIT.replace("</form>", '<div class="g-recaptcha"></div></form>'))
    assert go(web) == 0 and not web.sent and "captcha" in capsys.readouterr().out
    web = Web(show=False)
    assert go(web) == 0 and len(web.sent) == 3 and "not found" in capsys.readouterr().out


def test_password_only_goes_to_the_same_site():
    with pytest.raises(bp.SiteProblem):
        bp.Site(bp.accounts("b.example | me | pw")[0], Web()).open("POST", "https://evil.example/login", data={})


def test_allowance_grows_over_the_day():
    tz, conf = ZoneInfo("Asia/Karachi"), CONF["publishing"]["bookmarks"]
    at = lambda h: datetime(2026, 12, 27, h, 23, tzinfo=tz)  # noqa: E731
    posts = []
    total = []
    for h in (8, 11, 14, 17, 20, 22):
        n = bp.allowance(posts, "b", conf, tz, at(h))
        posts += [{"site": "b", "at": at(h).astimezone(timezone.utc).isoformat()}] * n
        total.append(n)
    assert total == [2, 2, 2, 2, 2, 0]


def test_text_rules():
    page = {"url": "u", "name": "n", "keyword": "robots.txt test", "about": "one two three four five six seven eight nine ten " * 4}
    ok = {"title": "A robots.txt test that is long enough", "tags": [], "description": "One Robots.txt test. " + "fresh words here " * 11}
    assert "search term" in bp.text_problem({**ok, "title": "A title without the term"}, page, [])
    assert "0 times" in bp.text_problem({**ok, "description": "fresh words here " * 11}, page, [])
    assert "3 times" in bp.text_problem({**ok, "description": ok["description"] + "robots.txt test robots.txt test"}, page, [])
    assert bp.text_problem(ok, page, []) == ""
    assert "number" in bp.text_problem({**ok, "title": "Robots.txt test for 5000 companies"}, page, [])
    assert "repeats" in bp.text_problem({**ok, "description": "Robots.txt test " + page["about"]}, page, [])
    assert "repeats" in bp.text_problem(ok, page, [ok["description"]])


def test_weekly_site_gets_one_try_a_week(go, monkeypatch, capsys):
    monkeypatch.setitem(CONF["publishing"]["bookmarks"], "weekly_sites", ["www.b.example"])
    web = Web()
    assert go(web) == 0 and go(web) == 0 and len(web.sent) == 1  # one post, the second run leaves it alone
    state = json.loads(bp.LOG_PATH.read_text(encoding="utf-8"))
    state["weekly"]["b.example"] = (NOON - bp.timedelta(days=7)).isoformat()
    write_json(bp.LOG_PATH, state)
    closed = Web()
    closed.wall = True
    assert go(closed) == 0 and go(closed) == 0 and closed.calls == 1  # a closed site: one try, no alert
    assert "tried again next week" in capsys.readouterr().out
    assert json.loads(bp.LOG_PATH.read_text(encoding="utf-8"))["sites"] == {}
