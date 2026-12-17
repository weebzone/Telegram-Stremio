import asyncio
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("DATABASE", "mongodb://localhost:27017/track,mongodb://localhost:27017/store")
os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "test")
os.environ.setdefault("BOT_TOKEN", "1:test")
os.environ.setdefault("OWNER_ID", "1000")

import pytest
from bson import ObjectId
from mongomock_motor import AsyncMongoMockClient

from Backend.helper import backup
from Backend.helper import database as database_module
from Backend.helper.database import Database
from Backend.helper.encrypt import encode_string
from Backend.helper.metadata import common
from Backend.helper.metadata.episode_refresh import refresh_episode_metadata
from Backend.helper.metadata.providers import tmdb as tmdb_provider
from Backend.helper.metadata.providers import tvdb as tvdb_provider


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _no_webdav(monkeypatch):
    monkeypatch.setattr(database_module, "invalidate_webdav_cache", lambda: None)


def _tv_meta(**overrides):
    meta = {
        "media_type": "tv", "tmdb_id": 42, "imdb_id": "tt0000042", "title": "Show",
        "year": 2020, "rate": 8.0, "genres": ["Drama"], "description": "d",
        "poster": "p", "backdrop": "b", "logo": "", "cast": [], "runtime": "45 min",
        "quality": "1080p", "season_number": 1, "episode_number": 2,
        "episode_title": "Ep 2", "episode_backdrop": "eb", "episode_overview": "o",
        "episode_released": "2020-01-02",
    }
    meta.update(overrides)
    return meta


def _two_db(monkeypatch):
    client = AsyncMongoMockClient()
    d = Database()
    d.dbs = {"tracking": client["track"], "storage_1": client["s1"], "storage_2": client["s2"]}
    d.current_db_index = 2
    return d


#----- 7. insert_media coerces/skips bad metadata instead of raising
def test_insert_media_bad_year_and_missing_keys(monkeypatch):
    d = _two_db(monkeypatch)
    d.current_db_index = 1

    async def go():
        sid = await encode_string({"chat_id": 1, "msg_id": 1})
        meta = _tv_meta(year="N/A", rate="N/A", encoded_string=sid)
        for k in ("genres", "cast", "logo", "episode_overview", "episode_title"):
            meta.pop(k)
        new_id = await d.insert_media(meta, channel=1, msg_id=1, size="1 GB", name="a.mkv")
        assert new_id is not None
        doc = await d.dbs["storage_1"]["tv"].find_one({"_id": new_id})
        assert doc["release_year"] is None
        assert doc["seasons"][0]["episodes"][0]["title"] == "S01E02"

        #----- Missing required keys: logged and None, no exception
        assert await d.insert_media({"media_type": "movie"}, channel=1, msg_id=2, size="1 GB", name="b.mkv") is None
        assert await d.insert_media(_tv_meta(encoded_string=sid, season_number="x"), channel=1, msg_id=3, size="1", name="c") is None

    run(go())


def test_insert_media_year_formats(monkeypatch):
    d = _two_db(monkeypatch)
    d.current_db_index = 1

    async def go():
        sid = await encode_string({"chat_id": 1, "msg_id": 1})
        for i, (year, expected) in enumerate([(2021, 2021), ("2019-05-01", 2019), ("", None), (None, None)]):
            meta = _tv_meta(media_type="movie", tmdb_id=100 + i, imdb_id=f"tt9{i}", title=f"M{i}",
                            year=year, encoded_string=sid)
            new_id = await d.insert_media(meta, channel=1, msg_id=1, size="1 GB", name="m.mkv")
            doc = await d.dbs["storage_1"]["movie"].find_one({"_id": new_id})
            assert doc["release_year"] == expected

    run(go())


#----- 7. the ingestion worker survives a failing file
def test_receiver_worker_survives_exceptions(monkeypatch):
    async def go():
        from Backend.pyrofork.plugins import receiver

        calls = []

        async def fake_insert(metadata_info, **kwargs):
            calls.append(metadata_info["n"])
            if metadata_info["n"] == 1:
                raise KeyError("boom")
            return None

        monkeypatch.setattr(receiver.db, "insert_media", fake_insert)
        for n in (1, 2, 3):
            await receiver.file_queue.put(({"n": n, "media_type": "movie"}, 1, n, "1 GB", 1, "t", None))
        await asyncio.wait_for(receiver.file_queue.join(), 5)
        assert calls == [1, 2, 3]

    run(go())


