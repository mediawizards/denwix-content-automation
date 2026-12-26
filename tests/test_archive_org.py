import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from src import archive_publisher as ap
from src.common import utc_now, utc_now_iso

URL = "https://denwix.com/text-to-speech/"
TOOL = {"name": "Text to Speech", "url": URL, "meta_description": "Reads text & PDFs.", "kind": "tool"}


def page(**over):
    node = {"@type": "VideoObject", "name": "TTS guide – video", "description": "How it works.",
            "contentUrl": "https://media.denwix.com/a-en.mp4", "inLanguage": "en", "uploadDate": "2026-12-26T00:00:00+05:00"}
    node.update(over)
    return f'<script type="application/ld+json">{json.dumps({"@graph": [{"@type": "WebPage"}, node]})}</script>'


class Fake:
    def __init__(self, existing=None, busy=False):
        self.items, self.busy, self.uploads = dict(existing or {}), busy, []

    def item(self, identifier):
        return self.items.get(identifier, {})

    def check_limit(self, identifier):
        if self.busy:
            raise ap.Busy("full")

    def upload(self, identifier, path, meta):
        self.uploads.append((identifier, meta))
        self.items[identifier] = {"metadata": meta}


@pytest.fixture
def env(tmp_path, monkeypatch, settings):
    tools = tmp_path / "tools.json"
    tools.write_text(json.dumps({"tools": {URL: TOOL}}), encoding="utf-8")
    monkeypatch.setattr(ap, "TOOLS_PATH", tools)
    monkeypatch.setattr(ap, "LOG_PATH", tmp_path / "log.json")
    monkeypatch.setattr(ap, "download", lambda *a: 10)
    monkeypatch.setattr(ap.time, "sleep", lambda s: None)
    fetcher = SimpleNamespace(get=lambda url: SimpleNamespace(status_code=200, text=page()))

    def go(archive, **kw):
        assert ap.run(settings, fetcher=kw.pop("fetcher", fetcher), archive=archive, **kw) == kw.pop("code", 0)
        return json.loads(ap.LOG_PATH.read_text(encoding="utf-8")) if ap.LOG_PATH.exists() else None
    return go


def test_find_video_only_english_denwix_mp4():
    assert ap.find_video(page())["name"] == "TTS guide – video"
    assert ap.find_video(page(inLanguage="de")) is None
    assert ap.find_video(page(contentUrl="https://evil-denwix.com/a.mp4")) is None
    assert ap.find_video("<script type='application/ld+json'>{bad</script>") is None


def test_metadata_links_back_and_is_header_safe():
    meta = ap.build_metadata(TOOL, ap.find_video(page()))
    assert f'<a href="{URL}">Text to Speech</a>' in meta["description"]
    assert "text &amp; PDFs" in meta["description"]
    headers = ap.metadata_headers(meta)
    assert all(v.isascii() and "\n" not in v for v in headers.values())
    assert headers["x-archive-meta01-title"] == "uri(TTS%20guide%20%E2%80%93%20video)"
    assert "x-archive-meta04-subject" in headers


def test_text_fits_archive_org():
    assert ap.own_text("This brief video shows each step. Choose your language below. Pick a voice first.") == "Pick a voice first."
    intro = "The tool reads your text aloud and lets you save the result as a file."
    assert ap.summary_text({"summary": f"By Someone Else · Updated December 6, 2026 and a few more words here.\n{intro}"}) == intro


def test_upload_then_pause_then_never_twice(env):
    fake = Fake()
    log = env(fake)
    assert log["items"]["text-to-speech"]["status"] == "live"
    env(fake)
    env(fake, force=True)
    assert len(fake.uploads) == 1


def test_dry_run_uploads_and_saves_nothing(env):
    fake = Fake()
    assert env(fake, dry_run=True) is None
    assert not fake.uploads


def test_existing_item_is_never_overwritten(env):
    fake = Fake({"denwix-text-to-speech-tutorial": {"metadata": {}}})
    assert env(fake)["items"]["text-to-speech"]["status"] == "exists"
    assert not fake.uploads


def test_busy_archive_is_retried_later(env):
    assert env(Fake(busy=True))["items"] == {}


def test_waits_for_a_free_place_in_the_queue(env):
    fake, asked = Fake(), []

    def check(identifier):
        asked.append(identifier)
        if len(asked) < 4:
            raise ap.Busy("full")
    fake.check_limit = check
    assert env(fake)["items"]["text-to-speech"]["status"] == "live"
    assert len(asked) == 4 and len(fake.uploads) == 1


def test_page_without_video_is_remembered(env):
    none = SimpleNamespace(get=lambda url: SimpleNamespace(status_code=200, text="<p>x</p>"))
    assert "text-to-speech" in env(Fake(), fetcher=none)["no_video"]


def test_takedown_stops_uploads(env, settings):
    ap.LOG_PATH.write_text(json.dumps({"items": {"x": {"identifier": "x", "page": "p", "status": "uploaded",
                                                       "uploaded_at": "2026-01-01T00:00:00Z"}}}), encoding="utf-8")
    fake = Fake({"x": {"is_dark": True}})
    assert ap.run(settings, archive=fake) == 1
    assert not fake.uploads


def test_due_and_priority():
    now = utc_now()
    state = {"items": {"a": {"uploaded_at": utc_now_iso()}}, "no_video": {}}
    assert not ap.due(state, 3, now + timedelta(days=2))
    assert ap.due(state, 3, now + timedelta(days=3))
    tools = {s: {"name": s, "url": f"https://denwix.com/{s}/"} for s in "abc"}
    assert [t["name"] for t in ap.candidates(tools, state, ["c"])] == ["c", "b"]
