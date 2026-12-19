---
title: "Set Up a Canonical WWW Redirect on Apache or Nginx"
subtitle: "Stop redirect chains and split traffic by routing your domain through a clean, single-hop server rule."
description: "Learn how to configure a fast www redirect for Apache or Nginx. Consolidate your four web addresses into one single hop without redirect chains."
tags: ["web development", "apache", "nginx", "redirects", "server config"]
tool: "Redirect www To Non www"
tool_url: "https://denwix.com/www-redirect-generator/"
angle: "practical use cases for a specific profession (choose one: web developer, blogger, student, small business owner, SEO specialist, designer, teacher)"
focus_keyword: "www redirect"
yoast: "{'ok': True, 'focus_keyphrase': 'www redirect', 'density': 0.59, 'uses': 8, 'checks': {'keyphrase_in_title': True, 'keyphrase_in_meta': True, 'keyphrase_in_first_paragraph': True, 'keyphrase_in_2plus_subheadings': True, 'density_ok': True, 'meta_length_ok': True}, 'gaps': [], 'warnings': []}"
readability: "{'ok': True, 'ease': 69.2560186677411, 'band': 'Plain English', 'kind': 'ok', 'fk': 6.622042707493957, 'fog': 8.347730325006713, 'smog': 9.007467420416297, 'ari': 7.220343808756375, 'wps': 12.166666666666666, 'spw': 1.4802578565672844, 'words': 1241, 'sentences': 102, 'poly_pct': 8.70265914585012, 'long': []}"
generated_at: "2026-12-19T09:46:17+00:00"
words: "1411"
platform: "zyvop"
variant_of: "articles/www-redirect-generator/2026-12-16-how-to-redirect-www-to-non-www-a-quick-setup-checklist"
model: "gemini-3.8-flash"
links: "{'kept': [{'anchor': 'Redirect www To Non www', 'url': 'https://denwix.com/www-redirect-generator/'}, {'anchor': '.htaccess Redirect Generator', 'url': 'https://denwix.com/htaccess-redirect-generator/'}, {'anchor': 'Redirect www To Non www', 'url': 'https://denwix.com/www-redirect-generator/'}], 'removed': [{'anchor': '', 'url': 'http://example.com`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://example.com`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://www.example.com`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://www.example.com`.', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://www.example.com`', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://example.com`', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://example.com`', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://www.example.com`', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://www.example.com`', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://`,', 'reason': 'bare non-Denwix URL'}]}"
screenshots: ["{'file': 'tool-interface.png', 'alt': 'Redirect www To Non www tool interface on Denwix with main tool area and the input box highlighted'}", "{'file': 'tool-panel.png', 'alt': 'Redirect www To Non www working area on Denwix with the input box highlighted'}", "{'file': 'page-guide.png', 'alt': 'Redirect www To Non www guide section on Denwix with the \"How the www and Non-www Redirect Generator Works, Step...\"...'}", "{'file': 'full-page.png', 'alt': 'Redirect www To Non www on Denwix: full page view including the tool and its guide'}"]
---

# Set Up a Canonical WWW Redirect on Apache or Nginx

*Stop redirect chains and split traffic by routing your domain through a clean, single-hop server rule.*

Always save a dated backup of your server config before you deploy a www redirect on your site. When you change how your server routes web traffic, a tiny typo can knock your site offline. An untouched backup lets you restore access in seconds if a rule fails.

Every live website can respond on four distinct addresses. Visitors and search bots can request your site over plain HTTP or secure HTTPS. They might also type your domain name with or without www. When your server answers all four addresses without forwarding traffic, visitor numbers split. You also dilute your link strength and let search engines pick the main URL.

