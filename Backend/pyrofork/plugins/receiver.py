from asyncio import Lock, Queue, create_task
from asyncio import sleep as asleep

from pyrogram import Client, filters
from pyrogram.enums.parse_mode import ParseMode
from pyrogram.errors import FloodWait
from pyrogram.types import Message

import Backend
from Backend import db
from Backend.helper.announcer import announce_new_media
from Backend.helper.auto_catalog import start_single_media_catalog_sync
from Backend.helper.encrypt import encode_string
from Backend.helper.low_quality import block_low_quality_upload, detect_low_quality
from Backend.helper.manual_add import resolve_telegram_message, stamp_caption_with_id
from Backend.helper.requests_manager import auto_fulfill
from Backend.helper.metadata import caption_with_links, extract_default_id, has_raw_ref, metadata
from Backend.helper.pyro import apply_video_thumb_to_metadata, clean_filename, finalize_media_name, get_readable_file_size, resolve_video_thumb_url
from Backend.helper.settings_manager import SettingsManager
from Backend.helper.skip_channel import is_skip_channel, route_to_skip_channel
from Backend.helper.skip_reasons import make_reason
from Backend.helper.skipped_files import record_skip
from Backend.helper.split_files import parse_split_info
from Backend.helper.subtitles import ingest_subtitle, is_subtitle_file, remove_subtitle
from Backend.helper.task_manager import delete_message
from Backend.logger import LOGGER

file_queue = Queue()
db_lock = Lock()
manual_session_lock = Lock()


#----- True when the message carries a streamable video or a split-archive part
def _is_supported_media(message: Message) -> bool:
    if message.video:
        return True
    if message.document:
        mime_type = message.document.mime_type or ""
        if mime_type.startswith("video/"):
            return True
        candidate = message.caption or message.document.file_name or ""
        if parse_split_info(candidate):
            return True
        # Single (non-split) STORED zip archives containing a video
        name = (message.document.file_name or candidate or "").lower()
        if name.endswith(".zip") and not parse_split_info(name):
            return True
    return False


#----- True when a chat id belongs to a manual channel (files added by hand, not auto-indexed)
def _is_manual_channel(chat_id) -> bool:
    target = str(chat_id).replace("-100", "")
    return any(str(c).strip().replace("-100", "") == target for c in SettingsManager.current().manual_channels)


#----- Common message field extraction shared by the channel handlers
def _extract_fields(message: Message):
    file = message.video or message.document
    title = message.caption or file.file_name
    channel = str(message.chat.id).replace("-100", "")
    return file, title, message.id, file.file_size, get_readable_file_size(file.file_size), channel


def _video_dimensions(message: Message) -> dict:
    video = getattr(message, "video", None)
    return {
        "video_height": getattr(video, "height", None) if video else None,
        "video_width": getattr(video, "width", None) if video else None,
    }


#----- Strip URLs/part suffix from a title and ensure a video extension
def _finalize_title(title: str, metadata_info: dict) -> str:
    return finalize_media_name(title, bool(metadata_info.get('group_key')))


#----- Serialize DB inserts from the queue and trigger catalog sync
async def process_file():
    while True:
        item = await file_queue.get()
        #----- One bad file must never kill the single ingestion worker
        try:
            await _process_one(*item)
        except Exception:
            LOGGER.exception(f"Ingestion failed for queued file (channel={item[1]}, msg={item[2]}); continuing.")
        finally:
            file_queue.task_done()


#----- Insert one prepared file; returns the inserted/updated id (None when the insert failed)
async def _process_one(metadata_info, channel, msg_id, size, raw_size, title, stamp, record_failure: bool = True):
    insert_status: dict = {}
    async with db_lock:
        updated_id = await db.insert_media(metadata_info, channel=channel, msg_id=msg_id, size=size, raw_size=raw_size, name=title, status=insert_status)
        if updated_id:
            LOGGER.info(f"{metadata_info.get('media_type')} updated with ID: {updated_id}")
        else:
            LOGGER.info("Update failed due to validation errors.")

    if not updated_id:
        if not record_failure:
            return None
        chat = getattr(stamp, "chat", None)
        await record_skip(
            channel, msg_id, name=title, reason=make_reason("insert_failed", metadata_info.get("title") or ""),
            chat_title=getattr(chat, "title", None) or "", size=raw_size or 0,
        )
        return None

    if insert_status.get("duplicate_skipped"):
        LOGGER.info(f"Duplicate protection: deleting duplicate message {msg_id} from channel {channel}.")
        create_task(delete_message(int(f"-100{channel}"), msg_id))
        return updated_id

    if stamp:
        create_task(stamp_caption_with_id(stamp, metadata_info))
    start_single_media_catalog_sync(
        db,
        tmdb_id=metadata_info.get("tmdb_id"),
        media_type=metadata_info.get("media_type"),
    )
    announce_new_media(metadata_info)
    create_task(auto_fulfill(
        tmdb_id=metadata_info.get("tmdb_id"),
        imdb_id=metadata_info.get("imdb_id"),
        media_type=metadata_info.get("media_type"),
    ))
    return updated_id

