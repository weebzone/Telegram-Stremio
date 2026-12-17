import re
from datetime import datetime, timezone

from bson import ObjectId

import Backend
from Backend.helper.skip_reasons import REASONS, make_reason
from Backend.logger import LOGGER

COLLECTION = "skipped_files"
TTL_DAYS = 30
MAX_PER_PAGE = 100


def _collection():
    dbs = getattr(Backend.db, "dbs", None) or {}
    tracking = dbs.get("tracking")
    return tracking[COLLECTION] if tracking is not None else None


#----- Bare channel id (no -100 prefix) as an int, or None
def _bare_chat_id(chat_id):
    try:
        return int(str(chat_id).replace("-100", "", 1).lstrip("-"))
    except (TypeError, ValueError):
        return None


#----- Private-channel post link: https://t.me/c/<id without -100>/<msg>
def telegram_link(chat_id, msg_id) -> str:
    bare = _bare_chat_id(chat_id)
    return f"https://t.me/c/{bare}/{msg_id}" if bare and msg_id else ""


def _as_object_id(value):
    try:
        return ObjectId(str(value))
    except Exception:
        return None


#----- TTL (30 days) and one entry per original message; idempotent
async def ensure_skipped_indexes(tracking) -> None:
    coll = tracking[COLLECTION]
    await coll.create_index([("created_at", 1)], expireAfterSeconds=TTL_DAYS * 86400)
    await coll.create_index([("chat_id", 1), ("msg_id", 1)], unique=True)
    await coll.create_index([("reason_code", 1)])


#----- Upsert one skipped file; a re-skip of the same message updates reason/time and counts attempts.
#----- Never raises: recording must not break ingestion.
async def record_skip(
    chat_id, msg_id, name: str, reason: dict, source: str = "Receiver",
    caption: str = "", chat_title: str = "", copy_link: str = "", size: int = 0,
) -> bool:
    try:
        coll = _collection()
        bare = _bare_chat_id(chat_id)
        if coll is None or not bare or not msg_id:
            return False
        reason = make_reason((reason or {}).get("code"), (reason or {}).get("detail", ""))
        now = datetime.now(timezone.utc)
        fields = {
            "name": (name or "")[:500],
            "caption": (caption or "")[:500],
            "reason_code": reason["code"],
            "reason_label": reason["label"],
            "detail": reason["detail"],
            "chat_id": bare,
            "chat_title": (chat_title or "")[:200],
            "msg_id": int(msg_id),
            "link": telegram_link(bare, msg_id),
            "size": int(size or 0),
            "source": source,
            "created_at": now,
        }
        if copy_link:
            fields["copy_link"] = copy_link
        await coll.update_one(
            {"chat_id": bare, "msg_id": int(msg_id)},
            {"$set": fields, "$inc": {"attempts": 1}, "$setOnInsert": {"first_seen": now}},
            upsert=True,
        )
        return True
    except Exception as e:
        LOGGER.warning(f"[Skipped] Could not record skipped message {msg_id}: {e}")
        return False


#----- Record from a Telegram message (and its skip-channel copy, if any)
async def record_skipped_message(message, reason: dict, source: str = "Receiver", copy=None) -> bool:
    try:
        chat = getattr(message, "chat", None)
        media = getattr(message, "video", None) or getattr(message, "document", None)
        file_name = getattr(media, "file_name", None) or ""
        caption = ((getattr(message, "caption", None) or "").strip().splitlines() or [""])[0]
        copy_link = ""
        if copy is not None and getattr(copy, "id", None):
            copy_link = telegram_link(getattr(getattr(copy, "chat", None), "id", None), copy.id)
        return await record_skip(
            getattr(chat, "id", None), getattr(message, "id", None),
            name=file_name or caption or f"message {getattr(message, 'id', '')}",
            caption=caption if caption != file_name else "",
            reason=reason, source=source,
            chat_title=getattr(chat, "title", None) or "",
            copy_link=copy_link,
            size=getattr(media, "file_size", 0) or 0,
        )
    except Exception as e:
        LOGGER.warning(f"[Skipped] Could not record skipped message: {e}")
        return False


