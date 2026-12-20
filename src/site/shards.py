"""Pure shard builders turning ytm-dl output/ datasets into compact JSON payloads."""

from __future__ import annotations

import os
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from src.reports.artist_tags import load_artist_tags_map, normalize_artist_key
from src.reports.discovery import read_discovery
from src.reports.milestones import read_milestones
from src.reports.taste import aggregate_taste_windows
from src.reports.telemetry import (
    clean_and_split_artists,
    load_parsed_history,
    parse_date,
    read_csv_rows,
    safe_duration,
)
from src.site.markdown_html import markdown_to_clean_html
from src.util import yaml_safe_load

_MONTH_FILE_RE = re.compile(r"^(\d{4}-\d{2})\.csv$")
_CADENCES = ("daily", "weekly", "monthly")
_RECENT_UNLOCK_LIMIT = 100
_MAX_DAY_PLAYS = 120
_CORE_REC_SHELVES: tuple[str, ...] = (
    "albums_for_you",
    "new_releases",
    "new_release_mix",
    "your_daily_discover",
    "discover_mix",
    "forgotten_favorites",
)
_CORE_REC_ORDER = {slug: idx for idx, slug in enumerate(_CORE_REC_SHELVES)}
_MAX_CORE_SHELF_ITEMS = 25
_MAX_OTHER_SHELF_ITEMS = 10
_MAX_RADAR_SHELF_ITEMS = 200
_RADAR_RECENT_DAYS = 14


