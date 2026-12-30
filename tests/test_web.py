import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from mygentree import create_app, gedcom, model, tree_ops
from mygentree.storage import dumps
from tests.conftest import make_tree

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def app(tmp_path):
    app = create_app({
        "DATA_DIR": str(tmp_path / "data"), "SECRET_KEY": "test", "TESTING": True,
        "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD_HASH": generate_password_hash("pw"),
        "MAX_CONTENT_LENGTH": 200 * 1024, "MAX_ZIP_UNCOMPRESSED": 300 * 1024,
    })
    return app


@pytest.fixture
def anon(app):
    c = app.test_client()
    c.set_cookie("lang", "en")
    return c


def csrf_of(client, url="/login"):
    html = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


@pytest.fixture
def client(app):
    c = app.test_client()
    c.set_cookie("lang", "en")  # tests assert English strings; the default UI language is Russian
    tok = csrf_of(c)
    r = c.post("/login", data={"username": "admin", "password": "pw", "csrf_token": tok})
    assert r.status_code == 302
    c.tok = csrf_of(c, "/")
    return c


def post(client, path, **data):
    data.setdefault("csrf_token", client.tok)
    return client.post(path, data=data)


def storage_of(app):
    return app.extensions["storage"]


def seeded(app):
    tree, gp, p, c = make_tree()
    storage_of(app).save(tree)
    return tree, gp, p, c



def test_person_selects_list_surname_first_sorted(app, client):
    tree, gp, p, c = seeded(app)
    nameless = model.new_person(given_names="Aaron")
    tree["people"][nameless["id"]] = nameless
    storage_of(app).save(tree)
    html = client.get(f"/people/{gp['id']}").get_data(as_text=True)
    options = re.findall(r'<option value="[0-9a-f-]{36}">([^<·]+)', html)
    assert [o.strip() for o in options[:3]] == ["Ent Par", "Ld Chi", "Aaron"]
    tree_html = client.get(f"/tree?focus={gp['id']}").get_data(as_text=True)
    focus_select = re.search(r'<select name="focus"[^>]*>.*?</select>', tree_html, re.S).group(0)
    assert [o.strip() for o in re.findall(r'<option value="[0-9a-f-]{36}"[^>]*>([^<·]+)', focus_select)] == ["Ent Par", "Ld Chi", "Parent Grand", "Aaron"]

def test_people_api_finds_people_for_the_picker(app, client):
    tree, gp, p, c = seeded(app)
    for i in range(60):
        extra = model.new_person(given_names=f"Пётр{i}", surname="Ёлкин")
        tree["people"][extra["id"]] = extra
    storage_of(app).save(tree)
    assert client.get("/api/people?q=PAR%20ent").get_json()[0] == {
        "id": p["id"], "name": "Par Ent", "lifespan": "1950–", "parents": ["Grand Parent"], "portrait": "", "style": ""}
    assert len(client.get("/api/people?q=петр%20елкин").get_json()) == 20  # ё/е-insensitive, default limit
    assert len(client.get("/api/people?q=ЁЛКИН&limit=500").get_json()) == 50
    assert len(client.get("/api/people?q=ёлкин&limit=x").get_json()) == 20
    ids = [x["id"] for x in client.get(f"/api/people?q=ent&exclude={p['id']}&limit=50").get_json()]
    assert p["id"] not in ids and gp["id"] in ids


def test_people_list_sorts_filters_and_pages(app, client):
    tree, gp, p, c = seeded(app)
    gp["events"].append(model.new_event("DEAT", "1990"))
    storage_of(app).save(tree)

    def names(query):
        html = client.get("/people" + query).get_data(as_text=True)
        return re.findall(r'<a href="/people/[0-9a-f-]{36}">([^<]+)</a>', html)

    assert names("") == ["Par Ent", "Chi Ld", "Grand Parent"]  # by surname
    assert names("?dir=desc") == ["Grand Parent", "Chi Ld", "Par Ent"]
    assert names("?sort=birth") == ["Par Ent", "Chi Ld", "Grand Parent"]  # undated last
    assert names("?sort=birth&dir=desc") == ["Chi Ld", "Par Ent", "Grand Parent"]  # still last
    assert names("?f=deceased") == ["Grand Parent"]
    assert names("?f=no-parents") == ["Grand Parent"]
    assert names("?sort=birth&f=no-portrait&q=e") == ["Par Ent", "Grand Parent"]
    assert names("?f=deceased&f=no-dates") == []
    html = client.get("/people?sort=death&q=ent").get_data(as_text=True)
    assert 'name="sort" value="death"' in html and 'aria-sort="ascending"' in html  # the search keeps the sort
    assert 'href="/people?q=ent&amp;sort=death&amp;f=deceased"' in html  # a chip keeps search and sort

    for i in range(120):
        extra = model.new_person(given_names=f"Extra{i:03d}", surname="Zz")
        tree["people"][extra["id"]] = extra
    storage_of(app).save(tree)
    assert len(names("")) == 100 and "Page 1 of 2" in client.get("/people").get_data(as_text=True)
    assert len(names("?page=2")) == 23 and len(names("?page=99")) == 23
    assert len(names("?all=1")) == 123


def test_masthead_search_offers_suggestions(app, client):
    html = client.get("/people").get_data(as_text=True)
    form = re.search(r'<form class="quicksearch".*?</form>', html, re.S).group(0)
    assert 'data-api="/api/people"' in form and 'data-person-url="/people/PID"' in form
    assert re.search(r'<input id="q" name="q"[^>]*data-suggest', form)


def test_date_api_reads_typed_dates(client):
    def read(text):
        return client.get("/api/date", query_string={"text": text}).get_json()
    assert read("около 1850") == {"gedcom": "ABT 1850", "kind": "about", "text": "≈ 1850"}
    assert read("between 1850 and 1852")["text"] == "between 1850 and 1852"
    assert read("31.02.1900")["kind"] == "invalid" and "kept as typed" in read("31.02.1900")["text"]
    assert read("")["kind"] == "empty"


def test_everyday_dates_are_saved_in_gedcom(app, client):
    tree, gp, p, c = seeded(app)
    post(client, f"/people/{p['id']}/edit", given_names="Par", surname="Ent",
         **{"ev-0-type": "BIRT", "ev-0-date": "около 1950", "ev-1-type": "DEAT", "ev-1-date": "12.03.2001"})
    saved = storage_of(app).load()["people"][p["id"]]
    assert [ev["date"] for ev in saved["events"]] == ["ABT 1950", "12 MAR 2001"]
    post(client, f"/people/{p['id']}/relate", role="child", new_given="Kid", new_birth="до 1990")
    kid = next(x for x in storage_of(app).load()["people"].values() if x["given_names"] == "Kid")
    assert model.event_of(kid, "BIRT")["date"] == "BEF 1990"


# ---------- auth / csrf ----------

def test_health_is_public(anon):
    r = anon.get("/healthz")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"


@pytest.mark.parametrize("url", ["/", "/tree", "/people", "/settings", "/backup/tree.json", "/api/tree.json?focus=x",
                                 "/api/people?q=a"])
def test_routes_require_login(anon, url):
    r = anon.get(url)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_media_requires_login(app, anon):
    st = storage_of(app)
    (st.media_dir / "x.png").write_bytes(b"png")
    tree = model.empty_tree()
    tree["media"]["m"] = model.new_media(id="m", path="x.png", mime_type="image/png")
    st.save(tree)
    assert anon.get("/media/m/file").status_code == 302


def test_login_wrong_password_and_missing_csrf(anon):
    tok = csrf_of(anon)
    r = anon.post("/login", data={"username": "admin", "password": "nope", "csrf_token": tok})
    assert r.status_code == 401 and b"Invalid username" in r.data
    r = anon.post("/login", data={"username": "admin", "password": "pw"})
    assert r.status_code == 400


def test_login_is_blocked_after_repeated_failures(anon):
    tok = csrf_of(anon)
    for _ in range(5):
        assert anon.post("/login", data={"username": "admin", "password": "x", "csrf_token": tok}).status_code == 401
    r = anon.post("/login", data={"username": "admin", "password": "pw", "csrf_token": tok})
    assert r.status_code == 429 and b"Too many failed" in r.data


