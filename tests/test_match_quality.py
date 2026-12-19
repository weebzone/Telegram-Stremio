import asyncio
import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("DATABASE", "mongodb://localhost:27017/track,mongodb://localhost:27017/store")
os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "test")
os.environ.setdefault("BOT_TOKEN", "1:test")
os.environ.setdefault("OWNER_ID", "1000")

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

from Backend.fastapi.routes import template_routes
from Backend.helper import auto_catalog, match_review
from Backend.helper import database as database_module
from Backend.helper.database import Database
from Backend.helper.encrypt import encode_string
from Backend.helper.metadata import entry, resolvers
from Backend.helper.metadata.common import alias_similarity, score_candidate_aliases, title_similarity
from Backend.helper.metadata.hints import build_hints, strip_title_noise
from Backend.helper.metadata.matching import episode_status, order_candidates, review_reasons
from Backend.helper.metadata.parse import parse_media_name
from Backend.helper.metadata.providers import kitsu, tmdb, tvdb


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _no_webdav(monkeypatch):
    monkeypatch.setattr(database_module, "invalidate_webdav_cache", lambda: None)


# ─────────────────────────────────────────────────────────────────────────────
# Part 1: parsing
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name,title,year", [
    ("Jawan.Hindi.720p.mkv", "Jawan", None),
    ("Animal.Hindi.1080p.mkv", "Animal", None),
    ("Jailer.Tamil.720p.mkv", "Jailer", None),
    ("Kantara.Kannada.1080p.mkv", "Kantara", None),
    ("Hindi.Medium.2017.1080p.mkv", "Hindi Medium", 2017),
    ("English.Vinglish.2012.1080p.mkv", "English Vinglish", 2012),
    ("Bengal.Tiger.2015.Kannada.mkv", "Bengal Tiger", 2015),
    ("Johnny.English.2003.1080p.mkv", "Johnny English", 2003),
    ("Blade.Runner.2049.2017.1080p.mkv", "Blade Runner 2049", 2017),
    ("2012.2009.1080p.BluRay.mkv", "2012", 2009),
    ("1917.2019.1080p.mkv", "1917", 2019),
    ("@CinemaChannel - Animal (2023) Hindi 1080p.mkv", "Animal", 2023),
    ("[Telegram@MoviesHub] Jawan 2023 Hindi 720p HDRip.mkv", "Jawan", 2023),
    ("www.1TamilMV.xyz - Leo (2023) Tamil HQ HDRip - 1080p - x264 - AAC.mkv", "Leo", 2023),
])
def test_parse_movie_titles(name, title, year):
    parsed = parse_media_name(name)
    assert parsed["title"] == title
    assert parsed["year"] == year


def test_parse_strips_leading_channel_handle_on_series():
    parsed = parse_media_name("@Webseries Mirzapur S01E01 (Hindi) 720p.mkv")
    assert (parsed["title"], parsed["season"], parsed["episode"]) == ("Mirzapur", 1, 1)
    assert parsed["languages"] == ["hi"]


def test_parse_year_followed_by_title_words_is_part_of_series_title():
    parsed = parse_media_name("Scam.1992.The.Harshad.Mehta.Story.S01E01.1080p.mkv")
    assert parsed["title"] == "Scam 1992 The Harshad Mehta Story"
    assert parsed["year"] is None


@pytest.mark.parametrize("name,title,year", [
    ("Doctor.Who.2005.S01E01.mkv", "Doctor Who", 2005),
    ("Mirzapur.2018.S01E01.Hindi.mkv", "Mirzapur", 2018),
    ("Teen.Wolf.2011.S01E01.720p.mkv", "Teen Wolf", 2011),
])
def test_parse_series_year_kept_when_no_title_words_follow(name, title, year):
    parsed = parse_media_name(name)
    assert (parsed["title"], parsed["year"]) == (title, year)


def test_strip_title_noise_keeps_real_titles():
    assert strip_title_noise("Leo Tamil Dubbed") == "Leo"
    assert strip_title_noise("Movie English Dubbed") == "Movie"
    assert strip_title_noise("The English") == "The English"
    assert strip_title_noise("Hindi") == "Hindi"
    assert strip_title_noise("Johnny English") == "Johnny English"


