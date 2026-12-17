import asyncio
import os
import re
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
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient
from pyrogram.enums.parse_mode import ParseMode
from pyrogram.errors import FloodWait

import Backend
from Backend.fastapi.routes import api_routes, template_routes
from Backend.helper import database as database_module
from Backend.helper import low_quality, scan_manager, skip_channel, skipped_files
from Backend.helper.database import Database
from Backend.helper.metadata import entry
from Backend.helper.settings_manager import Settings, SettingsManager
from Backend.helper.skip_reasons import REASONS, describe_search, make_reason

CHANNEL = 1234567890
SKIP = 1112223334
MALICIOUS = "<img src=x onerror=alert(1)>.mkv"


def run(coro):
    return asyncio.run(coro)


def _settings(**extra) -> Settings:
    data = {
        "session_secret": "test-secret",
        "admin_password": "x",
        "auth_channels": [f"-100{CHANNEL}"],
        "manual_channels": [],
        "replace_mode": False,
    }
    data.update(extra)
    return Settings(data)


def _mock_db() -> Database:
    client = AsyncMongoMockClient()
    d = Database()
    d.dbs = {"tracking": client["track"], "storage_1": client["s1"]}
    d.current_db_index = 1
    return d


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings())
    monkeypatch.setattr(database_module, "invalidate_webdav_cache", lambda: None)
    monkeypatch.setattr(database_module, "mark_webdav_cache_stale", lambda: None)
    monkeypatch.setattr(scan_manager, "invalidate_webdav_cache", lambda: None)
    monkeypatch.setattr(Backend, "MANUAL_SESSION", None, raising=False)
    monkeypatch.setattr(Backend, "USE_DEFAULT_ID", None, raising=False)


@pytest.fixture
def mdb(monkeypatch):
    d = _mock_db()
    monkeypatch.setattr(Backend, "db", d)
    return d


def _entries(d):
    async def go():
        return [doc async for doc in d.dbs["tracking"]["skipped_files"].find({})]
    return run(go())


class _Client:
    def __init__(self, fail=None, message=None):
        self.sent = []
        self.fail = list(fail or [])
        self.message = message

    async def send_message(self, chat_id, text, **kwargs):
        if self.fail:
            raise self.fail.pop(0)
        self.sent.append((chat_id, text, kwargs))

    async def get_messages(self, chat_id, msg_id):
        if self.message is None:
            return SimpleNamespace(empty=True)
        assert chat_id == int(f"-100{CHANNEL}")
        return self.message


def _message(file_name="Fighter.2024.1080p.WEB-DL.mkv", caption=None, msg_id=11, copy_fail=None):
    copies = []

    async def copy(chat_id, **kwargs):
        if copy_fail:
            raise copy_fail
        copies.append((chat_id, kwargs))
        return SimpleNamespace(id=500, chat=SimpleNamespace(id=int(f"-100{SKIP}")))

    async def reply_text(*args, **kwargs):
        return None

    video = SimpleNamespace(file_name=file_name, file_size=2048, height=1080, width=1920, mime_type="video/mp4")
    msg = SimpleNamespace(
        id=msg_id, caption=caption, caption_entities=None, video=video, document=None, empty=False,
        chat=SimpleNamespace(id=int(f"-100{CHANNEL}"), title="Movies", username=None),
        copy=copy, reply_text=reply_text,
    )
    msg.copies = copies
    return msg


# ─────────────────────────────────────────────────────────────────────────────
# Reason codes from metadata()
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def resolvers(monkeypatch):
    calls = []

    async def none(*args, **kwargs):
        calls.append((args, kwargs))
        return None

    for name in ("resolve_movie", "resolve_series", "resolve_anime_movie", "resolve_anime_tv"):
        monkeypatch.setattr(entry, name, none)
    return calls


def _meta(name, **kwargs):
    info: dict = {}
    result = run(entry.metadata(name, CHANNEL, 7, skip_info=info, **kwargs))
    return result, info


