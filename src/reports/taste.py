"""Deterministic Taste Profile report (`output/TASTE.md`) built from listening history and artist tags (artists, genres, subgenres, moods)."""

import argparse
import math
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from src.markdown import escape_cell
from src.reports.artist_tags import load_artist_tags_map, normalize_artist_key
from src.reports.context import PostSyncContext
from src.reports.telemetry import clean_and_split_artists, load_parsed_history, safe_duration
from src.util import get_user_timezone, write_file

TASTE_WINDOWS: tuple[tuple[str, str, int], ...] = (
    ("14d", "Past 2 Weeks", 14),
    ("30d", "Past Month", 30),
    ("90d", "Past 3 Months", 90),
    ("180d", "Past 6 Months", 180),
)

DIMENSIONS: tuple[tuple[str, str, str], ...] = (
    ("genres", "Genres", "Genre"),
    ("subgenres", "Subgenres", "Subgenre"),
    ("moods", "Moods", "Mood"),
)

DEFAULT_MIN_PLAYS = 3
DEFAULT_MIN_SHARE_PCT = 2.0
DEFAULT_ARTIST_MIN_PLAYS = 3
DEFAULT_CHART_LIMIT = 10
DEFAULT_TABLE_LIMIT = 25
SHIFT_MIN_DELTA_PP = 3.0
ARTIST_SHIFT_MIN_DELTA_PP = 1.0
SHIFT_MIN_RECENT_PLAYS = 20
SHIFT_MIN_BASELINE_PLAYS = 50

_EXCLUDED_GENRES = frozenset({"Other", "Uploader / Channel"})
_DELTA_WINDOWS = frozenset({"14d", "30d"})


def _min_play_threshold(
    tagged_plays: int,
    min_plays: int = DEFAULT_MIN_PLAYS,
    min_share_pct: float = DEFAULT_MIN_SHARE_PCT,
) -> int:
    """Computes adaptive low-signal play threshold: max(min_plays, ceil(min_share_pct% of tagged))."""
    return max(min_plays, math.ceil(tagged_plays * (min_share_pct / 100.0)))


def _sanitize_mermaid_label(label: str, max_len: int = 36) -> str:
    """Sanitizes a label for safe inclusion inside a quoted Mermaid xychart-beta x-axis item."""
    cleaned = re.sub(r'["\\\r\n\t]+', " ", str(label))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _count_valid_tagged_artists(tags_map: dict[str, Any]) -> int:
    """Counts distinct non-uploader, non-unmatched tagged artists in tags_map."""
    seen: set[str] = set()
    for key, entry in tags_map.items():
        if not isinstance(entry, dict):
            continue
        if entry.get("is_uploader") or entry.get("source") == "unmatched":
            continue
        seen.add(normalize_artist_key(key))
    return len(seen)


