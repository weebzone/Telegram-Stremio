from typing import Optional

from Backend.config import Telegram
from Backend.helper.settings_manager import SettingsManager


def is_owner_token(token_data: Optional[dict]) -> bool:
    if not token_data:
        return False
    user_id = token_data.get("user_id")
    try:
        return user_id is not None and int(user_id) == int(Telegram.OWNER_ID)
    except (TypeError, ValueError):
        return False


def token_can_view(mode: str, allowed_tokens: list, token_data: Optional[dict] = None) -> bool:
    if not token_data:
        return mode == "public"
    if is_owner_token(token_data):
        return True
    if mode == "owner":
        return False
    if mode == "tokens":
        return token_data.get("token") in (allowed_tokens or [])
    if SettingsManager.current().subscription:
        return not token_data.get("subscription_expired")
    return True
