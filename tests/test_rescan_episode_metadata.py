import asyncio
import copy
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("DATABASE", "mongodb://localhost:27017/track,mongodb://localhost:27017/store")
os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "test")
os.environ.setdefault("BOT_TOKEN", "1:test")
os.environ.setdefault("OWNER_ID", "1000")

import pytest

from Backend.helper import database as database_module
from Backend.helper.database import Database
from Backend.helper.metadata import episode_refresh
from Backend.helper.metadata.episode_refresh import refresh_episode_metadata


def run(coro):
    return asyncio.run(coro)


def _file(file_id):
    return {"quality": "720p", "id": file_id, "name": f"{file_id}.mkv", "size": "300 MB"}


def _episode(number, title, absolute=None):
    return {
        "episode_number": number,
        "title": title,
        "overview": f"old overview {title}",
        "released": "2001-01-01",
        "episode_backdrop": f"https://old.example/{title}.jpg",
        "absolute_episode": absolute,
        "telegram": [_file(f"f{number}")],
    }


def _old_show_doc():
    return {
        "_id": "src",
        "tmdb_id": 111,
        "imdb_id": "tt0000111",
        "title": "Goldie Ahuja Matric Pass",
        "backdrop": "https://new.example/backdrop.jpg",
        "poster": "https://new.example/poster.jpg",
        "seasons": [
            {"season_number": 1, "episodes": [
                _episode(1, "Question Paper", absolute=1),
                _episode(2, "Exam Hall", absolute=2),
                _episode(3, "Results", absolute=3),
            ]},
            {"season_number": 2, "episodes": [
                _episode(1, "Old S2E1"),
                _episode(2, "Old S2E2"),
            ]},
        ],
    }


CINEMETA_MAP = {
    (1, 1): {"title": "Pokemon - I Choose You!", "image": "https://cm/1x1.jpg",
             "plot": "Ash gets Pikachu.", "released": "1998-09-08T00:00:00.000Z"},
    (1, 2): {"title": "Pokemon Emergency!", "image": "https://cm/1x2.jpg",
             "plot": "", "released": "1998-09-15T00:00:00.000Z"},
    (1, 3): {"title": "Ash Catches a Pokemon", "image": "https://cm/1x3.jpg",
             "plot": "Caterpie.", "released": "1998-09-22T00:00:00.000Z"},
}

TMDB_SEASONS = {
    1: {
        2: {"title": "TMDB S1E2", "image": "https://tmdb/1x2.jpg",
            "plot": "TMDB plot S1E2", "released": "1998-09-15T05:00:00.000Z"},
    },
    2: {
        1: {"title": "TMDB S2E1", "image": "https://tmdb/2x1.jpg",
            "plot": "TMDB plot S2E1", "released": "1999-01-01T05:00:00.000Z"},
    },
}


class Recorder:
    def __init__(self, cinemeta_map=None, tmdb_seasons=None, cinemeta_error=None):
        self.cinemeta_map = cinemeta_map or {}
        self.tmdb_seasons = tmdb_seasons or {}
        self.cinemeta_error = cinemeta_error
        self.cinemeta_calls = []
        self.tmdb_calls = []

    async def cinemeta(self, imdb_id):
        self.cinemeta_calls.append(imdb_id)
        if self.cinemeta_error:
            raise self.cinemeta_error
        return self.cinemeta_map

    async def tmdb(self, tv_id, season):
        self.tmdb_calls.append((tv_id, season))
        return self.tmdb_seasons.get(season, {})


def _refresh(doc, rec, imdb_id="tt0168366", tmdb_id=60572, tmdb_enabled=True, timeout=5.0):
    return run(refresh_episode_metadata(
        doc, imdb_id, tmdb_id,
        cinemeta_fetch=rec.cinemeta,
        tmdb_season_fetch=rec.tmdb,
        tmdb_enabled=tmdb_enabled,
        timeout=timeout,
    ))


def _ep(seasons, s, e):
    season = next(x for x in seasons if x["season_number"] == s)
    return next(x for x in season["episodes"] if x["episode_number"] == e)