def _aggregate_single_window(
    window_rows: list[tuple[date, dict[str, str]]],
    tags_map: dict[str, Any],
    *,
    key: str,
    title: str,
    days: int,
    start_date: date,
    end_date: date,
    min_plays: int,
    min_share_pct: float,
    artist_min_plays: int = DEFAULT_ARTIST_MIN_PLAYS,
    table_limit: int,
) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]]]:
    """Aggregates artists, genres, subgenres, and moods for a single rolling date window.

    Returns `(window_summary, buckets)` where `buckets[dim][key]` holds the pre-filter
    `plays`, `share`, and display `label` for every observed entry.
    """
    total_plays = len(window_rows)
    tagged_plays = 0
    uploader_plays = 0
    untagged_plays = 0
    artist_plays_denom = 0

    dim_plays: dict[str, Counter[str]] = {d: Counter() for d, _, _ in DIMENSIONS}
    dim_seconds: dict[str, Counter[str]] = {d: Counter() for d, _, _ in DIMENSIONS}
    dim_artist_plays: dict[str, dict[str, Counter[str]]] = {
        d: defaultdict(Counter) for d, _, _ in DIMENSIONS
    }
    dim_casing: dict[str, dict[str, Counter[str]]] = {
        d: defaultdict(Counter) for d, _, _ in DIMENSIONS
    }
    artist_casing: dict[str, Counter[str]] = defaultdict(Counter)
    artist_plays: Counter[str] = Counter()
    artist_seconds: Counter[str] = Counter()
    artist_tracks: dict[str, set[str]] = defaultdict(set)
    artist_genre: dict[str, str] = {}

    for _, row in window_rows:
        dur = safe_duration(row.get("duration_seconds"))
        split_artists = clean_and_split_artists(row.get("artists"))
        vid = str(row.get("videoId") or "").strip()
        title_key = str(row.get("title") or "").strip().lower()
        track_key = vid or (f"title:{title_key}" if title_key else "")

        matched_valid = False
        saw_uploader = False
        row_artists: set[str] = set()
        row_buckets: dict[str, dict[str, set[str]]] = {
            "genres": defaultdict(set),
            "subgenres": defaultdict(set),
            "moods": defaultdict(set),
        }

        for name in split_artists:
            norm_key = normalize_artist_key(name)
            artist_casing[norm_key][name] += 1
            entry = tags_map.get(norm_key) or tags_map.get(name.lower())
            if isinstance(entry, dict) and entry.get("is_uploader"):
                saw_uploader = True
                continue
            row_artists.add(norm_key)
            if not isinstance(entry, dict) or entry.get("source") == "unmatched":
                continue

            matched_valid = True
            pg = str(entry.get("primary_genre") or "").strip()
            if pg and pg not in _EXCLUDED_GENRES:
                artist_genre.setdefault(norm_key, pg)
                pg_key = pg.lower()
                row_buckets["genres"][pg_key].add(norm_key)
                dim_casing["genres"][pg_key][pg] += 1

            for sg in entry.get("subgenres") or []:
                sg_clean = str(sg).strip()
                if sg_clean:
                    sg_key = sg_clean.lower()
                    row_buckets["subgenres"][sg_key].add(norm_key)
                    dim_casing["subgenres"][sg_key][sg_clean] += 1

            for mood in entry.get("moods") or []:
                m_clean = str(mood).strip().lower()
                if m_clean:
                    row_buckets["moods"][m_clean].add(norm_key)
                    dim_casing["moods"][m_clean][m_clean] += 1

        if row_artists:
            artist_plays_denom += 1
            for ak in row_artists:
                artist_plays[ak] += 1
                artist_seconds[ak] += dur
                if track_key:
                    artist_tracks[ak].add(track_key)

        if matched_valid:
            tagged_plays += 1
            for dim_key, bucket_map in row_buckets.items():
                for b_key, matched_artists in bucket_map.items():
                    dim_plays[dim_key][b_key] += 1
                    dim_seconds[dim_key][b_key] += dur
                    for ak in matched_artists:
                        dim_artist_plays[dim_key][b_key][ak] += 1
        elif saw_uploader:
            uploader_plays += 1
        else:
            untagged_plays += 1

    threshold = _min_play_threshold(tagged_plays, min_plays=min_plays, min_share_pct=min_share_pct)
    coverage_pct = round((tagged_plays / total_plays) * 100, 1) if total_plays else 0.0

    dimensions_out: dict[str, Any] = {}
    all_buckets: dict[str, dict[str, dict[str, Any]]] = {}

    for dim_key, _, _ in DIMENSIONS:
        plays_counter = dim_plays[dim_key]
        buckets_map: dict[str, dict[str, Any]] = {}
        qualifying: list[dict[str, Any]] = []

        for b_key, count in plays_counter.items():
            label = dim_casing[dim_key][b_key].most_common(1)[0][0]
            share = round((count / tagged_plays) * 100, 1) if tagged_plays else 0.0
            buckets_map[b_key] = {"plays": count, "share": share, "label": label}
            if count < threshold:
                continue

            top_artist_keys = [ak for ak, _ in dim_artist_plays[dim_key][b_key].most_common(3)]
            top_artists = [artist_casing[ak].most_common(1)[0][0] for ak in top_artist_keys]
            qualifying.append(
                {
                    "key": b_key,
                    "label": label,
                    "plays": count,
                    "share_pct": share,
                    "hours": round(dim_seconds[dim_key][b_key] / 3600, 1),
                    "artist_count": len(dim_artist_plays[dim_key][b_key]),
                    "top_artists": top_artists,
                    "delta_vs_180d": None,
                }
            )

        qualifying.sort(key=lambda item: (-item["plays"], -item["hours"], item["label"].lower()))
        all_buckets[dim_key] = buckets_map
        dimensions_out[dim_key] = {
            "items": qualifying[:table_limit],
            "total_qualifying": len(qualifying),
            "total_observed": len(plays_counter),
            "filtered_out": len(plays_counter) - len(qualifying),
            "min_plays_threshold": threshold,
        }

    artist_buckets: dict[str, dict[str, Any]] = {}
    qualifying_artists: list[dict[str, Any]] = []
    for ak, count in artist_plays.items():
        label = artist_casing[ak].most_common(1)[0][0]
        share = round((count / artist_plays_denom) * 100, 1) if artist_plays_denom else 0.0
        artist_buckets[ak] = {"plays": count, "share": share, "label": label}
        if count < artist_min_plays:
            continue
        qualifying_artists.append(
            {
                "key": ak,
                "label": label,
                "plays": count,
                "share_pct": share,
                "hours": round(artist_seconds[ak] / 3600, 1),
                "track_count": len(artist_tracks[ak]),
                "genre": artist_genre.get(ak, ""),
                "delta_vs_180d": None,
            }
        )

    qualifying_artists.sort(
        key=lambda item: (-item["plays"], -item["hours"], item["label"].lower())
    )
    all_buckets["artists"] = artist_buckets
    dimensions_out["artists"] = {
        "items": qualifying_artists[:table_limit],
        "total_qualifying": len(qualifying_artists),
        "total_observed": len(artist_plays),
        "filtered_out": len(artist_plays) - len(qualifying_artists),
        "min_plays_threshold": artist_min_plays,
    }

    window_out = {
        "key": key,
        "title": title,
        "days": days,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "total_plays": total_plays,
        "tagged_plays": tagged_plays,
        "uploader_plays": uploader_plays,
        "untagged_plays": untagged_plays,
        "artist_plays": artist_plays_denom,
        "unique_artists": len(artist_plays),
        "coverage_pct": coverage_pct,
        "min_plays_threshold": threshold,
        "min_share_pct": min_share_pct,
        "dimensions": dimensions_out,
    }
    return window_out, all_buckets


