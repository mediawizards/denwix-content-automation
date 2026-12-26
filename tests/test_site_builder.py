import json

from PIL import Image

from src import site_builder as sb


def make_article(root, name, status, dry=False, check_ok=None):
    d = root / "articles" / "tool" / f"2026-12-13-{name}"
    (d / "screenshots").mkdir(parents=True)
    Image.new("RGB", (100, 42), (10, 20, 200)).save(d / "screenshots" / "cover-v2.png")
    Image.new("RGB", (100, 60), (200, 20, 10)).save(d / "screenshots" / "tool-interface.png")
    body = ("Intro text.\n\n## Section\n\n![Tool view](screenshots/tool-interface.png)\n*Figure 1: The tool.*\n\n"
            "| A | B |\n|---|---|\n| 1 | 2 |\n\nSee [the tool](https://denwix.com/tool/).\n")
    (d / "article.md").write_text(f"---\ntitle: x\n---\n# {name}\n\n*Sub*\n\n{body}", encoding="utf-8")
    meta = {"title": f"Title {name}", "subtitle": "Sub", "description": "Desc", "tags": ["a"], "tool": "Tool",
            "tool_url": "https://denwix.com/tool/"}
    if check_ok is not None:
        meta["prepublish_check"] = {"ok": check_ok}
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return {"path": d.relative_to(root).as_posix(), "status": status, "dry_run": dry,
            "created_at": "2026-12-13T10:00:00+00:00", "published_at": "2026-12-13T10:00:00+00:00"}


def test_blog_lists_only_verified_posts(settings, tmp_path, monkeypatch):
    settings["publishing"]["devto"]["account_closed"] = False
    live = make_article(tmp_path, "live", "published")
    live["destinations"] = {"devto": {"url": "https://dev.to/denwix/live"}}
    entries = [live,
               make_article(tmp_path, "dry", "generated", dry=True),
               make_article(tmp_path, "failed", "check_failed", check_ok=False)]
    hist = tmp_path / "history.json"
    hist.write_text(json.dumps({"articles": entries}), encoding="utf-8")
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    monkeypatch.setattr(sb, "HISTORY_PATH", hist)
    settings["blog"] = {"title": "Denwix Blog", "description": "d", "url": "https://example.github.io/blog/"}
    out = tmp_path / "site"
    assert sb.build(settings, out) == 1
    index = (out / "index.html").read_text(encoding="utf-8")
    assert "Title live" in index and "Title dry" not in index and "Title failed" not in index
    post = (out / "posts" / "live" / "index.html").read_text(encoding="utf-8")
    assert "<table>" in post and 'src="screenshots/tool-interface.png"' in post
    assert "BlogPosting" in post and 'rel="canonical" href="https://dev.to/denwix/live"' in post
    assert (out / "posts" / "live" / "screenshots" / "cover-v2.png").exists()
    assert "posts/live/" in (out / "sitemap.xml").read_text() and "<item>" in (out / "feed.xml").read_text()
