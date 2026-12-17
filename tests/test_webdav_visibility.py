import asyncio
import base64
import os
import sys
import time
from urllib.parse import quote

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

from Backend.config import Telegram
from Backend.fastapi.routes import webdav_routes
from Backend.helper import webdav_fs
from Backend.helper.visibility import token_can_view
from Backend.helper.webdav_fs import VNode, WebDAVFilesystem, apply_visibility

OWNER_ID = 1000
OWNER = {"token": "owner-token", "user_id": OWNER_ID}
FRIEND = {"token": "friend-token", "user_id": 2000}
STRANGER = {"token": "stranger-token", "user_id": 3000}
TOKENS = {t["token"]: t for t in (OWNER, FRIEND, STRANGER)}


class _Cursor:
    def __init__(self, docs):
        self._docs = list(docs)

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for doc in self._docs:
            yield dict(doc)


class _Collection:
    def __init__(self, docs):
        self.docs = docs
        self.projections = []

    def find(self, query, projection=None):
        self.projections.append(projection)
        return _Cursor(self.docs)


MOVIE_DOCS = [
    {"tmdb_id": 1, "title": "Open Movie", "release_year": 2020,
     "telegram": [{"quality": "1080p", "id": "s1", "name": "open.mkv", "size": "1 GB"}]},
    {"tmdb_id": 2, "title": "Secret Movie", "release_year": 2021, "visibility": "owner",
     "telegram": [{"quality": "720p", "id": "s2", "name": "secret.mkv", "size": "1 GB"}]},
    {"tmdb_id": 3, "title": "Friends Movie", "release_year": 2022, "visibility": "tokens",
     "allowed_tokens": ["friend-token"],
     "telegram": [{"quality": "720p", "id": "s3", "name": "friends.mp4", "size": "1 GB"}]},
]

TV_DOCS = [
    {"tmdb_id": 10, "title": "Hidden Show", "release_year": 2019, "visibility": "owner",
     "seasons": [{"season_number": 1, "episodes": [
         {"episode_number": 1, "title": "Pilot",
          "telegram": [{"quality": "1080p", "id": "e1", "name": "ep1.mkv", "size": "500 MB"}]},
     ]}]},
]


def _walk(node):
    yield node
    for child in node.children.values():
        yield from _walk(child)


def _fake_tree():
    root = VNode(path="/", name="", is_dir=True)
    movies = VNode(path="/Movies", name="Movies", is_dir=True)
    root.children["Movies"] = movies
    root.children["TV Shows"] = VNode(path="/TV Shows", name="TV Shows", is_dir=True)

    def movie(folder, visibility, tokens):
        node = VNode(path=f"/Movies/{folder}", name=folder, is_dir=True)
        nfo = f"{folder}.nfo"
        node.children[nfo] = VNode(
            path=f"/Movies/{folder}/{nfo}", name=nfo, is_dir=False, size=5,
            content_type="text/xml; charset=utf-8", kind="movie_nfo", nfo_body=b"<x/>\n",
        )
        video = f"{folder} - 1080p.mkv"
        node.children[video] = VNode(
            path=f"/Movies/{folder}/{video}", name=video, is_dir=False, size=100,
            content_type="video/x-matroska", kind="movie_video", stream_id="abc",
        )
        apply_visibility(node, visibility, tokens)
        movies.children[folder] = node

    movie("Open Movie (2020)", "public", [])
    movie("Secret Movie (2021)", "owner", [])
    movie("Friends Movie (2022)", "tokens", ["friend-token"])
    movie("<img src=x onerror=alert(1)> & \"Co\"", "public", [])
    return root


@pytest.fixture(autouse=True)
def _owner(monkeypatch):
    monkeypatch.setattr(Telegram, "OWNER_ID", OWNER_ID)