def _compute_shifts(
    recent: dict[str, dict[str, dict[str, Any]]],
    baseline: dict[str, dict[str, dict[str, Any]]],
    *,
    recent_threshold: int,
    baseline_threshold: int,
    min_delta_pp: float = SHIFT_MIN_DELTA_PP,
    artist_min_plays: int = DEFAULT_ARTIST_MIN_PLAYS,
    artist_min_delta_pp: float = ARTIST_SHIFT_MIN_DELTA_PP,
) -> dict[str, list[dict[str, Any]]]:
    """Computes top upward and downward share shifts (14d vs. 180d) across artists, genres, and moods.

    Rising entries must clear the recent window's low-signal play threshold, and cooling entries
    must have cleared the baseline window's threshold, so 1-play flukes never headline.
    """
    rising: list[dict[str, Any]] = []
    cooling: list[dict[str, Any]] = []

    for dim_key, dim_kind in (("genres", "genre"), ("moods", "mood")):
        r_dim = recent.get(dim_key) or {}
        b_dim = baseline.get(dim_key) or {}

        for b_key in set(r_dim) | set(b_dim):
            r_entry = r_dim.get(b_key) or {}
            b_entry = b_dim.get(b_key) or {}
            cur = r_entry.get("share", 0.0)
            base = b_entry.get("share", 0.0)
            delta = round(cur - base, 1)
            label = r_entry.get("label") or b_entry.get("label") or b_key
            if delta >= min_delta_pp and r_entry.get("plays", 0) >= recent_threshold:
                rising.append(
                    {
                        "kind": dim_kind,
                        "label": label,
                        "share_14d": cur,
                        "share_180d": base,
                        "delta_pp": delta,
                    }
                )
            elif delta <= -min_delta_pp and b_entry.get("plays", 0) >= baseline_threshold:
                cooling.append(
                    {
                        "kind": dim_kind,
                        "label": label,
                        "share_14d": cur,
                        "share_180d": base,
                        "delta_pp": delta,
                    }
                )

    rising.sort(key=lambda x: (-x["delta_pp"], -x["share_14d"], x["label"].lower()))
    cooling.sort(key=lambda x: (x["delta_pp"], -x["share_180d"], x["label"].lower()))

    rising_artists: list[dict[str, Any]] = []
    cooling_artists: list[dict[str, Any]] = []
    r_artists = recent.get("artists") or {}
    b_artists = baseline.get("artists") or {}

    for ak in set(r_artists) | set(b_artists):
        r_entry = r_artists.get(ak) or {}
        b_entry = b_artists.get(ak) or {}
        cur = r_entry.get("share", 0.0)
        base = b_entry.get("share", 0.0)
        delta = round(cur - base, 1)
        label = r_entry.get("label") or b_entry.get("label") or ak
        if delta >= artist_min_delta_pp and r_entry.get("plays", 0) >= artist_min_plays:
            rising_artists.append(
                {
                    "kind": "artist",
                    "label": label,
                    "share_14d": cur,
                    "share_180d": base,
                    "delta_pp": delta,
                }
            )
        elif delta <= -artist_min_delta_pp and b_entry.get("plays", 0) >= artist_min_plays:
            cooling_artists.append(
                {
                    "kind": "artist",
                    "label": label,
                    "share_14d": cur,
                    "share_180d": base,
                    "delta_pp": delta,
                }
            )

    rising_artists.sort(key=lambda x: (-x["delta_pp"], -x["share_14d"], x["label"].lower()))
    cooling_artists.sort(key=lambda x: (x["delta_pp"], -x["share_180d"], x["label"].lower()))

    return {
        "rising": rising[:3],
        "cooling": cooling[:3],
        "rising_artists": rising_artists[:3],
        "cooling_artists": cooling_artists[:3],
    }


