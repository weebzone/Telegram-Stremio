"""Priority chains for metadata resolution.

Anime  : Kitsu > TVDB > TMDB > Cinemeta
Movies : TMDB > Cinemeta
Series : TVDB > Cinemeta > TMDB
"""
from __future__ import annotations

from typing import Optional

from Backend.helper.metadata.common import split_default_id, title_similarity, CINEMETA_THRESHOLD
from Backend.helper.metadata.hints import is_indian
from Backend.helper.metadata.matching import (
    build_review,
    episode_status,
    is_exact,
    review_reasons,
)
from Backend.helper.metadata.providers import cinemeta, kitsu, tmdb, tvdb
from Backend.logger import LOGGER


#----- Cinemeta has no language; it is a plain fallback candidate
def _cinemeta_candidate(detail: dict, imdb_id: str, title: str) -> dict:
    return {
        "source": "cinemeta",
        "id": imdb_id,
        "title": detail.get("title") or "",
        "year": (detail.get("releaseDetailed") or {}).get("year") or None,
        "lang": "",
        "indian": None,
        "score": title_similarity(title, detail.get("title", "")),
        "name_score": title_similarity(title, detail.get("title", "")),
        "poster": detail.get("poster") or "",
        "tmdb_id": None,
        "imdb_id": imdb_id,
    }


def _cinemeta_season_counts(detail: dict) -> Optional[dict]:
    counts: dict = {}
    for video in detail.get("videos") or []:
        try:
            season, number = int(video.get("season")), int(video.get("episode"))
        except (TypeError, ValueError):
            continue
        counts[season] = max(counts.get(season, 0), number)
    return counts or None


def _hint_rank(c: Optional[dict], hints: dict) -> int:
    if not hints.get("indian") or not c or c.get("indian") is None:
        return 1
    return 2 if c.get("indian") else 0


#----- Better = exact name, then has the episode, then fits the language/platform hint
def _rank(entry: dict, hints: dict) -> tuple:
    c = entry["chosen"]
    return (is_exact(c), not entry.get("episode_missing"), _hint_rank(c, hints))


#----- Good enough to stop the chain: exact name, episode present, and no Indian twin elsewhere to check
def _settled(entry: dict, hints: dict) -> bool:
    c = entry["chosen"]
    return is_exact(c) and not entry.get("episode_missing") and _hint_rank(c, hints) != 0


def _attach_review(payload: dict, title: str, entry: dict, hints: dict, year, season=None, episode=None,
                   others: tuple = ()) -> dict:
    reasons = review_reasons(title, entry["chosen"], entry, hints, year=year, season=season, episode=episode)
    #----- Picked from Cinemeta because TMDB could not be reached: language/namesakes were never checked
    if (entry.get("chosen") or {}).get("source") == "cinemeta" and tmdb.recently_failed():
        reasons.append({
            "code": "tmdb_unavailable",
            "text": "TMDB could not be reached, so this was matched from Cinemeta without checking same-name titles.",
        })
    review = build_review(reasons, entry.get("tie"), entry.get("candidates"), *others)
    if review:
        payload["match_review"] = review
        LOGGER.info(f"[REVIEW] '{title}' -> '{payload.get('title')}' needs review: {[r['code'] for r in reasons]}")
    return payload


# ── Movies: TMDB > Cinemeta ──────────────────────────────────────────────────

async def resolve_movie(
    title: str,
    encoded_string,
    year=None,
    quality=None,
    default_id=None,
    hints: dict | None = None,
) -> Optional[dict]:
    hints = hints or {}
    imdb_id, tmdb_id, explicit_imdb, force_tmdb = split_default_id(default_id)

    # Explicit TMDB id
    if tmdb_id and force_tmdb:
        movie = await tmdb.details("movie", tmdb_id)
        if movie:
            return tmdb.build_movie_payload(movie, quality, encoded_string)

    # Explicit IMDb id → Cinemeta
    if imdb_id and explicit_imdb:
        try:
            detail = await cinemeta.cached_detail(imdb_id, "movie")
            if detail:
                payload = cinemeta.build_movie_payload(detail, imdb_id, title, quality, encoded_string)
                return await tmdb.enrich_from_imdb(payload, "movie")
        except Exception as e:
            LOGGER.warning(f"Cinemeta explicit movie fetch failed [{imdb_id}]: {e}")

    # 1) TMDB first
    tinfo: dict = {}
    if not tmdb_id:
        hit = await tmdb.safe_search(title, "movie", year, hints=hints, info=tinfo)
        if hit:
            tmdb_id = hit.id
    tmdb_entry = {**tinfo, "episode_missing": False} if tinfo.get("chosen") else None

    #----- A near-name TMDB hit only wins when Cinemeta has no exact-name title either
    if tmdb_entry and not is_exact(tmdb_entry["chosen"]) and not imdb_id:
        found = await _cinemeta_movie(title, year, quality, encoded_string)
        if found and is_exact(found[1]["chosen"]):
            LOGGER.info(f"[MOVIE] TMDB near-name for '{title}'; Cinemeta has the exact name")
            return _attach_review(found[0], title, found[1], hints, year, others=(tmdb_entry.get("candidates"),))

    if tmdb_id:
        movie = await tmdb.details("movie", tmdb_id)
        if movie:
            LOGGER.info(f"[MOVIE] TMDB hit for '{title}' (year={year})")
            payload = tmdb.build_movie_payload(movie, quality, encoded_string)
            return _attach_review(payload, title, tmdb_entry, hints, year) if tmdb_entry else payload

    # 2) Cinemeta fallback
    LOGGER.info(f"[MOVIE] TMDB miss for '{title}' -> Cinemeta")
    found = await _cinemeta_movie(title, year, quality, encoded_string, imdb_id=imdb_id, explicit_imdb=explicit_imdb)
    if found:
        return _attach_review(found[0], title, found[1], hints, year)

    LOGGER.info(f"[MOVIE] No metadata for '{title}' (year={year})")
    return None


