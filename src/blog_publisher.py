"""The blog on GitHub Pages: the home of every main article.

Nothing is sent anywhere here: the run commits the article folder and blog-pages.yml rebuilds the site from it.
An article counts as published once it passed the pre-publish check, under the address site_builder gives it.
Screenshots are linked from publishing.image_base_url (this public repository's files).
"""
from __future__ import annotations

import re
from pathlib import Path

from .medium_publisher import PublishResult

IMAGE_WITH_CAPTION = re.compile(r"!\[([^\]]*)\]\((screenshots/[^)\s]+)\)(\n\*[^\n]*\*)?")


def short_tags(tags: list[str], limit: int = 4) -> list[str]:
    out: list[str] = []
    for tag in tags:
        clean = re.sub(r"[^a-z0-9]", "", tag.lower())[:30]
        if clean and clean not in out:
            out.append(clean)
    return out[:limit]


def prepare_body(markdown: str, image_base_url: str) -> str:
    base = image_base_url.rstrip("/")

    def swap(m: re.Match) -> str:
        if not base:
            return ""
        return f"![{m.group(1)}]({base}/{m.group(2)}){m.group(3) or ''}"

    return re.sub(r"\n{3,}", "\n\n", IMAGE_WITH_CAPTION.sub(swap, markdown)).strip() + "\n"


def post_slug(article_dir: Path) -> str:
    """Folder name without its date: the last part of the post's address."""
    return article_dir.name[11:] or article_dir.name


class BlogPublisher:
    def __init__(self, settings: dict):
        self.base = settings["blog"]["url"].rstrip("/") + "/"

    def publish(self, article_dir: Path) -> PublishResult:
        slug = post_slug(article_dir)
        return PublishResult(True, "published", url=f"{self.base}posts/{slug}/", post_id=slug,
                             details={"publishStatus": "public"})
