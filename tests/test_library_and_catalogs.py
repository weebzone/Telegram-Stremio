import asyncio
import hashlib
import importlib.util
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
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
from mongomock_motor import AsyncMongoMockClient

from Backend.config import Telegram
from Backend.fastapi.routes import api_routes, stremio_routes, template_routes, webdav_routes
from Backend.fastapi.security.credentials import require_auth
from Backend.fastapi.security.tokens import verify_token
from Backend.helper import analytics, auto_catalog, global_search, own_bots, requests_manager, session_auth
from Backend.helper import stream_formatter, subtitles, webdav_fs
from Backend.helper import database as database_module
from Backend.helper.database import Database
from Backend.helper.settings_manager import Settings, SettingsManager
from Backend.helper.webdav_fs import VNode, WebDAVFilesystem

TOKEN = "tok-abc"
BASE = "https://panel.example.test"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", Settings({"session_secret": "s3cret", "base_url": BASE}))
    monkeypatch.setattr(database_module, "invalidate_webdav_cache", lambda: None)
    monkeypatch.setattr(database_module, "mark_webdav_cache_stale", lambda: None)


def _mock_db(storages: int = 1) -> Database:
    client = AsyncMongoMockClient()
    d = Database()
    d.dbs = {"tracking": client["track"]}
    for i in range(1, storages + 1):
        d.dbs[f"storage_{i}"] = client[f"s{i}"]
    d.current_db_index = storages
    return d


# ─────────────────────────────────────────────────────────────────────────────
# WebDAV tree
# ─────────────────────────────────────────────────────────────────────────────
class _Cursor:
    def __init__(self, docs):
        self._docs = docs

    def __aiter__(self):
        return self._it()

    async def _it(self):
        for d in self._docs:
            yield dict(d)


class _Coll:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query, projection=None):
        return _Cursor(self.docs)


def _q(quality, sid, size="1 GB", name=None):
    return {"quality": quality, "id": sid, "name": name or f"{sid}.mkv", "size": size}


MOVIES = [
    {"tmdb_id": 1, "title": "Man of Steel", "release_year": 2013,
     "telegram": [_q("720p", "a"), _q("720p", "b"), _q("1080p", "c"), _q("720p", "a")]},
    {"tmdb_id": 2, "title": "Other", "release_year": 2020, "telegram": [_q("1080p", "d")]},
]

SHOWS = [
    {"tmdb_id": 10, "title": "Bad Show", "release_year": 2019, "seasons": [
        {"season_number": "x", "episodes": [{"episode_number": 1, "telegram": [_q("720p", "z")]}]},
        {"season_number": 1, "episodes": [
            {"episode_number": "oops", "telegram": [_q("720p", "bad")]},
            {"episode_number": 2, "title": "Two", "telegram": [_q("720p", "e1"), _q("720p", "e2")]},
        ]},
    ]},
    {"tmdb_id": 11, "title": "Good Show", "release_year": 2018, "seasons": [
        {"season_number": 1, "episodes": [{"episode_number": 1, "title": "Pilot", "telegram": [_q("1080p", "g")]}]},
    ]},
]


def _build(monkeypatch, movies=MOVIES, shows=SHOWS):
    monkeypatch.setattr(webdav_fs.db, "dbs", {"storage_1": {"movie": _Coll(movies), "tv": _Coll(shows)}}, raising=False)
    return run(WebDAVFilesystem()._build_tree())


def test_webdav_same_quality_files_get_unique_stable_names(monkeypatch):
    root = _build(monkeypatch)
    folder = root.children["Movies"].children["Man of Steel (2013)"]
    videos = {n: c for n, c in folder.children.items() if c.kind == "movie_video"}
    assert set(videos) == {
        "Man of Steel (2013) - 720p.mkv",
        "Man of Steel (2013) - 720p (2).mkv",
        "Man of Steel (2013) - 1080p.mkv",
    }
    #----- first file keeps the old name; duplicate stream id listed once
    assert videos["Man of Steel (2013) - 720p.mkv"].stream_id == "a"
    assert videos["Man of Steel (2013) - 720p (2).mkv"].stream_id == "b"
    assert videos["Man of Steel (2013) - 720p (2).mkv"].path == "/Movies/Man of Steel (2013)/Man of Steel (2013) - 720p (2).mkv"

    #----- rebuild gives the same names
    again = _build(monkeypatch).children["Movies"].children["Man of Steel (2013)"]
    assert {n: c.stream_id for n, c in again.children.items() if c.kind == "movie_video"} == \
        {n: c.stream_id for n, c in videos.items()}


