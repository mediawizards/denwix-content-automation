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


def test_second_group_has_its_own_password(monkeypatch):
    conf = {"username": "me", "more_sites": [{"site": "a.example", "login": "in"}]}
    monkeypatch.setenv("BOOKMARK_PASSWORD_2", "two")
    assert [(a["site"], a["user"], a["password"], a["login"]) for a in bp.all_accounts(conf)] == [("a.example", "me", "two", "in")]


class Steps:
    """A small copy of a Plikli site: address, text, preview; stories wait in /new/ until the site publishes them."""

    def __init__(self):
        self.headers, self.ok, self.new, self.published, self.draft, self.trail = {}, False, [], [], {}, []

    def request(self, method, url, data=None, **kw):
        path = url.removeprefix("https://s.example")
        step = lambda n, more="": f'<form action="/submit/" method="post"><input type="hidden" name="phase" value="{n}"><input type="hidden" name="id" value="7">{more}</form>'  # noqa: E731
        text = ""
        if path == "/login/":
            if method == "POST":
                self.ok = data["password"] == "pw" and data["processlogin"] == "1"
            text = '<form method="post"><input name="username"><input type="password" name="password"><input type="hidden" name="processlogin" value="1"></form>'
        elif path == "/submit/" and method == "GET":
            text = step(1, '<input type="text" name="url">') if self.ok else '<form><input name="username"><input type="password" name="password"></form>'
        elif path == "/submit/":
            assert data["id"] == "7"
            self.trail.append(data["phase"])
            self.draft.update(data)
            if data["phase"] == "1":
                text = step(2, '<input type="text" name="title"><select name="category"><option value="0">-</option><option value="5">Technology</option></select>'
                               '<input type="text" name="tags"><textarea name="bodytext"></textarea>')
            elif data["phase"] == "2":
                text = step(3)
            else:
                self.new.append(dict(self.draft))
        elif path.startswith("/user/me/"):
            rows = self.published if "published" in path else self.new
            text = "".join(f'<div class="stories"><div class="title"><h2><a href="/tech/{n}/">{d["title"]}</a></h2></div></div>' for n, d in enumerate(rows))
        return SimpleNamespace(status_code=200, text=text, url=url, headers={}, json=lambda: json.loads(text))


def test_next_story_waits_for_the_approval(go, monkeypatch, capsys):
    monkeypatch.delenv("BOOKMARK_ACCOUNTS")
    monkeypatch.setenv("BOOKMARK_PASSWORD_2", "pw")
    monkeypatch.setitem(CONF["publishing"]["bookmarks"], "username", "me")
    monkeypatch.setitem(CONF["publishing"]["bookmarks"], "more_sites", [
        {"site": "s.example", "login": "login/", "submit": "submit/", "kind": "steps", "approval": True, "per_day": 1, "every_days": 2}])
    web = Steps()
    run = lambda days: bp.run(CONF, ai=AI(), make_site=lambda a: bp.site_for(a, web), sleep=lambda s: None, now=NOON + bp.timedelta(days=days))  # noqa: E731
    assert run(0) == 0 and len(web.new) == 1 and web.trail == ["1", "2", "3"]
    sent = web.new[0]
    assert sent["url"].startswith("https://denwix.com/") and sent["category"] == "5" and sent["bodytext"] and sent["tags"]
    assert json.loads(bp.LOG_PATH.read_text(encoding="utf-8"))["posts"][0]["story"] == "https://s.example/tech/0/"
    assert run(1) == 0 and run(20) == 0 and len(web.new) == 1 and "not approved yet" in capsys.readouterr().out
    web.published = [web.new.pop()]
    assert run(21) == 0 and len(web.new) == 1  # approved: the next story goes out


