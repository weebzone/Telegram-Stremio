import asyncio
import hashlib
import os
import time
from typing import Optional

from Backend.logger import LOGGER

#----- Thumbnails kept on disk so they survive restarts and skip Telegram on repeat views.
#----- Folder from THUMB_CACHE_DIR (mount it as a volume in Docker to keep it across rebuilds).
_CACHE_DIR = os.environ.get(
    "THUMB_CACHE_DIR",
    os.path.join(os.path.dirname(__file__), ".thumb_cache"),
)
MAX_AGE = 30 * 86400
MAX_BYTES = int(os.environ.get("THUMB_CACHE_MAX_MB", "300")) * 1024 * 1024
_PRUNE_EVERY = 50

_writes = 0
_prune_lock = asyncio.Lock()


def cache_dir() -> str:
    return _CACHE_DIR


def _path(key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return os.path.join(_CACHE_DIR, digest[:2], f"{digest}.jpg")


def _read(path: str) -> Optional[bytes]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    if time.time() - st.st_mtime > MAX_AGE:
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


#----- Drop expired files, then the oldest ones until the folder fits in MAX_BYTES
def _prune() -> int:
    files = []
    total = 0
    now = time.time()
    removed = 0
    for root, _dirs, names in os.walk(_CACHE_DIR):
        for name in names:
            p = os.path.join(root, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if now - st.st_mtime > MAX_AGE or (name.endswith(".tmp") and now - st.st_mtime > 300):
                try:
                    os.remove(p)
                    removed += 1
                except OSError:
                    pass
                continue
            files.append((st.st_mtime, st.st_size, p))
            total += st.st_size
    if total > MAX_BYTES:
        files.sort()
        for _mtime, size, p in files:
            if total <= MAX_BYTES:
                break
            try:
                os.remove(p)
                total -= size
                removed += 1
            except OSError:
                pass
    return removed


async def get(key: str) -> Optional[bytes]:
    try:
        return await asyncio.to_thread(_read, _path(key))
    except Exception as e:
        LOGGER.debug(f"[THUMB] disk cache read failed: {e}")
        return None


async def put(key: str, data: bytes) -> None:
    global _writes
    if not data:
        return
    try:
        await asyncio.to_thread(_write, _path(key), data)
    except Exception as e:
        LOGGER.warning(f"[THUMB] disk cache write failed: {e}")
        return
    _writes += 1
    if _writes % _PRUNE_EVERY == 0 and not _prune_lock.locked():
        async with _prune_lock:
            try:
                await asyncio.to_thread(_prune)
            except Exception as e:
                LOGGER.warning(f"[THUMB] disk cache prune failed: {e}")
