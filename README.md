# Denwix content automation

A daily job on GitHub Actions that scans [denwix.com](https://denwix.com/) for tool pages, writes 2–3 original articles with Google Gemini, takes real screenshots of the tool pages with Playwright, adds checked links back to Denwix, and publishes to Medium **only when an authorized Medium integration token exists**. Your PC does not need to be on. Everything runs on GitHub's servers.

## How a run works

1. **Scan** (`src/scanner.py`). It reads `robots.txt`, follows the sitemap, skips policy, login and contact pages and other-language copies, waits 2 s between requests and fetches at most 150 pages per run. A page is re-read only after 7 days. Tool facts (name, URL, description, features, headings, page text) are stored in `data/tools.json`, and each tool's publication status is tracked there too.
2. **Plan** (`src/scheduler.py`, `src/duplicate_detector.py`). Each day gets a fixed target of 2 or 3 articles. Tools covered in the last 21 days are skipped, and so are angles already used for a tool. Two near-identical tools (for example "PNG to JPG" and "JPG to PNG") are never picked on the same day.
3. **Write** (`src/gemini_writer.py`). Gemini receives only the scanned facts. The prompt forbids invented features, statistics, competitor comparisons and hype. Drafts that are too short or have missing sections are sent back once with feedback. Titles and article bodies are checked against the history (title similarity plus MinHash content similarity), and a draft that is too close to an earlier one is rejected.
4. **Links** (`src/backlink_manager.py`). Only Denwix URLs that the scanner actually found are kept. Every link is checked for HTTP 200. Foreign, invented, dead, repeated or excess links are turned back into plain text. If the main tool is not linked, one link is added to the conclusion.
5. **Screenshots** (`src/screenshot_capture.py`). Chromium opens the tool page and captures the visible interface, the main tool panel and a full-page view. It never types into or submits a tool. Images are resized to 1600 px and optimized with Pillow. Alt text stays under 125 characters. Each image goes where the article talks about it.
6. **Save**. Files are written to `articles/<tool>/<date>-<title>/`:
   ```
   article.md      # front matter + article
   medium.md       # Medium-ready version (title, subtitle, AI-assistance note)
   meta.json       # tags, link report, quality warnings, screenshots
   screenshots/    # tool-interface.png, tool-panel.png, full-page.png
   ```
7. **Publish** (`src/medium_publisher.py`). See below. An article counts as `published` only when Medium answers `201` with a post URL.
8. **Persist**. The workflow commits `articles/`, `data/` and `logs/` back to the repo and also uploads them as a run artifact (kept 30 days).

## Medium: what is and isn't possible

Findings as of December 2026:

- Medium's official REST API ([github.com/Medium/medium-api-docs](https://github.com/Medium/medium-api-docs)) is archived, and **Medium no longer issues new integration tokens**. Tokens created before that still work.
- Logging in with a browser robot, using private endpoints or getting around Medium's login and CAPTCHA protections is not authorized, so this project doesn't do any of those.

The result:

| Your situation | What happens |
|---|---|
| You have an old Medium integration token and add it as `MEDIUM_INTEGRATION_TOKEN` | Screenshots are uploaded through `POST /v1/images` and the article is created through `POST /v1/users/{id}/posts` with title, markdown content, tags, license and optional canonical URL. The history records `published` (or `medium_draft` if `publish_status` is `draft`) and the Medium URL. |
| No token, or Medium rejects it | The article is saved as `medium.md` with its screenshots in the repo. The history records `publish_unavailable` with the exact reason, which also appears in the run summary. Nothing is reported as published. |

If you publish a saved article by hand: open `medium.md`, paste it into a new Medium story and upload the images from `screenshots/`. You can also use Medium's **Import a story** with a public URL.

Medium's rules ask for AI-assisted writing to be disclosed. Each `medium.md` ends with a short note saying so (`articles.ai_disclosure` in settings).

## Article layout, screenshots and checks

- **Layout:** title, subtitle, a short intro, a *Key takeaways* list, at least one table built from the tool's
  documented facts, how-to sections, FAQ and conclusion. Every article gets a 1000x420 cover (`screenshots/cover.png`).
- **Screenshots** are real captures of the live page, never mockups. Each one sits in its own section with a
  numbered caption (*Figure 1: ...*), never two in a row. Highlights are drawn on the live page before capture:
  - the tool card is outlined as **Main tool area** (only when it fits fully in the frame);
  - the button that runs the tool (Convert, Generate, Analyse...) is marked **Click: <its real text>**;
    Copy, Clear, Download, Swap and sample buttons are never chosen;
  - tools that work as you type have no run button, so the input box or upload area is marked instead;
  - the guide shot marks the section heading. Cookie banners and floating buttons are hidden, nothing is clicked.
  Alt text and captions say exactly what is highlighted. Use the **Screenshot preview** workflow to check any page.
- **Pre-publish checker** (`src/prepublish_checker.py`) runs before every post and blocks it on any error: title
  length, word count, section count, H1 in body, unclosed code, leftover markers or placeholders, missing
  disclosure, image files and hosted image/cover URLs (HTTP 200 image), alt text, back-to-back images, every link is
  Denwix and live, at least one Denwix link, and no copying from earlier articles. The report
  is saved in `meta.json` (`prepublish_check`).

## Self-repair

- A failed article is replaced by the next topic, so the daily count is still met (spare topics are planned).
- Each run first retries, for up to 7 days and 3 tries, any article whose publish or check failed.
- If the main step fails, the workflow waits 2 minutes and retries with the stored site data.
- Two catch-up runs (14:00 and 19:00 PKT) only make up articles the morning run missed.
- Retired Gemini models are replaced automatically by the newest available flash model.

## Setup (one time)

### 1. GitHub secrets

Go to **Repository → Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Required | Value |
|---|---|---|
| `GEMINI_API_KEY` | yes | A key from [Google AI Studio](https://aistudio.google.com/apikey) |
| `MEDIUM_INTEGRATION_TOKEN` | no | Only an existing Medium integration token (Medium → Settings → Security and apps → Integration tokens, if your account still shows it) |

Or set them from a terminal with the GitHub CLI. It prompts for the value, so the value never shows up in shell history:

```powershell
gh secret set GEMINI_API_KEY --repo mediawizards/denwix-content-automation
```

Secrets reach the code only as environment variables. The logger hides their values (and any `key=`, `token=` or `Bearer …` text) in every log line and traceback. Never commit a key to the repo.

### 2. Firewall

The scanner and the link checker identify themselves with the user agent `DenwixSeoChecker/1.0`, which the Denwix firewall treats as friendly. If GitHub's IP ranges get blocked anyway, the run log shows `robots.txt returned 403`, and the job then keeps working from the stored `data/tools.json` instead of crawling.

### 3. Test it

Go to **Actions → Daily Denwix publisher → Run workflow**. `dry_run` is on by default: articles and screenshots are created and committed, and nothing is published. Set `count` to `1` for a quick test.

## Schedule

The job runs every day at **10:00 Asia/Karachi** (`cron: "0 5 * * *"`, since GitHub cron uses UTC). To change the time, edit the cron line in `.github/workflows/daily-publisher.yml` and `schedule.cron_utc` in `config/settings.json`. A test checks that the two match. Two runs never overlap (`concurrency`). The whole job times out after 90 minutes, and generation alone after 70.

## Configuration (`config/settings.json`)

| Key | Meaning |
|---|---|
| `articles.per_day_min` / `per_day_max` | Daily target (2–3). A second run on the same day only makes up the difference. |
| `articles.min_words` / `max_words` | Article length (default 1200–1800) |
| `articles.language` | Article language |
| `articles.max_links_per_article`, `related_tools_per_article` | Link limits |
| `articles.angles`, `intro_styles` | Topic angles and opening styles, rotated to keep articles different |
| `gemini.model`, `fallback_models` | Gemini model (default `gemini-3.8-flash`, falls back to `gemini-3.7-flash` and `gemini-3.5-flash`; if all are retired the newest Flash model is picked automatically) |
| `gemini.max_retries`, `initial_backoff_seconds`, `request_spacing_seconds` | Rate-limit handling (exponential backoff on 429/5xx, pause between articles) |
| `screenshots.width` / `height` / `format` / `quality` / `max_width` | Screenshot resolution and format (`png`, `jpeg`, `webp`; Medium accepts png/jpeg/gif only) |
| `screenshots.full_page`, `embed_full_page` | Capture a full-page image; embed it in the article or only keep it in the folder |
| `duplicates.tool_cooldown_days` | Days before the same tool can be covered again (21) |
| `duplicates.*_threshold` | Similarity limits for titles, content and same-day tools |
| `publishing.destinations` | `["medium"]`, or `[]` to only save files |
| `publishing.medium.publish_status` | `public`, `draft` or `unlisted` |
| `publishing.medium.canonical_url` | Optional canonical URL for Medium posts |
| `schedule.timezone`, `daily_time`, `cron_utc` | Asia/Karachi, 10:00, `0 5 * * *` |
| `site.*` | Crawl delay, pages per run, rescan interval, excluded paths and languages |

## Command line (as used by the workflow)

```
python -m src.main                # daily run
python -m src.main --dry-run      # never publish
python -m src.main --count 1      # override article count
python -m src.main --scan-only    # only refresh data/tools.json
python -m src.main --skip-scan    # use stored tools database
python -m pytest -q               # tests
```

## Files

```
.github/workflows/daily-publisher.yml   schedule, tests, run, commit, artifact
src/scanner.py            robots.txt + sitemap crawl, fact extraction
src/gemini_writer.py      prompt, retries, model fallback, quality checks
src/backlink_manager.py   related tools, link verification and clean-up
src/screenshot_capture.py Playwright capture + Pillow optimisation + alt text
src/duplicate_detector.py cooldowns, angle reuse, title/content similarity
src/medium_publisher.py   official Medium API only
src/scheduler.py          daily target and topic plan
src/article_builder.py    screenshot placement, article.md / medium.md, format checks
src/main.py               orchestration, history, run summary
data/tools.json           discovered tools and their publication status
data/history.json         every article: tool, angle, title, status, reason, Medium URL
logs/                     timestamped run logs (secrets redacted)
tests/                    scanner, Gemini, links, screenshots, duplicates, formatting, Medium, workflow
```

## Error handling

| Problem | Behaviour |
|---|---|
| Gemini 429 / 5xx / timeout | Up to 5 retries with exponential backoff, then the fallback model |
| Bad Gemini key (401/403) | Stops at once with a clear message; the run is marked failed |
| Website down or blocked | Keeps the stored tools database; skips crawling |
| Dead or invented link | Removed. If the main tool URL itself is unreachable, the article is skipped. |
| Browser or screenshot failure | The article is saved without images and the error is logged |
| Medium unavailable or failing | Files stay in the repo; status `publish_unavailable` / `publish_failed` with the reason |
| Push conflict | `git pull --rebase` and up to 3 retries |

The run's exit code is non-zero when no article could be created, so GitHub flags the run and emails you.
