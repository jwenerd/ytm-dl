"""Unit tests for On the Turntable album artwork selection and thumbnail resolution."""

from datetime import date
from unittest.mock import MagicMock, patch

import requests

from src.reports.artwork import (
    extract_square_thumbnail_url,
    fetch_square_thumbnail,
    resolve_turntable_artwork,
    select_turntable_selections,
)


def test_extract_square_thumbnail_url_filters_and_selects_size():
    assert extract_square_thumbnail_url(None) is None
    assert extract_square_thumbnail_url([]) is None

    thumbs = [
        "not-a-dict",
        {"url": "https://yt3.googleusercontent.com/bad-w", "width": "oops", "height": 226},
        {"url": "https://yt3.googleusercontent.com/rect", "width": 480, "height": 360},
        {"url": "https://evil.example/art.jpg", "width": 226, "height": 226},
        {"url": "http://yt3.googleusercontent.com/insecure", "width": 226, "height": 226},
        {"url": "https://yt3.googleusercontent.com/small=w120-h120", "width": 120, "height": 120},
        {"url": "https://lh3.googleusercontent.com/med=w226-h226", "width": 226, "height": 226},
        {"url": "https://yt3.googleusercontent.com/large=w544-h544", "width": 544, "height": 544},
    ]
    assert (
        extract_square_thumbnail_url(thumbs, target_size=226)
        == "https://lh3.googleusercontent.com/med=w226-h226"
    )
    # When all candidates are smaller than target_size, returns largest available square
    assert (
        extract_square_thumbnail_url(thumbs[:6], target_size=500)
        == "https://yt3.googleusercontent.com/small=w120-h120"
    )
    # When no valid square Google thumbnails exist
    assert extract_square_thumbnail_url(thumbs[:5]) is None


@patch("src.reports.artwork.requests.post")
def test_fetch_square_thumbnail_validation_and_error_handling(mock_post):
    # Invalid / short videoId returns None without making any HTTP call
    assert fetch_square_thumbnail("") is None
    assert fetch_square_thumbnail("short_id") is None
    mock_post.assert_not_called()

    # Non-OK HTTP status
    mock_post.return_value = MagicMock(ok=False, status_code=404)
    assert fetch_square_thumbnail("XEEQ1pbGakM") is None

    # RequestException
    mock_post.side_effect = requests.Timeout("timed out")
    assert fetch_square_thumbnail("XEEQ1pbGakM") is None

    # Malformed payloads (non-dict, missing videoDetails, missing thumbnail)
    mock_post.side_effect = None
    for bad_payload in (
        ["not", "dict"],
        {"videoDetails": "invalid"},
        {"videoDetails": {"thumbnail": "invalid"}},
    ):
        resp = MagicMock(ok=True)
        resp.json.return_value = bad_payload
        mock_post.return_value = resp
        assert fetch_square_thumbnail("XEEQ1pbGakM") is None

    # Valid response returns best square thumbnail
    ok_resp = MagicMock(ok=True)
    ok_resp.json.return_value = {
        "videoDetails": {
            "thumbnail": {
                "thumbnails": [
                    {
                        "url": "https://yt3.googleusercontent.com/art=w226-h226-l90-rj",
                        "width": 226,
                        "height": 226,
                    }
                ]
            }
        }
    }
    mock_post.return_value = ok_resp
    assert (
        fetch_square_thumbnail("XEEQ1pbGakM")
        == "https://yt3.googleusercontent.com/art=w226-h226-l90-rj"
    )


