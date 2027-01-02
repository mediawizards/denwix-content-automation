import json

from src import main as m
from src.medium_publisher import PublishResult


class Writer:
    last_model = "fake"

    def __init__(self):
        self.calls = 0

    def generate(self, tool, angle, related, previous):
        self.calls += 1
        n = self.calls
        words = " ".join(f"unique{n}word{i}" for i in range(260))
        md = (f"Intro {n} with the [tool](https://denwix.com/tool/).\n\n" +
              "\n\n".join(f"## Part {n}-{k}\n\n{words}" for k in range(5)) +
              "\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n## Frequently Asked Questions\n\nQ.\n\n## Conclusion\n\nEnd.")
        return {"title": f"Fresh guide number {n} to the tool", "subtitle": "Sub", "meta_description": "Desc",
                "tags": ["tool"], "markdown": md, "quality_warnings": []}


class Links:
    class verifier:
        @staticmethod
        def verify(url):
            return True

    def related_tools(self, tool):
        return []

    def process(self, md, tool):
        return md, {}


class Detector:
    def previous_titles(self):
        return []

    def duplicate_title(self, t):
        return None

    def duplicate_content(self, md):
        return None


class Platform:
    name, full_article = "telegraph", True

    def __init__(self):
        self.posts = []

    def publish(self, post):
        self.posts.append(post)
        return PublishResult(True, "published", url=f"https://telegra.ph/p{len(self.posts)}", post_id="x")


def test_each_platform_gets_its_own_new_article(settings, tmp_path, monkeypatch):
    arts = tmp_path / "articles"
    src = arts / "tool" / "2026-12-13-original"
    (src / "screenshots").mkdir(parents=True)
    (src / "article.md").write_text("---\nt: x\n---\n# T\n\n*S*\n\nOriginal text here.\n", encoding="utf-8")
    (src / "meta.json").write_text(json.dumps({"title": "Original", "tool": "Tool", "tool_url": "https://denwix.com/tool/",
                                               "screenshots": []}), encoding="utf-8")
    monkeypatch.setattr(m, "ARTICLES_DIR", arts)
    monkeypatch.setattr(m, "TOOLS_PATH", tmp_path / "tools.json")
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    plat = Platform()
    monkeypatch.setattr("src.syndication.enabled_platforms", lambda settings: [plat])
    entry = {"id": "orig", "status": "published", "path": "articles/tool/2026-12-13-original", "angle": "a",
             "tool_url": "https://denwix.com/tool/", "created_at": m.utc_now_iso(), "published_at": m.utc_now_iso(),
             "destinations": {"devto": {"url": "https://dev.to/x", "images": False}}}
    history = {"articles": [entry]}
    tools_db = {"tools": {"https://denwix.com/tool/": {"name": "Tool", "url": "https://denwix.com/tool/", "summary": "s"}}}
    writer = Writer()
    m.cross_post_recent(settings, history, tools_db, Links(), Detector(), lambda: writer)
    assert writer.calls == 1 and len(plat.posts) == 1
    sent = plat.posts[0]
    assert sent["title"] == "Fresh guide number 1 to the tool" and "Original text here" not in sent["markdown"]
    assert "Originally published" not in sent["markdown"]
    variant = history["articles"][-1]
    assert variant["variant_of"] == "orig" and variant["status"] == "published"
    assert entry["syndication"]["telegraph"]["url"] == "https://telegra.ph/p1"
    # next run: already done, nothing new is written
    m.cross_post_recent(settings, history, tools_db, Links(), Detector(), lambda: writer)
    assert writer.calls == 1


def test_variant_budget_from_quota(settings, monkeypatch):
    for i in ["GEMINI_API_KEY"] + [f"GEMINI_API_KEY_{n}" for n in range(2, 10)]:
        monkeypatch.delenv(i, raising=False)
    for i in ["GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4", "GEMINI_API_KEY_5"]:
        monkeypatch.setenv(i, "k")
    settings["publishing"]["syndication"]["max_new_articles_per_run"] = "auto"
    settings["gemini"].update(requests_per_key_per_day=20, requests_per_article=5)
    settings["articles"]["per_day_max"] = 3
    settings["schedule"]["runs_per_day"] = 3
    assert m.variant_budget(settings, 5) == 5      # 15 platform articles a day over 3 runs
    settings["publishing"]["syndication"]["max_new_articles_per_run"] = 2
    assert m.variant_budget(settings, 5) == 2


def _run_with_ease(settings, tmp_path, monkeypatch, scores, min_ease):
    arts = tmp_path / "articles"
    src = arts / "tool" / "2026-12-13-original"
    (src / "screenshots").mkdir(parents=True)
    (src / "article.md").write_text("---\nt: x\n---\n# T\n\n*S*\n\nOriginal text here.\n", encoding="utf-8")
    (src / "meta.json").write_text(json.dumps({"title": "Original", "tool": "Tool", "tool_url": "https://denwix.com/tool/",
                                               "screenshots": []}), encoding="utf-8")
    monkeypatch.setattr(m, "ARTICLES_DIR", arts)
    monkeypatch.setattr(m, "TOOLS_PATH", tmp_path / "tools.json")
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    left = list(scores)
    monkeypatch.setattr(m, "ease_of", lambda md, s: left.pop(0) if len(left) > 1 else left[0])
    plat = Platform()
    plat.min_ease = min_ease
    monkeypatch.setattr("src.syndication.enabled_platforms", lambda settings: [plat])
    entry = {"id": "orig", "status": "published", "path": "articles/tool/2026-12-13-original", "angle": "a",
             "tool_url": "https://denwix.com/tool/", "created_at": m.utc_now_iso(), "published_at": m.utc_now_iso(),
             "destinations": {"devto": {"url": "https://dev.to/x", "images": False}}}
    tools_db = {"tools": {"https://denwix.com/tool/": {"name": "Tool", "url": "https://denwix.com/tool/", "summary": "s"}}}
    writer = Writer()
    writer.passes = 0

    def improve(article):
        writer.passes += 1
        return article

    writer.improve_readability = improve
    m.cross_post_recent(settings, {"articles": [entry]}, tools_db, Links(), Detector(), lambda: writer)
    return plat, writer, entry["syndication"]["telegraph"]