def test_webdav_bad_episode_does_not_hide_other_shows(monkeypatch):
    root = _build(monkeypatch)
    shows = root.children["TV Shows"].children
    assert "Good Show (2018)" in shows and "Bad Show (2019)" in shows
    season = shows["Bad Show (2019)"].children["Season 01"]
    names = set(season.children)
    assert "Bad Show S01E02 - Two - 720p.mkv" in names
    assert "Bad Show S01E02 - Two - 720p (2).mkv" in names
    assert not any("bad" == c.stream_id for c in season.children.values())
    #----- bad season_number skipped, not a crash
    assert set(shows["Bad Show (2019)"].children) == {"tvshow.nfo", "Season 01"}
    assert root.children["Movies"].children["Other (2020)"]


def test_webdav_bad_movie_doc_skipped(monkeypatch):
    movies = [{"tmdb_id": 3, "title": "Broken", "release_year": 2000, "telegram": [None]}] + MOVIES
    root = _build(monkeypatch, movies=movies)
    assert "Broken (2000)" not in root.children["Movies"].children
    assert "Man of Steel (2013)" in root.children["Movies"].children


def test_webdav_etag_stable_and_content_based():
    a = VNode(path="/Movies/X/x.mkv", name="x.mkv", is_dir=False, size=10, stream_id="s", mtime=1)
    b = VNode(path="/Movies/X/x.mkv", name="x.mkv", is_dir=False, size=10, stream_id="s", mtime=999)
    c = VNode(path="/Movies/X/x.mkv", name="x.mkv", is_dir=False, size=11, stream_id="s")
    assert webdav_routes._etag(a) == webdav_routes._etag(b) != webdav_routes._etag(c)
    expected = hashlib.md5("/Movies/X/x.mkv|10|s|".encode()).hexdigest()[:16]
    assert webdav_routes._etag(a) == f'"{expected}"'
    n1 = VNode(path="/a.nfo", name="a.nfo", is_dir=False, size=3, nfo_body=b"abc")
    n2 = VNode(path="/a.nfo", name="a.nfo", is_dir=False, size=3, nfo_body=b"abd")
    assert webdav_routes._etag(n1) != webdav_routes._etag(n2)


def test_webdav_href_prefers_panel_base_url(monkeypatch):
    req = SimpleNamespace(base_url="http://internal:8000/")
    monkeypatch.setattr(Telegram, "BASE_URL", "https://env.example", raising=False)
    assert webdav_routes._href(req, "t", "/Movies/A B", True) == f"{BASE}/webdav/t/Movies/A%20B/"
    monkeypatch.setattr(SettingsManager, "_current", Settings({"base_url": ""}))
    assert webdav_routes._href(req, "t", "/x.mkv", False) == "https://env.example/webdav/t/x.mkv"
    monkeypatch.setattr(Telegram, "BASE_URL", "", raising=False)
    assert webdav_routes._href(req, "t", "/", True) == "http://internal:8000/webdav/t/"


# ─────────────────────────────────────────────────────────────────────────────
# subtitles: kitsu/tmdb ids + ISO 639-2 lang
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def subs_client(monkeypatch):
    calls = {"details": [], "subs": []}

    async def media_details(**kw):
        calls["details"].append(kw)
        if kw.get("projection") == {"visibility": 1, "allowed_tokens": 1}:
            return {"visibility": "public"}
        if kw.get("kitsu_id") == 42:
            return {"imdb_id": "tt0042", "season_number": 2, "episode_number": 3}
        if kw.get("tmdb_id") == 7:
            return {"imdb_id": "tt0007"}
        return None

    async def subs_for(imdb_id, media_type, season, episode):
        calls["subs"].append((imdb_id, media_type, season, episode))
        return [{"name": "a.en.srt", "lang_code": "eng", "lang_label": "English", "msg_id": 1, "encoded": "x"}]

    async def fake_verify(token: str):
        return {"token": TOKEN, "is_admin": False}

    monkeypatch.setattr(stremio_routes.db, "get_media_details", media_details)
    monkeypatch.setattr(stremio_routes, "get_subtitles_for", subs_for)
    app = FastAPI()
    app.include_router(stremio_routes.router)
    app.dependency_overrides[verify_token] = fake_verify
    c = TestClient(app)
    c.calls = calls
    return c


