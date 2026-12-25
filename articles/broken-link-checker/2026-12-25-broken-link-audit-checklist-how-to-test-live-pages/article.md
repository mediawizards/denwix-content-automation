---
title: "Broken Link Audit Checklist: How to Test Live Pages"
subtitle: "Use this quick step-by-step checklist to find dead links and broken images without sorting through false alarms."
description: "Run a fast broken link audit on any live page. Check internal links, external links, and images to catch 404 errors without bot wall noise."
tags: ["link audit", "broken link checker", "seo maintenance", "website audit"]
tool: "Broken Link Checker"
tool_url: "https://denwix.com/broken-link-checker/"
angle: "quick checklist for getting good results"
focus_keyword: "broken link audit"
yoast: "{'ok': True, 'focus_keyphrase': 'broken link audit', 'density': 0.53, 'uses': 7, 'checks': {'keyphrase_in_title': True, 'keyphrase_in_meta': True, 'keyphrase_in_first_paragraph': True, 'keyphrase_in_2plus_subheadings': True, 'density_ok': True, 'meta_length_ok': True}, 'gaps': [], 'warnings': []}"
readability: "{'ok': True, 'ease': 60.65713255655052, 'band': 'Plain English', 'kind': 'ok', 'fk': 7.993711295716906, 'fog': 10.060473981371597, 'smog': 10.31137664058796, 'ari': 8.550107526881721, 'wps': 12.86021505376344, 'spw': 1.5735785953177257, 'words': 1196, 'sentences': 93, 'poly_pct': 12.290969899665551, 'long': []}"
generated_at: "2026-12-25T09:41:02+00:00"
words: "1408"
platform: "tumblr"
variant_of: "articles/broken-link-checker/2026-12-25-how-to-troubleshoot-broken-links-on-any-web-page"
model: "gemini-3.8-flash"
links: "{'kept': [{'anchor': 'Broken Link Checker', 'url': 'https://denwix.com/broken-link-checker/'}, {'anchor': 'Link Extractor', 'url': 'https://denwix.com/link-extractor/'}, {'anchor': 'Broken Link Checker', 'url': 'https://denwix.com/broken-link-checker/'}], 'removed': [{'anchor': '', 'url': 'https://`', 'reason': 'bare non-Denwix URL'}]}"
screenshots: ["{'file': 'tool-interface.png', 'alt': 'Broken Link Checker tool interface on Denwix with main tool area and the input box highlighted'}", "{'file': 'tool-panel.png', 'alt': 'Broken Link Checker working area on Denwix with the input box highlighted'}", "{'file': 'page-guide.png', 'alt': 'Broken Link Checker guide section on Denwix with the \"How the Broken Link Checker Works, Step by Step\" heading highlighted'}", "{'file': 'full-page.png', 'alt': 'Broken Link Checker on Denwix: full page view including the tool and its guide'}"]
---

# Broken Link Audit Checklist: How to Test Live Pages

*Use this quick step-by-step checklist to find dead links and broken images without sorting through false alarms.*

Test your pages just as your server sends them. Do not assume every visible link works for every visitor. When a reader clicks a missing link or sees an empty image box, trust drops right away. Most visitors who hit a 404 error simply leave the page. Running a structured broken link audit protects your content quality by catching dead resources early.

A thorough audit must look deeper than simple surface codes. Many dead pages hide behind multiple redirects. Others sit behind server security checks. Performing a regular broken link audit ensures you isolate genuine dead ends without wasting hours sorting through bot blocks.

Following a checklist keeps your maintenance work focused and fast. You can inspect an entire document quickly. Follow every path to its final address, and build a clear fix list in minutes.

**Key takeaways**
- Scan any live public page without signing up for an account.
- Test up to 400 addresses per scan, covering internal URLs, external URLs, and images.
- Follow complete redirect chains to reveal hidden 404 responses at the final stop.
- Separate automated bot walls from actual dead pages to avoid false alarms.

## Checklist Step 1: Prepare the Target URL for a Broken Link Audit