def test_parse_carries_languages_and_platforms():
    parsed = parse_media_name(
        "Octopus.S01E01.The.New.Neighbours.2160p.ZEE5.WEB-DL.Hindi+Tamil.DDP5.1.H.265-Archie.mkv"
    )
    assert parsed["languages"] == ["hi", "ta"]
    assert parsed["platforms"] == ["ZEE5"]
    assert parse_media_name("Asur.S02E01.Hindi.JC.1080p.mkv")["platforms"] == ["JIOCINEMA"]
    assert parse_media_name("Gullak.S04E01.Hindi.SonyLIV.1080p.mkv")["platforms"] == ["SONYLIV"]
    #----- Language words inside the title are not hints
    assert parse_media_name("Hindi.Medium.2017.1080p.mkv")["languages"] == []


@pytest.mark.parametrize("name,indian", [
    ("The.Night.Manager.S01E01.Hindi.1080p.mkv", True),
    ("The.Office.S01E01.HOTSTAR.1080p.mkv", True),
    ("The.November.Man.2014.1080p.BluRay.[Hindi+English].mkv", False),
    ("Movie.2020.Dual.Audio.Hindi.720p.mkv", False),
    ("The.Family.Man.S02E01.1080p.AMZN.mkv", False),
    ("Breaking.Bad.S01E01.720p.mkv", False),
])
def test_indian_hint(name, indian):
    assert build_hints(parse_media_name(name))["indian"] is indian


# ─────────────────────────────────────────────────────────────────────────────
# Part 2: scoring (series year, qualifiers, accents)
# ─────────────────────────────────────────────────────────────────────────────
def test_series_year_beats_same_name_show_from_another_year():
    old = score_candidate_aliases("Doctor Who", 2005, "Doctor Who", 1963, year_reliable=False, year_lower_bound=True)
    new = score_candidate_aliases("Doctor Who", 2005, "Doctor Who (2005)", 2005, year_reliable=False, year_lower_bound=True)
    assert new > old


def test_qualifier_suffix_counts_as_same_name_slightly_below_exact():
    assert alias_similarity("Hostages", "Hostages (IN)") == pytest.approx(0.99)
    assert alias_similarity("The Office US", "The Office (US)") == 1.0
    assert alias_similarity("Doctor Who", "Doctor Who (2005)", ["Doctor Who"]) == 1.0


def test_accents_are_folded_for_latin_titles():
    assert title_similarity("Shogun", "Shōgun") == 1.0
    assert title_similarity("Amelie", "Amélie") == 1.0


# ─────────────────────────────────────────────────────────────────────────────
# Part 3: candidate ordering / language tie-break
# ─────────────────────────────────────────────────────────────────────────────
def _cand(cid, title, year, indian, score=1.0, name_score=1.0, source="tmdb", lang=""):
    return {"source": source, "id": cid, "title": title, "year": year, "indian": indian, "lang": lang,
            "score": score, "name_score": name_score, "tmdb_id": cid, "imdb_id": None, "poster": ""}


def test_hint_breaks_tie_between_same_name_titles():
    cands = [_cand(1, "Leo", 2023, False), _cand(2, "Leo", 2023, True)]
    ordered, info = order_candidates(cands, year=2023, hints={"indian": True})
    assert ordered[0]["id"] == 2 and info["hint_used"] and not info["tie"]
    #----- Without a hint the provider order stays and the tie is reported
    ordered, info = order_candidates(cands, year=2023, hints={})
    assert ordered[0]["id"] == 1 and len(info["tie"]) == 2


def test_hint_never_overrides_a_unique_good_match():
    cands = [_cand(1, "Youth of May", 2021, False), _cand(2, "May Youth", 2019, True, score=0.7, name_score=0.7)]
    ordered, _ = order_candidates(cands, year=2021, hints={"indian": True})
    assert ordered[0]["id"] == 1


def test_unwatched_same_name_title_is_not_a_tie():
    big, short = _cand(1, "Dune", 2021, None), _cand(2, "Dune", 2021, None)
    big["votes"], short["votes"] = 12000, 3
    ordered, info = order_candidates([big, short], year=2021, hints={})
    assert ordered[0]["id"] == 1 and info["tie"] == []
    short["votes"] = 4000
    assert len(order_candidates([big, short], year=2021, hints={})[1]["tie"]) == 2


def test_year_group_comes_first():
    cands = [_cand(1, "Doctor Who", 1963, False), _cand(2, "Doctor Who", 2005, False)]
    ordered, info = order_candidates(cands, year=2005, hints={})
    assert ordered[0]["id"] == 2 and not info["tie"]


