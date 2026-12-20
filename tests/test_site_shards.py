"""Unit tests for src.site.shards."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path

import yaml

from src.site.shards import (
    build_artists_shard,
    build_changes_shard,
    build_heatmap,
    build_history_month_shards,
    build_meta_shard,
    build_radar_shard,
    build_taste_shard,
    render_issue_pages,
)


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)


def _write_yaml(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


def _seed_output(root: Path) -> Path:
    out = root / "output"
    hist_headers = [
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
    ]
    _write_csv(
        out / "history.csv",
        hist_headers,
        [
            [
                "Song A",
                "Bonobo",
                "Black Sands",
                "False",
                "LIKE",
                "3:00",
                "180",
                "vid1",
                "2026-12-19T00:00:00Z",
                "gh-10",
            ],
            [
                "Song A",
                "Bonobo",
                "Black Sands",
                "False",
                "INDIFFERENT",
                "3:00",
                "180",
                "vid1",
                "2026-12-19T00:00:00Z",
                "gh-10",
            ],
            [
                "Song B",
                "Plaid",
                "Rest Proof",
                "False",
                "INDIFFERENT",
                "4:00",
                "240",
                "vid2",
                "2026-12-18T00:00:00Z",
                "gh-9",
            ],
            [
                "Song C",
                " ",
                "Misc",
                "False",
                "INDIFFERENT",
                "2:00",
                "120",
                "",
                "2026-12-18T00:00:00Z",
                "gh-9",
            ],
        ],
    )
    _write_csv(
        out / "history" / "2026-12.csv",
        hist_headers,
        [
            [
                "Song A",
                "Bonobo",
                "Black Sands",
                "False",
                "LIKE",
                "3:00",
                "180",
                "vid1",
                "2026-12-19T00:00:00Z",
                "gh-10",
            ],
            [
                "Song B",
                "Plaid",
                "Rest Proof",
                "False",
                "INDIFFERENT",
                "4:00",
                "240",
                "vid2",
                "2026-12-18T00:00:00Z",
                "gh-9",
            ],
        ],
    )
    (out / "history" / "README.md").write_text("ignore", encoding="utf-8")
    _write_csv(
        out / "liked_songs.csv",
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
            [
                "Song A",
                "Bonobo",
                "Black Sands",
                "3:00",
                "180",
                "vid1",
                "2026-12-19T10:00:00Z",
                "gh-10",
            ],
            ["Bad Date", "Bonobo", "X", "1:00", "60", "vidX", "", "gh-10"],
            ["Song Z", " ", "X", "1:00", "60", "vidZ", "2026-12-17T00:00:00Z", "gh-8"],
        ],
    )
    _write_csv(
        out / "home" / "albums_for_you.csv",
        [
            "id",
            "type",
            "title",
            "artists",
            "description",
            "first_seen",
            "last_seen",
            "times_recommended",
            "latest_position",
        ],
        [
            [
                "MPRE1",
                "Album",
                "Digging",
                "Plaid",
                "",
                "2026-12-19T00:00:00Z",
                "2026-12-19T00:00:00Z",
                "2",
                "1",
            ],
            [
                "MPRE2",
                "Album",
                "Old Rec",
                "Bonobo",
                "",
                "2026-11-01T00:00:00Z",
                "2026-11-01T00:00:00Z",
                "bad",
                "bad",
            ],
            ["MPRE3", "Album", "No Date", "Plaid", "", "", "", "1", "3"],
        ],
    )
    (out / "home" / "notes.txt").write_text("ignore", encoding="utf-8")
    _write_csv(
        out / "mixes" / "discover_mix.csv",
        [
            "videoId",
            "title",
            "artists",
            "album",
            "duration",
            "duration_seconds",
            "first_seen",
            "last_seen",
            "times_recommended",
            "latest_position",
        ],
        [
            [
                "vid2",
                "Song B",
                "Plaid",
                "Rest Proof",
                "4:00",
                "240",
                "2026-12-19T00:00:00Z",
                "2026-12-19T00:00:00Z",
                "1",
                "2",
            ],
        ],
    )
    _write_yaml(
        out / "meta" / "artist_tags.yaml",
        {
            "artists": {
                "bonobo": {
                    "name": "Bonobo",
                    "primary_genre": "Electronic",
                    "subgenres": ["Downtempo"],
                    "moods": ["warm"],
                    "era": "2000s",
                    "country": "GB",
                }
            }
        },
    )
    _write_yaml(
        out / "meta" / "discovery.yaml",
        {
            "meta": {"schema_version": 1},
            "radar_picks": {},
            "hits": {
                "vid1": {
                    "title": "Song A",
                    "artist": "Bonobo",
                    "tier": "radar",
                    "source": "daily_radar",
                    "pitched_date": "2026-12-18",
                    "first_played_date": "2026-12-19",
                    "liked_date": "2026-12-19",
                    "same_day": False,
                    "url": "https://music.youtube.com/watch?v=vid1",
                },
                "vid2": {
                    "title": "Song B",
                    "artist": "Plaid",
                    "tier": "shelf",
                    "source": "discover_mix",
                    "pitched_date": "2026-12-17",
                    "first_played_date": "2026-12-18",
                    "liked_date": "",
                    "same_day": False,
                    "url": "https://music.youtube.com/watch?v=vid2",
                },
                "bad": "skip-me",
            },
            "badges": {
                "same_day_spin": {
                    "title": "🎯 Same-Day Spin",
                    "count": 2,
                    "first_date": "2026-12-10",
                    "latest_date": "2026-12-19",
                    "latest_detail": "Song A — Bonobo",
                    "events": [
                        {"date": "2026-12-19", "detail": "Song A — Bonobo"},
                        {"date": "", "detail": "No date"},
                        "not-a-dict",
                    ],
                },
                "invalid": "skip-me",
            },
        },
    )
    _write_yaml(
        out / "meta" / "milestones.yaml",
        {
            "meta": {"schema_version": 1},
            "records": {
                "longest_streak_days": 5,
                "peak_day_plays": 10,
                "peak_day_date": "2026-12-19",
            },
            "unlocked": {
                "a": {
                    "category": "artist_plays",
                    "entity": "Bonobo",
                    "threshold": 10,
                    "date": "2026-12-19",
                },
                "a_prev_day": {
                    "category": "artist_plays",
                    "entity": "Bonobo",
                    "threshold": 5,
                    "date": "2026-12-18",
                },
                "a2": {
                    "category": "artist_plays",
                    "entity": "Bonobo",
                    "threshold": 25,
                    "date": "2026-12-19",
                },
                "b": {"category": "artist_plays", "entity": "Plaid", "threshold": 5, "date": ""},
                "c": "skip-me",
            },
        },
    )
    _write_yaml(
        out / "meta" / "reports.yaml",
        {
            "playlist": {
                "url": "https://music.youtube.com/playlist?list=PL123",
                "track_count": 42,
                "updated_period": "2026-12-19",
                "description": "Radar picks",
            }
        },
    )
    (out / "reports").mkdir(parents=True, exist_ok=True)
    (out / "reports" / "daily.md").write_text("# Daily\n\nHello **world**.", encoding="utf-8")
    arch = out / "reports" / "archive" / "daily" / "2026"
    arch.mkdir(parents=True, exist_ok=True)
    (arch / "2026-12-18.md").write_text("# Older", encoding="utf-8")
    (arch / "ignore.txt").write_text("x", encoding="utf-8")
    (arch / "latest.md").write_text("dup", encoding="utf-8")
    (out / "reports" / "archive" / "daily" / "stray_file.txt").write_text("x", encoding="utf-8")
    return out


class TestSiteShards:
    def test_heatmap_and_meta_shard(self, tmp_path: Path) -> None:
        out = _seed_output(tmp_path)
        assert build_heatmap(str(tmp_path / "empty")) == []

        heatmap = build_heatmap(str(out), days=3)
        assert len(heatmap) == 3
        assert heatmap[-1] == {"date": "2026-12-19", "count": 2}
        assert heatmap[-2] == {"date": "2026-12-18", "count": 2}

        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        meta = build_meta_shard(
            str(out), ["2026-11", "2026-12"], {"daily": []}, heatmap, {"total_plays": 4}, now=now
        )
        assert meta["generated_at"] == "2026-12-19T12:00:00Z"
        assert meta["history_months"] == ["2026-12", "2026-11"]
        assert meta["playlist"]["track_count"] == 42

        # Corrupted YAML & non-dict YAML fall back to {}
        bad_meta = tmp_path / "bad_meta"
        (bad_meta / "meta").mkdir(parents=True)
        (bad_meta / "meta" / "reports.yaml").write_text(": [unclosed", encoding="utf-8")
        assert build_meta_shard(str(bad_meta), [], {}, [], {})["playlist"] == {}
        assert build_meta_shard(str(tmp_path / "missing"), [], {}, [], {})["playlist"] == {}

    def test_changes_shard_collapses_days_without_run_id(self, tmp_path: Path) -> None:
        out = _seed_output(tmp_path)
        # Mood supermix must be excluded from Changes entirely.
        _write_csv(
            out / "mixes" / "my_supermix.csv",
            [
                "videoId",
                "title",
                "artists",
                "album",
                "duration",
                "duration_seconds",
                "first_seen",
                "last_seen",
                "times_recommended",
                "latest_position",
            ],
            [
                [
                    "super1",
                    "Super Track",
                    "Mystery",
                    "A",
                    "3:00",
                    "180",
                    "2026-12-19T00:00:00Z",
                    "2026-12-19T00:00:00Z",
                    "1",
                    "1",
                ]
            ],
        )
        # Other home shelf: duplicate vid2 (deduped into discover_mix) + brand-new artist + bad pos.
        _write_csv(
            out / "home" / "live_performances.csv",
            [
                "id",
                "type",
                "title",
                "artists",
                "description",
                "first_seen",
                "last_seen",
                "times_recommended",
                "latest_position",
            ],
            [
                [
                    "vid2",
                    "Song",
                    "Song B",
                    "Plaid",
                    "",
                    "2026-12-19T00:00:00Z",
                    "2026-12-19T00:00:00Z",
                    "1",
                    "1",
                ],
                [
                    "live_new",
                    "Video",
                    "Late Set",
                    "Brand New Trio",
                    "",
                    "2026-12-19T00:00:00Z",
                    "2026-12-19T00:00:00Z",
                    "1",
                    "bad",
                ],
                [
                    "live_first",
                    "Video",
                    "Opening Jam",
                    "Plaid",
                    "",
                    "2026-12-19T00:00:00Z",
                    "2026-12-19T00:00:00Z",
                    "1",
                    "1",
                ],
            ],
        )

        data = build_changes_shard(str(out), max_days=14)
        assert data["days"][0]["date"] == "2026-12-19"
        day0 = data["days"][0]
        assert day0["play_count"] == 2
        assert day0["plays"][0]["count"] == 2
        assert "run_id" not in day0["plays"][0]
        assert len(day0["likes"]) == 1
        assert "new_recs" not in day0
        assert day0["core_rec_count"] == 2
        assert day0["other_rec_count"] == 2
        assert [s["slug"] for s in day0["core_rec_shelves"]] == [
            "albums_for_you",
            "discover_mix",
        ]
        # vid2 kept under higher-priority discover_mix with extra_shelves=1
        dm_item = day0["core_rec_shelves"][1]["items"][0]
        assert dm_item["id"] == "vid2"
        assert dm_item["extra_shelves"] == 1
        assert dm_item["new_artist"] is False
        # other shelf sorted by latest_position ascending; Brand New Trio flagged new_artist
        other_items = day0["other_rec_shelves"][0]["items"]
        assert [it["id"] for it in other_items] == ["live_first", "live_new"]
        assert other_items[1]["new_artist"] is True
        assert other_items[0]["new_artist"] is False
        assert len(day0["milestones"]) == 1
        assert day0["milestones"][0]["threshold"] == 25
        assert len(day0["badges"]) == 1

    def test_history_month_shards_with_discovery_tiers(self, tmp_path: Path) -> None:
        out = _seed_output(tmp_path)
        assert build_history_month_shards(str(tmp_path / "empty")) == {}

        disc = {"hits": {"vid1": {"tier": "radar"}, "vid2": {"tier": "shelf"}, "bad": "skip"}}
        shards = build_history_month_shards(str(out), discovery=disc)
        assert list(shards.keys()) == ["2026-12"]
        dec = shards["2026-12"]
        assert dec["count"] == 2
        assert dec["total_seconds"] == 420
        assert dec["plays"][0]["discovery_tier"] == 2
        assert dec["plays"][1]["discovery_tier"] == 1
        assert "run_id" not in dec["plays"][0]

        shards_no_disc = build_history_month_shards(str(out))
        assert "discovery_tier" not in shards_no_disc["2026-12"]["plays"][0]

    def test_radar_shard(self, tmp_path: Path) -> None:
        out = _seed_output(tmp_path)
        _write_csv(
            out / "home" / "ancient_shelf.csv",
            [
                "id",
                "type",
                "title",
                "artists",
                "description",
                "first_seen",
                "last_seen",
                "times_recommended",
                "latest_position",
            ],
            [
                [
                    "OLD1",
                    "Album",
                    "Old Album",
                    "Archive Artist",
                    "",
                    "2026-10-01T00:00:00Z",
                    "2026-10-02T00:00:00Z",
                    "1",
                    "1",
                ]
            ],
        )
        radar = build_radar_shard(str(out))
        assert radar["anchor_date"] == "2026-12-19"
        home_shelves = [s for s in radar["shelves"] if s["kind"] == "home"]
        assert [s["slug"] for s in home_shelves] == ["albums_for_you", "ancient_shelf"]
        home, stale = home_shelves
        assert home["new_count"] == 1
        assert home["last_updated"] == "2026-12-19"
        assert home["is_recent"] is True
        assert home["items"][0]["id"] == "MPRE1"
        assert stale["last_updated"] == "2026-10-02"
        assert stale["is_recent"] is False
        mix = next(s for s in radar["shelves"] if s["kind"] == "mix")
        assert mix["items"][0]["discovery_tier"] == 1
        assert len(radar["hits"]) == 2

    def test_taste_and_artists_shards(self, tmp_path: Path) -> None:
        from datetime import date as dt_date
        from unittest.mock import patch

        from src.site.shards import _json_safe

        assert _json_safe({"d": dt_date(2026, 12, 19), "l": [1]}) == {
            "d": "2026-12-19",
            "l": [1],
        }

        out = _seed_output(tmp_path)
        taste = build_taste_shard(str(out))
        assert len(taste["windows"]) == 4
        assert taste["records"]["longest_streak_days"] == 5
        assert taste["milestones"]["total"] == 4
        assert len(taste["milestones"]["recent"]) == 2
        assert taste["milestones"]["recent"][0]["threshold"] == 25
        assert taste["badges"][0]["count"] == 2

        artists = build_artists_shard(str(out))["artists"]
        bonobo = next(a for a in artists if a["name"] == "Bonobo")
        assert bonobo["plays"] == 2
        assert bonobo["likes"] == 2
        assert bonobo["genre"] == "Electronic"
        assert bonobo["shelves"] == ["Albums For You"]

        with patch("src.site.shards.normalize_artist_key", return_value=""):
            assert build_artists_shard(str(out))["artists"] == []

    def test_render_issue_pages(self, tmp_path: Path) -> None:
        out = _seed_output(tmp_path)
        issues_dir = tmp_path / "issues"
        index = render_issue_pages(str(out), str(issues_dir))
        assert [e["period"] for e in index["daily"]] == ["latest", "2026-12-18"]
        assert "<strong>world</strong>" in (issues_dir / "daily" / "latest.html").read_text(
            encoding="utf-8"
        )
        assert index["weekly"] == []
