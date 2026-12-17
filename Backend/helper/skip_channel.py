from asyncio import sleep as asleep

from pyrogram import Client
from pyrogram.enums.parse_mode import ParseMode
from pyrogram.errors import FloodWait
from pyrogram.types import Message

from Backend.helper.settings_manager import SettingsManager
from Backend.helper.skip_reasons import make_reason, reason_text
from Backend.logger import LOGGER


def is_skip_channel(message: Message) -> bool:
    skip = SettingsManager.current().skip_channel
    if not skip:
        return False
    ref = str(skip).strip()
    if ref.lstrip("@-").replace("-100", "").isdigit():
        return ref.replace("-100", "").lstrip("@") == str(message.chat.id).replace("-100", "")
    username = (getattr(message.chat, "username", None) or "").lower()
    return bool(username) and ref.lstrip("@").lower() == username


#----- Plain-text note posted under the copied file: why it was skipped and where it came from
def skip_note(message: Message, reason: dict) -> str:
    chat = getattr(message, "chat", None)
    source = getattr(chat, "title", None) or str(getattr(chat, "id", ""))
    media = getattr(message, "video", None) or getattr(message, "document", None)
    name = getattr(media, "file_name", None) or ((getattr(message, "caption", None) or "").strip().splitlines() or [""])[0]
    lines = [f"Skipped: {reason_text(reason)}", f"Source: {source} · message {message.id}"]
    if name:
        lines.append(f"File: {name}")
    return "\n".join(lines)


#----- Reply to the copy with the reason; never raises (the copy itself already succeeded)
async def _post_reason(client, skip_chat, copied, text: str) -> None:
    sender = client or getattr(copied, "_client", None)
    if sender is None or copied is None:
        return

    async def send():
        await sender.send_message(
            skip_chat, text,
            reply_to_message_id=copied.id,
            parse_mode=ParseMode.DISABLED,
            disable_web_page_preview=True,
        )

    try:
        try:
            await send()
        except FloodWait as e:
            await asleep(e.value)
            await send()
    except Exception as e:
        LOGGER.warning(f"[SkipChannel] Could not post skip reason for copy {getattr(copied, 'id', '?')}: {e}")


#----- Copy a skipped file to the skip channel (with the reason as a reply) and record it for the admin page
async def route_to_skip_channel(client: Client, message: Message, reason: dict | None = None, source: str = "Receiver") -> None:
    reason = make_reason((reason or {}).get("code"), (reason or {}).get("detail", ""))
    settings = SettingsManager.current()
    skip = settings.skip_channel
    copied, copied_ok = None, False

    if skip:
        skip_chat = int(skip) if str(skip).lstrip("-").replace("-100", "").isdigit() else skip
        try:
            copied = await message.copy(skip_chat)
            copied_ok = True
        except FloodWait as e:
            await asleep(e.value)
            try:
                copied = await message.copy(skip_chat)
                copied_ok = True
            except Exception as e2:
                LOGGER.error(f"[SkipChannel] Copy failed for message {message.id}: {e2}")
        except Exception as e:
            LOGGER.error(f"[SkipChannel] Could not copy message {message.id} to skip channel: {e}")

        if copied is not None:
            await _post_reason(client, skip_chat, copied, skip_note(message, reason))

    from Backend.helper.skipped_files import record_skipped_message
    await record_skipped_message(message, reason, source=source, copy=copied)

    if copied_ok and settings.delete_on_metadata_fail:
        try:
            from Backend.helper.task_manager import delete_message
            await delete_message(message.chat.id, message.id)
        except Exception as e:
            LOGGER.warning(f"[SkipChannel] Could not delete original message {message.id}: {e}")
