"""Unit tests for src/reports/playlist.py."""

from unittest.mock import MagicMock, patch

from src.reports.playlist import (
    DEFAULT_PLAYLIST_TITLE,
    ROLLING_PLAYLIST_LIMIT,
    build_playlist_description,
    extract_featured_entity_ids,
    extract_playlist_video_ids,
    inject_playlist_banner,
    sync_daily_radar_playlist,
)


def test_rolling_limit_is_350():
    assert ROLLING_PLAYLIST_LIMIT == 350


def test_build_playlist_description_from_markdown_and_fallbacks():
    md = """# Daily Listening Log: 2026-11-24
*Recorded via ytm-dl | Crate-Digger Daily*

## Today's Radar
- **[Sweet Echo](https://music.youtube.com/watch?v=vid_r1)** — Ezra Collective — *Tight London jazz-funk keys that pair cleanly with yesterday's groove.*
"""
    desc = build_playlist_description(md, {}, "2026-11-24", radar_hits_count=7)
    assert desc.startswith('Why not spin "Sweet Echo" by Ezra Collective?')
    assert "Tight London jazz-funk keys" in desc
    assert "(7 Radar hits · 2026-11-24)" in desc

    # Hyphenated artist names (Drive-By Truckers, Jay-Z) must not split on internal hyphens
    hyphen_md = (
        "## Today's Radar\n"
        "- **[Decoration Day](https://music.youtube.com/watch?v=v_dbt)** — Drive-By Truckers — *Southern rock storytelling.*\n"
    )
    desc_hyphen = build_playlist_description(hyphen_md, {}, "2026-11-24")
    assert desc_hyphen == (
        'Why not spin "Decoration Day" by Drive-By Truckers? Southern rock storytelling. (2026-11-24)'
    )

    # Fallback to radar_candidates when markdown has no parseable radar bullet (breaks at next H2)
    ctx_fallback = {
        "radar_candidates": [
            {"id": "v1", "title": "Cosmic Jam", "artists": "Octave Cat", "shelf": "discover_mix"}
        ]
    }
    desc_fb = build_playlist_description(
        "## Today's Radar\nNo bullets here.\n## Deep Cuts\n- **[Skip](https://music.youtube.com/watch?v=v9)** — X\n",
        ctx_fallback,
        "2026-11-24",
        radar_hits_count=0,
    )
    assert (
        desc_fb
        == 'Why not spin "Cosmic Jam" by Octave Cat? Fresh off your discover mix shelf. (2026-11-24)'
    )

    # Empty fallback + truncation
    desc_empty = build_playlist_description("# Empty\n", {}, "2026-11-24")
    assert desc_empty == "Daily Radar picks (2026-11-24)"

    long_md = (
        "## Today's Radar\n"
        "- **[Very Long Title](https://music.youtube.com/watch?v=v1)** — Artist Name — "
        f"*{'word ' * 60}*\n"
    )
    desc_trunc = build_playlist_description(long_md, {}, "2026-11-24", max_length=120)
    assert len(desc_trunc) <= 120
    assert desc_trunc.endswith("… (2026-11-24)")


def test_extract_playlist_and_featured_entity_ids():
    # Exercises both colon-inside (**Long Spin:**) and colon-outside (- **Long Spin**:)
    md = """# Daily Listening Log: 2026-11-24
*Recorded via ytm-dl | Crate-Digger Daily*

## On the Turntable
- **Fresh Likes:** **[Ignored Like](https://music.youtube.com/watch?v=vid_like)** — Artist

## Today's Radar
- **[Sweet Echo](https://music.youtube.com/watch?v=vid_r1)** — Ezra Collective — *Tight keys.*
- **[Lavender Buds](https://music.youtube.com/watch?v=vid_r2)** — El Michels Affair — *Warm soul.*

## Deep Cuts & Long Spins
- **Liked & Forgotten**: **[Body And Soul](https://music.youtube.com/watch?v=vid_fg)** — Ryo Fukui — *Liked 8m ago.*
- **Full Album**: **[Sixteen Oceans](https://music.youtube.com/browse/MPREb_1)** — Four Tet — *Full LP.*
- **Long Spin**: **[In Dub Live](https://music.youtube.com/watch?v=vid_longset)** — Hallucinogen — *Full show.*
"""
    ctx = {
        "radar_candidates": [{"id": "vid_r1"}, {"id": "vid_r2"}],
        "forgotten_candidates": [{"id": "vid_fg"}],
        "long_form_picks": {"long_sets": [{"id": "vid_longset"}]},
    }
    song_ids = extract_playlist_video_ids(md, ctx)
    assert song_ids == ["vid_r1", "vid_r2", "vid_fg"]

    # Featured entity IDs include song picks PLUS Full Album MPREb_1 and Long Spin vid_longset
    all_featured = extract_featured_entity_ids(md, song_ids)
    assert all_featured == ["vid_r1", "vid_r2", "vid_fg", "MPREb_1", "vid_longset"]

    # Respects max_new cap and fallback when markdown contains no watch links
    assert extract_playlist_video_ids(md, ctx, max_new=2) == ["vid_r1", "vid_r2"]
    assert extract_playlist_video_ids("# Plain text report\n", ctx) == [
        "vid_r1",
        "vid_r2",
        "vid_fg",
    ]


