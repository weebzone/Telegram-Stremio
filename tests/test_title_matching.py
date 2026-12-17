import asyncio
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

from Backend.helper.metadata import entry
from Backend.helper.metadata.parse import (
    clean_anime_search_title,
    extract_absolute_episode,
    parse_media_name,
    quality_from_dimensions,
)

ANIME_CHANNEL = 111
PLAIN_CHANNEL = 222

MOVIES = [
    ("The Amazing Spider-Man 2 (2014) 1080p.mkv", "The Amazing Spider-Man 2"),
    ("Toy Story 3 (2010) 1080p.mkv", "Toy Story 3"),
    ("Iron Man 3 (2013) 720p.mkv", "Iron Man 3"),
    ("Shrek 2 (2004) 1080p.mkv", "Shrek 2"),
    ("Blade Runner 2049 (2017) 2160p.mkv", "Blade Runner 2049"),
    ("Apollo 13 (1995) 1080p.mkv", "Apollo 13"),
    ("District 9 (2009) 720p.mkv", "District 9"),
    ("Oceans 13 (2007) 1080p.mkv", "Oceans 13"),
    ("300 (2006) 1080p.mkv", "300"),
    ("1917 (2019) 1080p.mkv", "1917"),
]

ANIME_EPISODES = [
    ("One Piece 1072 1080p.mkv", "One Piece", 1072),
    ("One Piece - 1072 720p.mkv", "One Piece", 1072),
    ("[Judas] One Piece - 1172 1080p.mkv", "One Piece", 1172),
    ("Naruto Shippuden - 016 480p BD x264 Multi Audio ESub.mkv", "Naruto Shippuden", 16),
    ("Naruto 500 1080p.mkv", "Naruto", 500),
    ("Bleach 366 720p.mkv", "Bleach", 366),
    ("Dragon Ball Z 150 1080p.mkv", "Dragon Ball Z", 150),
    ("Demon Slayer - 26 1080p.mkv", "Demon Slayer", 26),
]

ANIME_MOVIES = [
    ("Your Name (2016) 1080p.mkv", "Your Name"),
    ("Spirited Away 2001 1080p.mkv", "Spirited Away"),
    ("Suzume (2022) 1080p.mkv", "Suzume"),
]


@pytest.fixture
def calls(monkeypatch):
    recorded = []

    def recorder(kind):
        async def fake(*args, **kwargs):
            if kind in ("movie", "anime_movie"):
                rec = {"kind": kind, "title": args[0], "year": kwargs.get("year"), "quality": kwargs.get("quality")}
            else:
                rec = {
                    "kind": kind,
                    "title": args[0],
                    "season": args[1],
                    "episode": args[2],
                    "absolute": kwargs.get("absolute", False),
                    "quality": kwargs.get("quality"),
                }
            recorded.append(rec)
            return {"title": args[0], "quality": kwargs.get("quality"), "media_type": kind}
        return fake

    async def fake_encode(_data):
        return "encoded"

    monkeypatch.setattr(entry, "resolve_movie", recorder("movie"))
    monkeypatch.setattr(entry, "resolve_series", recorder("series"))
    monkeypatch.setattr(entry, "resolve_anime_tv", recorder("anime_tv"))
    monkeypatch.setattr(entry, "resolve_anime_movie", recorder("anime_movie"))
    monkeypatch.setattr(entry, "encode_string", fake_encode)
    monkeypatch.setattr(entry, "ensure_media_ids", lambda *a, **k: None)
    monkeypatch.setattr(entry, "_is_anime_channel", lambda ch: int(ch) == ANIME_CHANNEL)
    monkeypatch.setattr(entry, "_resolve_default_id", lambda override_id, filename: override_id)
    return recorded


def run_metadata(filename, channel, **kwargs):
    return asyncio.run(entry.metadata(filename, channel, 5, **kwargs))


@pytest.mark.parametrize("filename,title", MOVIES)
def test_parse_keeps_trailing_numbers_in_movie_titles(filename, title):
    assert parse_media_name(filename)["title"] == title


@pytest.mark.parametrize("filename,title", MOVIES)
def test_movie_on_plain_channel_searches_full_title(calls, filename, title):
    result = run_metadata(filename, PLAIN_CHANNEL)
    assert result is not None
    assert [c["kind"] for c in calls] == ["movie"]
    assert calls[0]["title"] == title


@pytest.mark.parametrize("filename,title", MOVIES)
def test_clean_title_without_episode_keeps_numbers(filename, title):
    assert clean_anime_search_title(title, None) == title


