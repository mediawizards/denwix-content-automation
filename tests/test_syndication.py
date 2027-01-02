import base64
import hashlib
import hmac
import json

from src import syndication as sy


class FakeResponse:
    def __init__(self, status=200, json_data=None, text=""):
        self.status_code, self._json, self.text = status, json_data, text
        self.ok = status < 400

    def json(self):
        return self._json


class Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return self.responses.pop(0)

    def put(self, url, **kw):
        self.calls.append((url, kw))
        return self.responses.pop(0)

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.responses.pop(0)


META = {"title": "How to Convert Images", "description": "A short guide.", "tags": ["webp", "Images!"],
        "tool": "Image Converter", "tool_url": "https://denwix.com/image-converter/"}
BODY = "Intro.\n\n**Key takeaways**\n- one\n- two\n\nSteps:\n\n1. **A:** first\n2. **B:** second\n\n## Steps\n\n![Tool](https://raw.example/x.png)\n*Figure 1: Tool.*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"


def post():
    return sy.build_post(META, BODY, "https://blog.example/denwix/x", "https://raw.example", "AI note.",
                         "https://raw.example/cover.png")


def test_build_post_attribution_and_cta():
    p = post()
    assert "Originally published" not in p["markdown"]
    assert "Image Converter on Denwix" in p["markdown"] and "AI note." in p["markdown"]
    assert "<table" in p["html"] and p["tags"] == ["webp", "images"] and p["canonical"] == "https://blog.example/denwix/x"
    assert sy.build_post(META, BODY, "", "", None)["canonical"] == ""


def test_telegraph_nodes_only_allowed_tags():
    nodes = sy.telegraph_nodes(post()["html"])

    def walk(ns):
        for n in ns:
            if isinstance(n, dict):
                assert n["tag"] in sy.TELEGRAPH_TAGS
                walk(n.get("children", []))
    walk(nodes)
    flat = json.dumps(nodes)
    assert '"h3"' in flat and '"figure"' in flat and '"1"' in flat and "B: 2" in flat


def test_platforms_enable_only_with_secrets(settings, monkeypatch):
    for n in sy.SECRET_NAMES:
        monkeypatch.delenv(n, raising=False)
    assert [p.name for p in sy.enabled_platforms(settings)] == ["telegraph"]  # needs no secret
    monkeypatch.setenv("BSKY_API_KEY", "t")
    assert [p.name for p in sy.enabled_platforms(settings)] == ["telegraph", "leaflet", "bluesky"]  # both use the Bluesky login


def test_telegraph_opens_account_without_secret(monkeypatch):
    monkeypatch.delenv("TELEGRAPH_TOKEN", raising=False)
    sy.Telegraph._run_token = ""
    s = Session([FakeResponse(200, json_data={"ok": True, "result": {"access_token": "new"}}),
                 FakeResponse(200, json_data={"ok": True, "result": {"url": "https://telegra.ph/y", "path": "y"}})])
    res = sy.Telegraph(s).publish(post())
    assert res.success and "createAccount" in s.calls[0][0] and s.calls[1][1]["data"]["access_token"] == "new"
    sy.Telegraph._run_token = ""


def test_telegraph_publish_and_syndicate_once(monkeypatch):
    monkeypatch.setenv("TELEGRAPH_TOKEN", "t")
    s = Session([FakeResponse(200, json_data={"ok": True, "result": {"url": "https://telegra.ph/x", "path": "x"}})])
    entry = {}
    sy.syndicate(entry, post(), [sy.Telegraph(s)])
    sy.syndicate(entry, post(), [sy.Telegraph(s)])  # already published: no second call
    assert entry["syndication"]["telegraph"]["url"] == "https://telegra.ph/x" and len(s.calls) == 1


