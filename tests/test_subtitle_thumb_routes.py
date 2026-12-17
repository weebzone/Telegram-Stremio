import asyncio
import io
import os
import sys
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
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Backend.fastapi.routes import stream_routes
from Backend.fastapi.security.tokens import verify_token
from Backend.helper.encrypt import encode_string
from Backend.helper.settings_manager import Settings, SettingsManager

LIBRARY_CHAT = 1234567890
OTHER_CHAT = 1777000111
SUB_CHAT = 1555000222
TOKEN = "tok-abc"


def enc(obj) -> str:
    return asyncio.run(encode_string(obj))


#----- Fake Telegram client: records every get_messages call
class FakeClient:
    def __init__(self):
        self.calls = []
        self.messages = {}

    async def get_messages(self, chat_id, msg_id):
        self.calls.append((chat_id, msg_id))
        if (chat_id, msg_id) not in self.messages:
            raise ValueError("CHANNEL_INVALID")
        return self.messages[(chat_id, msg_id)]

    async def download_media(self, target, in_memory=True):
        if isinstance(target, SimpleNamespace) and getattr(target, "document", None):
            return io.BytesIO(target.document.data)
        return io.BytesIO(b"JPEGDATA")


class FakeSubs:
    def __init__(self, stored):
        self.stored = stored

    async def find_one(self, query, projection=None):
        return {"_id": 1} if (query["chat_id"], query["msg_id"]) in self.stored else None


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", Settings({
        "session_secret": "test-secret",
        "auth_channels": [f"-100{LIBRARY_CHAT}"],
        "base_url": "https://example.test",
    }))
    client = FakeClient()
    monkeypatch.setattr(stream_routes, "multi_clients", {0: client})
    monkeypatch.setattr(stream_routes, "select_best_client", lambda dc: 0)
    subs = FakeSubs({(SUB_CHAT, 7)})
    monkeypatch.setattr(stream_routes, "db", SimpleNamespace(dbs={"tracking": {"subtitles": subs}}))
    for name in ("_thumb_cache", "_thumb_miss", "_thumb_fetches", "_known_subs"):
        if hasattr(stream_routes, name):
            getattr(stream_routes, name).clear()

    async def fake_verify(token: str):
        return {"token": token, "subscription_expired": False, "limit_exceeded": None}

    app = FastAPI()
    app.include_router(stream_routes.router)
    app.dependency_overrides[verify_token] = fake_verify
    return SimpleNamespace(http=TestClient(app), tg=client)


def _doc_message(data: bytes, size=None):
    return SimpleNamespace(document=SimpleNamespace(data=data, file_size=len(data) if size is None else size))


#----- /sub: only stored subtitle ids reach Telegram
def test_sub_stored_subtitle_served(env):
    env.tg.messages[(int(f"-100{SUB_CHAT}"), 7)] = _doc_message(b"1\n00:00:01,000 --> 00:00:02,000\nhi\n")
    r = env.http.get(f"/sub/{TOKEN}/{enc({'chat_id': SUB_CHAT, 'msg_id': 7})}/s.srt")
    assert r.status_code == 200 and b"hi" in r.content


def test_sub_unknown_message_never_hits_telegram(env):
    for obj in ({"chat_id": LIBRARY_CHAT, "msg_id": 5}, {"chat_id": OTHER_CHAT, "msg_id": 5}):
        r = env.http.get(f"/sub/{TOKEN}/{enc(obj)}/x.srt")
        assert r.status_code == 404
    assert env.tg.calls == []


def test_sub_rejects_global_and_parts_ids(env):
    for obj in ({"chat_id": SUB_CHAT, "msg_id": 7, "global": True}, {"parts": [{"chat_id": SUB_CHAT, "msg_id": 7}]}):
        assert env.http.get(f"/sub/{TOKEN}/{enc(obj)}/x.srt").status_code == 400
    assert env.tg.calls == []


