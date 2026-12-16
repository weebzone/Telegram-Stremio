from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from Backend.helper.metadata.common import COMBINED_EPISODE_BASE, COMBINED_SEASON
from Backend.helper.metadata.providers import cinemeta, tmdb
from Backend.logger import LOGGER

EpisodeFields = Dict[str, str]
EpisodeKey = Tuple[int, int]
CinemetaFetch = Callable[[str], Awaitable[Dict[EpisodeKey, EpisodeFields]]]
TmdbSeasonFetch = Callable[[Any, int], Awaitable[Dict[int, EpisodeFields]]]

FIELDS = ("title", "image", "plot", "released")
REFRESH_TIMEOUT = 20.0


def _as_int(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_combined(season: Optional[int], episode: Optional[int]) -> bool:
    return season == COMBINED_SEASON and episode is not None and episode >= COMBINED_EPISODE_BASE


def _episode_keys(seasons: List[dict]) -> List[EpisodeKey]:
    keys = []
    for season in seasons or []:
        s_num = _as_int(season.get("season_number"))
        for episode in season.get("episodes") or []:
            e_num = _as_int(episode.get("episode_number"))
            if s_num is None or e_num is None or _is_combined(s_num, e_num):
                continue
            keys.append((s_num, e_num))
    return keys


def _missing(fields: Optional[EpisodeFields]) -> bool:
    return not fields or not all(fields.get(f) for f in FIELDS)


async def _resolve(
    resolved: Dict[EpisodeKey, EpisodeFields],
    keys: List[EpisodeKey],
    imdb_id: Optional[str],
    tmdb_id,
    cinemeta_fetch: CinemetaFetch,
    tmdb_season_fetch: TmdbSeasonFetch,
    tmdb_enabled: bool,
) -> None:
    if imdb_id:
        try:
            show = await cinemeta_fetch(imdb_id) or {}
        except Exception as e:
            LOGGER.warning(f"Rescan: Cinemeta episode lookup failed for {imdb_id}: {e}")
            show = {}
        for key in keys:
            if key in show:
                resolved[key] = dict(show[key])

    if not (tmdb_id and tmdb_enabled):
        return
    seasons_needed = sorted({s for s, e in keys if (s, e) not in resolved})
    if not seasons_needed:
        return

    async def _fetch(season: int):
        try:
            return season, await tmdb_season_fetch(tmdb_id, season) or {}
        except Exception as e:
            LOGGER.warning(f"Rescan: TMDb season {season} lookup failed for {tmdb_id}: {e}")
            return season, {}

    results = dict(await asyncio.gather(*(_fetch(s) for s in seasons_needed)))
    for s_num, e_num in keys:
        tmdb_fields = results.get(s_num, {}).get(e_num)
        if not tmdb_fields:
            continue
        current = resolved.get((s_num, e_num))
        if not _missing(current):
            continue
        merged = dict(current or {})
        for field in FIELDS:
            if not merged.get(field) and tmdb_fields.get(field):
                merged[field] = tmdb_fields[field]
        resolved[(s_num, e_num)] = merged


#----- keep_existing: a field the providers did not return keeps the episode's current value
#----- (same-show rescan, provider timeout/miss); generic fallbacks only fill empty fields.
#----- Without it (identity changed) old values belong to another show and are replaced.
def _apply(episode: dict, s_num, e_num, fields: Optional[EpisodeFields], fallback_image: str,
           keep_existing: bool = False) -> dict:
    updated = dict(episode)
    fields = fields or {}

    def _existing(key: str):
        return episode.get(key) if keep_existing else None

    if _is_combined(s_num, e_num):
        title = f"Season {e_num - COMBINED_EPISODE_BASE} Combined"
    elif s_num is not None and e_num is not None:
        title = fields.get("title") or _existing("title") or f"S{s_num:02d}E{e_num:02d}"
    else:
        title = fields.get("title") or _existing("title") or str(episode.get("episode_number") or "")
    updated["title"] = title
    updated["overview"] = fields.get("plot") or _existing("overview") or ""
    updated["released"] = str(fields.get("released") or _existing("released") or "")
    updated["episode_backdrop"] = fields.get("image") or _existing("episode_backdrop") or fallback_image
    return updated


async def refresh_episode_metadata(
    doc: dict,
    imdb_id: Optional[str],
    tmdb_id=None,
    *,
    cinemeta_fetch: Optional[CinemetaFetch] = None,
    tmdb_season_fetch: Optional[TmdbSeasonFetch] = None,
    tmdb_enabled: Optional[bool] = None,
    timeout: float = REFRESH_TIMEOUT,
    keep_existing: bool = False,
) -> List[dict]:
    seasons = doc.get("seasons") or []
    keys = _episode_keys(seasons)
    resolved: Dict[EpisodeKey, EpisodeFields] = {}

    if keys:
        if tmdb_enabled is None:
            tmdb_enabled = bool(tmdb.tmdb_api_key())
        task = asyncio.ensure_future(_resolve(
            resolved, keys, imdb_id, tmdb_id,
            cinemeta_fetch or cinemeta.cached_series_episodes,
            tmdb_season_fetch or tmdb.cached_season_episodes,
            tmdb_enabled,
        ))
        done, _ = await asyncio.wait({task}, timeout=timeout)
        if not done:
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
            LOGGER.warning(
                f"Rescan: episode metadata refresh for '{doc.get('title')}' timed out after {timeout}s; "
                f"{len(keys) - len(resolved)} of {len(keys)} episodes keep existing or generic values"
            )
        elif task.exception() is not None:
            LOGGER.warning(f"Rescan: episode metadata refresh failed for '{doc.get('title')}': {task.exception()}")

    snapshot = dict(resolved)
    unresolved = sum(1 for k in keys if k not in snapshot)
    if unresolved:
        LOGGER.warning(
            f"Rescan: no episode metadata for {unresolved} of {len(keys)} episodes of "
            f"'{doc.get('title')}' (imdb={imdb_id}, tmdb={tmdb_id}); using generic titles"
        )

    fallback_image = doc.get("backdrop") or doc.get("poster") or ""
    refreshed = []
    for season in seasons:
        s_num = _as_int(season.get("season_number"))
        new_season = dict(season)
        new_season["episodes"] = [
            _apply(
                episode, s_num, _as_int(episode.get("episode_number")),
                snapshot.get((s_num, _as_int(episode.get("episode_number")))),
                fallback_image,
                keep_existing,
            )
            for episode in season.get("episodes") or []
        ]
        refreshed.append(new_season)
    return refreshed