def test_cinemeta_fields_replace_old_episode_metadata():
    rec = Recorder(cinemeta_map=CINEMETA_MAP)
    seasons = _refresh(_old_show_doc(), rec, tmdb_enabled=False)
    ep = _ep(seasons, 1, 1)
    assert ep["title"] == "Pokemon - I Choose You!"
    assert ep["overview"] == "Ash gets Pikachu."
    assert ep["released"] == "1998-09-08T00:00:00.000Z"
    assert ep["episode_backdrop"] == "https://cm/1x1.jpg"
    assert rec.cinemeta_calls == ["tt0168366"]


def test_single_cinemeta_call_for_many_episodes():
    doc = _old_show_doc()
    doc["seasons"] = [{"season_number": 1, "episodes": [_episode(n, f"Old {n}") for n in range(1, 301)]}]
    full_map = {(1, n): {"title": f"New {n}", "image": "", "plot": "p", "released": "r"} for n in range(1, 301)}
    rec = Recorder(cinemeta_map=full_map)
    seasons = _refresh(doc, rec)
    assert len(rec.cinemeta_calls) == 1
    assert rec.tmdb_calls == []
    assert [e["title"] for e in seasons[0]["episodes"]] == [f"New {n}" for n in range(1, 301)]


def test_tmdb_used_only_for_missing_episodes_one_call_per_season():
    rec = Recorder(cinemeta_map=CINEMETA_MAP, tmdb_seasons=TMDB_SEASONS)
    seasons = _refresh(_old_show_doc(), rec)
    assert sorted(rec.tmdb_calls) == [(60572, 2)]
    ep = _ep(seasons, 2, 1)
    assert ep["title"] == "TMDB S2E1"
    assert ep["overview"] == "TMDB plot S2E1"
    assert ep["episode_backdrop"] == "https://tmdb/2x1.jpg"
    assert ep["released"] == "1999-01-01T05:00:00.000Z"
    assert _ep(seasons, 1, 2)["overview"] == ""


def test_tmdb_fills_only_missing_fields_when_season_fetched():
    cm = dict(CINEMETA_MAP)
    cm.pop((1, 3))
    rec = Recorder(cinemeta_map=cm, tmdb_seasons=TMDB_SEASONS)
    seasons = _refresh(_old_show_doc(), rec)
    assert sorted(rec.tmdb_calls) == [(60572, 1), (60572, 2)]
    ep = _ep(seasons, 1, 2)
    assert ep["title"] == "Pokemon Emergency!"
    assert ep["overview"] == "TMDB plot S1E2"
    assert ep["episode_backdrop"] == "https://cm/1x2.jpg"


def test_tmdb_skipped_without_key_or_id():
    rec = Recorder(cinemeta_map={}, tmdb_seasons=TMDB_SEASONS)
    _refresh(_old_show_doc(), rec, tmdb_enabled=False)
    assert rec.tmdb_calls == []
    rec = Recorder(cinemeta_map={}, tmdb_seasons=TMDB_SEASONS)
    _refresh(_old_show_doc(), rec, tmdb_id=None)
    assert rec.tmdb_calls == []


def test_tmdb_only_when_no_imdb_id():
    rec = Recorder(cinemeta_map=CINEMETA_MAP, tmdb_seasons=TMDB_SEASONS)
    seasons = _refresh(_old_show_doc(), rec, imdb_id=None)
    assert rec.cinemeta_calls == []
    assert sorted(rec.tmdb_calls) == [(60572, 1), (60572, 2)]
    assert _ep(seasons, 2, 1)["title"] == "TMDB S2E1"


def test_neither_source_uses_generic_fallback_not_old_data():
    rec = Recorder()
    seasons = _refresh(_old_show_doc(), rec)
    ep = _ep(seasons, 1, 1)
    assert ep["title"] == "S01E01"
    assert ep["overview"] == ""
    assert ep["released"] == ""
    assert ep["episode_backdrop"] == "https://new.example/backdrop.jpg"
    for season in seasons:
        for episode in season["episodes"]:
            assert "old" not in episode["episode_backdrop"]
            assert not episode["overview"].startswith("old overview")


def test_fallback_backdrop_uses_poster_when_no_backdrop():
    doc = _old_show_doc()
    doc["backdrop"] = ""
    seasons = _refresh(doc, Recorder())
    assert _ep(seasons, 1, 1)["episode_backdrop"] == "https://new.example/poster.jpg"


def test_provider_error_falls_back():
    rec = Recorder(cinemeta_error=RuntimeError("boom"))
    seasons = _refresh(_old_show_doc(), rec, tmdb_enabled=False)
    assert _ep(seasons, 1, 1)["title"] == "S01E01"