def _public(doc: dict) -> dict:
    out = {k: v for k, v in doc.items() if k != "_id"}
    out["id"] = str(doc["_id"])
    for key in ("created_at", "first_seen"):
        value = out.get(key)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            out[key] = value.isoformat()
    return out


#----- Newest first, optional reason filter + text search; counts per reason (search-filtered)
async def list_skipped(page: int = 1, per_page: int = 50, reason: str = "", q: str = "") -> dict:
    coll = _collection()
    empty = {"items": [], "total": 0, "page": 1, "per_page": per_page, "counts": {}, "all": 0, "reasons": REASONS}
    if coll is None:
        return empty
    page = max(1, int(page or 1))
    per_page = min(MAX_PER_PAGE, max(1, int(per_page or 50)))

    base: dict = {}
    q = (q or "").strip()[:200]
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        base["$or"] = [{"name": rx}, {"caption": rx}, {"detail": rx}, {"chat_title": rx}]

    counts = {}
    async for row in coll.aggregate([{"$match": base}, {"$group": {"_id": "$reason_code", "n": {"$sum": 1}}}]):
        counts[row["_id"] or "unknown"] = row["n"]

    query = dict(base)
    if reason:
        query["reason_code"] = reason
    total = await coll.count_documents(query)
    cursor = coll.find(query).sort([("created_at", -1), ("_id", -1)]).skip((page - 1) * per_page).limit(per_page)
    items = [_public(doc) async for doc in cursor]
    return {
        "items": items, "total": total, "page": page, "per_page": per_page,
        "counts": counts, "all": sum(counts.values()), "reasons": REASONS,
    }


async def get_skipped(entry_id) -> dict | None:
    coll, oid = _collection(), _as_object_id(entry_id)
    if coll is None or oid is None:
        return None
    return await coll.find_one({"_id": oid})


async def delete_skipped(ids) -> int:
    coll = _collection()
    oids = [o for o in (_as_object_id(i) for i in (ids or [])) if o is not None]
    if coll is None or not oids:
        return 0
    result = await coll.delete_many({"_id": {"$in": oids}})
    return result.deleted_count


async def clear_skipped() -> int:
    coll = _collection()
    if coll is None:
        return 0
    result = await coll.delete_many({})
    return result.deleted_count


#----- Store a new failure reason on an entry after a retry / fix attempt
async def update_skipped_reason(entry_id, reason: dict) -> None:
    coll, oid = _collection(), _as_object_id(entry_id)
    if coll is None or oid is None:
        return
    reason = make_reason(reason.get("code"), reason.get("detail", ""))
    await coll.update_one({"_id": oid}, {
        "$set": {
            "reason_code": reason["code"], "reason_label": reason["label"], "detail": reason["detail"],
            "created_at": datetime.now(timezone.utc),
        },
        "$inc": {"attempts": 1},
    })


#----- Re-run the original message through the receiver path (optionally with a forced id / episode).
#----- Success removes the entry; a metadata failure updates its reason.
async def retry_skipped(client, entry_id, override_id: str | None = None, force_episode: tuple | None = None) -> dict:
    entry = await get_skipped(entry_id)
    if not entry:
        return {"ok": False, "status": 404, "error": "That skipped file is no longer listed."}
    if client is None:
        return {"ok": False, "status": 503, "error": "No Telegram client is connected yet."}

    try:
        message = await client.get_messages(int(f"-100{entry['chat_id']}"), int(entry["msg_id"]))
    except Exception as e:
        return {"ok": False, "status": 502, "error": f"Could not read the original message: {e}"}
    if not message or getattr(message, "empty", False) or not (getattr(message, "video", None) or getattr(message, "document", None)):
        return {"ok": False, "status": 404,
                "error": "The original message no longer exists. Forward the copy from the skip channel to a library channel instead."}

    from Backend.pyrofork.plugins.receiver import reingest_message
    result = await reingest_message(client, message, override_id=override_id, force_episode=force_episode)
    if result.get("ok"):
        await delete_skipped([entry_id])
        return {"ok": True, "title": result.get("title") or "", "media_type": result.get("media_type") or ""}

    reason = result.get("reason") or make_reason()
    await update_skipped_reason(entry_id, reason)
    return {"ok": False, "status": 200, "reason": make_reason(reason.get("code"), reason.get("detail", ""))}
