"""TMDb metadata provider."""
from __future__ import annotations

import asyncio
import time
from typing import Optional

import aiohttp
from themoviedb import aioTMDb

from Backend.config import Telegram
from Backend.helper.metadata.common import (
    ensure_media_ids,
    logo_from_imdb,
    parse_year_range,
    ALT_TITLE_LOOKUPS,
    ALT_TITLES_CACHE,
    API_SEMAPHORE,
    EPISODE_CACHE,
    STRONG_MATCH,
    TMDB_DETAILS_CACHE,
    TMDB_SEARCH_CACHE,
    TMDB_THRESHOLD,
    cached_call,
    clear_tmdb_caches,
    format_runtime,
    format_tmdb_image,
    score_candidate_aliases,
    alias_similarity,
)
from Backend.helper.metadata.hints import is_indian
from Backend.helper.metadata.matching import order_candidates
from Backend.helper.settings_manager import SettingsManager
from Backend.logger import LOGGER

_tmdb_client: aioTMDb | None = None
_tmdb_client_key: str | None = None


def tmdb_api_key() -> str:
    try:
        key = SettingsManager.current().tmdb_api
        if key:
            return key
    except Exception:
        pass
    return getattr(Telegram, "TMDB_API", "") or ""


def get_tmdb_client() -> aioTMDb:
    global _tmdb_client, _tmdb_client_key
    current_key = tmdb_api_key()
    if _tmdb_client is None or _tmdb_client_key != current_key:
        #----- Results fetched with the old key (often failures) must not outlive it
        if _tmdb_client_key is not None:
            clear_tmdb_caches()
        _tmdb_client = aioTMDb(key=current_key, language="en-US", region="US")
        _tmdb_client_key = current_key
    return _tmdb_client


def get_tmdb_logo(images) -> str:
    logos = getattr(images, "logos", None) if images else None
    if not logos:
        return ""
    for logo in logos:
        if getattr(logo, "iso_639_1", None) == "en" and getattr(logo, "file_path", None):
            return format_tmdb_image(logo.file_path, "w300")
    for logo in logos:
        if getattr(logo, "file_path", None):
            return format_tmdb_image(logo.file_path, "w300")
    return ""


def _extract_cast(details) -> list:
    credits = getattr(details, "credits", None) or {}
    cast = getattr(credits, "cast", []) or []
    return [getattr(c, "name", None) or getattr(c, "original_name", None) for c in cast]


def _tmdb_country_codes(details) -> list:
    codes: list = []
    for code in (getattr(details, "origin_country", None) or []):
        if code and code not in codes:
            codes.append(code)
    for country in (getattr(details, "production_countries", None) or []):
        code = getattr(country, "iso_3166_1", None) or (
            country.get("iso_3166_1") if isinstance(country, dict) else None
        )
        if code and code not in codes:
            codes.append(code)
    return codes


def tmdb_title_year(item, media_type: str) -> tuple:
    if media_type == "movie":
        date = getattr(item, "release_date", None)
        return getattr(item, "title", "") or "", getattr(date, "year", 0) if date else 0
    date = getattr(item, "first_air_date", None)
    return getattr(item, "name", "") or "", getattr(date, "year", 0) if date else 0


#----- TMDB connections from this server get reset now and then; a failed call used to fall
#----- through to Cinemeta (which knows no language) and the miss was cached for 10 minutes.
#----- Retry connection-level failures twice before giving up. HTTP errors (404 etc.) are not retried.
_RETRY_DELAYS = (0.7, 2.0)
_FAILED_WINDOW = 120
_last_failure_at = 0.0


#----- True when TMDB could not be reached in the last couple of minutes (a fallback match may be wrong)
def recently_failed() -> bool:
    return bool(_last_failure_at) and time.monotonic() - _last_failure_at < _FAILED_WINDOW


async def _tmdb_call(make_call):
    global _last_failure_at
    for attempt in range(len(_RETRY_DELAYS) + 1):
        try:
            async with API_SEMAPHORE:
                return await make_call()
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as e:
            if attempt == len(_RETRY_DELAYS):
                _last_failure_at = time.monotonic()
                raise
            LOGGER.info(f"TMDb connection problem ({type(e).__name__}), retrying")
            await asyncio.sleep(_RETRY_DELAYS[attempt])


async def raw_search(title: str, media_type: str, year: Optional[int]):
    client = get_tmdb_client()

    async def _call():
        if media_type == "movie":
            results = await (
                client.search().movies(query=title, year=year)
                if year
                else client.search().movies(query=title)
            )
            if not results and year:
                results = await client.search().movies(query=title)
            return results
        return await client.search().tv(query=title)

    return await _tmdb_call(_call)