create_task(process_file())


#----- Build a title-level metadata base from an existing media document
def _base_from_doc(doc: dict) -> dict:
    return {
        "tmdb_id": doc.get("tmdb_id"),
        "imdb_id": doc.get("imdb_id"),
        "title": doc.get("title") or "",
        "year": doc.get("release_year") or 0,
        "rate": doc.get("rating") or 0,
        "description": doc.get("description") or "",
        "poster": doc.get("poster") or "",
        "backdrop": doc.get("backdrop") or "",
        "logo": doc.get("logo") or "",
        "genres": doc.get("genres") or [],
        "cast": doc.get("cast") or [],
        "runtime": str(doc.get("runtime") or ""),
        "original_language": doc.get("original_language"),
        "origin_country": doc.get("origin_country") or [],
    }


#----- Highest existing episode number in a season, or 0 if none
def _max_episode(doc: dict, season_number: int) -> int:
    for season in doc.get("seasons", []) or []:
        if season.get("season_number") == season_number:
            eps = [e.get("episode_number", 0) for e in season.get("episodes", []) or []]
            return max(eps) if eps else 0
    return 0


async def _handle_personal_session(client: Client, message: Message) -> None:
    session = Backend.MANUAL_SESSION
    if not session:
        return
    async with manual_session_lock:
        channel = str(message.chat.id).replace("-100", "")
        try:
            resolved = await resolve_telegram_message(client, chat_id=channel, msg_id=message.id)
        except Exception as e:
            LOGGER.warning(f"[Manual Session] Could not resolve message {message.id}: {e}")
            return

        tmdb_id = session["tmdb_id"]
        media_type = session["media_type"]
        location = await db.find_media_doc(media_type, tmdb_id)
        if not location:
            LOGGER.warning(f"[Manual Session] Target id {tmdb_id} not found; ignoring file.")
            return
        doc = location[0]

        p_channel = int(resolved["chat_id"])
        p_msg = int(resolved["msg_id"])
        encoded = await encode_string({"chat_id": p_channel, "msg_id": p_msg})
        name = resolved["name"]
        quality = resolved.get("quality") or session.get("quality") or "HD"

        split_key = resolved.get("split_key")
        metadata_info = _base_from_doc(doc)
        metadata_info.update({
            "media_type": media_type,
            "quality": quality,
            "encoded_string": encoded,
            "group_key": f"{channel}:{quality}:{split_key}" if split_key else None,
            "part_number": resolved.get("part_number"),
            "is_anime": bool(doc.get("is_anime")),
        })

        if media_type == "tv":
            season_number = session["season"]
            episode_number = session["episode"]
            if episode_number is None:
                episode_number = _max_episode(doc, season_number) + 1
            thumb_url = ""
            if resolved.get("has_thumb"):
                thumb_url = await resolve_video_thumb_url(client, message, encoded)
            metadata_info.update({
                "season_number": season_number,
                "episode_number": episode_number,
                "episode_title": f"S{season_number:02d}E{episode_number:02d}",
                "episode_backdrop": thumb_url or metadata_info.get("backdrop") or "",
                "episode_overview": "",
                "episode_released": "",
            })
        else:
            await apply_video_thumb_to_metadata(metadata_info, message, encoded, client)

        async with db_lock:
            updated_id = await db.insert_media(
                metadata_info, channel=p_channel, msg_id=p_msg,
                size=resolved["size"], name=name, raw_size=int(resolved.get("raw_size") or 0),
            )

        if updated_id:
            where = (f"S{metadata_info['season_number']:02d}E{metadata_info['episode_number']:02d} "
                     if media_type == "tv" else "")
            LOGGER.info(f"[Manual Session] Added {quality} {where}to '{metadata_info.get('title')}' (id {tmdb_id}).")
            create_task(stamp_caption_with_id(message, metadata_info))
        else:
            LOGGER.warning(f"[Manual Session] Insert failed for message {message.id}.")