def test_subtitles_kitsu_absolute_episode(subs_client):
    r = subs_client.get(f"/stremio/{TOKEN}/subtitles/series/kitsu:42:15.json").json()
    assert r["subtitles"] and r["subtitles"][0]["lang"] == "eng"
    assert subs_client.calls["subs"] == [("tt0042", "tv", 2, 3)]
    assert any(c.get("absolute_episode") == 15 and c.get("kitsu_id") == 42 for c in subs_client.calls["details"])


def test_subtitles_tmdb_movie(subs_client):
    r = subs_client.get(f"/stremio/{TOKEN}/subtitles/movie/tmdb:movie:7.json").json()
    assert r["subtitles"]
    assert subs_client.calls["subs"] == [("tt0007", "movie", None, None)]


def test_subtitles_unknown_kitsu_returns_empty(subs_client):
    assert subs_client.get(f"/stremio/{TOKEN}/subtitles/series/kitsu:99:1.json").json() == {"subtitles": []}
    assert subs_client.calls["subs"] == []


def test_subtitles_imdb_unchanged(subs_client):
    subs_client.get(f"/stremio/{TOKEN}/subtitles/series/tt0000001:1:2.json")
    assert subs_client.calls["subs"] == [("tt0000001", "tv", 1, 2)]


def test_subtitle_entries_iso_codes():
    subs = [
        {"name": "a.srt", "lang_code": "eng", "lang_label": "English", "msg_id": 1, "encoded": "e1"},
        {"name": "b.srt", "lang_code": "eng", "lang_label": "English", "msg_id": 2, "encoded": "e2"},
        {"name": "c.ass", "lang_code": "hi", "lang_label": "Hindi", "msg_id": 3, "encoded": "e3"},
        {"name": "d.srt", "lang_label": "Spanish", "msg_id": 4, "encoded": "e4"},
        {"name": "e.srt", "lang_code": "und", "lang_label": "Unknown", "msg_id": 5, "encoded": "e5"},
    ]
    out = subtitles.stremio_subtitle_entries(subs, "T", "https://b")
    assert [e["lang"] for e in out] == ["eng", "eng", "hin", "spa", "und"]
    assert [e["label"] for e in out] == ["English (1)", "English (2)", "Hindi", "Spanish", "Unknown"]
    assert out[2]["url"] == "https://b/sub/T/e3/subtitle.ass"
    assert len({e["id"] for e in out}) == 5


# ─────────────────────────────────────────────────────────────────────────────
# 404 stays 404
# ─────────────────────────────────────────────────────────────────────────────
def test_missing_media_returns_404(monkeypatch):
    d = _mock_db()
    monkeypatch.setattr(api_routes, "db", d)
    monkeypatch.setattr(template_routes, "db", d)
    app = FastAPI()
    app.add_api_route("/media/edit", template_routes.edit_media_page, methods=["GET"])
    app.add_api_route("/api/media/delete", api_routes.delete_media_api, methods=["DELETE"])
    app.add_api_route("/api/media/update", api_routes.update_media_api, methods=["PUT"])
    app.add_api_route("/api/media/details", api_routes.get_media_details_api, methods=["GET"])
    app.add_api_route("/api/media/delete-quality", api_routes.delete_movie_quality_api, methods=["DELETE"])
    app.dependency_overrides[require_auth] = lambda: True
    c = TestClient(app)
    q = "tmdb_id=999999999&db_index=1&media_type=movie"
    assert c.get(f"/media/edit?{q}").status_code == 404
    assert c.delete(f"/api/media/delete?{q}").status_code == 404
    assert c.put(f"/api/media/update?{q}", json={"title": "x"}).status_code == 404
    assert c.get(f"/api/media/details?{q}").status_code == 404
    assert c.delete("/api/media/delete-quality?tmdb_id=999999999&db_index=1&id=x").status_code == 404


# ─────────────────────────────────────────────────────────────────────────────
# dead links year
# ─────────────────────────────────────────────────────────────────────────────
def test_dead_links_report_release_year():
    d = _mock_db()

    async def go():
        await d.dbs["storage_1"]["movie"].insert_one({"tmdb_id": 1, "title": "M", "release_year": 2011,
                                                      "telegram": [{"id": "q", "is_dead": True, "name": "m.mkv"}]})
        await d.dbs["storage_1"]["tv"].insert_one({"tmdb_id": 2, "title": "S", "release_year": 2015, "seasons": [
            {"season_number": 1, "episodes": [{"episode_number": 1, "telegram": [{"id": "e", "is_dead": True}]}]}]})
        return await d.get_all_dead_links()

    links = run(go())
    assert {str(l["year"]) for l in links} == {"2011", "2015"}