#----- 8. TV episode is saved in place when moving to the current DB fails
def test_tv_episode_saved_when_move_fails(monkeypatch):
    d = _two_db(monkeypatch)

    async def failing_move(*a, **k):
        return False

    monkeypatch.setattr(d, "_move_document", failing_move)

    async def go():
        sid1 = await encode_string({"chat_id": 1, "msg_id": 1})
        sid2 = await encode_string({"chat_id": 1, "msg_id": 2})
        d.current_db_index = 1
        first = await d.insert_media(_tv_meta(episode_number=1, encoded_string=sid1), channel=1, msg_id=1, size="1 GB", name="e1.mkv")
        d.current_db_index = 2
        second = await d.insert_media(_tv_meta(episode_number=2, encoded_string=sid2), channel=1, msg_id=2, size="1 GB", name="e2.mkv")
        assert second == first
        doc = await d.dbs["storage_1"]["tv"].find_one({"_id": first})
        assert sorted(e["episode_number"] for e in doc["seasons"][0]["episodes"]) == [1, 2]
        assert doc["db_index"] == 1
        assert await d.dbs["storage_2"]["tv"].count_documents({}) == 0

    run(go())


#----- 9. negative results expire, positive ones are reused
def test_cached_call_negative_ttl(monkeypatch):
    store = {}
    calls = []
    now = [1000.0]
    monkeypatch.setattr(common.time, "monotonic", lambda: now[0])

    def producer(value):
        async def _p():
            calls.append(value)
            return value
        return _p

    async def go():
        assert await common.cached_call(store, "k", "ns", producer(None)) is None
        assert await common.cached_call(store, "k", "ns", producer(None)) is None
        assert len(calls) == 1
        now[0] += common.NEGATIVE_TTL + 1
        assert await common.cached_call(store, "k", "ns", producer({"id": 1})) == {"id": 1}
        assert len(calls) == 2
        now[0] += common.NEGATIVE_TTL * 10
        assert await common.cached_call(store, "k", "ns", producer({"id": 2})) == {"id": 1}
        assert len(calls) == 2
        now[0] += common.POSITIVE_TTL
        assert await common.cached_call(store, "k", "ns", producer({"id": 3})) == {"id": 3}
        for empty in ({}, []):
            store.clear()
            await common.cached_call(store, "e", "ns", producer(empty))
            now[0] += common.NEGATIVE_TTL + 1
            assert await common.cached_call(store, "e", "ns", producer("x")) == "x"

    run(go())


def test_tmdb_key_change_clears_caches(monkeypatch):
    key = ["k1"]
    monkeypatch.setattr(tmdb_provider, "tmdb_api_key", lambda: key[0])
    monkeypatch.setattr(tmdb_provider, "_tmdb_client", None)
    monkeypatch.setattr(tmdb_provider, "_tmdb_client_key", None)
    tmdb_provider.get_tmdb_client()
    for store in (common.TMDB_SEARCH_CACHE, common.TMDB_DETAILS_CACHE, common.EPISODE_CACHE, common.ALT_TITLES_CACHE):
        store["x"] = (0, None)
    tmdb_provider.get_tmdb_client()
    assert "x" in common.TMDB_SEARCH_CACHE
    key[0] = "k2"
    tmdb_provider.get_tmdb_client()
    for store in (common.TMDB_SEARCH_CACHE, common.TMDB_DETAILS_CACHE, common.EPISODE_CACHE, common.ALT_TITLES_CACHE):
        assert "x" not in store


def test_tvdb_token_reset_on_key_change(monkeypatch):
    monkeypatch.setattr(tvdb_provider, "tvdb_api_key", lambda: "new-key")
    monkeypatch.setattr(tvdb_provider, "_token", "old-token")
    monkeypatch.setattr(tvdb_provider, "_token_expires", 10 ** 12)
    monkeypatch.setattr(tvdb_provider, "_token_key", "old-key")

    class _Resp:
        status_code = 200

        def json(self):
            return {"data": {"token": "fresh-token"}}

    class _Client:
        async def post(self, url, json=None):
            assert json == {"apikey": "new-key"}
            return _Resp()

    async def fake_client():
        return _Client()

    monkeypatch.setattr(tvdb_provider, "_get_client", fake_client)
    assert run(tvdb_provider._ensure_token()) == "fresh-token"
    #----- Same key: cached token reused
    assert run(tvdb_provider._ensure_token()) == "fresh-token"


#----- 10. same-show rescan keeps existing episode data on provider miss
def _show():
    return {
        "backdrop": "https://show/backdrop.jpg",
        "seasons": [{"season_number": 1, "episodes": [
            {"episode_number": 1, "title": "Pilot", "overview": "Good overview",
             "released": "2001-01-01", "episode_backdrop": "https://ep/1.jpg", "telegram": []},
            {"episode_number": 2, "title": "", "overview": "", "released": "",
             "episode_backdrop": "", "telegram": []},
        ]}],
    }