@pytest.mark.parametrize("counts,season,episode,expected", [
    ({1: 10, 2: 8}, 2, 5, "ok"),
    ({1: 10, 2: 8}, 2, 10, "ok"),        # latest season: brand-new episodes allowed
    ({1: 10, 2: 8}, 1, 12, "missing"),   # older season is complete
    ({1: 2}, 1, 7, "missing"),
    ({1: 13}, 2, 1, "missing"),          # season does not exist
    (None, 2, 1, "unknown"),
])
def test_episode_status(counts, season, episode, expected):
    assert episode_status(counts, season, episode) == expected


def test_review_reasons():
    chosen = _cand(1, "Breach", 2010, False, name_score=0.77)
    reasons = review_reasons("Breathe", chosen, {"episode_missing": True}, {}, season=1, episode=3)
    assert [r["code"] for r in reasons] == ["near_name", "episode_missing"]
    assert review_reasons("Breaking Bad", _cand(1, "Breaking Bad", 2008, None), {}, {}) == []


# ─────────────────────────────────────────────────────────────────────────────
# Part 4: provider behaviour
# ─────────────────────────────────────────────────────────────────────────────
def test_kitsu_abbreviation_does_not_beat_real_title():
    onigiri = {"canonicalTitle": "Onigiri", "titles": {"en": "Onigiri", "ja_jp": "鬼斬"},
               "abbreviatedTitles": ["Demon Cutter", "Demon Slayer"], "slug": "onigiri"}
    kny = {"canonicalTitle": "Kimetsu no Yaiba",
           "titles": {"en": "Demon Slayer: Kimetsu no Yaiba", "en_jp": "Kimetsu no Yaiba"},
           "abbreviatedTitles": ["KnY"], "slug": "kimetsu-no-yaiba"}
    assert kitsu._title_score("Demon Slayer", kny) > kitsu._title_score("Demon Slayer", onigiri)
    assert kitsu._title_score("Kimetsu no Yaiba", kny) == 1.0


def _tvdb_cand(cid, name, year, indian, name_score=1.0):
    c = _cand(cid, name, year, indian, name_score=name_score, source="tvdb")
    c["row"] = {"tvdb_id": str(cid), "name": name, "year": str(year)}
    return c


def _patch_tvdb(monkeypatch, cands, counts):
    async def search_candidates(title, year=None, entity="series"):
        return cands

    async def season_counts(tvdb_id):
        return counts.get(int(tvdb_id))

    async def series_extended(tvdb_id):
        return None

    async def episode_by_number(*a):
        return None

    async def build(series, ep, season, episode, quality, enc):
        return {"title": series["name"], "tvdb_id": series["id"], "media_type": "tv"}

    monkeypatch.setattr(tvdb, "search_candidates", search_candidates)
    monkeypatch.setattr(tvdb, "season_counts", season_counts)
    monkeypatch.setattr(tvdb, "series_extended", series_extended)
    monkeypatch.setattr(tvdb, "episode_by_number", episode_by_number)
    monkeypatch.setattr(tvdb, "build_series_payload", build)


def test_tvdb_skips_same_name_show_without_the_episode(monkeypatch):
    _patch_tvdb(monkeypatch, [
        _tvdb_cand(71866, "The Family Man", 1990, False),
        _tvdb_cand(369284, "The Family Man", 2019, True),
    ], {71866: {1: 22}, 369284: {1: 10, 2: 9}})
    info = {}
    result = run(tvdb.fetch_series_metadata("The Family Man", 2, 1, "enc", info=info, check_episode=True))
    assert result["tvdb_id"] == 369284
    assert info["episode_missing"] is False and info["tie"] == []


def test_tvdb_reports_missing_episode_when_no_candidate_has_it(monkeypatch):
    _patch_tvdb(monkeypatch, [_tvdb_cand(1, "Show", 2010, False)], {1: {1: 2}})
    info = {}
    result = run(tvdb.fetch_series_metadata("Show", 1, 7, "enc", info=info, check_episode=True))
    assert result["tvdb_id"] == 1 and info["episode_missing"] is True