# ─────────────────────────────────────────────────────────────────────────────
# admin caption currency
# ─────────────────────────────────────────────────────────────────────────────
def test_admin_review_caption_uses_plan_currency(monkeypatch):
    from Backend.pyrofork.plugins import subscription

    captions = []

    async def get_user(uid):
        return {"pending_payment": {"duration": 30, "price": 5, "currency": "USD", "admin_messages": []}}

    async def reject_payment(uid):
        return True

    monkeypatch.setattr(subscription, "db", SimpleNamespace(get_user=get_user, reject_payment=reject_payment))
    monkeypatch.setattr(subscription, "_approver_ids", lambda: [1])

    async def noop(*a, **k):
        return None

    async def get_users(uid):
        raise RuntimeError("offline")

    client = SimpleNamespace(send_message=noop, get_users=get_users, edit_message_caption=noop)

    async def edit_caption(text):
        captions.append(text)

    class _M:
        def group(self, i):
            return {1: "reject", 2: "55"}[i]

    cq = SimpleNamespace(
        from_user=SimpleNamespace(id=1, first_name="Admin", username=None),
        matches=[_M()],
        message=SimpleNamespace(id=9, edit_caption=edit_caption),
        answer=noop,
    )
    run(subscription.admin_review(client, cq))
    assert captions and "($5)" in captions[0] and "₹" not in captions[0]


