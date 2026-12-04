"""Unit tests for src/reports/milestones.py."""

import os
from datetime import date, datetime, timedelta

from src.reports.artist_tags import write_artist_tags
from src.reports.milestones import (
    _crossed,
    _next_tier,
    _prev_tier,
    _step_ratio,
    detect_obsessions,
    evaluate_milestones,
    format_major_milestone_subject_tag,
    format_milestone_summary,
    get_period_milestones,
    read_milestones,
    render_milestones_markdown,
    run_milestones_cli,
    select_email_almost_there,
    sync_milestones,
    write_milestones,
)
from src.reports.telemetry import safe_duration


def _write_history(output_dir: str, rows: list[tuple[str, str, str, str, str, str]]) -> None:
    """Writes `(title, artists, album, duration_seconds, videoId, played_at)` newest-first."""
    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, "history.csv"), "w", encoding="utf-8") as f:
        f.write("title,artists,album,duration_seconds,videoId,played_at\n")
        for title, artists, album, dur, vid, played_at in rows:
            t_esc = title.replace('"', '""')
            a_esc = artists.replace('"', '""')
            al_esc = album.replace('"', '""')
            f.write(f'"{t_esc}","{a_esc}","{al_esc}",{dur},{vid},{played_at}\n')


def test_linear_threshold_helpers():
    assert _crossed("catalog_hours", 0, 100) == [100]
    assert _crossed("catalog_hours", 100, 350) == [200, 300]
    assert _crossed("catalog_hours", 250, 250) == []
    assert _next_tier("catalog_hours", 0) == 100
    assert _next_tier("catalog_hours", 100) == 200
    assert _next_tier("catalog_hours", 550) == 600

    assert _crossed("artist_plays", 24, 50) == [25, 50]
    assert _crossed("artist_plays", 50, 150) == [100, 150]
    assert _next_tier("artist_plays", 20) == 25
    assert _next_tier("artist_plays", 25) == 50
    assert _next_tier("artist_plays", 50) == 100
    assert _next_tier("artist_plays", 120) == 150

    assert _crossed("artist_tracks", 0, 50) == [25, 50]
    assert _next_tier("artist_tracks", 40) == 50

    assert _crossed("streak_days", 6, 30) == [7, 14, 30]
    assert _next_tier("streak_days", 5) == 7
    assert _next_tier("streak_days", 10) == 14
    assert _next_tier("streak_days", 20) == 30
    assert _next_tier("streak_days", 45) == 60

    assert _crossed("liked_hours", 0, 50) == [25, 50]
    assert _crossed("liked_hours", 24, 25) == [25]
    assert _crossed("liked_hours", 50, 75) == [75]
    assert _next_tier("liked_hours", 0) == 25
    assert _next_tier("liked_hours", 25) == 50
    assert _next_tier("liked_hours", 47) == 50

    assert _crossed("artist_hours", 0, 1) == [1]
    assert _crossed("artist_hours", 1, 2) == [2]
    assert _crossed("artist_hours", 2, 5) == [5]
    assert _crossed("artist_hours", 5, 10) == [10]
    assert _crossed("artist_hours", 10, 15) == [15]
    assert _crossed("artist_hours", 15, 20) == [20]
    assert _crossed("artist_hours", 0, 12) == [1, 2, 5, 10]
    assert _crossed("artist_hours", 10, 22) == [15, 20]
    assert _next_tier("artist_hours", 0) == 1
    assert _next_tier("artist_hours", 1) == 2
    assert _next_tier("artist_hours", 2) == 5
    assert _next_tier("artist_hours", 5) == 10
    assert _next_tier("artist_hours", 10) == 15
    assert _next_tier("artist_hours", 17) == 20
    assert _prev_tier("artist_hours", 0) == 0
    assert _prev_tier("artist_hours", 1) == 1
    assert _prev_tier("artist_hours", 3) == 2
    assert _prev_tier("artist_hours", 8) == 5
    assert _prev_tier("artist_hours", 14) == 10
    assert _prev_tier("artist_hours", 17) == 15


def test_atomic_store_corrupt_yaml_and_safe_duration(tmp_path, monkeypatch):
    meta_path = os.path.join(str(tmp_path), "meta", "milestones.yaml")
    default = read_milestones(meta_path)
    assert default["unlocked"] == {}
    assert default["records"]["longest_streak_days"] == 0

    store = read_milestones(meta_path)
    store["unlocked"]["catalog:plays:1000"] = {
        "category": "catalog_plays",
        "entity": "Library",
        "threshold": 1000,
        "date": "2026-11-20",
        "backfilled": True,
    }
    now = datetime(2026, 11, 26, 10, 0, tzinfo=datetime.now().astimezone().tzinfo)
    write_milestones(meta_path, store, now_dt=now)
    assert not os.path.exists(f"{meta_path}.tmp")
    loaded = read_milestones(meta_path)
    assert loaded["meta"]["total_unlocked"] == 1
    assert "catalog:plays:1000" in loaded["unlocked"]

    # Empty dirname atomic write
    monkeypatch.chdir(tmp_path)
    write_milestones("milestones.yaml", store, now_dt=now)
    assert os.path.isfile(os.path.join(str(tmp_path), "milestones.yaml"))
    assert not os.path.exists(os.path.join(str(tmp_path), "milestones.yaml.tmp"))

    # Partial dict, non-dict YAML, and invalid YAML fall back safely
    with open(meta_path, "w") as f:
        f.write("meta:\n  schema_version: 1\nrecords:\n  peak_day_plays: 5\nunlocked: {}\n")
    assert read_milestones(meta_path)["records"]["peak_day_plays"] == 5

    with open(meta_path, "w") as f:
        f.write("- list not dict\n")
    assert read_milestones(meta_path)["unlocked"] == {}

    with open(meta_path, "w") as f:
        f.write("::: [invalid")
    assert read_milestones(meta_path)["unlocked"] == {}

    assert safe_duration("240") == 240
    assert safe_duration("bad") == 0
    assert safe_duration(None) == 0


