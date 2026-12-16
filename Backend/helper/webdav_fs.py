"""
Virtual filesystem for WebDAV backed by Telegram-Stremio MongoDB.

Layout (stable paths):

  /
  ├── Movies/
  │   └── Title (Year)/
  │       ├── Title (Year) - 1080p.mkv
  │       ├── Title (Year).nfo
  │       └── poster.jpg
  └── TV Shows/
      └── Show Name (Year)/
          ├── tvshow.nfo
          └── Season 01/
              ├── season.nfo
              ├── Show Name S01E01 - Episode Title - 1080p.mkv
              └── Show Name S01E01 - Episode Title.nfo
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from Backend import db
from Backend.helper.nfo_generator import episode_nfo, movie_nfo, season_nfo, tvshow_nfo
from Backend.logger import LOGGER


#----- sanitize a single path segment for Windows / media-server friendliness
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name: str, max_len: int = 120) -> str:
    s = _INVALID.sub("", (name or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        s = "Unknown"
    return s[:max_len]


def movie_folder_name(doc: Dict[str, Any]) -> str:
    title = doc.get("title_english") or doc.get("title") or "Unknown"
    year = doc.get("release_year")
    base = safe_name(title)
    if year:
        return f"{base} ({year})"
    tmdb = doc.get("tmdb_id")
    if tmdb:
        return f"{base} {{tmdb-{tmdb}}}"
    return base


def show_folder_name(doc: Dict[str, Any]) -> str:
    return movie_folder_name(doc)


def quality_ext(name: str) -> str:
    n = (name or "").lower()
    for ext in (".mkv", ".mp4", ".avi", ".mov", ".m4v", ".webm", ".ts"):
        if n.endswith(ext):
            return ext
    return ".mkv"


def pick_best_quality(qualities: Optional[List[dict]]) -> Optional[dict]:
    if not qualities:
        return None
    order = {"2160p": 0, "4k": 0, "1440p": 1, "1080p": 2, "720p": 3, "480p": 4, "360p": 5}
    def key(q):
        ql = str(q.get("quality") or "").lower()
        return order.get(ql, 50)
    return sorted(qualities, key=key)[0]


def parse_size_bytes(size_str: Any, parts: Optional[List[dict]] = None) -> int:
    if parts:
        total = 0
        for p in parts:
            try:
                total += int(p.get("size_bytes") or 0)
            except (TypeError, ValueError):
                pass
        if total > 0:
            return total
    if isinstance(size_str, (int, float)):
        return int(size_str)
    if not size_str:
        return 0
    s = str(size_str).strip().upper().replace(",", "")
    m = re.match(r"^([\d.]+)\s*([KMGT]?B?)$", s)
    if not m:
        try:
            return int(float(s))
        except ValueError:
            return 0
    num = float(m.group(1))
    unit = m.group(2) or "B"
    mult = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}
    return int(num * mult.get(unit, 1))


@dataclass
class VNode:
    """One virtual filesystem node."""
    path: str                          # absolute virtual path, no trailing slash (except root)
    name: str
    is_dir: bool
    size: int = 0
    mtime: float = field(default_factory=time.time)
    content_type: str = "application/octet-stream"
    # for files:
    kind: str = ""                     # movie_video | movie_nfo | show_nfo | season_nfo | episode_video | episode_nfo | poster
    # stream payload
    stream_id: Optional[str] = None    # QualityDetail.id (encoded stream hash)
    stream_name: Optional[str] = None
    parts: Optional[List[dict]] = None
    # nfo body (generated on demand if empty)
    nfo_body: Optional[bytes] = None
    # references back to DB
    media_type: Optional[str] = None
    tmdb_id: Optional[int] = None
    db_index: Optional[int] = None
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    children: Dict[str, "VNode"] = field(default_factory=dict)
    visibility: str = "public"
    allowed_tokens: List[str] = field(default_factory=list)


def apply_visibility(node: VNode, visibility: str, allowed_tokens: List[str]) -> None:
    stack = [node]
    while stack:
        current = stack.pop()
        current.visibility = visibility
        current.allowed_tokens = allowed_tokens
        stack.extend(current.children.values())


def doc_visibility(doc: Dict[str, Any]) -> Tuple[str, List[str]]:
    return doc.get("visibility") or "public", list(doc.get("allowed_tokens") or [])


_MOVIE_PROJECTION = {
    "_id": 1,
    "tmdb_id": 1,
    "imdb_id": 1,
    "db_index": 1,
    "title": 1,
    "title_english": 1,
    "original_title": 1,
    "release_year": 1,
    "description": 1,
    "rating": 1,
    "genres": 1,
    "cast": 1,
    "runtime": 1,
    "poster": 1,
    "backdrop": 1,
    "production_countries": 1,
    "origin_country": 1,
    "original_language": 1,
    "telegram": 1,
    "visibility": 1,
    "allowed_tokens": 1,
}

_TV_PROJECTION = {
    **{k: v for k, v in _MOVIE_PROJECTION.items() if k != "telegram"},
    "release_year_end": 1,
    "seasons": 1,
}


class WebDAVFilesystem:
    """
    Builds and caches a virtual tree from all storage databases.
    Expired trees are served while a background rebuild runs; invalidate() forces a blocking rebuild.
    """

    def __init__(self, cache_ttl: int = 900, refresh_interval: float = 10.0):
        self.cache_ttl = cache_ttl
        self.refresh_interval = refresh_interval
        self._root: Optional[VNode] = None
        self._built_at: float = 0.0
        self._generation = 0
        self._last_refresh: float = 0.0
        self._lock: Optional[asyncio.Lock] = None
        self._bg_task: Optional[asyncio.Task] = None

    @property
    def built_at(self) -> float:
        return self._built_at

    def invalidate(self) -> None:
        self._generation += 1
        self._root = None
        self._built_at = 0.0

    def mark_stale(self, max_delay: float = 30.0) -> None:
        if self._root is None:
            return
        self._built_at = min(self._built_at, time.time() - self.cache_ttl + max_delay)

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _is_fresh(self) -> bool:
        return self._root is not None and (time.time() - self._built_at) < self.cache_ttl

    async def ensure_tree(self) -> VNode:
        root = self._root
        if root is not None:
            if not self._is_fresh():
                self._schedule_background_rebuild()
            return root
        return await self._rebuild(blocking=True)

    async def refresh(self) -> bool:
        now = time.time()
        if self._root is not None and (now - self._last_refresh) < self.refresh_interval:
            return False
        self._last_refresh = now
        self.invalidate()
        await self.ensure_tree()
        return True

    def _schedule_background_rebuild(self) -> None:
        if self._bg_task is not None and not self._bg_task.done():
            return
        self._bg_task = asyncio.get_running_loop().create_task(self._background_rebuild())

    async def _background_rebuild(self) -> None:
        try:
            await self._rebuild(blocking=False)
        except Exception as e:
            LOGGER.warning("[WebDAV] background rebuild failed: %s", e)

    async def _rebuild(self, blocking: bool) -> VNode:
        async with self._get_lock():
            if self._root is not None and (blocking or self._is_fresh()):
                return self._root
            generation = self._generation
            root = await self._build_tree()
            if generation == self._generation:
                self._root = root
                self._built_at = time.time()
            return root

    async def resolve(self, path: str) -> Optional[VNode]:
        root = await self.ensure_tree()
        path = normalize_path(path)
        if path in ("", "/"):
            return root
        parts = [p for p in path.strip("/").split("/") if p]
        node = root
        for part in parts:
            if not node.is_dir:
                return None
            child = node.children.get(part)
            if child is None:
                # case-insensitive fallback
                lower = part.lower()
                child = next((c for n, c in node.children.items() if n.lower() == lower), None)
            if child is None:
                return None
            node = child
        return node

    async def list_dir(self, path: str) -> List[VNode]:
        node = await self.resolve(path)
        if node is None or not node.is_dir:
            return []
        return list(node.children.values())

    async def _build_tree(self) -> VNode:
        LOGGER.info("[WebDAV] Building virtual filesystem tree…")
        root = VNode(path="/", name="", is_dir=True)
        movies_dir = VNode(path="/Movies", name="Movies", is_dir=True)
        shows_dir = VNode(path="/TV Shows", name="TV Shows", is_dir=True)
        root.children["Movies"] = movies_dir
        root.children["TV Shows"] = shows_dir

        movie_count = 0
        show_count = 0

        # walk every storage DB
        storage_keys = sorted(
            [k for k in db.dbs.keys() if k.startswith("storage_")],
            key=lambda k: int(k.split("_")[1]),
        )
        for db_key in storage_keys:
            storage = db.dbs[db_key]
            try:
                db_index = int(db_key.split("_")[1])
            except ValueError:
                continue

            #----- Movies
            try:
                cursor = storage["movie"].find({}, _MOVIE_PROJECTION)
                async for doc in cursor:
                    #----- one malformed doc must not hide the rest of this DB
                    try:
                        if self._add_movie(movies_dir, doc, db_index):
                            movie_count += 1
                    except Exception as e:
                        LOGGER.warning("[WebDAV] skipped movie %s on %s: %s", doc.get("tmdb_id"), db_key, e)
            except Exception as e:
                LOGGER.warning("[WebDAV] movie scan failed on %s: %s", db_key, e)

            #----- TV Shows
            try:
                cursor = storage["tv"].find({}, _TV_PROJECTION)
                async for doc in cursor:
                    try:
                        if self._add_show(shows_dir, doc, db_index):
                            show_count += 1
                    except Exception as e:
                        LOGGER.warning("[WebDAV] skipped show %s on %s: %s", doc.get("tmdb_id"), db_key, e)
            except Exception as e:
                LOGGER.warning("[WebDAV] tv scan failed on %s: %s", db_key, e)

        LOGGER.info("[WebDAV] Tree ready: %s movies, %s shows", movie_count, show_count)
        return root

    def _add_movie(self, movies_dir: VNode, doc: dict, db_index: int) -> bool:
        doc = _oid_str(doc)
        doc.setdefault("db_index", db_index)
        folder = unique_name(movie_folder_name(doc), movies_dir.children, " [{n}]")
        folder_path = f"/Movies/{folder}"
        fnode = VNode(path=folder_path, name=folder, is_dir=True,
                      media_type="movie", tmdb_id=doc.get("tmdb_id"), db_index=db_index)

        # NFO
        nfo_name = f"{folder}.nfo"
        nfo_bytes = movie_nfo(doc).encode("utf-8")
        fnode.children[nfo_name] = VNode(
            path=f"{folder_path}/{nfo_name}",
            name=nfo_name,
            is_dir=False,
            size=len(nfo_bytes),
            content_type="text/xml; charset=utf-8",
            kind="movie_nfo",
            nfo_body=nfo_bytes,
            media_type="movie",
            tmdb_id=doc.get("tmdb_id"),
            db_index=db_index,
        )

        #----- every quality is a separate file; same label → "(2)", "(3)" in stored order
        seen_ids = set()
        for qual in doc.get("telegram") or []:
            sid = qual.get("id")
            if sid and sid in seen_ids:
                continue
            video_node = self._movie_video_node(folder_path, folder, doc, qual)
            if video_node:
                _add_unique(fnode, video_node)
                if sid:
                    seen_ids.add(sid)
        apply_visibility(fnode, *doc_visibility(doc))
        movies_dir.children[folder] = fnode
        return True

    def _add_show(self, shows_dir: VNode, doc: dict, db_index: int) -> bool:
        doc = _oid_str(doc)
        doc.setdefault("db_index", db_index)
        folder = unique_name(show_folder_name(doc), shows_dir.children, " [{n}]")
        folder_path = f"/TV Shows/{folder}"
        snode = VNode(path=folder_path, name=folder, is_dir=True,
                      media_type="tv", tmdb_id=doc.get("tmdb_id"), db_index=db_index)

        # tvshow.nfo
        nfo_bytes = tvshow_nfo(doc).encode("utf-8")
        snode.children["tvshow.nfo"] = VNode(
            path=f"{folder_path}/tvshow.nfo",
            name="tvshow.nfo",
            is_dir=False,
            size=len(nfo_bytes),
            content_type="text/xml; charset=utf-8",
            kind="show_nfo",
            nfo_body=nfo_bytes,
            media_type="tv",
            tmdb_id=doc.get("tmdb_id"),
            db_index=db_index,
        )

        show_short = safe_name(doc.get("title_english") or doc.get("title") or "Show", 60)
        for season in doc.get("seasons") or []:
            try:
                sn = int(season.get("season_number") or 0)
            except (TypeError, ValueError):
                LOGGER.warning("[WebDAV] bad season_number %r in show %s", season.get("season_number"), doc.get("tmdb_id"))
                continue
            season_name = f"Season {sn:02d}"
            season_path = f"{folder_path}/{season_name}"
            #----- duplicate season entries share one folder
            season_node = snode.children.get(season_name)
            if season_node is None:
                season_node = VNode(
                    path=season_path,
                    name=season_name,
                    is_dir=True,
                    media_type="tv",
                    tmdb_id=doc.get("tmdb_id"),
                    db_index=db_index,
                    season_number=sn,
                )
                snode.children[season_name] = season_node

                # season.nfo
                snfo = season_nfo(doc, sn).encode("utf-8")
                season_node.children["season.nfo"] = VNode(
                    path=f"{season_path}/season.nfo",
                    name="season.nfo",
                    is_dir=False,
                    size=len(snfo),
                    content_type="text/xml; charset=utf-8",
                    kind="season_nfo",
                    nfo_body=snfo,
                    media_type="tv",
                    tmdb_id=doc.get("tmdb_id"),
                    db_index=db_index,
                    season_number=sn,
                )

            for ep in season.get("episodes") or []:
                try:
                    self._add_episode(season_node, season_path, show_short, sn, doc, ep)
                except Exception as e:
                    LOGGER.warning("[WebDAV] skipped episode %r of show %s: %s",
                                   ep.get("episode_number") if isinstance(ep, dict) else ep, doc.get("tmdb_id"), e)
        apply_visibility(snode, *doc_visibility(doc))
        shows_dir.children[folder] = snode
        return True

    def _add_episode(self, season_node: VNode, season_path: str, show_short: str, sn: int, doc: dict, ep: dict) -> None:
        en = int(ep.get("episode_number") or 0)
        ep_title = safe_name(ep.get("title") or f"Episode {en}", 80)
        seen_ids = set()
        for qual in ep.get("telegram") or []:
            sid = qual.get("id")
            if sid and sid in seen_ids:
                continue
            vnode = self._episode_video_node(season_path, show_short, sn, en, ep_title, doc, ep, qual)
            if vnode:
                _add_unique(season_node, vnode)
                if sid:
                    seen_ids.add(sid)
        # one episode NFO (shared across qualities)
        ep_nfo_name = f"{show_short} S{sn:02d}E{en:02d} - {ep_title}.nfo"
        if ep_nfo_name in season_node.children:
            return
        ep_nfo_bytes = episode_nfo(doc, sn, ep).encode("utf-8")
        season_node.children[ep_nfo_name] = VNode(
            path=f"{season_path}/{ep_nfo_name}",
            name=ep_nfo_name,
            is_dir=False,
            size=len(ep_nfo_bytes),
            content_type="text/xml; charset=utf-8",
            kind="episode_nfo",
            nfo_body=ep_nfo_bytes,
            media_type="tv",
            tmdb_id=doc.get("tmdb_id"),
            db_index=doc.get("db_index"),
            season_number=sn,
            episode_number=en,
        )

    def _movie_video_node(self, folder_path: str, folder: str, doc: dict, qual: dict) -> Optional[VNode]:
        qlabel = safe_name(str(qual.get("quality") or "Unknown"), 20)
        raw_name = qual.get("name") or folder
        ext = quality_ext(raw_name)
        fname = f"{folder} - {qlabel}{ext}"
        size = parse_size_bytes(qual.get("size"), qual.get("parts"))
        return VNode(
            path=f"{folder_path}/{fname}",
            name=fname,
            is_dir=False,
            size=size or 1,
            content_type=_mime_for_ext(ext),
            kind="movie_video",
            stream_id=qual.get("id"),
            stream_name=raw_name,
            parts=qual.get("parts"),
            media_type="movie",
            tmdb_id=doc.get("tmdb_id"),
            db_index=doc.get("db_index"),
        )

    def _episode_video_node(
        self,
        season_path: str,
        show_short: str,
        sn: int,
        en: int,
        ep_title: str,
        doc: dict,
        ep: dict,
        qual: dict,
    ) -> Optional[VNode]:
        qlabel = safe_name(str(qual.get("quality") or "Unknown"), 20)
        raw_name = qual.get("name") or f"{show_short}.S{sn:02d}E{en:02d}"
        ext = quality_ext(raw_name)
        fname = f"{show_short} S{sn:02d}E{en:02d} - {ep_title} - {qlabel}{ext}"
        size = parse_size_bytes(qual.get("size"), qual.get("parts"))
        return VNode(
            path=f"{season_path}/{fname}",
            name=fname,
            is_dir=False,
            size=size or 1,
            content_type=_mime_for_ext(ext),
            kind="episode_video",
            stream_id=qual.get("id"),
            stream_name=raw_name,
            parts=qual.get("parts"),
            media_type="tv",
            tmdb_id=doc.get("tmdb_id"),
            db_index=doc.get("db_index"),
            season_number=sn,
            episode_number=en,
        )


#----- first free name: "name", then "<stem><suffix(2)><ext>", (3)… — the original name stays first
def unique_name(name: str, taken, suffix: str = " ({n})", ext: str = "") -> str:
    stem = name[: -len(ext)] if ext and name.endswith(ext) else name
    tail = name[len(stem):]
    candidate = name
    n = 2
    while candidate in taken:
        candidate = f"{stem}{suffix.format(n=n)}{tail}"
        n += 1
    return candidate


#----- add a video node; a name clash with another file gets a "(2)" suffix instead of being dropped
def _add_unique(parent: VNode, node: VNode) -> None:
    name = unique_name(node.name, parent.children, ext=os.path.splitext(node.name)[1])
    if name != node.name:
        node.name = name
        node.path = f"{node.path.rsplit('/', 1)[0]}/{name}"
    parent.children[name] = node


def normalize_path(path: str) -> str:
    if not path:
        return "/"
    path = path.replace("\\", "/")
    # decode is caller's job; here just clean
    while "//" in path:
        path = path.replace("//", "/")
    if not path.startswith("/"):
        path = "/" + path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return path or "/"


def _mime_for_ext(ext: str) -> str:
    return {
        ".mkv": "video/x-matroska",
        ".mp4": "video/mp4",
        ".avi": "video/x-msvideo",
        ".mov": "video/quicktime",
        ".m4v": "video/x-m4v",
        ".webm": "video/webm",
        ".ts": "video/mp2t",
        ".nfo": "text/xml; charset=utf-8",
        ".jpg": "image/jpeg",
        ".png": "image/png",
    }.get(ext.lower(), "application/octet-stream")


def _oid_str(doc: dict) -> dict:
    from bson import ObjectId
    out = {}
    for k, v in doc.items():
        if isinstance(v, ObjectId):
            out[k] = str(v)
        else:
            out[k] = v
    return out


# singleton used by routes
fs = WebDAVFilesystem(cache_ttl=900)