def test_resolve_series_prefers_exact_name_from_next_provider(monkeypatch):
    _patch_tvdb(monkeypatch, [_tvdb_cand(267735, "Breach", 2010, False, name_score=0.77)], {267735: {1: 8}})

    async def no_cinemeta(*a, **k):
        return None

    tmdb_item = SimpleNamespace(id=76659, name="Breathe", original_name="Breathe", first_air_date=None,
                                original_language="hi", origin_country=["IN"], poster_path=None)

    async def raw_search(title, media_type, year):
        return [tmdb_item]

    async def alt_titles(media_type, tmdb_id):
        return []

    async def details(media_type, item_id):
        return SimpleNamespace(seasons=[SimpleNamespace(season_number=1, episode_count=8)])

    async def episode_details(*a):
        return None

    monkeypatch.setattr(resolvers.cinemeta, "safe_search", no_cinemeta)
    monkeypatch.setattr(tmdb, "raw_search", raw_search)
    monkeypatch.setattr(tmdb, "_tmdb_alternative_titles", alt_titles)
    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tmdb, "episode_details", episode_details)
    monkeypatch.setattr(tmdb, "build_tv_payload", lambda tv, ep, s, e, q, enc: {"title": "Breathe", "tmdb_id": 76659})

    result = run(resolvers.resolve_series("Breathe", 1, 1, "enc", hints={"indian": True, "languages": ["hi"]}))
    assert result["tmdb_id"] == 76659
    assert "match_review" not in result


def test_resolve_movie_hint_picks_indian_same_name_title(monkeypatch):
    items = [
        SimpleNamespace(id=1075794, title="Leo", original_title="Leo", release_date=SimpleNamespace(year=2023),
                        original_language="en", poster_path=None),
        SimpleNamespace(id=949229, title="Leo", original_title="லியோ", release_date=SimpleNamespace(year=2023),
                        original_language="ta", poster_path=None),
    ]

    async def raw_search(title, media_type, year):
        return items

    async def details(media_type, item_id):
        return SimpleNamespace(id=item_id)

    monkeypatch.setattr(tmdb, "raw_search", raw_search)
    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tmdb, "build_movie_payload", lambda movie, q, enc: {"tmdb_id": movie.id, "title": "Leo"})

    tamil = run(resolvers.resolve_movie("Leo", "enc", year=2023, hints=build_hints({"languages": ["ta"]})))
    #----- Audio language alone decided it (an English title can have a Tamil dub): picked, but flagged
    assert tamil["tmdb_id"] == 949229
    assert [r["code"] for r in tamil["match_review"]["reasons"]] == ["hint_decided"]
    plain = run(resolvers.resolve_movie("Leo", "enc", year=2023, hints={}))
    assert plain["tmdb_id"] == 1075794


# ─────────────────────────────────────────────────────────────────────────────
# Episode-only names on a normal channel go to the series path
# ─────────────────────────────────────────────────────────────────────────────
class _Calls(list):
    recorder = None


@pytest.fixture
def recorded(monkeypatch):
    calls = _Calls()

    def recorder(kind, result=True):
        async def fake(*args, **kwargs):
            calls.append({"kind": kind, "args": args, "kwargs": kwargs})
            return {"title": args[0], "media_type": kind} if result else None
        return fake

    async def fake_encode(_data):
        return "encoded"

    monkeypatch.setattr(entry, "resolve_movie", recorder("movie"))
    monkeypatch.setattr(entry, "resolve_series", recorder("series"))
    monkeypatch.setattr(entry, "encode_string", fake_encode)
    monkeypatch.setattr(entry, "ensure_media_ids", lambda *a, **k: None)
    monkeypatch.setattr(entry, "_is_anime_channel", lambda ch: False)
    monkeypatch.setattr(entry, "_resolve_default_id", lambda override_id, filename: override_id)
    calls.recorder = recorder
    return calls


def test_episode_only_name_on_plain_channel_is_a_series(recorded):
    result = run(entry.metadata("Taarak.Mehta.Ka.Ooltah.Chashmah.E4000.Hindi.mkv", 222, 5))
    assert recorded[0]["kind"] == "series"
    assert recorded[0]["args"][:3] == ("Taarak Mehta Ka Ooltah Chashmah", 1, 4000)
    assert recorded[0]["kwargs"]["absolute"] is True
    assert recorded[0]["kwargs"]["hints"]["indian"] is True
    assert result["absolute_episode"] == 4000


def test_episode_only_name_falls_back_to_movie(recorded, monkeypatch):
    monkeypatch.setattr(entry, "resolve_series", recorded.recorder("series", result=False))
    result = run(entry.metadata("Some.Film.E01.1080p.mkv", 222, 5))
    assert [c["kind"] for c in recorded] == ["series", "movie"]
    assert result["media_type"] == "movie"


def test_manual_id_drops_review_info(recorded, monkeypatch):
    async def flagged(*args, **kwargs):
        return {"title": "X", "media_type": "movie", "match_review": {"reasons": [{"code": "tie"}]}}
    monkeypatch.setattr(entry, "resolve_movie", flagged)
    assert "match_review" in run(entry.metadata("X.2020.mkv", 222, 5))
    assert "match_review" not in run(entry.metadata("X.2020.mkv", 222, 5, override_id="tt0000001"))