def test_evaluate_milestones_backfill_tiers_depth_and_almost_there(tmp_path):
    output_dir = str(tmp_path)
    # Empty directory handles cleanly
    empty_store, empty_new, empty_stats, empty_almost = evaluate_milestones(
        output_dir, reference_date=date(2026, 11, 20), backfill=False
    )
    assert empty_new == []
    assert empty_stats["total_plays"] == 0
    assert empty_almost == []

    # Render empty milestones markdown cleanly with zero emojis
    empty_md = render_milestones_markdown(
        empty_store,
        empty_stats,
        empty_almost,
        {
            "window_14d_plays": 0,
            "tracks_on_repeat": [],
            "artist_signals": [],
            "album_binges": [],
            "taste_phases": [],
        },
        "2026-11-20",
    )
    assert "No milestones unlocked yet." in empty_md
    assert "Quiet stretch (0 plays / 14d). No active obsessions." in empty_md
    assert "## Recorded Totals & Peaks" in empty_md
    assert "| Recorded |" in empty_md
    assert "Lifetime" not in empty_md

    # Mark Uploader Channel as uploader so it is excluded from artist milestones
    write_artist_tags(
        os.path.join(output_dir, "meta", "artist_tags.yaml"),
        {
            "artists": {
                "uploader channel": {
                    "name": "Uploader Channel",
                    "primary_genre": "Uploader / Channel",
                    "subgenres": [],
                    "era": "Unknown",
                    "country": "Unknown",
                    "moods": [],
                    "is_uploader": True,
                }
            }
        },
    )

    # Build chronological rows, then reverse to store newest-first like history.csv
    chrono: list[tuple[str, str, str, str, str, str]] = []
    # Stale artist (>180 days ago, 23/25 plays) -> must NOT appear in Almost There
    for i in range(23):
        chrono.append((f"Stale {i}", "Stale Artist", "", "180", f"st{i}", "2026-01-10T00:00:00Z"))

    # Active stretch across 15 consecutive days (2026-11-06..2026-11-20)
    # Phish: 1 early odd-cased play + 49 regular plays across 26 unique tracks & 26 album plays
    # Average duration high enough to cross 100 catalog hours and 10 artist hours
    chrono.append(("Early Song", "PHISH", "Junta", "1800", "ph0", "2026-11-06T00:00:00Z"))
    for i in range(1, 50):
        day = date(2026, 11, 6) + timedelta(days=i % 15)
        vid = f"ph{i % 26}"
        chrono.append(
            (f"Track {i % 26}", "Phish", "Junta", "1800", vid, f"{day.isoformat()}T00:00:00Z")
        )

    # Repeated single track hitting 10 plays + recent artist at 22/25 + track at 8/10
    for _ in range(10):
        chrono.append(("Headphones", "Ott", "Skylon", "300", "v_ott_rep", "2026-11-18T00:00:00Z"))
    for i in range(12):
        chrono.append((f"Ott Cut {i}", "Ott", "", "300", f"v_ott_{i}", "2026-11-19T00:00:00Z"))
    for _ in range(8):
        chrono.append(
            ("Almost Track", "Bonobo", "", "240", "v_bonobo_almost", "2026-11-19T00:00:00Z")
        )

    # Uploader channel with 30 plays -> ignored for artist milestones
    for i in range(30):
        chrono.append((f"Mix {i}", "Uploader Channel", "", "600", f"up{i}", "2026-11-15T00:00:00Z"))

    # 900 filler plays across 105 unique artists (~360s each -> crosses 1000 plays, 100h, 100 artists)
    for i in range(900):
        day = date(2026, 11, 6) + timedelta(days=i % 15)
        chrono.append(
            (f"Cut {i}", f"Artist {i % 105}", "", "360", f"fill{i}", f"{day.isoformat()}T00:00:00Z")
        )

    # Row with invalid timestamp and row with bad duration
    chrono.append(("Bad Date", "Nobody", "", "200", "bad1", "not-a-timestamp"))
    chrono.append(("Bad Dur", "Phish", "", "bad", "ph_bad", "2026-11-20T00:00:00Z"))

    _write_history(output_dir, list(reversed(chrono)))

    res_backfill = sync_milestones(
        output_dir=output_dir, backfill=True, reference_date=date(2026, 11, 20)
    )
    assert res_backfill["newly_unlocked"] == 0
    assert res_backfill["total_unlocked"] > 0

    store = read_milestones(os.path.join(output_dir, "meta", "milestones.yaml"))
    unlocked = store["unlocked"]
    assert "catalog:plays:1000" in unlocked
    assert "catalog:hours:100" in unlocked
    assert "catalog:artists:100" in unlocked
    assert unlocked["artist:phish:plays:50"]["entity"] == "Phish"
    for h in (1, 2, 5, 10, 15, 20, 25):
        assert f"artist:phish:hours:{h}" in unlocked
    assert "artist:phish:tracks:25" in unlocked
    assert "track:v_ott_rep:10" in unlocked
    assert "album:junta:phish:25" in unlocked
    assert "streak:days:7" in unlocked
    assert "streak:days:14" in unlocked
    assert "artist:uploader channel:plays:25" not in unlocked
    assert unlocked["catalog:plays:1000"]["backfilled"] is True

    # Re-evaluating non-backfill with unchanged history yields 0 newly unlocked (idempotent)
    _, sec_new, _, almost = evaluate_milestones(
        output_dir, reference_date=date(2026, 11, 20), backfill=False
    )
    assert sec_new == []
    assert not any(item["tag"] == "HOT" and "Stale Artist" in item["label"] for item in almost)
    almost_labels = [item["label"] for item in almost]
    assert any("Ott" in lbl for lbl in almost_labels)
    assert any("Almost Track" in lbl for lbl in almost_labels)

    # Zero active streak when reference_date is >= 2 days past last play
    _, _, stats_stale, almost_stale = evaluate_milestones(
        output_dir, reference_date=date(2026, 11, 25), backfill=False
    )
    assert stats_stale["current_streak_days"] == 0
    assert not any("Streak" in item["label"] for item in almost_stale)

    # Add 3 new Ott plays (22 -> 25) and run incremental sync
    new_rows = [
        ("New Ott", "Ott", "", "300", f"v_ott_new_{i}", "2026-11-21T00:00:00Z") for i in range(3)
    ] + list(reversed(chrono))
    _write_history(output_dir, new_rows)

    res_inc = run_milestones_cli(["--output-dir", output_dir])
    assert res_inc["newly_unlocked"] >= 1
    period_ms = get_period_milestones(output_dir, date(2026, 11, 20), date(2026, 11, 22))
    assert any(m["category"] == "artist_plays" and m["entity"] == "Ott" for m in period_ms)
    assert all(not m.get("backfilled") for m in period_ms)

    # Active 1-day-behind streak branch (`ref_date - 1d` active)
    _, _, stats_yesterday, _ = evaluate_milestones(
        output_dir, reference_date=date(2026, 11, 22), backfill=False
    )
    assert stats_yesterday["current_streak_days"] >= 14