def test_inject_playlist_banner_is_idempotent():
    md = "# Daily Listening Log: 2026-11-24\n*Recorded via ytm-dl | Crate-Digger Daily*\n\n**The Spin:** Nice.\n"
    assert inject_playlist_banner(md, "") == md

    injected = inject_playlist_banner(md, "https://music.youtube.com/playlist?list=PL_123")
    assert (
        "**[▶ Play Rolling Daily Radar Playlist](https://music.youtube.com/playlist?list=PL_123)**"
        in injected
    )

    updated = inject_playlist_banner(injected, "https://music.youtube.com/playlist?list=PL_456")
    assert updated.count("Play Rolling Daily Radar Playlist") == 1
    assert "PL_456" in updated
    assert "PL_123" not in updated


def test_sync_daily_radar_playlist_create_rolling_noop_and_recovery():
    meta: dict = {}

    assert sync_daily_radar_playlist([], "2026-11-24", meta) is None

    with patch("src.reports.playlist.get_thread_client", side_effect=RuntimeError("No auth")):
        assert sync_daily_radar_playlist(["v1"], "2026-11-24", meta) is None

    bad_client = MagicMock()
    bad_client.get_library_playlists.return_value = []
    bad_client.create_playlist.return_value = {"error": "quota"}
    assert sync_daily_radar_playlist(["v1"], "2026-11-24", meta, client=bad_client) is None

    # Discovers existing library playlist by title when meta is empty
    discover_client = MagicMock()
    discover_client.get_library_playlists.return_value = [
        {"title": DEFAULT_PLAYLIST_TITLE, "playlistId": "PL_FOUND"}
    ]
    discover_client.get_playlist.return_value = {"tracks": []}
    meta_discover: dict = {}
    found_url = sync_daily_radar_playlist(
        ["v1"], "2026-11-24", meta_discover, client=discover_client
    )
    assert found_url == "https://music.youtube.com/playlist?list=PL_FOUND"
    discover_client.create_playlist.assert_not_called()

    # First-time creation configures addToTop=True
    client = MagicMock()
    client.get_library_playlists.return_value = [{"title": "Other", "playlistId": "PL_OTHER"}]
    client.create_playlist.return_value = "PL_RADAR_1"
    url = sync_daily_radar_playlist(
        ["v1", "v2", "v1"], "2026-11-23", meta, client=client, description="Pitch 1"
    )
    assert url == "https://music.youtube.com/playlist?list=PL_RADAR_1"
    assert meta["playlist"]["video_ids"] == ["v1", "v2"]
    assert meta["playlist"]["description"] == "Pitch 1"
    client.edit_playlist.assert_called_once_with("PL_RADAR_1", addToTop=True)

    # Next-day incremental top-insert: existing=[v1, v2, v3], desired=[v_new1, v_new2, v2, v1]
    # Keeps v1 in place, removes only v2 (reordered to top) and v3 (overflow), adds [v_new1, v_new2, v2] to top
    client.edit_playlist.reset_mock()
    client.get_playlist.return_value = {
        "tracks": [
            {"videoId": "v1", "setVideoId": "sv1"},
            {"videoId": "v2", "setVideoId": "sv2"},
            {"videoId": "v3", "setVideoId": "sv3"},
        ]
    }
    url2 = sync_daily_radar_playlist(
        ["v_new1", "v_new2", "v2"],
        "2026-11-24",
        meta,
        client=client,
        max_tracks=4,
        description="Pitch 2",
    )
    assert url2 == "https://music.youtube.com/playlist?list=PL_RADAR_1"
    client.remove_playlist_items.assert_called_once_with(
        "PL_RADAR_1",
        [{"videoId": "v2", "setVideoId": "sv2"}, {"videoId": "v3", "setVideoId": "sv3"}],
    )
    client.edit_playlist.assert_called_once_with("PL_RADAR_1", description="Pitch 2", addToTop=True)
    # Reversed batch so sequential addToTop=True inserts v_new1 at index 0
    client.add_playlist_items.assert_called_once_with(
        "PL_RADAR_1",
        videoIds=["v2", "v_new2", "v_new1"],
        duplicates=False,
    )

    # Same-period nocturnal refresh with identical picks and same description -> NO-OP short-circuit
    client.remove_playlist_items.reset_mock()
    client.add_playlist_items.reset_mock()
    client.edit_playlist.reset_mock()
    client.get_playlist.return_value = {
        "tracks": [
            {"videoId": "v_new1", "setVideoId": "sv1"},
            {"videoId": "v_new2", "setVideoId": "sv2"},
            {"videoId": "v2", "setVideoId": "sv4"},
            {"videoId": "v1", "setVideoId": "sv3"},
        ]
    }
    sync_daily_radar_playlist(
        ["v_new1", "v_new2", "v2"],
        "2026-11-24",
        meta,
        client=client,
        max_tracks=4,
        description="Pitch 2",
    )
    client.remove_playlist_items.assert_not_called()
    client.add_playlist_items.assert_not_called()
    client.edit_playlist.assert_not_called()

    # Identical picks with new description updates description only
    sync_daily_radar_playlist(
        ["v_new1", "v_new2", "v2"],
        "2026-11-24",
        meta,
        client=client,
        max_tracks=4,
        description="Pitch 2b",
    )
    client.remove_playlist_items.assert_not_called()
    client.add_playlist_items.assert_not_called()
    client.edit_playlist.assert_called_once_with(
        "PL_RADAR_1", description="Pitch 2b", addToTop=True
    )

    # Same-period nocturnal refresh with updated picks -> removes only old same-day picks & inserts v_refresh at top
    client.remove_playlist_items.reset_mock()
    client.add_playlist_items.reset_mock()
    client.edit_playlist.reset_mock()
    sync_daily_radar_playlist(
        ["v_refresh"],
        "2026-11-24",
        meta,
        client=client,
        max_tracks=4,
        description="Pitch 3",
    )
    client.remove_playlist_items.assert_called_once_with(
        "PL_RADAR_1",
        [
            {"videoId": "v_new1", "setVideoId": "sv1"},
            {"videoId": "v_new2", "setVideoId": "sv2"},
            {"videoId": "v2", "setVideoId": "sv4"},
        ],
    )
    client.add_playlist_items.assert_called_once_with(
        "PL_RADAR_1",
        videoIds=["v_refresh"],
        duplicates=False,
    )

    # API error during update preserves existing URL without crashing
    client.get_playlist.side_effect = RuntimeError("API glitch")
    fallback_url = sync_daily_radar_playlist(["v9"], "2026-11-25", meta, client=client)
    assert fallback_url == "https://music.youtube.com/playlist?list=PL_RADAR_1"


