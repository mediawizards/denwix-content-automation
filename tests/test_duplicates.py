import random
from datetime import timedelta

from src.common import utc_now
from src.duplicate_detector import DuplicateDetector, minhash, minhash_similarity, title_similarity
from src.scheduler import daily_target, done_today, plan

B = "https://denwix.com/"


def iso(days_ago):
    return (utc_now() - timedelta(days=days_ago)).isoformat()


def tools(*names):
    return {B + n + "/": {"name": n.replace("-", " ").title(), "url": B + n + "/", "kind": "tool", "summary": "x" * 300} for n in names}


def test_title_similarity():
    assert title_similarity("How to Convert PNG to JPG", "How to convert PNG to JPG fast") > 0.62
    assert title_similarity("How to Convert PNG to JPG", "Writing strong passwords at work") < 0.5


def test_minhash_detects_near_copy():
    text = " ".join(f"word{i}" for i in range(600))
    near = text.replace("word10 ", "changed ").replace("word300 ", "edited ")
    other = " ".join(f"other{i}" for i in range(600))
    assert minhash_similarity(minhash(text), minhash(near)) > 0.45
    assert minhash_similarity(minhash(text), minhash(other)) < 0.1


def test_cooldown_and_duplicate_title(settings):
    history = {"articles": [
        {"tool_url": B + "image-converter/", "title": "Convert Images to WebP in Minutes", "angle": "a",
         "created_at": iso(3), "status": "generated"},
        {"tool_url": B + "qr-code-generator/", "title": "QR codes", "angle": "a", "created_at": iso(40), "status": "published"},
        {"tool_url": B + "css-minifier/", "title": "Failed one", "angle": "a", "created_at": iso(1), "status": "failed"},
    ]}
    d = DuplicateDetector(settings, history)
    assert d.tool_on_cooldown(B + "image-converter/")
    assert not d.tool_on_cooldown(B + "qr-code-generator/")
    assert not d.tool_on_cooldown(B + "css-minifier/")  # failed runs do not count
    assert d.duplicate_title("Convert images to WebP in minutes!")
    assert d.duplicate_title("A checklist for safer QR code campaigns") is None


def test_pick_skips_cooldown_and_similar_tools(settings):
    db = tools("png-to-jpg-converter", "jpg-to-png-converter", "password-generator", "css-minifier")
    history = {"articles": [{"tool_url": B + "css-minifier/", "title": "x", "angle": "a", "created_at": iso(1), "status": "generated"}]}
    picked = DuplicateDetector(settings, history).pick(db, 3, ["a", "b"], random.Random(0))
    urls = [t["url"] for t, _ in picked]
    assert B + "css-minifier/" not in urls
    assert not (B + "png-to-jpg-converter/" in urls and B + "jpg-to-png-converter/" in urls)
    assert len(urls) == len(set(urls))


def test_pick_avoids_used_angle(settings):
    settings["duplicates"]["tool_cooldown_days"] = 0
    db = tools("password-generator")
    history = {"articles": [{"tool_url": B + "password-generator/", "title": "x", "angle": "a", "created_at": iso(1), "status": "published"}]}
    picked = DuplicateDetector(settings, history).pick(db, 1, ["a", "b"], random.Random(0))
    assert picked[0][1] == "b"


def test_daily_target_in_range_and_stable(settings):
    settings["articles"].update(per_day_min=2, per_day_max=3)
    from datetime import date

    for day in range(1, 29):
        n = daily_target(settings, date(2026, 12, day))
        assert 2 <= n <= 3
        assert n == daily_target(settings, date(2026, 12, day))


def test_plan_respects_already_done(settings):
    history = {"articles": [{"tool_url": "x", "title": "t", "created_at": utc_now().isoformat(), "status": "generated"}] * 3}
    from src.common import local_now

    assert done_today(settings, history, local_now(settings).date()) == 3
    assert plan(settings, {"tools": tools("a-tool")}, history, DuplicateDetector(settings, history)) == (0, [])


def test_variants_and_unsent_drafts_do_not_use_daily_target(settings):
    from src.common import local_now
    now = utc_now().isoformat()
    history = {"articles": [
        {"tool_url": "x", "created_at": now, "status": "published", "variant_of": "abc", "platform": "wordpress"},
        {"tool_url": "y", "created_at": now, "status": "check_failed"},
        {"tool_url": "z", "created_at": now, "status": "variant_failed", "variant_of": "abc"},
        {"tool_url": "w", "created_at": now, "status": "published"},
    ]}
    assert done_today(settings, history, local_now(settings).date()) == 1
