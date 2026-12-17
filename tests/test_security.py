import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("DATABASE", "mongodb://localhost:27017/track,mongodb://localhost:27017/store")
os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "test")
os.environ.setdefault("BOT_TOKEN", "1:test")
os.environ.setdefault("OWNER_ID", "1000")

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from Backend.fastapi.routes import stream_routes, stremio_routes
from Backend.fastapi.security.credentials import require_auth
from Backend.fastapi.security.tokens import verify_token
from Backend.helper import stream_sig
from Backend.helper.encrypt import encode_string
from Backend.helper.settings_manager import Settings, SettingsManager

TOKEN = "tok-abc"
LIBRARY_CHAT = "1234567890"
OTHER_CHAT = "999999"


def enc(payload) -> str:
    return asyncio.run(encode_string(payload))


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", Settings({
        "session_secret": "test-secret",
        "auth_channels": [f"-100{LIBRARY_CHAT}"],
        "manual_channels": ["-1005555"],
        "anime_channels": [],
        "base_url": "https://example.test",
        "cf_stream_mode": "off",
        "admin_password": "not-the-default",
    }))


#----- /open/{app}/{type}/{id}: reflected XSS
@pytest.fixture(scope="module")
def main_app():
    from Backend.fastapi.main import app
    return app


def test_open_rejects_script_id(main_app):
    c = TestClient(main_app)
    r = c.get('/open/stremio/movie/%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E')
    assert r.status_code == 400
    r = c.get('/open/nuvio/movie/tt1%22onmouseover%3Dalert(1)')
    assert r.status_code == 400


def test_open_valid_ids(main_app):
    c = TestClient(main_app)
    for cid in ("tt0111161", "tmdb:movie:550", "kitsu:1", "tg123"):
        r = c.get(f"/open/stremio/movie/{cid}")
        assert r.status_code == 200
        assert f'"stremio:///detail/movie/{cid}"' in r.text
    r = c.get("/open/nuvio/series/tt0903747")
    assert 'href="nuvio://meta?type=series&amp;id=tt0903747"' in r.text


#----- CORS: wildcard origin without credentials
def test_cors_no_credentials(main_app):
    c = TestClient(main_app)
    r = c.get("/open/stremio/movie/tt1", headers={"Origin": "https://evil.example"})
    assert r.headers.get("access-control-allow-origin") == "*"
    assert "access-control-allow-credentials" not in {k.lower() for k in r.headers}


def test_admin_stream_sig_endpoint(main_app):
    main_app.dependency_overrides[require_auth] = lambda: True
    try:
        r = TestClient(main_app).get("/api/admin/stream-sig", params={"token": TOKEN, "id": "abc"})
    finally:
        main_app.dependency_overrides.pop(require_auth, None)
    assert r.status_code == 200
    assert r.json()["sig"] == stream_sig.sign_stream(TOKEN, "abc")


#----- /stream/stats requires admin session
@pytest.fixture
def stats_client():
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="x")
    app.include_router(stream_routes.router)

    @app.get("/test-login")
    async def _login(request: Request):
        request.session["authenticated"] = True
        return {"ok": True}

    return TestClient(app)


def test_stream_stats_requires_auth(stats_client):
    assert stats_client.get("/stream/stats").status_code == 401
    assert stats_client.get("/stream/stats/abc").status_code == 401


def test_stream_stats_with_session(stats_client):
    stats_client.get("/test-login")
    assert stats_client.get("/stream/stats").status_code == 200
    assert stats_client.get("/stream/stats/does-not-exist").status_code != 401


def test_main_401_handler_returns_json_for_stream_paths():
    from Backend.fastapi import main
    assert main.auth_exception_handler is not None
    import inspect
    assert '"/stream/"' in inspect.getsource(main.auth_exception_handler)


#----- /dl and /sub: expiry/limit enforcement and signed ids
@pytest.fixture
def dl_client(monkeypatch):
    state = {"token_data": {}}

    async def fake_verify(token: str):
        return dict(state["token_data"])

    async def ok(**kwargs):
        return Response("ok")

    async def noop(*a, **k):
        return None

    for name in ("media_streamer", "virtual_media_streamer", "global_media_streamer",
                 "global_virtual_media_streamer", "global_zip_media_streamer", "db_zip_media_streamer"):
        monkeypatch.setattr(stream_routes, name, ok)
    monkeypatch.setattr(stream_routes, "record_stream_start", noop)

    #----- unsigned ids must also be stored in the library DB (tested in test_access_and_scans)
    async def stored(stream_id):
        return True
    monkeypatch.setattr(stream_sig, "_is_stored_id", stored)

    app = FastAPI()
    app.include_router(stream_routes.router)
    app.dependency_overrides[verify_token] = fake_verify
    c = TestClient(app)
    c.state = state
    return c


def _dl(client, sid, sig=None, extra=""):
    q = f"?sig={sig}" if sig else ""
    if extra:
        q = (q + "&" if q else "?") + extra
    return client.get(f"/dl/{TOKEN}/{sid}/video.mkv{q}")


