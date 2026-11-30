"""Unit tests for src/reports/discovery.py."""

import csv
import os
from datetime import UTC, date, datetime

from src.reports.discovery import (
    evaluate_discovery,
    get_discovery_summary,
    get_period_discovery,
    read_discovery,
    record_daily_radar_picks,
    sync_discovery,
    write_discovery,
)


def _write_csv(path: str, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _write_history(output_dir: str, rows: list[tuple[str, str, str, str, str]]) -> None:
    """Writes newest-first history.csv rows: (title, artists, album, videoId, played_at)."""
    _write_csv(
        os.path.join(output_dir, "history.csv"),
        [
            "title",
            "artists",
            "album",
            "inLibrary",
            "likeStatus",
            "duration",
            "duration_seconds",
            "videoId",
            "played_at",
            "run_id",
        ],
        [
            {
                "title": t,
                "artists": a,
                "album": alb,
                "inLibrary": "False",
                "likeStatus": "INDIFFERENT",
                "duration": "3:30",
                "duration_seconds": "210",
                "videoId": vid,
                "played_at": ts,
                "run_id": "r1",
            }
            for t, a, alb, vid, ts in rows
        ],
    )


def _write_likes(output_dir: str, rows: list[tuple[str, str, str]]) -> None:
    _write_csv(
        os.path.join(output_dir, "liked_songs.csv"),
        [
            "title",
            "artists",
            "album",
            "duration",
            "duration_seconds",
            "videoId",
            "liked_at",
            "run_id",
        ],
        [
            {
                "title": t,
                "artists": a,
                "album": "",
                "duration": "3:30",
                "duration_seconds": "210",
                "videoId": vid,
                "liked_at": ts,
                "run_id": "r1",
            }
            for t, a, vid, ts in [(t, "", vid, ts) for t, vid, ts in rows]
        ],
    )


def test_read_write_discovery_corrupt_and_roundtrip(tmp_path):
    meta_path = os.path.join(str(tmp_path), "meta", "discovery.yaml")
    empty = read_discovery(meta_path)
    assert empty["meta"]["tracking_started_at"] == ""
    assert empty["radar_picks"] == {}

    os.makedirs(os.path.dirname(meta_path), exist_ok=True)
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(":::bad_yaml: [")
    assert read_discovery(meta_path)["hits"] == {}

    with open(meta_path, "w", encoding="utf-8") as f:
        f.write("- list_not_dict\n")
    assert read_discovery(meta_path)["badges"] == {}

    empty["meta"]["tracking_started_at"] = "2026-12-01"
    write_discovery(meta_path, empty, now_dt=datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    loaded = read_discovery(meta_path)
    assert loaded["meta"]["tracking_started_at"] == "2026-12-01"
    assert loaded["meta"]["schema_version"] == 1


def test_record_daily_radar_picks_all_kinds_and_merge(tmp_path):
    output_dir = str(tmp_path)
    md = """# Daily Listening Log: 2026-12-01
*Recorded via ytm-dl | Crate-Digger Daily*

## Today's Radar
- **[Sweet Echo](https://music.youtube.com/watch?v=v_rad1)** — Ezra Collective — *London jazz.*
- **[Fallback Cut](https://music.youtube.com/watch?v=v_rad2)** — Drive-By Truckers — *Southern heat.*

## Deep Cuts & Long Spins
- **Liked & Forgotten:** **[Dusty Gem](https://music.youtube.com/watch?v=v_fg1)** — Ryo Fukui — *Classic.*
- **Full Album:** **[Big LP](https://music.youtube.com/browse/MPREb_alb1)** — Four Tet — *Front to back.*
- **Long Spin:** **[Live Set](https://music.youtube.com/watch?v=v_set1)** — Phish — *Full jam.*
"""
    ctx = {
        "radar_candidates": [
            {
                "id": "v_rad1",
                "title": "Sweet Echo",
                "artists": "Ezra Collective",
                "shelf": "discover_mix",
            }
        ],
        "forgotten_candidates": [
            {"id": "v_fg1", "title": "Dusty Gem", "artists": "Ryo Fukui", "source": "liked_songs"}
        ],
        "long_form_picks": {
            "albums": [{"id": "MPREb_alb1", "title": "Big LP", "artists": "Four Tet"}],
            "long_sets": [
                {
                    "id": "v_set1",
                    "title": "Live Set",
                    "artists": "Phish",
                    "shelf": "live_performances",
                }
            ],
        },
    }

    added = record_daily_radar_picks(
        output_dir=output_dir,
        period_key="2026-12-01",
        md_content=md,
        context=ctx,
        playlist_ids=["v_rad1", "v_rad2", "v_fg1"],
        now_dt=datetime(2026, 12, 2, 14, 0, tzinfo=UTC),
    )
    assert added == 5

    store = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert store["meta"]["tracking_started_at"] == "2026-12-02"
    assert store["radar_picks"]["v_rad1"]["kind"] == "radar_song"
    assert store["radar_picks"]["v_rad2"]["artist"] == "Drive-By Truckers"
    assert store["radar_picks"]["v_fg1"]["kind"] == "forgotten_song"
    assert store["radar_picks"]["MPREb_alb1"]["kind"] == "full_album"
    assert store["radar_picks"]["MPREb_alb1"]["in_playlist"] is False
    assert store["radar_picks"]["v_set1"]["kind"] == "long_spin"

    # Re-pitching an earlier/later date updates earliest pitched_date & merges period_keys
    added2 = record_daily_radar_picks(
        output_dir=output_dir,
        period_key="2026-11-30",
        md_content=md,
        context=ctx,
        playlist_ids=["v_rad1"],
        now_dt=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
    )
    assert added2 == 0
    store2 = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert store2["radar_picks"]["v_rad1"]["pitched_date"] == "2026-11-30"
    assert store2["radar_picks"]["v_rad1"]["period_keys"] == ["2026-12-01", "2026-11-30"]


def test_discovery_no_backfill_tiers_mood_exclusion_and_all_six_badges(tmp_path):
    output_dir = str(tmp_path)
    assert get_period_discovery(output_dir, date(2026, 12, 1), date(2026, 12, 5)) == {}

    # Seed tracking_started_at = 2026-12-01 via sync_discovery before plays
    init_res = sync_discovery(output_dir, reference_date=date(2026, 12, 1))
    assert init_res["changed"] is True
    assert init_res["radar_hits"] == 0

    # Record 2 daily periods:
    # Day 1 (2026-12-01): 2 song picks (v_r1, v_fg1) + album (MPREb_lp1) + long spin (v_ls1)
    md1 = """## Today's Radar
- **[Radar One](https://music.youtube.com/watch?v=v_r1)** — Fresh Artist — *Groovy.*
- **[Forgotten One](https://music.youtube.com/watch?v=v_fg1)** — Old Fav — *Spin again.*
## Deep Cuts & Long Spins
- **Liked & Forgotten:** **[Forgotten One](https://music.youtube.com/watch?v=v_fg1)** — Old Fav — *Spin.*
- **Full Album:** **[Deep LP](https://music.youtube.com/browse/MPREb_lp1)** — Album Band — *Full.*
- **Long Spin:** **[Long Jam](https://music.youtube.com/watch?v=v_ls1)** — Jam Band — *Live.*
"""
    ctx1 = {
        "radar_candidates": [
            {
                "id": "v_r1",
                "title": "Radar One",
                "artists": "Fresh Artist",
                "shelf": "your_daily_discover",
            }
        ],
        "forgotten_candidates": [
            {"id": "v_fg1", "title": "Forgotten One", "artists": "Old Fav", "source": "liked_songs"}
        ],
        "long_form_picks": {
            "albums": [{"id": "MPREb_lp1", "title": "Deep LP", "artists": "Album Band"}],
            "long_sets": [
                {
                    "id": "v_ls1",
                    "title": "Long Jam",
                    "artists": "Jam Band",
                    "shelf": "live_performances",
                }
            ],
        },
    }
    record_daily_radar_picks(output_dir, "2026-12-01", md1, ctx1, ["v_r1", "v_fg1"])

    # Day 2 (2026-12-03): 2 song picks (v_r2, v_r3) for second Same-Day Spin + Clean Sweep x2
    md2 = """## Today's Radar
- **[Radar Two](https://music.youtube.com/watch?v=v_r2)** — Second Artist — *Nice.*
- **[Radar Three](https://music.youtube.com/watch?v=v_r3)** — Third Artist — *Tight.*
"""
    ctx2 = {
        "radar_candidates": [
            {
                "id": "v_r2",
                "title": "Radar Two",
                "artists": "Second Artist",
                "shelf": "discover_mix",
            },
            {
                "id": "v_r3",
                "title": "Radar Three",
                "artists": "Third Artist",
                "shelf": "new_releases",
            },
        ]
    }
    record_daily_radar_picks(output_dir, "2026-12-03", md2, ctx2, ["v_r2", "v_r3"])

    # Discover shelves + excluded mood mix + album row in albums_for_you
    _write_csv(
        os.path.join(output_dir, "home", "your_daily_discover.csv"),
        ["type", "id", "videoId", "title", "artists", "first_seen"],
        [
            {
                "type": "song",
                "id": "v_r1",
                "videoId": "v_r1",
                "title": "Radar One",
                "artists": "Fresh Artist",
                "first_seen": "2026-12-01T00:00:00Z",
            },
            {
                "type": "song",
                "id": "v_shelf1",
                "videoId": "v_shelf1",
                "title": "Shelf Gem",
                "artists": "Shelf Artist",
                "first_seen": "2026-12-02T00:00:00Z",
            },
            {
                "type": "song",
                "id": "v_preplayed",
                "videoId": "v_preplayed",
                "title": "Already Heard",
                "artists": "Old Act",
                "first_seen": "2026-12-02T00:00:00Z",
            },
        ],
    )
    _write_csv(
        os.path.join(output_dir, "home", "albums_for_you.csv"),
        ["type", "id", "videoId", "title", "artists", "first_seen"],
        [
            {
                "type": "album",
                "id": "MPREb_lp1",
                "videoId": "",
                "title": "Deep LP",
                "artists": "Album Band",
                "first_seen": "2026-12-01T12:00:00Z",
            },
            {
                "type": "album",
                "id": "MPREb_shelf_lp",
                "videoId": "",
                "title": "Shelf LP",
                "artists": "Vinyl Quartet",
                "first_seen": "2026-12-02T12:00:00Z",
            },
            {
                "type": "playlist",
                "id": "PL_skip",
                "videoId": "",
                "title": "Skip Playlist",
                "artists": "Various",
                "first_seen": "2026-12-02T12:00:00Z",
            },
        ],
    )
    _write_csv(
        os.path.join(output_dir, "mixes", "chill.csv"),
        ["type", "id", "videoId", "title", "artists", "first_seen"],
        [
            {
                "type": "song",
                "id": "v_mood_only",
                "videoId": "v_mood_only",
                "title": "Mood Cut",
                "artists": "Mood Act",
                "first_seen": "2026-12-02T00:00:00Z",
            }
        ],
    )

    # Chronological plays (stored newest-first in history.csv)
    chrono_plays = [
        # Pre-tracking plays (must NOT trigger hits/badges; also marks v_preplayed as already known)
        ("Pre Track", "Pre Act", "", "v_pre_track", "2026-11-28T12:00:00Z"),
        ("Already Heard", "Old Act", "", "v_preplayed", "2026-11-30T12:00:00Z"),
        # Day 1 Radar hits (v_r1 same-day + rabbit hole 5 plays; v_fg1 time capsule + clean sweep)
        ("Radar One", "Fresh Artist", "", "v_r1", "2026-12-01T18:00:00Z"),
        ("Fresh B-Side 1", "Fresh Artist", "", "v_fa_2", "2026-12-02T10:00:00Z"),
        ("Fresh B-Side 2", "Fresh Artist", "", "v_fa_3", "2026-12-02T11:00:00Z"),
        ("Fresh B-Side 3", "Fresh Artist", "", "v_fa_4", "2026-12-03T10:00:00Z"),
        ("Fresh B-Side 4", "Fresh Artist", "", "v_fa_5", "2026-12-04T10:00:00Z"),
        ("Forgotten One", "Old Fav", "", "v_fg1", "2026-12-05T10:00:00Z"),
        # Front-to-Back: 5 unique tracks on Deep LP by Album Band
        ("LP Track 1", "Album Band", "Deep LP", "v_lp1", "2026-12-02T08:00:00Z"),
        ("LP Track 2", "Album Band", "Deep LP", "v_lp2", "2026-12-02T08:05:00Z"),
        ("LP Track 3", "Album Band", "Deep LP", "v_lp3", "2026-12-02T08:10:00Z"),
        ("LP Track 4", "Album Band", "Deep LP", "v_lp4", "2026-12-02T08:15:00Z"),
        ("LP Track 5", "Album Band", "Deep LP", "v_lp5", "2026-12-02T08:20:00Z"),
        # Discover shelf hit + albums_for_you shelf album hit + mood mix play (excluded) + preplayed (excluded)
        ("Shelf Gem", "Shelf Artist", "", "v_shelf1", "2026-12-03T12:00:00Z"),
        ("Opener", "Vinyl Quartet", "Shelf LP", "v_slp_1", "2026-12-03T12:30:00Z"),
        ("Mood Cut", "Mood Act", "", "v_mood_only", "2026-12-03T13:00:00Z"),
        ("Already Heard", "Old Act", "", "v_preplayed", "2026-12-03T14:00:00Z"),
        # Day 2 Radar hits (same-day x2 & clean sweep x2)
        ("Radar Two", "Second Artist", "", "v_r2", "2026-12-03T16:00:00Z"),
        ("Radar Three", "Third Artist", "", "v_r3", "2026-12-04T09:00:00Z"),
    ]
    _write_history(output_dir, list(reversed(chrono_plays)))
    _write_likes(output_dir, [("Radar One", "v_r1", "2026-12-02T12:00:00Z")])

    res = sync_discovery(output_dir, reference_date=date(2026, 12, 5))
    assert res["changed"] is True
    assert res["radar_hits"] == 5  # v_r1, v_fg1, MPREb_lp1, v_r2, v_r3
    assert res["radar_likes"] == 1
    assert (
        res["shelf_hits"] == 2
    )  # v_shelf1 + MPREb_shelf_lp (not v_mood_only, not v_preplayed, not v_r1 duplicate)

    store = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert store["hits"]["v_r1"]["tier"] == "radar"  # Radar beats discover shelf
    assert store["hits"]["MPREb_lp1"]["tier"] == "radar"  # Radar Full Album beats albums_for_you
    assert store["hits"]["MPREb_shelf_lp"]["tier"] == "shelf"
    assert store["hits"]["MPREb_shelf_lp"]["kind"] == "shelf_album"
    assert store["hits"]["MPREb_shelf_lp"]["source"] == "albums_for_you"
    assert "v_mood_only" not in store["hits"]
    assert "v_preplayed" not in store["hits"]

    badges = store["badges"]
    assert badges["same_day_spin"]["count"] == 4  # v_r1, MPREb_lp1, v_r2, v_r3
    assert badges["clean_sweep"]["count"] == 2  # 2026-12-01 and 2026-12-03
    assert badges["instant_classic"]["count"] == 1  # v_r1 liked within 1d
    assert badges["rabbit_hole"]["count"] == 1  # Fresh Artist >= 5 plays in 14d
    assert badges["front_to_back"]["count"] == 1  # Deep LP >= 5 unique tracks
    assert badges["time_capsule"]["count"] == 1  # v_fg1

    # Re-running is idempotent
    res_again = sync_discovery(output_dir, reference_date=date(2026, 12, 5))
    assert res_again["changed"] is False
    assert res_again["new_hits"] == 0
    assert res_again["new_badges"] == 0

    # Later like on existing Radar hit updates liked_date without replay
    _write_likes(
        output_dir,
        [
            ("Radar One", "v_r1", "2026-12-02T12:00:00Z"),
            ("Radar Two", "v_r2", "2026-12-04T12:00:00Z"),
        ],
    )
    res_like = sync_discovery(output_dir, reference_date=date(2026, 12, 5))
    assert res_like["radar_likes"] == 2
    assert res_like["new_badges"] == 1  # instant_classic x2

    period_disc = get_period_discovery(output_dir, date(2026, 12, 1), date(2026, 12, 5))
    assert len(period_disc["radar_hits"]) == 5
    assert len(period_disc["shelf_hits"]) == 2
    assert any(
        b["badge_id"] == "clean_sweep" and b["total_count"] == 2
        for b in period_disc["badge_events"]
    )

    # Out-of-range period returns {}
    assert get_period_discovery(output_dir, date(2026, 12, 20), date(2026, 12, 21)) == {}

    summary = get_discovery_summary(output_dir)
    assert summary["radar_pitched"] == 6
    assert summary["hit_rate_pct"] > 0

    # Also verify evaluate_discovery accepts explicit parsed_rows / all_likes and edge cases
    _, direct_hits, _ = evaluate_discovery(
        output_dir,
        reference_date=date(2026, 12, 5),
        now_dt=datetime(2026, 12, 5, 12, 0),
        parsed_rows=[],
        all_likes=[{"videoId": "v_bad", "liked_at": "not-a-date"}],
    )
    assert direct_hits == []

    # Naive now_dt, bad period_key date, non-bullet markdown link, and in_playlist upgrade
    _write_csv(
        os.path.join(output_dir, "home", "new_releases.csv"),
        ["type", "id", "videoId", "title", "artists", "first_seen"],
        [
            {
                "type": "song",
                "id": "v_nofs",
                "videoId": "v_nofs",
                "title": "No FS",
                "artists": "A",
                "first_seen": "",
            }
        ],
    )
    evaluate_discovery(output_dir, reference_date=date(2026, 12, 5))
    record_daily_radar_picks(
        output_dir=output_dir,
        period_key="not-a-date",
        md_content=(
            "## Today's Radar\n"
            "https://music.youtube.com/watch?v=v_rawlink\n"
            "## Deep Cuts & Long Spins\n"
            "- **Long Spin:** **[Long Jam](https://music.youtube.com/watch?v=v_ls1)** — Jam Band\n"
        ),
        context={},
        playlist_ids=["v_rawlink", "v_ls1"],
        now_dt=datetime(2026, 12, 6, 10, 0),
    )
    upgraded_store = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert upgraded_store["radar_picks"]["v_ls1"]["in_playlist"] is True
    assert upgraded_store["radar_picks"]["v_rawlink"]["title"] == "v_rawlink"


def test_evening_local_timezone_shelf_and_like_dates_align_with_history(monkeypatch, tmp_path):
    """Evening MST timestamps (next-day UTC) must convert to local effective date to match history.csv."""
    monkeypatch.setenv("YTM_TIMEZONE", "America/Denver")
    output_dir = str(tmp_path)

    # Nocturnal init at 2026-12-03T08:00:00Z (1:00 AM MST) -> effective listening date 2026-12-02
    sync_discovery(output_dir, now_dt=datetime(2026, 12, 3, 8, 0, tzinfo=UTC))
    store_init = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert store_init["meta"]["tracking_started_at"] == "2026-12-02"

    # Shelf scraped at 6:30 PM MST on Dec 2 -> UTC 2026-12-03T01:30:00Z
    _write_csv(
        os.path.join(output_dir, "home", "your_daily_discover.csv"),
        ["type", "id", "videoId", "title", "artists", "first_seen"],
        [
            {
                "type": "song",
                "id": "v_eve",
                "videoId": "v_eve",
                "title": "Evening Cut",
                "artists": "Night Band",
                "first_seen": "2026-12-03T01:30:00Z",
            }
        ],
    )
    # Radar pick pitched for 2026-12-02 and liked at 7:00 PM MST on Dec 2 (UTC 2026-12-03T02:00:00Z)
    record_daily_radar_picks(
        output_dir,
        "2026-12-02",
        "## Today's Radar\n- **[Night Radar](https://music.youtube.com/watch?v=v_nrad)** — Dusk\n",
        {},
        ["v_nrad"],
        now_dt=datetime(2026, 12, 3, 2, 0, tzinfo=UTC),
    )
    _write_history(
        output_dir,
        [
            ("Evening Cut", "Night Band", "", "v_eve", "2026-12-02T00:00:00Z"),
            ("Night Radar", "Dusk", "", "v_nrad", "2026-12-02T00:00:00Z"),
        ],
    )
    _write_likes(output_dir, [("Night Radar", "v_nrad", "2026-12-03T02:00:00Z")])

    res = sync_discovery(output_dir, now_dt=datetime(2026, 12, 3, 3, 0, tzinfo=UTC))
    assert res["shelf_hits"] == 1
    assert res["radar_hits"] == 1
    assert res["radar_likes"] == 1
    store = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert store["hits"]["v_eve"]["pitched_date"] == "2026-12-02"
    assert store["hits"]["v_nrad"]["liked_date"] == "2026-12-02"


def test_nocturnal_refresh_prunes_replaced_picks_for_clean_sweep(tmp_path):
    output_dir = str(tmp_path)
    sync_discovery(output_dir, reference_date=date(2026, 12, 1))

    # First run for 2026-12-01 pitches v_old1, v_old2
    record_daily_radar_picks(
        output_dir,
        "2026-12-01",
        "## Today's Radar\n"
        "- **[Old 1](https://music.youtube.com/watch?v=v_old1)** — A\n"
        "- **[Old 2](https://music.youtube.com/watch?v=v_old2)** — B\n",
        {},
        ["v_old1", "v_old2"],
        now_dt=datetime(2026, 12, 2, 7, 0, tzinfo=UTC),
    )
    # Mark v_old2 as also pitched on an earlier day so it is retained with only 2026-11-30
    store_mid = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    store_mid["radar_picks"]["v_old2"]["period_keys"].append("2026-11-30")
    write_discovery(os.path.join(output_dir, "meta", "discovery.yaml"), store_mid)

    # Nocturnal refresh for 2026-12-01 replaces picks with v_new1, v_new2
    record_daily_radar_picks(
        output_dir,
        "2026-12-01",
        "## Today's Radar\n"
        "- **[New 1](https://music.youtube.com/watch?v=v_new1)** — C\n"
        "- **[New 2](https://music.youtube.com/watch?v=v_new2)** — D\n",
        {},
        ["v_new1", "v_new2"],
        now_dt=datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
    )
    store = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert "v_old1" not in store["radar_picks"]
    assert store["radar_picks"]["v_old2"]["period_keys"] == ["2026-11-30"]

    # Playing only v_new1 and v_new2 achieves Clean Sweep for 2026-12-01
    _write_history(
        output_dir,
        [
            ("New 2", "D", "", "v_new2", "2026-12-02T00:00:00Z"),
            ("New 1", "C", "", "v_new1", "2026-12-02T00:00:00Z"),
        ],
    )
    sync_discovery(output_dir, reference_date=date(2026, 12, 2))
    final_store = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    assert final_store["badges"]["clean_sweep"]["count"] == 1
    assert final_store["badges"]["clean_sweep"]["latest_detail"] == "2026-12-01 (2/2 picks)"
