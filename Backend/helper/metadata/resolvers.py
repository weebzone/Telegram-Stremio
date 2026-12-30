"""Configurable priority chains for metadata resolution.

Default chains (overridable via SettingsManager):
  Anime  : Kitsu > TVDB > TMDB > Cinemeta
  Movies : TMDB > Cinemeta (optional: TVDB)
  Series : TVDB > Cinemeta > TMDB
"""
from __future__ import annotations

from typing import Optional

from Backend.helper.metadata.common import split_default_id, title_similarity, CINEMETA_THRESHOLD
from Backend.helper.metadata.providers import cinemeta, kitsu, tmdb, tvdb
from Backend.helper.settings_manager import SettingsManager
from Backend.logger import LOGGER


# ── Movies ───────────────────────────────────────────────────────────────────

async def _movie_from_tmdb(title, encoded_string, year, quality, tmdb_id) -> Optional[dict]:
    if not tmdb_id:
        hit = await tmdb.safe_search(title, "movie", year)
        if hit:
            tmdb_id = hit.id
    if not tmdb_id:
        return None
    movie = await tmdb.details("movie", tmdb_id)
    if not movie:
        return None
    LOGGER.info(f"[MOVIE] TMDB hit for '{title}' (year={year})")
    return tmdb.build_movie_payload(movie, quality, encoded_string)


async def _movie_from_cinemeta(title, encoded_string, year, quality, imdb_id, explicit_imdb) -> Optional[dict]:
    if not imdb_id:
        imdb_id = await cinemeta.safe_search(title, "movie", year)
    if not imdb_id:
        return None
    try:
        detail = await cinemeta.cached_detail(imdb_id, "movie")
        if detail:
            sim = title_similarity(title, detail.get("title", ""))
            if sim >= CINEMETA_THRESHOLD or explicit_imdb:
                LOGGER.info(f"[MOVIE] Cinemeta hit for '{title}' (year={year})")
                return cinemeta.build_movie_payload(detail, imdb_id, title, quality, encoded_string)
            LOGGER.info(
                f"[MOVIE] Cinemeta title mismatch for '{title}': "
                f"got '{detail.get('title')}' (sim={sim:.2f})"
            )
    except Exception as e:
        LOGGER.warning(f"Cinemeta movie fetch failed [{title}]: {e}")
    return None


async def _movie_from_tvdb(title, encoded_string, year, quality) -> Optional[dict]:
    try:
        result = await tvdb.fetch_movie_metadata(title, encoded_string, year=year, quality=quality)
        if result:
            LOGGER.info(f"[MOVIE] TVDB hit for '{title}' (year={year})")
            return result
    except Exception as e:
        LOGGER.warning(f"[MOVIE] TVDB error for '{title}': {e}")
    return None


async def resolve_movie(
    title: str,
    encoded_string,
    year=None,
    quality=None,
    default_id=None,
) -> Optional[dict]:
    imdb_id, tmdb_id, explicit_imdb, force_tmdb = split_default_id(default_id)

    # Explicit overrides skip the configured chain
    if tmdb_id and force_tmdb:
        movie = await tmdb.details("movie", tmdb_id)
        if movie:
            return tmdb.build_movie_payload(movie, quality, encoded_string)

    if imdb_id and explicit_imdb:
        try:
            detail = await cinemeta.cached_detail(imdb_id, "movie")
            if detail:
                return cinemeta.build_movie_payload(detail, imdb_id, title, quality, encoded_string)
        except Exception as e:
            LOGGER.warning(f"Cinemeta explicit movie fetch failed [{imdb_id}]: {e}")

    chain = SettingsManager.current().movie_meta_providers
    for provider in chain:
        if provider == "tmdb":
            result = await _movie_from_tmdb(title, encoded_string, year, quality, tmdb_id)
        elif provider == "cinemeta":
            result = await _movie_from_cinemeta(title, encoded_string, year, quality, imdb_id, explicit_imdb)
        elif provider == "tvdb":
            result = await _movie_from_tvdb(title, encoded_string, year, quality)
        else:
            continue
        if result:
            return result

    LOGGER.info(f"[MOVIE] No metadata for '{title}' (year={year})")
    return None


# ── Series ───────────────────────────────────────────────────────────────────

async def _series_from_tvdb(title, season, episode, encoded_string, year, quality) -> Optional[dict]:
    try:
        result = await tvdb.fetch_series_metadata(
            title, season, episode, encoded_string, year=year, quality=quality
        )
        if result:
            LOGGER.info(f"[SERIES] TVDB hit for '{title}' S{season:02d}E{episode:02d}")
            return result
    except Exception as e:
        LOGGER.warning(f"[SERIES] TVDB error for '{title}': {e}")
    return None


async def _series_from_cinemeta(
    title, season, episode, encoded_string, year, quality, imdb_id, explicit_imdb
) -> Optional[dict]:
    if not imdb_id:
        imdb_id = await cinemeta.safe_search(title, "tvSeries", year)
    if not imdb_id:
        return None
    try:
        detail = await cinemeta.cached_detail(imdb_id, "tvSeries")
        ep = await cinemeta.cached_season(imdb_id, season, episode)
        if detail:
            sim = title_similarity(title, detail.get("title", ""))
            if sim >= CINEMETA_THRESHOLD or explicit_imdb:
                LOGGER.info(f"[SERIES] Cinemeta hit for '{title}' S{season:02d}E{episode:02d}")
                return cinemeta.build_tv_payload(
                    detail, ep or {}, imdb_id, title, season, episode, quality, encoded_string
                )
            LOGGER.info(
                f"[SERIES] Cinemeta title mismatch for '{title}': "
                f"got '{detail.get('title')}' (sim={sim:.2f})"
            )
    except Exception as e:
        LOGGER.warning(f"Cinemeta TV fetch failed [{title}]: {e}")
    return None


