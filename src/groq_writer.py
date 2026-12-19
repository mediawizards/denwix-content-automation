"""Groq backup writer (OpenAI-compatible chat API), used when every Gemini key fails or is out of quota.

Self-repair:
- Several models are tried in order; the model that answered last goes first next time.
- Groq's live model list (/models) is read once per run: retired ids are dropped and new
  chat models are added at the end, so a renamed model never stops the run.
- A model that fails 3 times in a row rests 6 hours, a retired one (404) rests 7 days.
  The record is kept in data/groq-models.json (committed back), and resting models are
  still tried as a last resort when nothing else is left.
- 429 moves to the next model at once (Groq limits are per model); 5xx/timeouts retry twice.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger("groq")

API = "https://api.groq.com/openai/v1"
DEFAULT_MODELS = ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b",
                  "qwen/qwen3-32b", "meta-llama/llama-4-maverick-17b-128e-instruct",
                  "meta-llama/llama-4-scout-17b-16e-instruct", "moonshotai/kimi-k2-instruct", "llama-3.1-8b-instant"]
SKIP = re.compile(r"whisper|tts|guard|embed|vision|audio|playai|orpheus|compound|safeguard|prompt-guard", re.I)
RETRYABLE = {408, 500, 502, 503, 504}  # 429 handled on its own


class GroqError(RuntimeError):
    pass


def _key() -> str:
    for name in ("GROQ_API_KEY", "GROQ_TOKEN"):
        v = os.environ.get(name, "").strip()
        if v:
            return v
    return ""


def available() -> bool:
    return bool(_key())


def _state_path():
    from .common import DATA_DIR
    return DATA_DIR / "groq-models.json"


class GroqWriter:
    def __init__(self, settings: dict | None = None, session: requests.Session | None = None, sleep=time.sleep):
        cfg = (settings or {}).get("groq", {})
        self.models = list(cfg.get("models") or DEFAULT_MODELS)
        self.temperature = float(cfg.get("temperature", 0.8))
        self.max_tokens = int(cfg.get("max_tokens", 8000))
        self.s = session or requests.Session()
        self.sleep = sleep
        self.last_model = ""
        self._discovered = False
        self.state = self._load()

    # ------------------------------------------------------------ state
    def _load(self) -> dict:
        try:
            data = json.loads(_state_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:  # noqa: BLE001 - missing or corrupt file: start clean
            return {}

    def _save(self) -> None:
        try:
            _state_path().write_text(json.dumps(self.state, indent=1, sort_keys=True), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not save Groq model state: %s", exc)

    def _resting(self, model: str) -> bool:
        until = self.state.get("models", {}).get(model, {}).get("rest_until")
        try:
            return bool(until) and datetime.fromisoformat(until) > datetime.now(timezone.utc)
        except ValueError:
            return False

    def _mark(self, model: str, ok: bool, retired: bool = False) -> None:
        m = self.state.setdefault("models", {}).setdefault(model, {})
        now = datetime.now(timezone.utc)
        if ok:
            m.update(fails=0, rest_until=None, last_ok=now.isoformat())
            self.state["preferred"] = model
        else:
            m["fails"] = m.get("fails", 0) + 1
            if retired or m["fails"] >= 3:
                m["rest_until"] = (now + (timedelta(days=7) if retired else timedelta(hours=6))).isoformat()
                m["fails"] = 0
        self._save()

    # ------------------------------------------------------------ models
    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"}

    def _discover(self) -> None:
        if self._discovered:
            return
        self._discovered = True
        try:
            r = self.s.get(f"{API}/models", headers=self._headers(), timeout=30)
            if not r.ok:
                return
            live = [m.get("id", "") for m in r.json().get("data", []) if m.get("active", True)]
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not list Groq models: %s", exc.__class__.__name__)
            return
        live = [m for m in live if m and not SKIP.search(m)]
        if not live:
            return
        gone = [m for m in self.models if m not in live]
        if gone:
            log.warning("Groq models no longer listed, skipped: %s", ", ".join(gone))
        extra = sorted((m for m in live if m not in self.models), key=lambda n: ("70b" not in n and "120b" not in n, n))
        self.models = [m for m in self.models if m in live] + extra
        log.info("Groq models in use: %s", ", ".join(self.models[:8]))

    def order(self) -> list[str]:
        self._discover()
        pref = self.state.get("preferred")
        models = ([pref] if pref in self.models else []) + [m for m in self.models if m != pref]
        fresh = [m for m in models if not self._resting(m)]
        return fresh + [m for m in models if m not in fresh]  # resting ones = last resort

    # ------------------------------------------------------------ call
    def complete(self, system: str, prompt: str, json_mode: bool = True) -> str:
        if not _key():
            raise GroqError("GROQ_API_KEY is not set")
        last = "no model tried"
        for model in self.order():
            limited, max_tokens = False, self.max_tokens
            for attempt in range(1, 5):
                body = {"model": model, "temperature": self.temperature, "max_tokens": max_tokens,
                        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
                if json_mode:
                    body["response_format"] = {"type": "json_object"}
                if "gpt-oss" in model:
                    body["reasoning_effort"] = "low"
                try:
                    r = self.s.post(f"{API}/chat/completions", headers=self._headers(), json=body, timeout=180)
                except requests.RequestException as exc:
                    last = f"{model}: {exc.__class__.__name__}"
                    self.sleep(5 * attempt)
                    continue
                if r.ok:
                    try:
                        text = r.json()["choices"][0]["message"]["content"] or ""
                    except (ValueError, KeyError, IndexError):
                        text = ""
                    if text.strip():
                        log.info("Groq %s answered", model)
                        self.last_model = model
                        self._mark(model, True)
                        return text
                    last = f"{model}: empty answer"
                    break
                code, detail = r.status_code, r.text[:200]
                last = f"{model}: {code} {detail}"
                if code == 401:
                    raise GroqError("Groq rejected GROQ_API_KEY (401). Check the secret.")
                if code in (404,) or "decommission" in detail or "model_not_found" in detail or "does not exist" in detail:
                    self._mark(model, False, retired=True)
                    break
                if code == 400 and json_mode and "json" in detail.lower() and attempt == 1:
                    json_mode = False  # model rejects JSON mode / failed JSON: ask once more without it
                    continue
                m = re.search(r"maximum value for `max_tokens` is (?:less than the [^0-9]*)?(\d+)|less than or equal to `(\d+)`", detail)
                if code == 400 and m:
                    max_tokens = min(max_tokens, int(m.group(1) or m.group(2)))  # small model: ask with its own cap
                    continue
                if code in (413, 429) and "too large" in r.text.lower():
                    limited = True
                    break  # this prompt is bigger than the model's per-minute budget: next model
                if code == 429:
                    limited = True  # per-minute limit: wait as Groq says (max 65 s), then retry, else next model
                    wait = r.headers.get("retry-after") or (re.search(r"try again in ([\d.]+)s", r.text) or [None, None])[1]
                    try:
                        wait = float(wait) if wait is not None else 0.0
                    except ValueError:
                        wait = 0.0
                    if "per day" in r.text.lower() or not 0 < wait <= 65 or attempt >= 3:
                        break
                    self.sleep(wait + 1)
                    continue
                if code in RETRYABLE and attempt < 3:
                    self.sleep(min(30, 5 * 2 ** (attempt - 1)))
                    continue
                break
            log.warning("Groq %s failed (%s); next model", model, last[:160])
            if not limited:  # rate limits are not the model's fault: it keeps its place
                self._mark(model, False)
        raise GroqError(f"all Groq models failed; last: {last[:200]}")