# ─────────────────────────────────────────────────────────────────────────────
# Part 5: needs-review flag on the doc
# ─────────────────────────────────────────────────────────────────────────────
def _db():
    client = AsyncMongoMockClient()
    d = Database()
    d.dbs = {"tracking": client["track"], "storage_1": client["s1"]}
    d.current_db_index = 1
    return d


def _movie_meta(enc, **extra):
    meta = {"media_type": "movie", "tmdb_id": 7, "imdb_id": "tt0000007", "title": "Leo", "year": 2023,
            "quality": "1080p", "encoded_string": enc}
    meta.update(extra)
    return meta


_REVIEW = {"reasons": [{"code": "tie", "text": "2 titles share the name 'Leo'"}],
           "candidates": [{"source": "tmdb", "title": "Leo", "year": 2023, "lang": "ta", "tmdb_id": 949229}]}


def test_insert_flags_doc_once_and_notifies_once(monkeypatch):
    d = _db()
    notices = []
    monkeypatch.setattr(match_review, "queue_owner_notice", lambda doc, col, review: notices.append(doc["title"]))

    async def go():
        for i in (1, 2):
            enc = await encode_string({"chat_id": 1, "msg_id": i})
            await d.insert_media(_movie_meta(enc, match_review=_REVIEW), channel=1, msg_id=i, size="1 GB", name=f"{i}.mkv")
        doc = await d.dbs["storage_1"]["movie"].find_one({"tmdb_id": 7})
        assert doc["needs_review"]["reasons"][0]["code"] == "tie"
        assert doc["needs_review"]["candidates"][0]["tmdb_id"] == 949229
        assert "match_review" not in doc

        #----- "Match is correct" clears it for good
        assert await match_review.mark_review_ok(d, "movie", 7, 1)
        enc = await encode_string({"chat_id": 1, "msg_id": 3})
        await d.insert_media(_movie_meta(enc, match_review=_REVIEW), channel=1, msg_id=3, size="1 GB", name="3.mkv")
        doc = await d.dbs["storage_1"]["movie"].find_one({"tmdb_id": 7})
        assert doc["review_ok"] is True and "needs_review" not in doc

    run(go())
    assert notices == ["Leo"]


def test_notice_is_batched_and_deduplicated(monkeypatch):
    sent = []

    async def fake_flush():
        sent.append(list(match_review._pending))
        match_review._pending.clear()

    monkeypatch.setattr(match_review, "_flush_notices", fake_flush)
    monkeypatch.setattr(match_review, "_notified", {})

    async def go():
        for _ in range(3):
            match_review.queue_owner_notice({"title": "Show", "tmdb_id": 5}, "tv", _REVIEW)
        await asyncio.sleep(0)

    run(go())
    assert len(sent) == 1 and len(sent[0]) == 1 and "Show" in sent[0][0]


def test_flagged_title_gets_no_language_or_ott_tags():
    details = {"original_language": "en", "genres": []}
    watch = {"results": {"IN": {"flatrate": [{"provider_name": "Netflix"}]}}}
    plain = auto_catalog.classify_media_from_tmdb({"media_type": "movie"}, details, watch, set())
    assert "Hollywood" in plain["auto_tags"]
    flagged = auto_catalog.classify_media_from_tmdb(
        {"media_type": "movie", "needs_review": _REVIEW}, details, watch, set())
    assert "Hollywood" not in flagged["auto_tags"] and "Netflix" not in flagged["auto_tags"]
    confirmed = auto_catalog.classify_media_from_tmdb(
        {"media_type": "movie", "needs_review": _REVIEW, "review_ok": True}, details, watch, set())
    assert "Hollywood" in confirmed["auto_tags"]


def test_suspect_tmdb_id_from_imdb_number():
    assert auto_catalog._suspect_tmdb_id({"tmdb_id": 103644, "imdb_id": "tt0103644"})
    assert auto_catalog._suspect_tmdb_id({"tmdb_id": -5, "imdb_id": "tt1"})
    assert not auto_catalog._suspect_tmdb_id({"tmdb_id": 872906, "imdb_id": "tt15354916"})


def test_cinemeta_payload_language_is_unknown():
    from Backend.helper.metadata.providers import cinemeta
    payload = cinemeta.build_movie_payload({"title": "Angaar"}, "tt0103644", "Angaar", "HD", "enc")
    assert payload["original_language"] is None