def test_detect_obsessions_signals_and_low_activity_guards(tmp_path):
    output_dir = str(tmp_path)
    empty_obs = detect_obsessions(output_dir)
    assert empty_obs["window_14d_plays"] == 0
    assert empty_obs["artist_signals"] == []

    # Case 1: Total hiatus (0 other plays in gap) must NOT produce a Comeback
    # Also quiet 14d (<25 plays) must NOT trigger Taste Phase or Nx multiplier (<50 prior 90d)
    hiatus_dir = os.path.join(output_dir, "hiatus")
    write_artist_tags(
        os.path.join(hiatus_dir, "meta", "artist_tags.yaml"),
        {
            "artists": {
                "hiatus artist": {
                    "primary_genre": "Jazz",
                    "subgenres": ["Ethio-jazz"],
                    "era": "1970s",
                    "is_uploader": False,
                },
                "jazz friend": {
                    "primary_genre": "Jazz",
                    "subgenres": ["Ethio-jazz"],
                    "era": "1970s",
                    "is_uploader": False,
                },
            }
        },
    )
    hiatus_rows: list[tuple[str, str, str, str, str, str]] = []
    # 20 plays back in July, then TOTAL silence (0 other plays), then 6 plays in Nov 14d window
    for i in range(20):
        hiatus_rows.append(
            (f"Old {i}", "Hiatus Artist", "", "200", f"hi{i}", "2026-07-01T00:00:00Z")
        )
    for i in range(6):
        hiatus_rows.append(
            (f"Return {i}", "Hiatus Artist", "", "200", f"hr{i}", "2026-11-18T00:00:00Z")
        )
    # Surge artist with 8 plays across 3 tracks in low-baseline (<50 prior 90d) window -> raw tracks context
    for i in range(8):
        hiatus_rows.append(
            (f"S {i % 3}", "Jazz Friend", "", "200", f"jf{i % 3}", "2026-11-19T00:00:00Z")
        )
    _write_history(hiatus_dir, list(reversed(hiatus_rows)))

    hiatus_obs = detect_obsessions(hiatus_dir, reference_date=date(2026, 11, 20))
    assert not any(s["signal"] == "COMEBACK" for s in hiatus_obs["artist_signals"])
    assert hiatus_obs["taste_phases"] == []
    surge_low = next(s for s in hiatus_obs["artist_signals"] if s["artist"] == "Jazz Friend")
    assert surge_low["signal"] == "SURGE"
    assert "tracks / 14d" in surge_low["context"]

    # Case 2: Rich active catalog triggering all 6 obsession signals + future-row filtering + formatting
    rich_dir = os.path.join(output_dir, "rich")
    write_artist_tags(
        os.path.join(rich_dir, "meta", "artist_tags.yaml"),
        {
            "artists": {
                "uploader bot": {
                    "primary_genre": "Uploader / Channel",
                    "subgenres": [],
                    "era": "Unknown",
                    "is_uploader": True,
                },
                "mulatu": {
                    "primary_genre": "Jazz",
                    "subgenres": ["Ethio-jazz"],
                    "era": "1970s",
                    "is_uploader": False,
                },
                "hailu": {
                    "primary_genre": "Jazz",
                    "subgenres": ["Ethio-jazz"],
                    "era": "1970s",
                    "is_uploader": False,
                },
                "solo act": {
                    "primary_genre": "Ambient",
                    "subgenres": ["Drone"],
                    "era": "Unknown",
                    "is_uploader": False,
                },
            }
        },
    )
    chrono: list[tuple[str, str, str, str, str, str]] = []
    # Comeback Artist had 20 lifetime plays in June
    for i in range(20):
        chrono.append((f"C {i}", "Comeback Act", "", "200", f"cb_old_{i}", "2026-06-01T00:00:00Z"))
    # 110 prior-90d baseline plays + 1 prior Mulatu play (so Mulatu is SURGE, not BREAKOUT)
    chrono.append(("Old Ethio", "Mulatu", "Yekatit", "250", "mu_old", "2026-09-10T00:00:00Z"))
    for i in range(110):
        d = date(2026, 8, 20) + timedelta(days=i % 65)
        chrono.append(
            (f"Base {i}", f"Rock Band {i % 10}", "", "200", f"bs{i}", f"{d.isoformat()}T00:00:00Z")
        )
    # 2 recent Solo Act plays in 14d -> low tag count suppressed from taste_phases
    chrono.append(("Low Tag 1", "Solo Act", "", "200", "sa1", "2026-11-18T00:00:00Z"))
    chrono.append(("Low Tag 2", "Solo Act", "", "200", "sa2", "2026-11-18T00:00:00Z"))

    # Inside 14d window (2026-11-07..2026-11-20), ref=2026-11-20:
    # - Track on repeat (5 plays, 3 on peak day) with pipe + bracket characters
    for _ in range(3):
        chrono.append(
            ("Echo [Live] | Take", "Loop | Artist", "", "220", "v_loop", "2026-11-19T00:00:00Z")
        )
    for _ in range(2):
        chrono.append(
            ("Echo [Live] | Take", "Loop | Artist", "", "220", "v_loop", "2026-11-18T00:00:00Z")
        )
    # - Breakout new artist (first seen inside 30d, 10 plays)
    for i in range(10):
        chrono.append((f"Fresh {i}", "Breakout Act", "", "200", f"br{i}", "2026-11-15T00:00:00Z"))
    # - Genuine Comeback (6 plays after 90d + >=100 other plays)
    for i in range(6):
        chrono.append(
            (f"Back {i}", "Comeback Act", "", "200", f"cb_new_{i}", "2026-11-17T00:00:00Z")
        )
    # - Surge + Taste Phase + Album Binge across Mulatu & Hailu (>=10 Ethio-jazz/Jazz/1970s plays across 2 artists)
    for i in range(9):
        chrono.append((f"Ethio {i}", "Mulatu", "Yekatit", "250", f"mu{i}", "2026-11-16T00:00:00Z"))
    for i in range(5):
        chrono.append(
            (f"Lalibela {i}", "Hailu", "Yekatit | LP", "250", f"ha{i}", "2026-11-16T00:00:00Z")
        )
    # - Uploader in 14d (ignored by artist_signals and album_binges)
    for i in range(12):
        chrono.append(
            (f"Tape {i}", "Uploader Bot", "Channel Album", "200", f"ub{i}", "2026-11-18T00:00:00Z")
        )
    # - Future row after ref_date (must be skipped cleanly)
    chrono.append(("Future Cut", "Future Band", "", "200", "fut1", "2026-12-01T00:00:00Z"))

    _write_history(rich_dir, list(reversed(chrono)))
    res = sync_milestones(output_dir=rich_dir, backfill=True, reference_date=date(2026, 11, 20))
    assert res["obsessions_count"] >= 4

    obs = detect_obsessions(rich_dir, reference_date=date(2026, 11, 20))
    assert any(t["plays_7d"] == 5 and t["peak_day"] == 3 for t in obs["tracks_on_repeat"])
    sigs = {s["artist"]: s for s in obs["artist_signals"]}
    assert sigs["Breakout Act"]["signal"] == "BREAKOUT"
    assert sigs["Comeback Act"]["signal"] == "COMEBACK"
    assert sigs["Mulatu"]["signal"] == "SURGE"
    assert "x vs 90d" in sigs["Mulatu"]["context"]
    assert "Uploader Bot" not in sigs
    assert any(a["album"] == "Yekatit" and a["unique_tracks_7d"] == 9 for a in obs["album_binges"])
    assert any(p["label"] == "Ethio-jazz" for p in obs["taste_phases"])

    with open(os.path.join(rich_dir, "MILESTONES.md"), encoding="utf-8") as f:
        md = f.read()
    assert "# Milestones & Obsessions" in md
    assert "## Recorded Totals & Peaks" in md
    assert "Since 2026-06" in md
    assert "Lifetime" not in md
    assert "Echo (Live) \\| Take" in md
    assert "`BREAKOUT`" in md
    assert "`COMEBACK`" in md
    assert "`SURGE`" in md
    assert "`ALBUM`" in md
    assert "`PHASE`" in md
    for emoji in ("🔥", "🏆", "🎯", "🏅", "💿", "🔁", "🎤"):
        assert emoji not in md

    # Unchanged history must not rewrite milestones.yaml timestamp or MILESTONES.md
    meta_file = os.path.join(rich_dir, "meta", "milestones.yaml")
    prev_updated_at = read_milestones(meta_file)["meta"]["updated_at"]
    sync_milestones(
        output_dir=rich_dir,
        backfill=True,
        reference_date=date(2026, 11, 20),
        now_dt=datetime(2026, 11, 20, 23, 59),
    )
    assert read_milestones(meta_file)["meta"]["updated_at"] == prev_updated_at

    cli_res = run_milestones_cli(["--output-dir", rich_dir, "--backfill"])
    assert cli_res["newly_unlocked"] == 0

    rendered = render_milestones_markdown(
        store={
            "unlocked": {},
            "records": {
                "peak_day_plays": 1200,
                "peak_day_date": "2026-11-20",
                "peak_week_plays": 2219,
                "peak_week_label": "2026-W47",
            },
        },
        summary_stats={"total_plays": 1000, "total_hours": 100.0, "unique_artists": 50},
        almost_there=[
            {
                "label": "**Test** — 150 plays",
                "ratio": 149 / 150,
                "progress": "149/150",
                "remaining_display": "1 play",
            }
        ],
        obsessions={
            "window_14d_plays": 0,
            "tracks_on_repeat": [],
            "artist_signals": [],
            "album_binges": [],
            "taste_phases": [],
        },
        updated_date="2026-11-26",
    )
    assert "[#########-] 149/150" in rendered
    assert "| `HOT` |" in rendered
    assert "| 1 play |" in rendered
    assert "1,200 plays" in rendered
    assert "2,219 plays" in rendered