def aggregate_taste_windows(
    output_dir: str,
    reference_date: date | None = None,
    *,
    parsed_rows: list[tuple[date, dict[str, str]]] | None = None,
    tags_map: dict[str, Any] | None = None,
    min_plays: int = DEFAULT_MIN_PLAYS,
    min_share_pct: float = DEFAULT_MIN_SHARE_PCT,
    artist_min_plays: int = DEFAULT_ARTIST_MIN_PLAYS,
    table_limit: int = DEFAULT_TABLE_LIMIT,
) -> dict[str, Any]:
    """Aggregates rolling 14d, 30d, 90d, and 180d artist, genre, subgenre, and mood distributions."""
    effective_rows = load_parsed_history(output_dir) if parsed_rows is None else parsed_rows
    effective_tags = load_artist_tags_map(output_dir) if tags_map is None else tags_map
    tagged_artists = _count_valid_tagged_artists(effective_tags)

    if not effective_rows or tagged_artists == 0:
        ref = reference_date or datetime.now(get_user_timezone()).date()
        return {
            "reference_date": ref.isoformat(),
            "tagged_artists": tagged_artists,
            "min_plays": min_plays,
            "min_share_pct": min_share_pct,
            "artist_min_plays": artist_min_plays,
            "windows": [],
            "shifts": {
                "rising": [],
                "cooling": [],
                "rising_artists": [],
                "cooling_artists": [],
            },
        }

    ref_date = reference_date or effective_rows[-1][0]
    windows: list[dict[str, Any]] = []
    buckets_by_window: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}

    max_days = max(days for _, _, days in TASTE_WINDOWS)
    min_start = ref_date - timedelta(days=max_days - 1)
    recent_pool = [item for item in effective_rows if min_start <= item[0] <= ref_date]

    for key, title, days in TASTE_WINDOWS:
        start_date = ref_date - timedelta(days=days - 1)
        win_rows = (
            recent_pool
            if days == max_days
            else [item for item in recent_pool if item[0] >= start_date]
        )
        win_out, win_buckets = _aggregate_single_window(
            win_rows,
            effective_tags,
            key=key,
            title=title,
            days=days,
            start_date=start_date,
            end_date=ref_date,
            min_plays=min_plays,
            min_share_pct=min_share_pct,
            artist_min_plays=artist_min_plays,
            table_limit=table_limit,
        )
        windows.append(win_out)
        buckets_by_window[key] = win_buckets

    baseline_buckets = buckets_by_window.get("180d") or {}
    for win in windows:
        if win["key"] not in _DELTA_WINDOWS:
            continue
        for dim_key in ("artists", *(d for d, _, _ in DIMENSIONS)):
            base_dim = baseline_buckets.get(dim_key) or {}
            for item in win["dimensions"][dim_key]["items"]:
                base_share = (base_dim.get(item["key"]) or {}).get("share", 0.0)
                item["delta_vs_180d"] = round(item["share_pct"] - base_share, 1)

    recent_win, baseline_win = windows[0], windows[-1]
    has_shift_volume = (
        recent_win["tagged_plays"] >= SHIFT_MIN_RECENT_PLAYS
        and baseline_win["tagged_plays"] >= SHIFT_MIN_BASELINE_PLAYS
    )
    shifts = (
        _compute_shifts(
            buckets_by_window.get("14d") or {},
            baseline_buckets,
            recent_threshold=recent_win["min_plays_threshold"],
            baseline_threshold=baseline_win["min_plays_threshold"],
            artist_min_plays=artist_min_plays,
        )
        if has_shift_volume
        else {"rising": [], "cooling": [], "rising_artists": [], "cooling_artists": []}
    )

    return {
        "reference_date": ref_date.isoformat(),
        "tagged_artists": tagged_artists,
        "min_plays": min_plays,
        "min_share_pct": min_share_pct,
        "artist_min_plays": artist_min_plays,
        "windows": windows,
        "shifts": shifts,
    }