def test_plain_form_and_front_page_check(go, monkeypatch):
    monkeypatch.delenv("BOOKMARK_ACCOUNTS")
    monkeypatch.setenv("BOOKMARK_PASSWORD_2", "pw")
    monkeypatch.setitem(CONF["publishing"]["bookmarks"], "username", "me")
    monkeypatch.setitem(CONF["publishing"]["bookmarks"], "more_sites", [
        {"site": "h.example", "login": "in/login", "submit": "story/submit", "check": "home", "plain": True, "per_day": 1}])
    sent, asked, inside = [], [], []

    def request(method, url, data=None, files=None, **kw):
        asked.append(url)
        text = "<p>-</p>"
        if url.endswith("/in/login"):
            text = LOGIN.replace("https://b.example/login", "/in/login")
            inside.extend([1] if method == "POST" else [])
        elif url.endswith("/story/submit"):
            text = SUBMIT.replace("/submit", "/story/submit") if inside else LOGIN
            if method == "POST":
                assert "X-Requested-With" not in kw["headers"]
                sent.append({k: v[1] for k, v in files.items()})
        elif url == "https://h.example/" and sent:
            text = f'<a href="/story/x">{sent[-1]["title"]}</a><a href="{sent[-1]["url"]}">site</a>'
        return SimpleNamespace(status_code=200, text=text, url=url, headers={}, json=lambda: json.loads(text))
    web = SimpleNamespace(headers={}, request=request)
    assert bp.run(CONF, ai=AI(), make_site=lambda a: bp.site_for(a, web), sleep=lambda s: None, now=NOON) == 0
    assert len(sent) == 1 and sent[0]["tok"] == "t1" and sent[0]["submit"] == "Go"
    post = json.loads(bp.LOG_PATH.read_text(encoding="utf-8"))["posts"][0]
    assert post["story"] == "https://h.example/story/x" and "https://h.example/story/x" not in asked


def test_one_story_every_two_days():
    tz, a = ZoneInfo("Asia/Karachi"), {"site": "b", "every_days": 2}
    day = lambda n: NOON + bp.timedelta(days=n)  # noqa: E731
    sent = {"site": "b", "at": NOON.isoformat(), "story": ""}  # sent, not public yet: counts
    assert bp.rested([], a, tz, day(0))
    assert [bp.rested([sent], a, tz, day(n)) for n in (0, 1, 2)] == [False, False, True]
    assert bp.rested([{**sent, "refused": True}], a, tz, day(0))  # never saved by the site: the next run tries again
    assert bp.rested([sent], {"site": "b"}, tz, day(0))  # the old sites keep their own pace


@pytest.mark.parametrize("password", ["pw", "wrong"])
def test_address_first_then_the_text(go, monkeypatch, capsys, password):
    monkeypatch.delenv("BOOKMARK_ACCOUNTS")
    monkeypatch.setenv("BOOKMARK_PASSWORD_2", password)
    monkeypatch.setitem(CONF["publishing"]["bookmarks"], "username", "me")
    monkeypatch.setitem(CONF["publishing"]["bookmarks"], "more_sites", [
        {"site": "y.example", "login": "in/login", "submit": "story/submit", "lists": ["story/all"], "kind": "two-step", "per_day": 1, "every_days": 2}])
    sent, inside = [], []
    login = ('<form method="post" action="/in/login"><input type="hidden" name="_csrf" value="c"><input type="text" name="LoginForm[identity]">'
             '<input type="password" name="LoginForm[password]"><div class="invalid-feedback">%s</div></form>')
    first = '<form method="post" action="/story/submitarticle"><input type="hidden" name="_csrf" value="c"><input type="text" name="Story[link_url]"></form>'
    second = ('<form method="post" action="/story/submitarticle"><input type="hidden" name="_csrf" value="c"><input type="text" name="Story[link_url]">'
              '<input type="text" name="Story[title]"><textarea name="Story[description]"></textarea><select name="Story[category_id]">'
              '<option value="">-</option><option value="3">Tech</option><option value="8">SEO</option></select></form>')

    def request(method, url, data=None, **kw):
        text = "<p>-</p>"
        if url.endswith("/in/login"):
            good = method == "POST" and data["LoginForm[password]"] == "pw"
            inside.extend([1] if good else [])
            text = "<p>hi</p>" if good else login % ("Wrong password." if method == "POST" else "")
        elif url.endswith("/story/submit"):
            text = first if inside else login % ""
        elif url.endswith("/story/submitarticle"):
            sent.append(data)
            text = second if "Story[title]" not in data else "<p>saved</p>"
        elif url.endswith("/story/all") and len(sent) > 1:
            text = f'<a href="/story/tech/x">{sent[-1]["Story[title]"]}</a>'
        elif url.endswith("/story/tech/x"):
            text = f'<a href="{sent[-1]["Story[link_url]"]}">visit</a>'
        return SimpleNamespace(status_code=200, text=text, url=url, headers={}, json=lambda: json.loads(text))
    web = SimpleNamespace(headers={}, request=request)
    assert bp.run(CONF, ai=AI(), make_site=lambda a: bp.site_for(a, web), sleep=lambda s: None, now=NOON) == 0
    if password == "wrong":
        assert not sent and "Wrong password." in capsys.readouterr().out
        return
    assert len(sent) == 2 and sent[1]["Story[description]"] and sent[1]["Story[category_id]"] in ("3", "8")
    assert json.loads(bp.LOG_PATH.read_text(encoding="utf-8"))["posts"][0]["story"] == "https://y.example/story/tech/x"