async def _series_from_tmdb(title, season, episode, encoded_string, year, quality, tmdb_id) -> Optional[dict]:
    if not tmdb_id:
        hit = await tmdb.safe_search(title, "tv", year)
        if hit:
            tmdb_id = hit.id
    if not tmdb_id:
        return None
    tv = await tmdb.details("tv", tmdb_id)
    if not tv:
        return None
    ep = await tmdb.episode_details(tmdb_id, season, episode)
    LOGGER.info(f"[SERIES] TMDB hit for '{title}' S{season:02d}E{episode:02d}")
    return tmdb.build_tv_payload(tv, ep, season, episode, quality, encoded_string)


async def resolve_series(
    title: str,
    season: int,
    episode: int,
    encoded_string,
    year=None,
    quality=None,
    default_id=None,
) -> Optional[dict]:
    imdb_id, tmdb_id, explicit_imdb, force_tmdb = split_default_id(default_id)

    # Explicit overrides skip the configured chain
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
                return cinemeta.build_tv_payload(
                    detail, ep or {}, imdb_id, title, season, episode, quality, encoded_string
                )
        except Exception as e:
            LOGGER.warning(f"Cinemeta explicit TV fetch failed [{imdb_id}]: {e}")

    chain = SettingsManager.current().series_meta_providers
    for provider in chain:
        if provider == "tvdb":
            result = await _series_from_tvdb(title, season, episode, encoded_string, year, quality)
        elif provider == "cinemeta":
            result = await _series_from_cinemeta(
                title, season, episode, encoded_string, year, quality, imdb_id, explicit_imdb
            )
        elif provider == "tmdb":
            result = await _series_from_tmdb(title, season, episode, encoded_string, year, quality, tmdb_id)
        else:
            continue
        if result:
            return result

    LOGGER.info(f"[SERIES] No metadata for '{title}' S{season:02d}E{episode:02d}")
    return None


# ── Anime ────────────────────────────────────────────────────────────────────

async def resolve_anime_tv(
    title: str,
    season,
    episode: int,
    encoded_string,
    year=None,
    quality=None,
    absolute: bool = False,
) -> Optional[dict]:
    """Resolve anime episode metadata using the configured anime provider chain."""
    absolute = bool(absolute or season is None)
    label = f"E{episode}" if absolute else f"S{int(season):02d}E{int(episode):02d}"
    use_season = 1 if absolute else int(season)
    use_episode = int(episode)

    chain = SettingsManager.current().anime_meta_providers
    for provider in chain:
        if provider == "kitsu":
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

        elif provider == "tvdb":
            try:
                result = await tvdb.fetch_series_metadata(
                    title, use_season, use_episode, encoded_string,
                    year=year, quality=quality, absolute=absolute,
                )
                if result:
                    LOGGER.info(f"[ANIME] TVDB hit for '{title}' {label}")
                    return result
            except Exception as e:
                LOGGER.warning(f"[ANIME] TVDB error for '{title}': {e}")

        elif provider == "tmdb":
            hit = await tmdb.safe_search(title, "tv", year)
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

        elif provider == "cinemeta":
            imdb_id = await cinemeta.safe_search(title, "tvSeries", year)
            if imdb_id:
                try:
                    detail = await cinemeta.cached_detail(imdb_id, "tvSeries")
                    if detail:
                        mapped_season, mapped_episode = use_season, use_episode
                        ep = {}
                        if absolute:
                            resolved = await cinemeta.resolve_absolute_episode(imdb_id, use_episode)
                            if resolved:
                                mapped_season, mapped_episode, ep = resolved
                        else:
                            ep = await cinemeta.cached_season(imdb_id, use_season, use_episode) or {}
                        LOGGER.info(f"[ANIME] Cinemeta hit for '{title}' {label}")
                        payload = cinemeta.build_tv_payload(
                            detail, ep, imdb_id, title, mapped_season, mapped_episode, quality, encoded_string
                        )
                        if absolute:
                            payload["absolute_episode"] = use_episode
                            if not ep.get("title"):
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
    chain = SettingsManager.current().anime_meta_providers
    for provider in chain:
        if provider == "kitsu":
            try:
                result = await kitsu.fetch_anime_movie(title, encoded_string, year=year, quality=quality)
                if result:
                    LOGGER.info(f"[ANIME] Kitsu movie hit for '{title}'")
                    return result
            except Exception as e:
                LOGGER.warning(f"[ANIME] Kitsu movie error for '{title}': {e}")

        elif provider == "tvdb":
            try:
                result = await tvdb.fetch_movie_metadata(title, encoded_string, year=year, quality=quality)
                if result:
                    LOGGER.info(f"[ANIME] TVDB movie hit for '{title}'")
                    return result
            except Exception as e:
                LOGGER.warning(f"[ANIME] TVDB movie error for '{title}': {e}")

        elif provider == "tmdb":
            hit = await tmdb.safe_search(title, "movie", year)
            if hit:
                movie = await tmdb.details("movie", hit.id)
                if movie:
                    LOGGER.info(f"[ANIME] TMDB movie hit for '{title}'")
                    return tmdb.build_movie_payload(movie, quality, encoded_string)

        elif provider == "cinemeta":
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