def test_select_turntable_selections_ranking_and_edge_cases():
    d1 = date(2026, 12, 4)
    d_outside = date(2026, 12, 3)

    assert select_turntable_selections([], d1, d1) == []
    assert select_turntable_selections([], d1, d1, max_items=0) == []

    # Rows with outside date, blank artist, blank album+title, and valid plays
    rows = [
        (
            d_outside,
            {"title": "Old", "artists": "Old Artist", "album": "Old LP", "videoId": "old11111111"},
        ),
        (d1, {"title": "No Artist", "artists": "", "album": "LP", "videoId": "vid00000001"}),
        (d1, {"title": "", "artists": "Ghost", "album": "", "videoId": "vid00000002"}),
        # Artist 1 (3 plays across 2 albums)
        (
            d1,
            {
                "title": "T1",
                "artists": "naran ratan",
                "album": "Untitled",
                "videoId": "027lboVg5DU",
            },
        ),
        (
            d1,
            {
                "title": "T2",
                "artists": "naran ratan",
                "album": "Untitled",
                "videoId": "027lboVg5DU",
            },
        ),
        (
            d1,
            {"title": "T3", "artists": "naran ratan", "album": "B-Sides", "videoId": "bside111111"},
        ),
        # Artist 2 (2 plays on live bootleg)
        (
            d1,
            {
                "title": "Cold Water",
                "artists": "Railroad Earth",
                "album": "2012.12.31 Portland",
                "videoId": "8hNUWl_MQE8",
            },
        ),
        (
            d1,
            {
                "title": "Potter's Field",
                "artists": "Railroad Earth",
                "album": "2012.12.31 Portland",
                "videoId": "YFH210jlSE4",
            },
        ),
        # Artist 3 (1 play, album blank -> falls back to title)
        (
            d1,
            {
                "title": "Portofino 2",
                "artists": "Raymond Scott",
                "album": "",
                "videoId": "Ei8KPtymfRY",
            },
        ),
    ]

    # Pass 1 picks 1 release per artist (3 artists), Pass 2 fills 4th slot with naran ratan's 2nd album
    picks = select_turntable_selections(rows, d1, d1, max_items=4)
    assert [(p["artist"], p["album"], p["plays"]) for p in picks] == [
        ("naran ratan", "Untitled", 2),
        ("Railroad Earth", "2012.12.31 Portland", 2),
        ("Raymond Scott", "Portofino 2", 1),
        ("naran ratan", "B-Sides", 1),
    ]
    assert picks[1]["video_ids"] == ["8hNUWl_MQE8", "YFH210jlSE4"]
    assert picks[0]["url"] == "https://music.youtube.com/watch?v=027lboVg5DU"

    # Respects max_items=2 in Pass 1 and min_items=2
    assert len(select_turntable_selections(rows, d1, d1, max_items=2)) == 2
    # Pass 2 breaks at max_items when a single artist has more than max_items albums
    single_artist_rows = [
        (d1, {"title": "A", "artists": "Solo", "album": "LP 1", "videoId": "v1111111111"}),
        (d1, {"title": "B", "artists": "Solo", "album": "LP 2", "videoId": "v2222222222"}),
        (d1, {"title": "C", "artists": "Solo", "album": "LP 3", "videoId": "v3333333333"}),
    ]
    assert len(select_turntable_selections(single_artist_rows, d1, d1, max_items=2)) == 2
    assert select_turntable_selections(rows[:4], d1, d1, min_items=2) == []


def test_resolve_turntable_artwork_preserves_top_plays_without_images():
    d1 = date(2026, 12, 4)
    rows = [
        # #1 top play: upload with NO image
        (
            d1,
            {
                "title": "Cold Water",
                "artists": "Railroad Earth",
                "album": "2012.12.31 Portland",
                "videoId": "8hNUWl_MQE8",
            },
        ),
        (
            d1,
            {
                "title": "Potter's Field",
                "artists": "Railroad Earth",
                "album": "2012.12.31 Portland",
                "videoId": "YFH210jlSE4",
            },
        ),
        (
            d1,
            {
                "title": "Seven Story",
                "artists": "Railroad Earth",
                "album": "2012.12.31 Portland",
                "videoId": "7d6DfaSp5VA",
            },
        ),
        # #2 top play: first vid misses, second vid succeeds
        (
            d1,
            {
                "title": "Song A",
                "artists": "naran ratan",
                "album": "Untitled",
                "videoId": "miss1111111",
            },
        ),
        (
            d1,
            {
                "title": "Song B",
                "artists": "naran ratan",
                "album": "Untitled",
                "videoId": "027lboVg5DU",
            },
        ),
    ]

    def fake_fetch(vid: str) -> str | None:
        if vid == "027lboVg5DU":
            return "https://yt3.googleusercontent.com/naran=w226-h226-l90-rj"
        return None

    resolved = resolve_turntable_artwork(rows, d1, d1, fetch_fn=fake_fetch)
    assert len(resolved) == 2
    # #1 play STILL appears in position 0 even with thumbnail_url=None
    assert resolved[0]["artist"] == "Railroad Earth"
    assert resolved[0]["album"] == "2012.12.31 Portland"
    assert resolved[0]["plays"] == 3
    assert resolved[0]["thumbnail_url"] is None
    # #2 play resolved via its second videoId
    assert resolved[1]["artist"] == "naran ratan"
    assert (
        resolved[1]["thumbnail_url"] == "https://yt3.googleusercontent.com/naran=w226-h226-l90-rj"
    )

    # Empty when below min_items
    assert resolve_turntable_artwork([], d1, d1, fetch_fn=fake_fetch) == []