def test_enrich_from_imdb_fills_language_and_real_id(monkeypatch):
    async def find(imdb_id, media_type):
        return SimpleNamespace(id=55, original_language="hi", origin_country=None,
                               release_date=SimpleNamespace(year=1992), title="Angaar")
    monkeypatch.setattr(tmdb, "find_by_imdb", find)
    payload = run(tmdb.enrich_from_imdb({"imdb_id": "tt0103644", "tmdb_id": "103644", "year": 0}, "movie"))
    assert (payload["original_language"], payload["year"], payload["tmdb_id"]) == ("hi", 1992, 55)


# ─────────────────────────────────────────────────────────────────────────────
# Part 6: library scan (DB-only signals) and language fix
# ─────────────────────────────────────────────────────────────────────────────
def _episode(n, title, name="Show.S01E01.mkv"):
    return {"episode_number": n, "title": title, "telegram": [{"name": name, "id": f"x{n}"}]}


def test_scan_flags_placeholder_episode_titles():
    doc = {"title": "The Family Man", "release_year": 1990, "original_language": "en",
           "seasons": [{"season_number": 2, "episodes": [_episode(1, "S02E01"), _episode(2, "S02E02")]}]}
    review = run(match_review.scan_doc(doc, "tv"))
    assert review["reasons"][0]["code"] == "episode_missing"
    doc["seasons"][0]["episodes"] = [_episode(1, "Pilot"), _episode(2, "S02E02"), _episode(3, "Ep 3")]
    assert run(match_review.scan_doc(doc, "tv")) is None


def test_scan_flags_indian_files_on_foreign_title_only_with_indian_twin(monkeypatch):
    doc = {"title": "The Night Manager", "tmdb_id": 61859, "release_year": 2016, "original_language": "en",
           "seasons": [{"season_number": 1, "episodes": [
               _episode(i, f"Episode {i}", f"The.Night.Manager.S01E0{i}.Hindi.1080p.mkv") for i in (1, 2)]}]}
    twin = {"source": "tmdb", "id": 218953, "title": "The Night Manager", "year": 2023, "lang": "hi",
            "tmdb_id": 218953, "imdb_id": None, "poster": ""}

    async def has_twin(title, media_type, d):
        return twin

    async def no_twin(title, media_type, d):
        return None

    monkeypatch.setattr(match_review, "indian_twin", has_twin)
    review = run(match_review.scan_doc(doc, "tv"))
    assert review["reasons"][0]["code"] == "hint_mismatch"
    assert review["candidates"][0]["tmdb_id"] == 218953
    #----- A plain Hindi dub (no same-name Indian title) is not flagged
    monkeypatch.setattr(match_review, "indian_twin", no_twin)
    assert run(match_review.scan_doc(doc, "tv")) is None


def test_scan_flags_year_and_name_mismatch():
    doc = {"title": "Animal Farm", "release_year": 1954, "original_language": "en",
           "telegram": [{"name": "Animal.2023.Hindi.1080p.mkv", "id": "a"}]}
    review = run(match_review.scan_doc(doc, "movie"))
    assert review["reasons"][0]["code"] == "year_mismatch"
    doc["title"] = "Animal"
    assert run(match_review.scan_doc(doc, "movie")) is None


def test_wrong_match_scan_is_rerunnable_and_skips_manual(monkeypatch):
    d = _db()

    async def go():
        col = d.dbs["storage_1"]["movie"]
        base = {"release_year": 1954, "original_language": "en", "telegram": [{"name": "Animal.2023.Hindi.1080p.mkv"}]}
        await col.insert_one({"tmdb_id": 1, "imdb_id": "tt1", "title": "Animal Farm", **base})
        await col.insert_one({"tmdb_id": 2, "imdb_id": "tt2", "title": "Animal Farm", "manual_match_at": 1, **base})
        await col.insert_one({"tmdb_id": 3, "imdb_id": "tt3", "title": "Animal Farm", "review_ok": True, **base})
        job = match_review.WrongMatchScan()
        job.bind_db(d)
        await job.start()
        await job._task
        assert job.state["changed"] == 1 and job.state["status"] == "completed"
        await job.start()
        await job._task
        assert job.state["changed"] == 0
        flagged = [doc["tmdb_id"] async for doc in col.find({"needs_review": {"$exists": True}})]
        assert flagged == [1]
        doc = await col.find_one({"tmdb_id": 1})
        assert (doc["tmdb_id"], doc["imdb_id"]) == (1, "tt1")

    run(go())


