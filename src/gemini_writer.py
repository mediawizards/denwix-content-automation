"""Article generation with the Google Gemini API (google-genai SDK)."""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from typing import Any, Callable

from .common import word_count
from .yoast_check import check as yoast_check, feedback as yoast_feedback
from .readability_check import cfg as readability_cfg, feedback as readability_feedback, problems as readability_problems, score as readability_score

log = logging.getLogger("gemini")

RETRYABLE_CODES = {408, 429, 500, 502, 503, 504}
BANNED_PHRASES = [
    "in today's digital", "in today's fast-paced", "game-changer", "game changer", "revolutionary",
    "unleash", "unlock the power", "delve", "seamless", "look no further", "ultimate guide",
    "as an ai", "cutting-edge", "supercharge",
]

SYSTEM_INSTRUCTION = """You are an experienced technical writer who writes clear, honest, practical guides.
Rules you never break:
- Describe ONLY functionality that is stated in the TOOL FACTS. If a capability is not in the facts, do not claim it.
- Write every sentence in your own words. Never copy sentences or long phrases from the TOOL FACTS; use the facts, not their wording.
- Every article must be new: different opening, structure, examples and wording from earlier articles, even about the same tool.
- No invented statistics, percentages, user counts, studies, quotes, testimonials or dates.
- No comparisons with named competing products.
- No exaggerated marketing language and no keyword stuffing.
- Write for real readers: concrete steps, realistic examples, plain language.
- Only use links from the ALLOWED LINKS list, as inline markdown links with natural anchor text. Never write any other URL.
Return valid JSON only."""


class GeminiError(RuntimeError):
    pass


def build_prompt(tool: dict, angle: str, intro_style: str, related: list[dict], settings: dict,
                 avoid_titles: list[str], feedback: str = "") -> str:
    a = settings["articles"]
    kind = {"tool": "free online tool", "article": "blog post", "page": "page"}.get(tool.get("kind", "tool"), "page")
    facts = {
        "page_type": kind,
        "tool_name": tool.get("name"),
        "tool_url": tool.get("url"),
        "page_title": tool.get("title"),
        "meta_description": tool.get("meta_description"),
        "features_listed_on_page": tool.get("features", [])[:15],
        "section_headings_on_page": tool.get("headings", [])[:25],
        "page_text_excerpt": (tool.get("summary") or "")[:3000],
    }
    links = [{"name": tool.get("name"), "url": tool.get("url"), "role": "primary tool"}] + [
        {"name": r.get("name"), "url": r.get("url"), "role": "related tool"} for r in related
    ]
    avoid = "\n".join(f"- {t}" for t in avoid_titles[-40:]) or "- (none yet)"
    source_rule = ("" if tool.get("kind", "tool") == "tool" else
                   "\nThe source is an existing Denwix " + kind + ". Do NOT copy or paraphrase its text: write a new, "
                   "independent article on the same subject from the ANGLE below, and link to the source page as the "
                   "place to read more or use the related tools.\n")
    return f"""Write one original article in {a.get('language', 'English')} about the Denwix {kind} below.
{source_rule}
ANGLE: {angle}
INTRODUCTION STYLE: {intro_style}
LENGTH: {a['min_words']}-{a['max_words']} words in the markdown body (adjust to how much the topic really needs, stay in range).

TOOL FACTS (the only source of truth about the tool):
{json.dumps(facts, ensure_ascii=False, indent=2)}

ALLOWED LINKS (use the primary tool link 1-2 times; related tools only where genuinely useful; at most {a.get('max_links_per_article', 5)} links in total):
{json.dumps(links, ensure_ascii=False, indent=2)}

TITLES ALREADY USED (yours must cover a clearly different topic and angle, not a reworded copy):
{avoid}

STRUCTURE of "markdown" (it must read like a polished, professional publication):
- No H1 (the title is separate). Start with a 2-3 paragraph introduction.
- Right after the introduction add a "**Key takeaways**" line followed by 3-4 short bullet points.
- 5-8 sections with "## " headings (use "### " for sub-steps if useful). Short paragraphs of 2-4 sentences.
- Include at least one markdown table built only from the facts (for example: option → what it does, problem → fix, step → result, format → best use). Keep tables 2-4 columns and 3-7 rows.
- Use numbered lists for steps, bold only for UI labels and key terms, `code` for file names or code.
- Practical, realistic examples (sample inputs/outputs only if consistent with the facts).
- Screenshot markers, each on its own line and each in a DIFFERENT section, never two in the same section:
  [[SCREENSHOT_INTERFACE]] after the paragraph that first describes the tool/page;
  [[SCREENSHOT_DETAIL]] after the paragraph about the main working area or options;
  [[SCREENSHOT_GUIDE]] in a later section about tips or explanation.
- A "## Frequently Asked Questions" section with 3-5 questions as "### " headings, answered only from the facts.
- End with a conclusion section ("## Conclusion" or a natural equivalent such as "## Final Thoughts").
- READABILITY (checked with the Denwix Readability Score Checker, must pass): Flesch Reading Ease 60-90.
  Average sentence 12-18 words, no sentence over 25 words, plain everyday words (prefer "use" over "utilize",
  "help" over "facilitate"). Mix short and medium sentences; never chop everything into tiny fragments.
- Avoid these phrases: {', '.join(BANNED_PHRASES)}.
- YOAST SEO (all must pass): pick ONE focus keyphrase of 2-4 words that people search for. Use it in the title,
  in the meta description, in the FIRST paragraph, and in at least two "## " headings; use it naturally 3+ times
  overall (density 0.5-3%, never stuffing). Meta description 120-156 characters. Title ideally 60 characters or fewer.
{('FIX THESE PROBLEMS FROM YOUR LAST DRAFT: ' + feedback) if feedback else ''}

Return JSON with exactly these keys:
{{"title": "SEO-friendly title, max 90 characters",
  "subtitle": "one-sentence subtitle, max 140 characters",
  "meta_description": "120-156 characters, contains the focus keyphrase",
  "tags": ["3 to 5 short topic tags, each max 25 characters"],
  "focus_keyword": "the focus keyphrase (2-4 words), used as required above",
  "markdown": "the full article body in markdown"}}"""


