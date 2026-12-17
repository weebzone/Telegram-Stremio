import asyncio
import inspect
import os
import random
import sys
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("DATABASE", "mongodb://localhost:27017/track,mongodb://localhost:27017/store")
os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "test")
os.environ.setdefault("BOT_TOKEN", "1:test")
os.environ.setdefault("OWNER_ID", "1000")

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.responses import Response
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient
from pyrogram.errors import FloodWait, SessionRevoked, UserIsBlocked, UserNotParticipant
from starlette.middleware.sessions import SessionMiddleware

import Backend
from Backend.fastapi.routes import api_routes, stream_routes, stremio_routes, template_routes
from Backend.fastapi.security import credentials
from Backend.fastapi.security.credentials import require_auth
from Backend.fastapi.security.tokens import verify_token
from Backend.helper import auto_catalog, global_search, pyro, scan_manager, stream_sig, subscription_task_manager
from Backend.helper import database as database_module
from Backend.helper.database import Database, iter_docs_snapshot
from Backend.helper.encrypt import decode_string, encode_string
from Backend.helper.passwords import hash_password
from Backend.helper.settings_manager import Settings, SettingsManager

TOKEN = "tok-abc"
LIBRARY_CHAT = 1234567890
BASE = "https://example.test"


def run(coro):
    return asyncio.run(coro)


def enc(payload) -> str:
    return run(encode_string(payload))


def _settings(**extra) -> Settings:
    data = {
        "session_secret": "test-secret",
        "auth_channels": [f"-100{LIBRARY_CHAT}"],
        "manual_channels": [],
        "anime_channels": [],
        "base_url": BASE,
        "cf_stream_mode": "off",
        "admin_password": hash_password("strong-pass"),
    }
    data.update(extra)
    return Settings(data)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings())
    monkeypatch.setattr(database_module, "invalidate_webdav_cache", lambda: None)
    monkeypatch.setattr(scan_manager, "invalidate_webdav_cache", lambda: None)
    credentials._default_pw_cache.clear()
    stream_sig._known_ids.clear()


def _mock_db(storages: int = 1) -> Database:
    client = AsyncMongoMockClient()
    d = Database()
    d.dbs = {"tracking": client["track"]}
    for i in range(1, storages + 1):
        d.dbs[f"storage_{i}"] = client[f"s{i}"]
    d.current_db_index = storages
    return d


# ─────────────────────────────────────────────────────────────────────────────
# 1. default admin/admin must be changed before the panel unlocks
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def admin_app(monkeypatch):
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="x")

    @app.post("/login")
    async def _login(request: Request):
        form = await request.form()
        return await template_routes.login_post(request, form["username"], form["password"])

    @app.get("/api/admin/media")
    async def _media(_: bool = Depends(require_auth)):
        return {"ok": True}

    @app.get("/admin/dashboard")
    async def _dash(_: bool = Depends(require_auth)):
        return {"page": "dashboard"}

    @app.get("/admin/settings")
    async def _settings_page(_: bool = Depends(require_auth)):
        return {"page": "settings"}

    @app.get("/api/admin/settings")
    async def _get_settings(_: bool = Depends(require_auth)):
        return {"settings": {}}

    @app.put("/api/admin/settings")
    async def _put_settings(payload: dict, _: bool = Depends(require_auth)):
        return await api_routes.update_settings_api(payload)

    @app.get("/stream/stats")
    async def _stats(_: bool = Depends(require_auth)):
        return {"ok": True}

    async def fake_update(db, payload):
        SettingsManager._current = Settings({**SettingsManager.current().to_dict(), **payload})
        return {}

    monkeypatch.setattr(api_routes.SettingsManager, "update", fake_update)
    template_routes._FAILED_LOGINS.clear()
    return TestClient(app)


def _login(client, password):
    return client.post("/login", data={"username": "admin", "password": password}, follow_redirects=False)


