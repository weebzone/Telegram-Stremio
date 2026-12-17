import asyncio
import os
import sys
import time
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

import Backend
import Backend.pyrofork.bot as botmod
from Backend.fastapi.routes import api_routes, template_routes
from Backend.helper import database as database_module
from Backend.helper import low_quality, scan_manager, skip_channel
from Backend.helper.database import Database
from Backend.helper.encrypt import encode_string
from Backend.helper.low_quality import detect_low_quality
from Backend.helper.settings_manager import Settings, SettingsManager

CHANNEL = 1234567890


def run(coro):
    return asyncio.run(coro)


def enc(chat_id=CHANNEL, msg_id=1) -> str:
    return run(encode_string({"chat_id": chat_id, "msg_id": msg_id}))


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


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", _settings())
    monkeypatch.setattr(database_module, "invalidate_webdav_cache", lambda: None)
    monkeypatch.setattr(database_module, "mark_webdav_cache_stale", lambda: None)
    monkeypatch.setattr(scan_manager, "invalidate_webdav_cache", lambda: None)
    monkeypatch.setattr(Backend, "MANUAL_SESSION", None, raising=False)


def _mock_db(storages: int = 1) -> Database:
    client = AsyncMongoMockClient()
    d = Database()
    d.dbs = {"tracking": client["track"]}
    for i in range(1, storages + 1):
        d.dbs[f"storage_{i}"] = client[f"s{i}"]
    d.current_db_index = storages
    return d


# ─────────────────────────────────────────────────────────────────────────────
# Detection
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name,label", [
    ("Movie.2024.HDCAM.x264.mkv", "CAM"),
    ("Movie 2024 CamRip", "CAM"),
    ("Movie.2024.Cam-Rip.mkv", "CAM"),
    ("Movie_2024_HQ_CAM.mp4", "CAM"),
    ("Movie (2024) CAM.mkv.001", "CAM"),
    ("Movie.2024.HD-TS.mkv", "TS"),
    ("Movie.2024.HD.TS.x264.mkv", "TS"),
    ("Movie.2024.HDTS.mkv", "TS"),
    ("Movie [TS] 2024", "TS"),
    ("Movie.2024.TELESYNC.mkv", "TS"),
    ("Movie.2024.HDTSRip.mkv", "TS"),
    ("Movie.2024.PreDVDRip.mkv", "TS"),
    ("Movie.2024.Pre-DVD.mkv", "TS"),
    ("Movie.2024.PDVD.mkv", "TS"),
    ("Movie.2024.TC.mkv", "TC"),
    ("Movie.2024.HDTC.mkv", "TC"),
    ("Movie.2024.Telecine.mkv", "TC"),
    ("Movie.2024.SCR.mkv", "SCR"),
    ("Movie.2024.Screener.mkv", "SCR"),
    ("Movie.2024.DVDScr.mkv", "SCR"),
    ("Movie.2024.DVD-Scr.mkv", "SCR"),
    ("Movie.2024.TS.mkv", "TS"),
    ("Movie.2024.TC.mp4.zip", "TC"),
    ("Movie 2024 Hindi (HQ-CAM) 720p\nJoin our channel", "CAM"),
    ("Movie (2024) Hindi HDTS 720p x264 AAC.mkv", "TS"),
    ("Movie (2025) 720p PreDVD x264 [ Hindi AAC2.0 ].mkv", "TS"),
    ("Movie (2022) 720p DVDScr x264 [ Hindi AAC2.0 ].mkv", "SCR"),
    ("Movie.2024.HDTS.1080p.WEB-DL.mkv", "TS"),
    ("Movie.2024.HDTC.WEBRip.mkv", "TC"),
])
def test_detects_low_quality(name, label):
    assert detect_low_quality(name) == label


