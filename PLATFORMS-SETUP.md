# Cross-posting setup

Every article that goes live on dev.to is also posted to each platform below that has its secrets.
Nothing else needs changing: add the secrets and the next run (or a catch-up run) posts the last 7 days of
articles there. Each copy starts with "Originally published on dev.to" and ends with the Denwix tool link.

Add every secret here: https://github.com/mediawizards/denwix-content-automation/settings/secrets/actions/new
(Name = the bold name below, Secret = the value.)

| Platform | Status | Secrets |
|---|---|---|
| Telegraph | **Live, automatic** (no sign-up) | none |
| Mastodon | needs 2 secrets | `MASTODON_INSTANCE`, `MASTODON_TOKEN` |
| Bluesky | needs 2 secrets | `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` |
| Tumblr | needs 5 secrets | `TUMBLR_CONSUMER_KEY`, `TUMBLR_CONSUMER_SECRET`, `TUMBLR_TOKEN`, `TUMBLR_TOKEN_SECRET`, `TUMBLR_BLOG` |
| Blogger | needs 4 secrets | `BLOGGER_CLIENT_ID`, `BLOGGER_CLIENT_SECRET`, `BLOGGER_REFRESH_TOKEN`, `BLOGGER_BLOG_ID` |
| WordPress.com | needs 2 secrets | `WPCOM_TOKEN`, `WPCOM_SITE` |
| Write.as | needs 1-2 secrets | `WRITEAS_TOKEN`, optional `WRITEAS_COLLECTION` |
| Mataroa | needs 1 secret, one article every 3 days | `MATAROA_API_KEY` |
| Ghost | needs your own Ghost site | `GHOST_ADMIN_URL`, `GHOST_ADMIN_KEY` |

## Mastodon (5 minutes)
1. Sign in to your instance (for example https://mastodon.social).
2. Preferences → Development → **New application**. Name: `Denwix`. Scopes: tick only `write:statuses`. Save.
3. Open the app and copy **Your access token**.
4. Secrets: `MASTODON_INSTANCE` = `mastodon.social` (your instance), `MASTODON_TOKEN` = the token.

## Bluesky (2 minutes)
1. bsky.app → Settings → Privacy and security → **App passwords** → Add app password, name `Denwix`.
2. Secrets: `BLUESKY_HANDLE` = `yourname.bsky.social`, `BLUESKY_APP_PASSWORD` = the app password
   (an app password, never your real password).

## Tumblr (10 minutes)
1. Register an app: https://www.tumblr.com/oauth/apps → Register application.
   Website / Default callback URL: `https://mediawizards.github.io/denwix-content-automation/`.
2. Copy **OAuth Consumer Key** (secret `TUMBLR_API_KEY` or `TUMBLR_CONSUMER_KEY`) and **Secret Key** (`TUMBLR_CONSUMER_SECRET`).
3. Open https://api.tumblr.com/console/calls/user/info , paste the two keys, click Authenticate, Allow.
4. Click **Show keys** and copy **Token** and **Token Secret**.
5. Secrets: `TUMBLR_API_KEY`, `TUMBLR_CONSUMER_SECRET`, `TUMBLR_TOKEN`, `TUMBLR_TOKEN_SECRET`,
   `TUMBLR_BLOG` = `yourblog.tumblr.com`.

## Blogger (15 minutes, one time)
1. Create a blog at https://www.blogger.com if you do not have one. Its ID is the number after `blogID=` in the
   dashboard address. Secret `BLOGGER_BLOG_ID`.
2. https://console.cloud.google.com → new project `denwix-blogger` → APIs & Services → Library → enable
   **Blogger API v3**.
3. OAuth consent screen → External → fill app name + your email → add yourself as a test user →
   then **Publish app** (In production). In "Testing" mode Google expires the token after 7 days.
4. Credentials → Create credentials → OAuth client ID → **Web application** →
   Authorised redirect URI: `https://developers.google.com/oauthplayground`. Copy Client ID and Client secret
   (secrets `BLOGGER_CLIENT_ID`, `BLOGGER_CLIENT_SECRET`).
5. https://developers.google.com/oauthplayground → gear icon → tick **Use your own OAuth credentials** → paste
   both. In the scope box type `https://www.googleapis.com/auth/blogger` → Authorize APIs → allow →
   **Exchange authorization code for tokens** → copy the **Refresh token** (secret `BLOGGER_REFRESH_TOKEN`).

## WordPress.com (10 minutes)
1. https://developer.wordpress.com/apps → Create New Application. Redirect URL:
   `https://mediawizards.github.io/denwix-content-automation/`. Type: Web. Copy Client ID and Client Secret.
2. Open (replace the two values):
   `https://public-api.wordpress.com/oauth2/authorize?client_id=CLIENT_ID&redirect_uri=https://mediawizards.github.io/denwix-content-automation/&response_type=code&blog=YOURSITE.wordpress.com`
   Approve. The browser lands on the blog with `?code=...` in the address; copy that code.
3. In PowerShell (your values in place of the capitals; the code works once, within a few minutes):
   ```powershell
   (Invoke-RestMethod -Method Post https://public-api.wordpress.com/oauth2/token -Body @{client_id='CLIENT_ID';client_secret='CLIENT_SECRET';redirect_uri='https://mediawizards.github.io/denwix-content-automation/';code='CODE';grant_type='authorization_code'}).access_token
   ```
4. Secrets: `WPCOM_TOKEN` = the printed token, `WPCOM_SITE` = `yoursite.wordpress.com`.

## Write.as (3 minutes)
1. Create an account and blog at https://write.as.
2. In PowerShell, type your own username and password (they go only to write.as):
   ```powershell
   (Invoke-RestMethod -Method Post https://write.as/api/auth/login -ContentType 'application/json' -Body (@{alias=(Read-Host 'username');pass=(Read-Host 'password')} | ConvertTo-Json)).data.access_token
   ```
3. Secrets: `WRITEAS_TOKEN` = the printed token, `WRITEAS_COLLECTION` = your blog name (optional).

## Ghost (only if you run a Ghost site)
Ghost Admin → Settings → Integrations → **Add custom integration** `Denwix`. Copy **Admin API key** and
**API URL**. Secrets: `GHOST_ADMIN_KEY`, `GHOST_ADMIN_URL`. Ghost copies use the dev.to post as canonical URL.

## Misskey (5 minutes)
1. Sign up at https://misskey.io, then Settings -> API -> Generate access token.
2. Permissions: view account info, edit account info, compose or delete notes. Secret: `MISSKEY_TOKEN`.
`misskey.yml` then shares 3 published articles a day (`publishing.misskey`).

## Archive.org (3 minutes)
1. Log in and open https://archive.org/account/s3.php, then copy the two keys.
2. Secrets: `IA_ACCESS_KEY` = access key, `IA_SECRET_KEY` = secret key.
`archive-org.yml` then uploads one tutorial video every 3 days (`publishing.archive_org.every_days`).

## Turning one off
Add its name to `publishing.syndication.disabled` in `config/settings.json`, e.g. `["tumblr"]`, or delete its secrets.