async def _cinemeta_movie(title, year, quality, encoded_string, imdb_id=None, explicit_imdb=False):
    if not imdb_id:
        imdb_id = await cinemeta.safe_search(title, "movie", year)
    if not imdb_id:
        return None
    try:
        detail = await cinemeta.cached_detail(imdb_id, "movie")
        if not detail:
            return None
        sim = title_similarity(title, detail.get("title", ""))
        if sim >= CINEMETA_THRESHOLD or explicit_imdb:
            payload = cinemeta.build_movie_payload(detail, imdb_id, title, quality, encoded_string)
            payload = await tmdb.enrich_from_imdb(payload, "movie")
            chosen = _cinemeta_candidate(detail, imdb_id, title)
            chosen["lang"] = payload.get("original_language") or ""
            chosen["indian"] = is_indian(payload.get("original_language"), payload.get("origin_country"))
            return payload, {"chosen": chosen, "episode_missing": False}
        LOGGER.info(
            f"[MOVIE] Cinemeta title mismatch for '{title}': "
            f"got '{detail.get('title')}' (sim={sim:.2f})"
        )
    except Exception as e:
        LOGGER.warning(f"Cinemeta movie fetch failed [{title}]: {e}")
    return None


# ── Series: TVDB > Cinemeta > TMDB ────────────────────────────────────────────

async def _tvdb_series(title, season, episode, encoded_string, year, quality, hints, check_episode):
    info: dict = {}
    try:
        result = await tvdb.fetch_series_metadata(
            title, season, episode, encoded_string, year=year, quality=quality,
            hints=hints, info=info, check_episode=check_episode,
        )
    except Exception as e:
        LOGGER.warning(f"[SERIES] TVDB error for '{title}': {e}")
        return None
    if not result or not info.get("chosen"):
        return None
    LOGGER.info(f"[SERIES] TVDB hit for '{title}' S{season:02d}E{episode:02d}")
    return {"payload": result, **info}


async def _cinemeta_series(title, season, episode, encoded_string, year, quality, check_episode, imdb_id=None):
    if not imdb_id:
        imdb_id = await cinemeta.safe_search(title, "tvSeries", year)
    if not imdb_id:
        return None
    try:
        detail = await cinemeta.cached_detail(imdb_id, "tvSeries")
        if not detail:
            return None
        sim = title_similarity(title, detail.get("title", ""))
        if sim < CINEMETA_THRESHOLD:
            LOGGER.info(
                f"[SERIES] Cinemeta title mismatch for '{title}': "
                f"got '{detail.get('title')}' (sim={sim:.2f})"
            )
            return None
        ep = await cinemeta.cached_season(imdb_id, season, episode)
        payload = cinemeta.build_tv_payload(detail, ep or {}, imdb_id, title, season, episode, quality, encoded_string)
        payload = await tmdb.enrich_from_imdb(payload, "tv")
        chosen = _cinemeta_candidate(detail, imdb_id, title)
        chosen["lang"] = payload.get("original_language") or ""
        chosen["indian"] = is_indian(payload.get("original_language"), payload.get("origin_country"))
        missing = check_episode and episode_status(_cinemeta_season_counts(detail), season, episode) == "missing"
        return {"payload": payload, "chosen": chosen, "episode_missing": missing}
    except Exception as e:
        LOGGER.warning(f"Cinemeta TV fetch failed [{title}]: {e}")
        return None


