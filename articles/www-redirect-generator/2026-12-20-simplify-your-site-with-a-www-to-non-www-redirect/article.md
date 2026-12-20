---
title: "Simplify Your Site with a www to non-www Redirect"
subtitle: "How a free tool turns a simple domain choice into a single‑hop, HTTPS‑only URL for Apache and Nginx"
description: "Use a free generator to create a www to non‑www redirect with HTTPS in one hop for Apache or Nginx. No uploads, no loops, just clean rules."
tags: ["web hosting", "redirects", "Apache", "Nginx", "SEO"]
tool: "Redirect www To Non www"
tool_url: "https://denwix.com/www-redirect-generator/"
angle: "explain the underlying concept, then show how the tool applies it"
focus_keyword: "www to non-www redirect"
yoast: "{'ok': True, 'focus_keyphrase': 'www to non-www redirect', 'density': 0.73, 'uses': 6, 'checks': {'keyphrase_in_title': True, 'keyphrase_in_meta': True, 'keyphrase_in_first_paragraph': True, 'keyphrase_in_2plus_subheadings': True, 'density_ok': True, 'meta_length_ok': True}, 'gaps': [], 'warnings': []}"
readability: "{'ok': True, 'ease': 58.83580550310225, 'band': 'Fairly hard', 'kind': 'warn', 'fk': 8.097284596708931, 'fog': 11.073925006743998, 'smog': 10.98471626539197, 'ari': 8.205343943889936, 'wps': 12.254545454545454, 'spw': 1.6023738872403561, 'words': 674, 'sentences': 55, 'poly_pct': 15.43026706231454, 'long': []}"
generated_at: "2026-12-20T18:30:59+00:00"
words: "927"
platform: "telegraph"
variant_of: "articles/www-redirect-generator/2026-12-16-how-to-redirect-www-to-non-www-a-quick-setup-checklist"
model: "groq:openai/gpt-oss-20b"
links: "{'kept': [{'anchor': 'Redirect www To Non www', 'url': 'https://denwix.com/www-redirect-generator/', 'inserted': True}], 'removed': [{'anchor': '', 'url': 'http://www.example.com`', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://example.com`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://%1/$1', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://www.example.com/page`', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://example.com/page`.', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://www.example.com$request_uri;', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://www.example.com$request_uri;', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://www`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'http://naked`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://www`,', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://naked`.', 'reason': 'bare non-Denwix URL'}, {'anchor': '', 'url': 'https://`.', 'reason': 'bare non-Denwix URL'}]}"
screenshots: ["{'file': 'tool-interface.png', 'alt': 'Redirect www To Non www tool interface on Denwix with main tool area and the input box highlighted'}", "{'file': 'tool-panel.png', 'alt': 'Redirect www To Non www working area on Denwix with the input box highlighted'}", "{'file': 'page-guide.png', 'alt': 'Redirect www To Non www guide section on Denwix with the \"How the www and Non-www Redirect Generator Works, Step...\"...'}", "{'file': 'full-page.png', 'alt': 'Redirect www To Non www on Denwix: full page view including the tool and its guide'}"]
---

# Simplify Your Site with a www to non-www Redirect

*How a free tool turns a simple domain choice into a single‑hop, HTTPS‑only URL for Apache and Nginx*

The **www to non‑www redirect** is a quick way to keep all visitors on a single address, which improves SEO and keeps analytics tidy.

**Key takeaways**
- Choose one host name (www or naked) and redirect all traffic to it.
- A single‑hop redirect saves bandwidth, speeds page loads, and avoids redirect chains.
- The free Denwix generator creates Apache or Nginx rules that handle both host and scheme in one step.

## The www to non‑www redirect concept
When a browser requests ` or ` the web server receives the same content but under different URLs. Search engines see each URL as a separate page and may index both, leading to duplicate content. Analytics tools count visits separately, so your traffic data is split. The canonical host rule states that one URL is the preferred version; all other requests should redirect to it with a 301 status.

## Why a single hop matters for a www to non‑www redirect
If you use two separate redirects—first to HTTPS, then to the chosen host—you force the browser to make two round‑trips. On slow connections or mobile networks this adds noticeable delay. In addition, search tools flag redirect chains as a performance issue. By combining the scheme and host change into one rule, the browser reaches the final page in a single network call.

