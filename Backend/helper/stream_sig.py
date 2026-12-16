import hashlib
import hmac
import secrets
import time

from Backend.helper.bounded import BoundedDict
from Backend.helper.settings_manager import SettingsManager

#----- Used only if settings carry no session_secret (initialize() normally creates one)
_FALLBACK_SECRET = secrets.token_hex(32)
SIG_LEN = 20


def _secret() -> bytes:
    try:
        secret = SettingsManager.current().session_secret
    except Exception:
        secret = ""
    return (secret or _FALLBACK_SECRET).encode()


#----- Short HMAC that binds a /dl stream id to the API token it was issued for
def sign_stream(token: str, stream_id: str) -> str:
    msg = f"{token}:{stream_id}".encode()
    return hmac.new(_secret(), msg, hashlib.sha256).hexdigest()[:SIG_LEN]


def verify_stream_sig(token: str, stream_id: str, sig: str | None) -> bool:
    if not sig:
        return False
    return hmac.compare_digest(sign_stream(token, stream_id), str(sig))


#----- Append ?sig= (or &sig=) to a /dl URL
def with_sig(url: str, token: str, stream_id: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}sig={sign_stream(token, stream_id)}"


#----- Channel ids without the -100 prefix, as stored in stream ids
def norm_chat_id(value) -> str:
    s = str(value).strip()
    if s.startswith("-100"):
        s = s[4:]
    return s.lstrip("-")


#----- Channels whose files make up the library (auth, manual and anime channels)
def library_chat_ids() -> set:
    s = SettingsManager.current()
    ids = set()
    for channels in (s.auth_channels, s.manual_channels, s.anime_channels):
        for c in channels or []:
            n = norm_chat_id(c)
            if n:
                ids.add(n)
    return ids


#----- Unsigned (legacy) ids: only non-global ids from library channels that are stored as a library quality id
_known_ids = BoundedDict(5000)
_KNOWN_TTL = 6 * 3600
_UNKNOWN_TTL = 300


def _library_shaped(decoded: dict) -> bool:
    if not isinstance(decoded, dict) or decoded.get("global"):
        return False
    if "parts" in decoded:
        chats = [p.get("chat_id") for p in decoded.get("parts") or [] if isinstance(p, dict)]
        if not chats or len(chats) != len(decoded.get("parts") or []):
            return False
    else:
        chats = [decoded.get("chat_id")]
    if any(c is None or c == "" for c in chats):
        return False
    allowed = library_chat_ids()
    return all(norm_chat_id(c) in allowed for c in chats)


async def _is_stored_id(stream_id: str) -> bool:
    now = time.time()
    hit = _known_ids.get(stream_id)
    if hit and now < hit[1]:
        return hit[0]
    from Backend import db
    try:
        found = bool(await db.stream_id_exists(stream_id))
    except Exception:
        return False
    _known_ids[stream_id] = (found, now + (_KNOWN_TTL if found else _UNKNOWN_TTL))
    return found


async def unsigned_id_allowed(stream_id: str, decoded: dict) -> bool:
    if not _library_shaped(decoded):
        return False
    return await _is_stored_id(stream_id)