def _format_delta_pp(delta: float | None) -> str:
    if delta is None:
        return "—"
    if delta > 0:
        return f"+{delta:.1f}pp"
    if delta < 0:
        return f"{delta:.1f}pp"
    return "0.0pp"


def _render_horizontal_bar_chart(
    chart_title: str,
    items: list[dict[str, Any]],
    chart_limit: int = DEFAULT_CHART_LIMIT,
) -> list[str]:
    """Renders a GitHub-native Mermaid `xychart-beta horizontal` bar chart for top items."""
    top = items[:chart_limit]
    if not top:
        return []

    max_plays = max(1, math.ceil(max(item["plays"] for item in top) * 1.15))
    labels_str = ", ".join(f'"{_sanitize_mermaid_label(item["label"])}"' for item in top)
    values_str = ", ".join(str(item["plays"]) for item in top)
    safe_title = _sanitize_mermaid_label(chart_title, max_len=60)

    return [
        "```mermaid",
        "xychart-beta horizontal",
        f'    title "{safe_title}"',
        f"    x-axis [{labels_str}]",
        f'    y-axis "Plays" 0 --> {max_plays}',
        f"    bar [{values_str}]",
        "```",
    ]


def _render_dimension_section(
    window_title: str,
    dim_title: str,
    col_header: str,
    dim_data: dict[str, Any],
    *,
    show_delta: bool,
    min_share_pct: float,
    min_plays: int,
    chart_limit: int = DEFAULT_CHART_LIMIT,
) -> list[str]:
    """Renders a dimension subsection with Mermaid horizontal bar chart + collapsible table."""
    items = dim_data["items"]
    lines: list[str] = [f"### {dim_title}", ""]

    if not items:
        lines.append(
            f"*No {dim_title.lower()} met the signal threshold "
            f"(≥ {dim_data['min_plays_threshold']} plays / {min_share_pct:g}%) in this window.*"
        )
        lines.append("")
        return lines

    lines.extend(
        _render_horizontal_bar_chart(
            f"Top {dim_title} — {window_title}",
            items,
            chart_limit=chart_limit,
        )
    )
    lines.append("")

    shown = len(items)
    total_q = dim_data["total_qualifying"]
    filtered = dim_data["filtered_out"]
    summary_text = (
        f"{dim_title} Breakdown (top {shown} of {total_q} qualifying"
        if shown < total_q
        else f"{dim_title} Breakdown ({shown} qualifying"
    )
    if filtered > 0:
        summary_text += f" · {filtered} below {min_share_pct:g}% / {min_plays} plays hidden"
    summary_text += ")"

    lines.extend(["<details>", f"<summary>{summary_text}</summary>", ""])
    if show_delta:
        lines.extend(
            [
                f"| {col_header} | Plays | Share | Δ vs. 6m | Hours | Artists | Top Artists |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
            ]
        )
    else:
        lines.extend(
            [
                f"| {col_header} | Plays | Share | Hours | Artists | Top Artists |",
                "| :--- | ---: | ---: | ---: | ---: | :--- |",
            ]
        )

    for item in items:
        label = escape_cell(item["label"])
        top_art = escape_cell(", ".join(item["top_artists"])) if item["top_artists"] else "—"
        if show_delta:
            lines.append(
                f"| {label} | {item['plays']:,} | {item['share_pct']:.1f}% | "
                f"{_format_delta_pp(item['delta_vs_180d'])} | {item['hours']:.1f}h | "
                f"{item['artist_count']:,} | {top_art} |"
            )
        else:
            lines.append(
                f"| {label} | {item['plays']:,} | {item['share_pct']:.1f}% | "
                f"{item['hours']:.1f}h | {item['artist_count']:,} | {top_art} |"
            )

    lines.extend(["", "</details>", ""])
    return lines