async def _tmdb_alternative_titles(media_type: str, tmdb_id) -> list:
    if not tmdb_id:
        return []
    cache_key = (media_type, tmdb_id)

    async def _produce():
        titles: list = []
        try:
            client = get_tmdb_client()
            target = client.movie(tmdb_id) if media_type == "movie" else client.tv(tmdb_id)
            alt = await _tmdb_call(target.alternative_titles)
            entries = list(getattr(alt, "titles", None) or []) + list(getattr(alt, "results", None) or [])
            titles = [t for t in (getattr(e, "title", "") for e in entries) if t]
        except Exception as e:
            LOGGER.warning(f"TMDb alternative-titles fetch failed for {media_type} id={tmdb_id}: {e}")
        return titles

    return await cached_call(ALT_TITLES_CACHE, cache_key, "alt_titles", _produce)


def _candidate(item, media_type: str, score: float, name_score: float) -> dict:
    r_title, r_year = tmdb_title_year(item, media_type)
    lang = getattr(item, "original_language", None) or ""
    countries = list(getattr(item, "origin_country", None) or [])
    return {
        "source": "tmdb",
        "id": getattr(item, "id", None),
        "title": r_title,
        "year": r_year or None,
        "lang": lang,
        "countries": countries,
        "indian": is_indian(lang, countries),
        "score": score,
        "name_score": name_score,
        "votes": int(getattr(item, "vote_count", 0) or 0),
        "poster": format_tmdb_image(getattr(item, "poster_path", None), "w185"),
        "tmdb_id": getattr(item, "id", None),
        "imdb_id": None,
        "item": item,
    }


async def score_results(results, query_title: str, query_year: Optional[int], media_type: str) -> list:
    """Every search result as a scored candidate, best first (stable on ties)."""
    if not results:
        return []
    year_kw = {"year_reliable": media_type == "movie", "year_lower_bound": media_type != "movie"}
    cands = []
    for item in results:
        r_title, r_year = tmdb_title_year(item, media_type)
        # original_title / original_name also counts as an alias
        orig = getattr(item, "original_title", None) or getattr(item, "original_name", None) or ""
        aliases = [orig] if orig and orig != r_title else None
        score = score_candidate_aliases(query_title, query_year, r_title, r_year, aliases=aliases, **year_kw)
        cands.append(_candidate(item, media_type, score, alias_similarity(query_title, r_title, aliases)))

    if max(c["score"] for c in cands) < STRONG_MATCH:
        #----- Fetch official alternative titles for top candidates
        for c in sorted(cands, key=lambda x: x["score"], reverse=True)[:ALT_TITLE_LOOKUPS]:
            item = c["item"]
            r_title, r_year = tmdb_title_year(item, media_type)
            orig = getattr(item, "original_title", None) or getattr(item, "original_name", None) or ""
            aliases = list(await _tmdb_alternative_titles(media_type, getattr(item, "id", None)) or [])
            if orig:
                aliases.append(orig)
            c["score"] = max(c["score"], score_candidate_aliases(query_title, query_year, r_title, r_year, aliases=aliases, **year_kw))
            c["name_score"] = max(c["name_score"], alias_similarity(query_title, r_title, aliases))
            if c["score"] >= STRONG_MATCH:
                break
    cands.sort(key=lambda c: c["score"], reverse=True)
    return cands


async def pick_best(results, query_title: str, query_year: Optional[int], media_type: str, hints: dict | None = None):
    cands = await score_results(results, query_title, query_year, media_type)
    ordered, _ = order_candidates(cands, year=query_year, hints=hints, threshold=TMDB_THRESHOLD)
    return ordered[0]["item"] if ordered else None


async def search_candidates(title: str, type_: str, year: Optional[int] = None) -> list:
    is_tv = type_ != "movie"
    cache_key = f"tmdb_cands::{type_}::{title}::{year}"

    async def _produce():
        try:
            results = await raw_search(title, type_, None if is_tv else year)
            return await score_results(results, title, year, type_)
        except Exception as e:
            LOGGER.error(f"TMDb search failed for '{title}' [{type_}]: {e}")
            return []

    return await cached_call(TMDB_SEARCH_CACHE, cache_key, "tmdb_search", _produce)