def test_almost_there_hot_step_ratio_and_wildcards(tmp_path):
    assert _prev_tier("artist_plays", 24) == 0
    assert _prev_tier("artist_plays", 49) == 25
    assert _prev_tier("artist_plays", 1140) == 1100
    assert _prev_tier("catalog_hours", 6978) == 6900
    assert _prev_tier("streak_days", 5) == 0
    assert _prev_tier("streak_days", 10) == 7
    assert _prev_tier("streak_days", 20) == 14
    assert _prev_tier("streak_days", 45) == 30
    assert _step_ratio("artist_plays", 24, 25) == 24 / 25
    assert _step_ratio("artist_plays", 1140, 1150) == 40 / 50

    output_dir = str(tmp_path)
    write_artist_tags(
        os.path.join(output_dir, "meta", "artist_tags.yaml"),
        {
            "artists": {
                "popular band": {
                    "primary_genre": "Rock",
                    "subgenres": [],
                    "era": "2000s",
                    "is_uploader": False,
                },
                "era rare act": {
                    "primary_genre": "Rock",
                    "subgenres": [],
                    "era": "1950s",
                    "is_uploader": False,
                },
                "genre rare act": {
                    "primary_genre": "Jazz",
                    "subgenres": [],
                    "era": "1970s",
                    "is_uploader": False,
                },
            }
        },
    )

    chrono: list[tuple[str, str, str, str, str, str]] = []
    # Dominant Rock/2000s catalog (~240 plays -> >=5% share, not rare) near 250 plays
    for i in range(240):
        chrono.append((f"Pop {i}", "Popular Band", "", "200", f"pb{i}", "2026-11-18T00:00:00Z"))
    # Huge artist at 1,089/1,100 played 19d ago -> lower step_ratio * decay than 24/25 played today
    for i in range(1089):
        chrono.append((f"Big {i}", "Hot Big Act", "", "200", f"hb{i}", "2026-11-01T00:00:00Z"))
    # Small recent artist at 24/25 plays & 24/25 tracks today -> wins HOT #1
    for i in range(24):
        chrono.append((f"Sm {i}", "Hot Small Act", "", "200", f"hs{i}", "2026-11-20T00:00:00Z"))
    # Mid recent artist at 48/50 plays today -> takes HOT artist_plays #2 (capping Hot Big Act out)
    for i in range(48):
        chrono.append((f"Mid {i}", "Hot Mid Act", "", "200", f"hm{i}", "2026-11-20T00:00:00Z"))
    # Depth artists + extra SMALL depth artist + 60d-idle SMALL artist (>45d HOT cutoff)
    for i in range(23):
        chrono.append((f"Dp2 {i}", "Second Depth Act", "", "200", f"sd{i}", "2026-11-20T00:00:00Z"))
    for i in range(22):
        chrono.append((f"Dp3 {i}", "Third Depth Act", "", "200", f"td{i}", "2026-11-19T00:00:00Z"))
    for i in range(24):
        chrono.append((f"Warm {i}", "Sixty Day Act", "", "200", f"sx{i}", "2026-09-21T00:00:00Z"))
    # Tracks near +10: Track Artist appears twice to verify 1-per-artist cap across tracks
    for _ in range(9):
        chrono.append(("Track One", "Track Artist", "", "200", "vt1", "2026-11-20T00:00:00Z"))
    for _ in range(8):
        chrono.append(("Track Two", "Track Artist", "", "200", "vt2", "2026-11-20T00:00:00Z"))
    for _ in range(8):
        chrono.append(("Track Three", "Other Artist", "", "200", "vt3", "2026-11-19T00:00:00Z"))
    for _ in range(8):
        chrono.append(("Nameless Cut", "", "", "200", "v_no_art", "2026-11-18T00:00:00Z"))
    # DUSTY artist & track idle 142d (>= 90d), 1 away
    for i in range(24):
        chrono.append((f"Dusty {i}", "Dusty Act", "", "200", f"du{i}", "2026-07-01T00:00:00Z"))
    for _ in range(9):
        chrono.append(("Dusty Cut", "Oldies Act", "", "200", "vdu9", "2026-07-01T00:00:00Z"))
    # RARE era (<3% era '1950s') & RARE genre (<3% genre 'Jazz') artists
    for i in range(21):
        chrono.append((f"OldRock {i}", "Era Rare Act", "", "200", f"er{i}", "2026-11-18T00:00:00Z"))
    for i in range(21):
        chrono.append(
            (f"RareJazz {i}", "Genre Rare Act", "", "200", f"gr{i}", "2026-11-18T00:00:00Z")
        )

    _write_history(output_dir, list(reversed(chrono)))
    sync_res = sync_milestones(
        output_dir=output_dir, backfill=True, reference_date=date(2026, 11, 20)
    )
    assert sync_res["total_unlocked"] > 0

    _, _, _, almost_w47 = evaluate_milestones(
        output_dir, reference_date=date(2026, 11, 20), backfill=False
    )
    hot_items = [x for x in almost_w47 if x["tag"] == "HOT"]
    wild_items = [x for x in almost_w47 if x["tag"] != "HOT"]
    assert len(hot_items) == 6
    assert len(wild_items) == 3
    assert hot_items[0]["label"] == "**Hot Small Act** — 25 plays"
    assert not any("Hot Big Act" in x["label"] for x in hot_items)
    assert not any("Sixty Day Act" in x["label"] for x in hot_items)
    assert not any("Track Two" in x["label"] for x in almost_w47)
    assert len({x["entity_key"] for x in almost_w47}) == len(almost_w47)
    assert all(x["tag"] in {"SMALL", "DUSTY", "RARE", "TRACK"} for x in wild_items)

    # Verify deterministic stability within the same week & valid rendering
    _, _, _, almost_w47_repeat = evaluate_milestones(
        output_dir, reference_date=date(2026, 11, 20), backfill=False
    )
    assert [x["key"] for x in almost_w47_repeat] == [x["key"] for x in almost_w47]

    with open(os.path.join(output_dir, "MILESTONES.md"), encoding="utf-8") as f:
        md = f.read()
    assert "| Target | Tag | Progress | Remaining |" in md
    assert "| `HOT` |" in md

    # Verify track URLs, email slice selection, and subject-tag formatting
    track_targets = [x for x in almost_w47 if x["category"] == "track_plays"]
    assert track_targets
    assert all(x["url"].startswith("https://music.youtube.com/watch?v=") for x in track_targets)
    artist_targets = [x for x in almost_w47 if x["category"] == "artist_plays"]
    assert all(x["url"] == "" for x in artist_targets)

    email_slice = select_email_almost_there(almost_w47, max_hot=2, max_wild=1)
    assert len(email_slice) == 3
    assert [x["tag"] for x in email_slice[:2]] == ["HOT", "HOT"]
    assert email_slice[2]["tag"] != "HOT"

    hot_only = [x for x in almost_w47 if x["tag"] == "HOT"]
    backfilled_slice = select_email_almost_there(hot_only[:3], max_hot=1, max_wild=1)
    assert len(backfilled_slice) == 2
    assert select_email_almost_there([], max_hot=2, max_wild=1) == []

    assert format_major_milestone_subject_tag([]) == ""
    assert (
        format_major_milestone_subject_tag(
            [
                {"category": "artist_plays", "threshold": 50},
                {"category": "streak_days", "threshold": 14},
            ]
        )
        == ""
    )
    assert (
        format_major_milestone_subject_tag(
            [
                {"category": "catalog_plays", "threshold": 70000},
                {"category": "catalog_hours", "threshold": 7000},
            ]
        )
        == "[7,000h]"
    )
    assert (
        format_major_milestone_subject_tag([{"category": "catalog_plays", "threshold": 70000}])
        == "[70,000 plays]"
    )
    assert (
        format_major_milestone_subject_tag([{"category": "streak_days", "threshold": 30}])
        == "[30d Streak]"
    )
    assert (
        format_major_milestone_subject_tag([{"category": "catalog_artists", "threshold": 4700}])
        == "[4,700 artists]"
    )
    assert format_milestone_summary(
        {"category": "artist_plays", "entity": "Tim Hecker", "threshold": 25}
    ) == ("ARTIST", "**Tim Hecker** — 25 plays")
    assert format_milestone_summary({"category": "other", "entity": "Item", "threshold": 5}) == (
        "MILESTONE",
        "**Item** — 5",
    )


