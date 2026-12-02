"""Tests for PostSyncContext caching and shared post-sync pipeline deduplication."""

import csv
import os
from collections import Counter
from datetime import UTC, date, datetime
from unittest.mock import patch

import yaml

from src.reports import (
    aggregator,
    artist_tags,
    candidates,
    charts,
    context,
    discovery,
    milestones,
    rotator,
    taste,
    telemetry,
)
from src.reports.context import PostSyncContext


def _write_csv(path: str, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def _seed_output_dir(output_dir: str) -> None:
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
                "title": "New Spin",
                "artists": "Herbie Hancock",
                "album": "Head Hunters",
                "inLibrary": "True",
                "likeStatus": "LIKE",
                "duration": "4:00",
                "duration_seconds": "240",
                "videoId": "vid_new",
                "played_at": "2026-11-29T00:00:00Z",
                "run_id": "r3",
            },
            {
                "title": "October Spin",
                "artists": "Miles Davis",
                "album": "Kind of Blue",
                "inLibrary": "True",
                "likeStatus": "LIKE",
                "duration": "4:00",
                "duration_seconds": "240",
                "videoId": "vid_oct",
                "played_at": "2026-10-15T00:00:00Z",
                "run_id": "r2",
            },
            {
                "title": "Old Favorite",
                "artists": "Miles Davis",
                "album": "Kind of Blue",
                "inLibrary": "True",
                "likeStatus": "LIKE",
                "duration": "5:00",
                "duration_seconds": "300",
                "videoId": "vid_old",
                "played_at": "2026-08-01T00:00:00Z",
                "run_id": "r1",
            },
        ],
    )
    _write_csv(
        os.path.join(output_dir, "liked_songs.csv"),
        ["title", "artists", "album", "duration", "duration_seconds", "videoId", "liked_at"],
        [
            {
                "title": "Forgotten Cut",
                "artists": "Miles Davis",
                "album": "Kind of Blue",
                "duration": "5:00",
                "duration_seconds": "300",
                "videoId": "vid_forg",
                "liked_at": "2026-06-01T00:00:00Z",
            }
        ],
    )
    _write_csv(
        os.path.join(output_dir, "home/quick_picks.csv"),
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
            {
                "id": "vid_pick",
                "type": "Song",
                "title": "Fresh Pick",
                "artists": "Grant Green",
                "first_seen": "2026-11-29T00:00:00Z",
                "last_seen": "2026-11-29T00:00:00Z",
                "times_recommended": "1",
                "latest_position": "1",
            }
        ],
    )
    _write_csv(
        os.path.join(output_dir, "home/albums_for_you.csv"),
        ["id", "type", "title", "artists"],
        [{"id": "MPREb_alb", "type": "Album", "title": "Idle Moments", "artists": "Grant Green"}],
    )
    _write_csv(
        os.path.join(output_dir, "home/long_listens.csv"),
        ["id", "type", "title", "artists"],
        [{"id": "vid_set", "type": "Video", "title": "Live Set", "artists": "Grant Green"}],
    )
    _write_csv(
        os.path.join(output_dir, "home/forgotten_favorites.csv"),
        ["id", "type", "title", "artists"],
        [{"id": "vid_ff", "type": "Song", "title": "Buried Gem", "artists": "Grant Green"}],
    )
    _write_csv(
        os.path.join(output_dir, "mixes/archive_mix.csv"),
        ["videoId", "title", "artists"],
        [{"videoId": "vid_arch", "title": "Archive Cut", "artists": "Grant Green"}],
    )
    meta_dir = os.path.join(output_dir, "meta")
    os.makedirs(meta_dir, exist_ok=True)
    with open(os.path.join(meta_dir, "artist_tags.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(
            {
                "meta": {
                    "schema_version": 1,
                    "updated_at": "2026-11-29T00:00:00Z",
                    "total_tagged": 1,
                },
                "artists": {
                    "miles davis": {
                        "name": "Miles Davis",
                        "primary_genre": "Jazz",
                        "subgenres": ["Modal Jazz"],
                        "era": "1950s",
                        "country": "US",
                        "moods": ["cool"],
                        "is_uploader": False,
                        "source": "gemini",
                    }
                },
            },
            f,
        )


def test_post_sync_context_lazy_caching_and_tag_invalidation(tmp_path, monkeypatch):
    output_dir = str(tmp_path)
    _seed_output_dir(output_dir)

    csv_reads: Counter[str] = Counter()
    tag_loads = 0
    orig_read_csv = telemetry.read_csv_rows
    orig_load_tags = artist_tags.load_artist_tags_map

    def spy_read_csv(filepath: str) -> list[dict[str, str]]:
        csv_reads[os.path.relpath(filepath, output_dir)] += 1
        return orig_read_csv(filepath)

    def spy_load_tags(out_dir: str) -> dict:
        nonlocal tag_loads
        tag_loads += 1
        return orig_load_tags(out_dir)

    monkeypatch.setattr(context, "read_csv_rows", spy_read_csv)
    monkeypatch.setattr(context, "load_artist_tags_map", spy_load_tags)

    ctx = PostSyncContext(output_dir)
    assert sum(csv_reads.values()) == 0
    assert tag_loads == 0

    assert len(ctx.history_rows) == 3
    assert len(ctx.history_rows) == 3
    assert len(ctx.parsed_history) == 3
    assert len(ctx.parsed_history) == 3
    assert csv_reads["history.csv"] == 1

    assert len(ctx.liked_rows) == 1
    assert len(ctx.liked_rows) == 1
    assert csv_reads["liked_songs.csv"] == 1

    assert len(ctx.get_shelf_rows("home/quick_picks.csv")) == 1
    assert len(ctx.get_shelf_rows("home/quick_picks.csv")) == 1
    assert csv_reads["home/quick_picks.csv"] == 1

    assert "miles davis" in ctx.tags_map
    assert "miles davis" in ctx.tags_map
    assert tag_loads == 1

    ctx.invalidate_tags()
    assert "miles davis" in ctx.tags_map
    assert tag_loads == 2


def test_shared_post_sync_context_deduplicates_reads_end_to_end(tmp_path, monkeypatch):
    output_dir = str(tmp_path)
    _seed_output_dir(output_dir)

    csv_reads: Counter[str] = Counter()
    orig_read_csv = telemetry.read_csv_rows

    def spy_read_csv(filepath: str) -> list[dict[str, str]]:
        csv_reads[os.path.relpath(filepath, output_dir)] += 1
        return orig_read_csv(filepath)

    for mod in (
        context,
        telemetry,
        artist_tags,
        discovery,
        milestones,
        candidates,
        aggregator,
    ):
        monkeypatch.setattr(mod, "read_csv_rows", spy_read_csv)

    monkeypatch.setattr(
        artist_tags,
        "fetch_artist_tags_batch",
        lambda names, api_key="": [
            {
                "name": n,
                "primary_genre": "Jazz",
                "subgenres": ["Jazz Fusion"],
                "era": "1970s",
                "country": "US",
                "moods": ["groovy"],
                "is_uploader": False,
            }
            for n in names
        ],
    )

    shared_ctx = PostSyncContext(output_dir)

    enrich_res = artist_tags.enrich_artist_tags(
        output_dir=output_dir,
        min_plays=1,
        api_key="test-key",
        delay_seconds=0,
        shared_context=shared_ctx,
    )
    assert enrich_res["tagged"] == 1
    assert "herbie hancock" in shared_ctx.tags_map

    taste_res = taste.sync_taste(output_dir=output_dir, shared_context=shared_ctx)
    assert taste_res["updated"] is True

    disc_res = discovery.sync_discovery(
        output_dir=output_dir,
        reference_date=date(2026, 11, 29),
        shared_context=shared_ctx,
    )
    assert "changed" in disc_res

    ms_res = milestones.sync_milestones(
        output_dir=output_dir,
        reference_date=date(2026, 11, 29),
        shared_context=shared_ctx,
    )
    assert ms_res["total_unlocked"] >= 0

    with patch("src.reports.rotator.generate_report", return_value="# Report\n"):
        generated = rotator.run_reports(
            output_dir=output_dir,
            now_dt=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
            sync_playlist=False,
            shared_context=shared_ctx,
        )
    assert generated == ["daily", "weekly", "monthly"]

    assert csv_reads["history.csv"] == 1
    assert csv_reads["liked_songs.csv"] == 1
    assert csv_reads["home/quick_picks.csv"] == 1
    assert csv_reads["home/albums_for_you.csv"] == 1
    assert csv_reads["home/long_listens.csv"] == 1
    assert csv_reads["home/forgotten_favorites.csv"] == 1
    assert csv_reads["mixes/archive_mix.csv"] == 1


def test_assemble_report_context_all_history_and_shared_context(tmp_path):
    output_dir = str(tmp_path)
    _seed_output_dir(output_dir)

    explicit_history = [
        {
            "title": "New Spin",
            "artists": "Herbie Hancock",
            "album": "Head Hunters",
            "duration_seconds": "240",
            "videoId": "vid_new",
            "played_at": "2026-11-29T00:00:00Z",
        }
    ]
    ctx_explicit = aggregator.assemble_report_context(
        output_dir,
        "daily",
        date(2026, 11, 29),
        all_history=explicit_history,
        all_likes=[],
    )
    assert ctx_explicit["telemetry"]["total_tracks"] == 1

    shared_ctx = PostSyncContext(output_dir)
    ctx_shared = aggregator.assemble_report_context(
        output_dir,
        "weekly",
        date(2026, 11, 29),
        shared_context=shared_ctx,
    )
    assert ctx_shared["telemetry"]["total_tracks"] == 1
    assert len(ctx_shared["forgotten_candidates"]) == 3

    ctx_parsed = aggregator.assemble_report_context(
        output_dir,
        "daily",
        date(2026, 11, 29),
        parsed_rows=[(date(2026, 11, 29), explicit_history[0])],
        all_likes=[],
    )
    assert ctx_parsed["telemetry"]["total_tracks"] == 1


def test_build_readme_charts_markdown_caches_overlapping_partitions(tmp_path, monkeypatch):
    output_dir = str(tmp_path)
    hist_dir = os.path.join(output_dir, "history")
    _write_csv(
        os.path.join(hist_dir, "2026-11.csv"),
        ["title", "artists", "album", "duration_seconds", "videoId", "played_at"],
        [
            {
                "title": "A",
                "artists": "Artist",
                "album": "Alb",
                "duration_seconds": "300",
                "videoId": "v1",
                "played_at": "2026-11-28T00:00:00Z",
            }
        ],
    )
    _write_csv(
        os.path.join(hist_dir, "2026-12.csv"),
        ["title", "artists", "album", "duration_seconds", "videoId", "played_at"],
        [
            {
                "title": "B",
                "artists": "Artist",
                "album": "Alb",
                "duration_seconds": "300",
                "videoId": "v2",
                "played_at": "2026-12-01T00:00:00Z",
            }
        ],
    )

    partition_reads: Counter[str] = Counter()
    orig_read_csv = charts.read_csv_rows

    def spy_read_csv(filepath: str) -> list[dict[str, str]]:
        partition_reads[os.path.basename(filepath)] += 1
        return orig_read_csv(filepath)

    monkeypatch.setattr(charts, "read_csv_rows", spy_read_csv)
    md = charts.build_readme_charts_markdown(
        output_dir, weeks=24, min_year=2026, end_date=date(2026, 12, 1)
    )
    assert "Monthly Trend" in md
    assert partition_reads["2026-11.csv"] == 1
    assert partition_reads["2026-12.csv"] == 1


def test_run_milestones_cli_shares_post_sync_context(tmp_path, monkeypatch):
    seen_contexts: list[PostSyncContext] = []

    def fake_sync_discovery(**kwargs):
        seen_contexts.append(kwargs["shared_context"])
        return {"changed": False, "new_hits": 0, "new_badges": 0}

    def fake_sync_milestones(**kwargs):
        seen_contexts.append(kwargs["shared_context"])
        return {"newly_unlocked": 0, "total_unlocked": 0, "obsessions_count": 0}

    monkeypatch.setattr(milestones, "sync_discovery", fake_sync_discovery)
    monkeypatch.setattr(milestones, "sync_milestones", fake_sync_milestones)

    milestones.run_milestones_cli(["--output-dir", str(tmp_path)])
    assert len(seen_contexts) == 2
    assert isinstance(seen_contexts[0], PostSyncContext)
    assert seen_contexts[0] is seen_contexts[1]


def test_aggregate_taste_windows_handles_date_inversions(tmp_path):
    tags_map = {
        "miles davis": {
            "name": "Miles Davis",
            "primary_genre": "Jazz",
            "subgenres": ["Modal Jazz"],
            "moods": ["cool"],
            "is_uploader": False,
            "source": "gemini",
        }
    }
    row = {"videoId": "v1", "title": "So What", "artists": "Miles Davis", "duration_seconds": "300"}
    # Deliberate date inversions (e.g., 2026-11-21 before 2026-11-20 and 2026-06-10 before 2026-06-05)
    parsed_rows = [
        (date(2025, 1, 1), row),
        (date(2026, 6, 10), row),
        (date(2026, 6, 5), row),
        (date(2026, 11, 21), row),
        (date(2026, 11, 20), row),
        (date(2026, 11, 29), row),
    ]
    summary = taste.aggregate_taste_windows(
        str(tmp_path),
        reference_date=date(2026, 11, 29),
        parsed_rows=parsed_rows,
        tags_map=tags_map,
    )
    counts_by_window = {w["key"]: w["total_plays"] for w in summary["windows"]}
    assert counts_by_window["14d"] == 3
    assert counts_by_window["180d"] == 5