def test_timeout_falls_back_for_unresolved():
    async def slow_cinemeta(imdb_id):
        await asyncio.sleep(5)
        return CINEMETA_MAP

    async def tmdb(tv_id, season):
        return {}

    seasons = run(refresh_episode_metadata(
        _old_show_doc(), "tt0168366", 60572,
        cinemeta_fetch=slow_cinemeta, tmdb_season_fetch=tmdb,
        tmdb_enabled=True, timeout=0.05,
    ))
    ep = _ep(seasons, 1, 1)
    assert ep["title"] == "S01E01"
    assert ep["overview"] == ""


def test_files_and_numbers_untouched():
    doc = _old_show_doc()
    original = copy.deepcopy(doc)
    seasons = _refresh(doc, Recorder(cinemeta_map=CINEMETA_MAP))
    assert doc == original
    for old_season, new_season in zip(original["seasons"], seasons):
        assert new_season["season_number"] == old_season["season_number"]
        for old_ep, new_ep in zip(old_season["episodes"], new_season["episodes"]):
            assert new_ep["telegram"] == old_ep["telegram"]
            assert new_ep["episode_number"] == old_ep["episode_number"]
            assert new_ep["absolute_episode"] == old_ep["absolute_episode"]


def test_combined_episode_keeps_structural_title():
    doc = _old_show_doc()
    doc["seasons"].append({"season_number": 0, "episodes": [_episode(1001, "Old Combined")]})
    seasons = _refresh(doc, Recorder(cinemeta_map=CINEMETA_MAP), tmdb_enabled=False)
    ep = _ep(seasons, 0, 1001)
    assert ep["title"] == "Season 1 Combined"
    assert ep["overview"] == ""
    assert ep["episode_backdrop"] == "https://new.example/backdrop.jpg"


class FakeCollection:
    def __init__(self, docs):
        self.docs = {d["_id"]: d for d in docs}
        self.replace_calls = 0
        self.deleted = []

    @staticmethod
    def _match(doc, query):
        if "$and" in query:
            return all(FakeCollection._match(doc, q) for q in query["$and"])
        if "$or" in query:
            return any(FakeCollection._match(doc, q) for q in query["$or"])
        for key, value in query.items():
            if isinstance(value, dict) and "$ne" in value:
                if doc.get(key) == value["$ne"]:
                    return False
            elif doc.get(key) != value:
                return False
        return True

    async def find_one(self, query):
        for doc in self.docs.values():
            if self._match(doc, query):
                return copy.deepcopy(doc)
        return None

    async def replace_one(self, query, doc):
        self.replace_calls += 1
        self.docs[query["_id"]] = copy.deepcopy(doc)

    async def delete_one(self, query):
        self.deleted.append(query["_id"])
        self.docs.pop(query["_id"], None)


@pytest.fixture(autouse=True)
def _no_webdav(monkeypatch):
    monkeypatch.setattr(database_module, "invalidate_webdav_cache", lambda: None)


def _db_with(docs, collection_name="tv"):
    db = Database()
    collection = FakeCollection(docs)
    db.dbs = {"storage_1": {collection_name: collection}}
    return db, collection


def _tv_doc(**overrides):
    doc = _old_show_doc()
    doc.update({
        "media_type": "tv", "release_year": 2015, "rating": 7.5,
        "description": "old desc", "logo": "https://old/logo.png",
        "genres": ["Drama"], "cast": ["Old Actor"], "runtime": "45 min",
        "title_english": "Goldie Ahuja Matric Pass", "original_title": "Old Original",
    })
    doc.update(overrides)
    return doc


NEW_TV_METADATA = {
    "tmdb_id": 60572, "imdb_id": "tt0168366", "title": "Pokemon",
    "release_year": 1997, "rating": 0, "description": "Gotta catch em all",
    "poster": "https://new/poster.jpg", "backdrop": "https://new/backdrop.jpg",
    "logo": "", "genres": ["Animation"], "cast": [], "runtime": "", "media_type": "tv",
}


def test_pick_identity_change_new_empty_values_win():
    db, col = _db_with([_tv_doc()])
    updated = run(db.replace_media_metadata("tv", 111, 1, dict(NEW_TV_METADATA)))
    assert updated["tmdb_id"] == 60572
    assert updated["imdb_id"] == "tt0168366"
    assert updated["logo"] == ""
    assert updated["cast"] == []
    assert updated["runtime"] == ""
    assert updated["rating"] == 0
    assert updated["title_english"] == "Pokemon"
    assert updated["original_title"] == ""


