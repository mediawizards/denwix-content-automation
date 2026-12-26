from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from src import misskey_poster as mp
from src.common import read_json, utc_now, write_json


def res(status=200, data=None, text=""):
    return SimpleNamespace(status_code=status, ok=status < 400, json=lambda: data or {}, text=text, raise_for_status=lambda: None)


class Api:
    base = "https://misskey.io"

    def __init__(self, bot=False, can_update=True, create=200):
        self.bot, self.can_update, self.create, self.notes = bot, can_update, create, []

    def call(self, endpoint, **body):
        if endpoint == "i":
            return res(data={"isBot": self.bot})
        if endpoint == "i/update":
            self.bot = self.can_update
            return res(200 if self.can_update else 403, {"isBot": self.bot})
        if self.create != 200:
            return res(self.create, {"error": {"code": "X"}})
        self.notes.append(body)
        return res(data={"createdNote": {"id": "n1"}})


HISTORY = {"articles": [
    {"title": "Old one", "published_at": "2026-12-20T00:00:00+00:00", "destinations": {
        "wordpress": {"status": "published", "url": "https://w.example/1"}, "devto": {"status": "published", "url": "https://dev.to/x"}},
     "syndication": {"mastodon": {"status": "published", "url": "https://m.example/1"}}},
    {"title": "New one", "published_at": "2026-12-25T00:00:00+00:00", "syndication": {
        "wordpress": {"status": "published", "url": "https://w.example/2"}, "tumblr": {"status": "failed", "url": "https://t.example/2"}}},
]}
SITEMAP = "<urlset><url><loc>https://g.example/</loc></url><url><loc>https://g.example/posts/a/</loc></url></urlset>"
PAGE = '<title>Guide A | Site</title><meta name="description" content="What A does.">'


@pytest.fixture
def env(tmp_path, monkeypatch, settings):
    monkeypatch.setattr(mp, "LOG_PATH", tmp_path / "log.json")
    monkeypatch.setattr(mp, "HISTORY_PATH", tmp_path / "history.json")
    write_json(tmp_path / "history.json", HISTORY)
    settings["publishing"]["misskey"].update(sitemaps={"github": {"url": "https://g.example/sitemap.xml", "match": "/posts/."}},
                                             skip_sites=["devto"], per_day=3, min_gap_hours=0)
    get = lambda url: res(text=SITEMAP if url.endswith(".xml") else PAGE)
    return lambda api, **kw: (mp.run(settings, get=kw.pop("get", get), api=api, **kw), read_json(mp.LOG_PATH, {"posts": []})["posts"])


def test_shares_each_link_once_and_sites_take_turns(env, settings):
    api = Api()
    for _ in range(5):
        code, posts = env(api)
        assert code == 0
    assert [p["url"] for p in posts][0] != posts[1]["url"]
    assert {p["site"] for p in posts[:2]} == {"wordpress", "github"}
    assert sorted(p["url"] for p in posts) == ["https://g.example/posts/a/", "https://w.example/1", "https://w.example/2"]
    assert api.bot and posts[0]["note"] == "https://misskey.io/notes/n1"
    assert any("**Guide A**" in n["text"] and "What A does." in n["text"] for n in api.notes)


def test_dry_run_posts_nothing(env):
    api = Api()
    assert env(api, dry_run=True) == (0, [])
    assert not api.notes


def test_no_post_without_bot_flag(env):
    api = Api(can_update=False)
    assert env(api) == (1, [])
    assert not api.notes


def test_slow_down_and_refusal(env):
    assert env(Api(create=429)) == (0, [])
    assert env(Api(create=403)) == (1, [])


def test_offline_article_is_not_shared(env):
    gone = lambda url: res(text=SITEMAP) if url.endswith(".xml") else res(404)
    api = Api()
    assert env(api, get=gone) == (0, [])
    assert not api.notes


def test_daily_limit_and_gap():
    now, conf, tz = utc_now().replace(hour=12), {"per_day": 3, "min_gap_hours": 4}, ZoneInfo("UTC")
    at = lambda h: {"at": (now - timedelta(hours=h)).isoformat()}
    assert mp.due([], conf, tz, now)
    assert not mp.due([at(2)], conf, tz, now)
    assert mp.due([at(5)], conf, tz, now)
    assert not mp.due([at(11), at(9), at(5)], conf, tz, now)


def test_note_text_is_safe():
    text = mp.note_text({"title": "Mail @bob $[x a]", "description": "", "url": "https://e.example/", "tags": ["web development", "AVIF"]})
    assert "@" not in text and "$[" not in text
    assert text.endswith("#WebDevelopment #AVIF")