@pytest.fixture
def client(monkeypatch):
    fake_fs = WebDAVFilesystem()
    fake_fs._root = _fake_tree()
    fake_fs._built_at = time.time()

    async def fake_build():
        return _fake_tree()

    monkeypatch.setattr(fake_fs, "_build_tree", fake_build)

    async def fake_verify(token):
        if token not in TOKENS:
            raise webdav_routes.HTTPException(status_code=401, detail="bad token")
        return dict(TOKENS[token])

    monkeypatch.setattr(webdav_routes, "fs", fake_fs)
    monkeypatch.setattr(webdav_routes, "verify_token", fake_verify)
    monkeypatch.setattr(webdav_routes, "_webdav_credentials", lambda: ("", ""))

    app = FastAPI()
    app.include_router(webdav_routes.router)
    with TestClient(app) as c:
        c.fake_fs = fake_fs
        yield c


def _propfind(client, token, path="Movies/", depth="1"):
    return client.request("PROPFIND", f"/webdav/{token}/{path}", headers={"Depth": depth})


def test_build_tree_propagates_visibility(monkeypatch):
    movies = _Collection(MOVIE_DOCS)
    shows = _Collection(TV_DOCS)
    monkeypatch.setattr(webdav_fs.db, "dbs", {"storage_1": {"movie": movies, "tv": shows}}, raising=False)

    root = asyncio.run(WebDAVFilesystem()._build_tree())

    assert root.visibility == "public"
    assert root.children["Movies"].visibility == "public"
    assert root.children["TV Shows"].visibility == "public"

    open_movie = root.children["Movies"].children["Open Movie (2020)"]
    secret = root.children["Movies"].children["Secret Movie (2021)"]
    friends = root.children["Movies"].children["Friends Movie (2022)"]
    show = root.children["TV Shows"].children["Hidden Show (2019)"]

    assert all(n.visibility == "public" for n in _walk(open_movie))
    assert len(list(_walk(secret))) >= 3
    assert all(n.visibility == "owner" for n in _walk(secret))
    assert all(n.visibility == "tokens" and n.allowed_tokens == ["friend-token"] for n in _walk(friends))
    kinds = {n.kind for n in _walk(show)}
    assert {"show_nfo", "season_nfo", "episode_video", "episode_nfo"} <= kinds
    assert all(n.visibility == "owner" for n in _walk(show))

    assert movies.projections and movies.projections[0].get("visibility") == 1
    assert shows.projections and shows.projections[0].get("allowed_tokens") == 1
    assert shows.projections[0].get("seasons") == 1


def test_apply_visibility_reaches_all_descendants():
    root = _fake_tree()
    folder = root.children["Movies"].children["Open Movie (2020)"]
    apply_visibility(folder, "tokens", ["x"])
    assert all(n.visibility == "tokens" and n.allowed_tokens == ["x"] for n in _walk(folder))
    assert root.children["Movies"].visibility == "public"


def test_token_can_view_rules():
    assert token_can_view("owner", [], OWNER)
    assert token_can_view("tokens", [], OWNER)
    assert not token_can_view("owner", [], STRANGER)
    assert token_can_view("tokens", ["friend-token"], FRIEND)
    assert not token_can_view("tokens", ["friend-token"], STRANGER)
    assert token_can_view("public", [], STRANGER)
    assert token_can_view("public", [], None)
    assert not token_can_view("tokens", ["friend-token"], None)


def test_propfind_listing_hides_restricted(client):
    body = _propfind(client, "stranger-token").text
    assert "Open%20Movie" in body
    assert "Secret%20Movie" not in body
    assert "Friends%20Movie" not in body

    body = _propfind(client, "friend-token").text
    assert "Friends%20Movie" in body
    assert "Secret%20Movie" not in body

    body = _propfind(client, "owner-token").text
    assert "Secret%20Movie" in body
    assert "Friends%20Movie" in body


def test_html_listing_hides_restricted(client):
    body = client.get("/webdav/stranger-token/Movies/").text
    assert "Open Movie (2020)" in body
    assert "Secret Movie" not in body
    assert "Friends Movie" not in body

    body = client.get("/webdav/owner-token/Movies/").text
    assert "Secret Movie (2021)" in body