def test_explicit_tv_on_plain_channel_unchanged(calls):
    result = run_metadata("Breaking Bad S01E02 1080p.mkv", PLAIN_CHANNEL)
    assert result is not None
    assert len(calls) == 1
    call = calls[0]
    assert call["kind"] == "series"
    assert call["title"] == "Breaking Bad"
    assert (call["season"], call["episode"]) == (1, 2)


@pytest.mark.parametrize("filename,title,episode", ANIME_EPISODES)
def test_extract_absolute_episode_for_anime(filename, title, episode):
    assert extract_absolute_episode(filename, parse_media_name(filename)) == episode


@pytest.mark.parametrize("filename,title,episode", ANIME_EPISODES)
def test_anime_absolute_episode_on_anime_channel(calls, filename, title, episode):
    result = run_metadata(filename, ANIME_CHANNEL)
    assert result is not None
    assert result.get("is_anime") is True
    call = calls[0]
    assert call["kind"] == "anime_tv"
    assert call["title"] == title
    assert call["episode"] == episode
    assert call["absolute"] is True
    assert call["season"] is None


@pytest.mark.parametrize("filename,title", ANIME_MOVIES)
def test_anime_movie_with_year_stays_movie(calls, filename, title):
    result = run_metadata(filename, ANIME_CHANNEL)
    assert result is not None
    assert calls[0]["kind"] == "anime_movie"
    assert calls[0]["title"] == title


@pytest.mark.parametrize(
    "raw,episode,expected",
    [
        ("One Piece 1072", 1072, "One Piece"),
        ("One Piece - 1072", 1072, "One Piece"),
        ("One Piece E1072", 1072, "One Piece"),
        ("One Piece - E1072", 1072, "One Piece"),
        ("One Piece Episode 1072", 1072, "One Piece"),
        ("One Piece Ep 1072", 1072, "One Piece"),
        ("[Judas] One Piece - 1172", 1172, "One Piece"),
        ("Naruto Shippuden - 016", 16, "Naruto Shippuden"),
        ("Dragon Ball Z 150", 150, "Dragon Ball Z"),
        ("Demon Slayer - 26", 26, "Demon Slayer"),
        ("Fate 12", 12, "Fate"),
    ],
)
def test_clean_anime_search_title(raw, episode, expected):
    assert clean_anime_search_title(raw, episode) == expected


def test_clean_title_none_only_strips_release_groups():
    assert clean_anime_search_title("[Judas] Apollo 13", None) == "Apollo 13"
    assert clean_anime_search_title("  Blade  Runner 2049 ", None) == "Blade Runner 2049"


@pytest.mark.parametrize(
    "filename,channel,height,expected",
    [
        ("Inception 2010 BluRay x264.mkv", PLAIN_CHANNEL, None, "HD"),
        ("Inception 2010 BluRay x264.mkv", PLAIN_CHANNEL, 1080, "1080p"),
        ("Breaking Bad S01E02 WEB-DL.mkv", PLAIN_CHANNEL, 720, "720p"),
        ("Breaking Bad S01E02 WEB-DL.mkv", PLAIN_CHANNEL, None, "HD"),
        ("[Judas] One Piece - 1172.mkv", ANIME_CHANNEL, None, "HD"),
        ("[Judas] One Piece - 1172.mkv", ANIME_CHANNEL, 2160, "2160p"),
    ],
)
def test_files_without_resolution_are_indexed(calls, filename, channel, height, expected):
    result = run_metadata(filename, channel, video_height=height)
    assert result is not None
    assert result["quality"] == expected
    assert calls[0]["quality"] == expected


def test_resolution_in_name_wins_over_video_height(calls):
    result = run_metadata("Inception (2010) 720p.mkv", PLAIN_CHANNEL, video_height=2160)
    assert result["quality"] == "720p"


def test_one_piece_without_resolution_uses_clean_title(calls):
    run_metadata("[Judas] One Piece - 1172.mkv", ANIME_CHANNEL)
    assert calls[0]["title"] == "One Piece"
    assert calls[0]["episode"] == 1172


@pytest.mark.parametrize(
    "height,width,expected",
    [
        (2160, None, "2160p"),
        (2000, None, "2160p"),
        (1440, None, "1440p"),
        (1300, None, "1440p"),
        (1080, None, "1080p"),
        (1000, None, "1080p"),
        (720, None, "720p"),
        (700, None, "720p"),
        (576, None, "576p"),
        (560, None, "576p"),
        (480, None, "480p"),
        (460, None, "480p"),
        (360, None, "360p"),
        (240, None, "360p"),
        (800, 1920, "1080p"),
        (1608, 3840, "2160p"),
        (None, 1280, "720p"),
        (None, None, None),
        (0, 0, None),
        ("bad", None, None),
    ],
)
def test_quality_from_dimensions(height, width, expected):
    assert quality_from_dimensions(height, width) == expected