async def safe_search(title: str, type_: str, year: Optional[int] = None, hints: dict | None = None,
                      info: dict | None = None):
    """Best TMDB search hit or None. ``info`` (optional dict) gets the chosen candidate and tie details."""
    info = info if info is not None else {}
    cands = await search_candidates(title, type_, year)
    ordered, order_info = order_candidates(cands, year=year, hints=hints, threshold=TMDB_THRESHOLD)
    info.update(order_info)
    info["candidates"] = cands[:6]
    if not ordered:
        if cands:
            LOGGER.info(f"TMDb '{title}' (year={year}) top result '{cands[0]['title']}' did not meet threshold")
        info["chosen"] = None
        return None
    info["chosen"] = ordered[0]
    return ordered[0]["item"]


#----- TMDB entry for an IMDb id: (media_type, PartialMovie/PartialTV) or None
async def find_by_imdb(imdb_id: str, media_type: str):
    imdb_id = str(imdb_id or "").strip()
    if not imdb_id.startswith("tt"):
        return None

    async def _produce():
        try:
            found = await _tmdb_call(lambda: get_tmdb_client().find().by_imdb(imdb_id))
        except Exception as e:
            LOGGER.warning(f"TMDb find failed for {imdb_id}: {e}")
            return None
        movies = list(getattr(found, "movie_results", None) or [])
        shows = list(getattr(found, "tv_results", None) or [])
        primary, other = (movies, shows) if media_type == "movie" else (shows, movies)
        return (primary or [None])[0]

    return await cached_call(TMDB_DETAILS_CACHE, ("find", media_type, imdb_id), "tmdb_find", _produce)


#----- Fill language / country / year of an IMDb-only (Cinemeta) payload from TMDB; never touches other fields
async def enrich_from_imdb(payload: dict, media_type: str) -> dict:
    if not payload or payload.get("original_language"):
        return payload
    item = await find_by_imdb(payload.get("imdb_id"), media_type)
    if item is None:
        return payload
    payload["original_language"] = getattr(item, "original_language", None) or None
    countries = list(getattr(item, "origin_country", None) or [])
    if countries and not payload.get("origin_country"):
        payload["origin_country"] = countries
    if not payload.get("year"):
        _, r_year = tmdb_title_year(item, media_type)
        payload["year"] = r_year or payload.get("year") or 0
    #----- Cinemeta falls back to the IMDb number as tmdb_id; swap in the real one
    imdb_digits = str(payload.get("imdb_id") or "").replace("tt", "")
    if getattr(item, "id", None) and str(payload.get("tmdb_id")) in (imdb_digits, imdb_digits.lstrip("0")):
        payload["tmdb_id"] = int(item.id)
    return payload


#----- {season_number: episode_count} from TMDB TV details
def tv_season_counts(tv) -> Optional[dict]:
    counts = {}
    for season in (getattr(tv, "seasons", None) or []):
        number, count = getattr(season, "season_number", None), getattr(season, "episode_count", None)
        if number is not None and count:
            counts[int(number)] = int(count)
    return counts or None


async def details(media_type: str, item_id):
    cache_key = (media_type, item_id)

    async def _produce():
        try:
            client = get_tmdb_client()
            target = client.movie(item_id) if media_type == "movie" else client.tv(item_id)

            async def _call():
                det = await target.details(append_to_response="external_ids,credits")
                det.images = await target.images()
                return det

            return await _tmdb_call(_call)
        except Exception as e:
            LOGGER.warning(f"TMDb {media_type} details fetch failed for id={item_id}: {e}")
            return None

    return await cached_call(TMDB_DETAILS_CACHE, cache_key, "tmdb_details", _produce)


async def episode_details(tv_id, season, episode):
    key = (tv_id, season, episode)

    async def _produce():
        try:
            return await _tmdb_call(lambda: get_tmdb_client().episode(tv_id, season, episode).details())
        except Exception:
            return None

    return await cached_call(EPISODE_CACHE, key, "tmdb_ep", _produce)


def _air_date_str(air_date) -> str:
    if not air_date:
        return ""
    if hasattr(air_date, "strftime"):
        return air_date.strftime("%Y-%m-%dT05:00:00.000Z")
    return str(air_date)


async def season_episode_map(tv_id, season) -> dict:
    det = await _tmdb_call(lambda: get_tmdb_client().season(tv_id, season).details())
    episodes = {}
    for ep in (getattr(det, "episodes", None) or []):
        number = getattr(ep, "episode_number", None)
        if number is None:
            continue
        episodes[int(number)] = {
            "title": getattr(ep, "name", "") or "",
            "image": format_tmdb_image(getattr(ep, "still_path", None), "original"),
            "plot": getattr(ep, "overview", "") or "",
            "released": _air_date_str(getattr(ep, "air_date", None)),
        }
    return episodes