def test_rescan_keep_existing_on_miss():
    async def empty_cm(imdb_id):
        return {}

    async def empty_tmdb(tv_id, season):
        return {}

    seasons = run(refresh_episode_metadata(
        _show(), "tt1", 1, cinemeta_fetch=empty_cm, tmdb_season_fetch=empty_tmdb,
        tmdb_enabled=True, keep_existing=True,
    ))
    ep1, ep2 = seasons[0]["episodes"]
    assert ep1["title"] == "Pilot"
    assert ep1["overview"] == "Good overview"
    assert ep1["released"] == "2001-01-01"
    assert ep1["episode_backdrop"] == "https://ep/1.jpg"
    #----- Nothing stored and nothing fetched: generic fallbacks
    assert ep2["title"] == "S01E02"
    assert ep2["episode_backdrop"] == "https://show/backdrop.jpg"


def test_rescan_keep_existing_fetched_values_win():
    async def cm(imdb_id):
        return {(1, 1): {"title": "New Pilot", "plot": "", "image": "https://new/1.jpg", "released": ""}}

    seasons = run(refresh_episode_metadata(
        _show(), "tt1", None, cinemeta_fetch=cm, tmdb_enabled=False, keep_existing=True,
    ))
    ep1 = seasons[0]["episodes"][0]
    assert ep1["title"] == "New Pilot"
    assert ep1["episode_backdrop"] == "https://new/1.jpg"
    assert ep1["overview"] == "Good overview"
    assert ep1["released"] == "2001-01-01"


def test_rescan_api_keeps_existing_only_for_same_identity():
    import inspect
    from Backend.fastapi.routes import api_routes
    src = inspect.getsource(api_routes.apply_media_rescan_api)
    assert "keep_existing = not db._metadata_identity_changed(current_doc, metadata)" in src
    assert Database._metadata_identity_changed({"imdb_id": "tt1", "tmdb_id": 1}, {"imdb_id": "tt1", "tmdb_id": 1}) is False
    assert Database._metadata_identity_changed({"imdb_id": "tt1", "tmdb_id": 1}, {"imdb_id": "tt2", "tmdb_id": 2}) is True


#----- 11. backup import is all-or-nothing per collection and revives conservatively
@pytest.fixture
def tracking(monkeypatch):
    client = AsyncMongoMockClient()
    fake_db = type("FakeDB", (), {})()
    fake_db.dbs = {"tracking": client["track"]}
    monkeypatch.setattr(backup, "db", fake_db)
    return fake_db.dbs["tracking"]


def test_import_duplicate_ids_keeps_existing(tracking):
    async def go():
        await tracking["api_tokens"].insert_many([{"token": "keep-1"}, {"token": "keep-2"}])
        oid = str(ObjectId())
        payload = {"app": "telegram-stremio", "tokens": [{"_id": oid, "token": "a"}, {"_id": oid, "token": "b"}]}
        with pytest.raises(ValueError):
            await backup.import_config(payload)
        assert await tracking["api_tokens"].count_documents({}) == 2

    run(go())


def test_import_failure_restores_previous_docs(tracking, monkeypatch):
    async def go():
        await tracking["sub_plans"].insert_many([{"days": 30}, {"days": 90}])
        coll = tracking["sub_plans"]
        real_insert = coll.insert_many
        calls = {"n": 0}

        async def flaky_insert(docs, *a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("insert failed")
            return await real_insert(docs, *a, **k)

        monkeypatch.setattr(coll, "insert_many", flaky_insert)
        with pytest.raises(RuntimeError):
            await backup._replace_collection(coll, [{"days": 7}])
        assert sorted(d["days"] for d in await tracking["sub_plans"].find({}).to_list(None)) == [30, 90]

    run(go())


def test_import_success_and_revive_rules(tracking):
    async def go():
        await tracking["custom_catalogs"].insert_one({"name": "old"})
        oid = ObjectId()
        payload = {
            "app": "telegram-stremio",
            "custom_catalogs": [{
                "_id": str(oid), "name": "New", "created_at": "2026-01-02T03:04:05",
                "description": "2026-01-02T03:04:05 is just text",
                "items": [{"_id": "abcdefabcdefabcdefabcdef", "added_at": "2026-01-02T03:04:05"}],
            }],
            "tokens": [{"_id": "not-an-object-id", "token": "t", "expires_at": "2027-01-01T00:00:00",
                        "usage": {"daily": {"date": "2026-01-02", "bytes": 0}}}],
        }
        result = await backup.import_config(payload)
        assert result["custom_catalogs"] == "1 restored"
        docs = await tracking["custom_catalogs"].find({}).to_list(None)
        assert len(docs) == 1
        doc = docs[0]
        assert doc["_id"] == oid
        assert isinstance(doc["created_at"], datetime)
        assert isinstance(doc["description"], str)
        assert doc["items"][0]["_id"] == "abcdefabcdefabcdefabcdef"
        assert isinstance(doc["items"][0]["added_at"], datetime)
        tok = await tracking["api_tokens"].find_one({"token": "t"})
        assert tok["_id"] == "not-an-object-id"
        assert isinstance(tok["expires_at"], datetime)
        assert tok["usage"]["daily"]["date"] == "2026-01-02"

    run(go())
