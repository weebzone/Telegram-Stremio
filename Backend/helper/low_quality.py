import re
from typing import Optional

#----- Split-part / archive suffixes, then one container extension (".ts" must never read as Telesync)
_WRAPPER_EXT_RE = re.compile(r"\.(?:\d{3}|zip|rar|7z)\s*$", re.I)
_MEDIA_EXT_RE = re.compile(r"\.(?:mkv|mp4|avi|ts|m2ts|mts|mov|wmv|webm|flv|m4v|mpg|mpeg|vob)\s*$", re.I)

#----- Whole-token patterns: a match may not touch a letter or digit on either side
_TOKEN = r"(?<![^\W_])(?:{})(?![^\W_])"
_LABELS = (
    ("CAM", re.compile(_TOKEN.format(r"(?:hd|hq)?cam(?:[ ._\-]?rip)?"), re.I)),
    ("TS", re.compile(_TOKEN.format(r"(?:hd|hq)[ ._\-]?ts(?:[ ._\-]?rip)?|ts[ ._\-]?rip|telesync|p(?:re[ ._\-]?)?dvd(?:[ ._\-]?rip)?"), re.I)),
    ("TC", re.compile(_TOKEN.format(r"(?:hd|hq)[ ._\-]?tc(?:[ ._\-]?rip)?|tc[ ._\-]?rip|telecine"), re.I)),
    ("SCR", re.compile(_TOKEN.format(r"(?:(?:dvd|bd|web|hd)[ ._\-]?)scr(?:[ ._\-]?rip)?|scr[ ._\-]?rip|screener"), re.I)),
)

#----- Bare "TS" / "TC" / "SCR" are also used for other things (e.g. "Hellboy (2004) TC 1080p BluRay"),
#----- so they only count when the name has no proper source tag
_WEAK_LABELS = (
    ("TS", re.compile(_TOKEN.format(r"ts"), re.I)),
    ("TC", re.compile(_TOKEN.format(r"tc"), re.I)),
    ("SCR", re.compile(_TOKEN.format(r"scr"), re.I)),
)
_GOOD_SOURCE = re.compile(_TOKEN.format(
    r"blu[ ._\-]?ray|bd[ ._\-]?rip|br[ ._\-]?rip|bd[ ._\-]?remux|remux|uhd|web[ ._\-]?dl|web[ ._\-]?rip|web|"
    r"dvd[ ._\-]?rip|hdtv|hd[ ._\-]?rip"
), re.I)


#----- Drop trailing file extensions (".mkv", ".ts", ".mkv.001", ".mp4.zip"); "Movie.TS.mkv" keeps its TS
def _strip_extensions(name: str) -> str:
    prev = None
    while prev != name:
        prev = name
        name = _WRAPPER_EXT_RE.sub("", name)
    return _MEDIA_EXT_RE.sub("", name)


#----- Canonical low-quality label ("CAM", "TS", "TC", "SCR") of the first name that has one, else None
def detect_low_quality(*names) -> Optional[str]:
    for name in names:
        if not name or not isinstance(name, str):
            continue
        text = _strip_extensions(name.strip())
        for label, pattern in _LABELS:
            if pattern.search(text):
                return label
        if not _GOOD_SOURCE.search(text):
            for label, pattern in _WEAK_LABELS:
                if pattern.search(text):
                    return label
    return None


#----- Ingestion gate: True when the upload is CAM/TS-class and must not be indexed (per settings).
#----- Routes it to the skip channel and optionally tells the owner; never raises.
async def block_low_quality_upload(client, message, source: str = "Receiver") -> bool:
    from Backend.helper.settings_manager import SettingsManager
    from Backend.logger import LOGGER

    mode = SettingsManager.current().low_quality_upload_mode
    if mode == "off":
        return False
    file = getattr(message, "video", None) or getattr(message, "document", None)
    file_name = getattr(file, "file_name", None) or ""
    caption = getattr(message, "caption", None) or ""
    label = detect_low_quality(caption, file_name)
    if not label:
        return False

    chat = getattr(message, "chat", None)
    channel = getattr(chat, "title", None) or str(getattr(chat, "id", ""))
    shown = file_name or (caption.strip().splitlines() or [""])[0][:200] or f"message {message.id}"
    LOGGER.info(f"[{source}] Skipped low-quality upload ({label}): {shown} in {channel} (msg {message.id})")

    try:
        from Backend.helper.skip_channel import route_to_skip_channel
        from Backend.helper.skip_reasons import make_reason
        await route_to_skip_channel(client, message, reason=make_reason("low_quality", f"Detected {label}"), source=source)
    except Exception as e:
        LOGGER.warning(f"[{source}] Skip-channel route failed for low-quality msg {message.id}: {e}")

    if mode == "skip_notify":
        await _notify_owner(label, shown, channel, source)
    return True


async def _notify_owner(label: str, name: str, channel: str, source: str) -> None:
    from Backend.logger import LOGGER
    try:
        from pyrogram.enums.parse_mode import ParseMode

        import Backend.pyrofork.bot as botmod
        from Backend.config import Telegram

        bot = getattr(botmod, "StreamBot", None)
        if bot is None or not Telegram.OWNER_ID:
            return
        await bot.send_message(
            int(Telegram.OWNER_ID),
            f"Skipped low-quality upload ({label})\nFile: {name}\nChannel: {channel}",
            parse_mode=ParseMode.DISABLED,
            disable_web_page_preview=True,
        )
    except Exception as e:
        LOGGER.warning(f"[{source}] Could not notify the owner about a low-quality upload: {e}")