Start your check by selecting a single live public page. The [Broken Link Checker](https://denwix.com/broken-link-checker/) reads one live page at a time directly over the web. The scanner fetches data over a live connection. Because of this, the target page must be reachable without a password.

Paste the full web address into the input box on the screen. If you forget to include the initial protocol, the tool adds ` to the front. This helps stop simple typing errors from blocking your scan before it starts.

Each scan checks up to 400 addresses found across the supplied document. This generous allowance covers most long articles, landing pages, and resource lists. If your article contains hundreds of references, you can test them all in one go.

![Broken Link Checker tool interface on Denwix with main tool area and the input box highlighted](screenshots/tool-interface.png)
*Figure 1: What you see when you open the Broken Link Checker on Denwix.*

Keep in mind that no account creation is required to use this tool. You can open the page, enter your address, and begin your work immediately.

## Checklist Step 2: Understand Which Assets the Scanner Reads

Before running your scan, make sure you know how the server parses your page. The scanner reads the raw response sent directly from your hosting server. Because of this, links added dynamically by client-side JavaScript after the initial load are not included in the test.

The tool groups links into distinct sets as it reads the document. It extracts internal links pointing within your own domain and outbound links pointing to external sites. It also pulls image sources so you can spot missing media files before visitors do.

During this check, the scanner treats domain variations well. It recognizes `example.com` and `www.example.com` as the same property. A `www` prefix will never trick the tool into marking your own internal links as external.

The scanner also ignores non-web protocols automatically. Addresses using `mailto:` or `tel:` schemes have no web pages to fetch, so the tool skips them. This keeps your output focused strictly on actual pages and media assets.

## Checklist Step 3: Run the Scan and Trace Multi-Hop Redirects

Click the **Find broken links** button to start the audit. The remote server requests the target document once and begins reading the markup. As the scanner encounters addresses, it contacts each server. It then draws the status onto your screen in real time.

One common pitfall in basic link testing is incomplete redirect tracking. A simple scanner might follow only the initial hop of a redirect. If that first jump returns a temporary redirect code, a basic tool might incorrectly label the link as functional.

![Broken Link Checker working area on Denwix with the input box highlighted](screenshots/tool-panel.png)
*Figure 2: Where the work happens in the Broken Link Checker.*

This broken link audit scanner handles redirects properly. It follows every hop along the entire chain to inspect the eventual destination. If an outbound reference redirects twice and finishes on a 404 Not Found error, the tool correctly flags the original link as broken.

Tracking the complete route prevents broken destinations from slipping past your checks. You see the true outcome that real visitors experience when they click your content.

## Checklist Step 4: Separate Real Failures from False Positives

A dependable broken link audit must distinguish between actual dead pages and anti-bot screens. Many large platforms block automated web crawlers with response codes like 403 Forbidden, 429 Too Many Requests, or 999. Human visitors using a standard web browser can often read those same pages without trouble.

The tool groups these bot wall responses separately. By labeling robot blocks on their own, the software keeps the broken list compact and trustworthy. You avoid chasing phantom errors on pages that function fine for human readers.

A link receives a broken verdict only when technical evidence proves it cannot load. The table below illustrates how different server answers shape the final audit verdict.

| Status or Condition | What the Server Found | Final Verdict |
| --- | --- | --- |
| 404 or 410 Code | Resource was removed or missing | Broken |
| Connection Failure | Server dropped the request | Broken |
| Unresolved Domain | Hostname does not exist in DNS | Broken |
| Infinite Loop | Redirect chain fails to resolve | Broken |
| 403, 429, or 999 Code | Server blocked the automated test | Bot Wall (Separate Label) |
| Direct 200 Code | Page loads normally on the server | Working |

By filtering out false alarms, you can focus your time on resources that genuinely need replacement.

## Checklist Step 5: Filter Results and Export Your Action List

Once the scan finishes, review the summary data. If the same URL appears multiple times inside the same document, the tool combines it into a single line entry. It also tracks the total count so you know how often that resource appears in your copy.

You can narrow the results using the built-in view filters. Filter your list by address type to inspect internal links, external links, or embedded images. You can also filter specifically by verdict, such as selecting only broken entries to isolate immediate issues.

![Broken Link Checker guide section on Denwix with the "How the Broken Link Checker Works, Step by Step" heading highlighted](screenshots/page-guide.png)
*Figure 3: Built-in guidance on the Broken Link Checker page.*

Once you isolate your broken items, copy the clean list directly to your clipboard or download it as a CSV file. You can hand this spreadsheet straight to your editorial or web development team. If you want to review the exact clickable wording and relationship attributes for those links, you can also inspect them using the [Link Extractor](https://denwix.com/link-extractor/).

Working from a filtered export makes fixing errors straightforward. You can update obsolete destinations, correct mistyped image paths, and remove defunct external citations systematically.

## Frequently Asked Questions

### Why are phone and email links ignored during the scan?
Phone and email addresses use `tel:` and `mailto:` protocols instead of web protocols. Because these links launch communication apps rather than loading web documents, they have no web pages to test. The tool automatically skips them to keep your report clean.

### How does the scanner handle duplicate addresses on the same page?
When an address appears multiple times on the tested page, the tool records it once in the results list. It displays the URL as a single row while logging the exact number of times that address appeared in your markup.

### Does the tool detect links added by client-side JavaScript?
No. The scanner reads the initial HTML response delivered directly by the host server. Any hyperlinks or image tags injected into the document by client-side scripts after load will not appear in the scan results.

### What is the difference between a bot wall and a broken link?
A broken link represents a confirmed error, such as a 404 response, an expired domain, or a redirect loop. A bot wall occurs when a server blocks automated requests using codes like 403, 429, or 999. The tool isolates bot walls so you do not mistake crawler blocks for dead pages.

## Final Thoughts on Running a Broken Link Audit

Routine maintenance keeps your website professional, dependable, and pleasant to explore. When links break or media files disappear, visitors lose confidence in your site and bounce to other destinations. Performing a regular broken link audit eliminates dead ends before they cause problems.

Using a focused checklist helps you work efficiently. You can rely on the free [Broken Link Checker](https://denwix.com/broken-link-checker/) to trace deep redirects. It skips bot wall false alarms and exports a clean list of repairs in seconds.
