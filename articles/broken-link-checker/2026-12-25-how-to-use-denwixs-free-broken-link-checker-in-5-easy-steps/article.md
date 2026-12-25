---
title: "How to Use Denwix’s Free Broken Link Checker in 5 Easy Steps"
subtitle: "A beginner’s guide to finding and fixing dead links and images on any web page"
description: "Learn how to use Denwix’s free broken link checker to spot dead links and images quickly. Step‑by‑step tutorial for beginners."
tags: ["broken link checker", "dead link detection", "SEO tools", "web maintenance"]
tool: "Broken Link Checker"
tool_url: "https://denwix.com/broken-link-checker/"
angle: "step-by-step beginner tutorial"
focus_keyword: "broken link checker"
yoast: "{'ok': True, 'focus_keyphrase': 'broken link checker', 'density': 0.57, 'uses': 5, 'checks': {'keyphrase_in_title': True, 'keyphrase_in_meta': True, 'keyphrase_in_first_paragraph': True, 'keyphrase_in_2plus_subheadings': True, 'density_ok': True, 'meta_length_ok': True}, 'gaps': [], 'warnings': []}"
readability: "{'ok': True, 'ease': 72.30959821428573, 'band': 'Fairly easy', 'kind': 'ok', 'fk': 6.108144841269844, 'fog': 8.428703703703704, 'smog': 9.103633062298677, 'ari': 5.870615079365081, 'wps': 11.8125, 'spw': 1.4484126984126984, 'words': 756, 'sentences': 64, 'poly_pct': 9.25925925925926, 'long': [{'words': 29, 'text': 'The tool follows all redirects to the final destination, so if a link redirects twice and ends up on a 404 page, it will still be flagged as broken.'}]}"
generated_at: "2026-12-25T13:16:13+00:00"
words: "1008"
platform: "telegraph"
variant_of: "articles/broken-link-checker/2026-12-25-how-to-troubleshoot-broken-links-on-any-web-page"
model: "groq:openai/gpt-oss-20b"
links: "{'kept': [{'anchor': 'Broken Link Checker', 'url': 'https://denwix.com/broken-link-checker/', 'inserted': True}], 'removed': [{'anchor': '', 'url': 'https://\",', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://example.com/blog/first-post', 'reason': 'bare non-Denwix URL'}]}"
screenshots: ["{'file': 'tool-interface.png', 'alt': 'Broken Link Checker tool interface on Denwix with main tool area and the input box highlighted'}", "{'file': 'tool-panel.png', 'alt': 'Broken Link Checker working area on Denwix with the input box highlighted'}", "{'file': 'page-guide.png', 'alt': 'Broken Link Checker guide section on Denwix with the \"How the Broken Link Checker Works, Step by Step\" heading highlighted'}", "{'file': 'full-page.png', 'alt': 'Broken Link Checker on Denwix: full page view including the tool and its guide'}"]
---

# How to Use Denwix’s Free Broken Link Checker in 5 Easy Steps

*A beginner’s guide to finding and fixing dead links and images on any web page*

Broken link checker tools are essential for keeping your site error‑free. A few hours after launching a new blog post, you notice visitors are leaving quickly. The most common culprit? Dead links. Imagine a reader clicking a link that leads to a 404 page or a missing image that leaves a blank spot in your article. That moment can cost you trust and traffic.

You don’t need a fancy subscription to hunt these problems. Denwix offers a free online tool that scans one live page and lists every internal link, external link, and image. It follows redirects, labels server errors, and separates false alarms caused by robots.txt. In this article we walk through how to use the tool from start to finish, with practical examples and a few hidden tricks.

---

**Key takeaways**
- The tool scans a single URL and returns up to 400 link checks.
- It distinguishes real 404 errors from temporary server blocks.
- You can filter results by type (internal, external, images) and verdict (broken, working).
- Results can be copied or downloaded as CSV for team use.

---

## 1. Getting Ready: What You Need
Before you open the tool, make sure you have:

![Broken Link Checker working area on Denwix with the input box highlighted](screenshots/tool-panel.png)
*Figure 1: Close-up of the Broken Link Checker controls.*