@pytest.mark.parametrize("name,code", [
    ("Movie.2024.CD1.mkv", "split_part"),
    ("Show.S01E01E02.mkv", "bad_episode"),
    ("S01E01.1080p.mkv", "no_title"),
])
def test_metadata_reason_for_name_problems(resolvers, name, code):
    result, info = _meta(name)
    assert result is None
    assert info["code"] == code and info["label"] == REASONS[code]
    assert resolvers == []


def test_metadata_reason_combined(monkeypatch, resolvers):
    monkeypatch.setattr(entry, "parse_media_name", lambda n: {"title": "Show", "excess": ["Combined"]})
    assert _meta("Show.2020.Combined.mkv")[1]["code"] == "combined"


def test_metadata_reason_parse_error(monkeypatch, resolvers):
    def boom(name):
        raise ValueError("bad name")
    monkeypatch.setattr(entry, "parse_media_name", boom)
    result, info = _meta("Anything.mkv")
    assert result is None and info["code"] == "parse_error" and "bad name" in info["detail"]


def test_metadata_reason_no_match_movie_and_series(resolvers):
    _, info = _meta("Fighter.2024.1080p.WEB-DL.mkv")
    assert info == make_reason("no_match", 'movie "Fighter" (2024)')
    _, info = _meta("Show.S02E10.1080p.mkv")
    assert info["code"] == "no_match" and info["detail"] == 'series "Show" S02E10'


def test_metadata_reason_id_not_found(resolvers):
    _, info = _meta("Fighter.2024.1080p.mkv", override_id="tt0000001")
    assert info["code"] == "id_not_found"
    assert info["detail"] == 'tt0000001 for movie "Fighter" (2024)'