def parse_article_json(text: str) -> dict[str, Any]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text, strict=False)  # raw newlines/tabs inside strings are common in Gemini output
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise GeminiError("Gemini response was not JSON")
        data = json.loads(text[start:end + 1], strict=False)
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        raise GeminiError("Gemini JSON is not an object")
    return data


def normalize_article(data: dict) -> dict:
    body = str(data.get("markdown") or data.get("body") or "").strip()
    body = re.sub(r"^#\s+[^\n]*\n+", "", body)  # drop an H1 if the model added one
    body = re.sub(r"!\[[^\]]*\]\(\s*data:[^)]*\)\n?", "", body)  # inline data: images break the image check
    tags = data.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    tags = [re.sub(r"\s+", " ", str(t)).strip()[:25] for t in tags if str(t).strip()][:5]
    return {
        "title": re.sub(r"\s+", " ", str(data.get("title", ""))).strip().strip('"'),
        "subtitle": re.sub(r"\s+", " ", str(data.get("subtitle", ""))).strip(),
        "meta_description": str(data.get("meta_description", "")).strip()[:170],
        "tags": tags,
        "focus_keyword": str(data.get("focus_keyword", "")).strip(),
        "markdown": body,
    }


def validate_article(article: dict, settings: dict) -> tuple[list[str], list[str]]:
    """Return (hard_problems, soft_problems). Hard problems block the article."""
    a = settings["articles"]
    hard: list[str] = []
    soft: list[str] = []
    body = article.get("markdown", "")
    if not article.get("title"):
        hard.append("missing title")
    elif len(article["title"]) > 110:
        soft.append("title longer than 110 characters")
    if not article.get("focus_keyword"):
        hard.append("missing focus keyphrase")
    else:
        y = yoast_check(article["focus_keyword"], article.get("title", ""), article.get("meta_description", ""), body)
        article["yoast"] = y
        if y["gaps"]:
            hard.append("Yoast SEO: " + yoast_feedback(y))
    rd = readability_score(body, settings)
    article["readability"] = rd
    # Readability never blocks: generate() makes up to 5 rewrite passes to fix it, then the best version goes out.
    soft.extend(readability_problems(rd, settings))
    if not article.get("subtitle"):
        soft.append("missing subtitle")
    words = word_count(body)
    if words < a["min_words"] * 0.75:
        hard.append(f"too short: {words} words (minimum {a['min_words']})")
    elif words < a["min_words"] * 0.9:
        soft.append(f"a bit short: {words} words (target {a['min_words']}-{a['max_words']})")
    elif words > a["max_words"] * 1.2:
        soft.append(f"too long: {words} words (maximum {a['max_words']})")
    h2 = re.findall(r"^##\s+(.+)$", body, re.M)
    if len(h2) < 4:
        hard.append(f"only {len(h2)} '##' sections (need at least 4)")
    if not re.search(r"^\|.*\|\s*\n\|\s*:?-{3,}", body, re.M):
        soft.append("no markdown table section")
    if not any(re.search(r"faq|frequently asked|questions", h, re.I) for h in h2):
        soft.append("no FAQ section")
    if not any(re.search(r"conclusion|final|wrapping up|summary|bottom line|takeaway", h, re.I) for h in h2):
        soft.append("no conclusion section")
    low = body.lower()
    used = [p for p in BANNED_PHRASES if p in low]
    if used:
        soft.append("avoid phrases: " + ", ".join(used))
    return hard, soft