def test_restricted_paths_return_404(client):
    folder = "Movies/Secret%20Movie%20(2021)/"
    nfo = "Movies/Secret%20Movie%20(2021)/Secret%20Movie%20(2021).nfo"
    video = "Movies/Secret%20Movie%20(2021)/Secret%20Movie%20(2021)%20-%201080p.mkv"

    assert _propfind(client, "stranger-token", folder).status_code == 404
    assert _propfind(client, "stranger-token", nfo, depth="0").status_code == 404
    assert client.get(f"/webdav/stranger-token/{folder}").status_code == 404
    assert client.get(f"/webdav/stranger-token/{nfo}").status_code == 404
    assert client.head(f"/webdav/stranger-token/{nfo}").status_code == 404
    assert client.head(f"/webdav/stranger-token/{video}").status_code == 404
    assert client.get(f"/webdav/stranger-token/{video}").status_code == 404

    assert _propfind(client, "owner-token", folder).status_code == 207
    assert client.get(f"/webdav/owner-token/{nfo}").status_code == 200
    assert client.head(f"/webdav/owner-token/{video}").status_code == 200


def test_root_folders_stay_public(client):
    body = _propfind(client, "stranger-token", "").text
    assert "Movies" in body
    assert "TV%20Shows" in body


def test_refresh_requires_owner(client):
    assert client.post("/webdav/stranger-token/refresh").status_code == 403
    assert client.post("/webdav/friend-token/refresh").status_code == 403

    first = client.post("/webdav/owner-token/refresh")
    assert first.status_code == 200
    assert first.json()["refreshed"] is True

    second = client.post("/webdav/owner-token/refresh")
    assert second.status_code == 200
    assert second.json()["refreshed"] is False


def test_html_listing_escapes_names(client):
    body = client.get("/webdav/stranger-token/Movies/").text
    assert "<img src=x onerror=alert(1)>" not in body
    assert "&lt;img src=x onerror=alert(1)&gt; &amp; &quot;Co&quot;/" in body


def test_html_listing_escapes_vpath(client):
    folder = quote('<img src=x onerror=alert(1)> & "Co"', safe="")
    response = client.get(f"/webdav/stranger-token/Movies/{folder}/")
    assert response.status_code == 200
    assert "<img src=x onerror=alert(1)>" not in response.text
    assert "Index of /Movies/&lt;img src=x onerror=alert(1)&gt; &amp; &quot;Co&quot;" in response.text


def test_basic_auth_uses_constant_time_compare(monkeypatch):
    monkeypatch.setattr(webdav_routes, "_webdav_credentials", lambda: ("user", "pass"))

    class _Req:
        def __init__(self, value):
            self.headers = {"Authorization": "Basic " + base64.b64encode(value.encode()).decode()}

    assert webdav_routes._basic_ok(_Req("user:pass"))
    assert not webdav_routes._basic_ok(_Req("user:wrong"))
    assert not webdav_routes._basic_ok(_Req("other:pass"))


def test_invalidate_blocks_stale_tree():
    built = []

    async def scenario():
        fs = WebDAVFilesystem(cache_ttl=900)

        async def fake_build():
            node = VNode(path="/", name=str(len(built)), is_dir=True)
            built.append(node)
            return node

        fs._build_tree = fake_build
        first = await fs.ensure_tree()
        fs.invalidate()
        second = await fs.ensure_tree()
        return first, second

    first, second = asyncio.run(scenario())
    assert first is not second
    assert len(built) == 2


def test_expired_tree_served_while_rebuilding():
    async def scenario():
        fs = WebDAVFilesystem(cache_ttl=900)
        old = VNode(path="/", name="old", is_dir=True)
        fs._root = old
        fs._built_at = time.time() - 10_000
        calls = []

        async def fake_build():
            calls.append(1)
            await asyncio.sleep(0)
            return VNode(path="/", name="new", is_dir=True)

        fs._build_tree = fake_build
        served = await asyncio.gather(fs.ensure_tree(), fs.ensure_tree())
        await fs._bg_task
        return served, fs._root, calls

    served, current, calls = asyncio.run(scenario())
    assert all(n.name == "old" for n in served)
    assert current.name == "new"
    assert len(calls) == 1