@pytest.mark.parametrize("name", [
    "Its.Always.Sunny.In.Philadelphia.S01E01.mkv",
    "Cats.2019.1080p.WEB-DL.mkv",
    "Scream.2022.1080p.BluRay.mkv",
    "Scrubs.S01E01.mkv",
    "Camera.Obscura.2021.mkv",
    "Camp.Rock.2008.mkv",
    "Tsunami.2004.mkv",
    "Tsotsi.2005.mkv",
    "Batman.1989.mkv",
    "TCL.Show.2020.mkv",
    "Hits.2020.mkv",
    "Movie.2024.1080p.WEB-DL.ts",
    "Movie.2024.1080p.WEB-DL.TS",
    "Movie.2024.1080p.ts.001",
    "Movie.2024.1080p.TS.zip",
    "Movie.2024.BluRay.m2ts",
    "Movie.2024.HDRip.mkv",
    "Movie.2024.DVDRip.mkv",
    "Movie.2024.1080p.WEB-DL.DD5.1.H.264.mkv",
    #----- bare TC/TS next to a proper source is not a low-quality tag
    "Movie (2004) TC 1080p 10bit Bluray x265 HEVC [Hindi DD 5.1 + English AAC 5.1] ESub.mkv",
    "Movie (2011) TC 720p BrRip x265 HEVC [Hindi AAC 5.1] MSubs.mkv",
    "Movie 2010 TC 1080p UHD 10bit x265 HEVC ESub.mkv",
    "Show (2024) S02E10 1080p WEB-DL x264 [ Hindi ].ts.mkv",
    "Movie.2024.SCR.1080p.WEBRip.mkv",
    "",
    None,
])
def test_ignores_normal_names(name):
    assert detect_low_quality(name) is None


def test_detect_checks_every_name():
    assert detect_low_quality(None, "", "Movie.2024.1080p.mkv", "Movie.2024.HDCAM.mkv") == "CAM"
    assert detect_low_quality("Movie.2024.1080p.mkv", "Movie.2024.WEBRip.mkv") is None


# ─────────────────────────────────────────────────────────────────────────────
# Tools page: scan and purge
# ─────────────────────────────────────────────────────────────────────────────
def _q(name, msg_id, quality="1080p"):
    return {"quality": quality, "name": name, "size": "1 GB", "id": enc(msg_id=msg_id)}


def _seed_library(d):
    movies = [
        {"tmdb_id": 1, "title": "Alpha", "release_year": 2024, "telegram": [_q("Alpha.2024.HDCAM.mkv", 1)]},
        {"tmdb_id": 2, "title": "Beta", "release_year": 2023,
         "telegram": [_q("Beta.2023.HDTS.mkv", 2, "720p"), _q("Beta.2023.1080p.WEB-DL.mkv", 3)]},
        {"tmdb_id": 3, "title": "Cats", "release_year": 2019, "telegram": [_q("Cats.2019.1080p.mkv", 4)]},
    ]
    show = {"tmdb_id": 10, "title": "Show", "release_year": 2022, "seasons": [
        {"season_number": 1, "episodes": [
            {"episode_number": 1, "telegram": [_q("Show.S01E01.CAM.mkv", 5)]},
            {"episode_number": 2, "telegram": [_q("Show.S01E02.TC.mkv", 6), _q("Show.S01E02.1080p.mkv", 7)]},
            {"episode_number": 3, "telegram": [_q("Show.S01E03.1080p.mkv", 8)]},
        ]},
    ]}

    async def go():
        await d.dbs["storage_1"]["movie"].insert_many(movies)
        await d.dbs["storage_2"]["tv"].insert_one(show)
    run(go())