#----- Metadata for one channel message, exactly as a new upload gets it.
#----- Returns the queue tuple without the stamp, or None (skip_info filled) when it can't be matched.
async def _prepare_upload(client, message, override_id=None, season_hint=None, skip_info=None,
                          force_episode=None, allow_untitled=False):
    _, title, msg_id, raw_size, size, channel = _extract_fields(message)
    metadata_info = await metadata(
        clean_filename(title), int(channel), msg_id,
        override_id=override_id or extract_default_id(caption_with_links(message)),
        season_hint=season_hint, skip_info=skip_info,
        force_episode=force_episode, allow_untitled=allow_untitled,
        **_video_dimensions(message),
    )
    if metadata_info is None:
        LOGGER.warning(f"Metadata failed for file: {title} (ID: {msg_id})")
        return None

    title = _finalize_title(title, metadata_info)
    encoded = metadata_info.get("encoded_string") or await encode_string({"chat_id": int(channel), "msg_id": msg_id})
    await apply_video_thumb_to_metadata(metadata_info, message, encoded, client)
    return metadata_info, int(channel), msg_id, size, raw_size, title


#----- Re-run a library message through the upload path and insert it now (admin Retry / Fix with ID).
#----- Returns {"ok": True, "title", "media_type"} or {"ok": False, "reason": {...}}.
async def reingest_message(client: Client, message: Message, override_id: str | None = None,
                           force_episode: tuple | None = None) -> dict:
    if not _is_supported_media(message):
        return {"ok": False, "reason": make_reason("parse_error", "Not a supported video file")}

    #----- A plain retry still honours the CAM/TS setting; an explicit id is a deliberate choice
    if not override_id and SettingsManager.current().low_quality_upload_mode != "off":
        file = message.video or message.document
        label = detect_low_quality(message.caption or "", getattr(file, "file_name", None) or "")
        if label:
            return {"ok": False, "reason": make_reason("low_quality", f"Detected {label}")}

    skip_info: dict = {}
    try:
        prepared = await _prepare_upload(
            client, message, override_id=override_id, skip_info=skip_info,
            force_episode=force_episode, allow_untitled=bool(override_id),
        )
    except Exception as e:
        LOGGER.warning(f"Retry failed for message {message.id}: {e}")
        return {"ok": False, "reason": make_reason("lookup_error", f"{type(e).__name__}: {e}")}
    if prepared is None:
        return {"ok": False, "reason": skip_info or make_reason("no_match")}

    stamp = message if override_id or has_raw_ref(message.caption) else None
    metadata_info = prepared[0]
    if not await _process_one(*prepared, stamp, record_failure=False):
        return {"ok": False, "reason": make_reason("insert_failed", metadata_info.get("title") or "")}
    return {"ok": True, "title": metadata_info.get("title") or "", "media_type": metadata_info.get("media_type") or ""}


