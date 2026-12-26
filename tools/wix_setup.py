"""Look at (and later set up) the Denwix Wix blog. Runs in GitHub Actions; never prints the key or account id."""
import base64, json, os, re, sys
import requests

KEY = os.environ["WIX_API_KEY"].strip()
API = "https://www.wixapis.com"
BLOG = "14bcded7-0066-7c35-14d7-466cb3f09103"


def account_id() -> str:
    """The key is IST.<jwt>; its payload names the account it belongs to."""
    if os.environ.get("WIX_ACCOUNT_ID", "").strip():
        return os.environ["WIX_ACCOUNT_ID"].strip()
    for part in KEY.split("."):
        try:
            d = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        except ValueError:
            continue
        if isinstance(d.get("data"), str):
            d = json.loads(d["data"])
        tenant = d.get("tenant") or {}
        if tenant.get("type") == "account":
            return tenant["id"]
        print("key part has fields:", sorted(d), "tenant:", sorted(tenant))
    return ""


ACC = account_id()
if ACC:
    print(f"::add-mask::{ACC}")


def call(method, path, body=None, site="", quiet=False):
    h = {"Authorization": KEY, "Content-Type": "application/json"}
    h.update({"wix-site-id": site} if site else {"wix-account-id": ACC})
    r = requests.request(method, API + path, headers=h, json=body, timeout=60)
    try:
        d = r.json()
    except ValueError:
        d = {}
    if not r.ok and not quiet:
        print(f"  {method} {path}: HTTP {r.status_code} {re.sub(r'[\s]+', ' ', r.text)[:260]}")
    return r.status_code, d


def sites():
    code, d = call("POST", "/site-list/v2/sites/query",
                   {"query": {"filter": {"namespace": {"$in": ["WIX", "HEADLESS"]}}, "cursorPaging": {"limit": 100}}})
    return code, d.get("sites", [])


def look():
    print("account id found in key:", bool(ACC))
    code, found = sites()
    print("sites query:", code, "count:", len(found))
    for s in found:
        print("-", {k: s.get(k) for k in ("displayName", "name", "namespace", "published", "premium", "viewUrl", "editorType", "createdDate")})
        sid = s["id"]
        for name, m, p, b in [("blog settings", "GET", "/blog/v3/settings", None),
                              ("posts", "POST", "/blog/v3/posts/query", {"query": {"paging": {"limit": 5}}}),
                              ("drafts", "POST", "/blog/v3/draft-posts/query", {"query": {"paging": {"limit": 5}}}),
                              ("categories", "POST", "/blog/v3/categories/query", {"query": {}}),
                              ("members", "POST", "/members/v1/members/query", {"query": {"paging": {"limit": 5}}}),
                              ("site properties", "GET", "/site-properties/v4/properties", None),
                              ("convert", "POST", "/ricos/v1/ricos-document/convert/to-ricos", {"markdown": "Hi **there**"})]:
            c, d = call(m, p, b, site=sid)
            n = next((len(v) for v in d.values() if isinstance(v, list)), "") if isinstance(d, dict) else ""
            print(f"   {name}: {c} {n}")


def drop(site_id, base):
    sys.path.insert(0, ".")
    from src.wix_site import build, pack
    r = requests.post(f"{API}/headless-business-setup/v1/headless-business/{site_id}/drop", timeout=240,
                      headers={"Authorization": KEY, "wix-account-id": ACC},
                      files={"files": ("site.zip", pack(build(base)), "application/zip")})
    print("upload:", r.status_code, "" if r.ok else re.sub(r"\s+", " ", r.text)[:400])
    return (r.json() if r.ok else {}).get("siteUrl", "")


def create():
    """Once: make the site, upload the empty blog, print the id and address for data/wix/site.json."""
    code, found = sites()
    if code != 200 or found:
        print("stopped: sites query", code, "existing sites:", [(s["id"], s.get("displayName"), s.get("viewUrl")) for s in found])
        return
    code, d = call("POST", "/headless-business-setup/v1/headless-business/provision",
                   {"origin": "agent", "agent": "claude-code/cli/opus-5.6", "newMetasite": {"namingStrategy": {"metaSiteName": "Denwix Guides"}},
                    "synchronousSteps": ["SET_METASITE_NAME", "CONFIGURE_HEADLESS_APP"]})
    sid = d.get("metaSiteId")
    print("provision:", code, "SITE_ID", sid)
    if sid:
        url = drop(sid, "https://example.wix-site-host.com/")
        print("SITE_URL", url)
        if url:
            drop(sid, url)


def deploy():
    """Upload the site again, e.g. after a design change."""
    site = json.load(open("data/wix/site.json", encoding="utf-8"))
    print("SITE_URL", drop(site["id"], site["url"]))


if __name__ == "__main__":
    {"look": look, "create": create, "deploy": deploy}[sys.argv[1] if len(sys.argv) > 1 else "look"]()
