"""Unit tests for src/reports/taste.py."""

import csv
import os
from datetime import UTC, date, datetime

import yaml

from src.reports.taste import (
    _count_valid_tagged_artists,
    _format_delta_pp,
    _min_play_threshold,
    _render_horizontal_bar_chart,
    _sanitize_mermaid_label,
    aggregate_taste_windows,
    render_taste_markdown,
    run_taste_cli,
    sync_taste,
)


def _write_history(output_dir: str, rows: list[dict[str, str]]) -> None:
    os.makedirs(output_dir, exist_ok=True)
    fieldnames = ["videoId", "title", "artists", "album", "duration_seconds", "played_at"]
    with open(os.path.join(output_dir, "history.csv"), "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def _write_tags(output_dir: str, artists: dict[str, dict]) -> None:
    meta_dir = os.path.join(output_dir, "meta")
    os.makedirs(meta_dir, exist_ok=True)
    payload = {
        "meta": {
            "schema_version": 1,
            "updated_at": "2026-11-27T00:00:00Z",
            "total_tagged": len(artists),
        },
        "artists": artists,
    }
    with open(os.path.join(meta_dir, "artist_tags.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, sort_keys=True)


def test_helper_functions():
    assert _min_play_threshold(50) == 3
    assert _min_play_threshold(150) == 3
    assert _min_play_threshold(500) == 10
    assert _min_play_threshold(2000, min_plays=3, min_share_pct=2.0) == 40

    assert _sanitize_mermaid_label('Electro "Dub"\n\tMix') == "Electro Dub Mix"
    assert _sanitize_mermaid_label('Back\\slash \\"') == "Back slash"
    long_label = "A" * 50
    sanitized = _sanitize_mermaid_label(long_label, max_len=20)
    assert len(sanitized) == 20
    assert sanitized.endswith("…")

    assert _format_delta_pp(None) == "—"
    assert _format_delta_pp(4.2) == "+4.2pp"
    assert _format_delta_pp(-3.5) == "-3.5pp"
    assert _format_delta_pp(0.0) == "0.0pp"

    assert _render_horizontal_bar_chart("Empty", []) == []

    assert (
        _count_valid_tagged_artists(
            {
                "valid artist": {"primary_genre": "Jazz", "is_uploader": False, "source": "gemini"},
                "Valid  Artist": {
                    "primary_genre": "Jazz",
                    "is_uploader": False,
                    "source": "gemini",
                },
                "taper": {"primary_genre": "Uploader / Channel", "is_uploader": True},
                "missed": {"primary_genre": "Other", "source": "unmatched"},
                "broken": "not-a-dict",
            }
        )
        == 1
    )


def test_aggregate_empty_history_or_tags(tmp_path):
    res = aggregate_taste_windows(str(tmp_path), reference_date=date(2026, 11, 27))
    assert res["windows"] == []
    assert res["tagged_artists"] == 0
    assert res["shifts"] == {
        "rising": [],
        "cooling": [],
        "rising_artists": [],
        "cooling_artists": [],
    }


def test_aggregate_and_render_full_windows_with_shifts_and_dedupe(tmp_path, monkeypatch):
    output_dir = str(tmp_path)
    _write_tags(
        output_dir,
        {
            "miles davis": {
                "name": "Miles Davis",
                "primary_genre": "Jazz",
                "subgenres": ["Modal Jazz", "Cool Jazz"],
                "moods": ["hypnotic", "warm"],
                "is_uploader": False,
                "source": "gemini",
            },
            "herbie hancock": {
                "name": "Herbie Hancock",
                "primary_genre": "Jazz",
                "subgenres": ["modal jazz", "Jazz Fusion"],
                "moods": ["hypnotic", "groovy"],
                "is_uploader": False,
                "source": "gemini",
            },
            "billy strings": {
                "name": "Billy Strings",
                "primary_genre": "Folk & Bluegrass",
                "subgenres": ["Bluegrass", "Jamgrass"],
                "moods": ["energetic", "acoustic"],
                "is_uploader": False,
                "source": "gemini",
            },
            "d'angelo": {
                "name": "D'Angelo",
                "primary_genre": "Soul & R&B",
                "subgenres": ["Neo-Soul"],
                "moods": ["warm"],
                "is_uploader": False,
                "source": "gemini",
            },
            "other artist": {
                "name": "Other Artist",
                "primary_genre": "Other",
                "subgenres": ["Experimental"],
                "moods": ["quirky"],
                "is_uploader": False,
                "source": "gemini",
            },
            "cercle": {
                "name": "Cercle",
                "primary_genre": "Uploader / Channel",
                "subgenres": ["DJ Set"],
                "moods": ["energetic"],
                "is_uploader": True,
                "source": "gemini",
            },
            "unmatched artist": {
                "name": "Unmatched Artist",
                "primary_genre": "Other",
                "subgenres": [],
                "moods": [],
                "is_uploader": False,
                "source": "unmatched",
            },
        },
    )

    rows: list[dict[str, str]] = []
    # Recent 14d (Nov 20-27): heavy Jazz (rising), 1 collab track (dedupe), smart-quote D'Angelo, uploader, untagged, unmatched
    for idx in range(5):
        rows.append(
            {
                "videoId": f"j{idx}",
                "title": f"Jazz {idx}",
                "artists": "Miles Davis",
                "duration_seconds": "300",
                "played_at": "2026-11-25T12:00:00Z",
            }
        )
    # Collab track with Miles Davis & Herbie Hancock -> counts as 1 Jazz play and 1 Modal Jazz play
    rows.append(
        {
            "videoId": "collab1",
            "title": "Collab",
            "artists": "Miles Davis, Herbie Hancock",
            "duration_seconds": "360",
            "played_at": "2026-11-26T12:00:00Z",
        }
    )
    # Smart apostrophe matches d'angelo via _normalize_artist_key (below 3-play threshold in 14d -> filtered)
    rows.append(
        {
            "videoId": "da1",
            "title": "Soul Cut",
            "artists": "D\u2019Angelo",
            "duration_seconds": "240",
            "played_at": "2026-11-26T14:00:00Z",
        }
    )
    # Uploader, unmatched, untagged, and primary_genre=Other
    rows.extend(
        [
            {
                "videoId": "up1",
                "title": "Live Set",
                "artists": "Cercle",
                "duration_seconds": "3600",
                "played_at": "2026-11-26T15:00:00Z",
            },
            {
                "videoId": "um1",
                "title": "Unknown",
                "artists": "Unmatched Artist",
                "duration_seconds": "180",
                "played_at": "2026-11-26T16:00:00Z",
            },
            {
                "videoId": "ut1",
                "title": "Brand New",
                "artists": "Untagged Band",
                "duration_seconds": "200",
                "played_at": "2026-11-26T17:00:00Z",
            },
            {
                "videoId": "ot1",
                "title": "Weird Cut",
                "artists": "Other Artist",
                "duration_seconds": "200",
                "played_at": "2026-11-26T18:00:00Z",
            },
        ]
    )

    # Older 90d/180d (July 2026): heavy Folk & Bluegrass (so Bluegrass cools in 14d vs 180d)
    for idx in range(20):
        rows.append(
            {
                "videoId": f"bg{idx}",
                "title": f"Picker {idx}",
                "artists": "Billy Strings",
                "duration_seconds": "240",
                "played_at": "2026-07-15T12:00:00Z",
            }
        )

    _write_history(output_dir, rows)

    summary = aggregate_taste_windows(output_dir, reference_date=date(2026, 11, 27))
    # Default volume guard: this tiny fixture is too sparse to headline any shifts
    assert summary["shifts"] == {
        "rising": [],
        "cooling": [],
        "rising_artists": [],
        "cooling_artists": [],
    }

    monkeypatch.setattr("src.reports.taste.SHIFT_MIN_RECENT_PLAYS", 5)
    monkeypatch.setattr("src.reports.taste.SHIFT_MIN_BASELINE_PLAYS", 20)
    summary = aggregate_taste_windows(output_dir, reference_date=date(2026, 11, 27))
    assert summary["tagged_artists"] == 5
    assert len(summary["windows"]) == 4

    w14 = summary["windows"][0]
    assert w14["key"] == "14d"
    assert w14["total_plays"] == 11
    assert w14["tagged_plays"] == 8
    assert w14["uploader_plays"] == 1
    assert w14["untagged_plays"] == 2
    assert w14["artist_plays"] == 10
    assert w14["unique_artists"] == 6

    artists_14 = {a["label"]: a for a in w14["dimensions"]["artists"]["items"]}
    assert list(artists_14.keys()) == ["Miles Davis"]
    assert artists_14["Miles Davis"]["plays"] == 6
    assert artists_14["Miles Davis"]["track_count"] == 6
    assert artists_14["Miles Davis"]["genre"] == "Jazz"
    assert artists_14["Miles Davis"]["delta_vs_180d"] > 0
    assert "Cercle" not in artists_14

    # Jazz had 5 solo + 1 collab = 6 plays (not 7)
    genres_14 = {g["label"]: g for g in w14["dimensions"]["genres"]["items"]}
    assert genres_14["Jazz"]["plays"] == 6
    assert genres_14["Jazz"]["artist_count"] == 2
    assert genres_14["Jazz"]["top_artists"] == ["Miles Davis", "Herbie Hancock"]
    assert genres_14["Jazz"]["delta_vs_180d"] > 0
    assert "Soul & R&B" not in genres_14  # filtered below 3 plays
    assert "Other" not in genres_14

    # Case-insensitive subgenre merge: "Modal Jazz" (5) + "modal jazz" (1) -> "Modal Jazz" (6)
    subgenres_14 = {sg["label"]: sg for sg in w14["dimensions"]["subgenres"]["items"]}
    assert subgenres_14["Modal Jazz"]["plays"] == 6

    # Shifts: Jazz / hypnotic rising, Folk & Bluegrass / energetic cooling, plus artist shifts
    rising_labels = [s["label"] for s in summary["shifts"]["rising"]]
    cooling_labels = [s["label"] for s in summary["shifts"]["cooling"]]
    rising_artist_labels = [s["label"] for s in summary["shifts"]["rising_artists"]]
    cooling_artist_labels = [s["label"] for s in summary["shifts"]["cooling_artists"]]
    assert "Jazz" in rising_labels
    assert "Folk & Bluegrass" in cooling_labels
    assert "Miles Davis" in rising_artist_labels
    assert "Billy Strings" in cooling_artist_labels

    # 180d has delta_vs_180d = None
    w180 = summary["windows"][3]
    assert w180["dimensions"]["genres"]["items"][0]["delta_vs_180d"] is None
    artists_180 = {a["label"]: a for a in w180["dimensions"]["artists"]["items"]}
    assert artists_180["Billy Strings"]["plays"] == 20
    assert artists_180["Billy Strings"]["delta_vs_180d"] is None

    md = render_taste_markdown(summary, updated_date="2026-11-27")
    assert "# 🎨 Taste Profile" in md
    assert "## ⚡ Shifting Now (Past 2 Weeks vs. 6-Month Baseline)" in md
    assert "- **Rising Artists:**" in md
    assert "- **Cooling Artists:**" in md
    assert "- **Rising:**" in md
    assert "- **Cooling:**" in md
    assert md.index("### Artists") < md.index("### Genres")
    assert "Top Artists — Past 2 Weeks" in md
    assert "xychart-beta horizontal" in md
    assert "<details>" in md
    assert "| Artist | Plays | Share | Δ vs. 6m | Hours | Tracks | Genre |" in md
    assert "| Artist | Plays | Share | Hours | Tracks | Genre |" in md
    assert "below 3 plays hidden" in md
    assert "| Genre | Plays | Share | Δ vs. 6m | Hours | Artists | Top Artists |" in md
    assert "| Genre | Plays | Share | Hours | Artists | Top Artists |" in md
    assert "below 2% / 3 plays hidden" in md


def test_render_empty_dimension_and_table_limit_summary(tmp_path):
    output_dir = str(tmp_path)
    _write_tags(
        output_dir,
        {
            "a1": {
                "primary_genre": "Jazz",
                "subgenres": ["Bebop"],
                "moods": ["warm"],
                "source": "gemini",
            },
            "a2": {
                "primary_genre": "Rock",
                "subgenres": ["Krautrock"],
                "moods": ["raw"],
                "source": "gemini",
            },
        },
    )
    rows = []
    # Only 2 plays in 14d (below min_plays=3 -> empty dimension fallback in 14d)
    rows.append(
        {
            "videoId": "v1",
            "title": "T1",
            "artists": "a1",
            "duration_seconds": "180",
            "played_at": "2026-11-27T10:00:00Z",
        }
    )
    rows.append(
        {
            "videoId": "v2",
            "title": "T2",
            "artists": "a2",
            "duration_seconds": "180",
            "played_at": "2026-11-27T11:00:00Z",
        }
    )
    # 4 plays each in 90d so both qualify, then table_limit=1 triggers "top 1 of 2 qualifying"
    for i in range(4):
        rows.append(
            {
                "videoId": f"old1_{i}",
                "title": "O1",
                "artists": "a1",
                "duration_seconds": "180",
                "played_at": "2026-10-01T10:00:00Z",
            }
        )
        rows.append(
            {
                "videoId": f"old2_{i}",
                "title": "O2",
                "artists": "a2",
                "duration_seconds": "180",
                "played_at": "2026-10-01T11:00:00Z",
            }
        )
    _write_history(output_dir, rows)

    summary = aggregate_taste_windows(
        output_dir,
        reference_date=date(2026, 11, 27),
        table_limit=1,
    )
    md = render_taste_markdown(summary, updated_date="2026-11-27")
    assert "No artists met the signal threshold" in md
    assert "Artists Breakdown (top 1 of 2 qualifying" in md
    assert "No genres met the signal threshold" in md
    assert "top 1 of 2 qualifying" in md


def test_sync_taste_and_cli(tmp_path, capsys, monkeypatch):
    output_dir = str(tmp_path)

    # Empty dir skips cleanly
    skip_res = run_taste_cli(["--output-dir", output_dir])
    assert skip_res == {"updated": False, "tagged_artists": 0, "windows_rendered": 0}
    assert "Taste profile skipped" in capsys.readouterr().out
    assert not os.path.exists(os.path.join(output_dir, "TASTE.md"))

    # Populate minimal valid data
    _write_tags(
        output_dir,
        {
            "miles davis": {
                "primary_genre": "Jazz",
                "subgenres": ["Modal Jazz"],
                "moods": ["hypnotic"],
                "is_uploader": False,
                "source": "gemini",
            }
        },
    )
    _write_history(
        output_dir,
        [
            {
                "videoId": f"v{i}",
                "title": f"Song {i}",
                "artists": "Miles Davis",
                "duration_seconds": "300",
                "played_at": "2026-11-27T10:00:00Z",
            }
            for i in range(4)
        ],
    )

    # First sync writes TASTE.md; Updated stamp is anchored to the last history date
    res1 = sync_taste(output_dir=output_dir)
    assert res1 == {"updated": True, "tagged_artists": 1, "windows_rendered": 4}
    assert os.path.isfile(os.path.join(output_dir, "TASTE.md"))

    # Second identical sync is idempotent
    # Second sync on a later wall-clock day is byte-identical (no spurious main-output commit)
    class _LaterDay(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 12, 0, 0, tzinfo=tz or UTC)

    monkeypatch.setattr("src.reports.taste.datetime", _LaterDay)
    res2 = sync_taste(output_dir=output_dir)
    with open(os.path.join(output_dir, "TASTE.md"), encoding="utf-8") as f:
        assert "Updated: 2026-11-27" in f.read()
    assert res2 == {"updated": False, "tagged_artists": 1, "windows_rendered": 4}

    # CLI updated then unchanged messages
    os.remove(os.path.join(output_dir, "TASTE.md"))
    cli_res1 = run_taste_cli(["--output-dir", output_dir])
    assert cli_res1["updated"] is True
    assert "Taste profile updated" in capsys.readouterr().out

    cli_res2 = run_taste_cli(["--output-dir", output_dir])
    assert cli_res2["updated"] is False
    assert "Taste profile unchanged" in capsys.readouterr().out


def test_shifts_exclude_one_play_flukes(tmp_path, monkeypatch):
    monkeypatch.setattr("src.reports.taste.SHIFT_MIN_RECENT_PLAYS", 5)
    monkeypatch.setattr("src.reports.taste.SHIFT_MIN_BASELINE_PLAYS", 5)
    output_dir = str(tmp_path)
    _write_tags(
        output_dir,
        {
            "steady": {"primary_genre": "Jazz", "subgenres": ["Bebop"], "moods": ["warm"]},
            "fluke": {"primary_genre": "Metal", "subgenres": ["Doom"], "moods": ["raw"]},
        },
    )

    def row(vid, artist, day):
        return {
            "videoId": vid,
            "title": vid,
            "artists": artist,
            "duration_seconds": "200",
            "played_at": f"{day}T10:00:00Z",
        }

    rows = [row(f"s{i}", "steady", "2026-11-26") for i in range(9)]
    rows.append(row("f0", "fluke", "2026-11-26"))  # 1 play = 10% share in 14d, below 3-play floor
    rows += [row(f"o{i}", "steady", "2026-08-01") for i in range(40)]
    _write_history(output_dir, rows)

    summary = aggregate_taste_windows(output_dir, reference_date=date(2026, 11, 27))
    rising = [s["label"] for s in summary["shifts"]["rising"]]
    rising_artists = [s["label"] for s in summary["shifts"]["rising_artists"]]
    assert "Metal" not in rising
    assert "raw" not in rising
    assert "fluke" not in rising_artists


def test_artists_high_volume_untagged_and_track_fallbacks(tmp_path):
    output_dir = str(tmp_path)
    _write_tags(
        output_dir,
        {
            "mainstay": {
                "name": "Mainstay",
                "primary_genre": "Jazz",
                "subgenres": ["Bebop"],
                "moods": ["warm"],
                "is_uploader": False,
                "source": "gemini",
            },
            "other tagged": {
                "name": "Other Tagged",
                "primary_genre": "Other",
                "subgenres": [],
                "moods": [],
                "is_uploader": False,
                "source": "gemini",
            },
            "taper channel": {
                "name": "Taper Channel",
                "primary_genre": "Uploader / Channel",
                "subgenres": [],
                "moods": [],
                "is_uploader": True,
                "source": "gemini",
            },
        },
    )

    rows = [
        {
            "videoId": f"m{i}",
            "title": f"Mainstay {i}",
            "artists": "Mainstay",
            "duration_seconds": "180",
            "played_at": "2026-11-26T10:00:00Z",
        }
        for i in range(200)
    ]
    # 3 plays = ~1.4% share (< 2% genre cutoff, but clears artist_min_plays=3)
    rows.extend(
        {
            "videoId": f"u{i}",
            "title": f"Fresh {i}",
            "artists": "Brand New Discovery",
            "duration_seconds": "200",
            "played_at": "2026-11-26T12:00:00Z",
        }
        for i in range(3)
    )
    # 3 plays with empty videoId falling back to title, plus one row with both empty
    rows.extend(
        [
            {
                "videoId": "",
                "title": "Untitled Jam",
                "artists": "Other Tagged",
                "duration_seconds": "240",
                "played_at": "2026-11-26T13:00:00Z",
            },
            {
                "videoId": "",
                "title": "untitled jam",
                "artists": "Other Tagged",
                "duration_seconds": "240",
                "played_at": "2026-11-26T13:10:00Z",
            },
            {
                "videoId": "",
                "title": "",
                "artists": "Other Tagged",
                "duration_seconds": "240",
                "played_at": "2026-11-26T13:20:00Z",
            },
        ]
    )
    # Uploader plays should be excluded from artist_plays and artists list
    rows.extend(
        {
            "videoId": f"up{i}",
            "title": f"Live Set {i}",
            "artists": "Taper Channel",
            "duration_seconds": "3600",
            "played_at": "2026-11-26T14:00:00Z",
        }
        for i in range(5)
    )
    _write_history(output_dir, rows)

    summary = aggregate_taste_windows(output_dir, reference_date=date(2026, 11, 27))
    w14 = summary["windows"][0]
    assert w14["artist_plays"] == 206
    assert w14["uploader_plays"] == 5

    artists = {a["label"]: a for a in w14["dimensions"]["artists"]["items"]}
    assert "Taper Channel" not in artists
    assert artists["Brand New Discovery"]["plays"] == 3
    assert artists["Brand New Discovery"]["share_pct"] == 1.5
    assert artists["Brand New Discovery"]["genre"] == ""
    assert artists["Brand New Discovery"]["track_count"] == 3

    assert artists["Other Tagged"]["plays"] == 3
    assert artists["Other Tagged"]["genre"] == ""
    assert artists["Other Tagged"]["track_count"] == 1

    md = render_taste_markdown(summary, updated_date="2026-11-27")
    assert "| Brand New Discovery | 3 | 1.5% |" in md
    assert "| 3 | — |" in md