def test_language_fix_updates_only_language_fields(monkeypatch):
    d = _db()
    synced = []

    async def find(imdb_id, media_type):
        return SimpleNamespace(id=999, original_language="hi", origin_country=None,
                               release_date=SimpleNamespace(year=1992), title="Angaar")

    async def sync(db, tmdb_id, media_type):
        synced.append(tmdb_id)

    monkeypatch.setattr(tmdb, "find_by_imdb", find)
    monkeypatch.setattr(auto_catalog, "sync_single_media", sync)

    async def go():
        col = d.dbs["storage_1"]["movie"]
        await col.insert_one({"tmdb_id": 103644, "imdb_id": "tt0103644", "title": "Angaar", "release_year": 0,
                              "original_language": "en", "telegram": [{"name": "Angaar.Hindi.mkv"}]})
        await col.insert_one({"tmdb_id": 5, "imdb_id": "tt5", "title": "Heat", "release_year": 1995,
                              "original_language": "en", "telegram": [{"name": "Heat.1995.1080p.mkv"}]})
        job = match_review.LanguageFixJob()
        job.bind_db(d)
        await job.start()
        await job._task
        doc = await col.find_one({"tmdb_id": 103644})
        assert (doc["original_language"], doc["release_year"], doc["imdb_id"]) == ("hi", 1992, "tt0103644")
        assert (await col.find_one({"tmdb_id": 5}))["original_language"] == "en"
        assert job.state["changed"] == 1

    run(go())
    assert synced == [103644]


# ─────────────────────────────────────────────────────────────────────────────
# Admin UI: badge/filter and the edit-page warning box (escaped)
# ─────────────────────────────────────────────────────────────────────────────
def test_list_api_review_filter(monkeypatch):
    from Backend.fastapi.routes import api_routes
    seen = {}

    async def sort_movies(sort, page, size, extra_filter=None, projection=None):
        seen["filter"] = extra_filter
        return {"movies": []}

    monkeypatch.setattr(api_routes.db, "sort_movies", sort_movies)
    run(api_routes.list_media_api("movie", 1, 24, "", False, True))
    assert seen["filter"] == {"needs_review": {"$exists": True, "$ne": None}}
    run(api_routes.list_media_api("movie", 1, 24, "", True, False))
    assert seen["filter"] == {"tmdb_id": {"$lt": 0}}


def test_edit_page_review_box_escapes_values(monkeypatch):
    from starlette.middleware.sessions import SessionMiddleware

    doc = {"tmdb_id": 7, "imdb_id": "tt7", "title": "Leo", "db_index": 1, "telegram": [],
           "needs_review": {"reasons": [{"code": "tie", "text": "<script>alert(1)</script>"}],
                            "candidates": [{"source": "tmdb", "title": "<b>Leo</b>", "year": 2023, "lang": "ta",
                                            "tmdb_id": 949229, "poster": ""},
                                           {"source": "tmdb", "title": "Leo", "year": 2023, "lang": "en",
                                            "tmdb_id": 7, "poster": ""}]}}

    async def get_document(media_type, tmdb_id, db_index):
        return doc

    async def tokens():
        return []

    monkeypatch.setattr(template_routes.db, "get_document", get_document)
    monkeypatch.setattr(template_routes.db, "get_all_api_tokens", tokens)
    monkeypatch.setattr(template_routes, "get_current_user", lambda request: "admin")
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret")

    @app.get("/media/edit")
    async def page(request: Request):
        return await template_routes.edit_media_page(request, 7, 1, "movie", True)

    with TestClient(app) as client:
        html = client.get("/media/edit").text
    assert "Needs review" in html and "Match is correct" in html
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert "<b>Leo</b>" not in html
    assert 'data-selected-id="949229"' in html and "Current match" in html


def test_match_is_correct_route_clears_flag_and_retags(monkeypatch):
    from Backend.fastapi.routes import api_routes
    d = _db()
    synced = []
    monkeypatch.setattr(api_routes, "db", d)
    monkeypatch.setattr(api_routes, "start_single_media_catalog_sync",
                        lambda db, tmdb_id, media_type: synced.append((tmdb_id, media_type)))

    async def go():
        col = d.dbs["storage_1"]["tv"]
        await col.insert_one({"tmdb_id": 9, "title": "Show", "needs_review": _REVIEW})
        result = await api_routes.clear_media_review_api(9, 1, "tv")
        assert result["status"] == "success"
        doc = await col.find_one({"tmdb_id": 9})
        assert doc["review_ok"] is True and "needs_review" not in doc
        with pytest.raises(api_routes.HTTPException):
            await api_routes.clear_media_review_api(404, 1, "tv")

    run(go())
    assert synced == [(9, "tv")]