def test_get_period_milestones_priority_ranking(tmp_path):
    output_dir = str(tmp_path)
    meta_path = os.path.join(output_dir, "meta", "milestones.yaml")
    store = {
        "schema_version": 1,
        "records": {},
        "unlocked": {
            "a1": {
                "category": "artist_plays",
                "entity": "Artist 1",
                "threshold": 25,
                "date": "2026-11-28",
            },
            "a2": {
                "category": "artist_plays",
                "entity": "Artist 2",
                "threshold": 50,
                "date": "2026-11-27",
            },
            "s14": {
                "category": "streak_days",
                "entity": "Streak",
                "threshold": 14,
                "date": "2026-11-26",
            },
            "s30": {
                "category": "streak_days",
                "entity": "Streak",
                "threshold": 30,
                "date": "2026-11-12",
            },
            "ca": {
                "category": "catalog_artists",
                "entity": "Library",
                "threshold": 4800,
                "date": "2026-11-08",
            },
            "cp": {
                "category": "catalog_plays",
                "entity": "Library",
                "threshold": 70000,
                "date": "2026-11-05",
            },
            "ch": {
                "category": "catalog_hours",
                "entity": "Library",
                "threshold": 7000,
                "date": "2026-11-02",
            },
        },
        "meta": {},
    }
    write_milestones(meta_path, store)

    ranked = get_period_milestones(output_dir, date(2026, 11, 1), date(2026, 11, 30), limit=5)
    assert [m["category"] for m in ranked] == [
        "catalog_hours",
        "catalog_plays",
        "catalog_artists",
        "streak_days",
        "artist_plays",
    ]
    assert ranked[3]["threshold"] == 30
    assert ranked[4]["threshold"] == 50

    # Sub-window without s30 confirms <30d streak (priority 1) still outranks routine artist_plays (0)
    late_ranked = get_period_milestones(output_dir, date(2026, 11, 15), date(2026, 11, 30), limit=5)
    assert [m["category"] for m in late_ranked] == ["streak_days", "artist_plays", "artist_plays"]
    assert late_ranked[0]["threshold"] == 14


def test_case_sensitive_videoid_keys_and_local_timezone_updated_date(monkeypatch, tmp_path):
    monkeypatch.setenv("YTM_TIMEZONE", "America/Denver")
    out_dir = str(tmp_path)
    history_path = os.path.join(out_dir, "history.csv")

    # Two distinct Base64url YouTube IDs differing only by ASCII case, played 3 times each
    rows_csv = ["title,artists,album,duration_seconds,videoId,played_at"]
    for vid, title in [("AbCdEfGhIjK", "Upper Track"), ("abcdefghijk", "Lower Track")]:
        for _ in range(3):
            rows_csv.append(f'"{title}","Case Artist","LP",180,{vid},2026-11-28T12:00:00Z')
    # Add 23 more distinct IDs so artist_tracks hits threshold 25 (would only be 24 if collapsed)
    for i in range(23):
        rows_csv.append(f'"Track {i}","Case Artist","LP",180,extra_{i},2026-11-28T12:00:00Z')
    with open(history_path, "w", encoding="utf-8") as f:
        f.write("\n".join(rows_csv) + "\n")

    store, newly, _, _ = evaluate_milestones(
        out_dir, reference_date=date(2026, 11, 28), backfill=False
    )
    assert any(u["category"] == "artist_tracks" and u["threshold"] == 25 for u in newly), (
        "Distinct-case videoIds collapsed and failed to reach 25 unique artist tracks"
    )

    obs = detect_obsessions(out_dir, reference_date=date(2026, 11, 28))
    repeat_titles = {item["title"]: item["plays_7d"] for item in obs["tracks_on_repeat"]}
    assert repeat_titles == {"Upper Track": 3, "Lower Track": 3}

    # Naive UTC 2026-11-29T02:00:00 -> 2026-11-28T19:00:00 in America/Denver
    sync_milestones(output_dir=out_dir, now_dt=datetime(2026, 11, 29, 2, 0, 0))
    md_text = (tmp_path / "MILESTONES.md").read_text(encoding="utf-8")
    assert "Updated: 2026-11-28" in md_text
    ranked_ms = get_period_milestones(out_dir, date(2026, 11, 1), date(2026, 11, 30), store=store)
    assert ranked_ms


def test_discovery_linear_milestones_almost_there_and_scoreboard(tmp_path):
    from src.reports.discovery import write_discovery

    output_dir = str(tmp_path)
    _write_history(
        output_dir,
        [("Song", "Artist", "", "180", "v_base", "2026-12-01T12:00:00Z")],
    )
    disc_store = {
        "meta": {"schema_version": 1, "tracking_started_at": "2026-12-01", "updated_at": ""},
        "radar_picks": {f"vr{i}": {"kind": "radar_song"} for i in range(10)},
        "hits": {
            **{
                f"vr{i}": {
                    "tier": "radar",
                    "kind": "radar_song",
                    "title": f"Radar Hit {i}",
                    "artist": "Radar Artist",
                    "source": "daily_radar",
                    "pitched_date": "2026-12-01",
                    "first_played_date": f"2026-12-0{min(9, i + 1)}",
                    "liked_date": f"2026-12-0{min(9, i + 1)}" if i < 5 else "",
                    "same_day": i == 0,
                    "url": f"https://music.youtube.com/watch?v=vr{i}",
                }
                for i in range(5)
            },
            **{
                f"vs{i}": {
                    "tier": "shelf",
                    "kind": "shelf_song",
                    "title": f"Shelf Hit {i}",
                    "artist": "Shelf Artist",
                    "source": "discover_mix",
                    "pitched_date": "2026-12-01",
                    "first_played_date": "2026-12-04",
                    "liked_date": "",
                    "same_day": False,
                    "url": f"https://music.youtube.com/watch?v=vs{i}",
                }
                for i in range(8)  # crosses 5 and hits 8/10 (ratio 0.60 -> Almost There!)
            },
        },
        "badges": {
            "same_day_spin": {
                "title": "🎯 Same-Day Spin",
                "count": 3,
                "first_date": "2026-12-01",
                "latest_date": "2026-12-05",
                "latest_detail": "Radar Hit 0 — Radar Artist",
                "events": [{"key": "same_day:vr0", "date": "2026-12-01", "detail": "x"}],
            }
        },
    }
    write_discovery(os.path.join(output_dir, "meta", "discovery.yaml"), disc_store)

    res = sync_milestones(output_dir=output_dir, reference_date=date(2026, 12, 6))
    assert res["newly_unlocked"] >= 3

    ms_store = read_milestones(os.path.join(output_dir, "meta", "milestones.yaml"))
    assert "discovery:radar_plays:5" in ms_store["unlocked"]
    assert "discovery:radar_likes:5" in ms_store["unlocked"]
    assert "discovery:shelf_discoveries:5" in ms_store["unlocked"]

    md_text = (tmp_path / "MILESTONES.md").read_text(encoding="utf-8")
    assert "## Discovery & Radar Scoreboard" in md_text
    assert "`Radar Hits: 5` | `Radar Likes: 5` | `Shelf Hits: 8` | `Hit Rate: 50.0%`" in md_text
    assert "### Discovery Badges" in md_text
    assert "×3" in md_text
    assert "### Recent Recommendation Hits" in md_text
    assert "`DAILY RADAR`" in md_text
    assert "`discover_mix`" in md_text
    assert "Same-Day · ♥ Liked" in md_text
    assert "**Discover Shelves** — 10 hits" in md_text
    assert "`RADAR`" in md_text
    assert "`DISCOVERY`" in md_text

    # Radar milestones outrank routine track_plays in get_period_milestones
    period_ms = get_period_milestones(output_dir, date(2026, 12, 1), date(2026, 12, 10))
    assert period_ms[0]["category"] in ("radar_plays", "radar_likes")

    # Historical reference_date filters out future discovery hits and ignores malformed dates
    disc_store["hits"]["vr_future"] = {
        "tier": "radar",
        "first_played_date": "2026-12-20",
        "liked_date": "bad-date",
    }
    _, _, _, almost_early = evaluate_milestones(
        output_dir,
        reference_date=date(2026, 12, 2),
        discovery_store=disc_store,
    )
    assert not any("Discover Shelves" in item["label"] for item in almost_early)