def test_metadata_reason_lookup_error(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("provider down")
    monkeypatch.setattr(entry, "resolve_movie", boom)
    _, info = _meta("Fighter.2024.1080p.mkv")
    assert info["code"] == "lookup_error" and "provider down" in info["detail"]


def test_metadata_success_leaves_reason_empty(monkeypatch):
    async def hit(*args, **kwargs):
        return {"media_type": "movie", "title": "Fighter", "tmdb_id": 1, "imdb_id": "tt0000001"}
    monkeypatch.setattr(entry, "resolve_movie", hit)
    result, info = _meta("Fighter.2024.1080p.mkv")
    assert result["title"] == "Fighter" and info == {}


def test_metadata_without_skip_info_still_returns_none(resolvers):
    assert run(entry.metadata("Fighter.2024.1080p.mkv", CHANNEL, 7)) is None


def test_metadata_force_episode_and_untitled(resolvers):
    _meta("S01E01.1080p.mkv", override_id="tt0000002", force_episode=(3, 4), allow_untitled=True)
    args, kwargs = resolvers[-1]
    assert args[1:3] == (3, 4) and kwargs["default_id"] == "tt0000002"
    #----- Without allow_untitled the same file is still skipped
    _, info = _meta("S01E01.1080p.mkv", override_id="tt0000002")
    assert info["code"] == "no_title"


def test_describe_search_formats():
    assert describe_search("Show", None, 1, 5, tv=True) == 'series "Show" S01E05'
    assert describe_search("Anime", 2020, None, 1100, tv=True, absolute=True) == 'series "Anime" (2020) E1100'
    assert make_reason("nope")["code"] == "unknown"


# ─────────────────────────────────────────────────────────────────────────────
# A. Reason posted in the skip channel
# ─────────────────────────────────────────────────────────────────────────────
def test_skip_channel_replies_with_reason_and_keeps_caption(monkeypatch, mdb):
    monkeypatch.setattr(SettingsManager, "_current", _settings(skip_channel=f"-100{SKIP}"))
    client, msg = _Client(), _message()
    reason = make_reason("no_match", 'movie "Fighter" (2024)')
    run(skip_channel.route_to_skip_channel(client, msg, reason=reason))

    assert msg.copies == [(int(f"-100{SKIP}"), {})]
    chat_id, text, kwargs = client.sent[0]
    assert chat_id == int(f"-100{SKIP}")
    assert kwargs["reply_to_message_id"] == 500
    assert kwargs["parse_mode"] == ParseMode.DISABLED and kwargs["disable_web_page_preview"] is True
    assert text == (
        'Skipped: No match found — movie "Fighter" (2024)\n'
        "Source: Movies · message 11\n"
        "File: Fighter.2024.1080p.WEB-DL.mkv"
    )
    [doc] = _entries(mdb)
    assert doc["copy_link"] == f"https://t.me/c/{SKIP}/500"
    assert doc["link"] == f"https://t.me/c/{CHANNEL}/11"


def test_reply_failure_does_not_break_routing(monkeypatch, mdb):
    deleted = []

    async def fake_delete(chat_id, msg_id):
        deleted.append(msg_id)
    import Backend.helper.task_manager as task_manager
    monkeypatch.setattr(task_manager, "delete_message", fake_delete)
    monkeypatch.setattr(SettingsManager, "_current", _settings(skip_channel=f"-100{SKIP}", delete_on_metadata_fail=True))

    client = _Client(fail=[RuntimeError("no rights"), RuntimeError("no rights")])
    run(skip_channel.route_to_skip_channel(client, _message(), reason=make_reason("no_title")))
    assert client.sent == [] and deleted == [11]
    assert _entries(mdb)[0]["reason_code"] == "no_title"


def test_reply_flood_wait_retries_once(monkeypatch, mdb):
    slept = []

    async def fake_sleep(sec):
        slept.append(sec)
    monkeypatch.setattr(skip_channel, "asleep", fake_sleep)
    monkeypatch.setattr(SettingsManager, "_current", _settings(skip_channel=f"-100{SKIP}"))
    client = _Client(fail=[FloodWait(value=3)])
    run(skip_channel.route_to_skip_channel(client, _message(), reason=make_reason("no_match")))
    assert slept == [3] and len(client.sent) == 1


def test_copy_failure_records_without_reply_or_delete(monkeypatch, mdb):
    deleted = []

    async def fake_delete(chat_id, msg_id):
        deleted.append(msg_id)
    import Backend.helper.task_manager as task_manager
    monkeypatch.setattr(task_manager, "delete_message", fake_delete)
    monkeypatch.setattr(SettingsManager, "_current", _settings(skip_channel=f"-100{SKIP}", delete_on_metadata_fail=True))
    client = _Client()
    run(skip_channel.route_to_skip_channel(client, _message(copy_fail=RuntimeError("x")), reason=make_reason("no_match")))
    assert client.sent == [] and deleted == []
    [doc] = _entries(mdb)
    assert "copy_link" not in doc


# ─────────────────────────────────────────────────────────────────────────────
# B. Recording
# ─────────────────────────────────────────────────────────────────────────────
def test_skip_recorded_without_skip_channel(mdb):
    msg = _message(caption="Fighter 2024 1080p\nJoin us")
    run(skip_channel.route_to_skip_channel(None, msg, reason=make_reason("no_match", "x"), source="ScanManager"))
    assert msg.copies == []
    [doc] = _entries(mdb)
    assert doc["name"] == "Fighter.2024.1080p.WEB-DL.mkv" and doc["caption"] == "Fighter 2024 1080p"
    assert (doc["chat_id"], doc["msg_id"], doc["chat_title"]) == (CHANNEL, 11, "Movies")
    assert (doc["reason_code"], doc["reason_label"], doc["detail"]) == ("no_match", "No match found", "x")
    assert doc["size"] == 2048 and doc["source"] == "ScanManager" and doc["attempts"] == 1
    assert doc["created_at"] and doc["first_seen"]


def test_reskip_upserts_and_counts_attempts(monkeypatch, mdb):
    monkeypatch.setattr(SettingsManager, "_current", _settings(skip_channel=f"-100{SKIP}"))
    run(skip_channel.route_to_skip_channel(_Client(), _message(), reason=make_reason("no_match")))
    monkeypatch.setattr(SettingsManager, "_current", _settings())
    run(skip_channel.route_to_skip_channel(None, _message(), reason=make_reason("lookup_error", "timeout")))
    [doc] = _entries(mdb)
    assert doc["attempts"] == 2 and doc["reason_code"] == "lookup_error" and doc["detail"] == "timeout"
    assert doc["copy_link"] == f"https://t.me/c/{SKIP}/500"


def test_recording_never_raises(monkeypatch):
    monkeypatch.setattr(Backend, "db", SimpleNamespace(dbs={}))
    run(skip_channel.route_to_skip_channel(None, _message(), reason=None))

    class Broken:
        def __getitem__(self, key):
            raise RuntimeError("db down")
    monkeypatch.setattr(Backend, "db", SimpleNamespace(dbs={"tracking": Broken()}))
    assert run(skipped_files.record_skipped_message(_message(), make_reason("no_match"))) is False


def test_indexes_created(mdb):
    run(mdb.ensure_indexes())
    info = run(mdb.dbs["tracking"]["skipped_files"].index_information())
    ttl = next(v for v in info.values() if v["key"] == [("created_at", 1)])
    assert ttl["expireAfterSeconds"] == 30 * 86400
    assert any(v.get("unique") and v["key"] == [("chat_id", 1), ("msg_id", 1)] for v in info.values())


def test_low_quality_gate_passes_reason(monkeypatch, mdb):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="skip"))
    assert run(low_quality.block_low_quality_upload(None, _message("Movie.2024.HDCAM.mkv"), source="ScanManager")) is True
    [doc] = _entries(mdb)
    assert doc["reason_code"] == "low_quality" and doc["detail"] == "Detected CAM" and doc["source"] == "ScanManager"