def test_scan_finds_entries_across_movies_and_tv():
    d = _mock_db(2)
    _seed_library(d)
    lm = scan_manager.LowQualityManager()
    lm.bind_db(d)
    run(lm._run())

    assert lm.state["status"] == "completed"
    assert lm.state["scanned"] == 4
    by_name = {e["name"]: e for e in lm.state["entries"]}
    assert set(by_name) == {"Alpha.2024.HDCAM.mkv", "Beta.2023.HDTS.mkv", "Show.S01E01.CAM.mkv", "Show.S01E02.TC.mkv"}

    alpha = by_name["Alpha.2024.HDCAM.mkv"]
    assert alpha["label"] == "CAM" and alpha["only_file"] is True
    assert alpha["media_type"] == "movie" and alpha["db_index"] == 1 and alpha["tmdb_id"] == 1
    assert alpha["link"] == f"https://t.me/c/{CHANNEL}/1"

    assert by_name["Beta.2023.HDTS.mkv"]["only_file"] is False
    ep1 = by_name["Show.S01E01.CAM.mkv"]
    assert (ep1["season"], ep1["episode"], ep1["db_index"], ep1["only_file"]) == (1, 1, 2, True)
    assert by_name["Show.S01E02.TC.mkv"]["only_file"] is False


def test_scan_link_uses_first_split_part():
    d = _mock_db()
    split_id = run(encode_string({"parts": [{"chat_id": CHANNEL, "msg_id": 40}, {"chat_id": CHANNEL, "msg_id": 41}]}))

    async def go():
        await d.dbs["storage_1"]["movie"].insert_one({"tmdb_id": 5, "title": "Gamma", "telegram": [
            {"quality": "720p", "name": "Gamma.CAM.mkv", "size": "2 GB", "id": split_id},
            {"quality": "720p", "name": "Gamma.TS.mkv", "size": "2 GB", "id": "not-decodable"},
        ]})
        lm = scan_manager.LowQualityManager()
        lm.bind_db(d)
        await lm._run()
        return {e["name"]: e["link"] for e in lm.state["entries"]}

    links = run(go())
    assert links == {"Gamma.CAM.mkv": f"https://t.me/c/{CHANNEL}/40", "Gamma.TS.mkv": ""}


@pytest.mark.parametrize("delete_file", [False, True])
def test_purge_deletes_selected_with_flag(delete_file):
    d = _mock_db(2)
    _seed_library(d)
    calls = []
    real_delete = d.delete_media_by_stream_id

    async def spy(stream_id, delete_file=False):
        calls.append((stream_id, delete_file))
        return await real_delete(stream_id, delete_file=False)

    d.delete_media_by_stream_id = spy

    async def go():
        lm = scan_manager.LowQualityManager()
        lm.bind_db(d)
        await lm._run()
        ids = {e["name"]: e["id"] for e in lm.state["entries"]}
        target = [ids["Beta.2023.HDTS.mkv"], ids["Show.S01E02.TC.mkv"], "unknown-id"]
        result = await lm.purge(target, delete_file=delete_file)
        assert result["ok"] and result["total"] == 2
        await lm._purge_task
        return lm, ids

    lm, ids = run(go())
    assert calls == [(ids["Beta.2023.HDTS.mkv"], delete_file), (ids["Show.S01E02.TC.mkv"], delete_file)]
    assert lm.state["purge_status"] == "completed" and lm.state["purged"] == 2
    assert {e["name"] for e in lm.state["entries"]} == {"Alpha.2024.HDCAM.mkv", "Show.S01E01.CAM.mkv"}

    beta = run(d.dbs["storage_1"]["movie"].find_one({"tmdb_id": 2}))
    assert [q["name"] for q in beta["telegram"]] == ["Beta.2023.1080p.WEB-DL.mkv"]


def test_purge_refreshes_only_file_flag():
    d = _mock_db()
    qualities = [_q("Delta.CAM.mkv", 1), _q("Delta.HDTS.mkv", 2)]

    async def go():
        await d.dbs["storage_1"]["movie"].insert_one({"tmdb_id": 7, "title": "Delta", "telegram": qualities})
        lm = scan_manager.LowQualityManager()
        lm.bind_db(d)
        await lm._run()
        assert all(not e["only_file"] for e in lm.state["entries"])
        cam = next(e["id"] for e in lm.state["entries"] if e["label"] == "CAM")
        await lm.purge([cam])
        await lm._purge_task
        return lm.state["entries"]

    entries = run(go())
    assert len(entries) == 1 and entries[0]["only_file"] is True