def test_liked_songs_duration_dedup_milestones_and_rendering(tmp_path):
    output_dir = str(tmp_path)
    _write_history(
        output_dir,
        [("Base", "Artist", "", "180", "v_base", "2026-12-01T12:00:00Z")],
    )

    # Write liked_songs.csv newest-first, including:
    # - duplicate videoIds (vid_dup appears on 2026-01-10 and again on 2026-11-20)
    # - empty videoId, invalid liked_at, bad duration, and future liked_at
    # Unique valid tracks:
    #   2026-01-10: vid_dup (36,000s = 10h)
    #   2026-02-15: vid_2   (54,000s = 15h -> crosses 25h on 2026-02-15)
    #   2026-11-10: vid_3   (79,200s = 22h -> total 47h = 47/50h, 88% of 25->50 step)
    liked_csv_lines = [
        "title,artists,album,duration,duration_seconds,videoId,liked_at,run_id",
        '"Future Song","Artist","",5:00,36000,vid_future,2026-12-20T00:00:00Z,gh-5',
        '"Dup New","Artist","",10:00:00,36000,vid_dup,2026-11-20T00:00:00Z,gh-4',
        '"Bad Dur","Artist","",0:00,not_an_int,vid_bad_dur,2026-11-15T00:00:00Z,gh-4',
        '"Third Song","Artist","",22:00:00,79200,vid_3,2026-11-10T00:00:00Z,gh-3',
        '"No ID","Artist","",10:00:00,36000,,2026-11-05T00:00:00Z,gh-3',
        '"Bad Date","Artist","",10:00:00,36000,vid_bad_date,bad-date,gh-2',
        '"Second Song","Artist","",15:00:00,54000,vid_2,2026-02-15T00:00:00Z,gh-2',
        '"Dup Early","Artist","",10:00:00,36000,vid_dup,2026-01-10T00:00:00Z,gh-1',
    ]
    with open(os.path.join(output_dir, "liked_songs.csv"), "w", encoding="utf-8") as f:
        f.write("\n".join(liked_csv_lines) + "\n")

    store, newly, stats, almost = evaluate_milestones(
        output_dir,
        reference_date=date(2026, 12, 1),
        backfill=False,
    )
    assert stats["liked_hours"] == 47.0
    assert stats["first_liked_date"] == "2026-01-10"
    assert "liked:hours:25" in store["unlocked"]
    assert "liked:hours:50" not in store["unlocked"]
    assert store["unlocked"]["liked:hours:25"]["date"] == "2026-02-15"
    assert any(u["key"] == "liked:hours:25" for u in newly)

    # Confirm format_milestone_summary, priority, and subject-tag exclusion
    assert format_milestone_summary(store["unlocked"]["liked:hours:25"]) == (
        "LIKED",
        "**Liked Songs** — 25 hours",
    )
    assert format_major_milestone_subject_tag([store["unlocked"]["liked:hours:25"]]) == ""

    liked_almost = [item for item in almost if item["key"] == "liked:hours"]
    assert len(liked_almost) == 1
    assert liked_almost[0]["tag"] == "HOT"
    assert liked_almost[0]["label"] == "**Liked Songs** — 50h"
    assert liked_almost[0]["progress"] == "47/50h"
    assert liked_almost[0]["remaining_display"] == "3h"

    # Period ranking places liked_hours ahead of routine artist_plays
    write_milestones(
        os.path.join(output_dir, "meta", "milestones.yaml"),
        {
            "meta": {},
            "records": {},
            "unlocked": {
                "a1": {
                    "category": "artist_plays",
                    "entity": "Artist 1",
                    "threshold": 25,
                    "date": "2026-02-20",
                    "backfilled": False,
                },
                "lh25": {
                    **store["unlocked"]["liked:hours:25"],
                    "backfilled": False,
                },
            },
        },
    )
    ranked = get_period_milestones(output_dir, date(2026, 2, 1), date(2026, 2, 28))
    assert ranked[0]["category"] == "liked_hours"

    # MILESTONES.md includes liked duration in header and Recorded Totals & Peaks
    sync_milestones(output_dir=output_dir, reference_date=date(2026, 12, 1))
    md_text = (tmp_path / "MILESTONES.md").read_text(encoding="utf-8")
    assert "`Liked: 47.0h`" in md_text
    assert "| Liked Songs | 47.0h | Since 2026-01 |" in md_text

    # Out-of-order liked_rows via kwarg still picks earliest liked_at and deduplicates
    _, _, kw_stats, _ = evaluate_milestones(
        output_dir,
        reference_date=date(2026, 12, 1),
        liked_rows=[
            {"videoId": "x1", "duration_seconds": "90000", "liked_at": "2026-03-01T00:00:00Z"},
            {"videoId": "x1", "duration_seconds": "90000", "liked_at": "2026-01-05T00:00:00Z"},
        ],
    )
    assert kw_stats["liked_hours"] == 25.0
    assert kw_stats["first_liked_date"] == "2026-01-05"