For a web developer, handling this routing cleanly is a core launch task. You can use the free [Redirect www To Non www](https://denwix.com/www-redirect-generator/) tool on Denwix. It creates an exact www redirect that solves this issue in one hop.

**Key takeaways**
- A site usually responds on four URLs, but only one host should serve content.
- Combining host and protocol updates into one step prevents slow redirect chains.
- Bare domains cannot take CNAME records under standard DNS rules, which affects CDN setups.
- Backing up configuration files first ensures you can recover quickly from server errors.

## Why Every Web Developer Needs a Clean www redirect

When a site goes live, it normally answers requests on four variations of the same URL. These are ` ` ` and ` To a visitor, all four addresses show the exact same pages. To web servers and search crawlers, however, these four URLs represent different endpoints.

![Redirect www To Non www tool interface on Denwix with main tool area and the input box highlighted](screenshots/tool-interface.png)
*Figure 1: First view of the Redirect www To Non www page on Denwix.*

Leaving all four endpoints open leads to sneaky technical bugs. Search engines scan the variations, find duplicate content, and pick their own winner. That choice might clash with the address you planned to use. At the same time, analytics tools split traffic counts across both hosts, which skews your reports.

Session handling also suffers when traffic splits across multiple hosts. Cookies set on one host name are not read on another host name. Furthermore, inbound links scatter across whichever URL someone happened to copy from their browser bar. You can stop this split by picking a single winning host. Then, apply a permanent www redirect to send the other three variations straight to it.

## Why One Hop Wins Over Two Redirect Hops

Developers often make the mistake of writing two separate redirect rules. The first rule forces all traffic onto HTTPS. The second rule handles the www host prefix. This setup seems simple, but it hurts speed for your users.

![Redirect www To Non www working area on Denwix with the input box highlighted](screenshots/tool-panel.png)
*Figure 2: Close-up of the Redirect www To Non www controls.*

When you use two steps in a row, a user visiting ` hits both rules. The browser makes one trip to change the protocol and gets a reply. Then it makes a second trip to fix the host name. This extra trip slows down page loads on weak mobile links. It also creates redirect chains that trigger audit warnings.

Clashing rules can also cause redirect loops and trigger an `ERR_TOO_MANY_REDIRECTS` error. A clean rule updates both the scheme and the host in one move. Whether a request arrives over plain HTTP or uses the wrong prefix, the server returns the final address in a single hop.

## Apex Domains, CDNs, and Picking Your Primary Host

Both the bare domain and the www host work well for daily browsing. Still, you need to decide which one wins. Once you make your choice, stick with it. Changing your main host down the road means updating email setups and adding more redirect layers.

One key technical detail affects this choice. Under classic DNS rules, a bare apex domain cannot hold a CNAME record. If your setup relies on a content delivery network, pointing a root domain to a CDN can be tricky. Many DNS hosts offer custom record types to get around this limit. If your host lacks that support, picking www as the winner is the safest path.

If your DNS host supports apex aliasing, either choice works fine. What matters most is picking one main address and using a direct www redirect to send all other variations straight to it.

## How to Generate a Single-Hop www redirect

Writing server lines by hand often leads to syntax errors. The tool on Denwix builds the exact www redirect directives you need from three quick choices.

1. **Type your domain**: Enter only your bare domain name, such as `example.com`. Do not include ` leading www prefixes, or trailing slashes.
2. **Pick the winner**: Select either the naked domain or the www host. The winner you choose will receive all forwarded traffic from that moment forward.
3. **Choose your server**: Pick either Apache or Nginx depending on what powers your web tier.
4. **Review the output**: The tool outputs the exact directive blocks ready for your configuration file, showing where each of the four URLs will land.

For additional Apache tasks, developers can also use the [.htaccess Redirect Generator](https://denwix.com/htaccess-redirect-generator/) to write ordinary page-level redirect rules.

## Apache vs Nginx: Server Configuration Rules

Apache and Nginx handle host routing in different ways. Apache relies on its distributed config file. In contrast, Nginx defines settings inside clear server blocks.

![Redirect www To Non www guide section on Denwix with the "How the www and Non-www Redirect Generator Works, Step..."...](screenshots/page-guide.png)
*Figure 3: Help text further down the Redirect www To Non www page.*

The table below outlines how both web servers process these rules based on the generator output.

| Web Server | Configuration Target | Output Structure | Architecture Note |
| :--- | :--- | :--- | :--- |
| **Apache** | `.htaccess` file | Single rewrite block using `mod_rewrite` directives | Processes rules on incoming directory requests |
| **Nginx** | Main configuration or vhost file | Two distinct `server` blocks | Supports single-tier architectures with one block in front of the other |

For Apache, the tool places specific `mod_rewrite` rules inside your `.htaccess` file. These rules check the incoming host and port at the same time. For Nginx, the tool outputs two separate server blocks. One block catches non-canonical traffic to send an instant redirect, while the main block serves your live site.

## What to Check Once Your Redirect Is Live

After you build your code, keep a dated copy of your current server setup. Paste the new lines in, save the file, and reload your web server. Next, test the live behavior with quick browser checks.

Test all four possible URL formats one by one:
- `
- `
- `
- `

Every extra address must lead straight to your chosen goal in a single hop. Open the network tab in your browser dev tools to ensure you see no extra hops. If you spot two redirects in a row, check your server rules to make sure an older rule does not run first. Finally, check that your site templates use the right internal links. This avoids needless internal redirects.

## Frequently Asked Questions

### Why can I not keep both www and non-www versions active?

If both hosts serve the same content, search engines must choose which one to index. That choice might not match what you want. Also, traffic counts split across both addresses, and browser cookies set on one host will not carry over to the other.

### What causes redirect chains during domain forwarding?

Redirect chains happen when servers run separate rules for protocol and host changes. One rule sends visitors from HTTP to HTTPS. The next rule switches the www prefix. A single unified rule handles both tasks at the same time to keep the trip to one hop.

### Does picking the naked domain cause issues with a CDN?

Standard DNS rules forbid CNAME records at the root apex domain. If you use a CDN, your DNS host must offer custom records that bypass this limit. If your host lacks that feature, choosing the www host is the standard fix.

### What input should I provide in the generator?

Enter only the plain domain name into the input box. Do not type any protocol prefix like ` do not add `www`, and do not include file paths or slashes.

## Conclusion

Leaving domain variations loose hurts site speed, splits inbound links, and causes caching and cookie issues. You can write these server rules by hand, but mistakes happen fast. A small typo in an `.htaccess` file or Nginx block can take your site down for all visitors.

Using the [Redirect www To Non www](https://denwix.com/www-redirect-generator/) tool helps web developers create a clean www redirect tailored to their environment. Back up your server file, build the directives, and make sure all four domain variations route into one stable host.
