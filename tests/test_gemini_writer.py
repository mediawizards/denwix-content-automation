import json
import random

import pytest

from src.gemini_writer import (GeminiError, GeminiWriter, build_prompt, normalize_article, parse_article_json,
                               validate_article)

TOOL = {"name": "Image Converter", "url": "https://denwix.com/image-converter/", "title": "Image Converter",
        "meta_description": "Convert images", "features": ["Converts PNG and JPG"], "headings": [], "summary": "text"}


def make_body(words=1300):
    sections = ["Getting started with an image converter", "Choosing a format", "Image converter step by step",
                "Practical examples",
                "Frequently Asked Questions", "Conclusion"]
    per = words // len(sections)
    parts = ["Intro paragraph about using an image converter.", "| Format | Use |\n|---|---|\n| WebP | web |"]
    for s in sections:
        parts.append(f"## {s}\n\n" + " ".join(["word"] * per) + " The image converter helps here.")
    return "\n\n".join(parts)


def good_json(title="Image Converter Guide: Keep Quality"):
    return json.dumps({"title": title, "subtitle": "A practical guide",
                       "meta_description": "Use a free image converter to change formats in your browser, keep quality high and pick the right format for every job, step by step.",
                       "tags": ["Images", "WebP"], "focus_keyword": "image converter", "markdown": make_body()})


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return type("R", (), {"text": out})()


class FakeClient:
    def __init__(self, outcomes):
        self.models = FakeModels(outcomes)


class ApiErr(Exception):
    def __init__(self, code):
        super().__init__(f"error {code}")
        self.code = code


def writer(settings, outcomes):
    return GeminiWriter(settings, client=FakeClient(outcomes), sleep=lambda s: None, rng=random.Random(1))


def test_generate_success(settings):
    w = writer(settings, [good_json()])
    art = w.generate(TOOL, "beginner tutorial", [], [])
    assert art["title"].startswith("Image Converter") and art["yoast"]["ok"]
    assert not art["markdown"].startswith("# ")


def test_retry_on_rate_limit_then_success(settings):
    w = writer(settings, [ApiErr(429), ApiErr(503), good_json()])
    w.generate(TOOL, "angle", [], [])
    assert len(w.client.models.calls) == 3


def test_auth_error_not_retried(settings):
    w = writer(settings, [ApiErr(403)])
    with pytest.raises(GeminiError, match="API key"):
        w.generate(TOOL, "angle", [], [])


def test_falls_back_to_next_model_on_404(settings):
    w = writer(settings, [ApiErr(404), good_json()])
    w.generate(TOOL, "angle", [], [])
    assert w.client.models.calls == [settings["gemini"]["model"], settings["gemini"]["fallback_models"][0]]


def test_discovers_current_model_when_configured_ones_are_retired(settings):
    class M:
        def __init__(self, name):
            self.name = f"models/{name}"
            self.supported_actions = ["generateContent"]

    w = writer(settings, [ApiErr(404), ApiErr(404), good_json()])
    w.client.models.list = lambda: [M("gemini-3.0-pro"), M("gemini-3.5-flash"), M("gemini-3.5-flash-image"),
                                    M("gemini-3.0-flash"), M("text-embedding-004")]
    w.generate(TOOL, "angle", [], [])
    assert w.client.models.calls[-1] == "gemini-3.5-flash"


def test_short_draft_is_regenerated(settings):
    short = json.dumps({"title": "T", "subtitle": "S", "markdown": "## a\n\ntoo short"})
    w = writer(settings, [short, good_json()])
    art = w.generate(TOOL, "angle", [], [])
    assert art["title"].startswith("Image Converter") and art["yoast"]["ok"]


def test_missing_key_raises(settings, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(GeminiError, match="GEMINI_API_KEY"):
        GeminiWriter(settings)


def test_parse_json_with_fences():
    data = parse_article_json("```json\n{\"title\": \"x\"}\n```")
    assert data["title"] == "x"


def test_normalize_strips_h1_and_limits_tags():
    art = normalize_article({"title": "A", "markdown": "# A\n\nBody", "tags": "a,b,c,d,e,f"})
    assert art["markdown"] == "Body"
    assert len(art["tags"]) == 5


def test_validate_flags_missing_sections(settings):
    hard, soft = validate_article({"title": "x", "subtitle": "y", "markdown": "just text " * 1300}, settings)
    assert any("sections" in h for h in hard)


def test_prompt_contains_facts_and_rules(settings):
    prompt = build_prompt(TOOL, "checklist", "question", [{"name": "PNG to JPG", "url": "https://denwix.com/png-to-jpg-converter/"}],
                          settings, ["Old title"])
    assert "Converts PNG and JPG" in prompt
    assert "https://denwix.com/png-to-jpg-converter/" in prompt
    assert "Old title" in prompt
    assert "[[SCREENSHOT_INTERFACE]]" in prompt


def test_inline_data_images_are_removed():
    from src.gemini_writer import normalize_article
    art = normalize_article({"title": "t", "markdown": "Intro.\n\n![x](data:image/png;base64,AAAA)\nMore."})
    assert "data:" not in art["markdown"] and "More." in art["markdown"]


def test_keys_take_turns_and_quota_switches_at_once(settings):
    clients = {"k1": FakeClient([ApiErr(429)] * 50), "k2": FakeClient(["ok"] * 5), "k3": FakeClient(["ok"] * 5)}
    w = writer(settings, [])
    w._keys = [((lambda n=n: clients[n]), n) for n in ("k1", "k2", "k3")]
    w._turn = 0
    assert w._call("p") == "ok"            # k1 out of quota -> k2 answers, after 2 tries not 5 x models
    assert len(clients["k1"].models.calls) == 2
    assert w._call("p") == "ok" and len(clients["k2"].models.calls) == 2  # next turn starts on k2
    w._call("p")                            # k3's turn; k1 is skipped as spent
    assert len(clients["k3"].models.calls) == 1 and len(clients["k1"].models.calls) == 2


def test_raw_newline_inside_json_string_is_accepted():
    from src.gemini_writer import parse_article_json
    assert parse_article_json('{"title": "a", "markdown": "line one\nline two\tend"}')["markdown"].startswith("line one")


def test_yoast_fix_pass_rescues_keyphrase_misses(settings):
    import json as _j
    from src import gemini_writer as gw
    gaps = iter([{"gaps": ["keyphrase_in_first_paragraph"]}, {"gaps": []}])
    w = writer(settings, [_j.dumps({"markdown": "fixed body"})])
    orig_check, orig_val = gw.yoast_check, gw.validate_article
    gw.yoast_check = lambda *a: next(gaps)
    gw.validate_article = lambda art, s: ([], [])
    try:
        out = w.fix_yoast({"title": "t", "focus_keyword": "k", "meta_description": "", "markdown": "old"})
    finally:
        gw.yoast_check, gw.validate_article = orig_check, orig_val
    assert out["markdown"] == "fixed body"
