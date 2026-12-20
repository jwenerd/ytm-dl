"""Static site build orchestrator and CLI entry point."""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import shutil
from typing import Any

from src.reports.artist_tags import load_artist_tags_map
from src.reports.discovery import read_discovery
from src.reports.milestones import read_milestones
from src.reports.telemetry import load_parsed_history, read_csv_rows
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

ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets")
STATIC_FILES = ("index.html", "styles.css", "app.js")


def _write_json(path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))


def build_site(output_dir: str = "output", site_dir: str = "_site") -> dict[str, Any]:
    """Builds the minimal editorial static site and JSON shards into `site_dir`."""
    data_dir = os.path.join(site_dir, "data")
    hist_out_dir = os.path.join(data_dir, "history")
    issues_dir = os.path.join(site_dir, "issues")

    if os.path.isdir(site_dir):
        shutil.rmtree(site_dir)
    os.makedirs(hist_out_dir, exist_ok=True)
    os.makedirs(issues_dir, exist_ok=True)

    parsed_rows = load_parsed_history(output_dir)
    tags_map = load_artist_tags_map(output_dir)
    discovery = read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    milestones = read_milestones(os.path.join(output_dir, "meta", "milestones.yaml"))

    changes = build_changes_shard(
        output_dir, parsed_rows=parsed_rows, discovery=discovery, milestones=milestones
    )
    history_shards = build_history_month_shards(output_dir, discovery=discovery)
    radar = build_radar_shard(output_dir, discovery=discovery)
    taste = build_taste_shard(
        output_dir,
        parsed_rows=parsed_rows,
        tags_map=tags_map,
        discovery=discovery,
        milestones=milestones,
    )
    artists = build_artists_shard(output_dir, parsed_rows=parsed_rows, tags_map=tags_map)
    issues = render_issue_pages(output_dir, issues_dir)
    heatmap = build_heatmap(output_dir, days=365, parsed_rows=parsed_rows)

    liked_count = 0
    liked_path = os.path.join(output_dir, "liked_songs.csv")
    if os.path.isfile(liked_path):
        liked_count = len(read_csv_rows(liked_path))

    counts = {
        "total_plays": len(parsed_rows),
        "total_likes": liked_count,
        "total_artists": len(artists["artists"]),
        "total_milestones": taste["milestones"]["total"],
        "total_radar_hits": len(radar["hits"]),
    }
    meta = build_meta_shard(output_dir, list(history_shards.keys()), issues, heatmap, counts)

    files_written = 0
    _write_json(os.path.join(data_dir, "meta.json"), meta)
    _write_json(os.path.join(data_dir, "changes.json"), changes)
    _write_json(os.path.join(data_dir, "radar.json"), radar)
    _write_json(os.path.join(data_dir, "taste.json"), taste)
    _write_json(os.path.join(data_dir, "artists.json"), artists)
    files_written += 5

    for month, shard in history_shards.items():
        _write_json(os.path.join(hist_out_dir, f"{month}.json"), shard)
        files_written += 1

    for name in STATIC_FILES:
        shutil.copy2(os.path.join(ASSETS_DIR, name), os.path.join(site_dir, name))
        files_written += 1

    with open(os.path.join(site_dir, ".nojekyll"), "w", encoding="utf-8") as fh:
        fh.write("")
    files_written += 1

    issues_rendered = sum(len(entries) for entries in issues.values())
    return {
        "site_dir": site_dir,
        "history_months": len(history_shards),
        "issues_rendered": issues_rendered,
        "files_written": files_written + issues_rendered,
    }


def _serve_site(site_dir: str, port: int) -> None:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=site_dir)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"Serving {site_dir} at http://127.0.0.1:{port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def run_site_cli(extra_args: list[str] | None = None) -> None:
    """CLI handler for `python ytm-dl.py site`."""
    parser = argparse.ArgumentParser(description="Build the ytm-dl static site.")
    parser.add_argument("--output-dir", default="output", help="Source output/ data directory.")
    parser.add_argument("--site-dir", default="_site", help="Destination static site directory.")
    parser.add_argument("--serve", action="store_true", help="Serve the built site locally.")
    parser.add_argument("--port", type=int, default=8000, help="Local preview port.")
    args = parser.parse_args(extra_args)

    summary = build_site(output_dir=args.output_dir, site_dir=args.site_dir)
    print(
        f"✓ Built static site at {summary['site_dir']} "
        f"({summary['history_months']} history months, "
        f"{summary['issues_rendered']} reports, "
        f"{summary['files_written']} files)"
    )
    if args.serve:
        _serve_site(args.site_dir, args.port)
