"""Candidate ordering and match-quality checks shared by the resolvers.

A candidate is a plain dict built by a provider:
    {source, id, title, year, lang, countries, indian, score, name_score,
     poster, tmdb_id, imdb_id}
``score`` includes the year bonus; ``name_score`` is the bare name similarity.
"""
from __future__ import annotations

from typing import Optional

from Backend.helper.metadata.common import EXACT_NAME
from Backend.helper.metadata.hints import INDIAN_PLATFORMS, hints_label

#----- Only a near-name match below this is reported for review (EXACT_NAME still drives selection)
NEAR_NAME_REVIEW = 0.85
#----- Brand-new episodes may not be listed yet: allow this many past the known count in the latest season
NEW_EPISODE_MARGIN = 2
#----- How many same-name shows are checked for the requested episode before giving up
EPISODE_CHECKS = 4
#----- A same-name title with under this share of the leader's votes is not a real rival (short films, fan edits)
TIE_VOTE_SHARE = 0.1
REVIEW_CANDIDATES = 5


def is_exact(c: Optional[dict]) -> bool:
    return bool(c) and float(c.get("name_score") or 0) >= EXACT_NAME


def _year_ok(c: dict, year) -> bool:
    try:
        return bool(c.get("year")) and abs(int(c["year"]) - int(year)) <= 1
    except (TypeError, ValueError):
        return False


def _year_exact(c: dict, year) -> bool:
    try:
        return bool(c.get("year")) and int(c["year"]) == int(year)
    except (TypeError, ValueError):
        return False


def _key(c: dict) -> tuple:
    return (c.get("source"), str(c.get("id")))


def order_candidates(cands: list, year=None, hints: dict | None = None, threshold: float = 0.0) -> tuple[list, dict]:
    """Candidates above ``threshold`` in preference order, plus what decided it.

    Same-name candidates (matching the year when one is given) come first; among
    them an Indian-language/country one is preferred when the file has an Indian
    hint. Everything else keeps the provider's score order, so a unique good match
    is never overridden by a hint.
    """
    hints = hints or {}
    pool = [c for c in cands if float(c.get("score") or 0) >= threshold]
    info = {"tie": [], "hint_used": False, "year_used": False, "indian_alternative": None}
    if not pool:
        return [], info

    exacts = [c for c in pool if is_exact(c)]
    if year:
        #----- The exact year beats a neighbour year (Turkish "The Protector" 2018 over a 2019 namesake)
        group = [c for c in exacts if _year_exact(c, year)] or [c for c in exacts if _year_ok(c, year)]
        info["year_used"] = bool(group) and len(group) < len(exacts)
    else:
        group = exacts

    preferred: list = []
    if hints.get("indian") and group:
        preferred = [c for c in group if c.get("indian")]
        info["hint_used"] = bool(preferred) and not group[0].get("indian")
        if preferred:
            info["indian_alternative"] = preferred[0]
    elif hints.get("prefer_langs") and group:
        #----- e.g. anime: the Japanese original over a same-name regional dub entry
        preferred = [c for c in group if str(c.get("lang") or "").lower() in hints["prefer_langs"]]
    seen = {_key(c) for c in preferred}
    ordered = list(preferred)
    for c in group + pool:
        if _key(c) not in seen:
            seen.add(_key(c))
            ordered.append(c)

    #----- Still more than one same-name title after year/hint: report it as a tie
    deciding = _real_rivals(preferred if preferred else group)
    if len({_key(c) for c in deciding}) > 1:
        info["tie"] = deciding[:REVIEW_CANDIDATES]
    return ordered, info


def _real_rivals(group: list) -> list:
    """Drop same-name titles nobody watches when vote counts are known (TMDB);
    the leader stays first so ordering is unchanged."""
    votes = [c.get("votes") for c in group]
    if not group or any(v is None for v in votes):
        return group
    top = max(votes)
    if top <= 0:
        return group
    return [c for c in group if c.get("votes") >= top * TIE_VOTE_SHARE]


def episode_status(counts: Optional[dict], season, episode) -> str:
    """'ok', 'missing' or 'unknown' for season/episode against {season: episode_count}."""
    if not counts or season is None or episode is None:
        return "unknown"
    try:
        season, episode = int(season), int(episode)
        counts = {int(k): int(v) for k, v in counts.items() if v is not None}
    except (TypeError, ValueError):
        return "unknown"
    regular = [s for s in counts if s > 0]
    if not regular:
        return "unknown"
    if season not in counts:
        return "missing"
    margin = NEW_EPISODE_MARGIN if season == max(regular) else 0
    return "ok" if episode <= counts[season] + margin else "missing"