def test_backup_zip_skips_symlinks(app, client, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    (storage_of(app).media_dir / "link.png").symlink_to(secret)
    names = zipfile.ZipFile(io.BytesIO(client.get("/backup/archive.zip").data)).namelist()
    assert "media/link.png" not in names


def test_security_headers(anon):
    h = anon.get("/login").headers
    assert h["X-Frame-Options"] == "DENY" and h["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]


def test_media_type_comes_from_extension_not_tree_data(app, client):
    st = storage_of(app)
    (st.media_dir / "x.png").write_bytes(b"<script>alert(1)</script>")
    (st.media_dir / "y.txt").write_bytes(b"<script>alert(1)</script>")
    tree = model.empty_tree()
    tree["media"]["m"] = model.new_media(id="m", path="x.png", mime_type="text/html")
    tree["media"]["n"] = model.new_media(id="n", path="y.txt", mime_type="text/html")
    st.save(tree)
    assert client.get("/media/m/file").mimetype == "image/png"
    assert client.get("/media/n/file").mimetype == "application/octet-stream"


def test_login_with_dsm_account(app, anon, monkeypatch):
    """With DSM_URL, NAS accounts are checked by the DSM login API; the admin account keeps working."""
    from mygentree import auth
    calls = []

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(url, data, timeout):
        form = dict(p.split("=", 1) for p in data.decode().split("&"))
        calls.append((url, form))
        if form["method"] == "logout":
            return Reply(b'{"success":true}')
        if form["passwd"] == "nas-pw" and form["otp_code"] in ("", "123456"):
            return Reply(b'{"success":true,"data":{"sid":"s1"}}')
        return Reply(json.dumps({"success": False, "error": {"code": 403 if form["passwd"] == "otp-pw" else 400}}).encode())

    monkeypatch.setattr(auth.urllib.request, "urlopen", fake_urlopen)
    app.config.update(DSM_URL="http://nas:5000/", DSM_ALLOWED_USERS=["anna"])
    assert b'name="otp_code"' in anon.get("/login").data

    def login(user, pw, **extra):
        return anon.post("/login", data={"username": user, "password": pw, "csrf_token": csrf_of(anon), **extra})

    assert login("anna", "wrong").status_code == 401
    assert b"2-step verification" in login("anna", "otp-pw").data
    calls.clear()
    assert login("boris", "nas-pw").status_code == 401 and not calls  # not in DSM_ALLOWED_USERS
    r = login("Anna", "nas-pw", otp_code="123456")
    assert r.status_code == 302
    assert calls[0][0] == "http://nas:5000/webapi/entry.cgi" and calls[0][1]["account"] == "Anna"
    assert calls[1][1]["method"] == "logout" and calls[1][1]["_sid"] == "s1"
    assert anon.get("/").status_code == 200

    other = app.test_client()
    tok = csrf_of(other)
    assert other.post("/login", data={"username": "admin", "password": "pw", "csrf_token": tok}).status_code == 302


def test_login_next_redirect_must_be_local(anon):
    tok = csrf_of(anon)
    r = anon.post("/login", data={"username": "admin", "password": "pw", "csrf_token": tok, "next": "//evil.example"})
    assert r.headers["Location"] in ("/", "http://localhost/")


@pytest.mark.parametrize("back", ["//evil.example", "/\\evil.example", "/\t/evil.example", "https://evil.example", "x"])
def test_form_back_redirects_stay_local(app, client, back):
    tree, gp, p, c = seeded(app)
    fid = next(iter(tree["families"]))
    r = client.post("/media/upload", data={"csrf_token": client.tok, "owner_type": "person", "owner_id": p["id"], "back": back,
                                           "file": (io.BytesIO(b"x"), "a.png", "image/png")}, content_type="multipart/form-data")
    assert "evil" not in r.headers["Location"]
    for url in ("/prefs", f"/families/{fid}/edit"):
        assert "evil" not in post(client, url, back=back).headers["Location"]
    assert post(client, f"/families/{fid}/edit", back="/people").headers["Location"].endswith("/people")


def test_csrf_required_on_state_changes(client):
    r = client.post("/people/new", data={"given_names": "X"})
    assert r.status_code == 400
    r = client.post("/people/new", data={"given_names": "X", "csrf_token": "wrong"})
    assert r.status_code == 400


def test_logout(client):
    r = post(client, "/logout")
    assert r.status_code == 302
    assert client.get("/").status_code == 302


def test_desktop_login_token(app, anon):
    assert anon.get("/desktop-login?token=x").status_code == 404  # not a desktop instance
    app.config["DESKTOP_TOKEN"] = "secret-token"
    assert anon.get("/desktop-login?token=wrong").status_code == 404
    assert anon.get("/desktop-login").status_code == 404
    r = anon.get("/desktop-login?token=secret-token")
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    page = anon.get("/").get_data(as_text=True)
    assert "csrf_token" in page and "Sign out" not in page


def test_desktop_close_button_stops_the_app(app, client):
    assert b"Close myGenTree" not in client.get("/people").data
    assert post(client, "/quit").status_code == 404  # not a desktop instance
    stopped = []
    app.config.update(DESKTOP_TOKEN="t", DESKTOP_QUIT=lambda: stopped.append(True))
    assert b"Close myGenTree" in client.get("/people").data
    r = post(client, "/quit")
    assert r.status_code == 200 and b"myGenTree is closed" in r.data and stopped
    assert client.post("/quit").status_code == 400  # CSRF still required


def test_desktop_data_folder_switch(app, client, tmp_path, monkeypatch):
    from mygentree import desktop
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))  # Windows
    monkeypatch.delenv("DATA_DIR", raising=False)
    assert post(client, "/settings/data-dir", data_dir=str(tmp_path / "x")).status_code == 404  # server mode
    assert "Use this folder" not in client.get("/settings").get_data(as_text=True)
    app.config["DESKTOP_TOKEN"] = "t"
    assert "Use this folder" in client.get("/settings").get_data(as_text=True)
    old = Path(app.config["DATA_DIR"])
    (old / desktop.INSTANCE_FILE).write_text('{"url": "u"}')
    other = tmp_path / "other"
    other.mkdir()
    (other / "tree.json").write_text(dumps(make_tree()[0]))
    r = post(client, "/settings/data-dir", data_dir=str(other))
    assert r.status_code == 302
    assert storage_of(app).data_dir == other and len(storage_of(app).load()["people"]) == 3
    assert (other / desktop.INSTANCE_FILE).is_file() and not (old / desktop.INSTANCE_FILE).exists()
    assert desktop.choose_data_dir([]) == other  # remembered for the next start
    html = client.get("/settings").get_data(as_text=True)
    assert "Now using the tree in" in html
    assert 'class="flash" role="status" data-autohide' in html and 'class="flash-close"' in html
    for bad, message in (("relative/dir", "full path"), (str(other / "tree.json"), "is a file")):
        post(client, "/settings/data-dir", data_dir=bad)
        html = client.get("/settings").get_data(as_text=True)
        assert message in html and 'class="flash flash-error" role="alert">' in html
        assert storage_of(app).data_dir == other


def test_session_cookie_flags(app, anon):
    r = anon.get("/login")
    cookie = r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "Secure" not in cookie  # HTTP dev default
    app.config["SESSION_COOKIE_SECURE"] = True
    cookie = app.test_client().get("/login").headers.get("Set-Cookie", "")
    assert "Secure" in cookie


# ---------- pages render with empty and seeded data ----------

