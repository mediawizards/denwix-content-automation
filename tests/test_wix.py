import base64
import json
import re

from src import syndication as sy
from src import wix_site as ws

POST = {"title": "How to Check a Page Title", "subtitle": "A short guide", "description": "Check a page title fast.", "tags": ["seo"],
        "tool": "SEO Checker", "tool_url": "https://denwix.com/seo-checker/", "cover_url": "",
        "markdown": "Intro text.\n\n**Key takeaways**\n- One\n- Two\n\n## Steps\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n## Frequently Asked Questions\n\n"
                    "### Is it free?\n\nYes.\n\n### Is it safe?\n\nYes, it is.\n\n**Try it yourself:** [SEO Checker on Denwix](https://denwix.com/seo-checker/).\n"}


class Resp:
    ok, status_code, text = True, 200, ""

    def __init__(self, ok=True):
        self.ok, self.status_code = ok, 200 if ok else 500


class Session:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return Resp(self.ok)


def setup(monkeypatch, tmp_path, ok=True):
    jwt = base64.urlsafe_b64encode(json.dumps({"data": json.dumps({"tenant": {"type": "account", "id": "acc"}})}).encode()).decode().rstrip("=")
    monkeypatch.setenv("WIX_API_KEY", f"IST.aGVhZA.{jwt}.sig")
    monkeypatch.setattr(ws, "STORE", tmp_path)
    (tmp_path / "site.json").write_text(json.dumps({"id": "s1", "url": "https://x.wix-site-host.com/"}), encoding="utf-8")
    return sy.Wix(Session(ok))


def test_publish_builds_and_uploads_the_whole_site(monkeypatch, tmp_path):
    w = setup(monkeypatch, tmp_path)
    assert w.available() and w.can_post_today()
    res = w.publish(POST)
    assert res.success and res.url == "https://x.wix-site-host.com/how-to-check-a-page-title.html"
    url, kw = w.s.calls[0]
    assert url.endswith("/headless-business/s1/drop") and kw["headers"]["wix-account-id"] == "acc"
    files = ws.build("https://x.wix-site-host.com/")
    page = files["how-to-check-a-page-title.html"].decode()
    assert page.count("<h1") == 1 and "Try it yourself" not in page and "noindex" not in page
    ld = json.loads(re.search(r'ld\+json">(.*?)</script>', page, re.S).group(1))
    assert {"BlogPosting", "BreadcrumbList", "FAQPage"} <= {x["@type"] for x in ld["@graph"]}
    listed = [p["path"] for p in json.loads(files["_wix/pages.json"])]
    assert "/how-to-check-a-page-title.html" in listed and "/topic-seo.html" in listed
    for name, data in files.items():  # every internal link and picture exists in the upload
        if name.endswith(".html"):
            for ref in re.findall(r'(?:href|src)="/([^"#]*)"', data.decode()):
                assert (ref or "index.html") in files, (name, ref)


def test_failed_upload_keeps_nothing(monkeypatch, tmp_path):
    w = setup(monkeypatch, tmp_path, ok=False)
    assert not w.publish(POST).success and not list((tmp_path / "posts").glob("*.json"))


def test_one_a_day_after_the_first_four(monkeypatch, tmp_path):
    w = setup(monkeypatch, tmp_path)
    for n in range(4):
        assert w.can_post_today()
        w.publish({**POST, "title": f"Guide {n}"})
    assert not w.can_post_today()