async def cached_season_episodes(tv_id, season) -> dict:
    async def _produce():
        return await season_episode_map(tv_id, season)

    try:
        return await cached_call(EPISODE_CACHE, ("season", tv_id, season), "tmdb_season", _produce)
    except Exception as e:
        LOGGER.warning(f"TMDb season fetch failed for tv={tv_id} season={season}: {e}")
        return {}


async def external_imdb_id(media_type: str, tmdb_id) -> str | None:
    try:
        det = await details(media_type, tmdb_id)
        ext = getattr(det, "external_ids", None) if det else None
        return getattr(ext, "imdb_id", None) if ext else None
    except Exception:
        return None


def build_movie_payload(movie, quality, encoded_string) -> dict:
    release = getattr(movie, "release_date", None)
    title = movie.title or getattr(movie, "original_title", "") or ""
    eng = title
    orig = getattr(movie, "original_title", None) or title
    payload = {
        "tmdb_id": movie.id,
        "imdb_id": getattr(getattr(movie, "external_ids", None), "imdb_id", None),
        "title": title,
        "title_english": eng,
        "original_title": orig if orig != title else "",
        "year": getattr(release, "year", 0) if release else 0,
        "rate": getattr(movie, "vote_average", 0) or 0,
        "description": movie.overview or "",
        "poster": format_tmdb_image(movie.poster_path),
        "backdrop": format_tmdb_image(movie.backdrop_path, "original"),
        "logo": get_tmdb_logo(getattr(movie, "images", None)) or logo_from_imdb(
            getattr(getattr(movie, "external_ids", None), "imdb_id", None)
        ),
        "cast": _extract_cast(movie),
        "runtime": str(format_runtime(getattr(movie, "runtime", None))),
        "media_type": "movie",
        "genres": [g.name for g in (movie.genres or [])],
        "original_language": getattr(movie, "original_language", None),
        "origin_country": _tmdb_country_codes(movie),
        "quality": quality,
        "encoded_string": encoded_string,
    }
    return ensure_media_ids(payload, seed=f"tmdb:movie:{movie.id}")


def build_tv_payload(tv, ep, season, episode, quality, encoded_string) -> dict:
    first_air = getattr(tv, "first_air_date", None)
    last_air = getattr(tv, "last_air_date", None)
    year, year_end = parse_year_range(
        getattr(first_air, "year", None) if first_air else None,
        getattr(last_air, "year", None) if last_air else None,
    )
    series_runtime = tv.episode_run_time[0] if getattr(tv, "episode_run_time", None) else None
    runtime = format_runtime((getattr(ep, "runtime", None) if ep else None) or series_runtime)
    fallback_ep_title = f"S{season:02d}E{episode:02d}"
    title = tv.name or getattr(tv, "original_name", "") or ""
    orig = getattr(tv, "original_name", None) or title
    payload = {
        "tmdb_id": tv.id,
        "imdb_id": getattr(getattr(tv, "external_ids", None), "imdb_id", None),
        "title": title,
        "title_english": title,
        "original_title": orig if orig != title else "",
        "year": year,
        "year_end": year_end,
        "rate": getattr(tv, "vote_average", 0) or 0,
        "description": tv.overview or "",
        "poster": format_tmdb_image(tv.poster_path),
        "backdrop": format_tmdb_image(tv.backdrop_path, "original"),
        "logo": get_tmdb_logo(getattr(tv, "images", None)) or logo_from_imdb(
            getattr(getattr(tv, "external_ids", None), "imdb_id", None)
        ),
        "genres": [g.name for g in (tv.genres or [])],
        "media_type": "tv",
        "cast": _extract_cast(tv),
        "runtime": str(runtime),
        "original_language": getattr(tv, "original_language", None),
        "origin_country": _tmdb_country_codes(tv),
        "season_number": season,
        "episode_number": episode,
        "episode_title": getattr(ep, "name", fallback_ep_title) if ep else fallback_ep_title,
        "episode_backdrop": format_tmdb_image(getattr(ep, "still_path", None), "original") if ep else "",
        "episode_overview": getattr(ep, "overview", "") if ep else "",
        "episode_released": (
            ep.air_date.strftime("%Y-%m-%dT05:00:00.000Z")
            if (ep and getattr(ep, "air_date", None))
            else ""
        ),
        "quality": quality,
        "encoded_string": encoded_string,
    }
    return ensure_media_ids(payload, seed=f"tmdb:tv:{tv.id}")
