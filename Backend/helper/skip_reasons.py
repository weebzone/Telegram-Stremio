from typing import Optional

#----- Why a file was not indexed: code -> short English label
REASONS = {
    "no_match": "No match found",
    "id_not_found": "Given ID not found",
    "no_title": "No title in file name",
    "bad_episode": "Could not read season/episode",
    "split_part": "Split part not meant to be combined",
    "combined": "'Combined' file",
    "parse_error": "Could not parse file name",
    "lookup_error": "Lookup error",
    "low_quality": "Low quality (CAM/TS)",
    "insert_failed": "Could not save to database",
    "unknown": "Unknown reason",
}


def reason_label(code: Optional[str]) -> str:
    return REASONS.get(code or "unknown", REASONS["unknown"])


#----- Normalised reason dict {"code", "label", "detail"}; unknown codes fall back to "unknown"
def make_reason(code: Optional[str] = None, detail: str = "") -> dict:
    code = code if code in REASONS else "unknown"
    return {"code": code, "label": REASONS[code], "detail": str(detail or "")[:300]}


#----- Fill a caller-supplied dict with the reason (callers pass {} and read it back after a None result)
def set_reason(target: Optional[dict], code: str, detail: str = "") -> None:
    if target is None:
        return
    target.clear()
    target.update(make_reason(code, detail))


#----- Human description of what was searched, e.g. movie "Fighter" (2024) or series "Show" S02E10
def describe_search(title, year=None, season=None, episode=None, tv: bool = False, absolute: bool = False) -> str:
    year_part = f" ({year})" if year else ""
    if not tv:
        return f'movie "{title}"{year_part}'
    try:
        if absolute or season is None:
            where = f" E{int(episode)}"
        else:
            where = f" S{int(season):02d}E{int(episode):02d}"
    except (TypeError, ValueError):
        where = ""
    return f'series "{title}"{year_part}{where}'


#----- One line for logs and the skip-channel note: "No match found — movie "X" (2024)"
def reason_text(reason: Optional[dict]) -> str:
    reason = reason or make_reason()
    label = reason.get("label") or reason_label(reason.get("code"))
    detail = reason.get("detail") or ""
    return f"{label} — {detail}" if detail else label
