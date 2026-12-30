"""TheTVDB v4 metadata provider.

Requires a free TVDB API key (settings: tvdb_api).
Docs: https://thetvdb.github.io/v4-api/
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

import httpx

from Backend.helper.metadata.common import (
    ensure_media_ids,
    API_SEMAPHORE,
    STRONG_MATCH,
    TVDB_CACHE,
    TVDB_THRESHOLD,
    cached_call,
    format_imdb_images,
    logo_from_imdb,
    normalize_rating,
    parse_year_range,
    score_candidate_aliases,
    year_from_str,
    alias_similarity,
)
from Backend.helper.metadata.hints import is_indian
from Backend.helper.metadata.matching import EPISODE_CHECKS, episode_status, is_exact, order_candidates
from Backend.helper.settings_manager import SettingsManager
from Backend.logger import LOGGER

async def _imdb_fallback_rating(imdb_id: Optional[str], media_type: str) -> float:
    if not imdb_id:
        return 0.0
    try:
        from Backend.helper.metadata.providers import cinemeta
        detail = await cinemeta.cached_detail(imdb_id, media_type)
        if detail:
            return normalize_rating((detail.get("rating") or {}).get("star", 0))
    except Exception as e:
        LOGGER.debug(f"[TVDB] IMDb rating fallback failed for {imdb_id}: {e}")
    return 0.0

BASE = "https://api4.thetvdb.com/v4"
ARTWORK_BASE = "https://artworks.thetvdb.com"

_client: Optional[httpx.AsyncClient] = None
_client_lock = asyncio.Lock()
_token: Optional[str] = None
_token_expires: float = 0.0
_token_key: Optional[str] = None


def tvdb_api_key() -> str:
    try:
        return str(SettingsManager.current().tvdb_api or "").strip()
    except Exception:
        return ""


async def _get_client() -> httpx.AsyncClient:
    global _client
    async with _client_lock:
        if _client is None or _client.is_closed:
            _client = httpx.AsyncClient(timeout=20.0, follow_redirects=True)
        return _client


async def _ensure_token() -> Optional[str]:
    global _token, _token_expires, _token_key
    key = tvdb_api_key()
    if not key:
        return None
    #----- Token (and results fetched with it) belong to the key that made it
    if _token_key is not None and key != _token_key:
        _token, _token_expires = None, 0.0
        TVDB_CACHE.clear()
    _token_key = key
    now = time.time()
    if _token and now < _token_expires - 60:
        return _token
    try:
        client = await _get_client()
        async with API_SEMAPHORE:
            resp = await client.post(f"{BASE}/login", json={"apikey": key})
        if resp.status_code != 200:
            LOGGER.warning(f"[TVDB] login failed: HTTP {resp.status_code}")
            return None
        data = resp.json() or {}
        _token = ((data.get("data") or {}).get("token")) or None
        # Tokens are valid ~1 month; refresh earlier
        _token_expires = now + 25 * 24 * 3600
        return _token
    except Exception as e:
        LOGGER.warning(f"[TVDB] login error: {e}")
        return None


async def _get(path: str, params: dict | None = None) -> Optional[dict]:
    token = await _ensure_token()
    if not token:
        return None
    try:
        client = await _get_client()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        async with API_SEMAPHORE:
            resp = await client.get(f"{BASE}{path}", params=params or {}, headers=headers)
        if resp.status_code == 401:
            # force re-login once
            global _token, _token_expires
            _token, _token_expires = None, 0.0
            token = await _ensure_token()
            if not token:
                return None
            headers["Authorization"] = f"Bearer {token}"
            async with API_SEMAPHORE:
                resp = await client.get(f"{BASE}{path}", params=params or {}, headers=headers)
        if resp.status_code != 200:
            return None
        return resp.json()
    except Exception as e:
        LOGGER.warning(f"[TVDB] GET {path} failed: {e}")
        return None


def _art_url(path: str) -> str:
    if not path:
        return ""
    if path.startswith("http"):
        return path
    return f"{ARTWORK_BASE}{path}" if path.startswith("/") else f"{ARTWORK_BASE}/{path}"


def _pick_artwork(artworks: list, type_ids: set, prefer_lang: str = "eng") -> str:
    candidates = []
    for art in artworks or []:
        try:
            if int(art.get("type") or 0) in type_ids and art.get("image"):
                candidates.append(art)
        except (TypeError, ValueError):
            continue
    if not candidates:
        return ""
    lang_keys = {prefer_lang.lower(), "en"} if prefer_lang else set()
    preferred = [a for a in candidates if (a.get("language") or "").lower() in lang_keys]
    pool = preferred or candidates
    pool.sort(key=lambda a: (a.get("score") or 0), reverse=True)
    return _art_url(pool[0]["image"])


def _row_aliases(r: dict) -> list:
    aliases = []
    for key in ("aliases", "alias", "primary_translated", "translations"):
        val = r.get(key)
        if not val:
            continue
        if isinstance(val, dict):
            aliases.extend(val.values())
        elif isinstance(val, list):
            aliases.extend(val)
        else:
            aliases.append(val)
    #----- Some TVDB search rows put extra names under slug-like fields
    if r.get("slug"):
        aliases.append(str(r["slug"]).replace("-", " "))
    return aliases


def _row_year(r: dict) -> int:
    return year_from_str(r.get("year") or r.get("first_air_time") or r.get("release_date"))


def _candidate(r: dict, score: float, name_score: float) -> dict:
    imdb_id, tmdb_id = _remote_ids({"remoteIds": r.get("remote_ids") or []})
    lang = r.get("primary_language") or ""
    country = r.get("country") or ""
    translations = r.get("translations") if isinstance(r.get("translations"), dict) else {}
    return {
        "source": "tvdb",
        "id": r.get("tvdb_id") or r.get("id"),
        "title": translations.get("eng") or r.get("name") or "",
        "year": _row_year(r) or None,
        "lang": lang,
        "countries": [country] if country else [],
        "indian": is_indian(lang, [country] if country else []),
        "score": score,
        "name_score": name_score,
        "poster": r.get("image_url") or r.get("thumbnail") or "",
        "tmdb_id": tmdb_id,
        "imdb_id": imdb_id,
        "row": r,
    }


async def search_candidates(title: str, year: Optional[int] = None, entity: str = "series") -> list:
    """Every TVDB search result scored against the title, best first (stable on ties)."""
    if not tvdb_api_key():
        return []
    cache_key = f"tvdb_cands::{entity}::{title}::{year}"
    year_kw = {"year_reliable": entity == "movie", "year_lower_bound": entity == "series"}

    async def _produce():
        q = title.strip()
        if not q:
            return []
        data = await _get("/search", {"query": q, "type": entity, "limit": 10})
        results = (data or {}).get("data") or []
        if not results:
            return []

        cands = []
        for r in results:
            r_title = r.get("name") or (r.get("translations") or {}).get("eng") or ""
            aliases = _row_aliases(r)
            score = score_candidate_aliases(title, year, r_title, _row_year(r), aliases=aliases, **year_kw)
            cands.append(_candidate(r, score, alias_similarity(title, r_title, aliases)))

        #----- If still borderline, pull extended aliases/translations for the top candidates
        best_score = max(c["score"] for c in cands)
        if best_score < STRONG_MATCH:
            ranked = []
            for c in cands[:5]:
                r = c["row"]
                sc = score_candidate_aliases(
                    title, year, r.get("name") or "", _row_year(r), aliases=r.get("aliases") or [], **year_kw
                )
                ranked.append((sc, c))
            ranked.sort(key=lambda x: x[0], reverse=True)
            for _, c in ranked[:3]:
                r = c["row"]
                try:
                    tvdb_id = int(r.get("tvdb_id") or r.get("id"))
                except (TypeError, ValueError):
                    continue
                try:
                    ext = await (series_extended(tvdb_id) if entity == "series" else movie_extended(tvdb_id))
                except Exception:
                    ext = None
                if not ext:
                    continue
                ext_aliases = list(ext.get("aliases") or [])
                for tr in (ext.get("translations") or {}).get("nameTranslations") or []:
                    if isinstance(tr, dict) and tr.get("name"):
                        ext_aliases.append(tr["name"])
                    elif isinstance(tr, str):
                        ext_aliases.append(tr)
                ext_name = ext.get("name") or r.get("name") or ""
                ext_year = year_from_str(ext.get("year") or ext.get("firstAired") or r.get("year"))
                sc2 = score_candidate_aliases(title, year, ext_name, ext_year, aliases=ext_aliases, **year_kw)
                c["score"] = max(c["score"], sc2)
                c["name_score"] = max(c["name_score"], alias_similarity(title, ext_name, ext_aliases))

        cands.sort(key=lambda c: c["score"], reverse=True)
        return cands

    return await cached_call(TVDB_CACHE, cache_key, "tvdb_search", _produce)


async def search(title: str, year: Optional[int] = None, entity: str = "series") -> Optional[dict]:
    """Search TVDB and return best series/movie record or None."""
    cands = await search_candidates(title, year, entity)
    if not cands:
        return None
    best = cands[0]
    if best["score"] >= TVDB_THRESHOLD:
        LOGGER.info(f"[TVDB] match '{title}' -> '{best['row'].get('name')}' [{best['id']}] score={best['score']:.2f}")
        return best["row"]
    LOGGER.info(f"[TVDB] low-confidence for '{title}': '{best['row'].get('name')}' score={best['score']:.2f}")
    return None


async def series_extended(tvdb_id: int) -> Optional[dict]:
    cache_key = f"tvdb_series::{tvdb_id}"

    async def _produce():
        data = await _get(f"/series/{tvdb_id}/extended", {"meta": "translations"})
        return (data or {}).get("data")

    return await cached_call(TVDB_CACHE, cache_key, "tvdb_series", _produce)


async def movie_extended(tvdb_id: int) -> Optional[dict]:
    cache_key = f"tvdb_movie::{tvdb_id}"

    async def _produce():
        data = await _get(f"/movies/{tvdb_id}/extended", {"meta": "translations"})
        return (data or {}).get("data")

    return await cached_call(TVDB_CACHE, cache_key, "tvdb_movie", _produce)


async def _default_episodes(tvdb_id: int) -> list:
    cache_key = f"tvdb_eps0::{tvdb_id}"

    async def _produce():
        data = await _get(f"/series/{tvdb_id}/episodes/default", {"page": 0})
        episodes = (data or {}).get("data") or {}
        if isinstance(episodes, dict):
            episodes = episodes.get("episodes") or []
        return list(episodes or [])

    return await cached_call(TVDB_CACHE, cache_key, "tvdb_eps0", _produce)


async def episode_by_number(tvdb_id: int, season: int, episode: int) -> Optional[dict]:
    for ep in await _default_episodes(tvdb_id):
        try:
            if int(ep.get("seasonNumber") or -1) == int(season) and int(ep.get("number") or -1) == int(episode):
                return ep
        except (TypeError, ValueError):
            continue
    return None


#----- {season: highest episode number} from the first episode page; None when unknown or truncated
async def season_counts(tvdb_id: int) -> Optional[dict]:
    episodes = await _default_episodes(tvdb_id)
    if not episodes or len(episodes) >= 500:
        return None
    counts: dict = {}
    for ep in episodes:
        try:
            season, number = int(ep.get("seasonNumber")), int(ep.get("number"))
        except (TypeError, ValueError):
            continue
        counts[season] = max(counts.get(season, 0), number)
    return counts or None


async def _iter_series_episodes(tvdb_id: int, order: str = "default") -> list:
    """Page through TVDB series episodes (default or absolute order)."""
    all_eps: list = []
    page = 0
    while page < 40:  # hard safety cap
        data = await _get(
            f"/series/{tvdb_id}/episodes/{order}",
            {"page": page},
        )
        if not data:
            break
        block = (data.get("data") or {})
        if isinstance(block, dict):
            eps = block.get("episodes") or []
            links = block.get("links") or (data.get("links") or {})
        else:
            eps = block if isinstance(block, list) else []
            links = data.get("links") or {}
        if not eps:
            break
        all_eps.extend(eps)
        # pagination: TVDB v4 uses links.next
        next_url = None
        if isinstance(links, dict):
            next_url = links.get("next")
        if not next_url:
            break
        page += 1
    return all_eps


async def episode_translation(
    episode_id: int,
    lang: str = "eng",
) -> Optional[dict]:
    """Fetch episode translation, defaulting to English."""
    if not episode_id:
        return None
    # Always use TVDB's English language code.
    lang = "eng"

    cache_key = f"tvdb_ep_tr::{episode_id}::{lang}"

    async def _produce():
        data = await _get(
            f"/episodes/{episode_id}/translations/{lang}"
        )
        return (data or {}).get("data")

    return await cached_call(
        TVDB_CACHE,
        cache_key,
        "tvdb_ep_tr",
        _produce,
    )


async def episode_by_absolute(tvdb_id: int, absolute: int) -> Optional[dict]:
    """Resolve an absolute episode number to its TVDB aired-order episode record."""
    cache_key = f"tvdb_abs::{tvdb_id}::{absolute}"

    async def _produce():
        abs_n = int(absolute)
        if abs_n < 1:
            return None

        #----- Aired/default order preserves multi-season numbering (S/E)
        try:
            eps = await _iter_series_episodes(tvdb_id, order="default")
            for ep in eps:
                for key in ("absoluteNumber", "absoluteIndex", "absNumber"):
                    try:
                        if int(ep.get(key) or -1) == abs_n:
                            return ep
                    except (TypeError, ValueError):
                        continue

            #----- Fall back to 1-based positional index across regular aired seasons
            regular = []
            for ep in eps:
                try:
                    s_num = int(ep.get("seasonNumber") or 0)
                    e_num = int(ep.get("number") or 0)
                except (TypeError, ValueError):
                    continue
                if s_num > 0 and e_num > 0:
                    regular.append((s_num, e_num, ep))
            regular.sort(key=lambda item: (item[0], item[1]))
            if abs_n <= len(regular):
                return regular[abs_n - 1][2]
        except Exception as e:
            LOGGER.debug(f"[TVDB] default order abs scan failed for {tvdb_id}: {e}")

        #----- Final fallback to TVDB absolute order endpoint (single-season layout)
        try:
            eps = await _iter_series_episodes(tvdb_id, order="absolute")
            for ep in eps:
                try:
                    if int(ep.get("number") or -1) == abs_n:
                        return ep
                except (TypeError, ValueError):
                    continue
        except Exception as e:
            LOGGER.debug(f"[TVDB] absolute order fetch failed for {tvdb_id}: {e}")
        return None

    return await cached_call(TVDB_CACHE, cache_key, "tvdb_abs", _produce)


async def resolve_absolute_aired(tvdb_id: int, absolute: int) -> Optional[dict]:
    """Return aired (season_number, episode_number) for an absolute episode via TVDB."""
    if not tvdb_api_key() or not tvdb_id or int(absolute) < 1:
        return None
    ep = await episode_by_absolute(int(tvdb_id), int(absolute))
    if not ep:
        return None
    try:
        s_num = int(ep.get("seasonNumber") or 0)
        e_num = int(ep.get("number") or 0)
    except (TypeError, ValueError):
        return None
    if s_num < 1 or e_num < 1:
        return None
    return {
        "season_number": s_num,
        "episode_number": e_num,
        "tvdb_id": int(tvdb_id),
        "source": "tvdb",
    }


def _remote_ids(doc: dict) -> tuple:
    imdb_id = None
    tmdb_id = None
    for rid in (doc.get("remoteIds") or []):
        source = str(rid.get("sourceName") or rid.get("type") or "").lower()
        val = rid.get("id") or rid.get("value")
        if not val:
            continue
        if "imdb" in source:
            imdb_id = str(val)
            if not imdb_id.startswith("tt"):
                imdb_id = f"tt{imdb_id}" if imdb_id.isdigit() else imdb_id
        elif "themoviedb" in source or source == "tmdb":
            try:
                tmdb_id = int(val)
            except (TypeError, ValueError):
                pass
    return imdb_id, tmdb_id


def _english_translation(doc: dict) -> tuple[Optional[str], Optional[str]]:
    tr = doc.get("translations") or {}

    eng_name = None
    for item in tr.get("nameTranslations") or []:
        if not isinstance(item, dict) or item.get("isAlias"):
            continue

        language = str(item.get("language") or "").lower()
        if language in ("eng", "en") and item.get("name"):
            if item.get("isPrimary"):
                eng_name = item["name"]
                break
            eng_name = eng_name or item["name"]

    eng_overview = None
    for item in tr.get("overviewTranslations") or []:
        if not isinstance(item, dict):
            continue

        language = str(item.get("language") or "").lower()
        if language in ("eng", "en"):
            eng_overview = item.get("overview") or eng_overview

    return eng_name, eng_overview


def _genres(doc: dict) -> list:
    out = []
    for g in doc.get("genres") or []:
        name = g.get("name") if isinstance(g, dict) else str(g)
        if name:
            out.append(name)
    return out


async def build_series_payload(
    series: dict,
    ep: Optional[dict],
    season: int,
    episode: int,
    quality,
    encoded_string,
) -> dict:
    imdb_id, tmdb_id = _remote_ids(series)
    artworks = series.get("artworks") or []
    imdb_images = format_imdb_images(imdb_id)
    poster = (
        _pick_artwork(artworks, {2, 14, 27})
        or _art_url(series.get("image") or "")
        or imdb_images["poster"]
    )
    backdrop = (
        _pick_artwork(artworks, {3, 15, 19})
        or _art_url(series.get("background") or "")
        or imdb_images["backdrop"]
    )
    logo = _pick_artwork(artworks, {25, 23}) or logo_from_imdb(imdb_id)
    year, year_end = parse_year_range(
        series.get("firstAired") or series.get("year"),
        series.get("lastAired") or series.get("nextAired"),
    )
    # TVDB `score` is a popularity rank, not stars — prefer siteRating if present.
    rate = normalize_rating(
        series.get("siteRating")
        or series.get("rating")
        or (series.get("score") if (series.get("score") or 0) <= 10 else 0)
    )
    if not rate:
        rate = await _imdb_fallback_rating(imdb_id, "tv")
    fallback_ep = f"S{season:02d}E{episode:02d}"
    ep_title = (ep or {}).get("name") or fallback_ep
    ep_image = _art_url((ep or {}).get("image") or "")
    ep_overview = (ep or {}).get("overview") or ""
    ep_aired = (ep or {}).get("aired") or (ep or {}).get("firstAired") or ""
    title = series.get("name") or series.get("slug") or ""
    eng_name, eng_overview = _english_translation(series)
    ep_eng_name, ep_eng_overview = _english_translation(ep or {})
    ep_title = ep_eng_name or ep_title
    ep_overview = ep_eng_overview or ep_overview
    payload = {
        "tmdb_id": tmdb_id,
        "imdb_id": imdb_id,
        "title": eng_name or title,
        "title_english": eng_name or title,
        "original_title": series.get("name") or "",
        "year": year,
        "year_end": year_end,
        "rate": rate,
        "description": eng_overview or series.get("overview") or "",
        "poster": poster,
        "backdrop": backdrop,
        "logo": logo,
        "genres": _genres(series),
        "media_type": "tv",
        "cast": [],
        "runtime": "",
        "original_language": (series.get("originalLanguage") or None),
        "origin_country": list(series.get("originalCountry") or []) if isinstance(series.get("originalCountry"), list) else ([series["originalCountry"]] if series.get("originalCountry") else []),
        "season_number": season,
        "episode_number": episode,
        "episode_title": ep_title,
        "episode_backdrop": ep_image,
        "episode_overview": ep_overview,
        "episode_released": str(ep_aired),
        "quality": quality,
        "encoded_string": encoded_string,
        "tvdb_id": series.get("id"),
    }
    return ensure_media_ids(payload, seed=f"tvdb:{series.get('id')}")


async def build_movie_payload(movie: dict, quality, encoded_string) -> dict:
    imdb_id, tmdb_id = _remote_ids(movie)
    artworks = movie.get("artworks") or []
    imdb_images = format_imdb_images(imdb_id)
    poster = (
        _pick_artwork(artworks, {14, 2})
        or _art_url(movie.get("image") or "")
        or imdb_images["poster"]
    )
    backdrop = _pick_artwork(artworks, {15, 3}) or imdb_images["backdrop"]
    logo = _pick_artwork(artworks, {25, 23}) or logo_from_imdb(imdb_id)
    year, year_end = parse_year_range(movie.get("year") or movie.get("releaseDate"), None)
    rate = normalize_rating(
        movie.get("siteRating")
        or movie.get("rating")
        or (movie.get("score") if (movie.get("score") or 0) <= 10 else 0)
    )
    if not rate:
        rate = await _imdb_fallback_rating(imdb_id, "movie")
    runtime = movie.get("runtime")
    title = movie.get("name") or movie.get("slug") or ""
    eng_name, eng_overview = _english_translation(movie)
    payload = {
        "tmdb_id": tmdb_id,
        "imdb_id": imdb_id,
        "title": eng_name or title,
        "title_english": eng_name or title,
        "original_title": movie.get("name") or "",
        "year": year,
        "year_end": year_end,
        "rate": rate,
        "description": eng_overview or movie.get("overview") or "",
        "poster": poster,
        "backdrop": backdrop,
        "logo": logo,
        "genres": _genres(movie),
        "media_type": "movie",
        "cast": [],
        "runtime": f"{runtime} min" if runtime else "",
        "quality": quality,
        "encoded_string": encoded_string,
        "tvdb_id": movie.get("id"),
    }
    return ensure_media_ids(payload, seed=f"tvdb:{movie.get('id')}")


async def fetch_series_metadata(
    title, season, episode, encoded_string, year=None, quality=None,
    hints: dict | None = None, info: dict | None = None, check_episode: bool = False,
    absolute: bool = False,
) -> Optional[dict]:
    """Best TVDB series for the title. ``info`` (optional dict) is filled with
    the chosen candidate, tie/hint details and whether the episode is missing."""
    info = info if info is not None else {}
    cands = await search_candidates(title, year=year, entity="series")
    ordered, order_info = order_candidates(cands, year=year, hints=hints, threshold=TVDB_THRESHOLD)
    info.update(order_info)
    info["candidates"] = cands[:6]
    if not ordered:
        if cands:
            LOGGER.info(f"[TVDB] low-confidence for '{title}': '{cands[0]['title']}' score={cands[0]['score']:.2f}")
        return None

    #----- Prefer the first same-name show that actually has the requested episode
    chosen = ordered[0]
    info["episode_missing"] = False
    if check_episode and not absolute:
        checks = [c for c in ordered if is_exact(c)][:EPISODE_CHECKS] or ordered[:1]
        statuses = []
        for c in checks:
            try:
                status = episode_status(await season_counts(int(c["id"])), season, episode)
            except (TypeError, ValueError):
                status = "unknown"
            statuses.append(status)
            if status != "missing":
                chosen = c
                break
        else:
            chosen = checks[0]
            info["episode_missing"] = True
        #----- Skipping same-name shows that lack the episode settles the tie
        if chosen is not checks[0]:
            info["tie"] = []
    info["chosen"] = chosen
    hit = chosen["row"]
    LOGGER.info(f"[TVDB] match '{title}' -> '{hit.get('name')}' [{chosen['id']}] score={chosen['score']:.2f}")

    tvdb_id = hit.get("tvdb_id") or hit.get("id")
    try:
        tvdb_id = int(tvdb_id)
    except (TypeError, ValueError):
        return None
    series = await series_extended(tvdb_id)
    if not series:
        # fall back to search hit fields
        series = {
            "id": tvdb_id,
            "name": hit.get("name"),
            "overview": hit.get("overview"),
            "year": hit.get("year"),
            "image": hit.get("image_url") or hit.get("image"),
            "remoteIds": hit.get("remote_ids") or [],
        }

    use_season = int(season) if season is not None else 1
    use_episode = int(episode)
    if absolute:
        ep = await episode_by_absolute(tvdb_id, use_episode)
        if ep:
            try:
                ep_s = int(ep.get("seasonNumber") or 0)
                ep_e = int(ep.get("number") or 0)
                if ep_s > 0 and ep_e > 0:
                    use_season, use_episode = ep_s, ep_e
            except (TypeError, ValueError):
                pass
    else:
        ep = await episode_by_number(tvdb_id, use_season, use_episode)

    if ep and ep.get("id"):
        try:
            ep_tr = await episode_translation(ep["id"])
            if ep_tr:
                ep = dict(ep)
                ep["name"] = ep_tr.get("name") or ep.get("name")
                ep["overview"] = ep_tr.get("overview") or ep.get("overview")
        except Exception as e:
            LOGGER.debug(f"[TVDB] episode translation fetch failed for {ep.get('id')}: {e}")

    payload = await build_series_payload(series, ep, use_season, use_episode, quality, encoded_string)
    if absolute:
        payload["absolute_episode"] = int(episode)
    return payload


async def fetch_movie_metadata(title, encoded_string, year=None, quality=None) -> Optional[dict]:
    hit = await search(title, year=year, entity="movie")
    if not hit:
        return None
    tvdb_id = hit.get("tvdb_id") or hit.get("id")
    try:
        tvdb_id = int(tvdb_id)
    except (TypeError, ValueError):
        return None
    movie = await movie_extended(tvdb_id)
    if not movie:
        movie = {
            "id": tvdb_id,
            "name": hit.get("name"),
            "overview": hit.get("overview"),
            "year": hit.get("year"),
            "image": hit.get("image_url") or hit.get("image"),
            "remoteIds": hit.get("remote_ids") or [],
        }
    return await build_movie_payload(movie, quality, encoded_string)