def test_failures_retry_then_stop(monkeypatch):
    monkeypatch.setenv("TELEGRAPH_TOKEN", "t")
    s = Session([FakeResponse(200, json_data={"ok": False, "error": "FLOOD_WAIT"})] * 5)
    entry = {}
    for _ in range(5):
        sy.syndicate(entry, post(), [sy.Telegraph(s)])
    assert entry["syndication"]["telegraph"]["tries"] == 3 and len(s.calls) == 3


def test_ghost_token_is_valid_hs256():
    key = "abc123:" + "00ff" * 16
    tok = sy.ghost_token(key, now=1000)
    head, payload, sig = tok.split(".")
    pad = lambda x: x + "=" * (-len(x) % 4)  # noqa: E731
    assert json.loads(base64.urlsafe_b64decode(pad(head)))["kid"] == "abc123"
    assert json.loads(base64.urlsafe_b64decode(pad(payload)))["aud"] == "/admin/"
    good = hmac.new(bytes.fromhex("00ff" * 16), f"{head}.{payload}".encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(pad(sig)) == good


def test_social_post_is_designed_and_fits():
    p = post()
    assert p["takeaways"] == ["one", "two"]
    text = sy.social_text(p, 490)
    assert text.startswith("📘 How to Convert Images") and "✅ one" in text and "📖 Full guide: https://blog.example/denwix/x" in text
    assert "🛠️ Free tool: https://denwix.com/image-converter/" in text and "#Webp" in text
    p["description"] = "word " * 200
    p["takeaways"] = ["long point " * 30] * 3
    for limit in (290, 490):
        t = sy.social_text(p, limit, hashtags=limit > 300)
        assert len(t) <= limit and p["link"] in t


def test_old_plain_posts_are_restyled_once(monkeypatch):
    class M(sy.Platform):
        name, full_article = "mastodon", False

        def __init__(self):
            self.updated, self.published = [], []

        def publish(self, post):
            self.published.append(post)

        def update(self, pid, post):
            self.updated.append(pid)
            return sy.PublishResult(True, "published", url="u", post_id=pid)
    m = M()
    entry = {"syndication": {"mastodon": {"status": "published", "id": "42", "tries": 1}}}
    sy.syndicate(entry, post(), [m])
    sy.syndicate(entry, post(), [m])
    assert m.updated == ["42"] and m.published == [] and entry["syndication"]["mastodon"]["style"] == sy.POST_STYLE


def test_lists_and_figures_render_cleanly():
    html = post()["html"]
    assert "<li>one</li>" in html and "<ol>" in html
    nodes = sy.telegraph_nodes(html)
    flat = json.dumps(nodes)
    assert '"figcaption"' in flat and "Figure 1: Tool." in flat
    for n in nodes:
        if isinstance(n, dict) and n["tag"] in ("ol", "ul"):
            assert all(isinstance(c, dict) and c["tag"] == "li" for c in n["children"])


def test_bluesky_uses_bsky_api_key(monkeypatch):
    for n in ("BLUESKY_APP_PASSWORD", "BLUESKY_HANDLE", "BSKY_HANDLE"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("BSKY_API_KEY", "x")
    b = sy.Bluesky()
    assert b.available() and b.handle() == "denwix.bsky.social"


def test_bluesky_record_compact_links(monkeypatch):
    b = sy.Bluesky()
    monkeypatch.setattr(sy, "fetch_image", lambda s, u: None)
    rec = b._record(post(), {})
    text = rec["text"]
    assert "https://" not in text and len(text) <= 300 and "✅" in text
    raw = text.encode("utf-8")
    uris = [f["features"][0]["uri"] for f in rec["facets"]]
    assert "https://blog.example/denwix/x" in uris and "https://denwix.com/image-converter/" in uris
    for f in rec["facets"]:
        assert raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode().startswith(("blog.example", "denwix.com"))


def test_html_images_fit_the_column():
    html = sy.to_html("Text.\n\n![Alt text](https://x/a.png)\n*Figure 1: The tool.*\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
    assert "<figure" in html and "max-width:100%" in html and "<figcaption" in html and "Figure 1: The tool." in html
    assert "<p></p>" not in html and "border-collapse" in html
    nodes = json.dumps(sy.telegraph_nodes(html))
    assert '"figcaption"' in nodes and nodes.count('"figure"') == 1


def test_paragraph_publish_with_canonical_and_url(monkeypatch):
    monkeypatch.setenv("PARAGRAPH_API_KEY", "k")
    sy.Paragraph._pub_slug = ""
    s = Session([FakeResponse(200, json_data={"id": "p1", "status": "published"}),
                 FakeResponse(200, json_data={"slug": "denwix"})])
    res = sy.Paragraph(s).publish(post())
    body = s.calls[0][1]["json"]
    assert res.success and res.post_id == "p1" and s.calls[0][1]["headers"]["Authorization"] == "Bearer k"
    assert body["canonicalUrl"] == "https://blog.example/denwix/x" and body["sendNewsletter"] is False
    assert res.url == f"https://paragraph.com/@denwix/{body['slug']}"
    assert sy.Paragraph(Session([FakeResponse(404, text="no")])).publish(post()).success is False
    sy.Paragraph._pub_slug = ""


def test_hashnode_finds_publication_and_publishes(monkeypatch):
    monkeypatch.setenv("HASHNODE_API_KEY", "k")
    monkeypatch.delenv("HASHNODE_PUBLICATION_ID", raising=False)
    sy.Hashnode._pub_id = ""
    s = Session([FakeResponse(200, json_data={"data": {"me": {"publications": {"edges": [{"node": {"id": "pub1"}}]}}}}),
                 FakeResponse(200, json_data={"data": {"publishPost": {"post": {"id": "h1", "url": "https://x.hashnode.dev/a"}}}})])
    res = sy.Hashnode(s).publish(post())
    inp = s.calls[1][1]["json"]["variables"]["input"]
    assert res.success and res.url == "https://x.hashnode.dev/a" and inp["publicationId"] == "pub1"
    assert s.calls[1][1]["headers"]["Authorization"] == "k" and inp["originalArticleURL"] == "https://blog.example/denwix/x"
    bad = sy.Hashnode(Session([FakeResponse(200, json_data={"errors": [{"message": "bad tag"}]})])).publish(post())
    assert not bad.success and "bad tag" in bad.reason
    sy.Hashnode._pub_id = ""


def test_netlify_creates_site_and_deploys_zip(monkeypatch, tmp_path):
    import io
    import zipfile
    monkeypatch.setenv("NETLIFY_TOKEN", "k")
    monkeypatch.delenv("NETLIFY_SITE_ID", raising=False)
    monkeypatch.setattr(sy.Netlify, "store", staticmethod(lambda: (tmp_path / "posts").mkdir(exist_ok=True) or tmp_path))
    s = Session([FakeResponse(200, json_data={"id": "s1", "ssl_url": "https://denwix-tools-blog.netlify.app"}),
                 FakeResponse(200, json_data={"id": "d1"})])
    n = sy.Netlify(s)
    res = n.publish(post())
    assert res.success and res.url == "https://denwix-tools-blog.netlify.app/how-to-convert-images/"
    assert len(s.calls) == 1          # publish only saves; the run's single deploy happens in flush()
    n.flush()
    assert not (tmp_path / "pending").exists() and len(n.deploy_log()) == 1
    names = zipfile.ZipFile(io.BytesIO(s.calls[1][1]["data"])).namelist()
    assert "index.html" in names and "how-to-convert-images/index.html" in names and "sitemap.xml" in names
    assert s.calls[1][1]["headers"]["Content-Type"] == "application/zip"


def test_netlify_deploys_rationed_by_credits(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    monkeypatch.setattr(sy.Netlify, "store", staticmethod(lambda: tmp_path))
    n = sy.Netlify(Session([]))
    day = lambda d: datetime(2026, 12, d, 12, tzinfo=timezone.utc)
    assert n.can_deploy(day(13))
    (tmp_path / "deploys.json").write_text(json.dumps([day(13).isoformat()] * 2), encoding="utf-8")
    assert not n.can_deploy(day(14))      # 2 used on day 2: pace allows 2
    assert n.can_deploy(day(25))          # later in the cycle there is room again
    assert n.can_deploy(datetime(2027, 1, 13, tzinfo=timezone.utc))  # new cycle


def test_zyvop_publish_and_update(monkeypatch):
    monkeypatch.setenv("ZYVOP_TOKEN", "zv_k")
    ok = {"success": True, "action": "created", "data": {"id": "z1", "slug": "a", "status": "DRAFT", "url": "https://zyvop.com/u/a"}}
    s = Session([FakeResponse(200, json_data=ok), FakeResponse(200, json_data=ok)])
    p = sy.ZyVOP(s)
    p.status = "DRAFT"
    res = p.publish(post())
    url, kw = s.calls[0]
    content = kw["json"]["content"]
    assert res.success and res.post_id == "z1" and res.url == "https://zyvop.com/u/a"
    assert url == sy.ZYVOP_API and kw["headers"]["Authorization"] == "Bearer zv_k"
    assert content.startswith("---\ntitle: ") and "ai_disclosure: ai_generated" in content
    assert "canonical_url: \"https://blog.example/denwix/x\"" in content and "ai_review_confirmed" not in content
    p.status = "PUBLISHED"
    p.update("z1", post())
    c2 = s.calls[1][1]["json"]["content"]
    assert 'id: "z1"' in c2 and "ai_review_confirmed: true" in c2 and "status: PUBLISHED" in c2
    assert not sy.ZyVOP(Session([FakeResponse(401, text="bad token")])).publish(post()).success


def test_zyvop_three_public_posts_a_day(monkeypatch, tmp_path):
    monkeypatch.setenv("ZYVOP_TOKEN", "zv_k")
    monkeypatch.setattr(sy.ZyVOP, "log_path", staticmethod(lambda: tmp_path / "z.json"))
    ok = {"success": True, "data": {"id": "z1", "url": "https://zyvop.com/u/a"}}
    p = sy.ZyVOP(Session([FakeResponse(200, json_data=ok)] * 3))
    p.per_day = 3; p.status = "PUBLISHED"
    for _ in range(3):
        assert p.can_post_today() and p.publish(post()).success
    assert not p.can_post_today()


def test_platform_never_given_up_for_good():
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    rec = {"tries": 3, "at": (now - timedelta(hours=5)).isoformat()}
    assert sy.gave_up(rec)                       # resting after 3 failures
    rec = {"tries": 3, "at": (now - timedelta(hours=49)).isoformat()}
    assert not sy.gave_up(rec) and rec["tries"] == 0   # tried again after 2 days


def test_mataroa_publish_update_and_spacing(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone
    from src import syndication as sy

    class Resp:
        ok, status_code, text = True, 200, ""

        def json(self):
            return {"ok": True, "slug": "a-title", "url": "https://denwix.mataroa.blog/blog/a-title/"}

    class Session:
        calls = []

        def post(self, url, **kw):
            self.calls.append(("POST", url, kw))
            return Resp()

        def patch(self, url, **kw):
            self.calls.append(("PATCH", url, kw))
            return Resp()

    log = tmp_path / "mataroa-published.json"
    monkeypatch.setenv("MATAROA_API_KEY", "k")
    monkeypatch.setattr(sy.Mataroa, "log_path", staticmethod(lambda: log))
    m = sy.Mataroa(Session())
    post = {"title": "A title", "description": "d", "tags": [], "markdown": "Text", "cover_url": "https://x.test/c.png"}
    assert m.available() and m.can_post_today()
    res = m.publish(post)
    assert res.success and res.post_id == "a-title" and res.url.endswith("/a-title/")
    _, url, kw = Session.calls[0]
    assert url == "https://mataroa.blog/api/posts/" and kw["headers"]["Authorization"] == "Bearer k"
    assert kw["json"]["body"].startswith("![A title](https://x.test/c.png)") and len(kw["json"]["published_at"]) == 10
    assert not m.can_post_today()
    log.write_text(json.dumps([(datetime.now(timezone.utc) - timedelta(days=3)).isoformat()]), encoding="utf-8")
    assert m.can_post_today()
    assert m.update("a-title", post).success and Session.calls[1][:2] == ("PATCH", "https://mataroa.blog/api/posts/a-title/")


def test_articleshubb_posts_like_the_site_form(monkeypatch):
    js = ('x={firebaseConfig:{apiKey:"k1",authDomain:"a",projectId:"p1"},appwrite:{appwriteProjectId:"ap"}}')

    class Resp:
        def __init__(self, data=None, text="", ok=True):
            self.data, self.text, self.ok, self.status_code = data, text, ok, 200 if ok else 400

        def json(self):
            return self.data

        def raise_for_status(self):
            assert self.ok

    class Session:
        def __init__(self, password="pw"):
            self.password, self.saved = password, []

        def get(self, url, **kw):
            return Resp(text=js if url.endswith("main-AB12.js") else '<script src="main-AB12.js">')

        def post(self, url, **kw):
            if "signInWithPassword" in url:
                good = kw["json"]["password"] == self.password and kw["params"]["key"] == "k1"
                return Resp({"localId": "u1", "idToken": "t1"} if good else {"error": {"message": "INVALID_LOGIN_CREDENTIALS"}}, ok=good)
            if url.endswith(":runQuery"):
                slug = kw["json"]["structuredQuery"]["where"]["fieldFilter"]["value"]["stringValue"]
                return Resp([{"document": {}}] if any(w["fields"]["slug"]["stringValue"] == slug for w in self.saved) else [{"readTime": "x"}])
            assert url.endswith("projects/p1/databases/(default)/documents:commit") and kw["headers"]["Authorization"] == "Bearer t1"
            self.saved.append(kw["json"]["writes"][0]["update"])
            return Resp({})

    monkeypatch.setenv("ARTICLESHUBB_EMAIL", "me@x.test")
    monkeypatch.setenv("ARTICLESHUBB_PASSWORD", "pw")
    web = Session()
    p = sy.ArticlesHubb(web)
    post = {"title": "How to Fix XML", "html": "<h2>Head</h2><p>Text</p>", "cover_url": "https://x.test/c.png"}
    assert p.available() and p.can_post_today()
    res = p.publish(post)
    assert res.success and res.url == "https://articleshubb.web.app/post/how-to-fix-xml"
    f = web.saved[0]["fields"]
    assert f["authorId"]["stringValue"] == "u1" and f["imageUrl"]["stringValue"].endswith("c.png") and "nullValue" in f["imageFileId"]
    assert "c.png" in f["content"]["stringValue"] and f["content"]["stringValue"].endswith("<h2><strong>Head</strong></h2><p>Text</p>")
    again = p.publish(post)
    assert again.success and again.url != res.url  # the same title gets its own address
    bad = sy.ArticlesHubb(Session("other"))
    assert not bad.can_post_today() and "INVALID_LOGIN" in bad.publish(post).reason


def test_every_articleshubb_article_has_three_tool_links():
    url = "https://denwix.com/xml-formatter/"
    link = f'<a href="{url}">XML Formatter</a>'
    n = lambda html: sy.set_tool_links(html, "XML Formatter", url).count(f'href="{url}"')  # noqa: E731
    plain = "<h2>XML Formatter</h2><p>The XML formatter helps.</p><p>Code <code>XML Formatter</code></p><p>An XML Formatter again.</p>"
    assert n(f"<p>{link}</p>{plain}") == 3
    assert n(f"<p>{link}</p>" * 5) == 3
    assert n(f"<p>{link}</p><p>{link}</p><figure><img src='a.png'/></figure>") == 3
    out = sy.set_tool_links(f"<p>{link}</p>{plain}", "XML Formatter", url)
    assert "<h2>XML Formatter</h2>" in out and "<code>XML Formatter</code>" in out and ">XML formatter</a> helps." in out


def test_leaflet_blocks_keep_links_lists_tables_and_pictures():
    html = ('<h2>Why “JSON”?</h2><p>Ünïcode: <a href="https://denwix.com/x/"><strong>the tool</strong></a> is <em>free</em>.</p>'
            '<ul><li>One<ol><li>Deep</li></ol></li><li><code>two</code></li></ul><table><tr><th>A</th></tr><tr><td>1</td></tr></table>'
            '<pre><code class="language-js">let a;\n</code></pre><figure><img src="a.png" alt="Shot"/><figcaption>Figure 1</figcaption></figure>'
            '<figure><img src="gone.png"/></figure><hr/>')
    b = [x["block"] for x in sy.leaflet_blocks(html, lambda src: ({"ref": src}, 8, 4) if src == "a.png" else None)]
    assert [x["$type"].rsplit(".", 1)[1] for x in b] == ["header", "text", "unorderedList", "table", "code", "image", "text", "horizontalRule"]
    raw = b[1]["plaintext"].encode("utf-8")
    cut = {f["features"][0]["$type"].split("#")[1]: raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode() for f in b[1]["facets"]}
    assert b[1]["plaintext"] == "Ünïcode: the tool is free." and cut == {"bold": "the tool", "link": "the tool", "italic": "free"}
    first = b[2]["children"][0]
    assert first["content"]["plaintext"] == "One" and first["orderedListChildren"]["children"][0]["content"]["plaintext"] == "Deep"
    assert b[3]["headerRow"] and b[3]["rows"][1]["cells"][0]["plaintext"] == "1" and b[4]["language"] == "js" and b[4]["plaintext"] == "let a;"
    assert b[5]["aspectRatio"] == {"width": 8, "height": 4} and b[5]["alt"] == "Shot"


def test_leaflet_saves_one_document_with_three_tool_links(monkeypatch):
    from io import BytesIO

    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (40, 20)).save(buf, "PNG")
    url = "https://denwix.com/xml-formatter/"

    class Resp:
        ok, status_code = True, 200

        def __init__(self, data=None, text="", content=b""):
            self.data, self.text, self.content = data, text, content

        def json(self):
            return self.data

    class Session:
        saved = []

        def get(self, u, **kw):
            return Resp(text=f'<a href="{url}">x</a>') if "leaflet.pub" in u else Resp(content=buf.getvalue())

        def post(self, u, **kw):
            if u.endswith("createSession"):
                return Resp({"accessJwt": "j", "did": "did:plc:me"})
            if u.endswith("uploadBlob"):
                assert kw["headers"]["Content-Type"] == "image/png"
                return Resp({"blob": {"$type": "blob", "size": 1}})
            self.saved.append(kw["json"])
            return Resp({"uri": "at://did:plc:me/site.standard.document/3abc"})

    monkeypatch.setenv("BLUESKY_APP_PASSWORD", "pw")
    web = Session()
    p = sy.Leaflet(web)
    link = f'<a href="{url}">XML Formatter</a>'
    post = {"title": "Fix XML", "description": "D", "tags": ["xml"], "tool": "XML Formatter", "tool_url": url, "cover_url": "https://x.test/c.png",
            "html": f"<p>{link}</p><p>An XML Formatter helps.</p><p>The XML formatter again.</p>"}
    res = p.publish(post)
    assert p.available() and res.success and res.url == "https://leaflet.pub/p/did:plc:me/3abc" and len(web.saved) == 1
    sent = web.saved[0]
    assert sent["collection"] == "site.standard.document" and sent["record"]["site"] == "https://leaflet.pub/p/did:plc:me"
    assert json.dumps(sent).count(f'"uri": "{url}"') == 3 and sent["record"]["coverImage"]["$type"] == "blob"
    assert sent["record"]["content"]["pages"][0]["blocks"][0]["block"]["$type"] == "pub.leaflet.blocks.image"


def test_a1articles_sends_what_the_create_page_sends(monkeypatch):
    from io import BytesIO

    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (40, 20)).save(buf, "WEBP")
    create = ('<form action="https://www.a1articles.com/create" method="POST"><input type="hidden" name="_token" value="t2"><div class="question-post-form" data-type="news">'
              '<input name="headline"><select name="category"><option value="1">News</option></select><input type="file" class="uploadaimage preview" data-target="preview">'
              '<input type="submit" class="PostAction" data-post-t="now"></div></form>')
    sent = []

    class Resp:
        def __init__(self, text="", data=None, content=b""):
            self.text, self.data, self.content, self.ok, self.status_code = text, data, content, True, 200

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class Session:
        def get(self, url, **kw):
            if url.endswith("/login"):
                return Resp('<form><input type="hidden" name="_token" value="t1"><input type="email" name="user_email"><input type="password" name="user_password"></form>')
            return Resp(create) if "create" in url else Resp(content=buf.getvalue())

        def post(self, url, **kw):
            if url.endswith("/login"):
                good = kw["data"] == {"_token": "t1", "user_email": "me@x.test", "user_password": "pw"}
                return Resp('<form action="/logout">' if good else "no")
            if url.endswith("/upload-a-image"):
                assert kw["params"] == {"type": "preview"} and kw["files"]["file"][1][:2] == b"\xff\xd8"
                return Resp(data={"path": "/upload/c.jpg"})
            sent.append(kw["data"])
            return Resp(data={"status": "success", "url": "https://www.a1articles.com/news/a"})
    monkeypatch.setenv("A1ARTICLES_EMAIL", "me@x.test")
    monkeypatch.setenv("BOOKMARK_PASSWORD_2", "pw")
    monkeypatch.setattr(sy.requests, "get", lambda url, **kw: Resp('<a href="https://denwix.com/x/">x</a>'))
    post = {"title": "T", "description": "D", "tags": ["a", "b"], "html": '<p>Tool <a href="https://denwix.com/x/">x</a></p>', "cover_url": "https://x.test/c.webp"}
    monkeypatch.setattr(sy, "read_json", lambda *a: {"articles": []})
    p = sy.A1Articles(Session())
    assert p.available() and p.can_post_today()
    res = p.publish(post)
    assert res.success and res.url.endswith("/news/a")
    d = sent[0]
    assert d["slug"] == "t" and d["_token"] == "t2" and d["post_status"] == "now" and d["type"] == "news" and d["category"] == "1" and d["thumb"] == "/upload/c.jpg"
    assert d["entries[0][body]"] == '%#p>Tool <a href##"https://denwix.com/x/">x</a></p>'
    now = sy.datetime.now(sy.timezone.utc)
    for days, status, free in ((2, 404, False), (2, 200, True), (31, 404, True)):  # the next one waits for the approval
        at = (now - sy.timedelta(days=days)).isoformat()
        monkeypatch.setattr(sy, "read_json", lambda *a, at=at: {"articles": [{"destinations": {"a1articles": {"url": res.url}}, "published_at": at}, {"destinations": {}},
            {"destinations": {"a1articles": {"url": "https://old.test/", "at": "2026-01-01T00:00:00+00:00"}}}]})
        gone = Resp()
        gone.status_code = status
        monkeypatch.setattr(sy.requests, "get", lambda url, gone=gone, **kw: gone)
        assert p.can_post_today() is free
    monkeypatch.setenv("BOOKMARK_PASSWORD_2", "other")
    bad = sy.A1Articles(Session())
    assert not bad.can_post_today() and "login refused" in bad.publish(post).reason and len(sent) == 1