def test_receiver_routes_with_metadata_reason(monkeypatch):
    routed = []

    async def go():
        from Backend.pyrofork.plugins import receiver

        async def fake_metadata(*args, skip_info=None, **kwargs):
            skip_info.update(make_reason("no_title", args[0]))
            return None

        async def fake_route(client, message, reason=None, source="Receiver"):
            routed.append((message.id, reason, source))

        monkeypatch.setattr(receiver, "metadata", fake_metadata)
        monkeypatch.setattr(receiver, "route_to_skip_channel", fake_route)
        await receiver.file_receive_handler(None, _message("S01E01.mkv"))

    run(go())
    assert routed == [(11, make_reason("no_title", "S01E01.mkv"), "Receiver")]


def test_back_scan_routes_with_reason_and_records_insert_failure(monkeypatch, mdb):
    routed = []
    sm = scan_manager.ScanManager()
    sm._db = mdb
    sm.state["counters"] = sm._blank_counters()

    async def fake_metadata(*args, skip_info=None, **kwargs):
        skip_info.update(make_reason("no_match", "searched"))
        return None

    async def fake_route(client, message, reason=None, source="Receiver"):
        routed.append((reason["code"], source))

    monkeypatch.setattr(scan_manager, "metadata", fake_metadata)
    monkeypatch.setattr(scan_manager, "route_to_skip_channel", fake_route)
    run(sm._handle_message(None, _message(), int(f"-100{CHANNEL}")))
    assert routed == [("no_match", "ScanManager")]

    async def ok_metadata(*args, **kwargs):
        return {"media_type": "movie", "title": "Fighter", "quality": "1080p"}

    async def no_insert(*args, **kwargs):
        return None

    async def no_thumb(*args, **kwargs):
        return None

    monkeypatch.setattr(scan_manager, "metadata", ok_metadata)
    monkeypatch.setattr(scan_manager, "apply_video_thumb_to_metadata", no_thumb)
    monkeypatch.setattr(mdb, "insert_media", no_insert)
    run(sm._handle_message(None, _message(msg_id=12), int(f"-100{CHANNEL}")))
    [doc] = _entries(mdb)
    assert (doc["msg_id"], doc["reason_code"], doc["source"]) == (12, "insert_failed", "ScanManager")