def test_purge_without_selection_is_refused():
    lm = scan_manager.LowQualityManager()
    lm.bind_db(_mock_db())
    assert run(lm.purge([]))["ok"] is False


def test_low_quality_api_routes():
    d = _mock_db(2)
    _seed_library(d)
    lm = scan_manager.LowQualityManager()
    lm.bind_db(d)
    app = FastAPI()

    @app.post("/start")
    async def _start():
        return await api_routes.start_low_quality_check_api()

    @app.get("/status")
    async def _status():
        return await api_routes.low_quality_check_status_api()

    @app.post("/purge")
    async def _purge(payload: dict | None = None):
        return await api_routes.purge_low_quality_api(payload)

    original = api_routes.low_quality_manager
    api_routes.low_quality_manager = lm
    try:
        with TestClient(app) as client:
            assert client.post("/purge", json={}).status_code == 400
            assert client.post("/start").json()["ok"] is True
            for _ in range(100):
                data = client.get("/status").json()["data"]
                if not data["is_running"]:
                    break
                time.sleep(0.02)
            assert data["status"] == "completed" and data["count"] == 4
    finally:
        api_routes.low_quality_manager = original


# ─────────────────────────────────────────────────────────────────────────────
# Blocking CAM/TS uploads (receiver and back-scan)
# ─────────────────────────────────────────────────────────────────────────────
class _Bot:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    async def send_message(self, chat_id, text, **kwargs):
        if self.fail:
            raise RuntimeError("bot offline")
        self.sent.append((chat_id, text))


def _message(caption=None, file_name="Movie.2024.1080p.WEB-DL.mkv", msg_id=11):
    async def reply_text(*args, **kwargs):
        return None
    video = SimpleNamespace(file_name=file_name, file_size=1024, height=1080, width=1920)
    return SimpleNamespace(
        id=msg_id, caption=caption, caption_entities=None, video=video, document=None,
        chat=SimpleNamespace(id=int(f"-100{CHANNEL}"), title="Movies", username=None),
        reply_text=reply_text,
    )


@pytest.fixture
def gate(monkeypatch):
    routed, bot = [], _Bot()

    async def fake_route(client, message, **kwargs):
        routed.append(message.id)

    monkeypatch.setattr(skip_channel, "route_to_skip_channel", fake_route)
    monkeypatch.setattr(botmod, "StreamBot", bot)
    return SimpleNamespace(routed=routed, bot=bot)


def test_gate_skip_without_skip_channel(monkeypatch):
    #----- No skip channel set: the CAM upload is not indexed and the original message is left alone
    copied, deleted = [], []

    async def copy(chat):
        copied.append(chat)

    msg = _message(None, "Movie.2024.HDCAM.mkv")
    msg.copy = copy
    monkeypatch.setattr(SettingsManager, "_current", _settings(
        low_quality_upload_mode="skip", skip_channel="", delete_on_metadata_fail=True))

    async def fake_delete(chat_id, msg_id):
        deleted.append(msg_id)
    import Backend.helper.task_manager as task_manager
    monkeypatch.setattr(task_manager, "delete_message", fake_delete)
    assert run(low_quality.block_low_quality_upload(None, msg)) is True
    assert copied == [] and deleted == []