def test_exact_year_beats_neighbour_year():
    #----- Turkish "The Protector" (2018) vs a 2019 namesake, file says 2018
    cands = [_cand(1, "The Protector", 2019, False), _cand(2, "The Protector", 2018, False)]
    ordered, info = order_candidates(cands, year=2018, hints={})
    assert ordered[0]["id"] == 2 and info["tie"] == []
    #----- No exact-year title: the neighbour year still counts
    ordered, _ = order_candidates([_cand(1, "Raakh", 2026, True), _cand(2, "Raakh", 2010, False)], year=2025)
    assert ordered[0]["id"] == 1


def test_audio_only_hint_decision_is_flagged_but_platform_hint_is_not():
    cands = [_cand(1, "Your Honor", 2020, False), _cand(2, "Your Honor (IN)", 2020, True)]
    audio_only = build_hints({"languages": ["hi"], "platforms": ["AMZN"]})
    ordered, info = order_candidates(cands, year=2020, hints=audio_only)
    assert ordered[0]["id"] == 2
    codes = [r["code"] for r in review_reasons("Your Honor", ordered[0], info, audio_only, year=2020)]
    assert "hint_decided" in codes
    platform = build_hints({"languages": ["hi"], "platforms": ["ZEE5"]})
    ordered, info = order_candidates(cands, year=2020, hints=platform)
    codes = [r["code"] for r in review_reasons("Your Honor", ordered[0], info, platform, year=2020)]
    assert ordered[0]["id"] == 2 and "hint_decided" not in codes


def test_year_mismatch_flags_series_only():
    vip = {"title": "VIP (TH)", "year": 2023, "name_score": 1.0, "indian": None}
    codes = [r["code"] for r in review_reasons("VIP", vip, {}, {}, year=2019, season=1, episode=16)]
    assert "year_mismatch" in codes
    #----- Later season dated by its own year is normal ("The Boys (2024) S04")
    boys = {"title": "The Boys", "year": 2019, "name_score": 1.0, "indian": None}
    assert review_reasons("The Boys", boys, {}, {}, year=2024, season=4, episode=1) == []
    #----- Movies are never flagged for the year
    movie = {"title": "International Khiladi", "year": 1999, "name_score": 1.0, "indian": None}
    assert review_reasons("International Khiladi", movie, {}, {}, year=1997) == []


def test_tmdb_connection_reset_is_retried(monkeypatch):
    import aiohttp
    from Backend.helper.metadata.providers import tmdb as tmdb_mod

    async def no_sleep(_):
        return None

    monkeypatch.setattr(tmdb_mod.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(tmdb_mod, "_last_failure_at", 0.0)
    calls = []

    async def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise aiohttp.ClientConnectionError("Connection reset by peer")
        return "ok"

    assert run(tmdb_mod._tmdb_call(flaky)) == "ok" and len(calls) == 3
    assert not tmdb_mod.recently_failed()

    async def down():
        raise aiohttp.ClientConnectionError("down")

    with pytest.raises(aiohttp.ClientConnectionError):
        run(tmdb_mod._tmdb_call(down))
    assert tmdb_mod.recently_failed()

    #----- A 404-style HTTP error is not retried
    calls.clear()

    async def not_found():
        calls.append(1)
        raise ValueError("404")

    with pytest.raises(ValueError):
        run(tmdb_mod._tmdb_call(not_found))
    assert len(calls) == 1


def test_cinemeta_fallback_during_tmdb_outage_is_flagged(monkeypatch):
    from Backend.helper.metadata.providers import tmdb as tmdb_mod
    monkeypatch.setattr(tmdb_mod, "recently_failed", lambda: True)
    entry_ = {"chosen": {"source": "cinemeta", "title": "Leo", "name_score": 1.0, "indian": None}}
    out = resolvers._attach_review({"title": "Leo"}, "Leo", entry_, {}, 2023)
    assert [r["code"] for r in out["match_review"]["reasons"]] == ["tmdb_unavailable"]
    monkeypatch.setattr(tmdb_mod, "recently_failed", lambda: False)
    assert "match_review" not in resolvers._attach_review({"title": "Leo"}, "Leo", entry_, {}, 2023)
