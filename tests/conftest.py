import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.common import load_settings  # noqa: E402

_SETTINGS = load_settings()


@pytest.fixture
def settings():
    s = copy.deepcopy(_SETTINGS)
    s["site"]["crawl_delay_seconds"] = 0
    s["gemini"]["request_spacing_seconds"] = 0
    s["publishing"]["medium"]["enabled"] = True  # module tests; production setting may be off
    s["articles"]["readability"]["enabled"] = False  # canned test articles; tests/test_readability.py covers it
    return s


class FakeResponse:
    def __init__(self, status=200, text="", url="", headers=None, json_data=None):
        self.status_code = status
        self.text = text
        self.url = url
        self.headers = headers or {"Content-Type": "text/html"}
        self._json = json_data

    def json(self):
        return self._json


class FakeFetcher:
    """Serves canned responses by URL; records requests."""

    def __init__(self, pages: dict, user_agent="DenwixSeoChecker/1.0"):
        self.pages = pages
        self.user_agent = user_agent
        self.delay = 0
        self.requested = []

    def get(self, url):
        self.requested.append(url)
        page = self.pages.get(url)
        if page is None:
            return FakeResponse(404, "", url)
        if isinstance(page, FakeResponse):
            return page
        return FakeResponse(200, page, url)


@pytest.fixture
def fake_fetcher_cls():
    return FakeFetcher


@pytest.fixture
def fake_response_cls():
    return FakeResponse


TOOL_HTML = """<!doctype html><html><head><title>Image Converter - Free Online | Denwix</title>
<meta name="description" content="Convert images between PNG, JPG and WebP in your browser.">
</head><body><header><nav><a href="/">Home</a><form role="search"><input type="search"></form></nav></header>
<main><h1>Image Converter</h1>
<div class="tool"><input type="file" accept="image/*"><select><option>PNG</option></select><button>Convert</button></div>
<h2>Features of the image converter</h2>
<ul><li>Converts PNG, JPG and WebP files in the browser</li><li>Batch conversion of multiple images at once</li></ul>
<h2>How to use it</h2><p>Choose a file, pick the output format and press Convert to download the result.</p>
</main><footer>footer</footer></body></html>"""

BLOG_HTML = """<html><head><title>How to compress images | Denwix</title>
<meta property="og:type" content="article"></head><body><main><h1>How to compress images</h1>
<p>Long article text about compressing images for the web and why it matters.</p></main></body></html>"""


@pytest.fixture
def tool_html():
    return TOOL_HTML


@pytest.fixture
def blog_html():
    return BLOG_HTML