async def _tmdb_series(title, season, episode, encoded_string, year, quality, hints, check_episode,
                       beat: Optional[dict] = None):
    info: dict = {}
    await tmdb.safe_search(title, "tv", year, hints=hints, info=info)
    chosen = info.get("chosen")
    if not chosen:
        return None
    #----- Skip the details/episode fetch when this candidate cannot beat what we already have
    if beat and _rank({"chosen": chosen, "episode_missing": False}, hints) <= _rank(beat, hints):
        return None
    tv = await tmdb.details("tv", chosen["id"])
    if not tv:
        return None
    missing = check_episode and episode_status(tmdb.tv_season_counts(tv), season, episode) == "missing"
    ep = None if missing else await tmdb.episode_details(chosen["id"], season, episode)
    payload = tmdb.build_tv_payload(tv, ep, season, episode, quality, encoded_string)
    LOGGER.info(f"[SERIES] TMDB hit for '{title}' -> '{payload.get('title')}'")
    return {"payload": payload, **info, "episode_missing": missing}


async def resolve_series(
    title: str,
    season: int,
    episode: int,
    encoded_string,
    year=None,
    quality=None,
    default_id=None,
    hints: dict | None = None,
    absolute: bool = False,
) -> Optional[dict]:
    hints = hints or {}
    imdb_id, tmdb_id, explicit_imdb, force_tmdb = split_default_id(default_id)

    # Explicit overrides skip the chain
    if tmdb_id and force_tmdb:
        tv = await tmdb.details("tv", tmdb_id)
        if tv:
            ep = await tmdb.episode_details(tmdb_id, season, episode)
            return tmdb.build_tv_payload(tv, ep, season, episode, quality, encoded_string)

    if imdb_id and explicit_imdb:
        try:
            detail = await cinemeta.cached_detail(imdb_id, "tvSeries")
            ep = await cinemeta.cached_season(imdb_id, season, episode)
            if detail:
                payload = cinemeta.build_tv_payload(
                    detail, ep or {}, imdb_id, title, season, episode, quality, encoded_string
                )
                return await tmdb.enrich_from_imdb(payload, "tv")
        except Exception as e:
            LOGGER.warning(f"Cinemeta explicit TV fetch failed [{imdb_id}]: {e}")

    #----- Absolute numbering cannot be checked against season episode counts
    check_episode = not absolute
    tried: list = []

    # 1) TVDB
    entry = await _tvdb_series(title, season, episode, encoded_string, year, quality, hints, check_episode)
    if entry:
        if _settled(entry, hints):
            return _attach_review(entry["payload"], title, entry, hints, year, season, episode)
        tried.append(entry)

    # 2) Cinemeta: only useful for a missing/near-name match (it knows no language)
    needs_name_or_episode = not tried or not is_exact(tried[0]["chosen"]) or tried[0].get("episode_missing")
    if needs_name_or_episode:
        LOGGER.info(f"[SERIES] TVDB {'weak' if tried else 'miss'} for '{title}' -> Cinemeta")
        entry = await _cinemeta_series(title, season, episode, encoded_string, year, quality, check_episode, imdb_id)
        if entry:
            if not tried and _settled(entry, hints):
                return _attach_review(entry["payload"], title, entry, hints, year, season, episode)
            tried.append(entry)

    # 3) TMDB (also checks for an Indian same-name title when the hint disagrees with TVDB)
    best_so_far = max(tried, key=lambda e: _rank(e, hints)) if tried else None
    LOGGER.info(f"[SERIES] {'checking' if tried else 'Cinemeta miss for'} '{title}' -> TMDB")
    entry = await _tmdb_series(
        title, season, episode, encoded_string, year, quality, hints, check_episode, beat=best_so_far,
    )
    if entry:
        tried.append(entry)

    if not tried:
        LOGGER.info(f"[SERIES] No metadata for '{title}' S{season:02d}E{episode:02d}")
        return None

    #----- Best by (exact name, has episode, hint fit); provider order breaks ties
    best = max(tried, key=lambda e: _rank(e, hints))
    others = tuple(e.get("candidates") or [e["chosen"]] for e in tried if e is not best)
    return _attach_review(best["payload"], title, best, hints, year, season, episode, others=others)


# ── Anime: Kitsu > TVDB > TMDB > Cinemeta ─────────────────────────────────────

#----- Among same-name entries prefer the Japanese original (not "Shin Chan (2006)", an English dub entry)
_ANIME_HINTS = {"prefer_langs": {"jpn", "ja"}}