# ─────────────────────────────────────────────────────────────────────────────
# token usage rollover
# ─────────────────────────────────────────────────────────────────────────────
def test_token_usage_rollover_concurrent_no_loss():
    d = _mock_db()
    coll = d.dbs["tracking"]["api_tokens"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = datetime.now(timezone.utc).strftime("%Y-%m")

    async def go():
        await coll.insert_one({"token": "t", "usage": {"total_bytes": 100,
                                                       "daily": {"date": "2000-01-01", "bytes": 50},
                                                       "monthly": {"month": "2000-01", "bytes": 70}}})
        await asyncio.gather(*(d.update_token_usage("t", n) for n in (1, 2, 3, 4)))
        await d.update_token_usage("t", 10)
        await d.update_token_usage("missing", 5)
        return await coll.find_one({"token": "t"}), await coll.count_documents({})

    doc, count = run(go())
    assert doc["usage"]["daily"] == {"date": today, "bytes": 20}
    assert doc["usage"]["monthly"] == {"month": month, "bytes": 20}
    assert doc["usage"]["total_bytes"] == 120
    assert count == 1


def test_token_usage_new_token_without_usage():
    d = _mock_db()
    coll = d.dbs["tracking"]["api_tokens"]

    async def go():
        await coll.insert_one({"token": "t"})
        await d.update_token_usage("t", 7)
        await d.update_token_usage("t", 3)
        return await coll.find_one({"token": "t"})

    doc = run(go())
    assert doc["usage"]["daily"]["bytes"] == 10 and doc["usage"]["monthly"]["bytes"] == 10
    assert doc["usage"]["total_bytes"] == 10


# ─────────────────────────────────────────────────────────────────────────────
# log rotation + tail
# ─────────────────────────────────────────────────────────────────────────────
def test_log_handler_rotates():
    from logging.handlers import RotatingFileHandler

    from Backend import logger as logger_module

    h = logger_module.file_handler
    assert isinstance(h, RotatingFileHandler) and h.maxBytes == 10 * 1024 * 1024 and h.backupCount == 3
    assert os.path.basename(h.baseFilename) == "log.txt"


def test_get_logs_reads_tail_only(tmp_path, monkeypatch):
    path = tmp_path / "log.txt"
    line = "x" * 99 + "\n"
    with open(path, "w") as f:
        for i in range(30000):
            f.write(f"{i:06d}" + line)
    monkeypatch.setattr(api_routes, "LOG_FILE", str(path))
    out = run(api_routes.get_logs_api(lines=5))
    assert out["status"] == "success"
    assert out["log"].splitlines() == [f"{i:06d}" + "x" * 99 for i in range(29995, 30000)]
    out = run(api_routes.get_logs_api(lines=2000))
    rows = out["log"].splitlines()
    assert len(rows) == 2000 and all(len(r) == 105 for r in rows)
    assert api_routes._tail_lines(str(path), 3, max_bytes=50) == ""  # no complete line inside 50 bytes


# ─────────────────────────────────────────────────────────────────────────────
# requirements
# ─────────────────────────────────────────────────────────────────────────────
def test_requirements_cover_direct_imports():
    reqs = {l.strip().lower() for l in open(os.path.join(ROOT, "requirements.txt")) if l.strip()}
    for name in ("aiohttp", "jinja2", "python-multipart", "itsdangerous", "zstandard", "requests"):
        assert name in reqs, name
    #----- pyproject left unchanged on purpose: start.sh's `uv run` would re-lock on every server
    assert '"aiohttp' not in open(os.path.join(ROOT, "pyproject.toml")).read()


# ─────────────────────────────────────────────────────────────────────────────
# search total across DBs + deep pages
# ─────────────────────────────────────────────────────────────────────────────
def test_search_total_counts_all_dbs():
    database_module._count_cache.clear()
    d = _mock_db(storages=3)

    async def go():
        for i in (1, 2, 3):
            await d.dbs[f"storage_{i}"]["movie"].insert_one({"tmdb_id": i, "title": f"Matrix {i}", "telegram": []})
        p1 = await d.search_documents("matrix", 1, 1)
        p3 = await d.search_documents("matrix", 3, 1)
        return p1, p3

    p1, p3 = run(go())
    assert p1["total_count"] == 3 and len(p1["results"]) == 1
    assert p3["total_count"] == 3 and len(p3["results"]) == 1
    assert p3["results"][0]["tmdb_id"] == 1


# ─────────────────────────────────────────────────────────────────────────────
# rescan merges duplicates in other DBs
# ─────────────────────────────────────────────────────────────────────────────
def test_replace_metadata_merges_into_other_db():
    d = _mock_db(storages=2)

    async def go():
        await d.dbs["storage_1"]["movie"].insert_one({"tmdb_id": -5, "imdb_id": "tg5", "title": "Wrong",
                                                      "telegram": [{"id": "q1", "quality": "720p"}]})
        await d.dbs["storage_2"]["movie"].insert_one({"tmdb_id": 7, "imdb_id": "tt7", "title": "Right",
                                                      "telegram": [{"id": "q2", "quality": "1080p"}]})
        out = await d.replace_media_metadata("movie", -5, 1, {"tmdb_id": 7, "imdb_id": "tt7", "title": "Right"})
        left = await d.dbs["storage_1"]["movie"].count_documents({})
        target = await d.dbs["storage_2"]["movie"].find_one({"tmdb_id": 7})
        return out, left, target

    out, left, target = run(go())
    assert left == 0
    assert [q["id"] for q in target["telegram"]] == ["q2", "q1"]
    assert out["db_index"] == 2 and out["tmdb_id"] == 7


def test_replace_metadata_same_db_still_merges():
    d = _mock_db(storages=2)

    async def go():
        c = d.dbs["storage_1"]["movie"]
        await c.insert_one({"tmdb_id": -5, "imdb_id": "tg5", "title": "Wrong", "telegram": [{"id": "q1"}]})
        await c.insert_one({"tmdb_id": 7, "imdb_id": "tt7", "title": "Right", "telegram": [{"id": "q2"}]})
        out = await d.replace_media_metadata("movie", -5, 1, {"tmdb_id": 7, "imdb_id": "tt7", "title": "Right"})
        return out, await c.count_documents({})

    out, count = run(go())
    assert count == 1 and out["db_index"] == 1 and {q["id"] for q in out["telegram"]} == {"q1", "q2"}


# ─────────────────────────────────────────────────────────────────────────────
# title+year fallback respects provider ids
# ─────────────────────────────────────────────────────────────────────────────
def test_find_existing_title_year_fallback_checks_ids():
    d = _mock_db()

    async def go():
        await d.dbs["storage_1"]["movie"].insert_one({"tmdb_id": 100, "imdb_id": "tt100", "title": "Heat", "release_year": 1995})
        a = await d._find_existing_media("movie", "tt999", 999, "Heat", 1995, 1)
        b = await d._find_existing_media("movie", None, None, "Heat", 1995, 1)
        c = await d._find_existing_media("movie", "tg123", -123, "Heat", 1995, 1)
        e = await d._find_existing_media("movie", "tt100", None, "Heat", 1995, 1)
        return a, b, c, e

    a, b, c, e = run(go())
    assert a == (None, None, None)
    assert b[0]["tmdb_id"] == 100 and c[0]["tmdb_id"] == 100 and e[0]["tmdb_id"] == 100


# ─────────────────────────────────────────────────────────────────────────────
# local IP detection
# ─────────────────────────────────────────────────────────────────────────────
def test_lookup_ip_private_ranges():
    for ip in ("127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.1", "172.31.255.255", "::1", "fe80::1", "fd00::1",
               "", "not-an-ip", "0.0.0.0"):
        assert analytics._is_local_ip(ip), ip
    for ip in ("172.217.1.1", "172.15.0.1", "172.32.0.1", "8.8.8.8", "2606:4700::1111"):
        assert not analytics._is_local_ip(ip), ip
    out = run(analytics.lookup_ip("172.20.0.5"))
    assert out["country"] == "Local"


# ─────────────────────────────────────────────────────────────────────────────
# own bot pool failure cached
# ─────────────────────────────────────────────────────────────────────────────
def test_pool_failure_is_cached(monkeypatch):
    calls = []

    async def start_pool(bots):
        calls.append(1)
        return {}

    monkeypatch.setattr(own_bots, "_start_pool", start_pool)
    monkeypatch.setattr(own_bots, "_pools", {})
    monkeypatch.setattr(own_bots, "_pool_failed", {})
    td = {"token": "t", "own_bots": {"bots": [{"token": "x"}]}}

    async def go():
        assert await own_bots.pool_for(td) is None
        assert await own_bots.pool_for(td) is None
        assert len(calls) == 1
        own_bots._pool_failed["t"] -= own_bots.POOL_RETRY_AFTER + 1
        assert await own_bots.pool_for(td) is None
        assert len(calls) == 2
        await own_bots.stop_pool("t")
        assert "t" not in own_bots._pool_failed

    run(go())


def test_copy_lock_is_per_token():
    import inspect
    assert "_copy_locks.setdefault(token" in inspect.getsource(own_bots._copy)


# ─────────────────────────────────────────────────────────────────────────────
# login session cleanup / finalize race
# ─────────────────────────────────────────────────────────────────────────────
def test_finalize_missing_entry_raises_clean_error(monkeypatch):
    monkeypatch.setattr(session_auth, "_PENDING", {})
    with pytest.raises(ValueError):
        run(session_auth._finalize("nope"))


def test_expired_pending_login_rejected(monkeypatch):
    client = SimpleNamespace()
    monkeypatch.setattr(session_auth, "_PENDING", {"old": {"client": client, "phone": "+1", "hash": "h",
                                                           "ts": time.time() - session_auth._PENDING_TTL - 1}})
    with pytest.raises(ValueError, match="expired"):
        run(session_auth.submit_code("old", "123"))
    with pytest.raises(ValueError, match="expired"):
        run(session_auth.submit_password("old", "pw"))


def test_pending_cleanup_scheduled(monkeypatch):
    disconnected = []

    async def disconnect():
        disconnected.append(1)

    real_sleep = asyncio.sleep
    delays = []

    async def fast_sleep(delay, *a, **k):
        delays.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(session_auth, "_PENDING_TTL", 0)
    monkeypatch.setattr(session_auth, "_PENDING", {"x": {"client": SimpleNamespace(disconnect=disconnect), "ts": time.time() - 1}})

    async def go():
        monkeypatch.setattr(session_auth.asyncio, "sleep", fast_sleep)
        session_auth._schedule_cleanup()
        for _ in range(5):
            await real_sleep(0)
        monkeypatch.setattr(session_auth.asyncio, "sleep", real_sleep)

    run(go())
    assert disconnected == [1] and session_auth._PENDING == {} and delays == [5]


# ─────────────────────────────────────────────────────────────────────────────
# salted IP hash
# ─────────────────────────────────────────────────────────────────────────────
def test_request_ip_hash_is_keyed(monkeypatch):
    a = requests_manager._hash_ip("1.2.3.4")
    assert a != hashlib.sha256(b"1.2.3.4").hexdigest()[:16]
    assert a == requests_manager._hash_ip("1.2.3.4") and len(a) == 16
    monkeypatch.setattr(SettingsManager, "_current", Settings({"session_secret": "other"}))
    assert requests_manager._hash_ip("1.2.3.4") != a


# ─────────────────────────────────────────────────────────────────────────────
# global search movie year
# ─────────────────────────────────────────────────────────────────────────────
def test_global_search_drops_wrong_year_movies():
    v = global_search._validate_name
    assert v("Dune.2021.1080p.WEB.mkv", "Dune", None, None, 2021)
    assert v("Dune.2022.1080p.WEB.mkv", "Dune", None, None, 2021)  # ±1 tolerance
    assert v("Dune.1984.1080p.BluRay.mkv", "Dune", None, None, 2021) is None
    assert v("Dune.1080p.WEB.mkv", "Dune", None, None, 2021)  # no year in name → kept
    assert v("Dune.1984.1080p.BluRay.mkv", "Dune", None, None, None)  # no requested year
    assert v("Dune.1984.1080p.BluRay.mkv", "Dune", None, None, "2021") is None
    assert v("Show.S01E02.2010.mkv", "Show", 1, 2, 2021)  # series unaffected


# ─────────────────────────────────────────────────────────────────────────────
# formatter cache: identical output to the reference implementation
# ─────────────────────────────────────────────────────────────────────────────
FILENAMES = [
    "Dune.Part.Two.2024.2160p.UHD.BluRay.REMUX.DV.HDR10.HEVC.TrueHD.Atmos.7.1.ITA.ENG-GROUP.mkv",
    "Man.of.Steel.2013.720p.BluRay.x264.Hindi.English.ESub-XYZ.mkv",
    "The.Office.S02E05.Halloween.1080p.NF.WEB-DL.DDP5.1.H.264-NTb.mkv",
    "[SubsPlease] Frieren - 12 (1080p) [ABCDEF12].mkv",
    "Movie.Name.2020.REPACK.PROPER.UNRATED.Remastered.480p.HDTV.mp4",
    "Some File.mkv.001",
    "noext",
]


def _old_formatter():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reference_stream_formatter.py")
    spec = importlib.util.spec_from_file_location("_old_sf", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_formatter_output_identical_to_old():
    old = _old_formatter()
    templates = [(t["name"], t["description"]) for t in stream_formatter.PRESETS.values()]
    templates.append(("{debug.json}", "{debug.jsonf}"))
    templates.append(("{stream.languages::join(',')}", "{stream.visualTags::join('|')}{stream.filename}"))
    kw = dict(addon_name="Telegram", channel="Chan", is_split=True, parts=2, proxied=True,
              meta={"queryType": "movie", "type": "movie", "title": "X"})
    for name in FILENAMES:
        for _ in range(2):  # second pass is served from the cache
            assert stream_formatter.parse_filename(name) == old.parse_filename(name)
            new_pv = stream_formatter.build_parse_value(name, 123456789, **kw)
            old_pv = old.build_parse_value(name, 123456789, **kw)
            for n, d in templates:
                assert stream_formatter.render(n, new_pv) == old.render(n, old_pv), (name, n)
                assert stream_formatter.render(d, new_pv) == old.render(d, old_pv), (name, d)
            assert new_pv["debug"]["json"] == old_pv["debug"]["json"]
            assert new_pv["debug"].get("jsonf") == old_pv["debug"]["jsonf"]


def test_formatter_cache_returns_independent_copies():
    a = stream_formatter.parse_filename(FILENAMES[0])
    a["languages"].append("Klingon")
    assert "Klingon" not in stream_formatter.parse_filename(FILENAMES[0])["languages"]


def test_formatter_debug_is_lazy(monkeypatch):
    dumps = []
    real = stream_formatter.json.dumps
    monkeypatch.setattr(stream_formatter.json, "dumps", lambda *a, **k: dumps.append(1) or real(*a, **k))
    pv = stream_formatter.build_parse_value(FILENAMES[1], 1)
    stream_formatter.render("{stream.resolution}", pv)
    assert dumps == []
    assert pv["debug"]["json"].startswith("{")
    assert len(dumps) == 2


# ─────────────────────────────────────────────────────────────────────────────
# auto catalogs
# ─────────────────────────────────────────────────────────────────────────────
def test_rebuild_empties_enabled_catalog_without_items():
    d = _mock_db()
    coll = d.dbs["tracking"]["custom_catalogs"]

    async def go():
        await coll.insert_one({"auto": True, "auto_key": "auto_top_rated", "name": "Top Rated", "visible": True,
                               "items": [{"tmdb_id": 1, "db_index": 1, "media_type": "movie"}], "item_count": 1})
        await auto_catalog._rebuild_auto_catalogs(d, {}, {"Top Rated", "Anime"})
        return await coll.find_one({"auto_key": "auto_top_rated"}), await coll.count_documents({})

    doc, count = run(go())
    assert doc["items"] == [] and doc["item_count"] == 0 and doc["visible"] is True
    assert count == 1  # no empty "Anime" catalog created


def test_latest_releases_ages_out_for_synced_docs():
    year = datetime.utcnow().year
    old = {"release_year": year - 3}
    assert auto_catalog._with_recent(old, ["Latest Releases", "Top Rated"]) == ["Top Rated"]
    assert auto_catalog._with_recent({"release_year": year}, ["Top Rated"]) == ["Latest Releases", "Top Rated"]
    assert auto_catalog._with_recent({}, ["Latest Releases"]) == []


def test_sync_run_refreshes_stale_recent_tag(monkeypatch):
    d = _mock_db()
    year = datetime.utcnow().year
    now = datetime.utcnow()

    async def go():
        await d.dbs["tracking"]["state"].insert_one({"_id": "auto_catalog_settings", "latest_releases_default": True,
                                                     "enabled_keys": ["latest_releases"], "configured": True})
        await d.dbs["storage_1"]["movie"].insert_one({
            "tmdb_id": 1, "title": "Old", "release_year": year - 3, "release_date": f"{year - 3}-01-01",
            "auto_tags": ["Latest Releases"], "updated_on": now,
            "auto_catalog": {"synced": True, "synced_at": now, "source_updated_on": now},
        })
        await d.dbs["tracking"]["custom_catalogs"].insert_one({
            "auto": True, "auto_key": "auto_latest_releases", "name": "Latest Releases",
            "items": [{"tmdb_id": 1, "db_index": 1, "media_type": "movie"}], "item_count": 1})
        monkeypatch.setattr(auto_catalog, "tmdb_api_key", lambda: "")
        monkeypatch.setattr(auto_catalog, "has_auto_catalog_settings", lambda db: _true())
        monkeypatch.setattr(auto_catalog, "_enabled_catalog_names", lambda db: _names())
        await auto_catalog.run_auto_catalog_sync(d, force=True)
        doc = await d.dbs["storage_1"]["movie"].find_one({"tmdb_id": 1})
        cat = await d.dbs["tracking"]["custom_catalogs"].find_one({"auto_key": "auto_latest_releases"})
        return doc, cat

    async def _true():
        return True

    async def _names():
        return {"Latest Releases"}

    doc, cat = run(go())
    assert doc["auto_tags"] == []
    assert cat["items"] == [] and cat["item_count"] == 0


class _Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


def test_tmdb_rate_limit_not_marked_synced(monkeypatch):
    for cache in (auto_catalog._TMDB_DETAILS_CACHE, auto_catalog._TMDB_PROVIDERS_CACHE, auto_catalog._TMDB_FIND_CACHE):
        cache.clear()
    monkeypatch.setattr(auto_catalog, "tmdb_api_key", lambda: "k")
    updates = []

    async def update_document(media_type, tmdb_id, db_index, data):
        updates.append(data)
        return True

    fake_db = SimpleNamespace(update_document=update_document)
    year = datetime.utcnow().year
    doc = {"tmdb_id": 555, "title": "T", "release_year": year, "rating": 8, "media_type": "movie", "db_index": 1}

    class _Client:
        def __init__(self, status):
            self.status = status

        async def get(self, url, params=None):
            return _Resp(self.status, {"original_language": "en", "genres": []})

    async def go(status):
        return await auto_catalog._classify_one(fake_db, _Client(status), asyncio.Semaphore(1), dict(doc),
                                                {"Latest Releases", "Top Rated"})

    _, cls = run(go(429))
    assert updates == []
    assert set(cls["auto_tags"]) >= {"Latest Releases", "Top Rated"}
    assert (("movie", 555) not in auto_catalog._TMDB_DETAILS_CACHE)

    _, cls = run(go(200))
    assert updates and updates[0]["auto_catalog"]["synced"] is True

    #----- 404 = title missing on TMDB: cached as empty and still marked synced
    for cache in (auto_catalog._TMDB_DETAILS_CACHE, auto_catalog._TMDB_PROVIDERS_CACHE):
        cache.clear()
    updates.clear()
    run(go(404))
    assert updates and updates[0]["auto_catalog"]["synced"] is True


# ─────────────────────────────────────────────────────────────────────────────
# restart stops clients before exec
# ─────────────────────────────────────────────────────────────────────────────
def test_restart_stops_connected_clients(monkeypatch):
    stopped = []

    def mk(name, connected=True):
        async def stop():
            stopped.append(name)
        return SimpleNamespace(stop=stop, is_connected=connected)

    bot, user, extra, off = mk("bot"), mk("user"), mk("extra"), mk("off", False)
    monkeypatch.setattr(api_routes, "StreamBot", bot)
    monkeypatch.setattr(api_routes.botmod, "Userbot", user)
    monkeypatch.setattr(api_routes, "multi_clients", {0: bot, 1: extra, 2: off})
    run(api_routes._stop_clients_before_exec())
    assert sorted(stopped) == ["bot", "extra", "user"]
