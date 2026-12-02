"""Lazy shared post-sync dataset cache for reports, discovery, milestones, and taste."""

import os
from datetime import date
from typing import Any

from src.reports.artist_tags import load_artist_tags_map
from src.reports.telemetry import parse_history_rows, read_csv_rows


class PostSyncContext:
    """Caches parsed CSVs, recommendation shelves, and artist tags across post-sync steps."""

    def __init__(self, output_dir: str = "output") -> None:
        self.output_dir = output_dir
        self._history_rows: list[dict[str, str]] | None = None
        self._parsed_history: list[tuple[date, dict[str, str]]] | None = None
        self._liked_rows: list[dict[str, str]] | None = None
        self._tags_map: dict[str, Any] | None = None
        self._shelf_cache: dict[str, list[dict[str, str]]] = {}

    @property
    def history_rows(self) -> list[dict[str, str]]:
        """Lazily reads `output/history.csv` once per run."""
        if self._history_rows is None:
            self._history_rows = read_csv_rows(os.path.join(self.output_dir, "history.csv"))
        return self._history_rows

    @property
    def parsed_history(self) -> list[tuple[date, dict[str, str]]]:
        """Lazily parses `history_rows` into chronological `(play_date, row)` tuples."""
        if self._parsed_history is None:
            self._parsed_history = parse_history_rows(self.history_rows)
        return self._parsed_history

    @property
    def liked_rows(self) -> list[dict[str, str]]:
        """Lazily reads `output/liked_songs.csv` once per run."""
        if self._liked_rows is None:
            self._liked_rows = read_csv_rows(os.path.join(self.output_dir, "liked_songs.csv"))
        return self._liked_rows

    @property
    def tags_map(self) -> dict[str, Any]:
        """Lazily loads `output/meta/artist_tags.yaml` once per run."""
        if self._tags_map is None:
            self._tags_map = load_artist_tags_map(self.output_dir)
        return self._tags_map

    def get_shelf_rows(self, rel_path: str) -> list[dict[str, str]]:
        """Lazily reads and caches a shelf CSV (e.g. `home/quick_picks.csv`)."""
        if rel_path not in self._shelf_cache:
            self._shelf_cache[rel_path] = read_csv_rows(os.path.join(self.output_dir, rel_path))
        return self._shelf_cache[rel_path]

    def invalidate_tags(self) -> None:
        """Clears cached artist tags after enrichment writes updates to disk."""
        self._tags_map = None