#----- Ingest new channel media into the queue after building metadata
@Client.on_message(filters.channel & (filters.document | filters.video))
async def file_receive_handler(client: Client, message: Message):
    if is_skip_channel(message):
        return

    session = Backend.MANUAL_SESSION
    is_manual = _is_manual_channel(message.chat.id)

    #----- Manual channel + personal session: add straight onto the personal title
    if is_manual and session and session.get("kind") == "personal":
        await _handle_personal_session(client, message)
        return

    #----- Manual channel otherwise only proceeds during a real (TMDB/IMDb) session;
    #----- real files are parsed from their name/caption and forced onto the session id.
    if is_manual:
        if not (session and session.get("kind") == "real"):
            return
    elif str(message.chat.id) not in SettingsManager.current().auth_channels:
        return

    is_real_session = bool(session and session.get("kind") == "real")
    override_id = session["default_id"] if is_real_session else None
    season_hint = session.get("season") if is_real_session else None
    try:
        sub_name = (message.document.file_name if message.document else "") or ""
        if sub_name and is_subtitle_file(sub_name):
            channel = str(message.chat.id).replace("-100", "")
            create_task(ingest_subtitle(sub_name, int(channel), message.id))
            return

        if not _is_supported_media(message):
            await message.reply_text("> Not supported")
            return

        #----- CAM/TS-class uploads are not indexed when blocking is on (manual sessions are deliberate)
        if not is_manual and await block_low_quality_upload(client, message):
            return

        skip_info: dict = {}
        prepared = await _prepare_upload(client, message, override_id=override_id, season_hint=season_hint, skip_info=skip_info)
        if prepared is None:
            await route_to_skip_channel(client, message, reason=skip_info or None)
            return

        stamp = message if is_real_session or has_raw_ref(message.caption) else None
        await file_queue.put((*prepared, stamp))
    except FloodWait as e:
        LOGGER.info(f"Sleeping for {str(e.value)}s")
        await asleep(e.value)
        await message.reply_text(
            text=f"Got Floodwait of {str(e.value)}s",
            disable_web_page_preview=True,
            parse_mode=ParseMode.MARKDOWN
        )


def _override_matches_indexed(override_id: str, imdb_id, tmdb_id) -> bool:
    oid = str(override_id).strip().lower()
    if oid.startswith("tt"):
        return bool(imdb_id) and oid == str(imdb_id).strip().lower()
    if oid.isdigit():
        return tmdb_id not in (None, "") and oid == str(tmdb_id).strip()
    return False


#----- Edited file: same title (or no id) renames it, another title's id re-indexes it
@Client.on_edited_message(filters.channel & (filters.document | filters.video))
async def file_edited_handler(client: Client, message: Message):
    if str(message.chat.id) not in SettingsManager.current().auth_channels:
        return
    try:
        if not _is_supported_media(message):
            return

        _, title, msg_id, raw_size, size, channel = _extract_fields(message)
        override_id = extract_default_id(caption_with_links(message))
        existing = await db.get_media_ids_by_part(int(channel), msg_id)
        if existing and (not override_id or _override_matches_indexed(override_id, existing[0], existing[1])):
            if title:
                async with db_lock:
                    await db.rename_media_part(int(channel), msg_id, finalize_media_name(title, bool(parse_split_info(clean_filename(title)))))
            if has_raw_ref(message.caption):
                await stamp_caption_with_id(message, {"imdb_id": existing[0], "tmdb_id": existing[1], "media_type": existing[2]})
            return
        if not override_id:
            return

        LOGGER.info(f"Detected override ID '{override_id}' in edited message {msg_id}")
        metadata_info = await metadata(clean_filename(title), int(channel), msg_id, override_id=override_id, **_video_dimensions(message))
        if metadata_info is None:
            LOGGER.warning(f"Metadata failed for edited file: {title} (ID: {msg_id})")
            return
        await db.remove_media_part(int(channel), msg_id)

        title = _finalize_title(title, metadata_info)
        encoded = metadata_info.get("encoded_string") or await encode_string({"chat_id": int(channel), "msg_id": msg_id})
        await apply_video_thumb_to_metadata(metadata_info, message, encoded, client)
        await file_queue.put((metadata_info, int(channel), msg_id, size, raw_size, title, message))
    except Exception as e:
        LOGGER.error(f"Error handling edited generic file {message.id}: {e}")


#----- Purge database entries for messages deleted from auth channels
@Client.on_deleted_messages(filters.channel)
async def file_deleted_handler(client: Client, messages: list[Message]):
    try:
        for message in messages:
            if not message.chat:
                continue
            if not (str(message.chat.id) in SettingsManager.current().auth_channels or _is_manual_channel(message.chat.id)):
                continue
            channel = str(message.chat.id).replace("-100", "")
            msg_id = message.id
            try:
                if await db.remove_media_part(int(channel), msg_id):
                    LOGGER.info(f"Automatically purged deleted message {msg_id} from database.")
                if await remove_subtitle(int(channel), msg_id):
                    LOGGER.info(f"Automatically purged deleted subtitle {msg_id} from database.")
            except Exception as ex:
                LOGGER.error(f"Failed to scrub deleted message {msg_id}: {ex}")
    except Exception as e:
        LOGGER.error(f"Error handling deleted messages: {e}")