# ─────────────────────────────────────────────────────────────────────────────
# B. API
# ─────────────────────────────────────────────────────────────────────────────
def _seed(n_extra=0):
    async def go():
        await skipped_files.record_skip(CHANNEL, 1, "Alpha.2024.mkv", make_reason("no_match", 'movie "Alpha"'), chat_title="Movies")
        await skipped_files.record_skip(CHANNEL, 2, "Beta.2024.HDCAM.mkv", make_reason("low_quality", "Detected CAM"), chat_title="Movies")
        await skipped_files.record_skip(CHANNEL, 3, "Gamma.S01E01.mkv", make_reason("no_match", 'series "Gamma"'), chat_title="Shows")
        for i in range(n_extra):
            await skipped_files.record_skip(CHANNEL, 100 + i, f"Extra {i}.mkv", make_reason("no_title"))
    run(go())


@pytest.fixture
def api(mdb, monkeypatch):
    app = FastAPI()

    @app.get("/skipped")
    async def _list(page: int = 1, per_page: int = 50, reason: str = "", q: str = ""):
        return await api_routes.list_skipped_api(page, per_page, reason, q)

    @app.delete("/skipped")
    async def _clear():
        return await api_routes.clear_skipped_api()

    @app.post("/skipped/bulk-delete")
    async def _bulk(payload: dict | None = None):
        return await api_routes.bulk_delete_skipped_api(payload)

    @app.delete("/skipped/{entry_id}")
    async def _delete(entry_id: str):
        return await api_routes.delete_skipped_api(entry_id)

    @app.post("/skipped/{entry_id}/retry")
    async def _retry(entry_id: str):
        return await api_routes.retry_skipped_api(entry_id)

    @app.post("/skipped/{entry_id}/fix")
    async def _fix(entry_id: str, payload: dict | None = None):
        return await api_routes.fix_skipped_api(entry_id, payload)

    with TestClient(app) as client:
        yield client


def _ids(api):
    return {i["msg_id"]: i["id"] for i in api.get("/skipped").json()["items"]}


def test_api_list_filter_search_and_counts(api):
    _seed()
    data = api.get("/skipped").json()
    assert data["total"] == 3 and data["all"] == 3
    assert data["counts"] == {"no_match": 2, "low_quality": 1}
    assert [i["msg_id"] for i in data["items"]] == [3, 2, 1]
    assert data["items"][0]["link"] == f"https://t.me/c/{CHANNEL}/3"
    assert data["items"][0]["created_at"].endswith("+00:00")

    data = api.get("/skipped", params={"reason": "no_match"}).json()
    assert [i["msg_id"] for i in data["items"]] == [3, 1]

    data = api.get("/skipped", params={"q": "shows"}).json()
    assert [i["msg_id"] for i in data["items"]] == [3] and data["counts"] == {"no_match": 1}

    #----- Search text is literal, not a regex
    assert api.get("/skipped", params={"q": "(.*"}).json()["total"] == 0


def test_api_paging(api):
    _seed(n_extra=5)
    data = api.get("/skipped", params={"page": 2, "per_page": 3}).json()
    assert data["total"] == 8 and len(data["items"]) == 3 and data["page"] == 2


def test_api_delete_bulk_and_clear(api):
    _seed()
    ids = _ids(api)
    assert api.delete(f"/skipped/{ids[1]}").json()["deleted"] == 1
    assert api.delete(f"/skipped/{ids[1]}").status_code == 404
    assert api.delete("/skipped/not-an-id").status_code == 404
    assert api.post("/skipped/bulk-delete", json={}).status_code == 400
    assert api.post("/skipped/bulk-delete", json={"ids": [ids[2], "bad"]}).json()["deleted"] == 1
    assert api.get("/skipped").json()["total"] == 1
    assert api.delete("/skipped").json()["deleted"] == 1
    assert api.get("/skipped").json()["total"] == 0