@pytest.mark.parametrize("url", ["/", "/tree", "/people", "/people/new", "/data", "/settings"])
def test_pages_render_on_empty_tree(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.get_data(as_text=True)[:500]


def test_page_titles_contain_no_markup(client):
    for url in ("/", "/tree", "/people", "/people/new", "/data", "/settings"):
        title = re.search(r"<title>(.*?)</title>", client.get(url).get_data(as_text=True), re.S).group(1)
        assert "<" not in title, (url, title)


def test_upload_limit_is_exposed_to_the_client(client):
    html = client.get("/data").get_data(as_text=True)
    assert 'data-max-upload="204800"' in html and "upload limit of 0.2 MB" in html and "/static/forms.js" in html


def test_error_page_goes_back_to_local_referrer_only(client):
    html = client.get("/people/nope", headers={"Referer": "http://localhost/tree?focus=x"}).get_data(as_text=True)
    assert 'href="/tree?focus=x">Go back' in html and "history.back" not in html
    for ref in ({}, {"Referer": "http://evil.example/tree"}):
        html = client.get("/people/nope", headers=ref).get_data(as_text=True)
        assert "Go back" not in html and 'href="/people">People' in html


@pytest.mark.parametrize("old,new", [("/overview?q=x", "/people?q=x"), ("/gedcom/import", "/data#import"),
                                     ("/export?focus=x", "/data?focus=x#export"), ("/backup", "/data#backup")])
def test_merged_sections_redirect_old_urls(client, old, new):
    r = client.get(old)
    assert r.status_code == 302 and r.headers["Location"].endswith(new)
    assert client.get("/sources").status_code == 404


def test_navigation_has_merged_sections(app, client):
    tree, gp, p, c = seeded(app)
    html = client.get("/people").get_data(as_text=True)
    nav = html.split('class="mainnav"', 1)[1].split("</nav>", 1)[0]
    assert [a.split(">", 1)[1].split("<", 1)[0] for a in nav.split("<a ")[1:]] == ["Tree", "People", "Data", "Settings"]
    assert "Register overview" in html and "Surnames" in html and "Grand Parent" in html  # overview + list
    data = client.get("/data").get_data(as_text=True)
    assert all(f'id="{s}"' in data for s in ("import", "export", "backup"))
    assert 'action="/gedcom/import"' in data and 'action="/report"' in data and 'href="/backup/tree.json"' in data


def test_pages_render_with_partial_data(app, client):
    tree, gp, p, c = seeded(app)
    blank = model.new_person(surname="Nameless")  # no events, no sex
    tree["people"][blank["id"]] = blank
    storage_of(app).save(tree)
    for url in ["/", "/people", f"/people/{gp['id']}", f"/people/{blank['id']}", f"/people/{c['id']}?edit=1",
                f"/tree?focus={c['id']}&depth=5", f"/tree?focus={gp['id']}&mode=descendants&depth=3",
                f"/tree?focus={blank['id']}", "/tree?depth=junk", "/people?q=chi", "/settings"]:
        r = client.get(url)
        assert r.status_code == 200, url
    assert client.get("/people/does-not-exist").status_code == 404
    data = client.get(f"/api/tree.json?focus={c['id']}&depth=3").get_json()
    assert data["parents"][0]["parents"][0]["name"] == "Grand Parent"
    html = client.get(f"/tree?focus={c['id']}").get_data(as_text=True)
    assert "Grand Parent" in html and "tree-outline" in html  # non-graph fallback present


def test_start_page_shows_descendants_of_oldest_ancestor(app, client):
    tree, gp, p, c = seeded(app)
    html = client.get("/").get_data(as_text=True)
    assert 'id="tree-svg"' in html
    assert f'<option value="{gp["id"]}" selected data-label="Grand Parent">' in html
    assert 'name="depth" min="0" max="8" value="8"' in html  # whole tree sent; the client folds it
    assert "Register overview" in client.get("/people").get_data(as_text=True)


def test_tree_always_shows_ancestors_and_descendants(app, client):
    tree, gp, p, c = seeded(app)
    html = client.get(f"/tree?focus={p['id']}&mode=pedigree").get_data(as_text=True)
    assert 'name="mode"' not in html
    assert "Grand Parent" in html and "Chi" in html  # both directions in the outline


def test_tree_layout_switch_is_rendered_and_assets_are_versioned(app, client):
    tree, gp, p, c = seeded(app)
    html = client.get(f"/tree?focus={p['id']}").get_data(as_text=True)
    assert 'id="tree-orient">⇅ Vertical layout</button>' in html
    assert 'id="tree-names" aria-pressed="false">Full names</button>' in html
    assert 'class="hint hint-touch">Tap a card to unfold · hold it for actions · drag to pan · pinch to zoom' in html
    assert "/static/tree.js?v=" in html and "/static/app.css?v=" in html
    data = client.get(f"/api/tree.json?focus={p['id']}&mode=both").get_json()
    assert [x["id"] for x in data["parents"]] == [gp["id"]]
    assert [ch["id"] for u in data["unions"] for ch in u["children"]] == [c["id"]]


# ---------- CRUD ----------

def test_person_can_be_marked_deceased_without_a_date(app, client):
    st = storage_of(app)
    r = post(client, "/people/new", given_names="Old", surname="Timer", status="deceased")
    pid = r.headers["Location"].rsplit("/", 1)[-1]
    person = st.load()["people"][pid]
    assert person["living"] is False and model.event_of(person, "DEAT")["date"] == ""
    assert client.get(f"/api/tree.json?focus={pid}").get_json()["deceased"] is True
    html = client.get(f"/people/{pid}/edit", follow_redirects=True).get_data(as_text=True)
    assert 'data-u="Deceased" selected>Deceased</option>' in html and 'name="living"' not in html
    # another status drops the undated death again; a dated death is kept regardless of the status
    post(client, f"/people/{pid}/edit", given_names="Old", surname="Timer", **{"ev-0-type": "DEAT"})
    assert model.event_of(st.load()["people"][pid], "DEAT") is None
    post(client, f"/people/{pid}/edit", given_names="Old", surname="Timer", **{"ev-0-type": "DEAT", "ev-0-date": "1900"})
    assert model.event_of(st.load()["people"][pid], "DEAT")["date"] == "1900"


def test_person_and_family_lifecycle(app, client):
    st = storage_of(app)
    r = post(client, "/people/new", given_names="Ada", surname="Lovelace", sex="F", status="living",
             **{"ev-0-type": "BIRT", "ev-0-date": "10 DEC 1815", "ev-0-place": "London",
                "ev-1-type": "DEAT", "ev-1-date": "27 NOV 1852"})
    assert r.status_code == 302
    ada_id = r.headers["Location"].rsplit("/", 1)[-1]
    tree = st.load()
    ada = tree["people"][ada_id]
    assert ada["sex"] == "F" and model.event_of(ada, "BIRT")["date"] == "10 DEC 1815"

    # add a parent by quick-create, a partner, and a child
    r = post(client, f"/people/{ada_id}/relate", role="parent", new_given="Byron", new_sex="M", relation="birth")
    assert r.status_code == 302
    r = post(client, f"/people/{ada_id}/relate", role="partner", new_given="William", new_surname="King", new_sex="M")
    assert r.status_code == 302
    tree = st.load()
    fam = tree_ops.families_as_partner(tree, ada_id)[0]
    r = post(client, f"/people/{ada_id}/relate", role="child", family_id=fam["id"], new_given="Anne", relation="adopted")
    assert r.status_code == 302
    tree = st.load()
    assert [rel for _, rel, _ in tree_ops.children_of(tree, ada_id)] == ["adopted"]
    assert len(tree_ops.parents_of(tree, ada_id)) == 1
    byron_id = tree_ops.parents_of(tree, ada_id)[0][0]

    # cycle: making Anne a parent of Byron must be refused
    anne_id = tree_ops.children_of(tree, ada_id)[0][0]
    r = post(client, f"/people/{byron_id}/relate", role="parent", existing_id=anne_id)
    assert r.status_code == 422
    r = post(client, f"/people/{ada_id}/relate", role="partner", existing_id=ada_id)
    assert r.status_code == 422

    # edit family events + child relation
    r = post(client, f"/families/{fam['id']}/edit", notes="Married 1835", **{
        "ev-0-type": "MARR", "ev-0-date": "8 JUL 1835", f"rel-{anne_id}": "birth"})
    assert r.status_code == 302
    tree = st.load()
    assert model.event_of(tree["families"][fam["id"]], "MARR")["date"] == "8 JUL 1835"
    assert tree["families"][fam["id"]]["children"][0]["relation"] == "birth"

    # edit person: remove death event via remove checkbox, bad sex rejected
    r = post(client, f"/people/{ada_id}/edit", given_names="Ada", surname="Lovelace", sex="F",
             **{"ev-0-type": "BIRT", "ev-0-date": "10 DEC 1815", "ev-1-type": "DEAT", "ev-1-date": "1852", "ev-1-remove": "on"})
    assert r.status_code == 302
    assert model.event_of(st.load()["people"][ada_id], "DEAT") is None
    post(client, f"/people/{ada_id}/edit", given_names="Ada", patronymic="Байроновна", surname="Lovelace", sex="F",
         **{"ev-0-type": "BIRT", "ev-0-date": "10 DEC 1815"})
    assert st.load()["people"][ada_id]["patronymic"] == "Байроновна"
    assert "Ada Байроновна Lovelace" in client.get(f"/people/{ada_id}").get_data(as_text=True)
    assert post(client, f"/people/{ada_id}/edit", given_names="Ada", sex="Z").status_code == 400
    assert post(client, f"/people/{ada_id}/edit", given_names="", surname="").status_code == 422

    # unlink partner, delete person: references stay consistent
    william_id = tree_ops.partners_of(tree, ada_id)[0][0]
    assert post(client, f"/families/{fam['id']}/unlink", person_id=william_id, **{"as": "partner"}).status_code == 302
    assert client.get(f"/people/{ada_id}/delete").status_code == 200  # confirmation page
    assert post(client, f"/people/{ada_id}/delete").status_code == 302
    tree = st.load()
    from mygentree.validation import errors, validate_tree
    assert ada_id not in tree["people"] and not errors(validate_tree(tree))
    assert all(ada_id not in f["partners"] for f in tree["families"].values())
    assert post(client, f"/families/{fam['id']}/delete").status_code == 302
    assert fam["id"] not in st.load()["families"]


# ---------- media ----------

def test_media_upload_rules(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)

    def upload(name, mimetype, data=b"\x89PNG....", title=""):
        return client.post("/media/upload", data={
            "csrf_token": client.tok, "owner_type": "person", "owner_id": p["id"], "title": title,
            "file": (io.BytesIO(data), name, mimetype)}, content_type="multipart/form-data")

    assert upload("../../evil.sh", "application/x-sh").status_code == 400
    assert upload("photo.exe", "application/octet-stream").status_code == 400
    assert upload("photo.png", "text/html").status_code == 400  # mime/extension mismatch
    assert upload("big.png", "image/png", b"x" * (300 * 1024)).status_code == 413  # over limit
    r = upload("my photo.png", "image/png", title="Portrait")
    assert r.status_code == 302
    tree = st.load()
    mid = tree["people"][p["id"]]["media"][0]
    media = tree["media"][mid]
    assert re.fullmatch(r"[0-9a-f-]{36}\.png", media["path"]) and media["mime_type"] == "image/png"
    assert (st.media_dir / media["path"]).exists()
    r = client.get(f"/media/{mid}/file")
    assert r.status_code == 200 and r.mimetype == "image/png"
    r.close()
    assert client.get(f"/people/{p['id']}").status_code == 200
    assert post(client, f"/media/{mid}/delete").status_code == 302
    assert not (st.media_dir / media["path"]).exists() and st.load()["people"][p["id"]]["media"] == []


def test_deleting_a_person_removes_their_own_media(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    for owner in (p, p, gp):
        client.post("/media/upload", data={"csrf_token": client.tok, "owner_type": "person", "owner_id": owner["id"],
                                           "file": (io.BytesIO(b"x"), "a.png", "image/png")}, content_type="multipart/form-data")
    tree = st.load()
    own, shared = tree["people"][p["id"]]["media"]
    tree["people"][gp["id"]]["media"].append(shared)
    st.save(tree)
    assert post(client, f"/people/{p['id']}/delete").status_code == 302
    tree = st.load()
    assert own not in tree["media"] and shared in tree["media"] and len(tree["media"]) == 2
    assert sorted(f.name for f in st.media_dir.iterdir()) == sorted(m["path"] for m in tree["media"].values())


def test_failed_person_save_keeps_the_input(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    before = st.load()
    events = {"ev-0-type": "BIRT", "ev-0-date": "ABT 1950", "ev-1-type": "RESI", "ev-1-place": "Riga",
              "ev-2-type": "OCCU", "ev-2-description": "Smith", "ev-3-date": "1970", "ev-3-place": "Typeless"}
    r = post(client, f"/people/{p['id']}/edit", given_names="", surname="", notes="kept note", **events)
    html = r.get_data(as_text=True)
    assert r.status_code == 422 and st.load() == before
    assert 'class="profile editing" id="profile"' in html and "data-dirty" in html and "Nothing was saved" in html
    assert re.search(r'name="given_names" value=""[^>]*aria-invalid="true" aria-describedby="err-given_names"', html)
    assert 'id="err-given_names"' in html and "kept note" in html
    for value in ("ABT 1950", "Riga", "Smith", "1970", "Typeless"):
        assert f'value="{value}"' in html
    assert re.search(r'name="ev-3-type"[^>]*aria-invalid="true"', html) and "Choose what kind of event this is." in html

    r = post(client, "/people/new", given_names="", **events)
    assert r.status_code == 422 and 'value="Typeless"' in r.get_data(as_text=True) and st.load() == before
    fid = next(iter(tree["families"]))
    r = post(client, f"/families/{fid}/edit", notes="n", **{"ev-0-date": "1975"})
    assert r.status_code == 422 and 'value="1975"' in r.get_data(as_text=True) and st.load() == before


def test_event_editor_adds_and_removes_rows(app, client):
    tree, gp, p, c = seeded(app)  # p has one event (birth)
    html = client.get(f"/people/{p['id']}").get_data(as_text=True)
    assert len(re.findall(r'<tr data-spare>', html)) == 1 and 'name="ev-2-type"' in html and 'name="ev-3-type"' not in html
    assert '<template>' in html and 'name="ev-__i__-remove"' in html and 'name="ev-1-remove"' not in html
    events = {f"ev-{i}-type": "RESI" for i in range(1, 6)}
    events.update({f"ev-{i}-place": f"Town {i}" for i in range(1, 6)})
    r = post(client, f"/people/{p['id']}/edit", given_names="Par", surname="Ent", **{"ev-0-type": "BIRT", "ev-0-date": "ABT 1950",
             "ev-0-remove": "on"}, **events)
    assert r.status_code == 302
    saved = storage_of(app).load()["people"][p["id"]]["events"]
    assert [(e["type"], e["place"]) for e in saved] == [("RESI", f"Town {i}") for i in range(1, 6)]


def test_edit_forms_guard_unsaved_changes(app, client):
    tree, gp, p, c = seeded(app)
    fid = next(iter(tree["families"]))
    guard = re.compile(r'<form [^>]*data-guard(?P<dirty> data-dirty)?>')
    for path in (f"/people/{p['id']}", "/people/new", f"/families/{fid}/edit"):
        html = client.get(path).get_data(as_text=True)
        found = [m["dirty"] for m in guard.finditer(html)]
        assert found == [None] * (1 + html.count('class="add-rel union-edit')), path
        assert 'data-discard="Discard unsaved changes?"' in html
    for path in ("/people/new", f"/families/{fid}/edit"):  # rejected input is still unsaved
        html = post(client, path, given_names="", **{"ev-0-date": "1975"}).get_data(as_text=True)
        assert [m["dirty"] for m in guard.finditer(html)] == [" data-dirty"], path


def test_large_trees_get_a_picker_instead_of_a_select_of_everyone(app, client):
    tree, gp, p, c = seeded(app)
    from mygentree import PICKER_SELECT_MAX
    for i in range(PICKER_SELECT_MAX):
        extra = model.new_person(given_names=f"Extra{i}", surname="Many")
        tree["people"][extra["id"]] = extra
    storage_of(app).save(tree)
    person_option = re.compile(r'<option value="[0-9a-f-]{36}"')
    for path in (f"/people/{p['id']}", f"/tree?focus={p['id']}"):
        html = client.get(path).get_data(as_text=True)
        assert "data-picker" in html and 'name="existing_id" value=""' in html
        assert not re.search(r'<select name="existing_id"', html) and "Extra7 " not in html
    for path in ("/settings", "/data", f"/tree?focus={p['id']}"):  # the other person fields
        html = client.get(path).get_data(as_text=True)
        assert "data-picker" in html and not person_option.search(html), path
    tree_html = client.get(f"/tree?focus={p['id']}").get_data(as_text=True)
    assert f'name="focus" value="{p["id"]}" data-label="Par Ent"' in tree_html
    assert f'data-exclude="{p["id"]}"' in client.get(f"/people/{p['id']}").get_data(as_text=True)
    r = post(client, f"/people/{p['id']}/relate", role="sibling", existing_id=gp["id"])
    html = r.get_data(as_text=True)
    assert r.status_code == 422 and f'name="existing_id" value="{gp["id"]}" data-label="Grand Parent"' in html
    r = post(client, f"/people/{c['id']}/relate", role="partner", existing_id=gp["id"])
    assert r.status_code == 302 and any(set(f["partners"]) == {c["id"], gp["id"]} for f in storage_of(app).load()["families"].values())


def test_failed_relate_form_is_shown_again_filled_in(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    before = st.load()
    fid = next(f["id"] for f in tree["families"].values() if p["id"] in f["partners"])
    r = post(client, f"/people/{p['id']}/relate", role="child", family_id=fid, new_surname="", new_patronymic="Kidovich", new_birth="ABT 1990",
             relation="adopted", back="/tree")
    html = r.get_data(as_text=True)
    assert r.status_code == 422 and st.load() == before
    form = re.search(r'<details class="add-rel edit-only"\s*open><summary>Add child to this union</summary>.*?</details>', html, re.S).group(0)
    assert 'value="Kidovich"' in form and 'value="ABT 1990"' in form and '<option value="adopted" selected>' in form
    assert 'name="back" value="/tree"' in form and re.search(r'name="new_given" value=""[^>]*aria-invalid="true"', form)
    assert html.count('aria-invalid="true"') == 1  # only the submitted form is marked
    r = post(client, f"/people/{p['id']}/relate", role="partner", existing_id=p["id"])
    assert r.status_code == 422 and "cannot be related to themselves" in r.get_data(as_text=True)


def test_undoable_forms_skip_confirm_but_offer_undo(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    mate = model.new_person(given_names="Mate")
    tree["people"][mate["id"]] = mate
    tree_ops.find_or_create_family(tree, [p["id"], mate["id"]])
    st.save(tree)
    for name in ("a.png", "b.png"):
        client.post(f"/people/{c['id']}/portrait", data={"csrf_token": client.tok, "file": (io.BytesIO(b"PNG"), name, "image/png")},
                    content_type="multipart/form-data")
    client.post("/media/upload", data={"csrf_token": client.tok, "owner_type": "person", "owner_id": c["id"], "title": "Scan",
                                       "file": (io.BytesIO(b"PNG"), "s.png", "image/png")}, content_type="multipart/form-data")

    def forms(html, action):
        found = re.findall(r'<form[^>]*action="' + re.escape(action) + r'"[^>]*>', html)
        assert found, action
        return found

    html = client.get(f"/people/{p['id']}").get_data(as_text=True)
    unlinks = [f for fid in tree["families"] for f in re.findall(r'<form[^>]*action="/families/' + fid + r'/unlink"[^>]*>', html)]
    assert len(unlinks) == 2 and not any("return confirm(" in f for f in unlinks)
    merge = [f for fid in tree["families"] for f in re.findall(r'<form[^>]*action="/families/' + fid + r'/merge"[^>]*>', html)]
    assert merge and all("return confirm(" in f for f in merge)
    html = client.get(f"/people/{c['id']}").get_data(as_text=True)
    mid = next(iter(st.load()["media"]))
    for action in (f"/people/{c['id']}/portrait/delete", f"/people/{c['id']}/photos/delete", f"/media/{mid}/delete"):
        assert not any("return confirm(" in f for f in forms(html, action)), action

    before = st.load()
    r = post(client, f"/media/{mid}/delete", back=f"/people/{c['id']}")
    assert r.status_code == 302 and mid not in st.load()["media"] and not (st.media_dir / before["media"][mid]["path"]).exists()
    html = client.get(r.headers["Location"]).get_data(as_text=True)
    undo = re.search(r'<form method="post" action="(/undo/[0-9a-f]{16})"', html)
    assert undo and "File removed." in html and ">Undo</button>" in html
    assert 'data-autohide' not in html.split("File removed.")[0].rsplit('<div class="flash', 1)[1]
    r = post(client, undo.group(1))
    assert r.headers["Location"].endswith(f"/people/{c['id']}")
    assert st.load() == before and (st.media_dir / before["media"][mid]["path"]).read_bytes() == b"PNG"
    assert "Undone: File removed." in client.get(r.headers["Location"]).get_data(as_text=True)
    r = post(client, undo.group(1), back="/people")
    assert r.headers["Location"].endswith("/people")
    assert "can no longer be undone" in client.get("/people").get_data(as_text=True)


def test_undo_person_delete_restores_links_and_portrait(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    client.post(f"/people/{c['id']}/portrait", data={"csrf_token": client.tok, "file": (io.BytesIO(b"PNG"), "a.png", "image/png")},
                content_type="multipart/form-data")
    before = st.load()
    portrait = before["people"][c["id"]]["portrait"]
    post(client, f"/people/{c['id']}/delete")
    assert c["id"] not in st.load()["people"] and not (st.portrait_dir / portrait).exists()
    token = re.search(r'action="/undo/([0-9a-f]{16})"', client.get("/people").get_data(as_text=True)).group(1)
    r = post(client, f"/undo/{token}")
    assert r.headers["Location"].endswith(f"/people/{c['id']}")
    assert st.load() == before and (st.portrait_dir / portrait).read_bytes() == b"PNG"


def test_undo_refused_after_later_change(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    post(client, f"/people/{c['id']}/delete")
    token = re.search(r'action="/undo/([0-9a-f]{16})"', client.get("/people").get_data(as_text=True)).group(1)
    tree = st.load()
    tree["people"][p["id"]]["notes"] = "later edit"
    st.save(tree)
    post(client, f"/undo/{token}", back="/people")
    assert c["id"] not in st.load()["people"]
    assert "the tree has been changed since" in client.get("/people").get_data(as_text=True)
    for bad in ("nope", "../../tree", "0123456789abcdef"):
        r = post(client, f"/undo/{bad}", back="//evil.com")
        assert r.status_code in (302, 404) and "evil" not in r.headers.get("Location", "")


def test_portrait_lifecycle(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)

    def upload(pid, name, mimetype, data=b"\x89PNG...."):
        return client.post(f"/people/{pid}/portrait", data={"csrf_token": client.tok, "file": (io.BytesIO(data), name, mimetype)},
                           content_type="multipart/form-data")

    assert client.get(f"/people/{c['id']}/portrait").status_code == 404
    assert upload(c["id"], "scan.pdf", "application/pdf").status_code == 400
    assert upload(c["id"], "me.png", "image/png").status_code == 302
    assert st.load()["people"][c["id"]]["portrait"] == "Chi_Ld_1980-03-12.png"
    assert (st.portrait_dir / "Chi_Ld_1980-03-12.png").read_bytes() == b"\x89PNG...."
    r = client.get(f"/people/{c['id']}/portrait")
    assert r.status_code == 200 and r.mimetype == "image/png"
    r.close()
    html = client.get(f"/people/{c['id']}").get_data(as_text=True)
    assert f"/people/{c['id']}/portrait" in html and "Replace portrait" in html
    assert 'class="more-menu phone-only"' in html  # phones: Export/Delete live in the ⋯ menu
    assert f"/people/{c['id']}/portrait" in client.get("/people").get_data(as_text=True)
    data = client.get(f"/api/tree.json?focus={c['id']}").get_json()
    assert data["portrait"] is True and data["deceased"] is False

    # replacing keeps the old picture as another photo; a second person with the same name and birthday gets a suffix
    assert upload(c["id"], "new.jpg", "image/jpeg", b"JPG").status_code == 302
    assert sorted(f.name for f in st.portrait_dir.iterdir()) == ["Chi_Ld_1980-03-12.jpg", "Chi_Ld_1980-03-12.png"]
    assert st.load()["people"][c["id"]]["photos"] == [{"file": "Chi_Ld_1980-03-12.png", "crop": {}}]
    assert post(client, f"/people/{c['id']}/photos/delete", file="Chi_Ld_1980-03-12.png").status_code == 302
    assert sorted(f.name for f in st.portrait_dir.iterdir()) == ["Chi_Ld_1980-03-12.jpg"]
    twin = model.new_person(given_names="Chi", surname="Ld", events=[model.new_event("BIRT", "12 MAR 1980")])
    tree = st.load(); tree["people"][twin["id"]] = twin; st.save(tree)
    assert upload(twin["id"], "t.jpg", "image/jpeg").status_code == 302
    assert st.load()["people"][twin["id"]]["portrait"] == "Chi_Ld_1980-03-12-2.jpg"

    # renaming the person renames the file
    r = post(client, f"/people/{c['id']}/edit", given_names="Chia", surname="Ld", sex="F",
             **{"ev-0-type": "BIRT", "ev-0-date": "1981"})
    assert r.status_code == 302, r.data
    assert st.load()["people"][c["id"]]["portrait"] == "Chia_Ld_1981.jpg"
    assert (st.portrait_dir / "Chia_Ld_1981.jpg").exists() and not (st.portrait_dir / "Chi_Ld_1980-03-12.jpg").exists()

    # an attached image can be adopted as the portrait; attachments whose file is missing are flagged
    r = client.post("/media/upload", data={"csrf_token": client.tok, "owner_type": "person", "owner_id": twin["id"],
                                           "file": (io.BytesIO(b"GIF89a"), "old.gif", "image/gif")}, content_type="multipart/form-data")
    assert r.status_code == 302
    mid = st.load()["people"][twin["id"]]["media"][0]
    html = client.get(f"/people/{twin['id']}").get_data(as_text=True)
    assert f"/people/{twin['id']}/portrait/from-media/{mid}" in html and "file missing" not in html
    assert post(client, f"/people/{twin['id']}/portrait/from-media/{mid}").status_code == 302
    assert st.load()["people"][twin["id"]]["portrait"] == "Chi_Ld_1980-03-12.gif"
    assert (st.portrait_dir / "Chi_Ld_1980-03-12.gif").read_bytes() == b"GIF89a"
    (st.media_dir / st.load()["media"][mid]["path"]).unlink()
    html = client.get(f"/people/{twin['id']}").get_data(as_text=True)
    assert "file missing" in html and f"from-media/{mid}" not in html
    assert post(client, f"/people/{twin['id']}/portrait/from-media/{mid}").status_code == 400

    assert post(client, f"/people/{twin['id']}/portrait/delete").status_code == 302
    assert not (st.portrait_dir / "Chi_Ld_1980-03-12.gif").exists()
    assert st.load()["people"][twin["id"]]["photos"] == [{"file": "Chi_Ld_1980-03-12-2.jpg", "crop": {}}]
    assert post(client, f"/people/{c['id']}/delete").status_code == 302
    assert post(client, f"/people/{twin['id']}/delete").status_code == 302
    assert list(st.portrait_dir.iterdir()) == []


def test_photos_are_kept_and_group_pictures_shared(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)

    def upload(pid, url, data):
        return client.post(f"/people/{pid}/{url}", data={"csrf_token": client.tok, "file": (io.BytesIO(data), "x.jpg", "image/jpeg")},
                           content_type="multipart/form-data")

    def person(pid):
        return st.load()["people"][pid]

    # several photos per person: the first becomes the portrait, later ones are kept beside it
    assert upload(p["id"], "photos", b"one").status_code == 302
    assert upload(p["id"], "photos", b"two").status_code == 302
    assert upload(p["id"], "photos", b"two").status_code == 302  # the same picture again is not stored twice
    one, two = "Par_Ent_1950.jpg", "Par_Ent_1950-2.jpg"
    assert (person(p["id"])["portrait"], person(p["id"])["photos"]) == (one, [{"file": two, "crop": {}}])
    post(client, f"/people/{p['id']}/portrait/crop", x="20", y="30", zoom="2", ratio="1")
    assert post(client, f"/people/{p['id']}/photos/main", file=two).status_code == 302
    assert person(p["id"])["portrait"] == two and person(p["id"])["portrait_crop"] == {}
    assert post(client, f"/people/{p['id']}/photos/main", file=one).status_code == 302
    assert person(p["id"])["portrait_crop"] == {"x": 20, "y": 30, "zoom": 2, "ratio": 1}  # each photo keeps its circle
    assert post(client, f"/people/{p['id']}/photos/main", file="nope.jpg").status_code == 400

    # a group photo is stored once; each person on it has their own circle
    html = client.get(f"/people/{c['id']}").get_data(as_text=True)
    assert f"/portraits/{one}" in html and "Choose an existing picture" in html
    assert post(client, f"/people/{c['id']}/portrait/reuse", file="unused.jpg").status_code == 400
    r = post(client, f"/people/{c['id']}/portrait/reuse", file=one)
    assert r.status_code == 302 and "adjust=1" in r.headers["Location"]
    post(client, f"/people/{c['id']}/portrait/crop", x="80", y="40", zoom="6", ratio="1")
    assert person(c["id"])["portrait"] == one and person(c["id"])["portrait_crop"]["x"] == 80
    assert person(p["id"])["portrait_crop"]["x"] == 20
    assert upload(gp["id"], "portrait", b"one").status_code == 302  # uploading the same picture reuses the file
    assert person(gp["id"])["portrait"] == one
    assert sorted(f.name for f in st.portrait_dir.iterdir()) == sorted([one, two])
    assert "Also used for" in client.get(f"/people/{c['id']}").get_data(as_text=True)

    # renaming a person leaves shared files alone; files go only when nobody uses them any more
    post(client, f"/people/{c['id']}/edit", given_names="Kid", surname="Ld", sex="F")
    assert person(c["id"])["portrait"] == one
    assert post(client, f"/people/{c['id']}/portrait/delete").status_code == 302
    assert post(client, f"/people/{gp['id']}/delete").status_code == 302
    assert (st.portrait_dir / one).exists()
    assert client.get(f"/portraits/{one}").status_code == 200
    assert post(client, f"/people/{p['id']}/delete").status_code == 302
    assert list(st.portrait_dir.iterdir()) == []
    assert client.get(f"/portraits/{one}").status_code == 404


def test_media_path_traversal_in_data_is_refused(app, client):
    st = storage_of(app)
    tree = model.empty_tree()
    tree["media"]["m"] = model.new_media(id="m", path="../tree.json", mime_type="application/json")
    st.save(tree)
    assert client.get("/media/m/file").status_code == 404


# ---------- GEDCOM via web ----------

def gedcom_upload(client, text, name="x.ged"):
    return client.post("/gedcom/import", data={"csrf_token": client.tok, "file": (io.BytesIO(text.encode()), name)},
                       content_type="multipart/form-data")


def test_gedcom_import_preview_apply_and_export(app, client):
    st = storage_of(app)
    tree, gp, p, c = seeded(app)
    r = gedcom_upload(client, (FIXTURES / "sample551.ged").read_text())
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Possible duplicates" in html and "Vantablack" in html
    token = re.search(r"/gedcom/import/([0-9a-f]{32})/apply", html).group(1)
    assert st.load() == tree  # preview did not write

    assert post(client, f"/gedcom/import/{token}/apply", mode="bogus").status_code == 400
    r = post(client, f"/gedcom/import/{token}/apply", mode="add")
    assert r.status_code == 200
    merged = st.load()
    assert len(merged["people"]) == 3 + 5 and gp["id"] in merged["people"]
    assert not st.list_backups()  # add mode is not destructive
    assert not (st.tmp_dir / f"import-{token}.ged").exists()

    r = gedcom_upload(client, (FIXTURES / "sample551.ged").read_text())
    token = re.search(r"/gedcom/import/([0-9a-f]{32})/apply", r.get_data(as_text=True)).group(1)
    assert post(client, f"/gedcom/import/{token}/apply", mode="replace").status_code == 200
    assert len(st.load()["people"]) == 5
    assert len(st.list_backups()) == 1 and "pre-import" in st.list_backups()[0].name

    r = post(client, "/gedcom/export", scope="all")
    assert r.status_code == 200 and r.headers["Content-Disposition"].endswith('.ged"')
    text = r.get_data(as_text=True)
    assert gedcom.validate_syntax(text) == []
    focus = next(iter(st.load()["people"]))
    assert post(client, "/gedcom/export", scope="ancestors", focus=focus).status_code == 200
    assert post(client, "/gedcom/export", scope="ancestors", focus="nope").status_code == 404


def test_gedcom_merge_matches_people_and_applies_chosen_fields(app, client):
    from tests.test_gedcom import MERGE_GED
    st = storage_of(app)
    tree, gp, p, c = seeded(app)
    token = re.search(r"/gedcom/import/([0-9a-f]{32})/apply", gedcom_upload(client, MERGE_GED).get_data(as_text=True)).group(1)
    r = post(client, f"/gedcom/import/{token}/apply", mode="merge")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/merge/{token}/match")
    assert st.load() == tree  # nothing written before the review is applied
    html = client.get(f"/merge/{token}/match").get_data(as_text=True)
    imported = json.loads((st.tmp_dir / f"merge-{token}.json").read_text())["imported"]["people"]
    par = next(i for i, x in imported.items() if x["given_names"] == "Par")
    namesake = next(i for i, x in imported.items() if x["given_names"] == "Chi" and x["sex"] == "F")
    assert f'<option value="{p["id"]}" selected>' in html and f'name="m-{namesake}"' in html
    assert post(client, f"/merge/{token}/match", **{f"m-{par}": gp["id"]}).status_code == 400  # not a candidate
    r = post(client, f"/merge/{token}/match", **{f"m-{par}": p["id"]})
    assert r.headers["Location"].endswith(f"/merge/{token}/resolve")
    html = client.get(f"/merge/{token}/resolve").get_data(as_text=True)
    assert f'name="f-{par}-BIRT.place" value="Kyiv"' in html and "Imported note." in html
    assert post(client, f"/merge/{token}/apply", **{f"f-{par}-sex": "Q"}).status_code == 400
    r = post(client, f"/merge/{token}/apply", **{f"f-{par}-sex": "F", f"f-{par}-BIRT.place": "Kiev"})
    assert r.status_code == 200 and "Trees merged" in r.get_data(as_text=True)
    merged = st.load()
    person = merged["people"][p["id"]]
    assert person["sex"] == "F" and model.event_of(person, "BIRT")["place"] == "Kiev"
    assert len(merged["people"]) == 3 + 4  # only Par was matched: Chi stays separate as chosen
    assert any("pre-merge" in b.name for b in st.list_backups())
    assert not (st.tmp_dir / f"merge-{token}.json").exists()


def test_invalid_gedcom_does_not_modify_data(app, client):
    st = storage_of(app)
    tree, *_ = seeded(app)
    before = st.tree_path.read_bytes()
    r = gedcom_upload(client, (FIXTURES / "bad_levels.ged").read_text())
    assert r.status_code == 400 and b"Nothing was changed" in r.data
    assert st.tree_path.read_bytes() == before
    r = gedcom_upload(client, "hello world")
    assert r.status_code == 400
    assert st.tree_path.read_bytes() == before
    assert post(client, "/gedcom/import/" + "0" * 32 + "/apply", mode="replace").status_code == 400
    assert st.tree_path.read_bytes() == before


# ---------- backup / restore ----------

def test_json_download_and_restore(app, client):
    st = storage_of(app)
    tree, gp, p, c = seeded(app)
    r = client.get("/backup/tree.json")
    assert r.status_code == 200 and json.loads(r.data) == tree
    exported = r.data

    st.save(model.empty_tree())
    r = client.post("/backup/restore-json", data={"csrf_token": client.tok, "file": (io.BytesIO(exported), "tree.json")},
                    content_type="multipart/form-data")
    assert r.status_code == 302
    assert st.load() == tree
    assert any("pre-restore" in b.name for b in st.list_backups())

    # invalid or inconsistent JSON is rejected and leaves data untouched
    before = st.tree_path.read_bytes()
    bad = dict(tree)
    bad_fam = json.loads(exported)
    bad_fam["families"][next(iter(tree["families"]))]["partners"] = ["ghost"]
    for payload in (b"{not json", b'{"schema_version": 7}', dumps(bad_fam).encode()):
        r = client.post("/backup/restore-json", data={"csrf_token": client.tok, "file": (io.BytesIO(payload), "t.json")},
                        content_type="multipart/form-data")
        assert r.status_code == 400
        assert st.tree_path.read_bytes() == before
    assert bad  # unused guard


def test_zip_backup_and_restore(app, client):
    st = storage_of(app)
    tree, gp, p, c = seeded(app)
    (st.media_dir / "pic.png").write_bytes(b"PNGDATA")
    (st.portrait_dir / "Par_Ent_1950.jpg").write_bytes(b"JPG")
    r = client.get("/backup/archive.zip")
    assert r.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(r.data))
    assert set(zf.namelist()) == {"tree.json", "media/pic.png", "portraits/Par_Ent_1950.jpg"}
    r.close()

    st.save(model.empty_tree())
    (st.media_dir / "pic.png").unlink()
    (st.portrait_dir / "Par_Ent_1950.jpg").unlink()
    r = client.post("/backup/restore-zip", data={"csrf_token": client.tok, "file": (io.BytesIO(r.data if False else zip_bytes(zf)), "b.zip")},
                    content_type="multipart/form-data")
    assert r.status_code == 302
    assert st.load() == tree and (st.media_dir / "pic.png").read_bytes() == b"PNGDATA"
    assert (st.portrait_dir / "Par_Ent_1950.jpg").read_bytes() == b"JPG"


def zip_bytes(zf):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name in zf.namelist():
            out.writestr(name, zf.read(name))
    return buf.getvalue()


def make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name, data in entries.items():
            out.writestr(name, data)
    return buf.getvalue()


def test_zip_restore_rejects_unsafe_and_oversized(app, client):
    st = storage_of(app)
    tree, *_ = seeded(app)
    before = st.tree_path.read_bytes()
    good_tree = dumps(tree)
    cases = [
        {"tree.json": good_tree, "media/../evil.txt": b"x"},
        {"tree.json": good_tree, "/etc/passwd": b"x"},
        {"tree.json": good_tree, "media/sub/x.png": b"x"},
        {"media/x.png": b"x"},  # no tree.json
        {"tree.json": "й".encode("cp1251")},  # not UTF-8
        {"tree.json": good_tree, "media/big.png": b"0" * (350 * 1024)},  # uncompressed limit (compresses small)
    ]
    for entries in cases:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for name, data in entries.items():
                out.writestr(name, data)
        r = client.post("/backup/restore-zip", data={"csrf_token": client.tok, "file": (io.BytesIO(buf.getvalue()), "b.zip")},
                        content_type="multipart/form-data")
        assert r.status_code == 400, entries.keys()
        assert st.tree_path.read_bytes() == before
        assert not (st.data_dir / "evil.txt").exists()
    r = client.post("/backup/restore-zip", data={"csrf_token": client.tok, "file": (io.BytesIO(b"notazip"), "b.zip")},
                    content_type="multipart/form-data")
    assert r.status_code == 400


# ---------- sample ----------

def test_sample_tree_loads_and_browses(app, client):
    st = storage_of(app)
    r = post(client, "/settings/load-sample")
    assert r.status_code == 302
    tree = st.load()
    assert len(tree["people"]) >= 8
    from mygentree.validation import errors, validate_tree
    assert not errors(validate_tree(tree))
    for pid in list(tree["people"])[:3]:
        assert client.get(f"/people/{pid}").status_code == 200
        assert client.get(f"/tree?focus={pid}&mode=descendants").status_code == 200
    text = gedcom.export_gedcom(tree)
    assert gedcom.validate_syntax(text) == []


def test_defaults_are_russian_and_dark(app):
    c = app.test_client()
    html = c.get("/login").get_data(as_text=True)
    assert 'lang="ru"' in html and 'data-theme="dark"' in html and "Пароль" in html


def test_prefs_cookies_switch_language_and_theme(client):
    html = client.get("/").get_data(as_text=True)
    assert 'lang="en"' in html and "Register overview" in html
    r = post(client, "/prefs", lang="ru", theme="light", back="/people")
    assert r.status_code == 302 and r.headers["Location"].endswith("/people")
    html = client.get("/").get_data(as_text=True)
    assert 'lang="ru"' in html and 'data-theme="light"' in html and "Обзор реестра" in html
    # bogus values are ignored, open redirects refused
    r = post(client, "/prefs", lang="xx", theme="neon", back="//evil.example")
    assert r.headers["Location"].endswith("/")
    assert 'lang="ru"' in client.get("/").get_data(as_text=True)


def test_native_name_shown_first_in_russian_ui(client):
    r = post(client, "/people/new", given_names="Peter", surname="Ent", native_given_names="Пётр", native_surname="Энт")
    pid = r.headers["Location"].rsplit("/", 1)[-1]
    html = client.get("/people").get_data(as_text=True)
    assert "Peter Ent" in html
    post(client, "/prefs", lang="ru")
    html = client.get(f"/people/{pid}").get_data(as_text=True)
    assert "<h1>Пётр Энт</h1>" in html and "Peter Ent" in html
    assert "Пётр" in client.get("/people?q=пётр").get_data(as_text=True)
    api = client.get(f"/api/tree.json?focus={pid}&mode=descendants").get_json()
    assert api["name"] == "Пётр Энт"
    # without a native spelling the Latin name is shown once, not repeated as a "secondary" spelling
    r = post(client, "/people/new", given_names="Solo", surname="Latin")
    html = client.get(r.headers["Location"]).get_data(as_text=True)
    assert html.count("Solo Latin") == 2  # <title> and <h1>


def test_person_editor_has_save_button_at_top_and_bottom(app, client):
    tree, gp, p, c = seeded(app)
    html = client.get(f"/people/{p['id']}/edit", follow_redirects=True).get_data(as_text=True)
    assert html.count(">Save changes</button>") == 2
    assert 'id="person-form"' in html and 'type="submit" form="person-form"' in html
    assert 'class="actions sticky-actions"' in html


def test_profile_is_the_editor(app, client):
    tree, gp, p, c = seeded(app)
    r = client.get(f"/people/{p['id']}/edit?back=/people")
    assert r.status_code == 302 and r.headers["Location"] == f"/people/{p['id']}?edit=1&back=/people"
    assert client.get(f"/people/{p['id']}/edit?back=https://evil.example").headers["Location"] == f"/people/{p['id']}?edit=1"
    view = client.get(f"/people/{p['id']}").get_data(as_text=True)
    assert 'class="profile"' in view and 'id="person-form"' in view  # the details form is there, hidden until "Edit"
    assert 'class="actions edit-only"' in view and 'class="add-rel edit-only"' in view
    editing = client.get(f"/people/{p['id']}?edit=1&back=/people").get_data(as_text=True)
    assert 'class="profile editing"' in editing
    assert 'name="back" value="/people"' in editing and 'data-cancel href="/people"' in editing


def test_person_status_select_sets_living_flag(app, client):
    st = storage_of(app)
    pid = post(client, "/people/new", given_names="Liv", surname="Ing", status="living").headers["Location"].rsplit("/", 1)[-1]
    assert st.load()["people"][pid]["living"] is True
    assert 'data-u="Living" selected>Living</option>' in client.get(f"/people/{pid}/edit", follow_redirects=True).get_data(as_text=True)
    post(client, f"/people/{pid}/edit", given_names="Liv", surname="Ing", status="unknown")
    person = st.load()["people"][pid]
    assert person["living"] is False and model.event_of(person, "DEAT") is None
    # a recorded death wins over a contradictory "living" status
    post(client, f"/people/{pid}/edit", given_names="Liv", surname="Ing", status="living",
         **{"ev-0-type": "DEAT", "ev-0-date": "1990"})
    assert st.load()["people"][pid]["living"] is False
    assert post(client, f"/people/{pid}/edit", given_names="Liv", status="bogus").status_code == 400


def test_patronymic_suggested_from_father(app, client):
    father = model.new_person(given_names="Юрий", surname="Орлов", sex="M")
    st = storage_of(app)
    tree = st.load()
    tree["people"][father["id"]] = father
    st.save(tree)
    r = post(client, f"/people/{father['id']}/relate", role="child", new_given="Анна", new_surname="Орлова", new_sex="F", relation="birth")
    assert r.status_code == 302
    anna = next(p for p in st.load()["people"].values() if p["given_names"] == "Анна")
    assert anna["patronymic"] == "Юрьевна"  # filled in for a quick-added child
    anna["patronymic"] = ""
    tree = st.load(); tree["people"][anna["id"]] = anna; st.save(tree)
    page = client.get(f"/people/{anna['id']}/edit", follow_redirects=True).get_data(as_text=True)
    assert 'id="patronymic-hint" data-m="Юрьевич" data-f="Юрьевна"' in page
    assert "From father’s name: Юрьевна" in page



def test_quick_add_relatives_takes_a_patronymic(app, client):
    st = storage_of(app)
    yuri = model.new_person(given_names="Юрий", surname="Орлов", sex="M")
    tree = st.load(); tree["people"][yuri["id"]] = yuri; st.save(tree)
    page = client.get(f"/people/{yuri['id']}").get_data(as_text=True)
    assert page.count('name="new_patronymic"') == 4  # parent, sibling, partner, child (no unions yet)
    assert 'name="new_patronymic" placeholder="Юрьевич / Юрьевна"' in page
    for role, given, patronymic, sex in [("parent", "Пётр", "Иванович", "M"), ("partner", "Ольга", "Сергеевна", "F"),
                                         ("child", "Олег", "Юрьевич-младший", "M")]:
        assert post(client, f"/people/{yuri['id']}/relate", role=role, new_given=given, new_patronymic=patronymic,
                    new_surname="Орлов", new_sex=sex, relation="birth").status_code == 302
        added = next(p for p in st.load()["people"].values() if p["given_names"] == given)
        assert added["patronymic"] == patronymic  # typed value wins over the suggestion
    page = client.get(f"/people/{yuri['id']}").get_data(as_text=True)
    assert page.count('placeholder="Юрьевич / Юрьевна"') == 3  # unions with Ольга and with Олег, plus a new union


def test_files_are_served_with_a_relative_data_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the default DATA_DIR is "data", relative to the working directory
    app = create_app({"DATA_DIR": "data", "SECRET_KEY": "test", "TESTING": True,
                      "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD_HASH": generate_password_hash("pw")})
    st = storage_of(app)
    person = model.new_person(given_names="Ann", portrait="ann.png")
    st.save({"schema_version": 1, "people": {person["id"]: person}})
    (tmp_path / "data" / "portraits" / "ann.png").write_bytes(b"\x89PNG")
    c = app.test_client()
    c.post("/login", data={"username": "admin", "password": "pw", "csrf_token": csrf_of(c)})
    r = c.get(f"/people/{person['id']}/portrait")
    assert r.status_code == 200 and r.data == b"\x89PNG"


def test_portrait_can_be_recentred_and_zoomed(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    pid = c["id"]
    crop_url = f"/people/{pid}/portrait/crop"
    assert post(client, crop_url, x="10", y="20", zoom="2", ratio="1.5").status_code == 400  # no portrait yet
    client.post(f"/people/{pid}/portrait", data={"csrf_token": client.tok, "file": (io.BytesIO(b"PNG"), "a.png", "image/png")},
                content_type="multipart/form-data")
    assert post(client, crop_url, x="10", y="120", zoom="90", ratio="1.5").status_code == 302
    assert st.load()["people"][pid]["portrait_crop"] == {"x": 10, "y": 100, "zoom": 20, "ratio": 1.5}  # clamped
    style = "object-position: 10% 100%; transform-origin: 10% 100%; transform: scale(20)"
    assert style in client.get(f"/people/{pid}").get_data(as_text=True)
    assert style in client.get("/people").get_data(as_text=True)
    assert client.get(f"/api/tree.json?focus={pid}").get_json()["crop"] == {"x": 10, "y": 100, "zoom": 20, "ratio": 1.5}
    assert post(client, crop_url, x="nan", y="1", zoom="1", ratio="1").status_code == 302
    assert st.load()["people"][pid]["portrait_crop"] == {}
    assert post(client, crop_url, x="abc").status_code == 400
    post(client, crop_url, x="30", y="40", zoom="1.5", ratio="1")
    assert post(client, crop_url, reset="1").status_code == 302
    assert st.load()["people"][pid]["portrait_crop"] == {}
    post(client, crop_url, x="30", y="40", zoom="1.5", ratio="1")
    client.post(f"/people/{pid}/portrait", data={"csrf_token": client.tok, "file": (io.BytesIO(b"PNG2"), "b.png", "image/png")},
                content_type="multipart/form-data")
    assert st.load()["people"][pid]["portrait_crop"] == {}  # a new photo starts centred


def test_unknown_partner_can_be_specified_and_unions_merged(app, client):
    st = storage_of(app)
    tree = st.load()
    dad, kid1, kid2, mum = (model.new_person(given_names=g, sex=s) for g, s in
                            [("Dad", "M"), ("Kid1", "F"), ("Kid2", "M"), ("Mum", "F")])
    for p in (dad, kid1, kid2, mum):
        tree["people"][p["id"]] = p
    solo = tree_ops.find_or_create_family(tree, [dad["id"]])
    tree_ops.add_child(tree, solo["id"], kid1["id"])
    st.save(tree)
    page = client.get(f"/people/{dad['id']}").get_data(as_text=True)
    assert "Specify partner" in page and f'name="child_ids" value="{kid1['id']}" checked' in page
    # the unknown partner of the union with Kid1 becomes Mum; Kid1 stays in the same union
    assert post(client, f"/people/{dad['id']}/relate", role="partner", family_id=solo["id"],
                existing_id=mum["id"]).status_code == 302
    fam = st.load()["families"][solo["id"]]
    assert fam["partners"] == [dad["id"], mum["id"]] and [c["person_id"] for c in fam["children"]] == [kid1["id"]]
    # another union without a partner (e.g. created by "add child (new union)") is folded into the one with Mum
    tree = st.load()
    other = tree_ops.find_or_create_family(tree, [dad["id"]])
    tree_ops.add_child(tree, other["id"], kid2["id"])
    other["notes"] = "note"
    st.save(tree)
    assert post(client, f"/families/{other['id']}/merge", into=solo["id"], person_id=dad["id"]).status_code == 302
    tree = st.load()
    assert other["id"] not in tree["families"]
    fam = tree["families"][solo["id"]]
    assert [c["person_id"] for c in fam["children"]] == [kid1["id"], kid2["id"]] and fam["notes"] == "note"
    # a union can only be merged into another union of the same person
    stranger = tree_ops.find_or_create_family(tree, [kid1["id"]])
    st.save(tree)
    assert post(client, f"/families/{stranger['id']}/merge", into=solo["id"], person_id=dad["id"]).status_code == 400


def test_new_partner_takes_on_the_chosen_children(app, client):
    st = storage_of(app)
    tree = st.load()
    dad, kid1, kid2, kid3, mum, ex = (model.new_person(given_names=g) for g in ("Dad", "Kid1", "Kid2", "Kid3", "Mum", "Ex"))
    for p in (dad, kid1, kid2, kid3, mum, ex):
        tree["people"][p["id"]] = p
    solo = tree_ops.find_or_create_family(tree, [dad["id"]])
    tree_ops.add_child(tree, solo["id"], kid1["id"])
    tree_ops.add_child(tree, solo["id"], kid2["id"], "adopted")
    solo["events"].append(model.new_event("MARR", "1990"))
    st.save(tree)
    kids = lambda fam: [(c["person_id"], c["relation"]) for c in fam["children"]]
    # a first partner: the children of the union with an unknown partner are offered, ticked
    page = client.get(f"/people/{dad['id']}").get_data(as_text=True)
    assert all(f'name="child_ids" value="{k["id"]}" checked' in page for k in (kid1, kid2))
    # only some chosen: they move to the new union with their relation; the rest stay
    post(client, f"/people/{dad['id']}/relate", role="partner", existing_id=mum["id"], child_ids=[kid2["id"]])
    tree = st.load()
    new = next(f for f in tree["families"].values() if sorted(f["partners"]) == sorted([dad["id"], mum["id"]]))
    assert kids(new) == [(kid2["id"], "adopted")] and kids(tree["families"][solo["id"]]) == [(kid1["id"], "birth")]
    # with another known partner the children are offered but not ticked
    page = client.get(f"/people/{dad['id']}").get_data(as_text=True)
    assert f'name="child_ids" value="{kid1["id"]}">' in page
    # all children of a union chosen: the partner joins that union, which keeps its events; children of
    # another partnerless union move in and their emptied union goes
    tree = st.load()
    other = model.new_family(partners=[dad["id"]])
    tree["families"][other["id"]] = other
    tree_ops.add_child(tree, other["id"], kid3["id"])
    st.save(tree)
    post(client, f"/people/{dad['id']}/relate", role="partner", existing_id=ex["id"], child_ids=[kid1["id"], kid3["id"]])
    tree = st.load()
    fam = tree["families"][solo["id"]]
    assert fam["partners"] == [dad["id"], ex["id"]] and fam["events"][0]["type"] == "MARR"
    assert kids(fam) == [(kid1["id"], "birth"), (kid3["id"], "birth")] and other["id"] not in tree["families"]


def test_new_partner_without_chosen_children_starts_an_empty_union(app, client):
    tree, gp, p, c = seeded(app)
    solo = tree_ops.find_or_create_family(tree, [c["id"]])
    kid = model.new_person(given_names="Kid")
    tree["people"][kid["id"]] = kid
    tree_ops.add_child(tree, solo["id"], kid["id"])
    storage_of(app).save(tree)
    post(client, f"/people/{c['id']}/relate", role="partner", new_given="Pat")
    tree = storage_of(app).load()
    assert sorted(len(f["children"]) for f in tree_ops.families_as_partner(tree, c["id"])) == [0, 1]
    assert tree["families"][solo["id"]]["partners"] == [c["id"]]


def test_export_page_preselects_focus_person(app, client):
    tree, gp, p, c = seeded(app)
    html = client.get(f"/data?focus={p['id']}").get_data(as_text=True)
    assert html.count(f'value="{p["id"]}" selected') == 3  # report, dates and GEDCOM forms
    assert 'action="/report"' in html and 'action="/gedcom/export"' in html
    assert 'name="fields" value="dates" checked' in html and 'name="fields" value="notes" >' in html


@pytest.mark.parametrize("fmt,mime,magic", [("html", "text/html", b"<!DOCTYPE html>"), ("md", "text/markdown", b"# "),
                                            ("docx", "officedocument", b"PK"), ("pdf", "application/pdf", b"%PDF")])
def test_report_download(app, client, fmt, mime, magic):
    tree, gp, p, c = seeded(app)
    r = client.post("/report", data={"csrf_token": client.tok, "scope": "descendants", "focus": p["id"],
                                     "depth": "", "fields": ["dates", "relatives", "notes"], "format": fmt})
    if r.status_code == 400 and fmt == "pdf":
        pytest.skip("no Unicode font installed")
    assert r.status_code == 200 and mime in r.mimetype and r.data.startswith(magic)
    assert 'mygentree-report-descendants-' in r.headers["Content-Disposition"]


@pytest.mark.parametrize("change", [{"scope": "cousins"}, {"format": "rtf"}, {"fields": "photos"}, {"depth": "-1"},
                                    {"depth": "abc"}])
def test_report_rejects_bad_options(app, client, change):
    tree, gp, p, c = seeded(app)
    data = {"scope": "ancestors", "focus": c["id"], "format": "md", "fields": "dates", **change}
    assert post(client, "/report", **data).status_code == 400


@pytest.mark.parametrize("old", ["/report", "/gedcom/export"])
def test_old_export_urls_redirect_to_data_page(client, old):
    r = client.get(f"{old}?focus=x")
    assert r.status_code == 302 and r.headers["Location"].endswith("/data?focus=x#export")


# ---------- tree options: start person and life status ----------

def test_start_person_sets_home_tree_and_is_cleared_on_delete(app, client):
    tree, gp, p, c = seeded(app)
    assert 'id="tree-stage"' in client.get("/").get_data(as_text=True)
    assert f'<option value="{gp["id"]}" selected' in client.get("/tree").get_data(as_text=True)  # root ancestor
    assert post(client, "/settings", start_person=c["id"], life_status="deceased", date_format="iso").status_code == 302
    assert storage_of(app).load()["start_person"] == c["id"]
    assert f'<option value="{c["id"]}" selected' in client.get("/").get_data(as_text=True)
    post(client, f"/people/{c['id']}/delete")
    assert storage_of(app).load()["start_person"] == ""
    assert f'<option value="{gp["id"]}" selected' in client.get("/tree").get_data(as_text=True)


@pytest.mark.parametrize("data,status", [({"start_person": "nope", "life_status": "both", "date_format": "iso"}, 404),
                                         ({"start_person": "", "life_status": "sometimes", "date_format": "iso"}, 400),
                                         ({"start_person": "", "life_status": "both", "date_format": "roman"}, 400)])
def test_settings_reject_bad_values(app, client, data, status):
    seeded(app)
    assert post(client, "/settings", **data).status_code == status


def test_settings_show_release_date(app, client, monkeypatch):
    import mygentree
    monkeypatch.setattr(mygentree, "__release_date__", "2031-02-03T04:05:06Z")
    html = client.get("/settings").get_data(as_text=True)
    assert "Release date</dt><dd class=\"mono\">2031-02-03 04:05 UTC</dd>" in html


@pytest.mark.parametrize("mode,living_shown,deceased_shown,ribbon_mode", [
    (None, False, True, "deceased"), ("none", False, False, "none"), ("both", True, True, "both")])
def test_life_status_setting(app, client, mode, living_shown, deceased_shown, ribbon_mode):
    tree, gp, p, c = seeded(app)
    gp["events"].append(model.new_event("DEAT", "2001"))
    c["living"] = True
    storage_of(app).save(tree)
    if mode:
        post(client, "/settings", start_person="", life_status=mode, date_format="iso")
    assert ('<span class="pill">deceased</span>' in client.get(f"/people/{gp['id']}").get_data(as_text=True)) == deceased_shown
    child = client.get(f"/people/{c['id']}").get_data(as_text=True)
    assert ('<span class="pill">living</span>' in child) == living_shown
    assert (" – living" in client.get(f"/people/{p['id']}").get_data(as_text=True)) == living_shown
    people = client.get("/people").get_data(as_text=True)
    assert ('<span class="pill">living</span>' in people, '<span class="pill">deceased</span>' in people) == (living_shown, deceased_shown)
    assert f'data-life-status="{ribbon_mode}"' in client.get("/tree").get_data(as_text=True)


def test_profile_event_list_keeps_the_type_apart_from_its_details(app, client):
    tree, gp, p, c = seeded(app)
    gp["events"].append(model.new_event("OCCU", "1900", "Old Mill", description="Senior research engineer"))
    storage_of(app).save(tree)
    html = client.get(f"/people/{gp['id']}").get_data(as_text=True)
    dt, dd = re.search(r"<dt>([^<]*)</dt>\s*<dd>(.*?)</dd>", html[html.index("Occupation") - 10:], re.S).groups()
    assert dt == "Occupation"
    assert re.findall(r'class="(what|mono|place)">([^<]*)', dd) == [
        ("what", "Senior research engineer"), ("mono", "1900"), ("place", "Old Mill")]


def test_validation_report_is_folded_and_grouped(app, client):
    tree, gp, p, c = seeded(app)
    gp["events"].append(model.new_event("BIRT", "sometime"))  # warning: unparseable date
    p["media"].append("missing")  # error: dangling media reference
    storage_of(app).save(tree)
    html = client.get("/settings").get_data(as_text=True)
    assert '<details class="card validation" id="validation" >' in html
    assert '<span class="pill pill-error">1 error</span>' in html and '<span class="pill pill-warning">1 warning</span>' in html
    assert '<details class="issue-group" open>' in html and '<details class="issue-group" >' in html
    dashboard = client.get("/people").get_data(as_text=True)
    assert 'href="/settings?issues=1#validation"' in dashboard
    assert '<details class="card validation" id="validation" open>' in client.get("/settings?issues=1").get_data(as_text=True)


@pytest.mark.parametrize("fmt,mime", [("txt", "text/plain"), ("md", "text/markdown"), ("csv", "text/csv")])
def test_dates_export_download(app, client, fmt, mime):
    tree, gp, p, c = seeded(app)
    r = client.post("/export/dates", data={"csrf_token": client.tok, "scope": "descendants", "focus": p["id"],
                                           "types": ["BIRT", "MARR"], "order": "calendar", "format": fmt})
    assert r.status_code == 200 and mime in r.mimetype
    assert "mygentree-dates-descendants-" in r.headers["Content-Disposition"]
    body = r.get_data(as_text=True)
    assert "1980-03-12" in body and "Chi Ld" in body and "Grand Parent" not in body


def test_date_format_setting(app, client):
    tree, gp, p, c = seeded(app)
    page = client.get(f"/people/{c['id']}").get_data(as_text=True)
    assert "1980-03-12" in page and "12 March 1980" not in page  # default
    assert post(client, "/settings", start_person="", life_status="deceased", date_format="text").status_code == 302
    page = client.get(f"/people/{c['id']}").get_data(as_text=True)
    assert "12 March 1980" in page and "1980-03-12" not in page
    assert storage_of(app).load()["people"][c["id"]]["events"][0]["date"] == "12 MAR 1980"  # stored value untouched


@pytest.mark.parametrize("change", [{"scope": "cousins"}, {"format": "pdf"}, {"order": "random"}, {"types": "OCCU"},
                                    {"types": ""}, {"focus": "nope"}])
def test_dates_export_rejects_bad_options(app, client, change):
    tree, gp, p, c = seeded(app)
    data = {"scope": "ancestors", "focus": c["id"], "format": "txt", "order": "chronological", "types": "BIRT", **change}
    assert post(client, "/export/dates", **data).status_code in (400, 404)


def test_export_page_has_dates_form(client):
    html = client.get("/data").get_data(as_text=True)
    assert 'action="/export/dates"' in html and 'name="types" value="MARR" checked' in html


def test_pull_from_data_repo(app, client, tmp_path):
    import subprocess
    assert b"Pull from data repository" not in client.get("/data").data
    assert client.post("/backup/pull-repo", data={"csrf_token": client.tok}).status_code == 404

    src = tmp_path / "data-repo"
    (src / "portraits").mkdir(parents=True)
    tree, gp, p, c = make_tree()
    (src / "tree.json").write_text(dumps(tree), encoding="utf-8")
    (src / "portraits" / "a.jpg").write_bytes(b"jpg")
    (src / "portraits" / "link.jpg").symlink_to("/etc/passwd")
    (src / "settings.json").write_text('{"life_status": "both"}', encoding="utf-8")
    git = ["git", "-C", str(src), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(src)], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "data"], check=True)

    st = app.extensions["storage"]
    st.save(model.empty_tree())
    app.config.update(DATA_REPO_URL=str(src))
    assert b"Pull from data repository" in client.get("/data").data
    r = client.post("/backup/pull-repo", data={"csrf_token": client.tok}, follow_redirects=True)
    assert r.status_code == 200 and b"Pulled 3 people" in r.data
    assert set(st.load()["people"]) == set(tree["people"])
    assert (st.portrait_dir / "a.jpg").read_bytes() == b"jpg" and not (st.portrait_dir / "link.jpg").exists()
    assert st.load_settings()["life_status"] == "both"
    assert any(b.name.endswith("-pre-pull.json") for b in st.list_backups())

    app.config.update(DATA_REPO_URL=str(tmp_path / "missing"))
    r = client.post("/backup/pull-repo", data={"csrf_token": client.tok})
    assert r.status_code == 400 and b"Could not pull" in r.data


def test_sync_token_is_kept_outside_the_data_folder(app, client, credentials_dir):
    import os
    st = storage_of(app)
    # saved by an older version: in the data folder, or inside the address
    st.save_sync("config", {"url": "https://github.com/you/tree.git", "branch": "", "username": "", "token": "old-tok"})
    assert b"saved" in client.get("/data").data
    assert st.load_sync("config") == {"url": "https://github.com/you/tree.git", "branch": "", "username": ""}
    store = app.extensions["credentials"]
    assert store.path == credentials_dir / "credentials.json" and store.get("https://github.com/you/tree") == "old-tok"
    if os.name != "nt":
        assert credentials_dir.stat().st_mode & 0o777 == 0o700 and store.path.stat().st_mode & 0o777 == 0o600

    post(client, "/sync/settings", url="https://bob:pasted-tok@git.example/bob/tree.git")
    assert st.load_sync("config") == {"url": "https://git.example/bob/tree.git", "branch": "", "username": "bob"}
    assert store.get("https://git.example/bob/tree.git") == "pasted-tok" and store.get("https://github.com/you/tree") == ""
    assert "tok" not in (st.sync_dir / "config.json").read_text()


def test_two_way_sync_with_data_repo(app, client, tmp_path):
    import subprocess
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git_id = ["-c", "user.name=t", "-c", "user.email=t@t"]

    def other_machine(edit):
        work = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True)
        tree = json.loads((work / "tree.json").read_text(encoding="utf-8"))
        edit(tree, work)
        (work / "tree.json").write_text(dumps(tree), encoding="utf-8")
        subprocess.run(["git", "-C", str(work), *git_id, "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(work), *git_id, "commit", "-qm", "edit"], check=True)
        subprocess.run(["git", "-C", str(work), "push", "-q"], check=True)
        subprocess.run(["rm", "-rf", str(work)], check=True)

    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    (st.portrait_dir / "p.jpg").write_bytes(b"jpg")
    tree["people"][p["id"]]["portrait"] = "p.jpg"
    st.save(tree)
    assert b'action="/sync"' not in client.get("/data").data
    assert post(client, "/sync/settings", url=str(bare), token="secret-token").status_code == 302
    page = client.get("/data").get_data(as_text=True)
    assert 'action="/sync"' in page and "secret-token" not in page
    post(client, "/sync/settings", url=str(bare), branch="")  # token left empty: the saved one is kept
    assert "token" not in st.load_sync("config") and "secret-token" not in "".join(
        f.read_text(errors="replace") for f in st.data_dir.rglob("*") if f.is_file())
    store = app.extensions["credentials"]
    assert store.get(str(bare)) == "secret-token"

    # first sync into the empty repository uploads this tree and its portrait
    r = client.post("/sync", data={"csrf_token": client.tok}, follow_redirects=True)
    assert r.status_code == 200 and b"Synchronized" in r.data

    # elsewhere: another detail of the same person, a new portrait and a new person
    newcomer = model.new_person(given_names="Remote", surname="Newcomer", portrait="n.jpg")

    def remote_edit(t, work):
        t["people"][p["id"]]["notes"] = "from elsewhere"
        t["people"][newcomer["id"]] = newcomer
        (work / "portraits" / "n.jpg").write_bytes(b"new")
    other_machine(remote_edit)
    local = st.load()
    local["people"][p["id"]]["surname"] = "Here"
    st.save(local)
    r = client.post("/sync", data={"csrf_token": client.tok}, follow_redirects=True)
    assert b"Synchronized: 2 records updated here, 1 sent" in r.data
    person = st.load()["people"][p["id"]]
    assert person["surname"] == "Here" and person["notes"] == "from elsewhere"
    assert (st.portrait_dir / "n.jpg").read_bytes() == b"new"
    assert any(b.name.endswith("-pre-sync.json") for b in st.list_backups())
    pushed = subprocess.run(["git", f"--git-dir={bare}", "show", "HEAD:tree.json"], capture_output=True, text=True, check=True).stdout
    assert json.loads(pushed)["people"][p["id"]]["surname"] == "Here"
    r = client.post("/sync", data={"csrf_token": client.tok}, follow_redirects=True)
    assert b"Everything was already in sync" in r.data

    # the same detail changed in both places: the user picks
    other_machine(lambda t, work: t["people"][c["id"]].update(given_names="Theirs"))
    local = st.load()
    local["people"][c["id"]]["given_names"] = "Mine"
    st.save(local)
    r = client.post("/sync", data={"csrf_token": client.tok})
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Choose which version to keep" in page and "Theirs" in page
    assert st.load()["people"][c["id"]]["given_names"] == "Mine"  # nothing saved yet
    choice = re.search(r'name="(choice-[0-9a-f]+)" value="remote"', page).group(1)
    r = client.post("/sync", data={"csrf_token": client.tok, choice: "remote"}, follow_redirects=True)
    assert b"Synchronized" in r.data and st.load()["people"][c["id"]]["given_names"] == "Theirs"

    post(client, "/sync/settings", url="https://elsewhere.example/r.git")  # another server never gets the token
    assert store.get("https://elsewhere.example/r.git") == "" and store.get(str(bare)) == ""
    post(client, "/sync/settings", url="https://elsewhere.example/r.git", token="other-token")
    assert store.get("https://ELSEWHERE.example/r/") == "other-token"
    assert post(client, "/sync/disconnect").status_code == 302
    assert store.get("https://elsewhere.example/r.git") == ""
    assert not (st.sync_dir / "config.json").exists() and b'action="/sync"' not in client.get("/data").data


def test_tree_page_has_the_card_menu_and_relate_dialog(app, client):
    tree, gp, p, c = seeded(app)
    page = client.get(f"/tree?focus={p['id']}").get_data(as_text=True)
    for act in ("open", "edit", "focus", "parent", "partner", "child", "sibling", "delete"):
        assert f'data-act="{act}"' in page
    assert 'id="relate-dialog"' in page and 'data-action="/people/PID/relate"' in page and 'name="existing_id"' in page
    assert 'data-delete-url="/people/PID/delete"' in page and "right-click it for actions" in page
    graph = json.loads(re.search(r'id="tree-data">(.*?)</script>', page, re.S).group(1))["graph"]
    assert graph["people"][c["id"]]["surname"] == "Ld"  # prefilled for a new child or sibling


def test_relatives_added_from_the_tree_menu(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    back = f"/tree?focus={p['id']}#sel={c['id']}"
    r = post(client, f"/people/{c['id']}/relate", role="sibling", new_given="Sib", new_sex="F", back=back)
    assert r.status_code == 302 and r.headers["Location"] == back
    t = st.load()
    sib = next(x for x in t["people"].values() if x["given_names"] == "Sib")
    assert tree_ops.parents_of(t, sib["id"]) == [(p["id"], "birth")]

    # no parents yet: a union without partners holds the two siblings; a foreign back is ignored
    r = post(client, f"/people/{gp['id']}/relate", role="sibling", new_given="Great", back="https://evil.example/")
    assert r.headers["Location"] == f"/people/{gp['id']}"
    fam = tree_ops.families_as_child(st.load(), gp["id"])[0]
    assert fam["partners"] == [] and len(fam["children"]) == 2

    # a second parent joins the union that has one; "new" starts a separate one
    post(client, f"/people/{p['id']}/relate", role="parent", new_given="Second", new_sex="F")
    fams = tree_ops.families_as_child(st.load(), p["id"])
    assert len(fams) == 1 and len(fams[0]["partners"]) == 2
    post(client, f"/people/{c['id']}/relate", role="parent", family_id="new", new_given="Birth", new_sex="M")
    assert len(tree_ops.families_as_child(st.load(), c["id"])) == 2


def test_edit_and_delete_started_in_the_tree_return_there(app, client):
    from urllib.parse import quote
    tree, gp, p, c = seeded(app)
    back = f"/tree?focus={p['id']}#sel={c['id']}"
    page = client.get(f"/people/{c['id']}/edit?back={quote(back)}", follow_redirects=True).get_data(as_text=True)
    assert f'name="back" value="{back}"' in page
    r = post(client, f"/people/{c['id']}/edit", given_names="Chi", surname="Ld", sex="M", back=back)
    assert r.headers["Location"] == back
    tree_url = f"/tree?focus={p['id']}"
    page = client.get(f"/people/{c['id']}/delete?back={quote(tree_url)}").get_data(as_text=True)
    assert f'href="{tree_url}"' in page
    r = post(client, f"/people/{c['id']}/delete?back={quote(tree_url)}")
    assert r.headers["Location"] == tree_url and c["id"] not in storage_of(app).load()["people"]


def test_creating_a_likely_duplicate_asks_first(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    count = len(tree["people"])
    form = dict(given_names="Chi", surname="Ld", status="living", **{"ev-0-type": "BIRT", "ev-0-date": "1980"})
    r = post(client, "/people/new", **form)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "Did you mean" in html and f'/people/{c["id"]}"' in html and 'name="create_anyway"' in html
    assert len(st.load()["people"]) == count
    assert post(client, "/people/new", **dict(form, **{"ev-0-date": "1975"})).status_code == 302  # another birth year
    assert post(client, "/people/new", **form, create_anyway="1").status_code == 302
    assert len(st.load()["people"]) == count + 2

    # relate form: the radios pick the existing person or confirm the new one
    rel = dict(role="child", relation="birth", new_given="Chi", new_surname="Ld")
    r = post(client, f"/people/{gp['id']}/relate", **rel)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and f'name="dup_choice" value="{c["id"]}"' in html and 'value="Chi"' in html
    assert len(st.load()["people"]) == count + 2
    r = post(client, f"/people/{gp['id']}/relate", **rel, dup_choice=c["id"])
    assert r.status_code == 302 and len(st.load()["people"]) == count + 2
    assert any(ch[0] == c["id"] for ch in tree_ops.children_of(st.load(), gp["id"]))
    post(client, f"/people/{p['id']}/relate", **rel, dup_choice="new")
    assert len(st.load()["people"]) == count + 3


def test_union_edited_in_place_on_the_profile(app, client):
    tree, gp, p, c = seeded(app)
    st = storage_of(app)
    fid = next(f for f in tree["families"] if c["id"] in [ch["person_id"] for ch in tree["families"][f]["children"]])
    html = client.get(f"/people/{p['id']}").get_data(as_text=True)
    form = re.search(r'<details class="add-rel union-edit edit-only" id="union-' + fid + r'">.*?</details>', html, re.S).group(0)
    assert f'action="/families/{fid}/edit"' in form and f'name="rel-{c["id"]}"' in form and 'name="ev-0-type"' in form
    assert f'value="/people/{p["id"]}#union-{fid}"' in form
    child_html = client.get(f"/people/{c['id']}").get_data(as_text=True)
    assert f'id="union-{fid}"' in child_html and "Edit parents&#39; union" in child_html

    r = post(client, f"/families/{fid}/edit", back=f"/people/{p['id']}#union-{fid}", notes="Wed in spring",
             **{"ev-0-type": "MARR", "ev-0-date": "около 1975", f"rel-{c['id']}": "adopted"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/people/{p['id']}#union-{fid}")
    fam = st.load()["families"][fid]
    assert fam["notes"] == "Wed in spring" and fam["events"][0]["date"] == "ABT 1975"
    assert [ch["relation"] for ch in fam["children"] if ch["person_id"] == c["id"]] == ["adopted"]
    assert post(client, f"/families/{fid}/edit", back="https://evil.com").headers["Location"].endswith(f"/families/{fid}/edit")

    # the union's own page keeps working and offers the way back
    html = client.get(f"/families/{fid}/edit?back=/people/{c['id']}").get_data(as_text=True)
    assert f'name="back" value="/people/{c["id"]}"' in html and f'href="/people/{c["id"]}">Back<' in html
    assert f'/families/{fid}/edit?back=/people/{c["id"]}' in html.replace("%2F", "/")  # its own forms keep the way back
    assert f'href="/people/{p["id"]}">Back to Par Ent' in html
    html = client.get(f"/families/{fid}/edit?back=//evil.com").get_data(as_text=True)
    assert "evil.com" not in html
