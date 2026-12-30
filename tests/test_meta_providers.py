import asyncio

from Backend.helper.metadata import episode_maps, resolvers
from Backend.helper.metadata.providers import cinemeta, tvdb
from Backend.helper.settings_manager import (
    ANIME_EPISODE_MAP_SOURCES,
    DEFAULT_ANIME_EPISODE_MAP_ORDER,
    DEFAULT_ANIME_META_PROVIDERS,
    DEFAULT_MOVIE_META_PROVIDERS,
    DEFAULT_SERIES_META_PROVIDERS,
    Settings,
    SettingsManager,
    normalize_provider_chain,
)


def _run(coro):
    return asyncio.run(coro)


def test_default_provider_chains_preserve_legacy_order():
    s = Settings({})
    assert s.movie_meta_providers == DEFAULT_MOVIE_META_PROVIDERS
    assert s.series_meta_providers == DEFAULT_SERIES_META_PROVIDERS
    assert s.anime_meta_providers == DEFAULT_ANIME_META_PROVIDERS
    assert s.anime_episode_map_order == DEFAULT_ANIME_EPISODE_MAP_ORDER


def test_normalize_provider_chain_dedupes_and_falls_back():
    cleaned = normalize_provider_chain(
        "TVDB, cinemeta, invalid, tvdb",
        ANIME_EPISODE_MAP_SOURCES,
        DEFAULT_ANIME_EPISODE_MAP_ORDER,
    )
    assert cleaned == ["tvdb", "cinemeta"]

    fallback = normalize_provider_chain(
        "unknown_only",
        ANIME_EPISODE_MAP_SOURCES,
        DEFAULT_ANIME_EPISODE_MAP_ORDER,
    )
    assert fallback == DEFAULT_ANIME_EPISODE_MAP_ORDER


def test_tvdb_episode_by_absolute_prefers_aired_order(monkeypatch):
    tvdb.TVDB_CACHE.clear()

    async def fake_iter(tvdb_id, order="default"):
        if order == "default":
            return [
                {"seasonNumber": 0, "number": 1, "name": "Special"},
                {"seasonNumber": 17, "number": 11, "absoluteNumber": 372, "name": "Ep 372"},
                {"seasonNumber": 17, "number": 12, "absoluteNumber": 373, "name": "Team 7, Assemble!"},
            ]
        return [{"seasonNumber": 1, "number": 373, "name": "Flat Ep 373"}]

    monkeypatch.setattr(tvdb, "_iter_series_episodes", fake_iter)
    ep = _run(tvdb.episode_by_absolute(79824, 373))
    assert ep["seasonNumber"] == 17
    assert ep["number"] == 12


def test_cinemeta_resolve_absolute_skips_specials(monkeypatch):
    async def fake_eps(imdb_id):
        return {
            (0, 1): {"title": "OVA"},
            (1, 1): {"title": "Ep 1"},
            (1, 2): {"title": "Ep 2"},
            (2, 1): {"title": "Ep 3"},
        }

    monkeypatch.setattr(cinemeta, "cached_series_episodes", fake_eps)
    res = _run(cinemeta.resolve_absolute_episode("tt0988824", 3))
    assert res is not None
    assert res[0] == 2 and res[1] == 1 and res[2]["title"] == "Ep 3"


def test_episode_map_order_prefers_cinemeta_and_guards_split_cour(monkeypatch):
    async def noop_lists():
        return episode_maps._anime_lists

    async def noop_bridge():
        return {}

    async def fake_cm(imdb_id, absolute):
        return (17, 12, {"title": "Team 7, Assemble!"})

    monkeypatch.setattr(episode_maps, "ensure_anime_lists", noop_lists)
    monkeypatch.setattr(episode_maps, "ensure_anibridge", noop_bridge)
    monkeypatch.setattr(cinemeta, "resolve_absolute_episode", fake_cm)

    # Continuous series (defaulttvdbseason="1") resolves via Cinemeta when prioritized
    continuous = episode_maps.AnimeListEntry(
        anidb_id=4880, tvdb_id=79824, default_tvdb_season="1", imdb_id="tt0988824"
    )
    # Split-cour season 2 (defaulttvdbseason="2") must NOT use whole-series Cinemeta index
    split_cour = episode_maps.AnimeListEntry(
        anidb_id=9999, tvdb_id=11111, default_tvdb_season="2", imdb_id="tt1111111"
    )
    monkeypatch.setattr(episode_maps, "_anime_lists", {4880: continuous, 9999: split_cour})

    hit_cont = _run(
        episode_maps.resolve_absolute_episode(
            373, anidb_id=4880, imdb_id="tt0988824", order=["cinemeta", "anime_lists"]
        )
    )
    assert hit_cont["source"] == "cinemeta"
    assert hit_cont["season_number"] == 17 and hit_cont["episode_number"] == 12

    hit_split = _run(
        episode_maps.resolve_absolute_episode(
            1, anidb_id=9999, imdb_id="tt1111111", order=["cinemeta", "anime_lists"]
        )
    )
    assert hit_split["source"] == "anime-lists"
    assert hit_split["season_number"] == 2 and hit_split["episode_number"] == 1


def test_resolve_movie_respects_custom_provider_order(monkeypatch):
    calls = []

    async def fake_tvdb_movie(title, encoded_string, year=None, quality=None):
        calls.append("tvdb")
        return {"media_type": "movie", "title": title, "tmdb_id": 101, "imdb_id": "tt0000101"}

    async def fake_tmdb_search(title, media_type, year=None):
        calls.append("tmdb")
        return None

    monkeypatch.setattr(SettingsManager, "_current", Settings({"movie_meta_providers": ["tvdb", "tmdb"]}))
    monkeypatch.setattr(tvdb, "fetch_movie_metadata", fake_tvdb_movie)
    monkeypatch.setattr(resolvers.tmdb, "safe_search", fake_tmdb_search)

    res = _run(resolvers.resolve_movie("Test Film", "enc", year=2025))
    assert res is not None and res["tmdb_id"] == 101
    assert calls == ["tvdb"]
