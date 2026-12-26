import pytest

from src.backlink_manager import BacklinkManager, LinkVerifier

B = "https://denwix.com/"
DB = {"tools": {
    B + "image-converter/": {"name": "Image Converter", "url": B + "image-converter/"},
    B + "png-to-jpg-converter/": {"name": "PNG to JPG Converter", "url": B + "png-to-jpg-converter/"},
    B + "jpg-to-png-converter/": {"name": "JPG to PNG Converter", "url": B + "jpg-to-png-converter/"},
    B + "password-generator/": {"name": "Password Generator", "url": B + "password-generator/"},
    B + "dead-tool/": {"name": "Dead Tool", "url": B + "dead-tool/"},
}, "site_articles": {}}


class Verifier:
    def __init__(self, bad=()):
        self.bad = set(bad)
        self.checked = []

    def verify(self, url):
        self.checked.append(url)
        return url not in self.bad


def mgr(settings, bad=()):
    return BacklinkManager(settings, DB, Verifier(bad))


def test_related_tools_are_relevant(settings):
    rel = mgr(settings).related_tools(DB["tools"][B + "png-to-jpg-converter/"], k=2)
    names = [r["name"] for r in rel]
    assert "JPG to PNG Converter" in names
    assert "Password Generator" not in names


def test_removes_foreign_invented_and_dead_links(settings):
    md = ("Use the [converter](https://denwix.com/image-converter/) and [PNG to JPG](https://denwix.com/png-to-jpg-converter). "
          "See [Wikipedia](https://en.wikipedia.org/wiki/PNG), [fake](https://denwix.com/made-up-tool/), "
          "[dead](https://denwix.com/dead-tool/).\n\n## Conclusion\n\nDone.")
    out, report = mgr(settings, bad={B + "dead-tool/"}).process(md, DB["tools"][B + "image-converter/"])
    assert "[converter](https://denwix.com/image-converter/)" in out
    assert "[PNG to JPG](https://denwix.com/png-to-jpg-converter/)" in out  # normalised with slash
    assert "wikipedia" not in out and "made-up-tool" not in out and "dead-tool" not in out
    assert "Wikipedia" in out  # anchor text kept as plain text
    reasons = {r["reason"] for r in report["removed"]}
    assert "not a Denwix URL" in reasons
    assert any("not in scanned" in r for r in reasons)
    assert "destination did not return HTTP 200" in reasons


def test_link_limit_and_repeats(settings):
    settings["articles"]["max_links_per_article"] = 2
    t = DB["tools"][B + "image-converter/"]
    md = " ".join(f"[a{i}]({B}image-converter/)" for i in range(4)) + f" [p]({B}password-generator/)"
    out, report = mgr(settings).process(md, t)
    assert out.count("](") == 2


def test_primary_link_inserted_in_conclusion(settings):
    md = "Intro.\n\n## Usage\n\nText.\n\n## Conclusion\n\nThat is all.\n\n## Extra\n\nMore."
    out, _ = mgr(settings).process(md, DB["tools"][B + "image-converter/"])
    concl = out.split("## Conclusion")[1].split("## Extra")[0]
    assert "[Image Converter](https://denwix.com/image-converter/)" in concl


def test_unreachable_primary_raises(settings):
    with pytest.raises(ValueError):
        mgr(settings, bad={B + "image-converter/"}).process("text", DB["tools"][B + "image-converter/"])


def test_link_verifier_uses_http_status(fake_fetcher_cls, fake_response_cls):
    f = fake_fetcher_cls({B + "ok/": fake_response_cls(200, "x", B + "ok/"),
                          B + "redir/": fake_response_cls(200, "x", "https://evil.example/")})
    v = LinkVerifier(f, "denwix.com")
    assert v.verify(B + "ok/")
    assert not v.verify(B + "missing/")
    assert not v.verify(B + "redir/")
    v.verify(B + "ok/")
    assert f.requested.count(B + "ok/") == 1  # cached


def test_example_urls_in_code_stay_and_double_brackets_are_cleaned():
    from src.backlink_manager import BacklinkManager

    class Ok:
        @staticmethod
        def verify(url):
            return True

    url = "https://denwix.com/www-redirect-generator/"
    m = BacklinkManager({"site": {"base_url": "https://denwix.com/"}, "articles": {}}, {"tools": {url: {}}}, Ok())
    text = (f"Open the [[Generator]]({url}). A browser asks for `http://www.example.com` or `https://example.com`.\n\n"
            "```\nreturn 301 https://example.com$request_uri;\n```\n\nSee https://other.test/x now.\n")
    out, rep = m.process(text, {"name": "Generator", "url": url})
    assert f"[Generator]({url})" in out and "[[" not in out
    assert "`http://www.example.com`" in out and "https://example.com$request_uri;" in out
    assert "other.test" not in out and len(rep["removed"]) == 1
