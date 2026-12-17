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
from pyrogram.errors import AuthBytesInvalid

from Backend.fastapi.routes import stream_routes
from Backend.fastapi.security.tokens import verify_token
from Backend.helper import custom_dl, virtual_dl
from Backend.helper.custom_dl import ACTIVE_STREAMS, ByteStreamer, range_plan
from Backend.helper.encrypt import encode_string
from Backend.helper.metadata import episode_maps
from Backend.helper.settings_manager import Settings, SettingsManager
from Backend.pyrofork.bot import work_loads

LIBRARY_CHAT = "1234567890"
TOKEN = "tok-abc"


#----- Helpers: deterministic file bytes and a fake Telegram-backed ByteStreamer
def make_data(n: int) -> bytes:
    return bytes((i * 7 + i // 251) % 256 for i in range(n))


class FakeSession:
    def __init__(self, data: bytes):
        self.data = data
        self.calls = []

    async def send(self, query):
        self.calls.append((query.offset, query.limit))
        return SimpleNamespace(bytes=self.data[query.offset:query.offset + query.limit])


def fake_file_id(size: int, name: str = "video.mkv"):
    return SimpleNamespace(
        dc_id=4, media_id=1, access_hash=2, file_reference=b"r", thumbnail_size="",
        file_size=size, file_name=name, mime_type="video/x-matroska", local_id=None, chat_id=None,
    )


def fake_streamer(data_by_file: dict) -> ByteStreamer:
    #----- Bypass __init__ so no background tasks are started
    s = object.__new__(ByteStreamer)
    s.client = SimpleNamespace(media_sessions={})
    s.client_index = 0
    s._file_id_cache = {}
    s._session_lock = asyncio.Lock()
    s._tasks = []
    sessions = {key: FakeSession(d) for key, d in data_by_file.items()}

    async def _get_media_session(file_id):
        return sessions[file_id.media_id]

    s._get_media_session = _get_media_session
    s.sessions = sessions
    return s


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(SettingsManager, "_current", Settings({
        "session_secret": "test-secret",
        "auth_channels": [f"-100{LIBRARY_CHAT}"],
        "base_url": "https://example.test",
        "cf_stream_mode": "off",
    }))

    async def _log(_):
        return None

    monkeypatch.setattr(custom_dl, "db", SimpleNamespace(log_stream_stats=_log))
    ACTIVE_STREAMS.clear()
    saved = dict(work_loads)
    work_loads.clear()
    work_loads[0] = 0
    yield
    ACTIVE_STREAMS.clear()
    work_loads.clear()
    work_loads.update(saved)


async def collect(gen) -> bytes:
    out = bytearray()
    async for c in gen:
        out.extend(c)
    return bytes(out)


#----- 1. range_plan + the real consumer cut logic, brute force over every (start, end)
def test_range_plan_matches_slicing_exhaustively():
    cs = 16
    for size in (1, 15, 16, 17, 48, 70):
        data = make_data(size)
        for start in range(size):
            for end in range(start, size):
                offset, first, last, count = range_plan(start, end, cs)
                assert offset % cs == 0 and offset <= start
                chunks = [data[offset + i * cs: offset + (i + 1) * cs] for i in range(count)]
                assert all(chunks), (size, start, end)
                out = bytearray()
                for i, chunk in enumerate(chunks, 1):
                    if count == 1:
                        out += chunk[first:last]
                    elif i == 1:
                        out += chunk[first:]
                    elif i == count:
                        out += chunk[:last]
                    else:
                        out += chunk
                assert bytes(out) == data[start:end + 1], (size, start, end)


def test_range_plan_known_cases():
    mb = 1024 * 1024
    assert range_plan(0, 0, mb) == (0, 0, 1, 1)
    assert range_plan(mb - 1, mb, mb) == (0, mb - 1, 1, 2)
    assert range_plan(mb, 2 * mb - 1, mb) == (mb, 0, mb, 1)
    assert range_plan(0, mb - 1, mb) == (0, 0, mb, 1)


def test_prefetch_stream_real_generator_ranges():
    cs = 16
    size = 70
    data = make_data(size)

    async def run():
        s = fake_streamer({1: data})
        fid = fake_file_id(size)
        cases = [(0, 0), (15, 16), (16, 31), (15, 15), (0, size - 1), (size - 1, size - 1),
                 (5, 9), (31, 32), (17, 63), (64, size - 1)]
        for start, end in cases:
            for par in (1, 3):
                offset, first, last, count = range_plan(start, end, cs)
                gen = await s.prefetch_stream(
                    file_id=fid, client_index=0, offset=offset, first_part_cut=first,
                    last_part_cut=last, part_count=count, chunk_size=cs, prefetch=par, parallelism=par,
                )
                assert await collect(gen) == data[start:end + 1], (start, end, par)
        assert work_loads[0] == 0

    asyncio.run(run())


def test_virtual_generator_spans_parts():
    cs = 16
    sizes = [20, 33, 16, 7]
    datas = [make_data(n + i)[i:] for i, n in enumerate(sizes)]
    whole = b"".join(datas)

    async def run():
        s = fake_streamer({i + 1: d for i, d in enumerate(datas)})
        parts, cum = [], 0
        for i, d in enumerate(datas):
            fid = fake_file_id(len(d))
            fid.media_id = i + 1
            parts.append({"index": i, "chat_id": 1, "msg_id": i + 1, "file_id": fid, "size": len(d), "cum_start": cum})
            cum += len(d)
        for start in range(0, cum, 3):
            for end in range(start, cum, 5):
                gen = virtual_dl.virtual_stream_generator(
                    parts=parts, start=start, end=end, chunk_size=cs, streamer=s, client_index=0,
                    request=None, meta={}, stream_id="v", parallelism=2, prefetch_count=2,
                )
                assert await collect(gen) == whole[start:end + 1], (start, end)
        assert work_loads[0] == 0

    asyncio.run(run())


#----- 2 + 6. Lazy registry/work_load: nothing until iterated, released on finish and on early close
def test_prefetch_stream_registers_lazily_and_releases():
    async def run():
        data = make_data(100)
        s = fake_streamer({1: data})
        fid = fake_file_id(100)
        gen = await s.prefetch_stream(
            file_id=fid, client_index=0, offset=0, first_part_cut=0, last_part_cut=4,
            part_count=7, chunk_size=16, prefetch=1, parallelism=1, stream_id="lazy",
        )
        assert "lazy" not in ACTIVE_STREAMS and work_loads[0] == 0
        first = await gen.__anext__()
        assert first == data[:16]
        assert ACTIVE_STREAMS["lazy"]["status"] == "active" and work_loads[0] == 1
        await gen.aclose()
        assert work_loads[0] == 0
        assert ACTIVE_STREAMS["lazy"]["status"] != "active"
        assert ACTIVE_STREAMS["lazy"]["total_bytes"] == 16

        #----- Never iterated: just dropped
        gen2 = await s.prefetch_stream(
            file_id=fid, client_index=0, offset=0, first_part_cut=0, last_part_cut=4,
            part_count=7, chunk_size=16, prefetch=1, parallelism=1, stream_id="never",
        )
        del gen2
        assert "never" not in ACTIVE_STREAMS and work_loads[0] == 0

    asyncio.run(run())


def test_virtual_generator_early_close_releases_part():
    async def run():
        data = make_data(200)
        s = fake_streamer({1: data})
        fid = fake_file_id(200)
        parts = [{"index": 0, "chat_id": 1, "msg_id": 1, "file_id": fid, "size": 200, "cum_start": 0}]
        gen = virtual_dl.virtual_stream_generator(
            parts=parts, start=0, end=199, chunk_size=16, streamer=s, client_index=0,
            request=None, meta={}, stream_id="vz", parallelism=1, prefetch_count=1,
        )
        await gen.__anext__()
        assert work_loads[0] == 1
        await gen.aclose()
        assert work_loads[0] == 0

    asyncio.run(run())


#----- /dl end to end through media_streamer (1 MiB chunks), GET vs HEAD
FILE_SIZE = 3 * 1024 * 1024 + 12345


@pytest.fixture
def dl(monkeypatch):
    data = make_data(FILE_SIZE)
    s = fake_streamer({1: data})
    fid = fake_file_id(FILE_SIZE)
    usage = []

    async def fake_verify(token: str):
        return {"name": "u"}

    async def fake_db_client(fetch):
        return 0, s, await fetch(s)

    async def get_props(chat_id, message_id):
        return fid

    async def noop(*a, **k):
        return None

    async def fake_track(stream_id, token, token_data):
        usage.append(stream_id)

    async def title(*a):
        return "Title"

    s.get_file_properties = get_props
    monkeypatch.setattr(stream_routes, "_db_client", fake_db_client)
    monkeypatch.setattr(stream_routes, "record_stream_start", noop)
    monkeypatch.setattr(stream_routes, "track_usage", fake_track)
    monkeypatch.setattr(stream_routes, "_lookup_title", title)

    #----- unsigned ids must be stored in the library DB
    async def stored(stream_id):
        return True
    from Backend.helper import stream_sig
    monkeypatch.setattr(stream_sig, "_is_stored_id", stored)

    app = FastAPI()
    app.include_router(stream_routes.router)
    app.dependency_overrides[verify_token] = fake_verify
    sid = asyncio.run(encode_string({"chat_id": int(LIBRARY_CHAT), "msg_id": 5}))
    return SimpleNamespace(client=TestClient(app), url=f"/dl/{TOKEN}/{sid}/video.mkv",
                           data=data, usage=usage, streamer=s)


@pytest.mark.parametrize("rng,start,end", [
    ("bytes=0-0", 0, 0),
    ("bytes=1048575-1048576", 1048575, 1048576),
    ("bytes=1048576-2097151", 1048576, 2097151),
    ("bytes=0-1048575", 0, 1048575),
    ("bytes=2097152-2097152", 2097152, 2097152),
    ("bytes=-100", FILE_SIZE - 100, FILE_SIZE - 1),
    ("bytes=3145000-", 3145000, FILE_SIZE - 1),
    (f"bytes={FILE_SIZE - 1}-{FILE_SIZE - 1}", FILE_SIZE - 1, FILE_SIZE - 1),
    ("bytes=5-999999999", 5, FILE_SIZE - 1),
])
def test_dl_get_ranges(dl, rng, start, end):
    r = dl.client.get(dl.url, headers={"Range": rng})
    assert r.status_code == 206
    assert r.headers["content-range"] == f"bytes {start}-{end}/{FILE_SIZE}"
    assert int(r.headers["content-length"]) == end - start + 1
    assert r.content == dl.data[start:end + 1]
    assert work_loads[0] == 0
    assert len(dl.usage) == 1


def test_dl_get_full_and_unsatisfiable(dl):
    r = dl.client.get(dl.url)
    assert r.status_code == 200 and r.content == dl.data
    assert dl.client.get(dl.url, headers={"Range": f"bytes={FILE_SIZE}-"}).status_code == 416


def test_dl_head_has_no_side_effects(dl):
    for rng in (None, "bytes=0-0", "bytes=1048575-1048576"):
        h = {"Range": rng} if rng else {}
        head = dl.client.head(dl.url, headers=h)
        assert not ACTIVE_STREAMS and work_loads[0] == 0 and dl.usage == []
        assert dl.streamer.sessions[1].calls == []
        get = dl.client.get(dl.url, headers=h)
        assert head.status_code == get.status_code
        for k in ("content-type", "content-length", "content-range", "accept-ranges", "content-disposition"):
            assert head.headers.get(k) == get.headers.get(k), k
        dl.usage.clear()
        ACTIVE_STREAMS.clear()
        dl.streamer.sessions[1].calls.clear()


#----- 3. Media session is cached only after successful auth
class _FakeStorage:
    async def test_mode(self):
        return False

    async def dc_id(self):
        return 2

    async def auth_key(self):
        return b"k" * 256


class _FakeSessionCls:
    instances = []

    def __init__(self, client, dc, auth_key, test_mode, is_media=False):
        self.stopped = False
        _FakeSessionCls.instances.append(self)

    async def start(self):
        pass

    async def stop(self):
        self.stopped = True

    async def send(self, q):
        return True


def _media_streamer(monkeypatch, invoke):
    class _Auth:
        def __init__(self, *a):
            pass

        async def create(self):
            return b"a" * 256

    async def fast_sleep(_):
        return None

    _FakeSessionCls.instances = []
    monkeypatch.setattr(custom_dl, "Session", _FakeSessionCls)
    monkeypatch.setattr(custom_dl, "Auth", _Auth)
    monkeypatch.setattr(asyncio, "sleep", fast_sleep)
    s = object.__new__(ByteStreamer)
    s.client = SimpleNamespace(media_sessions={}, storage=_FakeStorage(), invoke=invoke)
    s._session_lock = asyncio.Lock()
    return s


def test_media_session_not_cached_when_auth_fails(monkeypatch):
    async def invoke(_):
        raise AuthBytesInvalid()

    s = _media_streamer(monkeypatch, invoke)

    async def run():
        with pytest.raises(ConnectionError):
            await s._get_media_session(SimpleNamespace(dc_id=4))
        assert 4 not in s.client.media_sessions
        assert _FakeSessionCls.instances[-1].stopped

    asyncio.run(run())


def test_media_session_unexpected_error_stops_session(monkeypatch):
    async def invoke(_):
        raise RuntimeError("boom")

    s = _media_streamer(monkeypatch, invoke)

    async def run():
        with pytest.raises(RuntimeError):
            await s._get_media_session(SimpleNamespace(dc_id=4))
        assert 4 not in s.client.media_sessions and _FakeSessionCls.instances[-1].stopped

    asyncio.run(run())


def test_media_session_cached_on_success(monkeypatch):
    async def invoke(_):
        return SimpleNamespace(id=1, bytes=b"x")

    s = _media_streamer(monkeypatch, invoke)

    async def run():
        sess = await s._get_media_session(SimpleNamespace(dc_id=4))
        assert s.client.media_sessions[4] is sess and not sess.stopped
        assert await s._get_media_session(SimpleNamespace(dc_id=4)) is sess
        #----- same DC as the client: no import needed
        home = await s._get_media_session(SimpleNamespace(dc_id=2))
        assert s.client.media_sessions[2] is home

    asyncio.run(run())


#----- 4. Speed test reuses one ByteStreamer per client; dropping cancels its tasks
def test_get_streamer_reused_and_drop_cancels(monkeypatch):
    async def run():
        created = []

        class _Fake:
            _instances = {}

            def __init__(self, client, index=-1):
                self.client = client
                self.client_index = index
                self.closed = False
                created.append(self)

            async def get_file_properties(self, *a):
                raise RuntimeError("no file")

            def close(self):
                self.closed = True

        monkeypatch.setattr(custom_dl, "ByteStreamer", _Fake)
        monkeypatch.setattr(custom_dl, "_streamers", {})
        client = object()
        for _ in range(3):
            res = await custom_dl._speed_test_single_client(client, 7, 1, 2)
            assert res["error"] == "no file"
        assert len(created) == 1 and created[0].client_index == 7
        assert stream_routes._get_streamer is not None
        custom_dl.drop_streamer(client)
        assert created[0].closed and client not in custom_dl._streamers

    asyncio.run(run())


def test_bytestreamer_close_cancels_tasks():
    async def run():
        class _Storage:
            async def test_mode(self):
                return False

            async def dc_id(self):
                await asyncio.sleep(3600)

        s = ByteStreamer(SimpleNamespace(storage=_Storage(), media_sessions={}))
        await asyncio.sleep(0)
        s.close()
        await asyncio.gather(*s._tasks, return_exceptions=True)
        assert all(t.cancelled() for t in s._tasks)

    asyncio.run(run())


def test_stream_routes_share_streamer_cache():
    assert stream_routes._streamer_by_client is custom_dl._streamers


#----- 5. Episode maps: failed loads are remembered, parsing works from disk (incl. stale copy)
class _FailClient:
    def __init__(self):
        self.calls = 0

    async def get(self, url):
        self.calls += 1
        raise OSError("offline")


@pytest.fixture
def maps(monkeypatch, tmp_path):
    fc = _FailClient()

    async def get_client():
        return fc

    monkeypatch.setattr(episode_maps, "_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(episode_maps, "_get_client", get_client)
    for name, val in (("_anime_lists", {}), ("_anime_lists_by_imdb", {}), ("_anime_lists_loaded_at", 0.0),
                      ("_anime_lists_retry_at", 0.0), ("_anibridge", {}), ("_anibridge_loaded_at", 0.0),
                      ("_anibridge_retry_at", 0.0)):
        monkeypatch.setattr(episode_maps, name, val)
    return SimpleNamespace(client=fc, dir=tmp_path)


def test_anime_lists_failure_backoff(maps):
    async def run():
        assert await episode_maps.ensure_anime_lists() == {}
        assert await episode_maps.ensure_anime_lists() == {}
        assert maps.client.calls == 1
        assert episode_maps._anime_lists_retry_at > time.time()
        assert await episode_maps.ensure_anibridge() == {}
        assert await episode_maps.ensure_anibridge() == {}
        assert maps.client.calls == 3

    asyncio.run(run())


def test_anime_lists_stale_disk_fallback(maps):
    xml = b'<anime-list><anime anidbid="42" tvdbid="100" defaulttvdbseason="1" imdbid="tt0000042"><name>X</name></anime></anime-list>'
    path = maps.dir / "anime-list-master.xml"
    path.write_bytes(xml)
    old = time.time() - 3 * 24 * 3600
    os.utime(path, (old, old))
    (maps.dir / "mappings.min.json").write_bytes(b'{"$meta": 1, "anidb:42": {"tvdb:100:s1": ["1-12"]}}')
    os.utime(maps.dir / "mappings.min.json", (old, old))

    async def run():
        lists = await episode_maps.ensure_anime_lists()
        assert 42 in lists
        assert episode_maps._anime_lists_by_imdb.get("tt0000042")
        assert episode_maps._anime_lists_retry_at == 0.0
        bridge = await episode_maps.ensure_anibridge()
        assert "anidb:42" in bridge and "$meta" not in bridge

    asyncio.run(run())


def test_anime_lists_fresh_disk_no_download(maps):
    (maps.dir / "anime-list-master.xml").write_bytes(
        b'<anime-list><anime anidbid="7" tvdbid="1"><name>Y</name></anime></anime-list>')

    async def run():
        assert 7 in await episode_maps.ensure_anime_lists()
        assert maps.client.calls == 0

    asyncio.run(run())