def test_sync_daily_radar_playlist_dedupes_existing_and_skips_unremovable():
    client = MagicMock()
    # Duplicate v1 (keeps last v1, removes first v1) + unremovable greyed-out v_stuck (no setVideoId)
    client.get_playlist.return_value = {
        "tracks": [
            {"videoId": "v1", "setVideoId": "sv1_dup"},
            {"videoId": "v_stuck"},
            {"videoId": "v1", "setVideoId": "sv1_keep"},
        ]
    }
    meta = {
        "playlist": {
            "daily_radar_id": "PL_DEDUPE",
            "url": "https://music.youtube.com/playlist?list=PL_DEDUPE",
            "updated_period": "2026-11-24",
            "video_ids": ["v1"],
            "last_period_ids": ["v1"],
        }
    }
    sync_daily_radar_playlist(
        ["v_fresh", "v_stuck"],
        "2026-11-25",
        meta,
        client=client,
        max_tracks=10,
        description="Pitch dedupe",
    )
    client.remove_playlist_items.assert_called_once_with(
        "PL_DEDUPE",
        [{"videoId": "v1", "setVideoId": "sv1_dup"}],
    )
    # v_stuck is skipped from add_playlist_items because it could not be removed
    client.add_playlist_items.assert_called_once_with(
        "PL_DEDUPE",
        videoIds=["v_fresh"],
        duplicates=False,
    )