def test_artist_hours_ramp_formatting_priority_and_almost_there(tmp_path):
    from collections import Counter

    from src.reports.milestones import _build_almost_there

    # 1. Singular vs plural formatting
    assert format_milestone_summary(
        {"category": "artist_hours", "entity": "Sade", "threshold": 1}
    ) == ("ARTIST", "**Sade** — 1 hour")
    assert format_milestone_summary(
        {"category": "artist_hours", "entity": "The Tony Rice Unit", "threshold": 15}
    ) == ("ARTIST", "**The Tony Rice Unit** — 15 hours")

    # 2. Priority ranking: artist_hours >= 10 outranks routine artist_plays, while < 10 does not
    output_dir = str(tmp_path)
    meta_path = os.path.join(output_dir, "meta", "milestones.yaml")
    write_milestones(
        meta_path,
        {
            "meta": {},
            "records": {},
            "unlocked": {
                "ap50": {
                    "category": "artist_plays",
                    "entity": "Plays 50",
                    "threshold": 50,
                    "date": "2026-11-28",
                    "backfilled": False,
                },
                "ah10": {
                    "category": "artist_hours",
                    "entity": "Hours 10",
                    "threshold": 10,
                    "date": "2026-11-20",
                    "backfilled": False,
                },
                "ah5": {
                    "category": "artist_hours",
                    "entity": "Hours 5",
                    "threshold": 5,
                    "date": "2026-11-29",
                    "backfilled": False,
                },
            },
        },
    )
    ranked = get_period_milestones(output_dir, date(2026, 11, 1), date(2026, 11, 30))
    assert [(m["category"], m["threshold"]) for m in ranked] == [
        ("artist_hours", 10),
        ("artist_plays", 50),
        ("artist_hours", 5),
    ]

    # 3. Minute-precision Almost There formatting, pools (HOT, SMALL, RARE, DUSTY), and zero-sec skip
    ref = date(2026, 12, 1)
    tags_map = {
        "dominant act": {"primary_genre": "Rock", "era": "2000s", "is_uploader": False},
        "rare hours act": {"primary_genre": "Jazz", "era": "1970s", "is_uploader": False},
    }
    genre_plays = Counter({"Rock": 200, "Jazz": 2})
    era_plays = Counter({"2000s": 200, "1970s": 2})

    # Verify HOT candidates across sub-hour, multi-hour (pair 1) and exact/mixed hours (pair 2),
    # respecting the per-category cap of 2 HOT items.
    hot_pair_1 = _build_almost_there(
        ref_date=ref,
        total_plays=250,
        total_hours=50,
        unique_artists_count=10,
        current_streak=0,
        artist_plays=Counter({"subhour hot": 5, "multihour hot": 5, "zero dur act": 3}),
        artist_tracks={"subhour hot": {"t1"}, "multihour hot": {"t4"}, "zero dur act": {"t5"}},
        artist_last_date={
            "subhour hot": ref,  # 56m -> 1h (4m left)
            "multihour hot": ref,  # 14h 45m -> 15h (15m left, ratio 0.95)
            "zero dur act": ref,  # 0s -> skipped
        },
        artist_display_by_low={
            "subhour hot": "Subhour Hot",
            "multihour hot": "Multihour Hot",
            "zero dur act": "Zero Dur Act",
        },
        track_plays=Counter(),
        track_last_date={},
        track_display_by_vid={},
        track_artist_low_by_vid={},
        tags_map=tags_map,
        genre_plays=genre_plays,
        era_plays=era_plays,
        artist_seconds=Counter(
            {
                "subhour hot": 56 * 60,
                "multihour hot": 14 * 3600 + 45 * 60,
                "zero dur act": 0,
            }
        ),
    )
    by_key_1 = {item["key"]: item for item in hot_pair_1}
    assert "artist_hours:zero dur act" not in by_key_1
    assert by_key_1["artist_hours:subhour hot"]["progress"] == "56m/1h"
    assert by_key_1["artist_hours:subhour hot"]["remaining_display"] == "4m"
    assert by_key_1["artist_hours:multihour hot"]["progress"] == "14.8/15h"
    assert by_key_1["artist_hours:multihour hot"]["remaining_display"] == "15m"

    hot_pair_2 = _build_almost_there(
        ref_date=ref,
        total_plays=250,
        total_hours=50,
        unique_artists_count=10,
        current_streak=0,
        artist_plays=Counter({"exact hour hot": 5, "mixed hour hot": 5}),
        artist_tracks={"exact hour hot": {"t2"}, "mixed hour hot": {"t3"}},
        artist_last_date={
            "exact hour hot": ref,  # 9h -> 10h (1h left, ratio 0.80)
            "mixed hour hot": ref,  # 8h 54m -> 10h (1h 6m left, ratio 0.78)
        },
        artist_display_by_low={
            "exact hour hot": "Exact Hour Hot",
            "mixed hour hot": "Mixed Hour Hot",
        },
        track_plays=Counter(),
        track_last_date={},
        track_display_by_vid={},
        track_artist_low_by_vid={},
        tags_map=tags_map,
        genre_plays=genre_plays,
        era_plays=era_plays,
        artist_seconds=Counter(
            {
                "exact hour hot": 9 * 3600,
                "mixed hour hot": 8 * 3600 + 54 * 60,
            }
        ),
    )
    by_key_2 = {item["key"]: item for item in hot_pair_2}
    assert by_key_2["artist_hours:exact hour hot"]["progress"] == "9.0/10h"
    assert by_key_2["artist_hours:exact hour hot"]["remaining_display"] == "1h"
    assert by_key_2["artist_hours:mixed hour hot"]["progress"] == "8.9/10h"
    assert by_key_2["artist_hours:mixed hour hot"]["remaining_display"] == "1h 6m"

    # Verify wildcard pools (SMALL, DUSTY, RARE) for artist_hours when not blocked by HOT
    # Place each artist >45d idle (60d for SMALL/RARE, 120d for DUSTY) and use non-near play/track counts.
    wild_almost = _build_almost_there(
        ref_date=ref,
        total_plays=202,
        total_hours=20,
        unique_artists_count=4,
        current_streak=0,
        artist_plays=Counter(
            {
                "small hours act": 4,
                "dusty hours act": 4,
                "rare hours act": 4,
                "dominant act": 200,
            }
        ),
        artist_tracks={
            "small hours act": {"s1"},
            "dusty hours act": {"d1"},
            "rare hours act": {"r1"},
            "dominant act": {"dom1"},
        },
        artist_last_date={
            "small hours act": ref - timedelta(days=60),
            "dusty hours act": ref - timedelta(days=120),
            "rare hours act": ref - timedelta(days=60),
            "dominant act": ref - timedelta(days=60),
        },
        artist_display_by_low={
            "small hours act": "Small Hours Act",
            "dusty hours act": "Dusty Hours Act",
            "rare hours act": "Rare Hours Act",
            "dominant act": "Dominant Act",
        },
        track_plays=Counter(),
        track_last_date={},
        track_display_by_vid={},
        track_artist_low_by_vid={},
        tags_map=tags_map,
        genre_plays=genre_plays,
        era_plays=era_plays,
        artist_seconds=Counter(
            {
                "small hours act": 1 * 3600 + 50 * 60,  # 1h 50m -> 2h (10m left, SMALL)
                "dusty hours act": 4 * 3600 + 50 * 60,  # 4h 50m -> 5h (10m left, 120d idle, DUSTY)
                "rare hours act": 9 * 3600 + 50 * 60,  # 9h 50m -> 10h (10m left, Jazz, RARE)
            }
        ),
    )
    wild_tags = {item["tag"]: item for item in wild_almost}
    assert wild_tags["SMALL"]["key"] == "artist_hours:small hours act"
    assert wild_tags["SMALL"]["remaining_display"] == "10m"
    assert wild_tags["DUSTY"]["key"] == "artist_hours:dusty hours act"
    assert wild_tags["DUSTY"]["remaining_display"] == "10m (120d idle)"
    assert wild_tags["RARE"]["key"] == "artist_hours:rare hours act"
    assert wild_tags["RARE"]["remaining_display"] == "10m (Jazz)"


def test_yaml_csafe_helpers_and_single_read_in_sync(tmp_path, monkeypatch):
    import yaml

    import src.reports.milestones as ms_mod
    from src.util import (
        YAML_SAFE_DUMPER,
        YAML_SAFE_LOADER,
        read_output_yaml,
        write_output_yaml,
        yaml_safe_dump,
        yaml_safe_load,
    )

    assert YAML_SAFE_LOADER is getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    assert YAML_SAFE_DUMPER is getattr(yaml, "CSafeDumper", yaml.SafeDumper)

    sample = {"artist": "zakè — Björk", "count": 42, "nested": {"ok": True}}
    dumped = yaml_safe_dump(sample, sort_keys=True, indent=2, allow_unicode=True)
    assert "zakè — Björk" in dumped
    assert yaml_safe_load(dumped) == sample

    monkeypatch.chdir(tmp_path)
    write_output_yaml("meta/sample.yaml", sample)
    assert read_output_yaml("meta/sample.yaml") == sample

    output_dir = str(tmp_path / "out")
    _write_history(
        output_dir,
        [("Song", "Artist", "", "180", "v_1", "2026-12-01T12:00:00Z")],
    )
    sync_milestones(output_dir=output_dir, reference_date=date(2026, 12, 1))

    read_calls = 0
    orig_read = ms_mod.read_milestones

    def _counting_read(path: str):
        nonlocal read_calls
        read_calls += 1
        return orig_read(path)

    monkeypatch.setattr(ms_mod, "read_milestones", _counting_read)
    sync_milestones(output_dir=output_dir, reference_date=date(2026, 12, 1))
    assert read_calls == 1