def test_expired_token_cannot_stream(dl_client):
    sid = enc({"chat_id": int(LIBRARY_CHAT), "msg_id": 5})
    dl_client.state["token_data"] = {"subscription_expired": True}
    assert _dl(dl_client, sid).status_code == 403
    dl_client.state["token_data"] = {"limit_exceeded": "daily"}
    assert _dl(dl_client, sid).status_code == 403
    dl_client.state["token_data"] = {"limit_exceeded": None, "subscription_expired": False}
    assert _dl(dl_client, sid).status_code == 200


def test_expired_token_cannot_fetch_subtitles(dl_client):
    sid = enc({"chat_id": int(LIBRARY_CHAT), "msg_id": 5})
    dl_client.state["token_data"] = {"subscription_expired": True}
    assert dl_client.get(f"/sub/{TOKEN}/{sid}/subtitle.srt").status_code == 403
    dl_client.state["token_data"] = {"limit_exceeded": "monthly"}
    assert dl_client.get(f"/sub/{TOKEN}/{sid}/subtitle.srt").status_code == 403


def test_unsigned_library_id_still_works(dl_client):
    assert _dl(dl_client, enc({"chat_id": int(LIBRARY_CHAT), "msg_id": 5})).status_code == 200
    assert _dl(dl_client, enc({"chat_id": 5555, "msg_id": 5})).status_code == 200  # manual channel
    parts = {"parts": [{"chat_id": int(LIBRARY_CHAT), "msg_id": 1}, {"chat_id": int(LIBRARY_CHAT), "msg_id": 2}]}
    assert _dl(dl_client, enc(parts)).status_code == 200


def test_unsigned_forged_ids_rejected(dl_client):
    assert _dl(dl_client, enc({"chat_id": int(OTHER_CHAT), "msg_id": 5})).status_code == 403
    assert _dl(dl_client, enc({"global": True, "chat_id": int(LIBRARY_CHAT), "msg_id": 5})).status_code == 403
    mixed = {"parts": [{"chat_id": int(LIBRARY_CHAT), "msg_id": 1}, {"chat_id": int(OTHER_CHAT), "msg_id": 2}]}
    assert _dl(dl_client, enc(mixed)).status_code == 403
    assert _dl(dl_client, enc({"zip": True})).status_code == 403


def test_signed_ids_allowed(dl_client):
    for payload in ({"chat_id": int(OTHER_CHAT), "msg_id": 5},
                    {"global": True, "chat_id": int(OTHER_CHAT), "msg_id": 5},
                    {"global": True, "zip": True, "parts": [{"chat_id": 1, "msg_id": 1}]}):
        sid = enc(payload)
        assert _dl(dl_client, sid, stream_sig.sign_stream(TOKEN, sid)).status_code == 200
        #----- via=cf (own bots) query keeps working alongside sig
        assert _dl(dl_client, sid, stream_sig.sign_stream(TOKEN, sid), "via=cf").status_code == 200


def test_bad_or_foreign_signature_rejected(dl_client):
    sid = enc({"global": True, "chat_id": int(OTHER_CHAT), "msg_id": 5})
    assert _dl(dl_client, sid, "0" * 20).status_code == 403
    assert _dl(dl_client, sid, stream_sig.sign_stream("other-token", sid)).status_code == 403


def test_garbage_id_is_400(dl_client):
    assert dl_client.get(f"/dl/{TOKEN}/not_base62!/video.mkv").status_code == 400


def test_sig_helpers():
    sig = stream_sig.sign_stream("t", "id")
    assert len(sig) == 20
    assert stream_sig.verify_stream_sig("t", "id", sig)
    assert not stream_sig.verify_stream_sig("t", "id2", sig)
    assert not stream_sig.verify_stream_sig("t", "id", None)
    assert stream_sig.with_sig("https://x/dl/t/id/v.mkv", "t", "id").endswith(f"?sig={sig}")
    assert stream_sig.with_sig("https://x/dl/t/id/v.mkv?via=cf", "t", "id").endswith(f"&sig={sig}")
    assert stream_sig.norm_chat_id("-1001234") == "1234"
    assert stream_sig.norm_chat_id(1234) == "1234"


def test_global_stream_urls_are_signed():
    sid = enc({"global": True, "chat_id": 1, "msg_id": 2})
    streams = stremio_routes._streams_from_global_results(TOKEN, [{
        "title": "Movie.2020.1080p.mkv", "quality": "1080p", "size": "1 GB",
        "source_chat": "Some Chat", "token": sid,
    }])
    url = streams[-1]["url"]
    assert url.startswith(f"https://example.test/dl/{TOKEN}/{sid}/")
    assert url.endswith(f"?sig={stream_sig.sign_stream(TOKEN, sid)}")


def test_library_stream_url_generator_signs():
    import inspect
    src = inspect.getsource(stremio_routes.get_streams)
    assert "with_sig(" in src and '&via=cf' in src


#----- Stored XSS in the subscriptions admin page
def test_subscriptions_template_escapes_user_values():
    path = os.path.join(ROOT, "Backend", "fastapi", "templates", "subscriptions_manage.html")
    html = open(path, encoding="utf-8").read()
    assert "function escapeHtml(" in html
    assert "safeName" not in html
    assert "const name = escapeHtml(getUserDisplayName(u));" in html
    assert "openUserModal(${uid}, 'extend')" in html
    assert "openPlanModal('${p._id}'" not in html
    assert "deletePlan('${p._id}')" not in html
    assert "const userName = escapeHtml(" in html
    assert "ID: ${u._id}" not in html