def public_candidate(c: dict) -> dict:
    return {
        "source": c.get("source"),
        "id": str(c.get("id") or ""),
        "title": c.get("title") or "",
        "year": c.get("year") or None,
        "lang": c.get("lang") or "",
        "poster": c.get("poster") or "",
        "tmdb_id": c.get("tmdb_id"),
        "imdb_id": c.get("imdb_id"),
    }


#----- Candidates an admin can switch to (needs a TMDB or IMDb id), best first, deduplicated
def review_candidates(*groups) -> list:
    out: list = []
    seen: set = set()
    for group in groups:
        for c in group or []:
            tmdb_id, imdb_id = c.get("tmdb_id"), c.get("imdb_id")
            try:
                tmdb_ok = tmdb_id is not None and int(tmdb_id) > 0
            except (TypeError, ValueError):
                tmdb_ok = False
            if not tmdb_ok and not str(imdb_id or "").startswith("tt"):
                continue
            key = ("tmdb", int(tmdb_id)) if tmdb_ok else ("imdb", imdb_id)
            alt = ("imdb", imdb_id) if imdb_id else None
            if key in seen or (alt and alt in seen):
                continue
            seen.add(key)
            if alt:
                seen.add(alt)
            out.append(public_candidate(c))
            if len(out) >= REVIEW_CANDIDATES:
                return out
    return out


def review_reasons(title: str, chosen: Optional[dict], info: dict, hints: dict | None, year=None,
                   season=None, episode=None) -> list:
    """Human-readable reasons a match is uncertain (empty list when it looks fine)."""
    hints = hints or {}
    reasons: list = []
    if not chosen:
        return reasons
    name = chosen.get("title") or "?"
    if float(chosen.get("name_score") or 0) < NEAR_NAME_REVIEW:
        reasons.append({"code": "near_name", "text": f"Only a similar name was found: '{name}' for '{title}'."})
    if info.get("episode_missing"):
        reasons.append({
            "code": "episode_missing",
            "text": f"'{name}' does not list S{int(season):02d}E{int(episode):02d}.",
        })
    #----- The file year does not fit the chosen title: a show cannot start after its file's year,
    #----- and a season-1 file is dated (about) the show's first year. Only flags; never changes the pick.
    try:
        file_year, chosen_year = int(year or 0), int(chosen.get("year") or 0)
    except (TypeError, ValueError):
        file_year = chosen_year = 0
    #----- Series only: movie release years drift between regions/dubs and are filtered by the search already
    if file_year and chosen_year and season is not None:
        first_season = int(season) <= 1
        if chosen_year > file_year + 1 or (first_season and abs(chosen_year - file_year) > 1):
            reasons.append({
                "code": "year_mismatch",
                "text": f"The file says {file_year} but '{name}' is from {chosen_year}.",
            })
    tie = info.get("tie") or []
    if len(tie) > 1 and (year or hints.get("indian")):
        reasons.append({
            "code": "tie",
            "text": f"{len(tie)} titles share the name '{title}' and the file name could not tell them apart.",
        })
    #----- Only the audio language picked the Indian title (no Indian platform): a Hindi dub of the
    #----- foreign namesake is just as likely ("Your Honor" AMZN Hindi), so let a person confirm it
    indian_platform = any(p in INDIAN_PLATFORMS for p in hints.get("platforms") or [])
    if info.get("hint_used") and chosen.get("indian") and not indian_platform:
        reasons.append({
            "code": "hint_decided",
            "text": (
                f"Picked the Indian title '{name}' only from the audio language ({hints_label(hints)}); "
                f"a same-name non-Indian title exists, so this could be a Hindi dub of it."
            ),
        })
    alt = info.get("indian_alternative")
    if hints.get("indian") and chosen.get("indian") is False and alt and _key(alt) != _key(chosen):
        reasons.append({
            "code": "hint_mismatch",
            "text": (
                f"The file looks Indian ({hints_label(hints)}) but matched '{name}'; "
                f"an Indian title with the same name exists ('{alt.get('title')}' {alt.get('year') or ''})."
            ).replace(" )", ")"),
        })
    return reasons


def build_review(reasons: list, *candidate_groups) -> Optional[dict]:
    if not reasons:
        return None
    return {"reasons": reasons, "candidates": review_candidates(*candidate_groups)}