def _format_shift_items(items: list[dict[str, Any]]) -> str:
    """Formats rising or cooling shift entries for the Shifting Now summary."""
    return " · ".join(
        f"**{escape_cell(item['label'])}** ({item['share_14d']:.1f}% vs. {item['share_180d']:.1f}%, "
        f"`{item['delta_pp']:+.1f}pp`)"
        for item in items
    )


def _render_artist_section(
    window_title: str,
    dim_data: dict[str, Any],
    *,
    show_delta: bool,
    artist_min_plays: int,
    chart_limit: int = DEFAULT_CHART_LIMIT,
) -> list[str]:
    """Renders the Artists subsection with Mermaid horizontal bar chart + collapsible table."""
    items = dim_data["items"]
    lines: list[str] = ["### Artists", ""]

    if not items:
        lines.append(
            f"*No artists met the signal threshold "
            f"(≥ {dim_data['min_plays_threshold']} plays) in this window.*"
        )
        lines.append("")
        return lines

    lines.extend(
        _render_horizontal_bar_chart(
            f"Top Artists — {window_title}",
            items,
            chart_limit=chart_limit,
        )
    )
    lines.append("")

    shown = len(items)
    total_q = dim_data["total_qualifying"]
    filtered = dim_data["filtered_out"]
    summary_text = (
        f"Artists Breakdown (top {shown} of {total_q} qualifying"
        if shown < total_q
        else f"Artists Breakdown ({shown} qualifying"
    )
    if filtered > 0:
        summary_text += f" · {filtered:,} below {artist_min_plays} plays hidden"
    summary_text += ")"

    lines.extend(["<details>", f"<summary>{summary_text}</summary>", ""])
    if show_delta:
        lines.extend(
            [
                "| Artist | Plays | Share | Δ vs. 6m | Hours | Tracks | Genre |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
            ]
        )
    else:
        lines.extend(
            [
                "| Artist | Plays | Share | Hours | Tracks | Genre |",
                "| :--- | ---: | ---: | ---: | ---: | :--- |",
            ]
        )

    for item in items:
        label = escape_cell(item["label"])
        genre = escape_cell(item["genre"]) if item.get("genre") else "—"
        if show_delta:
            lines.append(
                f"| {label} | {item['plays']:,} | {item['share_pct']:.1f}% | "
                f"{_format_delta_pp(item['delta_vs_180d'])} | {item['hours']:.1f}h | "
                f"{item['track_count']:,} | {genre} |"
            )
        else:
            lines.append(
                f"| {label} | {item['plays']:,} | {item['share_pct']:.1f}% | "
                f"{item['hours']:.1f}h | {item['track_count']:,} | {genre} |"
            )

    lines.extend(["", "</details>", ""])
    return lines