@pytest.mark.parametrize("caption,file_name", [
    ("Movie 2024 HDCAM", "Movie.2024.1080p.mkv"),
    (None, "Movie.2024.HDCAM.mkv"),
    ("Movie 2024 1080p", "Movie.2024.CamRip.mkv"),
])
def test_gate_modes(monkeypatch, gate, caption, file_name):
    msg = _message(caption, file_name)

    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="off"))
    assert run(low_quality.block_low_quality_upload(None, msg)) is False
    assert gate.routed == [] and gate.bot.sent == []

    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="skip"))
    assert run(low_quality.block_low_quality_upload(None, msg)) is True
    assert gate.routed == [11] and gate.bot.sent == []

    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="skip_notify"))
    assert run(low_quality.block_low_quality_upload(None, msg)) is True
    assert gate.routed == [11, 11]
    assert len(gate.bot.sent) == 1
    owner, text = gate.bot.sent[0]
    assert owner == 1000 and "CAM" in text and file_name in text and "Movies" in text


def test_gate_ignores_normal_files(monkeypatch, gate):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="skip_notify"))
    assert run(low_quality.block_low_quality_upload(None, _message("Its Always Sunny S01E01"))) is False
    assert gate.routed == [] and gate.bot.sent == []


def test_gate_survives_failures(monkeypatch):
    async def broken_route(client, message, **kwargs):
        raise RuntimeError("copy failed")

    monkeypatch.setattr(skip_channel, "route_to_skip_channel", broken_route)
    monkeypatch.setattr(botmod, "StreamBot", _Bot(fail=True))
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode="skip_notify"))
    assert run(low_quality.block_low_quality_upload(None, _message("Movie 2024 HDTS"))) is True


def test_unknown_mode_falls_back_to_off():
    assert _settings(low_quality_upload_mode="delete").low_quality_upload_mode == "off"
    assert _settings().low_quality_upload_mode == "off"


@pytest.mark.parametrize("mode,blocked", [("off", False), ("skip", True), ("skip_notify", True)])
def test_receiver_skips_low_quality(monkeypatch, gate, mode, blocked):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode=mode))

    async def go():
        from Backend.pyrofork.plugins import receiver
        looked_up = []

        async def fake_metadata(*args, **kwargs):
            looked_up.append(args[0])
            return None

        async def fake_receiver_route(client, message, **kwargs):
            return None

        monkeypatch.setattr(receiver, "metadata", fake_metadata)
        monkeypatch.setattr(receiver, "route_to_skip_channel", fake_receiver_route)
        await receiver.file_receive_handler(None, _message(caption="Movie 2024 HDTS 720p", file_name="Movie.2024.720p.mkv"))
        return looked_up

    looked_up = run(go())
    assert (looked_up == []) is blocked
    assert gate.routed == ([11] if blocked else [])
    assert len(gate.bot.sent) == (1 if mode == "skip_notify" else 0)


@pytest.mark.parametrize("mode,blocked", [("off", False), ("skip", True), ("skip_notify", True)])
def test_back_scan_skips_low_quality(monkeypatch, gate, mode, blocked):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_upload_mode=mode))
    sm = scan_manager.ScanManager()
    sm._db = _mock_db()
    sm.state["counters"] = sm._blank_counters()
    looked_up = []

    async def fake_metadata(*args, **kwargs):
        looked_up.append(args[0])
        return None

    async def no_route(client, message, **kwargs):
        return None

    monkeypatch.setattr(scan_manager, "metadata", fake_metadata)
    monkeypatch.setattr(scan_manager, "route_to_skip_channel", no_route)

    run(sm._handle_message(None, _message(caption=None, file_name="Movie.2024.HDCAM.mkv"), int(f"-100{CHANNEL}")))
    assert (looked_up == []) is blocked
    assert sm.state["counters"]["skipped_low_quality"] == (1 if blocked else 0)
    assert gate.routed == ([11] if blocked else [])


# ─────────────────────────────────────────────────────────────────────────────
# Auto-replace when a better copy arrives
# ─────────────────────────────────────────────────────────────────────────────
def _movie_meta(name_quality="1080p", **extra):
    meta = {
        "media_type": "movie", "tmdb_id": 99, "imdb_id": "tt0000099", "title": "Epsilon",
        "year": 2024, "rate": 7.0, "genres": [], "description": "", "poster": "", "backdrop": "",
        "logo": "", "cast": [], "runtime": "", "quality": name_quality,
    }
    meta.update(extra)
    return meta