async def resolve_anime_tv(
    title: str,
    season,
    episode: int,
    encoded_string,
    year=None,
    quality=None,
    absolute: bool = False,
) -> Optional[dict]:
    """Resolve anime episode metadata.

    absolute=True (or season is None): orphan/absolute numbering
    e.g. "One Piece 1223 720.mkv" → Kitsu absolute episode 1223.
    """
    absolute = bool(absolute or season is None)
    label = f"E{episode}" if absolute else f"S{int(season):02d}E{int(episode):02d}"

    # 1) Kitsu (native absolute-episode support via ani.zip)
    try:
        result = await kitsu.fetch_anime_tv(
            title, season, episode, encoded_string,
            year=year, quality=quality, absolute=absolute,
        )
        if result:
            LOGGER.info(f"[ANIME] Kitsu hit for '{title}' {label}")
            return result
    except Exception as e:
        LOGGER.warning(f"[ANIME] Kitsu error for '{title}': {e}")

    # For absolute episodes without a mapped season, use season 1 + absolute number
    # so downstream providers and Stremio still get a valid S/E pair.
    use_season = 1 if absolute else int(season)
    use_episode = int(episode)

    # 2) TVDB
    try:
        result = await tvdb.fetch_series_metadata(
            title, use_season, use_episode, encoded_string, year=year, quality=quality, hints=_ANIME_HINTS,
        )
        if result:
            if absolute:
                result["season_number"] = result.get("season_number") or use_season
                result["episode_number"] = use_episode
                result["absolute_episode"] = use_episode
            LOGGER.info(f"[ANIME] TVDB hit for '{title}' {label}")
            return result
    except Exception as e:
        LOGGER.warning(f"[ANIME] TVDB error for '{title}': {e}")

    # 3) TMDB
    hit = await tmdb.safe_search(title, "tv", year, hints=_ANIME_HINTS)
    if hit:
        tv = await tmdb.details("tv", hit.id)
        if tv:
            ep = None if absolute else await tmdb.episode_details(hit.id, use_season, use_episode)
            LOGGER.info(f"[ANIME] TMDB hit for '{title}' {label}")
            payload = tmdb.build_tv_payload(tv, ep, use_season, use_episode, quality, encoded_string)
            if absolute:
                payload["absolute_episode"] = use_episode
                if not payload.get("episode_title") or payload["episode_title"].startswith("S"):
                    payload["episode_title"] = f"Episode {use_episode}"
            return payload

    # 4) Cinemeta (least priority)
    imdb_id = await cinemeta.safe_search(title, "tvSeries", year)
    if imdb_id:
        try:
            detail = await cinemeta.cached_detail(imdb_id, "tvSeries")
            ep = {} if absolute else await cinemeta.cached_season(imdb_id, use_season, use_episode)
            if detail:
                LOGGER.info(f"[ANIME] Cinemeta hit for '{title}' {label}")
                payload = cinemeta.build_tv_payload(
                    detail, ep or {}, imdb_id, title, use_season, use_episode, quality, encoded_string
                )
                if absolute:
                    payload["absolute_episode"] = use_episode
                    if not (ep or {}).get("title"):
                        payload["episode_title"] = f"Episode {use_episode}"
                return payload
        except Exception as e:
            LOGGER.warning(f"[ANIME] Cinemeta error for '{title}': {e}")

    LOGGER.info(f"[ANIME] No metadata for '{title}' {label}")
    return None


async def resolve_anime_movie(
    title: str,
    encoded_string,
    year=None,
    quality=None,
) -> Optional[dict]:
    # 1) Kitsu
    try:
        result = await kitsu.fetch_anime_movie(title, encoded_string, year=year, quality=quality)
        if result:
            LOGGER.info(f"[ANIME] Kitsu movie hit for '{title}'")
            return result
    except Exception as e:
        LOGGER.warning(f"[ANIME] Kitsu movie error for '{title}': {e}")

    # 2) TVDB
    try:
        result = await tvdb.fetch_movie_metadata(title, encoded_string, year=year, quality=quality)
        if result:
            LOGGER.info(f"[ANIME] TVDB movie hit for '{title}'")
            return result
    except Exception as e:
        LOGGER.warning(f"[ANIME] TVDB movie error for '{title}': {e}")

    # 3) TMDB
    hit = await tmdb.safe_search(title, "movie", year)
    if hit:
        movie = await tmdb.details("movie", hit.id)
        if movie:
            LOGGER.info(f"[ANIME] TMDB movie hit for '{title}'")
            return tmdb.build_movie_payload(movie, quality, encoded_string)

    # 4) Cinemeta
    imdb_id = await cinemeta.safe_search(title, "movie", year)
    if imdb_id:
        try:
            detail = await cinemeta.cached_detail(imdb_id, "movie")
            if detail:
                LOGGER.info(f"[ANIME] Cinemeta movie hit for '{title}'")
                return cinemeta.build_movie_payload(detail, imdb_id, title, quality, encoded_string)
        except Exception as e:
            LOGGER.warning(f"[ANIME] Cinemeta movie error for '{title}': {e}")

    LOGGER.info(f"[ANIME] No movie metadata for '{title}'")
    return None