def test_milestone_series_collapsing_in_markdown_and_period_emails(tmp_path):
    from src.reports.email_template import markdown_to_email_html

    output_dir = str(tmp_path)
    meta_path = os.path.join(output_dir, "meta", "milestones.yaml")

    # Intentionally mix ascending and descending threshold insertion order to verify max selection
    unlocked: dict[str, dict[str, object]] = {
        "discovery:shelf_discoveries:55": {
            "category": "shelf_discoveries",
            "entity": "Discover Shelves",
            "threshold": 55,
            "date": "2026-12-03",
            "backfilled": False,
        },
        "discovery:shelf_discoveries:45": {
            "category": "shelf_discoveries",
            "entity": "Discover Shelves",
            "threshold": 45,
            "date": "2026-12-03",
            "backfilled": False,
        },
        "discovery:shelf_discoveries:50": {
            "category": "shelf_discoveries",
            "entity": "Discover Shelves",
            "threshold": 50,
            "date": "2026-12-03",
            "backfilled": False,
        },
        "discovery:shelf_discoveries:40": {
            "category": "shelf_discoveries",
            "entity": "Discover Shelves",
            "threshold": 40,
            "date": "2026-12-02",
            "backfilled": False,
        },
        "discovery:shelf_discoveries:30": {
            "category": "shelf_discoveries",
            "entity": "Discover Shelves",
            "threshold": 30,
            "date": "2026-12-01",
            "backfilled": False,
        },
        "discovery:shelf_discoveries:35": {
            "category": "shelf_discoveries",
            "entity": "Discover Shelves",
            "threshold": 35,
            "date": "2026-12-01",
            "backfilled": False,
        },
        # Same artist, same day, multiple thresholds in same category (case-insensitive entity)
        "artist:octave cat:hours:1": {
            "category": "artist_hours",
            "entity": "octave cat",
            "threshold": 1,
            "date": "2026-12-03",
            "backfilled": False,
        },
        "artist:octave cat:hours:2": {
            "category": "artist_hours",
            "entity": "Octave Cat",
            "threshold": 2,
            "date": "2026-12-03",
            "backfilled": False,
        },
        # Same artist, same day, distinct categories -> must all remain separate
        "artist:la lom:plays:25": {
            "category": "artist_plays",
            "entity": "LA LOM",
            "threshold": 25,
            "date": "2026-12-03",
            "backfilled": False,
        },
        "artist:la lom:tracks:25": {
            "category": "artist_tracks",
            "entity": "LA LOM",
            "threshold": 25,
            "date": "2026-12-03",
            "backfilled": False,
        },
        "artist:la lom:hours:1": {
            "category": "artist_hours",
            "entity": "LA LOM",
            "threshold": 1,
            "date": "2026-12-03",
            "backfilled": False,
        },
    }
    # Add 25 older distinct milestones so we also verify deduplication happens before the 30-row cap
    for i in range(1, 26):
        unlocked[f"artist:filler{i}:plays:25"] = {
            "category": "artist_plays",
            "entity": f"Filler {i:02d}",
            "threshold": 25,
            "date": f"2026-11-{i:02d}",
            "backfilled": False,
        }

    store = {"meta": {}, "records": {}, "unlocked": unlocked}
    write_milestones(meta_path, store)

    # Ledger preserves all individual unlocked entries
    persisted = read_milestones(meta_path)
    assert len(persisted["unlocked"]) == len(unlocked)

    # 1. MILESTONES.md collapses same-day duplicates across all categories, keeps cross-day & cross-category
    md = render_milestones_markdown(
        store=persisted,
        summary_stats={
            "total_plays": 1000,
            "total_hours": 100.0,
            "unique_artists": 100,
            "liked_hours": 10.0,
            "first_history_date": "2026-01-01",
            "first_liked_date": "2026-01-01",
        },
        almost_there=[],
        obsessions={"window_14d_plays": 0},
        updated_date="2026-12-03",
    )
    recent_section = md.split("## Recent Milestones", 1)[1].split("## Recorded Totals", 1)[0]
    table_rows = [line for line in recent_section.splitlines() if line.startswith("| 2026-")]
    assert len(table_rows) == 30
    assert "| 2026-12-03 | `DISCOVERY` | **Discover Shelves** — 55 hits |" in recent_section
    assert "**Discover Shelves** — 50 hits" not in recent_section
    assert "**Discover Shelves** — 45 hits" not in recent_section
    assert "| 2026-12-02 | `DISCOVERY` | **Discover Shelves** — 40 hits |" in recent_section
    assert "| 2026-12-01 | `DISCOVERY` | **Discover Shelves** — 35 hits |" in recent_section
    assert "**Discover Shelves** — 30 hits" not in recent_section
    assert "| 2026-12-03 | `ARTIST` | **Octave Cat** — 2 hours |" in recent_section
    assert "**octave cat** — 1 hour" not in recent_section
    assert "| 2026-12-03 | `ARTIST` | **LA LOM** — 25 plays |" in recent_section
    assert "| 2026-12-03 | `DEPTH` | **LA LOM** — 25 unique tracks |" in recent_section
    assert "| 2026-12-03 | `ARTIST` | **LA LOM** — 1 hour |" in recent_section

    # 2. Daily get_period_milestones collapses same-day duplicates (used by daily email & AI prompt)
    daily_ms = get_period_milestones(output_dir, date(2026, 12, 3), date(2026, 12, 3), limit=6)
    daily_pairs = [(m["category"], m["entity"], m["threshold"]) for m in daily_ms]
    assert ("shelf_discoveries", "Discover Shelves", 55) in daily_pairs
    assert ("shelf_discoveries", "Discover Shelves", 50) not in daily_pairs
    assert ("shelf_discoveries", "Discover Shelves", 45) not in daily_pairs
    assert ("artist_hours", "Octave Cat", 2) in daily_pairs
    assert ("artist_hours", "octave cat", 1) not in daily_pairs
    assert ("artist_plays", "LA LOM", 25) in daily_pairs
    assert ("artist_tracks", "LA LOM", 25) in daily_pairs
    assert ("artist_hours", "LA LOM", 1) in daily_pairs
    assert len(daily_ms) == 5

    # 3. Weekly get_period_milestones collapses same (category, entity) across the full period
    weekly_ms = get_period_milestones(output_dir, date(2026, 11, 29), date(2026, 12, 5), limit=8)
    shelf_entries = [m for m in weekly_ms if m["category"] == "shelf_discoveries"]
    assert len(shelf_entries) == 1
    assert shelf_entries[0]["threshold"] == 55
    assert shelf_entries[0]["date"] == "2026-12-03"

    # 4. Email Liner Notes renders only the collapsed highest threshold and accurate +extra count
    email_html = markdown_to_email_html(
        "# Weekly Listening Log: 2026-W49\n\n- **Stats**: 100 plays\n",
        context={"cadence": "weekly", "milestones": weekly_ms},
    )
    assert "Discover Shelves" in email_html
    assert "55 hits" in email_html
    assert "50 hits" not in email_html
    assert "40 hits" not in email_html
    assert "35 hits" not in email_html