1. A working internet connection.
2. The exact URL of the page you want to test. Include the full address – if you leave out " the system will add it automatically.
3. A text editor or spreadsheet app if you want to keep the CSV file.

The tool itself runs in your browser; no download or sign‑up is required.

---

## 2. Launching the Broken Link Checker
Navigate to the tool’s page:

https://denwix.com/broken-link-checker/

You’ll see a simple interface: a single input box and a **Find broken links** button. The page title and meta description already hint that the scanner is free and works on one live page.

![Broken Link Checker tool interface on Denwix with main tool area and the input box highlighted](screenshots/tool-interface.png)
*Figure 2: First view of the Broken Link Checker page on Denwix.*

The interface is minimalistic. Above the input field you can read that the system will read the page once and populate the list as results arrive.

---

## 3. Performing a Scan – Step by Step
1. **Paste the URL** of the page you want to test. For example:
   ```
   
   ```
2. Click the **Find broken links** button.
3. Wait a few moments. The scanner reads the page from the server, gathers every link and image, and then asks each address for its status.
4. Once the scan finishes, a table appears. Each row shows the URL, the type (internal, external, image), the link text or image alt, and the verdict.

The tool follows all redirects to the final destination, so if a link redirects twice and ends up on a 404 page, it will still be flagged as broken.

The broken link checker also gives you a quick overview of any issues before you dive deeper.

---

## 4. Interpreting the Broken Link Checker Results
The table is the heart of the tool. It contains:

| Column | What it shows | Why it matters |
|--------|---------------|----------------|
| URL | The address that was checked | Identifies the problematic link |
| Type | Internal, External, or Image | Lets you focus on the area that matters |
| Link Text / Alt | The visible text or image description | Helps you understand context |
| Verdict | Working, Broken, or Robot Block | Shows whether the link is live |

The scanner labels server blocks (403, 429, LinkedIn’s 999) separately. These are usually false positives because a human visitor can access the page.

You can filter the list:
- Choose **External links** and **Broken** to get a quick list of out‑of‑domain links that need fixing.
- Or pick **Images** and **Broken** to find missing pictures.

After filtering, you can copy the list or download it as a CSV file for further analysis.

---

## 5. Common Issues and How to Fix Them
| Issue | Typical Cause | Fix |
|-------|---------------|-----|
| 404 error on an external link | The target site removed the page | Update the link or remove it |
| 403 or 429 error on an internal link | Robots.txt blocks the scanner | Verify the link manually; if it works for users, ignore |
| Missing image | The image file was deleted or moved | Upload the image again or update the URL |

Because the tool counts duplicate URLs only once, you’ll see how many times each address appears. If a broken link is used many times, prioritizing its fix can improve user experience across the site.

---

## 6. Advanced Tips
- **Use the CSV export** to share findings with a developer or content team. The file contains all columns, so the team can quickly see which links need attention.
- **Combine with other Denwix tools**: If you need to compare two versions of a page, try the Diff Checker. For pulling out all links first, use the Link Extractor.
- **Avoid JavaScript‑added links**: The scanner only reads what the server sends. If your page relies heavily on JavaScript to add links after load, they won’t appear in the results.

![Broken Link Checker guide section on Denwix with the "How the Broken Link Checker Works, Step by Step" heading highlighted](screenshots/page-guide.png)
*Figure 3: Help text further down the Broken Link Checker page.*

---

## 7. Frequently Asked Questions
### What does the tool do for me?
It scans one live page, checks every internal link, external link, and image, follows redirects, and labels each result accurately.

### Does the scanner require a login?
No. The tool is free and does not ask for any sign‑up.

### How many addresses can it check?
Up to 400 addresses per scan.

### Will it show false positives for robots.txt blocks?
It labels those separately, so you can ignore them if they’re not real errors.

### Can I download the results?
Yes, you can copy the list or download it as a CSV file.

---

## Conclusion
Finding and fixing dead links is a routine part of keeping a website healthy. Denwix’s free broken link checker makes it simple: paste a URL, run a scan, and review the results. With accurate verdicts, filtering options, and CSV export, you can quickly triage problems and improve user experience. Give it a try on your next page and see how many hidden errors you uncover.

You can try the [Broken Link Checker](https://denwix.com/broken-link-checker/) for free on Denwix.