# ─────────────────────────────────────────────────────────────────────────────
# B. Retry / Fix with ID (real receiver path, fake metadata + db)
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def ingest(monkeypatch, mdb):
    #----- The receiver module starts its queue worker on import, so import it inside a loop
    async def load():
        from Backend.pyrofork.plugins import receiver
        return receiver
    receiver = run(load())
    state = SimpleNamespace(calls=[], result=None, reason=None, receiver=receiver)

    async def fake_metadata(filename, channel, msg_id, **kwargs):
        state.calls.append((filename, channel, msg_id, kwargs))
        if state.result is None:
            kwargs["skip_info"].update(state.reason or make_reason("no_match", "again"))
            return None
        from Backend.helper.encrypt import encode_string
        return {**state.result, "encoded_string": await encode_string({"chat_id": channel, "msg_id": msg_id})}

    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(receiver, "metadata", fake_metadata)
    monkeypatch.setattr(receiver, "db", mdb)
    monkeypatch.setattr(receiver, "apply_video_thumb_to_metadata", noop)
    monkeypatch.setattr(receiver, "stamp_caption_with_id", noop)
    monkeypatch.setattr(receiver, "auto_fulfill", noop)
    monkeypatch.setattr(receiver, "start_single_media_catalog_sync", lambda *a, **k: None)
    monkeypatch.setattr(receiver, "announce_new_media", lambda *a, **k: None)
    return state


def _movie(**extra):
    meta = {
        "media_type": "movie", "tmdb_id": 99, "imdb_id": "tt0000099", "title": "Fighter",
        "year": 2024, "rate": 7.0, "genres": [], "description": "", "poster": "", "backdrop": "",
        "logo": "", "cast": [], "runtime": "", "quality": "1080p",
    }
    meta.update(extra)
    return meta


def _with_client(monkeypatch, message):
    monkeypatch.setattr(api_routes, "_scan_client", lambda: _Client(message=message))


def test_retry_success_indexes_original_and_removes_entry(api, ingest, monkeypatch, mdb):
    _seed()
    ids = _ids(api)
    _with_client(monkeypatch, _message(msg_id=1))
    ingest.result = _movie()

    data = api.post(f"/skipped/{ids[1]}/retry").json()
    assert data == {"status": "success", "title": "Fighter", "media_type": "movie"}
    assert 1 not in _ids(api)
    filename, channel, msg_id, kwargs = ingest.calls[0]
    assert (channel, msg_id, kwargs["override_id"], kwargs["force_episode"]) == (CHANNEL, 1, None, None)
    doc = run(mdb.dbs["storage_1"]["movie"].find_one({"tmdb_id": 99}))
    assert doc and doc["telegram"][0]["name"].startswith("Fighter")


def test_retry_failure_updates_reason(api, ingest, monkeypatch):
    _seed()
    ids = _ids(api)
    _with_client(monkeypatch, _message(msg_id=1))
    ingest.reason = make_reason("lookup_error", "timeout")
    data = api.post(f"/skipped/{ids[1]}/retry").json()
    assert data["status"] == "failed" and data["reason"]["code"] == "lookup_error"
    item = next(i for i in api.get("/skipped").json()["items"] if i["msg_id"] == 1)
    assert (item["reason_code"], item["detail"], item["attempts"]) == ("lookup_error", "timeout", 2)


def test_retry_honours_low_quality_setting(api, ingest, monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="skip"))
    _seed()
    ids = _ids(api)
    _with_client(monkeypatch, _message("Beta.2024.HDCAM.mkv", msg_id=2))
    data = api.post(f"/skipped/{ids[2]}/retry").json()
    assert data["status"] == "failed" and data["reason"]["code"] == "low_quality"
    assert ingest.calls == []


def test_retry_original_gone(api, ingest, monkeypatch):
    _seed()
    ids = _ids(api)
    _with_client(monkeypatch, None)
    res = api.post(f"/skipped/{ids[1]}/retry")
    assert res.status_code == 404 and "no longer exists" in res.json()["detail"]
    assert 1 in _ids(api)