def test_default_password_forces_change(admin_app, monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings(admin_password=hash_password("admin")))

    r = _login(admin_app, "admin")
    assert r.status_code == 302
    assert r.headers["location"] == credentials.CHANGE_PASSWORD_URL

    #----- Locked: JSON APIs 403, pages redirect to settings
    r = admin_app.get("/api/admin/media")
    assert r.status_code == 403
    assert r.json() == {"detail": "Change the default admin password first"}
    assert admin_app.get("/stream/stats").status_code == 403
    r = admin_app.get("/admin/dashboard", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == credentials.CHANGE_PASSWORD_URL

    #----- Settings page + GET settings still work
    assert admin_app.get("/admin/settings").status_code == 200
    assert admin_app.get("/api/admin/settings").status_code == 200

    #----- Saving without a real new password is refused
    for pw in ("", "   ", "admin"):
        r = admin_app.put("/api/admin/settings", json={"admin_password": pw})
        assert r.status_code == 403, pw
    assert admin_app.get("/api/admin/media").status_code == 403

    #----- Change it: everything unlocks for the same session
    r = admin_app.put("/api/admin/settings", json={"admin_password": "n3w-pass"})
    assert r.status_code == 200
    assert admin_app.get("/api/admin/media").status_code == 200
    assert admin_app.get("/admin/dashboard").status_code == 200
    assert credentials.verify_credentials("admin", "n3w-pass")
    assert not credentials.verify_credentials("admin", "admin")


def test_legacy_plaintext_default_also_locked(admin_app, monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings(admin_password="admin"))
    assert _login(admin_app, "admin").status_code == 302
    assert admin_app.get("/api/admin/media").status_code == 403


def test_non_default_password_unaffected(admin_app):
    r = _login(admin_app, "strong-pass")
    assert r.status_code == 302 and r.headers["location"] == "/"
    assert admin_app.get("/api/admin/media").status_code == 200
    assert admin_app.get("/admin/dashboard").status_code == 200
    #----- Settings save without a password change still works
    assert admin_app.put("/api/admin/settings", json={"admin_password": ""}).status_code == 200
    assert admin_app.get("/api/admin/media").status_code == 200


def test_default_password_check_is_cached(monkeypatch):
    calls = []
    real = credentials.verify_password

    def counting(pw, stored):
        calls.append(1)
        return real(pw, stored)

    monkeypatch.setattr(credentials, "verify_password", counting)
    for _ in range(5):
        assert credentials.uses_default_password() is False
    assert len(calls) == 1
    monkeypatch.setattr(SettingsManager, "_current", _settings(admin_password=hash_password("admin")))
    assert credentials.uses_default_password() is True
    assert len(calls) == 2


def test_settings_template_shows_notice():
    html = open(os.path.join(ROOT, "Backend", "fastapi", "templates", "settings.html"), encoding="utf-8").read()
    assert "{% if must_change_password %}" in html
    assert "default-password-notice" in html
    assert '"must_change_password": uses_default_password()' in inspect.getsource(template_routes.settings_page)


# ─────────────────────────────────────────────────────────────────────────────
# 2. addon-config / own-bots need an active token
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def addon_client(monkeypatch):
    state = {"token": {"token": TOKEN, "subscription_expired": False, "limit_exceeded": None}, "saved": [], "verified": 0, "disabled": 0}

    async def fake_verify(token):
        if token != TOKEN:
            from fastapi import HTTPException
            raise HTTPException(status_code=401, detail="Invalid or expired API token")
        return dict(state["token"])

    async def get_api_token(token):
        return {"token": TOKEN} if token == TOKEN else None

    async def set_token_config(token, config):
        state["saved"].append(config)
        return True

    async def ob_verify(doc, channel, keep, add):
        state["verified"] += 1
        return {"ok": True, "checks": []}

    async def ob_disable(doc):
        state["disabled"] += 1

    async def catalogs(doc):
        return []

    monkeypatch.setattr(stremio_routes, "verify_token", fake_verify)
    monkeypatch.setattr(stremio_routes, "db", SimpleNamespace(get_api_token=get_api_token, set_token_config=set_token_config))
    monkeypatch.setattr(stremio_routes, "_addon_catalogs_for_token", catalogs)
    monkeypatch.setattr(stremio_routes.own_bots, "verify", ob_verify)
    monkeypatch.setattr(stremio_routes.own_bots, "disable", ob_disable)
    monkeypatch.setattr(stremio_routes.own_bots, "addon_view", lambda doc: {})
    stremio_routes._own_bots_attempts.clear()

    app = FastAPI()
    app.include_router(stremio_routes.router)
    c = TestClient(app)
    c.state = state
    return c


def test_addon_config_save_refuses_expired_or_limited(addon_client):
    url = f"/stremio/{TOKEN}/addon-config"
    assert addon_client.post(url, json={"quality_sort": "asc"}).status_code == 200
    assert len(addon_client.state["saved"]) == 1

    addon_client.state["token"]["subscription_expired"] = True
    assert addon_client.post(url, json={}).status_code == 403
    addon_client.state["token"]["subscription_expired"] = False
    addon_client.state["token"]["limit_exceeded"] = "daily"
    assert addon_client.post(url, json={}).status_code == 403
    assert len(addon_client.state["saved"]) == 1

    #----- Reading config stays allowed for any existing token
    assert addon_client.get(url).status_code == 200
    assert addon_client.post("/stremio/nope/addon-config", json={}).status_code == 404


def test_own_bots_post_refuses_expired_delete_allowed(addon_client):
    url = f"/stremio/{TOKEN}/own-bots"
    addon_client.state["token"]["subscription_expired"] = True
    assert addon_client.post(url, json={"channel": "-1001"}).status_code == 403
    assert addon_client.state["verified"] == 0
    assert addon_client.delete(url).status_code == 200
    assert addon_client.state["disabled"] == 1


def test_own_bots_rate_limited(addon_client):
    url = f"/stremio/{TOKEN}/own-bots"
    for _ in range(stremio_routes._OWN_BOTS_MAX):
        assert addon_client.post(url, json={"channel": "-1001"}).status_code == 200
    assert addon_client.post(url, json={"channel": "-1001"}).status_code == 429
    assert addon_client.state["verified"] == stremio_routes._OWN_BOTS_MAX
    #----- Window expiry frees the slot
    stremio_routes._own_bots_attempts[TOKEN] = [time.time() - stremio_routes._OWN_BOTS_WINDOW - 1] * 5
    assert addon_client.post(url, json={"channel": "-1001"}).status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# 3. subtitles follow title visibility
# ─────────────────────────────────────────────────────────────────────────────
def test_subtitles_respect_visibility(monkeypatch):
    vis = {"doc": {"visibility": "owner", "allowed_tokens": []}}

    async def media_details(**kwargs):
        return vis["doc"]

    async def subs_for(imdb_id, media_type, season, episode):
        return [{"name": "a.srt", "lang_code": "en", "lang_label": "English", "chat_id": 1, "msg_id": 2,
                 "imdb_id": imdb_id}]

    async def fake_verify(token: str):
        return {"token": TOKEN, "is_admin": False}

    monkeypatch.setattr(stremio_routes.db, "get_media_details", media_details)
    monkeypatch.setattr(stremio_routes, "get_subtitles_for", subs_for)
    monkeypatch.setattr(stremio_routes, "stremio_subtitle_entries", lambda subs, token, base: [{"id": "x"}])
    app = FastAPI()
    app.include_router(stremio_routes.router)
    app.dependency_overrides[verify_token] = fake_verify
    c = TestClient(app)

    url = f"/stremio/{TOKEN}/subtitles/series/tt0000001:1:2.json"
    assert c.get(url).json() == {"subtitles": []}
    vis["doc"] = {"visibility": "tokens", "allowed_tokens": ["other"]}
    assert c.get(url).json() == {"subtitles": []}
    vis["doc"] = {"visibility": "tokens", "allowed_tokens": [TOKEN]}
    assert c.get(url).json()["subtitles"]
    vis["doc"] = {"visibility": "public"}
    assert c.get(url).json()["subtitles"]
    vis["doc"] = None
    assert c.get(url).json()["subtitles"]


# ─────────────────────────────────────────────────────────────────────────────
# 4. unsigned ids must be quality ids stored in the library
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def library(monkeypatch):
    d = _mock_db(2)
    movie_id = enc({"chat_id": LIBRARY_CHAT, "msg_id": 10})
    ep_id = enc({"parts": [{"chat_id": LIBRARY_CHAT, "msg_id": 20}, {"chat_id": LIBRARY_CHAT, "msg_id": 21}]})

    async def seed():
        await d.dbs["storage_1"]["movie"].insert_one({"tmdb_id": 1, "telegram": [{"id": movie_id}]})
        await d.dbs["storage_2"]["tv"].insert_one({"tmdb_id": 2, "seasons": [{"season_number": 1, "episodes": [
            {"episode_number": 1, "telegram": [{"id": ep_id}]}]}]})
    run(seed())

    calls = []
    real = d.stream_id_exists

    async def counting(stream_id):
        calls.append(stream_id)
        return await real(stream_id)

    d.stream_id_exists = counting
    monkeypatch.setattr(Backend, "db", d)
    return SimpleNamespace(db=d, movie_id=movie_id, ep_id=ep_id, calls=calls)


def test_stored_ids_allowed_forged_rejected(library):
    async def go():
        assert await stream_sig.unsigned_id_allowed(library.movie_id, await decode_string(library.movie_id))
        assert await stream_sig.unsigned_id_allowed(library.ep_id, await decode_string(library.ep_id))
        forged = await encode_string({"chat_id": LIBRARY_CHAT, "msg_id": 17})
        assert not await stream_sig.unsigned_id_allowed(forged, await decode_string(forged))
        #----- Global ids stay rejected even if somehow stored
        glob = await encode_string({"global": True, "chat_id": LIBRARY_CHAT, "msg_id": 10})
        await library.db.dbs["storage_1"]["movie"].insert_one({"telegram": [{"id": glob}]})
        assert not await stream_sig.unsigned_id_allowed(glob, await decode_string(glob))
    run(go())


def test_stored_id_cache(library, monkeypatch):
    async def go():
        decoded = await decode_string(library.movie_id)
        for _ in range(5):
            assert await stream_sig.unsigned_id_allowed(library.movie_id, decoded)
        assert library.calls.count(library.movie_id) == 1

        forged = await encode_string({"chat_id": LIBRARY_CHAT, "msg_id": 99})
        fdec = await decode_string(forged)
        for _ in range(3):
            assert not await stream_sig.unsigned_id_allowed(forged, fdec)
        assert library.calls.count(forged) == 1
        #----- Negative entries expire sooner than positive ones
        assert stream_sig._known_ids[forged][1] - time.time() <= stream_sig._UNKNOWN_TTL
        assert stream_sig._known_ids[library.movie_id][1] - time.time() > stream_sig._UNKNOWN_TTL
    run(go())


def test_db_error_is_not_cached(monkeypatch):
    async def boom(stream_id):
        raise RuntimeError("mongo down")
    monkeypatch.setattr(Backend, "db", SimpleNamespace(stream_id_exists=boom))
    sid = enc({"chat_id": LIBRARY_CHAT, "msg_id": 3})
    assert not run(stream_sig.unsigned_id_allowed(sid, {"chat_id": LIBRARY_CHAT, "msg_id": 3}))
    assert sid not in stream_sig._known_ids


@pytest.fixture
def dl_client(monkeypatch, library):
    async def fake_verify(token: str):
        return {}

    async def ok(**kwargs):
        return Response("ok")

    async def noop(*a, **k):
        return None

    for name in ("media_streamer", "virtual_media_streamer", "global_media_streamer",
                 "global_virtual_media_streamer", "global_zip_media_streamer", "db_zip_media_streamer"):
        monkeypatch.setattr(stream_routes, name, ok)
    monkeypatch.setattr(stream_routes, "record_stream_start", noop)
    app = FastAPI()
    app.include_router(stream_routes.router)
    app.dependency_overrides[verify_token] = fake_verify
    return TestClient(app)


def test_dl_route_unsigned_and_signed(dl_client, library):
    assert dl_client.get(f"/dl/{TOKEN}/{library.movie_id}/v.mkv").status_code == 200
    assert dl_client.get(f"/dl/{TOKEN}/{library.ep_id}/v.mkv").status_code == 200
    forged = enc({"chat_id": LIBRARY_CHAT, "msg_id": 17})
    assert dl_client.get(f"/dl/{TOKEN}/{forged}/v.mkv").status_code == 403
    #----- Signature is the authority: a signed id streams even if not stored
    sig = stream_sig.sign_stream(TOKEN, forged)
    assert dl_client.get(f"/dl/{TOKEN}/{forged}/v.mkv?sig={sig}").status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# 5. approve_payment is atomic
# ─────────────────────────────────────────────────────────────────────────────
def test_concurrent_approve_extends_once():
    d = _mock_db()

    async def go():
        now = datetime.utcnow()
        await d.dbs["tracking"]["users"].insert_one({
            "_id": 7, "subscription_expiry": now + timedelta(days=5), "subscription_status": "active",
            "pending_payment": {"duration": 30, "price": 1, "msg_id": 1, "date": now},
        })
        results = await asyncio.gather(d.approve_payment(7), d.approve_payment(7))
        assert sum(1 for r in results if r) == 1
        user = await d.get_user(7)
        assert "pending_payment" not in user
        delta = user["subscription_expiry"] - now
        assert timedelta(days=34, hours=23) < delta < timedelta(days=35, hours=1)
        assert await d.approve_payment(7) is None

    run(go())


def test_approve_expired_user_starts_from_now():
    d = _mock_db()

    async def go():
        now = datetime.utcnow()
        await d.dbs["tracking"]["users"].insert_one({
            "_id": 8, "subscription_expiry": now - timedelta(days=50),
            "pending_payment": {"duration": 7, "msg_id": 1, "date": now},
        })
        user = await d.approve_payment(8)
        assert user["subscription_status"] == "active"
        assert timedelta(days=6, hours=23) < user["subscription_expiry"] - now < timedelta(days=7, hours=1)

    run(go())


# ─────────────────────────────────────────────────────────────────────────────
# 6. duplicate cleanup keeps the newest, never a whole group
# ─────────────────────────────────────────────────────────────────────────────
def _dup_manager(deleted):
    async def delete(stream_id, delete_file=False):
        deleted.append(stream_id)
        return True

    dm = scan_manager.DuplicateManager()
    dm.bind_db(SimpleNamespace(delete_media_by_stream_id=delete))
    return dm


def test_delete_all_keeps_newest_with_shuffled_order():
    deleted = []
    dm = _dup_manager(deleted)
    ids = {m: enc({"chat_id": LIBRARY_CHAT, "msg_id": m}) for m in (10, 20, 30, 40)}
    split_new = enc({"parts": [{"chat_id": LIBRARY_CHAT, "msg_id": 500}, {"chat_id": LIBRARY_CHAT, "msg_id": 501}]})
    entries = [{"id": ids[m]} for m in (10, 20, 30, 40)]
    random.Random(4).shuffle(entries)
    if entries[-1]["id"] == ids[40]:
        entries.reverse()
    group2 = [{"id": split_new}, {"id": ids[10] + "x"}]
    dm.state["groups"] = [{"group_id": 1, "entries": entries}, {"group_id": 2, "entries": group2}]

    async def go():
        res = await dm.purge(delete_all=True)
        assert res["ok"]
        await dm._purge_task
    run(go())

    assert set(deleted) == {ids[10], ids[20], ids[30], ids[10] + "x"}
    assert ids[40] not in deleted and split_new not in deleted


def test_explicit_full_group_selection_spares_newest():
    deleted = []
    dm = _dup_manager(deleted)
    a, b = enc({"chat_id": 1, "msg_id": 5}), enc({"chat_id": 1, "msg_id": 9})
    dm.state["groups"] = [{"group_id": 1, "entries": [{"id": b}, {"id": a}]}]

    async def go():
        await dm.purge(stream_ids=[a, b])
        await dm._purge_task
    run(go())
    assert deleted == [a]

    #----- Partial selection is honoured as-is
    deleted.clear()
    dm.state["groups"] = [{"group_id": 1, "entries": [{"id": b}, {"id": a}]}]

    async def go2():
        await dm.purge(stream_ids=[b])
        await dm._purge_task
    run(go2())
    assert deleted == [b]


# ─────────────────────────────────────────────────────────────────────────────
# 7. self-hosted thumbnails, no tmpfiles
# ─────────────────────────────────────────────────────────────────────────────
def _thumb_msg():
    return SimpleNamespace(video=SimpleNamespace(thumbs=["t"]), document=None)


def test_thumb_url_self_hosted_with_base_url(monkeypatch):
    async def no_upload(client, message):
        raise AssertionError("must not upload when base_url is set")
    monkeypatch.setattr(pyro, "upload_message_thumb_to_host", no_upload)
    sid = enc({"chat_id": LIBRARY_CHAT, "msg_id": 3})
    assert run(pyro.resolve_video_thumb_url(object(), _thumb_msg(), sid)) == f"{BASE}/thumb/{sid}"

    meta = {"media_type": "tv"}
    run(pyro.apply_video_thumb_to_metadata(meta, _thumb_msg(), sid, object()))
    assert meta["episode_backdrop"] == f"{BASE}/thumb/{sid}"


def test_thumb_url_without_base_url_uploads(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings(base_url=""))

    async def upload(client, message):
        return "https://i.imgur.com/x.jpg"
    monkeypatch.setattr(pyro, "upload_message_thumb_to_host", upload)
    assert run(pyro.resolve_video_thumb_url(object(), _thumb_msg(), "abc")) == "https://i.imgur.com/x.jpg"

    async def fail(client, message):
        return None
    monkeypatch.setattr(pyro, "upload_message_thumb_to_host", fail)
    assert run(pyro.resolve_video_thumb_url(object(), _thumb_msg(), "abc")) == "/thumb/abc"
    assert "tmpfiles" not in inspect.getsource(pyro.upload_bytes_to_host)


def test_tmpfiles_thumbs_replaced_at_read_time():
    single = enc({"chat_id": LIBRARY_CHAT, "msg_id": 3})
    split = enc({"parts": [{"chat_id": LIBRARY_CHAT, "msg_id": 8}, {"chat_id": LIBRARY_CHAT, "msg_id": 9}]})
    first_part = enc({"chat_id": LIBRARY_CHAT, "msg_id": 8})
    dead = "https://tmpfiles.org/dl/123/thumb.jpg"

    assert stremio_routes._abs_media_url(dead) == ""
    assert run(stremio_routes._episode_thumbnail({"episode_backdrop": dead, "telegram": [{"id": single}]})) == f"{BASE}/thumb/{single}"
    assert run(stremio_routes._episode_thumbnail({"episode_backdrop": dead, "telegram": [{"id": split}]})) == f"{BASE}/thumb/{first_part}"
    assert run(stremio_routes._episode_thumbnail({"episode_backdrop": dead, "telegram": []})) == ""
    assert run(stremio_routes._episode_thumbnail({"episode_backdrop": "https://img/x.jpg"})) == "https://img/x.jpg"
    assert run(stremio_routes._episode_thumbnail({"episode_backdrop": f"/thumb/{single}"})) == f"{BASE}/thumb/{single}"


# ─────────────────────────────────────────────────────────────────────────────
# 8. one bad message does not stop the scan
# ─────────────────────────────────────────────────────────────────────────────
def test_process_message_isolated(monkeypatch):
    sm = scan_manager.ScanManager()
    sm.state["counters"] = sm._blank_counters()

    def skip(message):
        if message.id == 2:
            raise RuntimeError("boom")
        return True

    monkeypatch.setattr(scan_manager, "is_skip_channel", skip)
    msgs = [SimpleNamespace(id=i) for i in (1, 2, 3)]

    async def go():
        await asyncio.gather(*(sm._process_message(None, m, -1001) for m in msgs))
    run(go())
    assert sm.state["counters"]["errors"] == 1
    assert sm.state["counters"]["skipped_meta"] == 2


# ─────────────────────────────────────────────────────────────────────────────
# 9. probe message is silent and always removed
# ─────────────────────────────────────────────────────────────────────────────
class _ProbeClient:
    def __init__(self, send_errors=(), delete_error=None):
        self.send_errors = list(send_errors)
        self.delete_error = delete_error
        self.sent = []
        self.deleted = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append(kwargs)
        if self.send_errors:
            raise self.send_errors.pop(0)
        return SimpleNamespace(id=77)

    async def delete_messages(self, chat_id, ids):
        self.deleted.append(ids)
        if self.delete_error:
            raise self.delete_error


def test_probe_silent_and_deleted(monkeypatch):
    sm = scan_manager.ScanManager()
    c = _ProbeClient()
    assert run(sm._probe_last_message_id(c, -1001)) == 77
    assert c.sent == [{"disable_notification": True}]
    assert c.deleted == [77]

    c = _ProbeClient(delete_error=RuntimeError("no rights"))
    assert run(sm._probe_last_message_id(c, -1001)) == 77
    assert c.deleted == [77]

    async def fast_sleep(_):
        return None
    monkeypatch.setattr(scan_manager.asyncio, "sleep", fast_sleep)
    c = _ProbeClient(send_errors=[FloodWait(value=1)])
    assert run(sm._probe_last_message_id(c, -1001)) == 77
    assert all(k == {"disable_notification": True} for k in c.sent) and c.deleted == [77]

    c = _ProbeClient(send_errors=[FloodWait(value=1), RuntimeError("x")])
    assert run(sm._probe_last_message_id(c, -1001)) is None
    assert c.deleted == []


# ─────────────────────────────────────────────────────────────────────────────
# 10/11. rescan purge handles split/zip ids; snapshots instead of live cursors
# ─────────────────────────────────────────────────────────────────────────────
def test_purge_channel_handles_parts_and_zip():
    d = _mock_db()
    ch, other = 111, 222
    single = enc({"chat_id": ch, "msg_id": 1})
    parts = enc({"parts": [{"chat_id": ch, "msg_id": 2}, {"chat_id": ch, "msg_id": 3}]})
    zipped = enc({"parts": [{"chat_id": ch, "msg_id": 4}], "zip": True})
    mixed = enc({"parts": [{"chat_id": other, "msg_id": 5}, {"chat_id": ch, "msg_id": 6}]})
    keep = enc({"chat_id": other, "msg_id": 7})
    keep_parts = enc({"parts": [{"chat_id": other, "msg_id": 8}]})

    async def go():
        s = d.dbs["storage_1"]
        await s["movie"].insert_one({"_id": 1, "telegram": [{"id": i} for i in (single, parts, zipped, mixed, keep, keep_parts)]})
        await s["movie"].insert_one({"_id": 2, "telegram": [{"id": zipped}]})
        await s["tv"].insert_one({"_id": 3, "seasons": [{"season_number": 1, "episodes": [
            {"episode_number": 1, "telegram": [{"id": parts}]},
            {"episode_number": 2, "telegram": [{"id": keep}, {"id": zipped}]},
        ]}]})
        await s["tv"].insert_one({"_id": 4, "seasons": [{"season_number": 1, "episodes": [
            {"episode_number": 1, "telegram": [{"id": parts}]}]}]})

        sm = scan_manager.ScanManager()
        sm.bind_db(d)
        purged = await sm._purge_channel_entries(ch)
        assert purged == 4 + 1 + 2 + 1

        movie = await s["movie"].find_one({"_id": 1})
        assert [q["id"] for q in movie["telegram"]] == [keep, keep_parts]
        assert await s["movie"].find_one({"_id": 2}) is None
        tv = await s["tv"].find_one({"_id": 3})
        eps = tv["seasons"][0]["episodes"]
        assert len(eps) == 1 and eps[0]["telegram"] == [{"id": keep}]
        assert await s["tv"].find_one({"_id": 4}) is None

    run(go())


def test_iter_docs_snapshot_batches():
    d = _mock_db()
    col = d.dbs["storage_1"]["movie"]

    async def go():
        await col.insert_many([{"_id": i, "tmdb_id": i, "big": "x" * 10} for i in range(250)])
        await col.insert_one({"_id": 999})
        seen = [doc async for doc in iter_docs_snapshot(col, {"tmdb_id": {"$exists": True}}, {"tmdb_id": 1}, batch=100)]
        assert sorted(doc["_id"] for doc in seen) == list(range(250))
        assert all("big" not in doc for doc in seen)

        #----- Docs deleted while iterating are skipped, not an error
        out = []
        async for doc in iter_docs_snapshot(col, {"tmdb_id": {"$exists": True}}, batch=100):
            if doc["_id"] == 0:
                await col.delete_many({"_id": {"$gte": 150, "$lt": 999}})
            out.append(doc["_id"])
        assert len(out) == 150

    run(go())


def test_long_scans_use_snapshots():
    assert "iter_docs_snapshot(" in inspect.getsource(auto_catalog._iter_all_media)
    assert "iter_docs_snapshot(" in inspect.getsource(scan_manager.DuplicateManager._run)
    assert "iter_docs_snapshot(" in inspect.getsource(scan_manager.ScanManager._purge_channel_entries)


def test_duplicate_scan_over_snapshot():
    d = _mock_db()
    a, b = enc({"chat_id": 1, "msg_id": 1}), enc({"chat_id": 1, "msg_id": 2})

    async def go():
        q = {"quality": "1080p", "name": "x.mkv", "size": "1 GB"}
        await d.dbs["storage_1"]["movie"].insert_one({"title": "M", "release_year": 2020, "telegram": [{**q, "id": a}, {**q, "id": b}]})
        dm = scan_manager.DuplicateManager()
        dm.bind_db(d)
        await dm._run()
        assert dm.state["status"] == "completed"
        assert dm.state["duplicate_count"] == 1
    run(go())


# ─────────────────────────────────────────────────────────────────────────────
# 12. global search: session errors and FloodWait
# ─────────────────────────────────────────────────────────────────────────────
class _SearchClient:
    def __init__(self, errors):
        self.errors = list(errors)
        self.calls = 0

    def search_messages(self, **kwargs):
        self.calls += 1
        err = self.errors.pop(0) if self.errors else None

        async def gen():
            if err:
                raise err
            if False:
                yield None
        return gen()


@pytest.fixture
def gs(monkeypatch):
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(global_search.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(global_search, "_userbot_session_dead", False)
    monkeypatch.setattr(global_search, "_search_flood_until", 0.0)
    return sleeps


def _search(client):
    return run(global_search._search_channel(client, -1001, "Chan", "q", "Title", None, None))


def test_session_revoked_marks_dead(gs):
    c = _SearchClient([SessionRevoked()])
    assert _search(c) == []
    assert global_search._userbot_session_dead is True


def test_short_flood_wait_retries_once(gs):
    c = _SearchClient([FloodWait(value=3)])
    assert _search(c) == []
    assert gs == [3]
    assert c.calls == 3  # VIDEO (flood) + VIDEO retry + DOCUMENT
    assert not global_search._flood_active()

    #----- A second short wait in the same channel search puts search on cooldown
    c = _SearchClient([FloodWait(value=2), FloodWait(value=2)])
    gs.clear()
    assert _search(c) == []
    assert gs == [2]
    assert global_search._flood_active()


def test_long_flood_wait_sets_cooldown_without_sleeping(gs):
    c = _SearchClient([FloodWait(value=120)])
    t0 = time.time()
    assert _search(c) == []
    assert gs == []
    assert c.calls == 1
    assert global_search._search_flood_until >= t0 + 119
    #----- While cooling down, searches return immediately without touching Telegram
    c2 = _SearchClient([])
    assert _search(c2) == []
    assert c2.calls == 0


# ─────────────────────────────────────────────────────────────────────────────
# 13. subscription checker: permanent errors still mark the user
# ─────────────────────────────────────────────────────────────────────────────
class _SubBot:
    def __init__(self, ban_error=None, send_error=None):
        self.ban_error = ban_error
        self.send_error = send_error
        self.sent = []

    async def ban_chat_member(self, chat_id, user_id):
        if self.ban_error:
            raise self.ban_error

    async def unban_chat_member(self, chat_id, user_id):
        return True

    async def send_message(self, user_id, text):
        if self.send_error:
            raise self.send_error
        self.sent.append(user_id)


@pytest.fixture
def subdb(monkeypatch):
    marks = {"expired": [], "reminded": []}

    async def mark_user_expired(uid):
        marks["expired"].append(uid)

    async def mark_reminder_sent(uid):
        marks["reminded"].append(uid)

    monkeypatch.setattr(subscription_task_manager, "db", SimpleNamespace(
        mark_user_expired=mark_user_expired, mark_reminder_sent=mark_reminder_sent))
    monkeypatch.setattr(subscription_task_manager, "get_streambot_url", lambda: "https://t.me/bot")
    return marks


def test_expire_permanent_vs_transient(subdb):
    run(subscription_task_manager._expire_user(_SubBot(), 1))
    run(subscription_task_manager._expire_user(_SubBot(ban_error=UserNotParticipant()), 2))
    run(subscription_task_manager._expire_user(_SubBot(ban_error=ConnectionError("net")), 3))
    run(subscription_task_manager._expire_user(_SubBot(send_error=UserIsBlocked()), 4))
    assert subdb["expired"] == [1, 2, 4]


def test_remind_permanent_vs_transient(subdb):
    expiry = datetime.utcnow() + timedelta(hours=5)
    run(subscription_task_manager._remind_user(_SubBot(), 1, expiry))
    run(subscription_task_manager._remind_user(_SubBot(send_error=UserIsBlocked()), 2, expiry))
    run(subscription_task_manager._remind_user(_SubBot(send_error=TimeoutError()), 3, expiry))
    assert subdb["reminded"] == [1, 2]


#----- get_meta must keep episode quality ids so dead tmpfiles thumbs become /thumb links
def test_meta_projection_keeps_episode_quality_ids():
    import inspect
    from Backend.fastapi.routes import stremio_routes as sr
    src = inspect.getsource(sr)
    assert '"seasons.episodes.telegram": 0' not in src
    assert 'f"seasons.episodes.telegram.{k}": 0' in src