## How the tool works, step by step
1. **Open the generator** at [[Redirect www To Non www]](https://denwix.com/www-redirect-generator/). The interface is a clean form with a single text field and two radio buttons.
2. **Type your domain** in the field, e.g. `example.com`. Do not add ` ` `www.` or any path.
3. **Pick the winner**: choose either the naked domain or the www host. This decision determines which address will stay and which will redirect.
4. **Select your server**: choose Apache or Nginx. The generator will then produce the appropriate configuration block.
5. **Copy the code** and paste it into your server’s configuration file (`.htaccess` for Apache or the relevant `server` block for Nginx).
6. **Back up**, reload the server, and test all four URL combinations to confirm a single‑hop redirect.

![Redirect www To Non www tool interface on Denwix with main tool area and the input box highlighted](screenshots/tool-interface.png)
*Figure 1: Opening screen of the Denwix Redirect www To Non www.*

## Example: Redirecting www to non‑www with Apache
Suppose you decide that `example.com` is the canonical host. The generator will output:

```
RewriteEngine On
RewriteCond %{HTTPS} off [OR]
RewriteCond %{HTTP_HOST} ^www\.(.*)$ [NC]
RewriteRule ^(.*)$  [L,R=301]
```

Place this block in `public_html/.htaccess`. A request to ` will be redirected once to `

## Example: Redirecting non‑www to www with Nginx
If you prefer the www version, the generated Nginx configuration looks like:

```
server {
    listen 80;
    server_name example.com;
    return 301 
}

server {
    listen 443 ssl;
    server_name example.com;
    return 301 
}
```

This creates two server blocks that both redirect to the www host in a single hop.

![Redirect www To Non www working area on Denwix with the input box highlighted](screenshots/tool-panel.png)
*Figure 2: The Redirect www To Non www panel up close.*

## What sets this redirect generator apart
| Feature | What it does | Why it matters |
|---------|--------------|----------------|
| **No uploads** | You never have to send files to a server | Keeps your data local and secure |
| **Single hop** | Combines HTTPS and host redirect in one rule | Faster page loads and better SEO |
| **Backup reminder** | Prompt to save a dated copy before editing | Prevents site outages from misconfiguration |
| **Cross‑check tool** | Check how many hops you currently have | Detects redirect chains early |
| **Guides** | Short video tutorials for common problems | Helps troubleshoot loops and other issues |

## Where the rules go
- **Apache**: Add the generated block to `.htaccess` in your site’s root folder. The file should already contain other rewrite rules, so place the new block near the top to ensure it runs first.
- **Nginx**: Insert the server blocks into your main configuration file, typically `/etc/nginx/nginx.conf` or a site‑specific file under `/etc/nginx/sites-available/`. After editing, run `nginx -t` to test the syntax, then reload with `systemctl reload nginx`.

## What to check once you have pasted
1. **Test all four URLs**: ` ` ` `
2. **Verify a single hop**. Use a tool such as `curl -I` or an online redirect checker. Ensure the response status is 301 and that the Location header points directly to the chosen host.
3. **Confirm HTTPS**: The final URL should start with `
4. **Check analytics**: After a few days, all traffic should funnel to the canonical URL.

![Redirect www To Non www guide section on Denwix with the "How the www and Non-www Redirect Generator Works, Step..."...](screenshots/page-guide.png)
*Figure 3: The how-to part of the Redirect www To Non www page.*

## Frequently Asked Questions
### Why does my site show a redirect loop after adding the rule?
A loop occurs if the rule redirects the canonical host back to itself. Make sure the *winner* you selected matches the server block you edited. For example, if you choose `example.com` but the rule redirects to `www.example.com`, the browser will keep jumping.

### Can I use this tool if my domain is on a CDN?
Some CDNs do not allow CNAME records at the apex. If your DNS provider blocks `www`, select the naked domain as the winner. The tool will still force HTTPS in the same hop.

### Does the tool affect email delivery?
Redirect rules only handle web traffic. Email uses MX records, so there is no impact. However, if you use a web‑based mail interface that relies on the domain, ensure the canonical host matches the email address.

## Final Thoughts
Choosing a single host name and enforcing HTTPS in one step is a small change. It pays big dividends for site performance, SEO, and user experience. The free Denwix generator removes the guesswork by producing ready‑to‑paste configuration snippets for Apache and Nginx. Follow the steps, test thoroughly, and enjoy a clean, single‑hop redirect for all your visitors.

You can try the [Redirect www To Non www](https://denwix.com/www-redirect-generator/) for free on Denwix.