def _window_anchor(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def render_taste_markdown(
    summary: dict[str, Any],
    updated_date: str,
    *,
    chart_limit: int = DEFAULT_CHART_LIMIT,
) -> str:
    """Renders `output/TASTE.md` in GitHub-native Markdown."""
    windows = summary.get("windows") or []
    shifts = summary.get("shifts") or {
        "rising": [],
        "cooling": [],
        "rising_artists": [],
        "cooling_artists": [],
    }
    min_plays = int(summary.get("min_plays", DEFAULT_MIN_PLAYS))
    min_share_pct = float(summary.get("min_share_pct", DEFAULT_MIN_SHARE_PCT))
    artist_min_plays = int(summary.get("artist_min_plays", DEFAULT_ARTIST_MIN_PLAYS))

    toc_links = " · ".join(f"[{w['title']}](#{_window_anchor(w['title'])})" for w in windows)
    lines: list[str] = [
        "# 🎨 Taste Profile",
        "",
        "[← README](README.md) · [📰 Listening Reports](reports/README.md) · [🏆 Milestones](MILESTONES.md)",
        "",
        (
            f"`Updated: {updated_date}` | "
            f"`Tagged Artists: {summary.get('tagged_artists', 0):,}` | "
            f"`Filter: ≥ max({min_plays} plays, {min_share_pct:g}% share)`"
        ),
        "",
    ]

    if toc_links:
        lines.extend([f"**Jump to:** {toc_links}", ""])

    rising_artists = shifts.get("rising_artists") or []
    cooling_artists = shifts.get("cooling_artists") or []
    rising = shifts.get("rising") or []
    cooling = shifts.get("cooling") or []
    if rising_artists or cooling_artists or rising or cooling:
        lines.extend(["---", "", "## ⚡ Shifting Now (Past 2 Weeks vs. 6-Month Baseline)", ""])
        if rising_artists:
            lines.append(f"- **Rising Artists:** {_format_shift_items(rising_artists)}")
        if cooling_artists:
            lines.append(f"- **Cooling Artists:** {_format_shift_items(cooling_artists)}")
        if rising:
            lines.append(f"- **Rising:** {_format_shift_items(rising)}")
        if cooling:
            lines.append(f"- **Cooling:** {_format_shift_items(cooling)}")
        lines.append("")

    for win in windows:
        lines.extend(
            [
                "---",
                "",
                f"## {win['title']}",
                "",
                (
                    f"`{win['start_date']} → {win['end_date']}` · "
                    f"**{win.get('unique_artists', 0):,}** artists · "
                    f"**{win['tagged_plays']:,}/{win['total_plays']:,}** plays tagged "
                    f"({win['coverage_pct']:.0f}%) · "
                    f"threshold: ≥ {win['min_plays_threshold']} plays"
                ),
                "",
            ]
        )
        show_delta = win["key"] in _DELTA_WINDOWS
        lines.extend(
            _render_artist_section(
                win["title"],
                win["dimensions"]["artists"],
                show_delta=show_delta,
                artist_min_plays=artist_min_plays,
                chart_limit=chart_limit,
            )
        )
        for dim_key, dim_title, col_header in DIMENSIONS:
            lines.extend(
                _render_dimension_section(
                    win["title"],
                    dim_title,
                    col_header,
                    win["dimensions"][dim_key],
                    show_delta=show_delta,
                    min_share_pct=min_share_pct,
                    min_plays=min_plays,
                    chart_limit=chart_limit,
                )
            )

    return "\n".join(lines).rstrip() + "\n"


def sync_taste(
    output_dir: str = "output",
    reference_date: date | None = None,
    *,
    shared_context: PostSyncContext | None = None,
) -> dict[str, Any]:
    """
    Computes taste windows and updates `output/TASTE.md` atomically when content changes.

    The `Updated:` stamp is anchored to the latest history date (not wall-clock time), so
    re-running on unchanged data is byte-identical and never dirties `main-output`.
    """
    summary = aggregate_taste_windows(
        output_dir=output_dir,
        reference_date=reference_date,
        parsed_rows=shared_context.parsed_history if shared_context is not None else None,
        tags_map=shared_context.tags_map if shared_context is not None else None,
    )
    if not summary["windows"]:
        return {
            "updated": False,
            "tagged_artists": summary["tagged_artists"],
            "windows_rendered": 0,
        }

    md = render_taste_markdown(summary, updated_date=summary["reference_date"])
    md_path = os.path.join(output_dir, "TASTE.md")
    existing_md = ""
    if os.path.isfile(md_path):
        with open(md_path, encoding="utf-8") as f:
            existing_md = f.read()

    updated = md != existing_md
    if updated:
        write_file(md_path, md)

    return {
        "updated": updated,
        "tagged_artists": summary["tagged_artists"],
        "windows_rendered": len(summary["windows"]),
    }


def run_taste_cli(argv: list[str] | None = None) -> dict[str, Any]:
    """CLI entrypoint for `python ytm-dl.py taste`."""
    parser = argparse.ArgumentParser(prog="ytm-dl.py taste")
    parser.add_argument("--output-dir", default="output")
    args = parser.parse_args(argv)

    res = sync_taste(output_dir=args.output_dir)
    if res["windows_rendered"] == 0:
        print(
            f"ℹ Taste profile skipped: insufficient history or artist tags "
            f"({res['tagged_artists']} tagged artists)."
        )
    elif res["updated"]:
        print(
            f"✓ Taste profile updated ({res['windows_rendered']} windows, "
            f"{res['tagged_artists']} tagged artists)."
        )
    else:
        print(
            f"✓ Taste profile unchanged ({res['windows_rendered']} windows, "
            f"{res['tagged_artists']} tagged artists)."
        )
    return res