def test_sub_large_file_not_downloaded(env):
    env.tg.messages[(int(f"-100{SUB_CHAT}"), 7)] = _doc_message(b"x", size=3 * 1024 ** 3)
    r = env.http.get(f"/sub/{TOKEN}/{enc({'chat_id': SUB_CHAT, 'msg_id': 7})}/s.srt")
    assert r.status_code == 404


#----- /thumb: library channels only, misses cached, per-IP limit on Telegram fetches
def test_thumb_library_message_served(env):
    msg = SimpleNamespace(video=SimpleNamespace(thumbs=[SimpleNamespace(file_id="t1")]), document=None)
    env.tg.messages[(int(f"-100{LIBRARY_CHAT}"), 9)] = msg
    r = env.http.get(f"/thumb/{enc({'chat_id': LIBRARY_CHAT, 'msg_id': 9})}")
    assert r.status_code == 200 and r.content == b"JPEGDATA"


def test_thumb_non_library_chat_never_hits_telegram(env):
    for _ in range(3):
        assert env.http.get(f"/thumb/{enc({'chat_id': OTHER_CHAT, 'msg_id': 5})}").status_code == 404
    assert env.tg.calls == []


def test_thumb_miss_is_cached(env):
    tid = enc({"chat_id": LIBRARY_CHAT, "msg_id": 404})
    for _ in range(3):
        assert env.http.get(f"/thumb/{tid}").status_code == 404
    assert len(env.tg.calls) == 1


def test_thumb_fetch_rate_limit_per_ip(env):
    limit = stream_routes._THUMB_FETCH_MAX
    codes = [env.http.get(f"/thumb/{enc({'chat_id': LIBRARY_CHAT, 'msg_id': 1000 + i})}",
                          headers={"X-Real-IP": "9.9.9.9"}).status_code for i in range(limit + 3)]
    assert codes[:limit] == [404] * limit and codes[limit:] == [429] * 3
    assert len(env.tg.calls) == limit
    #----- another IP is not affected
    r = env.http.get(f"/thumb/{enc({'chat_id': LIBRARY_CHAT, 'msg_id': 1})}", headers={"X-Real-IP": "8.8.8.8"})
    assert r.status_code == 404


#----- Disk cache: a fetched thumbnail is served from disk after memory is cleared (restart)
def test_thumb_disk_cache_survives_memory_clear(env):
    msg = SimpleNamespace(video=SimpleNamespace(thumbs=[SimpleNamespace(file_id="t1")]), document=None)
    env.tg.messages[(int(f"-100{LIBRARY_CHAT}"), 9)] = msg
    url = f"/thumb/{enc({'chat_id': LIBRARY_CHAT, 'msg_id': 9})}"
    assert env.http.get(url).content == b"JPEGDATA"
    stream_routes._thumb_cache.clear()
    env.tg.messages.clear()
    r = env.http.get(url)
    assert r.status_code == 200 and r.content == b"JPEGDATA"
    assert len(env.tg.calls) == 1


def test_thumb_disk_cache_expiry_and_prune(monkeypatch):
    from Backend.helper import thumb_cache
    asyncio.run(thumb_cache.put("a", b"x" * 1000))
    asyncio.run(thumb_cache.put("b", b"y" * 1000))
    assert asyncio.run(thumb_cache.get("a")) == b"x" * 1000
    path_a = thumb_cache._path("a")
    old = os.path.getmtime(path_a) - thumb_cache.MAX_AGE - 10
    os.utime(path_a, (old, old))
    assert asyncio.run(thumb_cache.get("a")) is None and not os.path.exists(path_a)
    #----- over the size cap: oldest files go first
    monkeypatch.setattr(thumb_cache, "MAX_BYTES", 1500)
    asyncio.run(thumb_cache.put("c", b"z" * 1000))
    path_b = thumb_cache._path("b")
    os.utime(path_b, (os.path.getmtime(path_b) - 100,) * 2)
    thumb_cache._prune()
    assert not os.path.exists(path_b) and asyncio.run(thumb_cache.get("c")) == b"z" * 1000
