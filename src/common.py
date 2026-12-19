"""Shared helpers: paths, settings, JSON storage, logging with secret redaction."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "settings.json"
DATA_DIR = ROOT / "data"
ARTICLES_DIR = ROOT / "articles"
LOGS_DIR = ROOT / "logs"
TOOLS_PATH = DATA_DIR / "tools.json"
HISTORY_PATH = DATA_DIR / "history.json"

SECRET_ENV_VARS = ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4", "GEMINI_API_KEY_5", "MEDIUM_INTEGRATION_TOKEN", "DEVTO_API_KEY", "TELEGRAPH_TOKEN",
                   "BLOGGER_CLIENT_ID", "BLOGGER_CLIENT_SECRET", "BLOGGER_REFRESH_TOKEN", "WPCOM_TOKEN",
                   "GHOST_ADMIN_KEY", "TUMBLR_CONSUMER_KEY", "TUMBLR_CONSUMER_SECRET", "TUMBLR_TOKEN",
                   "TUMBLR_TOKEN_SECRET", "WRITEAS_TOKEN", "MASTODON_TOKEN", "MASTODON_API_KEY", "BLUESKY_APP_PASSWORD", "BSKY_API_KEY", "TUMBLR_API_KEY", "OAUTH_CONSUMER_KEY")


def load_settings(path: Path | str | None = None) -> dict[str, Any]:
    with open(path or CONFIG_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def read_json(path: Path, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError:
        # Self-repair: take the newest good copy from git history instead of starting from empty
        # (an empty history would re-post old articles, an empty tools list would stop the run).
        log = logging.getLogger("common")
        import subprocess
        for back in range(1, 20):
            try:
                old = subprocess.run(["git", "show", f"HEAD~{back}:{Path(path).resolve().relative_to(ROOT).as_posix()}"],
                                     cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
                if old.returncode == 0:
                    data = json.loads(old.stdout)
                    write_json(path, data)
                    log.warning("Corrupt JSON in %s; restored the copy from %d commits back", path, back)
                    return data
            except (ValueError, OSError, subprocess.SubprocessError):
                continue
        log.error("Corrupt JSON in %s and no good copy in git; using default", path)
        return default


def write_json(path: Path, data: Any) -> None:
    """Atomic write so a crash never leaves a half-written history file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def slugify(text: str, max_len: int = 70) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    if len(text) > max_len:
        text = text[:max_len].rsplit("-", 1)[0]
    return text or "article"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().replace(microsecond=0).isoformat()


def local_now(settings: dict) -> datetime:
    return datetime.now(ZoneInfo(settings.get("schedule", {}).get("timezone", "UTC")))


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


_MD_STRIP = [
    (re.compile(r"```.*?```", re.S), " "),
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), " "),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"[#>*_`|-]+"), " "),
]


def word_count(markdown: str) -> int:
    text = markdown
    for rx, rep in _MD_STRIP:
        text = rx.sub(rep, text)
    return len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'’]*", text))


class SecretRedactor(logging.Filter):
    """Removes secret values (and anything that looks like a key=... param) from log records."""

    KEY_PARAM = re.compile(r"((?:key|token|api_key|access_token)=)[^&\s\"']+", re.I)
    BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I)

    def __init__(self) -> None:
        super().__init__()
        self.secrets = [v for k in SECRET_ENV_VARS if (v := os.environ.get(k)) and len(v) >= 6]

    def redact(self, msg: str) -> str:
        for secret in self.secrets:
            msg = msg.replace(secret, "***")
        msg = self.KEY_PARAM.sub(r"\1***", msg)
        return self.BEARER.sub(r"\1***", msg)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover - malformed record
            return True
        record.msg = self.redact(msg)
        record.args = None
        if record.exc_info:
            # Render the traceback now so it can be redacted too.
            record.exc_text = self.redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def setup_logging(level: str = "INFO") -> Path:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / f"run-{utc_now().strftime('%Y%m%d-%H%M%S')}.log"
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s [%(name)s] %(message)s", "%Y-%m-%dT%H:%M:%SZ")
    fmt.converter = time.gmtime
    redactor = SecretRedactor()
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level.upper())
    for handler in (logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")):
        handler.setFormatter(fmt)
        handler.addFilter(redactor)
        root.addHandler(handler)
    for noisy in ("urllib3", "httpx", "httpcore", "google_genai", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return log_path
