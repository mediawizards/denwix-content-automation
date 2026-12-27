from pathlib import Path

from src import main as m
from src.blog_publisher import BlogPublisher, prepare_body, short_tags

BODY = "Intro\n\n![alt text](screenshots/tool-interface.png)\n*Caption.*\n\nMore text."


def test_short_tags():
    assert short_tags(["Image Conversion", "jpg to webp", "WebP", "web-performance", "extra"]) == \
        ["imageconversion", "jpgtowebp", "webp", "webperformance"]


def test_images_removed_without_base_url_and_linked_with_it():
    assert "screenshots" not in prepare_body(BODY, "") and "Caption" not in prepare_body(BODY, "")
    linked = prepare_body(BODY, "https://raw.example.com/repo/main/articles/x/")
    assert "![alt text](https://raw.example.com/repo/main/articles/x/screenshots/tool-interface.png)" in linked
    assert "*Caption.*" in linked


def test_blog_post_address(settings):
    settings["blog"]["url"] = "https://example.github.io/blog"
    r = BlogPublisher(settings).publish(Path("articles/tool/2026-12-13-my-guide"))
    assert r.success and r.url == "https://example.github.io/blog/posts/my-guide/"
    assert r.details["publishStatus"] == "public"


def test_production_settings_publish_to_the_blog(settings):
    assert settings["publishing"]["destinations"] == ["blog"] and "devto" not in settings["publishing"]
    assert m.image_dir_url(settings, m.ARTICLES_DIR / "tool" / "x").endswith("/main/articles/tool/x")


class Report:
    errors = ["bad link"]

    def __init__(self, ok):
        self.ok = ok

    def as_dict(self):
        return {"ok": self.ok}


class Links:
    class verifier:
        verify = staticmethod(lambda u: True)


def test_entry_goes_live_only_after_the_check(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(m, "ARTICLES_DIR", tmp_path / "articles")
    d = tmp_path / "articles" / "tool" / "2026-12-13-my-guide"
    d.mkdir(parents=True)
    for ok, status in ((True, "published"), (False, "check_failed")):
        monkeypatch.setattr(m, "check_article", lambda **kw: Report(ok))
        entry = {"tool_url": "https://denwix.com/tool/"}
        m.publish_entry(settings, entry, "T", "D", ["a"], "Body", d, {"blog": BlogPublisher(settings)}, Links())
        assert entry["status"] == status and bool(entry["urls"].get("blog")) is ok