def _tv_meta(**extra):
    meta = _movie_meta(media_type="tv", tmdb_id=77, imdb_id="tt0000077", title="Zeta")
    meta.update({"season_number": 1, "episode_number": 1, "episode_title": "Ep 1",
                 "episode_backdrop": "", "episode_overview": "", "episode_released": ""})
    meta.update(extra)
    return meta


def _insert(d, meta, msg_id, name):
    return run(d.insert_media({**meta, "encoded_string": enc(msg_id=msg_id)},
                              channel=CHANNEL, msg_id=msg_id, size="1 GB", name=name))


@pytest.fixture
def deletions(monkeypatch):
    queued = []

    async def fake_queue(self, quality):
        queued.append(quality.get("name"))

    monkeypatch.setattr(Database, "_queue_quality_deletion", fake_queue)
    return queued


def _movie_names(d):
    doc = run(d.dbs["storage_1"]["movie"].find_one({"tmdb_id": 99}))
    return sorted(q["name"] for q in doc["telegram"])


@pytest.mark.parametrize("delete_file", [False, True])
def test_auto_replace_removes_cam_when_web_dl_arrives(monkeypatch, deletions, delete_file):
    monkeypatch.setattr(SettingsManager, "_current", _settings(
        low_quality_auto_replace=True, low_quality_auto_replace_delete_file=delete_file))
    d = _mock_db()
    _insert(d, _movie_meta("720p"), 1, "Epsilon.2024.HDCAM.mkv")
    _insert(d, _movie_meta("480p"), 2, "Epsilon.2024.HDTS.mkv")
    _insert(d, _movie_meta("1080p"), 3, "Epsilon.2024.1080p.WEB-DL.mkv")
    assert _movie_names(d) == ["Epsilon.2024.1080p.WEB-DL.mkv"]
    assert sorted(deletions) == (["Epsilon.2024.HDCAM.mkv", "Epsilon.2024.HDTS.mkv"] if delete_file else [])


@pytest.mark.parametrize("delete_file", [False, True])
def test_auto_replace_drops_every_cam_resolution(monkeypatch, deletions, delete_file):
    #----- 2x 720p + 4x 1080p CAM copies, then a single HD 720p: every CAM copy goes, the HD one stays
    monkeypatch.setattr(SettingsManager, "_current", _settings(
        low_quality_auto_replace=True, low_quality_auto_replace_delete_file=delete_file))
    d = _mock_db()
    cams = [("720p", "Eta.2024.HDCAM.720p.v1.mkv"), ("720p", "Eta.2024.HDCAM.720p.v2.mkv")] + [
        ("1080p", f"Eta.2024.HDCAM.1080p.v{i}.mkv") for i in range(1, 5)]
    for msg_id, (quality, name) in enumerate(cams, 1):
        _insert(d, _movie_meta(quality), msg_id, name)
    assert len(_movie_names(d)) == 6
    _insert(d, _movie_meta("720p"), 50, "Eta.2024.720p.WEB-DL.mkv")
    assert _movie_names(d) == ["Eta.2024.720p.WEB-DL.mkv"]
    assert sorted(deletions) == (sorted(n for _, n in cams) if delete_file else [])


def test_auto_replace_off_keeps_cam(deletions):
    d = _mock_db()
    _insert(d, _movie_meta("720p"), 1, "Epsilon.2024.HDCAM.mkv")
    _insert(d, _movie_meta("1080p"), 2, "Epsilon.2024.1080p.WEB-DL.mkv")
    assert _movie_names(d) == ["Epsilon.2024.1080p.WEB-DL.mkv", "Epsilon.2024.HDCAM.mkv"]
    assert deletions == []