def _read_yaml_dict(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml_safe_load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _humanize_slug(slug: str) -> str:
    return slug.replace("_", " ").strip().title()


def _date_prefix(raw: Any) -> str:
    parsed = parse_date(raw)
    return parsed.isoformat() if parsed else ""


def _collapse_milestones(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keeps only the highest-threshold milestone per (category, entity)."""
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in entries:
        cat = str(entry.get("category") or "")
        entity_key = str(entry.get("entity") or "").strip().lower()
        group_key = (cat, entity_key)
        prev = best.get(group_key)
        score = entry["threshold"] if isinstance(entry.get("threshold"), int) else 0
        prev_score = (
            prev["threshold"]
            if (prev is not None and isinstance(prev.get("threshold"), int))
            else -1
        )
        if prev is None or score > prev_score:
            best[group_key] = entry
    return list(best.values())


def _discovery_tier_map(discovery: dict[str, Any] | None) -> dict[str, int]:
    if not discovery:
        return {}
    hits = discovery.get("hits") or {}
    tiers: dict[str, int] = {}
    for item_id, entry in hits.items():
        if not isinstance(entry, dict):
            continue
        tier_val = 2 if entry.get("tier") == "radar" else 1
        tiers[str(item_id).strip()] = tier_val
    return tiers


def _liked_video_ids(output_dir: str) -> set[str]:
    path = os.path.join(output_dir, "liked_songs.csv")
    if not os.path.isfile(path):
        return set()
    return {
        str(row.get("videoId") or "").strip()
        for row in read_csv_rows(path)
        if str(row.get("videoId") or "").strip()
    }


def _iter_rec_shelves(output_dir: str) -> list[tuple[str, str, str, str]]:
    """Returns `(kind, slug, label, filepath)` tuples for home shelves and mood mixes."""
    result: list[tuple[str, str, str, str]] = []
    for kind, subdir in (("home", "home"), ("mix", "mixes")):
        folder = os.path.join(output_dir, subdir)
        if not os.path.isdir(folder):
            continue
        for fname in sorted(os.listdir(folder)):
            if not fname.endswith(".csv"):
                continue
            slug = fname[:-4]
            result.append((kind, slug, _humanize_slug(slug), os.path.join(folder, fname)))
    return result


def build_heatmap(
    output_dir: str,
    days: int = 365,
    *,
    parsed_rows: list[tuple[date, dict[str, str]]] | None = None,
) -> list[dict[str, Any]]:
    """Builds a contiguous daily play-count series for the last `days` calendar days."""
    rows = parsed_rows if parsed_rows is not None else load_parsed_history(output_dir)
    if not rows:
        return []
    counts = Counter(d for d, _ in rows)
    end_date = max(counts)
    start_date = end_date - timedelta(days=max(1, days) - 1)
    series: list[dict[str, Any]] = []
    cursor = start_date
    while cursor <= end_date:
        series.append({"date": cursor.isoformat(), "count": int(counts.get(cursor, 0))})
        cursor += timedelta(days=1)
    return series


def build_meta_shard(
    output_dir: str,
    history_months: list[str],
    issues: dict[str, list[dict[str, Any]]],
    heatmap: list[dict[str, Any]],
    counts: dict[str, int],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Builds `data/meta.json` summary metadata."""
    ts = now or datetime.now(UTC)
    reports_meta = _read_yaml_dict(os.path.join(output_dir, "meta", "reports.yaml"))
    raw_playlist = reports_meta.get("playlist")
    playlist: dict[str, Any] = {}
    if isinstance(raw_playlist, dict) and raw_playlist.get("url"):
        playlist = {
            "url": str(raw_playlist.get("url") or ""),
            "track_count": int(raw_playlist.get("track_count") or 0),
            "updated_period": str(raw_playlist.get("updated_period") or ""),
            "description": str(raw_playlist.get("description") or ""),
        }
    return {
        "generated_at": ts.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "counts": counts,
        "history_months": sorted(history_months, reverse=True),
        "issues": issues,
        "playlist": playlist,
        "heatmap": heatmap,
    }


def build_changes_shard(
    output_dir: str,
    max_days: int = 14,
    *,
    parsed_rows: list[tuple[date, dict[str, str]]] | None = None,
    discovery: dict[str, Any] | None = None,
    milestones: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Builds `data/changes.json` grouped strictly by calendar day with no `run_id` noise."""
    rows = parsed_rows if parsed_rows is not None else load_parsed_history(output_dir)
    disc = (
        discovery
        if discovery is not None
        else read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    )
    ms = (
        milestones
        if milestones is not None
        else read_milestones(os.path.join(output_dir, "meta", "milestones.yaml"))
    )
    liked_ids = _liked_video_ids(output_dir)

    played_artists: set[str] = set()
    buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "play_count": 0,
            "plays_map": {},
            "likes": [],
            "raw_recs": [],
            "milestones": [],
            "badges": [],
        }
    )

    for played_date, row in rows:
        day_key = played_date.isoformat()
        bucket = buckets[day_key]
        bucket["play_count"] += 1
        vid = str(row.get("videoId") or "").strip()
        title = str(row.get("title") or "").strip()
        artists = str(row.get("artists") or "").strip()
        for artist in clean_and_split_artists(artists):
            key = normalize_artist_key(artist)
            if key:
                played_artists.add(key)
        album = str(row.get("album") or "").strip()
        track_key = vid or f"{title.lower()}::{artists.lower()}"
        plays_map = bucket["plays_map"]
        if track_key in plays_map:
            plays_map[track_key]["count"] += 1
        else:
            plays_map[track_key] = {
                "title": title,
                "artists": artists,
                "album": album,
                "videoId": vid,
                "duration": str(row.get("duration") or ""),
                "count": 1,
                "liked": bool(vid and vid in liked_ids)
                or str(row.get("likeStatus") or "").upper() == "LIKE",
            }

    liked_path = os.path.join(output_dir, "liked_songs.csv")
    if os.path.isfile(liked_path):
        for row in read_csv_rows(liked_path):
            day_key = _date_prefix(row.get("liked_at"))
            if not day_key:
                continue
            buckets[day_key]["likes"].append(
                {
                    "title": str(row.get("title") or "").strip(),
                    "artists": str(row.get("artists") or "").strip(),
                    "album": str(row.get("album") or "").strip(),
                    "videoId": str(row.get("videoId") or "").strip(),
                    "duration": str(row.get("duration") or ""),
                }
            )

    for kind, slug, label, filepath in _iter_rec_shelves(output_dir):
        is_core = slug in _CORE_REC_ORDER
        if kind == "mix" and not is_core:
            continue
        for row in read_csv_rows(filepath):
            day_key = _date_prefix(row.get("first_seen"))
            if not day_key:
                continue
            try:
                pos = int(row.get("latest_position") or 9999)
            except (TypeError, ValueError):
                pos = 9999
            artists_raw = str(row.get("artists") or "").strip()
            artist_keys = [
                k for a in clean_and_split_artists(artists_raw) if (k := normalize_artist_key(a))
            ]
            buckets[day_key]["raw_recs"].append(
                {
                    "is_core": is_core,
                    "priority": _CORE_REC_ORDER.get(slug, len(_CORE_REC_SHELVES)),
                    "slug": slug,
                    "label": label,
                    "type": str(row.get("type") or ("Song" if kind == "mix" else "")),
                    "title": str(row.get("title") or "").strip(),
                    "artists": artists_raw,
                    "id": str(row.get("videoId") or row.get("id") or "").strip(),
                    "position": pos,
                    "new_artist": bool(artist_keys)
                    and not any(k in played_artists for k in artist_keys),
                }
            )

    for entry in (ms.get("unlocked") or {}).values():
        if not isinstance(entry, dict):
            continue
        day_key = _date_prefix(entry.get("date"))
        if not day_key:
            continue
        buckets[day_key]["milestones"].append(
            {
                "category": str(entry.get("category") or ""),
                "entity": str(entry.get("entity") or ""),
                "threshold": entry.get("threshold"),
            }
        )

    for badge_key, badge in (disc.get("badges") or {}).items():
        if not isinstance(badge, dict):
            continue
        title = str(badge.get("title") or badge_key)
        for ev in badge.get("events") or []:
            if not isinstance(ev, dict):
                continue
            day_key = _date_prefix(ev.get("date"))
            if not day_key:
                continue
            buckets[day_key]["badges"].append(
                {
                    "badge": title,
                    "detail": str(ev.get("detail") or ""),
                }
            )

    sorted_days = sorted(buckets.keys(), reverse=True)[: max(1, max_days)]
    days_out: list[dict[str, Any]] = []
    for day_key in sorted_days:
        b = buckets[day_key]
        plays_list = list(b["plays_map"].values())[:_MAX_DAY_PLAYS]
        milestones_list = sorted(
            _collapse_milestones(b["milestones"]),
            key=lambda m: (
                -(m["threshold"] if isinstance(m["threshold"], int) else 0),
                m["entity"],
            ),
        )
        raw_recs = sorted(
            b["raw_recs"],
            key=lambda r: (r["priority"], r["slug"], r["position"], r["title"].lower()),
        )
        deduped: dict[str, dict[str, Any]] = {}
        shelf_order: dict[str, tuple[bool, int, str]] = {}
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in raw_recs:
            dedupe_key = rec["id"] or f"{rec['title'].lower()}::{rec['artists'].lower()}"
            if dedupe_key in deduped:
                deduped[dedupe_key]["extra_shelves"] += 1
                continue
            item = {
                "title": rec["title"],
                "artists": rec["artists"],
                "type": rec["type"],
                "id": rec["id"],
                "new_artist": rec["new_artist"],
                "extra_shelves": 0,
            }
            deduped[dedupe_key] = item
            slug = rec["slug"]
            shelf_order[slug] = (rec["is_core"], rec["priority"], rec["label"])
            grouped[slug].append(item)

        core_shelves: list[dict[str, Any]] = []
        other_shelves: list[dict[str, Any]] = []
        for slug, (is_core, _prio, label) in sorted(
            shelf_order.items(), key=lambda kv: (not kv[1][0], kv[1][1], kv[1][2].lower())
        ):
            items = grouped[slug]
            cap = _MAX_CORE_SHELF_ITEMS if is_core else _MAX_OTHER_SHELF_ITEMS
            shelf_entry = {
                "slug": slug,
                "label": label,
                "total": len(items),
                "items": items[:cap],
            }
            if is_core:
                core_shelves.append(shelf_entry)
            else:
                other_shelves.append(shelf_entry)

        days_out.append(
            {
                "date": day_key,
                "play_count": b["play_count"],
                "plays": plays_list,
                "plays_truncated": max(0, len(b["plays_map"]) - len(plays_list)),
                "likes": b["likes"],
                "core_rec_shelves": core_shelves,
                "other_rec_shelves": other_shelves,
                "core_rec_count": sum(s["total"] for s in core_shelves),
                "other_rec_count": sum(s["total"] for s in other_shelves),
                "milestones": milestones_list,
                "badges": b["badges"],
            }
        )

    return {"days": days_out}


def build_history_month_shards(
    output_dir: str,
    discovery: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Builds `{YYYY-MM: shard_dict}` from `output/history/YYYY-MM.csv`."""
    hist_dir = os.path.join(output_dir, "history")
    if not os.path.isdir(hist_dir):
        return {}
    tiers = _discovery_tier_map(discovery)
    liked_ids = _liked_video_ids(output_dir)
    shards: dict[str, dict[str, Any]] = {}

    for fname in sorted(os.listdir(hist_dir)):
        match = _MONTH_FILE_RE.match(fname)
        if not match:
            continue
        month = match.group(1)
        rows = read_csv_rows(os.path.join(hist_dir, fname))
        plays: list[dict[str, Any]] = []
        total_seconds = 0
        artists_seen: set[str] = set()
        for row in rows:
            dur = safe_duration(row.get("duration_seconds"))
            total_seconds += dur
            vid = str(row.get("videoId") or "").strip()
            artists_raw = str(row.get("artists") or "").strip()
            for artist in clean_and_split_artists(artists_raw):
                artists_seen.add(normalize_artist_key(artist))
            play: dict[str, Any] = {
                "date": _date_prefix(row.get("played_at")),
                "title": str(row.get("title") or "").strip(),
                "artists": artists_raw,
                "album": str(row.get("album") or "").strip(),
                "duration": str(row.get("duration") or ""),
                "duration_seconds": dur,
                "videoId": vid,
                "liked": bool(vid and vid in liked_ids)
                or str(row.get("likeStatus") or "").upper() == "LIKE",
            }
            if vid and vid in tiers:
                play["discovery_tier"] = tiers[vid]
            plays.append(play)
        shards[month] = {
            "month": month,
            "count": len(plays),
            "total_seconds": total_seconds,
            "unique_artists": len(artists_seen),
            "plays": plays,
        }
    return shards


def build_radar_shard(
    output_dir: str,
    *,
    discovery: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Builds `data/radar.json` from home shelves, mood mixes, and discovery hits."""
    disc = (
        discovery
        if discovery is not None
        else read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    )
    tiers = _discovery_tier_map(disc)
    shelves_raw: list[tuple[str, str, str, list[dict[str, Any]]]] = []
    all_seen_dates: list[date] = []

    for kind, slug, label, filepath in _iter_rec_shelves(output_dir):
        rows = read_csv_rows(filepath)
        items: list[dict[str, Any]] = []
        for row in rows:
            fs_date = parse_date(row.get("first_seen"))
            if fs_date:
                all_seen_dates.append(fs_date)
            ls_date = _date_prefix(row.get("last_seen"))
            item_id = str(row.get("videoId") or row.get("id") or "").strip()
            try:
                pos = int(row.get("latest_position") or 9999)
            except (TypeError, ValueError):
                pos = 9999
            try:
                times_rec = int(row.get("times_recommended") or 1)
            except (TypeError, ValueError):
                times_rec = 1
            entry: dict[str, Any] = {
                "id": item_id,
                "type": str(row.get("type") or ("Song" if kind == "mix" else "")),
                "title": str(row.get("title") or "").strip(),
                "artists": str(row.get("artists") or "").strip(),
                "album": str(row.get("album") or "").strip(),
                "first_seen": fs_date.isoformat() if fs_date else "",
                "last_seen": ls_date,
                "times_recommended": times_rec,
                "position": pos,
            }
            if item_id and item_id in tiers:
                entry["discovery_tier"] = tiers[item_id]
            items.append(entry)
        items.sort(key=lambda x: (x["first_seen"], -x["position"]), reverse=True)
        shelves_raw.append((kind, slug, label, items))

    anchor = max(all_seen_dates) if all_seen_dates else None
    cutoff = (anchor - timedelta(days=7)).isoformat() if anchor else ""
    recent_cutoff = (anchor - timedelta(days=_RADAR_RECENT_DAYS)).isoformat() if anchor else ""

    shelves: list[dict[str, Any]] = []
    for kind, slug, label, items in shelves_raw:
        new_count = 0
        last_updated = ""
        for item in items:
            is_new = bool(cutoff and item["first_seen"] >= cutoff)
            item["is_new"] = is_new
            if is_new:
                new_count += 1
            seen = item["last_seen"] or item["first_seen"]
            if seen > last_updated:
                last_updated = seen
        is_recent = True if not recent_cutoff else (last_updated >= recent_cutoff)
        shelves.append(
            {
                "kind": kind,
                "slug": slug,
                "label": label,
                "count": len(items),
                "new_count": new_count,
                "last_updated": last_updated,
                "is_recent": is_recent,
                "items": items[:_MAX_RADAR_SHELF_ITEMS],
            }
        )
    # Sort descending by last_updated within each recency group while keeping label ascending.
    recent_group = sorted(
        (s for s in shelves if s["is_recent"]),
        key=lambda s: s["label"].lower(),
    )
    recent_group.sort(key=lambda s: s["last_updated"], reverse=True)
    stale_group = sorted(
        (s for s in shelves if not s["is_recent"]),
        key=lambda s: s["label"].lower(),
    )
    stale_group.sort(key=lambda s: s["last_updated"], reverse=True)
    shelves = recent_group + stale_group

    hits_list: list[dict[str, Any]] = []
    for item_id, hit in (disc.get("hits") or {}).items():
        if not isinstance(hit, dict):
            continue
        hits_list.append(
            {
                "id": str(item_id),
                "title": str(hit.get("title") or ""),
                "artist": str(hit.get("artist") or ""),
                "tier": str(hit.get("tier") or ""),
                "source": str(hit.get("source") or ""),
                "pitched_date": str(hit.get("pitched_date") or ""),
                "first_played_date": str(hit.get("first_played_date") or ""),
                "liked_date": str(hit.get("liked_date") or ""),
                "same_day": bool(hit.get("same_day")),
                "url": str(hit.get("url") or ""),
            }
        )
    hits_list.sort(key=lambda h: (h["first_played_date"], h["pitched_date"]), reverse=True)

    return {
        "anchor_date": anchor.isoformat() if anchor else "",
        "shelves": shelves,
        "hits": hits_list,
    }


def _json_safe(value: Any) -> Any:
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def build_taste_shard(
    output_dir: str,
    *,
    parsed_rows: list[tuple[date, dict[str, str]]] | None = None,
    tags_map: dict[str, Any] | None = None,
    discovery: dict[str, Any] | None = None,
    milestones: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Builds `data/taste.json` combining rolling taste windows, milestones, and badges."""
    rows = parsed_rows if parsed_rows is not None else load_parsed_history(output_dir)
    tags = tags_map if tags_map is not None else load_artist_tags_map(output_dir)
    disc = (
        discovery
        if discovery is not None
        else read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
    )
    ms = (
        milestones
        if milestones is not None
        else read_milestones(os.path.join(output_dir, "meta", "milestones.yaml"))
    )

    taste_data = aggregate_taste_windows(output_dir, parsed_rows=rows, tags_map=tags)
    windows_out = _json_safe(taste_data.get("windows") or [])
    shifts_out = _json_safe(taste_data.get("shifts") or {})

    cat_counts: Counter[str] = Counter()
    unlocks: list[dict[str, Any]] = []
    for entry in (ms.get("unlocked") or {}).values():
        if not isinstance(entry, dict):
            continue
        cat = str(entry.get("category") or "other")
        cat_counts[cat] += 1
        unlocks.append(
            {
                "date": _date_prefix(entry.get("date")),
                "category": cat,
                "entity": str(entry.get("entity") or ""),
                "threshold": entry.get("threshold"),
            }
        )
    collapsed_unlocks = sorted(
        _collapse_milestones(unlocks),
        key=lambda u: (u["date"], u["threshold"] if isinstance(u["threshold"], int) else 0),
        reverse=True,
    )

    badges: list[dict[str, Any]] = []
    for badge_id, badge in (disc.get("badges") or {}).items():
        if not isinstance(badge, dict):
            continue
        badges.append(
            {
                "id": str(badge_id),
                "title": str(badge.get("title") or badge_id),
                "count": int(badge.get("count") or 0),
                "first_date": str(badge.get("first_date") or ""),
                "latest_date": str(badge.get("latest_date") or ""),
                "latest_detail": str(badge.get("latest_detail") or ""),
            }
        )
    badges.sort(key=lambda b: (-b["count"], b["title"]))

    return {
        "reference_date": _json_safe(taste_data.get("reference_date") or ""),
        "tagged_artists": int(taste_data.get("tagged_artists") or 0),
        "windows": windows_out,
        "shifts": shifts_out,
        "records": _json_safe(ms.get("records") or {}),
        "milestones": {
            "total": len(unlocks),
            "category_counts": dict(cat_counts.most_common()),
            "recent": collapsed_unlocks[:_RECENT_UNLOCK_LIMIT],
        },
        "badges": badges,
    }


def build_artists_shard(
    output_dir: str,
    *,
    parsed_rows: list[tuple[date, dict[str, str]]] | None = None,
    tags_map: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Builds `data/artists.json` joining artist tags with plays, likes, and active shelves."""
    rows = parsed_rows if parsed_rows is not None else load_parsed_history(output_dir)
    tags = tags_map if tags_map is not None else load_artist_tags_map(output_dir)

    stats: dict[str, dict[str, Any]] = {}

    def ensure_artist(key: str, display: str) -> dict[str, Any]:
        if key not in stats:
            tag = tags.get(key) if isinstance(tags.get(key), dict) else {}
            stats[key] = {
                "name": str(tag.get("name") or display),
                "plays": 0,
                "total_seconds": 0,
                "likes": 0,
                "first_played": "",
                "last_played": "",
                "shelves": set(),
                "genre": str(tag.get("primary_genre") or ""),
                "subgenres": list(tag.get("subgenres") or []),
                "moods": list(tag.get("moods") or []),
                "era": str(tag.get("era") or ""),
                "country": str(tag.get("country") or ""),
            }
        return stats[key]

    for played_date, row in rows:
        iso = played_date.isoformat()
        dur = safe_duration(row.get("duration_seconds"))
        for artist in clean_and_split_artists(row.get("artists")):
            key = normalize_artist_key(artist)
            if not key:
                continue
            entry = ensure_artist(key, artist)
            entry["plays"] += 1
            entry["total_seconds"] += dur
            if not entry["first_played"] or iso < entry["first_played"]:
                entry["first_played"] = iso
            if not entry["last_played"] or iso > entry["last_played"]:
                entry["last_played"] = iso

    liked_path = os.path.join(output_dir, "liked_songs.csv")
    if os.path.isfile(liked_path):
        for row in read_csv_rows(liked_path):
            for artist in clean_and_split_artists(row.get("artists")):
                key = normalize_artist_key(artist)
                if not key:
                    continue
                ensure_artist(key, artist)["likes"] += 1

    for kind, _slug, label, filepath in _iter_rec_shelves(output_dir):
        if kind != "home":
            continue
        for row in read_csv_rows(filepath):
            for artist in clean_and_split_artists(row.get("artists")):
                key = normalize_artist_key(artist)
                if key in stats:
                    stats[key]["shelves"].add(label)

    artists_out = [
        {
            "name": s["name"],
            "plays": s["plays"],
            "total_seconds": s["total_seconds"],
            "likes": s["likes"],
            "first_played": s["first_played"],
            "last_played": s["last_played"],
            "shelves": sorted(s["shelves"]),
            "genre": s["genre"],
            "subgenres": s["subgenres"][:4],
            "moods": s["moods"][:4],
            "era": s["era"],
            "country": s["country"],
        }
        for s in stats.values()
    ]
    artists_out.sort(key=lambda a: (-a["plays"], -a["likes"], a["name"].lower()))
    return {"artists": artists_out}


def render_issue_pages(output_dir: str, issues_dir: str) -> dict[str, list[dict[str, Any]]]:
    """Renders live and archived Markdown reports into clean HTML fragments."""
    reports_root = os.path.join(output_dir, "reports")
    index: dict[str, list[dict[str, Any]]] = {c: [] for c in _CADENCES}

    for cadence in _CADENCES:
        target_dir = os.path.join(issues_dir, cadence)
        os.makedirs(target_dir, exist_ok=True)
        seen_periods: set[str] = set()

        live_path = os.path.join(reports_root, f"{cadence}.md")
        if os.path.isfile(live_path):
            with open(live_path, encoding="utf-8") as fh:
                html_body = markdown_to_clean_html(fh.read())
            out_name = "latest.html"
            with open(os.path.join(target_dir, out_name), "w", encoding="utf-8") as fh:
                fh.write(html_body)
            index[cadence].append(
                {
                    "period": "latest",
                    "label": "Latest",
                    "path": f"issues/{cadence}/{out_name}",
                }
            )
            seen_periods.add("latest")

        archive_cadence = os.path.join(reports_root, "archive", cadence)
        archived_entries: list[dict[str, Any]] = []
        if os.path.isdir(archive_cadence):
            for year in sorted(os.listdir(archive_cadence)):
                year_dir = os.path.join(archive_cadence, year)
                if not os.path.isdir(year_dir):
                    continue
                for fname in sorted(os.listdir(year_dir)):
                    if not fname.endswith(".md"):
                        continue
                    period = fname[:-3]
                    if period in seen_periods:
                        continue
                    src_path = os.path.join(year_dir, fname)
                    with open(src_path, encoding="utf-8") as fh:
                        html_body = markdown_to_clean_html(fh.read())
                    out_name = f"{period}.html"
                    with open(os.path.join(target_dir, out_name), "w", encoding="utf-8") as fh:
                        fh.write(html_body)
                    archived_entries.append(
                        {
                            "period": period,
                            "label": period,
                            "path": f"issues/{cadence}/{out_name}",
                        }
                    )
                    seen_periods.add(period)

        archived_entries.sort(key=lambda e: e["period"], reverse=True)
        index[cadence].extend(archived_entries)

    return index