def test_fix_with_id_forces_id_and_episode(api, ingest, monkeypatch):
    _seed()
    ids = _ids(api)
    _with_client(monkeypatch, _message("Gamma.S01E01.mkv", msg_id=3))
    ingest.result = _movie(media_type="tv", title="Gamma", season_number=2, episode_number=5,
                           episode_title="E5", episode_backdrop="", episode_overview="", episode_released="")

    assert api.post(f"/skipped/{ids[3]}/fix", json={"id": "not an id"}).status_code == 400
    assert api.post(f"/skipped/{ids[3]}/fix", json={"id": "tt0000077", "season": "x", "episode": 1}).status_code == 400
    data = api.post(f"/skipped/{ids[3]}/fix", json={
        "id": "https://www.imdb.com/title/tt0000077/", "season": "2", "episode": 5,
    }).json()
    assert data["status"] == "success" and data["title"] == "Gamma"
    _, channel, msg_id, kwargs = ingest.calls[-1]
    assert (channel, msg_id) == (CHANNEL, 3)
    assert kwargs["override_id"] == "tt0000077" and kwargs["force_episode"] == (2, 5) and kwargs["allow_untitled"] is True
    assert 3 not in _ids(api)


def test_fix_with_tmdb_id_bypasses_low_quality(api, ingest, monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="skip"))
    _seed()
    ids = _ids(api)
    _with_client(monkeypatch, _message("Beta.2024.HDCAM.mkv", msg_id=2))
    ingest.result = _movie()
    data = api.post(f"/skipped/{ids[2]}/fix", json={"id": "12345"}).json()
    assert data["status"] == "success"
    assert ingest.calls[-1][3]["override_id"] == "12345" and ingest.calls[-1][3]["force_episode"] is None


def test_retry_unknown_entry(api, ingest):
    assert api.post("/skipped/0123456789abcdef01234567/retry").status_code == 404


# ─────────────────────────────────────────────────────────────────────────────
# Page
# ─────────────────────────────────────────────────────────────────────────────
def _template_source():
    env = template_routes.templates.env
    return env.loader.get_source(env, "skipped_files.html")[0]


def test_page_renders_and_is_in_nav(monkeypatch):
    from starlette.middleware.sessions import SessionMiddleware
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret")

    @app.get("/admin/skipped")
    async def page(request: Request):
        return await template_routes.skipped_files_page(request, True)

    monkeypatch.setattr(template_routes, "get_current_user", lambda request: "admin")
    with TestClient(app) as client:
        html = client.get("/admin/skipped").text
    assert "Skipped Files" in html and 'href="/admin/skipped"' in html
    assert "No skip channel is set" in html


def test_template_escapes_every_dynamic_value():
    src = _template_source()
    script = src[src.index("<script>"):src.index("</script>")]
    #----- HTML builders (toasts escape on their own in base.html)
    builders = script[script.index("function chipsHtml"):script.index("async function api(")]
    #----- No inline event handlers: actions use data-* attributes + addEventListener
    assert not re.search(r"\son(click|change|input|submit)\s*=", src)
    #----- Every interpolation of an API field goes through escapeHtml
    for expr in re.findall(r"\$\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", builders):
        if re.search(r"\b(it|data|r)\.\w+|reasons\[|counts\[", expr):
            assert expr.lstrip().startswith(("escapeHtml(", "it.caption ?", "it.detail ?", "it.size", "it.attempts", "state.")), expr
    assert "${escapeHtml(it.name)}" in script and "${escapeHtml(it.detail)}" in script
    #----- Links are limited to Telegram before they reach an href
    assert "safeLink(it.link)" in script and "safeLink(it.copy_link)" in script


def test_malicious_name_is_stored_raw_and_only_rendered_escaped(api):
    run(skipped_files.record_skip(CHANNEL, 9, MALICIOUS, make_reason("no_title", MALICIOUS)))
    item = api.get("/skipped").json()["items"][0]
    assert item["name"] == MALICIOUS
    #----- Server-side page never embeds entry data
    assert MALICIOUS not in _template_source()