def test_auto_replace_ignores_new_cam(monkeypatch, deletions):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_auto_replace=True))
    d = _mock_db()
    _insert(d, _movie_meta("720p"), 1, "Epsilon.2024.HDCAM.mkv")
    _insert(d, _movie_meta("480p"), 2, "Epsilon.2024.HDTS.mkv")
    assert _movie_names(d) == ["Epsilon.2024.HDCAM.mkv", "Epsilon.2024.HDTS.mkv"]


def test_auto_replace_is_per_episode(monkeypatch, deletions):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_auto_replace=True))
    d = _mock_db()
    _insert(d, _tv_meta(episode_number=1), 1, "Zeta.S01E01.CAM.mkv")
    _insert(d, _tv_meta(episode_number=2), 2, "Zeta.S01E02.CAM.mkv")
    _insert(d, _tv_meta(episode_number=1, quality="1080p"), 3, "Zeta.S01E01.1080p.WEB-DL.mkv")

    doc = run(d.dbs["storage_1"]["tv"].find_one({"tmdb_id": 77}))
    eps = {e["episode_number"]: [q["name"] for q in e["telegram"]] for e in doc["seasons"][0]["episodes"]}
    assert eps == {1: ["Zeta.S01E01.1080p.WEB-DL.mkv"], 2: ["Zeta.S01E02.CAM.mkv"]}


def test_auto_replace_failure_keeps_ingestion(monkeypatch, deletions):
    monkeypatch.setattr(SettingsManager, "_current", _settings(low_quality_auto_replace=True))

    def broken(*names):
        if any("WEB-DL" in (n or "") for n in names):
            return None
        raise RuntimeError("detector failed")

    d = _mock_db()
    _insert(d, _movie_meta("720p"), 1, "Epsilon.2024.HDCAM.mkv")
    monkeypatch.setattr(database_module, "detect_low_quality", broken)
    assert _insert(d, _movie_meta("1080p"), 2, "Epsilon.2024.1080p.WEB-DL.mkv") is not None
    assert _movie_names(d) == ["Epsilon.2024.1080p.WEB-DL.mkv", "Epsilon.2024.HDCAM.mkv"]


# ─────────────────────────────────────────────────────────────────────────────
# Settings save and media edit badge
# ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def saved(monkeypatch):
    store = {}

    async def fake_update(db, payload):
        store.update(payload)
        return {}

    monkeypatch.setattr(api_routes.SettingsManager, "update", fake_update)
    monkeypatch.setattr(api_routes, "uses_default_password", lambda: False)
    return store


def test_settings_save_accepts_low_quality_keys(saved):
    run(api_routes.update_settings_api({
        "low_quality_upload_mode": "skip_notify",
        "low_quality_auto_replace": 1,
        "low_quality_auto_replace_delete_file": 0,
    }))
    assert saved["low_quality_upload_mode"] == "skip_notify"
    assert saved["low_quality_auto_replace"] is True
    assert saved["low_quality_auto_replace_delete_file"] is False


def test_settings_save_rejects_unknown_mode(saved):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        run(api_routes.update_settings_api({"low_quality_upload_mode": "delete"}))
    assert exc.value.status_code == 400
    assert saved == {}


def test_media_edit_badge_rendering():
    env = template_routes.templates.env
    row = env.from_string(
        "{% set lq_label = low_quality_label(quality.name or '') %}"
        "{% if lq_label %}<span class=\"lq-tag\">{{ lq_label }}</span>{% endif %}"
    )
    assert row.render(quality={"name": "Movie.2024.HDTS.mkv"}) == '<span class="lq-tag">TS</span>'
    assert row.render(quality={"name": "Movie.2024.1080p.WEB-DL.ts"}) == ""
    assert row.render(quality={"name": None}) == ""

    source = env.loader.get_source(env, "media_edit.html")[0]
    assert source.count("low_quality_label(quality.name or '')") == 2
