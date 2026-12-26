"""Chooses related Denwix tools and enforces link rules on generated markdown."""
from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

from .duplicate_detector import tokens

log = logging.getLogger("backlinks")

CODE_RE = re.compile(r"(```.*?```|`[^`\n]+`)", re.S)
LINK_RE = re.compile(r"(?<!!)\[([^\]\n]+)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")


def normalize_url(url: str) -> str:
    p = urlparse(url.strip())
    path = p.path or "/"
    if not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]:
        path += "/"
    return f"https://{p.netloc.lower()}{path}"


class LinkVerifier:
    """Checks that a URL really answers 200 (uses the polite scanner Fetcher). Results are cached."""

    def __init__(self, fetcher, host: str):
        self.fetcher = fetcher
        self.host = host
        self.cache: dict[str, bool] = {}

    def verify(self, url: str) -> bool:
        if url in self.cache:
            return self.cache[url]
        ok = False
        resp = self.fetcher.get(url)
        if resp is not None and resp.status_code == 200:
            ok = urlparse(resp.url or url).netloc.lower() == self.host
        if not ok:
            log.warning("Link check failed for %s (%s)", url, getattr(resp, "status_code", "no response"))
        self.cache[url] = ok
        return ok


class BacklinkManager:
    def __init__(self, settings: dict, tools_db: dict, verifier: LinkVerifier):
        self.settings = settings
        self.host = urlparse(settings["site"]["base_url"]).netloc.lower()
        self.tools = tools_db.get("tools", {})
        self.known = {normalize_url(u) for key in ("tools", "site_articles", "other_pages") for u in tools_db.get(key, {})}
        self.verifier = verifier
        self.max_links = settings["articles"].get("max_links_per_article", 5)

    def related_tools(self, tool: dict, k: int | None = None) -> list[dict]:
        k = k if k is not None else self.settings["articles"].get("related_tools_per_article", 3)
        base = tokens(tool.get("name", "") + " " + urlparse(tool["url"]).path.replace("-", " "))
        scored = []
        for url, other in self.tools.items():
            if url == tool["url"] or not other.get("in_sitemap", True) or other.get("last_http_status", 200) != 200:
                continue
            other_t = tokens(other.get("name", "") + " " + urlparse(url).path.replace("-", " "))
            if not base or not other_t:
                continue
            score = len(base & other_t) / len(base | other_t)
            if score > 0:
                scored.append((score, other.get("name", ""), other))
        scored.sort(key=lambda s: (-s[0], s[1]))  # related links always point to tools
        return [s[2] for s in scored[:k]]

    def process(self, markdown: str, primary: dict) -> tuple[str, dict]:
        """Unwrap foreign, unknown, unverified, duplicate or excess links; make sure the primary tool is linked."""
        primary_url = normalize_url(primary["url"])
        report = {"kept": [], "removed": []}
        counts: dict[str, int] = {}

        def repl(m: re.Match) -> str:
            anchor, raw = m.group(1), m.group(2)
            url = normalize_url(raw) if raw.startswith("http") else None
            reason = None
            if url is None or urlparse(url).netloc != self.host:
                reason = "not a Denwix URL"
            elif url not in self.known:
                reason = "URL not in scanned Denwix pages (possibly invented)"
            elif sum(counts.values()) >= self.max_links:
                reason = "link limit reached"
            elif counts.get(url, 0) >= (2 if url == primary_url else 1):
                reason = "repeated link"
            elif not self.verifier.verify(url):
                reason = "destination did not return HTTP 200"
            if reason:
                report["removed"].append({"anchor": anchor, "url": raw, "reason": reason})
                return anchor
            counts[url] = counts.get(url, 0) + 1
            report["kept"].append({"anchor": anchor, "url": url})
            return f"[{anchor}]({url})"

        def outside_code(fn, text: str) -> str:
            """Example addresses inside `code` are part of the explanation: they are never links and stay as written."""
            return "".join(part if i % 2 else fn(part) for i, part in enumerate(CODE_RE.split(text)))

        markdown = outside_code(lambda t: re.sub(r"\[\[([^\[\]\n]+)\]\]\(", r"[\1](", t), markdown)  # [[name]](url) -> [name](url)
        result = outside_code(lambda t: LINK_RE.sub(repl, t), markdown)
        if counts.get(primary_url, 0) == 0:
            if not self.verifier.verify(primary_url):
                raise ValueError(f"Primary tool URL is not reachable: {primary_url}")
            sentence = f"You can try the [{primary['name']}]({primary_url}) for free on Denwix."
            result = self._append_to_conclusion(result, sentence)
            report["kept"].append({"anchor": primary["name"], "url": primary_url, "inserted": True})

        def drop_stray(m: re.Match) -> str:
            if urlparse(m.group(0)).netloc.lower() == self.host:
                return m.group(0)
            report["removed"].append({"anchor": "", "url": m.group(0), "reason": "bare non-Denwix URL"})
            return ""

        result = outside_code(lambda t: re.sub(r"(?<![(<\[])https?://[^\s)>\]]+", drop_stray, t), result)
        for item in report["removed"]:
            log.info("Removed link %s (%s)", item["url"], item["reason"])
        return result, report

    @staticmethod
    def _append_to_conclusion(markdown: str, sentence: str) -> str:
        m = re.search(r"^##\s+.*(conclusion|final|wrapping up|summary|bottom line|takeaway).*$", markdown, re.I | re.M)
        if not m:
            return markdown.rstrip() + "\n\n" + sentence + "\n"
        nxt = re.search(r"^##\s+", markdown[m.end():], re.M)
        end = m.end() + nxt.start() if nxt else len(markdown)
        section = markdown[:end].rstrip()
        return section + "\n\n" + sentence + "\n\n" + markdown[end:].lstrip()