def test_pick_identity_change_missing_imdb_clears_old_imdb():
    meta = dict(NEW_TV_METADATA)
    meta.pop("imdb_id")
    db, col = _db_with([_tv_doc()])
    updated = run(db.replace_media_metadata("tv", 111, 1, meta))
    assert updated["imdb_id"] is None


def test_pick_same_identity_keeps_old_values():
    meta = dict(NEW_TV_METADATA, tmdb_id=111, imdb_id="tt0000111")
    db, col = _db_with([_tv_doc()])
    updated = run(db.replace_media_metadata("tv", 111, 1, meta))
    assert updated["logo"] == "https://old/logo.png"
    assert updated["cast"] == ["Old Actor"]
    assert updated["runtime"] == "45 min"
    assert updated["rating"] == 7.5
    assert updated["original_title"] == "Old Original"
    assert updated["title"] == "Pokemon"


def test_pick_identity_change_movie():
    movie = {"_id": "m1", "tmdb_id": 5, "imdb_id": "tt5", "title": "Wrong", "logo": "https://old/logo.png",
             "runtime": "2h", "telegram": [_file("m")]}
    meta = {"tmdb_id": 6, "imdb_id": "tt6", "title": "Right", "logo": "", "runtime": ""}
    db, col = _db_with([movie], collection_name="movie")
    updated = run(db.replace_media_metadata("movie", 5, 1, meta))
    assert updated["logo"] == ""
    assert updated["runtime"] == ""
    assert updated["telegram"] == [_file("m")]


def test_replace_refreshes_episodes_with_single_write():
    rec = Recorder(cinemeta_map=CINEMETA_MAP)

    async def refresher(doc):
        return await refresh_episode_metadata(
            doc, doc.get("imdb_id"), 60572,
            cinemeta_fetch=rec.cinemeta, tmdb_season_fetch=rec.tmdb, tmdb_enabled=False,
        )

    db, col = _db_with([_tv_doc()])
    updated = run(db.replace_media_metadata("tv", 111, 1, dict(NEW_TV_METADATA), episode_refresher=refresher))
    assert col.replace_calls == 1
    assert rec.cinemeta_calls == ["tt0168366"]
    ep = _ep(updated["seasons"], 1, 1)
    assert ep["title"] == "Pokemon - I Choose You!"
    assert ep["telegram"] == [_file("f1")]
    assert _ep(updated["seasons"], 2, 1)["title"] == "S02E01"


def test_merge_path_refreshes_episodes_from_both_docs():
    target = {
        "_id": "dst", "tmdb_id": 60572, "imdb_id": "tt0168366", "title": "Pokemon",
        "media_type": "tv", "backdrop": "https://new/backdrop.jpg",
        "seasons": [{"season_number": 1, "episodes": [
            dict(_episode(1, "Stale Title"), telegram=[_file("dst1")]),
        ]}],
    }
    rec = Recorder(cinemeta_map=CINEMETA_MAP)

    async def refresher(doc):
        return await refresh_episode_metadata(
            doc, doc.get("imdb_id"), 60572,
            cinemeta_fetch=rec.cinemeta, tmdb_season_fetch=rec.tmdb, tmdb_enabled=False,
        )

    db, col = _db_with([_tv_doc(), target])
    updated = run(db.replace_media_metadata("tv", 111, 1, dict(NEW_TV_METADATA), episode_refresher=refresher))
    assert col.deleted == ["src"]
    assert col.replace_calls == 1
    assert len(rec.cinemeta_calls) == 1
    ep1 = _ep(updated["seasons"], 1, 1)
    assert ep1["title"] == "Pokemon - I Choose You!"
    assert {f["id"] for f in ep1["telegram"]} == {"dst1", "f1"}
    ep2 = _ep(updated["seasons"], 1, 2)
    assert ep2["title"] == "Pokemon Emergency!"
    assert ep2["telegram"] == [_file("f2")]
    assert _ep(updated["seasons"], 2, 2)["title"] == "S02E02"


def test_default_providers_are_wired():
    assert episode_refresh.cinemeta.cached_series_episodes
    assert episode_refresh.tmdb.cached_season_episodes