def test_low_readability_blocks_a_strict_platform(settings, tmp_path, monkeypatch):
    plat, writer, rec = _run_with_ease(settings, tmp_path, monkeypatch, [59.9], 60)
    assert not plat.posts and writer.passes == 2
    assert rec["status"] == "check_failed" and "readability 59.9 is below 60" in rec["reason"]


def test_rewritten_article_with_60_is_posted(settings, tmp_path, monkeypatch):
    plat, writer, rec = _run_with_ease(settings, tmp_path, monkeypatch, [55, 60.0], 60)
    assert len(plat.posts) == 1 and writer.passes == 1 and rec["status"] == "published"


def test_other_platforms_go_on_without_devto(settings, tmp_path, monkeypatch):
    arts = tmp_path / "articles"
    tools_db = {"tools": {}}
    entries = []
    for name, ok in (("good", True), ("bad", False)):
        src = arts / name / "2026-12-13-x"
        src.mkdir(parents=True)
        (src / "article.md").write_text("---\nt: x\n---\n# T\n\n*S*\n\nOriginal text here.\n", encoding="utf-8")
        url = f"https://denwix.com/{name}/"
        (src / "meta.json").write_text(json.dumps({"title": name, "tool": name, "tool_url": url, "screenshots": [],
                                                   "prepublish_check": {"ok": ok}}), encoding="utf-8")
        tools_db["tools"][url] = {"name": name, "url": url, "summary": "s"}
        entries.append({"id": name, "status": "publish_unavailable", "path": f"articles/{name}/2026-12-13-x", "angle": "a", "tool_url": url,
                        "created_at": m.utc_now_iso(), "destinations": {"devto": {"status": "unavailable", "url": None}}})
    monkeypatch.setattr(m, "ARTICLES_DIR", arts)
    monkeypatch.setattr(m, "TOOLS_PATH", tmp_path / "tools.json")
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(m, "variant_budget", lambda *a: 5)
    full, link = Platform(), Platform()
    link.name, link.full_article = "mastodon", False
    monkeypatch.setattr("src.syndication.enabled_platforms", lambda settings: [full, link])
    m.cross_post_recent(settings, {"articles": entries}, tools_db, Links(), Detector(), lambda w=Writer(): w)
    assert len(full.posts) == 1 and len(link.posts) == 1
    assert link.posts[0]["link"] == "https://denwix.com/good/" and "dev.to" not in link.posts[0]["markdown"]


def test_sites_rest_between_articles(settings):
    from datetime import date

    from src.scheduler import rested

    settings["publishing"]["syndication"]["pace_days"] = {"articles": 3, "social": 2}
    history = {"articles": [{"syndication": {"telegraph": {"status": "published", "at": "2026-12-20T08:00:00+00:00"},
                                             "mastodon": {"status": "published", "at": "2026-12-20T08:00:00+00:00"}}},
                            {"syndication": {"telegraph": {"status": "check_failed", "at": "2026-12-22T08:00:00+00:00"}}}]}
    full, link, new = Platform(), Platform(), Platform()
    link.name, link.full_article, new.name = "mastodon", False, "wix"
    assert not rested(settings, history, full, date(2026, 12, 22)) and rested(settings, history, full, date(2026, 12, 23))
    assert not rested(settings, history, link, date(2026, 12, 21)) and rested(settings, history, link, date(2026, 12, 22))
    assert rested(settings, history, new, date(2026, 12, 20))
    settings["publishing"]["syndication"]["pace_days"][full.name] = 1  # its own pace
    assert not rested(settings, history, full, date(2026, 12, 20)) and rested(settings, history, full, date(2026, 12, 21))


def test_only_one_article_per_site_and_run(settings, tmp_path, monkeypatch):
    arts, url = tmp_path / "articles", "https://denwix.com/t/"
    entries = []
    for i in range(3):
        src = arts / f"t{i}" / "2026-12-13-x"
        src.mkdir(parents=True)
        (src / "article.md").write_text("---\nt: x\n---\n# T\n\n*S*\n\nOriginal text here.\n", encoding="utf-8")
        (src / "meta.json").write_text(json.dumps({"title": "T", "tool": "T", "tool_url": url, "screenshots": []}), encoding="utf-8")
        entries.append({"id": str(i), "status": "published", "path": f"articles/t{i}/2026-12-13-x", "angle": "a", "tool_url": url,
                        "created_at": m.utc_now_iso(), "published_at": m.utc_now_iso()})
    monkeypatch.setattr(m, "ARTICLES_DIR", arts)
    monkeypatch.setattr(m, "TOOLS_PATH", tmp_path / "tools.json")
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(m, "variant_budget", lambda *a: 9)
    full, link = Platform(), Platform()
    link.name, link.full_article = "mastodon", False
    monkeypatch.setattr("src.syndication.enabled_platforms", lambda settings: [full, link])
    history, db = {"articles": entries}, {"tools": {url: {"name": "T", "url": url, "summary": "s"}}}
    for _ in range(2):
        m.cross_post_recent(settings, history, db, Links(), Detector(), lambda w=Writer(): w)
    assert len(full.posts) == 1 and len(link.posts) == 1