class GeminiWriter:
    def __init__(self, settings: dict, api_key: str | None = None, client: Any = None,
                 sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None):
        self.settings = settings
        self.cfg = settings["gemini"]
        self.sleep = sleep
        self.rng = rng or random.Random()
        if client is not None:
            self.client = client
        else:
            key = api_key or os.environ.get("GEMINI_API_KEY")
            if not key:
                from . import groq_writer
                if not groq_writer.available():
                    raise GeminiError("GEMINI_API_KEY is not set (add it as a GitHub Actions secret)")
                log.warning("GEMINI_API_KEY missing: every request goes to Groq")
                self.client, self._keys, self._backups, self._turn, self._gemini_off = None, [], [], 0, True
                return
            from google import genai  # imported lazily so tests run without the SDK

            self.client = genai.Client(api_key=key)
            # Optional backup keys (secrets GEMINI_API_KEY_2 .. _9): used in order when the current key is out of quota.
            self._backups = []
            for name in [f"GEMINI_API_KEY_{i}" for i in range(2, 10)]:
                k = os.environ.get(name, "")
                if k and k != key and all(k != n for n, _ in self._backups):
                    self._backups.append((k, name))
            self._backups = [((lambda k=k: genai.Client(api_key=k)), name) for k, name in self._backups]
            # Keys take turns: each request starts on the next key, so all three share the daily load
            # instead of key 1 running dry first. On a quota error the next key is tried at once.
            self._keys = [((lambda k=key: genai.Client(api_key=k)), "GEMINI_API_KEY")] + self._backups
            self._backups = []
            self._turn = 0

    def _config(self):
        try:
            from google.genai import types

            return types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                temperature=self.cfg.get("temperature", 0.85),
                response_mime_type="application/json",
            )
        except ImportError:  # test doubles
            return {"system_instruction": SYSTEM_INSTRUCTION, "response_mime_type": "application/json"}

    def discover_models(self) -> list[str]:
        """Ask the API which text models this key can use; newest stable 'flash' first."""
        names: list[str] = []
        try:
            for m in self.client.models.list():
                name = (getattr(m, "name", "") or "").removeprefix("models/")
                actions = getattr(m, "supported_actions", None) or []
                if actions and "generateContent" not in actions:
                    continue
                if not re.match(r"gemini-\d", name) or re.search(r"image|tts|audio|live|embed|vision|thinking|exp", name):
                    continue
                names.append(name)
        except Exception as exc:  # noqa: BLE001
            log.error("Could not list Gemini models: %s", exc.__class__.__name__)
            return []

        def rank(n: str):
            ver = tuple(int(x) for x in re.findall(r"\d+", n.split("-")[1])) if "-" in n else (0,)
            return ("flash" in n and "lite" not in n, "preview" not in n, ver, "pro" not in n)

        names.sort(key=rank, reverse=True)
        log.info("Gemini models available to this key: %s", ", ".join(names[:10]) or "none")
        return names

    def _call(self, prompt: str) -> str:
        """Gemini first; when Gemini fails (all keys out of quota, outage, retired models) Groq answers.
        Once every Gemini key is spent for this run, later requests go straight to Groq (no 429 waits)."""
        from . import groq_writer
        keys = getattr(self, "_keys", None) or []
        spent = getattr(self, "_spent", set())
        gemini_dead = getattr(self, "_gemini_off", False) or (keys and all(n in spent for _, n in keys))
        if not gemini_dead:
            try:
                return self._call_gemini(prompt)
            except GeminiError as exc:
                if not groq_writer.available():
                    raise
                log.warning("Gemini failed (%s); switching to Groq", str(exc)[:120])
                if keys and all(n in getattr(self, "_spent", set()) for _, n in keys):
                    self._gemini_off = True
        elif not groq_writer.available():
            raise GeminiError("all Gemini keys are out of quota for this run")
        if not hasattr(self, "_groq"):
            self._groq = groq_writer.GroqWriter(self.settings)
        try:
            text = self._groq.complete(SYSTEM_INSTRUCTION, prompt, json_mode=True)
        except groq_writer.GroqError as exc:
            raise GeminiError(f"Gemini and Groq both failed: {exc}" + (" (out of quota)" if "429" in str(exc) else "")) from exc
        self.last_model = "groq:" + self._groq.last_model
        return text

    def _call_gemini(self, prompt: str) -> str:
        keys = getattr(self, "_keys", None)
        if keys and len(keys) > 1:
            return self._call_rotating(prompt, keys)
        while True:
            try:
                return self._call_main(prompt)
            except GeminiError:
                backups = getattr(self, "_backups", None) or []
                if not backups:
                    raise
                make, name = backups.pop(0)
                log.warning("Gemini key failed; switching to the backup key %s", name)
                self.client = make()

    def _call_rotating(self, prompt: str, keys: list) -> str:
        """Start on the next key in turn; a key that fails (quota, 5xx after retries) hands over to the next one."""
        n, start = len(keys), self._turn % len(keys)
        self._turn += 1
        last: GeminiError | None = None
        for i in range(n):
            make, name = keys[(start + i) % n]
            if name in getattr(self, "_spent", set()):
                continue
            self.client, self._key_name, self._more_keys = make(), name, i < n - 1
            try:
                return self._call_main(prompt)
            except GeminiError as exc:
                last = exc
                if getattr(self, "_quota_hit", False):
                    self._spent = getattr(self, "_spent", set()) | {name}  # out of quota: skip it for this run
                log.warning("Gemini key %s failed (%s); trying the next key", name, str(exc)[:120])
        raise last or GeminiError("all Gemini keys are out of quota for this run")

    def _call_main(self, prompt: str) -> str:
        models = list(getattr(self, "_working_models", None) or [self.cfg["model"]] + list(self.cfg.get("fallback_models", [])))
        try:
            return self._call_models(models, prompt)
        except GeminiError as exc:
            if not getattr(self, "_all_404", False):
                raise
            found = [m for m in self.discover_models() if m not in models][:3]
            if not found:
                raise GeminiError("None of the configured Gemini models exist any more and no replacement was found") from exc
            log.warning("Configured models are retired; using %s (update gemini.model in settings.json)", found[0])
            self._working_models = found
            return self._call_models(found, prompt)

    def _call_models(self, models: list[str], prompt: str) -> str:
        self._all_404 = True
        self._quota_hit = False
        max_retries = int(self.cfg.get("max_retries", 5))
        base = float(self.cfg.get("initial_backoff_seconds", 10))
        cap = float(self.cfg.get("max_backoff_seconds", 120))
        last_error: Exception | None = None
        for model in models:
            for attempt in range(1, max_retries + 1):
                try:
                    resp = self.client.models.generate_content(model=model, contents=prompt, config=self._config())
                    text = getattr(resp, "text", None)
                    if not text:
                        raise GeminiError("empty response (possibly blocked by safety filters)")
                    log.info("Gemini %s answered (attempt %d)", model, attempt)
                    self.last_model = model
                    return text
                except Exception as exc:  # noqa: BLE001 - classify below
                    last_error = exc
                    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                    name = exc.__class__.__name__
                    transient = (code in RETRYABLE_CODES or isinstance(exc, (ConnectionError, TimeoutError))
                                 or "Timeout" in name or "Connect" in name or isinstance(exc, GeminiError))
                    if code == 404 or (code == 400 and "model" in str(exc).lower()):
                        log.warning("Model %s unavailable (%s); trying next model", model, code)
                        break
                    self._all_404 = False
                    if code in (401, 403):
                        detail = re.sub(r"\s+", " ", str(exc))[:400]
                        raise GeminiError(f"Gemini rejected the API key ({code}). Check the GEMINI_API_KEY secret. "
                                          f"Google said: {detail}") from exc
                    if code == 429 and attempt >= 2 and getattr(self, "_more_keys", False):
                        self._quota_hit = True  # another key is waiting: switch now instead of minutes of backoff
                        raise GeminiError(f"429 quota on {getattr(self, '_key_name', 'key')}") from exc
                    if not transient or attempt == max_retries:
                        log.error("Gemini %s failed: %s %s", model, name, code)
                        break
                    pause = min(cap, base * 2 ** (attempt - 1)) + self.rng.uniform(0, 3)
                    log.warning("Gemini %s transient error %s (%s); retry %d/%d in %.0fs",
                                model, code, name, attempt, max_retries, pause)
                    self.sleep(pause)
        raise GeminiError(f"Gemini request failed after retries: {last_error.__class__.__name__ if last_error else 'unknown'}")

    def generate(self, tool: dict, angle: str, related: list[dict], avoid_titles: list[str]) -> dict:
        styles = self.settings["articles"].get("intro_styles") or ["open naturally"]
        intro = self.rng.choice(styles)
        feedback = ""
        best: dict | None = None
        near: dict | None = None
        attempts = int(self.cfg.get("max_quality_attempts", 2))
        for attempt in range(1, attempts + 1):
            raw = self._call(build_prompt(tool, angle, intro, related, self.settings, avoid_titles, feedback))
            try:
                article = normalize_article(parse_article_json(raw))
            except (json.JSONDecodeError, GeminiError) as exc:  # broken JSON: ask again instead of losing the article
                feedback = f"your last reply was not valid JSON ({str(exc)[:80]}); return ONE valid JSON object, escape quotes and newlines inside strings"
                log.warning("Draft %d was not valid JSON: %s", attempt, exc)
                continue
            hard, soft = validate_article(article, self.settings)
            article["quality_warnings"] = soft
            if not hard and not [s for s in soft if not s.startswith("readability:")
                                 and ("short" in s or "long" in s or "section" in s)]:
                return self.improve_readability(article)
            if not hard:
                best = article
            elif all(h.startswith("Yoast SEO:") for h in hard):
                near = article  # everything else is fine: a targeted keyphrase pass can rescue it
            feedback = "; ".join(hard + soft)
            log.warning("Draft %d needs work: %s", attempt, feedback)
        if best is None and near is not None:
            best = self.fix_yoast(near)
        if best is not None:
            return self.improve_readability(best)
        raise GeminiError(f"Article failed quality checks: {feedback}")

    def fix_yoast(self, article: dict, tries: int = 3) -> dict | None:
        """Targeted passes that only place the focus keyphrase where Yoast wants it (first paragraph, headings,
        density), keeping the rest of the article. Returns the fixed article, or None if it still fails."""
        kw = article.get("focus_keyword", "")
        for attempt in range(1, tries + 1):
            y = yoast_check(kw, article.get("title", ""), article.get("meta_description", ""), article["markdown"])
            if not y["gaps"]:
                return article
            prompt = (f'Edit the markdown article below so the focus keyphrase "{kw}" passes these Yoast SEO checks: '
                      + yoast_feedback(y) + ". Work the keyphrase in naturally (put it in the first sentence of the "
                      "first paragraph, in two '## ' headings, and in body paragraphs until it appears often enough). "
                      "Keep every other heading, table, list, link, [[SCREENSHOT_...]] marker, code block and fact. "
                      "Use short, plain sentences. Return ONE JSON object: {\"markdown\": \"...\"}.\n\nARTICLE:\n"
                      + article["markdown"])
            try:
                body = normalize_article({**article, "markdown": parse_article_json(self._call(prompt)).get("markdown", "")})["markdown"]
            except (json.JSONDecodeError, GeminiError) as exc:
                log.warning("Yoast fix pass %d failed: %s", attempt, str(exc)[:150])
                continue
            cand = {**article, "markdown": body}
            hard, soft = validate_article(cand, self.settings)
            if not hard:
                cand["quality_warnings"] = soft
                log.info("Yoast fix pass %d worked", attempt)
                return cand
            log.warning("Yoast fix pass %d: still %s", attempt, "; ".join(hard)[:200])
            if all(h.startswith("Yoast SEO:") for h in hard):
                article = cand
        return None

    def improve_readability(self, article: dict) -> dict:
        """Up to `readability.max_attempts` (2) rewrite passes until the Denwix readability score is good.
        A pass is kept only if it scores higher and breaks nothing else (Yoast, length, sections). If the score is
        still short after the last pass, the best version is returned anyway: readability never stops a post."""
        c = readability_cfg(self.settings)
        tries = int(c.get("max_attempts", 2))
        best = article
        base_hard = set(validate_article(dict(best), self.settings)[0])
        for attempt in range(1, tries + 1):
            rd = best.get("readability")
            if not readability_problems(rd, self.settings):
                return best
            log.info("Readability pass %d/%d: %s", attempt, tries, "; ".join(readability_problems(rd, self.settings)))
            prompt = (
                "Rewrite the markdown article below so it reads more easily. "
                + readability_feedback(rd, self.settings)
                + "\nRules: change only wording and sentence length. Keep every heading, table, list, link, "
                "[[SCREENSHOT_...]] marker, code block and fact exactly as they are. Keep the focus keyphrase "
                f'"{best.get("focus_keyword", "")}" everywhere it appears, including the first paragraph. '
                "Keep the same length. Return ONE JSON object: {\"markdown\": \"...\"}.\n\nARTICLE:\n" + best["markdown"])
            try:
                body = normalize_article({**best, "markdown": parse_article_json(self._call(prompt)).get("markdown", "")})["markdown"]
            except (json.JSONDecodeError, GeminiError) as exc:
                log.warning("Readability pass %d failed: %s", attempt, str(exc)[:150])
                continue
            cand = {**best, "markdown": body}
            hard, soft = validate_article(cand, self.settings)
            new, old = (cand.get("readability") or {}), (rd or {})
            better = new.get("ok") and (not old.get("ok") or len(readability_problems(new, self.settings))
                                        < len(readability_problems(old, self.settings))
                                        or new.get("ease", 0) > old.get("ease", 0))
            hard = [h for h in hard if h not in base_hard]  # only problems this pass introduced
            if hard or not better:
                log.warning("Readability pass %d not kept (%s)", attempt, "; ".join(hard) or "no better")
                continue
            cand["quality_warnings"] = soft
            best = cand
        left = readability_problems(best.get("readability"), self.settings)
        if left:
            log.warning("Readability still short after %d passes, publishing best version: %s", tries, "; ".join(left))
        return best
