"""Forward-only recommendation discovery ledger, hit attribution, and counted badges."""

import copy
import os
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

import yaml

from src.reports.context import PostSyncContext
from src.reports.playlist import ALBUM_ID_RE, WATCH_ID_RE
from src.reports.telemetry import (
    clean_and_split_artists,
    clean_artist_display,
    load_parsed_history,
    parse_date,
    parse_iso_timestamp,
    read_csv_rows,
    ytm_entity_url,
    ytm_watch_url,
)
from src.util import (
    get_effective_listening_date,
    get_user_timezone,
    write_file,
    yaml_safe_dump,
    yaml_safe_load,
)

SCHEMA_VERSION = 1

# Discover shelves only (excludes mood/activity mixes).
DISCOVER_SHELVES: tuple[tuple[str, str], ...] = (
    ("home/your_daily_discover.csv", "your_daily_discover"),
    ("mixes/discover_mix.csv", "discover_mix"),
    ("home/new_releases.csv", "new_releases"),
    ("home/quick_picks.csv", "quick_picks"),
    ("home/mixed_for_you.csv", "mixed_for_you"),
    ("home/albums_for_you.csv", "albums_for_you"),
    ("home/long_listens.csv", "long_listens"),
    ("home/live_performances.csv", "live_performances"),
)

BADGE_DEFINITIONS: dict[str, str] = {
    "same_day_spin": "🎯 Same-Day Spin",
    "clean_sweep": "🧹 Clean Sweep",
    "instant_classic": "❤️ Instant Classic",
    "rabbit_hole": "🕳️ Down the Rabbit Hole",
    "front_to_back": "💿 Front-to-Back",
    "time_capsule": "🕰️ Time Capsule",
}

_BULLET_META_RE = re.compile(
    r"\*\*\[([^\]]+)\]\([^)]+\)\*\*(?:\s*—\s*|\s+-\s+)(.+?)(?=\s*—|\s+-\s+|\s*\*|$)"
)


def _default_store() -> dict[str, Any]:
    return {
        "meta": {
            "schema_version": SCHEMA_VERSION,
            "tracking_started_at": "",
            "updated_at": "",
        },
        "radar_picks": {},
        "hits": {},
        "badges": {},
    }


def _local_today(now_dt: datetime | None = None) -> date:
    return get_effective_listening_date(now_dt, tz=get_user_timezone())


def read_discovery(meta_path: str) -> dict[str, Any]:
    """Reads `output/meta/discovery.yaml` or returns an initialized store."""
    if not os.path.isfile(meta_path):
        return _default_store()
    try:
        with open(meta_path, encoding="utf-8") as f:
            data = yaml_safe_load(f)
        if not isinstance(data, dict):
            return _default_store()
        default = _default_store()
        meta = dict(default["meta"])
        if isinstance(data.get("meta"), dict):
            meta.update(data["meta"])
        return {
            "meta": meta,
            "radar_picks": dict(data.get("radar_picks") or {})
            if isinstance(data.get("radar_picks"), dict)
            else {},
            "hits": dict(data.get("hits") or {}) if isinstance(data.get("hits"), dict) else {},
            "badges": dict(data.get("badges") or {})
            if isinstance(data.get("badges"), dict)
            else {},
        }
    except (OSError, yaml.YAMLError):
        return _default_store()


def write_discovery(
    meta_path: str,
    store: dict[str, Any],
    now_dt: datetime | None = None,
) -> None:
    """Persists `output/meta/discovery.yaml` atomically."""
    ts = (now_dt or datetime.now(UTC)).isoformat()
    meta = dict(store.get("meta") or {})
    meta["schema_version"] = SCHEMA_VERSION
    meta["updated_at"] = ts
    payload = {
        "meta": meta,
        "radar_picks": dict(store.get("radar_picks") or {}),
        "hits": dict(store.get("hits") or {}),
        "badges": dict(store.get("badges") or {}),
    }
    dumped = yaml_safe_dump(payload, sort_keys=True, indent=2, allow_unicode=True)
    write_file(meta_path, dumped)


def _extract_line_title_artist(line: str, target_id: str) -> tuple[str, str]:
    match = _BULLET_META_RE.search(line)
    if match:
        return match.group(1).strip(), clean_artist_display(match.group(2).strip())
    return target_id, ""


def record_daily_radar_picks(
    output_dir: str,
    period_key: str,
    md_content: str,
    context: dict[str, Any],
    playlist_ids: list[str],
    now_dt: datetime | None = None,
) -> int:
    """
    Persists all song, forgotten, album, and long-spin picks from a daily report into
    `output/meta/discovery.yaml` so hits can be attributed indefinitely without backfill.
    """
    meta_path = os.path.join(output_dir, "meta", "discovery.yaml")
    prev_exists = os.path.isfile(meta_path)
    store = read_discovery(meta_path)

    today = _local_today(now_dt)
    if not store["meta"].get("tracking_started_at"):
        store["meta"]["tracking_started_at"] = today.isoformat()

    pitched_dt = parse_date(period_key) or today
    pitched_str = pitched_dt.isoformat()

    radar_by_id = {
        str(c["id"]).strip(): c for c in (context.get("radar_candidates") or []) if c.get("id")
    }
    forgotten_by_id = {
        str(c["id"]).strip(): c for c in (context.get("forgotten_candidates") or []) if c.get("id")
    }
    long_form = context.get("long_form_picks") or {}
    albums_by_id = {str(a["id"]).strip(): a for a in (long_form.get("albums") or []) if a.get("id")}
    sets_by_id = {
        str(s["id"]).strip(): s for s in (long_form.get("long_sets") or []) if s.get("id")
    }

    line_meta_by_id: dict[str, tuple[str, str, str]] = {}
    in_pick_section = False
    for line in md_content.splitlines():
        stripped = line.strip()
        if stripped.startswith(("## Today's Radar", "## Radar Picks", "## Deep Cuts")):
            in_pick_section = True
            continue
        if not in_pick_section:
            continue
        is_forgotten_line = "liked & forgotten" in stripped.lower()
        is_long_spin_line = "long spin" in stripped.lower()
        for vid in WATCH_ID_RE.findall(stripped):
            line_title, line_artist = _extract_line_title_artist(stripped, vid)
            hint = (
                "forgotten_song"
                if is_forgotten_line
                else ("long_spin" if is_long_spin_line else "")
            )
            line_meta_by_id.setdefault(vid, (line_title, line_artist, hint))
        for aid in ALBUM_ID_RE.findall(stripped):
            line_title, line_artist = _extract_line_title_artist(stripped, aid)
            line_meta_by_id.setdefault(aid, (line_title, line_artist, "full_album"))

    candidates_to_record: list[tuple[str, str, str, str, str, bool]] = []
    for vid in dict.fromkeys(playlist_ids):
        if vid in forgotten_by_id or line_meta_by_id.get(vid, ("", "", ""))[2] == "forgotten_song":
            cand = forgotten_by_id.get(vid) or {}
            lt, la, _ = line_meta_by_id.get(vid, (vid, "", ""))
            candidates_to_record.append(
                (
                    vid,
                    "forgotten_song",
                    str(cand.get("title") or lt),
                    str(cand.get("artists") or la),
                    str(cand.get("source") or "liked_songs"),
                    True,
                )
            )
        else:
            cand = radar_by_id.get(vid) or {}
            lt, la, _ = line_meta_by_id.get(vid, (vid, "", ""))
            candidates_to_record.append(
                (
                    vid,
                    "radar_song",
                    str(cand.get("title") or lt),
                    str(cand.get("artists") or la),
                    str(cand.get("shelf") or "daily_radar"),
                    True,
                )
            )

    for eid, (lt, la, hint) in line_meta_by_id.items():
        if eid in playlist_ids:
            continue
        if eid in albums_by_id or hint == "full_album":
            alb = albums_by_id.get(eid) or {}
            candidates_to_record.append(
                (
                    eid,
                    "full_album",
                    str(alb.get("title") or lt),
                    str(alb.get("artists") or la),
                    "albums_for_you",
                    False,
                )
            )
        elif eid in sets_by_id or hint == "long_spin":
            ls = sets_by_id.get(eid) or {}
            candidates_to_record.append(
                (
                    eid,
                    "long_spin",
                    str(ls.get("title") or lt),
                    str(ls.get("artists") or la),
                    str(ls.get("shelf") or "long_listens"),
                    False,
                )
            )

    radar_picks = store["radar_picks"]
    hits = store["hits"]
    current_ids = {eid for eid, *_ in candidates_to_record}
    newly_recorded = 0
    changed = not prev_exists

    # Prune replaced picks from the same period (e.g. nocturnal refresh) so Clean Sweep & hit rate stay accurate
    for eid in list(radar_picks):
        if eid in current_ids:
            continue
        existing = radar_picks[eid]
        prev_periods = list(existing.get("period_keys") or [])
        if period_key in prev_periods:
            remaining_periods = [p for p in prev_periods if p != period_key]
            changed = True
            if not remaining_periods and eid not in hits:
                del radar_picks[eid]
            else:
                existing["period_keys"] = remaining_periods

    for eid, kind, title, artist, shelf, in_playlist in candidates_to_record:
        existing = radar_picks.get(eid)
        if isinstance(existing, dict):
            prev_periods = list(existing.get("period_keys") or [])
            if period_key not in prev_periods:
                prev_periods.append(period_key)
                existing["period_keys"] = prev_periods
                changed = True
            if existing.get("pitched_date", "") > pitched_str:
                existing["pitched_date"] = pitched_str
                changed = True
            if in_playlist and not existing.get("in_playlist"):
                existing["in_playlist"] = True
                changed = True
        else:
            radar_picks[eid] = {
                "kind": kind,
                "title": title,
                "artist": artist,
                "shelf": shelf,
                "pitched_date": pitched_str,
                "period_keys": [period_key],
                "in_playlist": in_playlist,
            }
            newly_recorded += 1
            changed = True

    if changed:
        write_discovery(meta_path, store, now_dt=now_dt)

    return newly_recorded


def _load_liked_dates(
    output_dir: str,
    all_likes: list[dict[str, str]] | None = None,
) -> dict[str, date]:
    rows = (
        read_csv_rows(os.path.join(output_dir, "liked_songs.csv"))
        if all_likes is None
        else all_likes
    )
    tz = get_user_timezone()
    liked_by_vid: dict[str, date] = {}
    for row in rows:
        vid = (row.get("videoId") or "").strip()
        ts = parse_iso_timestamp(row.get("liked_at"))
        if not vid or not ts:
            continue
        liked_d = get_effective_listening_date(ts, tz=tz)
        if vid not in liked_by_vid or liked_d < liked_by_vid[vid]:
            liked_by_vid[vid] = liked_d
    return liked_by_vid


def _load_discover_shelf_index(
    output_dir: str,
    *,
    shared_context: PostSyncContext | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    tz = get_user_timezone()
    song_index: dict[str, dict[str, Any]] = {}
    album_index: dict[tuple[str, str], dict[str, Any]] = {}
    for rel_path, shelf_name in DISCOVER_SHELVES:
        rows = (
            shared_context.get_shelf_rows(rel_path)
            if shared_context is not None
            else read_csv_rows(os.path.join(output_dir, rel_path))
        )
        for row in rows:
            item_type = (row.get("type") or "").strip().lower()
            if item_type == "playlist":
                continue
            eid = (row.get("videoId") or row.get("id") or "").strip()
            ts = parse_iso_timestamp(row.get("first_seen"))
            if not eid or not ts:
                continue
            fs_date = get_effective_listening_date(ts, tz=tz)
            title = (row.get("title") or "").strip()
            artist_display = clean_artist_display(row.get("artists") or "")
            if item_type == "album":
                split_artists = clean_and_split_artists(artist_display)
                if title and split_artists:
                    alb_key = (title.lower(), split_artists[0].lower())
                    existing_alb = album_index.get(alb_key)
                    if existing_alb is None or fs_date < existing_alb["first_seen_date"]:
                        album_index[alb_key] = {
                            "id": eid,
                            "shelf": shelf_name,
                            "title": title,
                            "artist": artist_display,
                            "first_seen_date": fs_date,
                        }
                continue
            existing = song_index.get(eid)
            if existing is None or fs_date < existing["first_seen_date"]:
                song_index[eid] = {
                    "shelf": shelf_name,
                    "title": title,
                    "artist": artist_display,
                    "first_seen_date": fs_date,
                }
    return song_index, album_index


def _record_badge_event(
    badges: dict[str, dict[str, Any]],
    new_badge_events: list[dict[str, Any]],
    *,
    badge_id: str,
    event_key: str,
    event_date: str,
    detail: str,
) -> bool:
    badge_entry = badges.get(badge_id)
    if not isinstance(badge_entry, dict):
        badge_entry = {
            "title": BADGE_DEFINITIONS[badge_id],
            "count": 0,
            "first_date": "",
            "latest_date": "",
            "latest_detail": "",
            "events": [],
        }
        badges[badge_id] = badge_entry

    events: list[dict[str, str]] = list(badge_entry.get("events") or [])
    if any(e.get("key") == event_key for e in events):
        return False

    events.append({"key": event_key, "date": event_date, "detail": detail})
    events.sort(key=lambda e: (e.get("date", ""), e.get("key", "")))
    badge_entry["events"] = events
    badge_entry["count"] = len(events)
    badge_entry["first_date"] = events[0]["date"]
    badge_entry["latest_date"] = events[-1]["date"]
    badge_entry["latest_detail"] = events[-1]["detail"]

    new_badge_events.append(
        {
            "badge_id": badge_id,
            "title": badge_entry["title"],
            "count": badge_entry["count"],
            "date": event_date,
            "detail": detail,
        }
    )
    return True


def evaluate_discovery(
    output_dir: str,
    reference_date: date | None = None,
    now_dt: datetime | None = None,
    *,
    parsed_rows: list[tuple[date, dict[str, str]]] | None = None,
    all_likes: list[dict[str, str]] | None = None,
    existing_store: dict[str, Any] | None = None,
    shared_context: PostSyncContext | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Evaluates listening history and liked songs against `radar_picks` (Tier 2) and
    `DISCOVER_SHELVES` (Tier 1) strictly from `tracking_started_at` forward (no backfill).
    """
    meta_path = os.path.join(output_dir, "meta", "discovery.yaml")
    store = read_discovery(meta_path) if existing_store is None else existing_store

    default_start = reference_date or _local_today(now_dt)
    if not store["meta"].get("tracking_started_at"):
        store["meta"]["tracking_started_at"] = default_start.isoformat()
    tracking_start = parse_date(store["meta"]["tracking_started_at"]) or default_start

    effective_rows = (
        parsed_rows
        if parsed_rows is not None
        else (
            shared_context.parsed_history
            if shared_context is not None
            else load_parsed_history(output_dir)
        )
    )
    effective_likes = (
        all_likes
        if all_likes is not None
        else (shared_context.liked_rows if shared_context is not None else None)
    )
    liked_by_vid = _load_liked_dates(output_dir, all_likes=effective_likes)
    shelf_index, shelf_album_index = _load_discover_shelf_index(
        output_dir, shared_context=shared_context
    )

    radar_picks: dict[str, dict[str, Any]] = store["radar_picks"]
    hits: dict[str, dict[str, Any]] = store["hits"]
    badges: dict[str, dict[str, Any]] = store["badges"]

    new_hits: list[dict[str, Any]] = []
    new_badge_events: list[dict[str, Any]] = []

    first_play_by_vid: dict[str, date] = {}
    first_play_by_artist: dict[str, date] = {}
    first_play_by_album: dict[tuple[str, str], date] = {}
    artist_play_dates: dict[str, list[date]] = defaultdict(list)

    album_picks_by_key: dict[tuple[str, str], tuple[str, dict[str, Any], date]] = {}
    for aid, pick in radar_picks.items():
        if pick.get("kind") == "full_album":
            p_dt = parse_date(pick.get("pitched_date"))
            alb_title = str(pick.get("title") or "").strip().lower()
            alb_artists = clean_and_split_artists(pick.get("artist"))
            if p_dt and alb_title and alb_artists:
                album_picks_by_key[(alb_title, alb_artists[0].lower())] = (aid, pick, p_dt)

    album_unique_tracks: dict[str, dict[str, date]] = defaultdict(dict)

    for play_date, row in effective_rows:
        vid = (row.get("videoId") or "").strip()
        title = (row.get("title") or "").strip()
        artist_display = clean_artist_display(row.get("artists") or "")
        split_artists = clean_and_split_artists(row.get("artists") or "")

        if vid and vid not in first_play_by_vid:
            first_play_by_vid[vid] = play_date
        for name in split_artists:
            low = name.lower()
            if low not in first_play_by_artist:
                first_play_by_artist[low] = play_date
            artist_play_dates[low].append(play_date)
        album_low = (row.get("album") or "").strip().lower()
        if album_low and split_artists:
            alb_k = (album_low, split_artists[0].lower())
            if alb_k not in first_play_by_album:
                first_play_by_album[alb_k] = play_date

        if play_date < tracking_start:
            continue

        # Tier 2a: Daily Radar song / forgotten / long_spin hit
        if vid and vid in radar_picks and radar_picks[vid].get("kind") != "full_album":
            pick = radar_picks[vid]
            pitched_dt = parse_date(pick.get("pitched_date")) or tracking_start
            if play_date >= pitched_dt:
                existing_hit = hits.get(vid)
                if not existing_hit or existing_hit.get("tier") != "radar":
                    liked_dt = liked_by_vid.get(vid)
                    liked_str = liked_dt.isoformat() if liked_dt and liked_dt >= pitched_dt else ""
                    hit_entry = {
                        "tier": "radar",
                        "kind": str(pick.get("kind") or "radar_song"),
                        "title": title or str(pick.get("title") or vid),
                        "artist": artist_display or str(pick.get("artist") or ""),
                        "source": "daily_radar",
                        "pitched_date": pitched_dt.isoformat(),
                        "first_played_date": play_date.isoformat(),
                        "liked_date": liked_str,
                        "same_day": 0 <= (play_date - pitched_dt).days <= 1,
                        "url": ytm_watch_url(vid),
                    }
                    hits[vid] = hit_entry
                    new_hits.append({"id": vid, **hit_entry})

        # Tier 2b: Full Album pick match (or Tier 1 albums_for_you shelf album hit)
        if album_low and split_artists:
            alb_key = (album_low, split_artists[0].lower())
            alb_match = album_picks_by_key.get(alb_key)
            if alb_match is not None:
                aid, alb_pick, pitched_dt = alb_match
                if play_date >= pitched_dt:
                    t_key = vid or title.lower()
                    if t_key and t_key not in album_unique_tracks[aid]:
                        album_unique_tracks[aid][t_key] = play_date
                    if aid not in hits:
                        hit_entry = {
                            "tier": "radar",
                            "kind": "full_album",
                            "title": str(alb_pick.get("title") or row.get("album") or aid),
                            "artist": str(alb_pick.get("artist") or artist_display),
                            "source": "daily_radar",
                            "pitched_date": pitched_dt.isoformat(),
                            "first_played_date": play_date.isoformat(),
                            "liked_date": "",
                            "same_day": 0 <= (play_date - pitched_dt).days <= 1,
                            "url": ytm_entity_url(aid),
                        }
                        hits[aid] = hit_entry
                        new_hits.append({"id": aid, **hit_entry})
            elif alb_key in shelf_album_index:
                shelf_alb = shelf_album_index[alb_key]
                aid = shelf_alb["id"]
                fs_date = shelf_alb["first_seen_date"]
                if (
                    play_date >= fs_date
                    and first_play_by_album.get(alb_key, play_date) >= fs_date
                    and aid not in hits
                ):
                    hit_entry = {
                        "tier": "shelf",
                        "kind": "shelf_album",
                        "title": shelf_alb["title"],
                        "artist": shelf_alb["artist"],
                        "source": shelf_alb["shelf"],
                        "pitched_date": fs_date.isoformat(),
                        "first_played_date": play_date.isoformat(),
                        "liked_date": "",
                        "same_day": False,
                        "url": ytm_entity_url(aid),
                    }
                    hits[aid] = hit_entry
                    new_hits.append({"id": aid, **hit_entry})

        # Tier 1: Discover Shelf organic hit (Daily Radar takes precedence)
        if vid and vid in shelf_index and vid not in radar_picks:
            shelf_entry = shelf_index[vid]
            fs_date: date = shelf_entry["first_seen_date"]
            if (
                play_date >= fs_date
                and first_play_by_vid.get(vid, play_date) >= fs_date
                and vid not in hits
            ):
                hit_entry = {
                    "tier": "shelf",
                    "kind": "shelf_song",
                    "title": title or shelf_entry["title"] or vid,
                    "artist": artist_display or shelf_entry["artist"],
                    "source": shelf_entry["shelf"],
                    "pitched_date": fs_date.isoformat(),
                    "first_played_date": play_date.isoformat(),
                    "liked_date": "",
                    "same_day": False,
                    "url": ytm_watch_url(vid),
                }
                hits[vid] = hit_entry
                new_hits.append({"id": vid, **hit_entry})

    # Refresh liked_date on existing Daily Radar hits
    for eid, hit in hits.items():
        if hit.get("tier") == "radar" and hit.get("kind") != "full_album":
            liked_dt = liked_by_vid.get(eid)
            pitched_dt = parse_date(hit.get("pitched_date"))
            if liked_dt and pitched_dt and liked_dt >= pitched_dt and not hit.get("liked_date"):
                hit["liked_date"] = liked_dt.isoformat()

    # Evaluate the 6 counted repeatable badges (xN)
    picks_by_period: dict[str, list[str]] = defaultdict(list)
    for eid, pick in radar_picks.items():
        if pick.get("kind") in ("radar_song", "forgotten_song"):
            for p_key in pick.get("period_keys") or []:
                picks_by_period[str(p_key)].append(eid)

    for eid, hit in sorted(hits.items()):
        if hit.get("tier") != "radar":
            continue
        detail = f"{hit['title']} — {hit['artist']}" if hit.get("artist") else str(hit["title"])
        pitched_dt = parse_date(hit.get("pitched_date"))

        if hit.get("same_day"):
            _record_badge_event(
                badges,
                new_badge_events,
                badge_id="same_day_spin",
                event_key=f"same_day:{eid}",
                event_date=str(hit.get("first_played_date") or ""),
                detail=detail,
            )

        if hit.get("kind") == "forgotten_song":
            _record_badge_event(
                badges,
                new_badge_events,
                badge_id="time_capsule",
                event_key=f"time_capsule:{eid}",
                event_date=str(hit.get("first_played_date") or ""),
                detail=detail,
            )

        liked_dt = parse_date(hit.get("liked_date"))
        if liked_dt and pitched_dt and 0 <= (liked_dt - pitched_dt).days <= 2:
            _record_badge_event(
                badges,
                new_badge_events,
                badge_id="instant_classic",
                event_key=f"instant_classic:{eid}",
                event_date=liked_dt.isoformat(),
                detail=detail,
            )

        if pitched_dt and hit.get("kind") != "full_album":
            hit_artists = clean_and_split_artists(hit.get("artist"))
            if hit_artists:
                artist_low = hit_artists[0].lower()
                if first_play_by_artist.get(artist_low, pitched_dt) >= pitched_dt:
                    window_end = pitched_dt + timedelta(days=14)
                    qualifying = [
                        d
                        for d in artist_play_dates.get(artist_low, [])
                        if pitched_dt <= d <= window_end and d >= tracking_start
                    ]
                    if len(qualifying) >= 5:
                        fifth_date = sorted(qualifying)[4]
                        _record_badge_event(
                            badges,
                            new_badge_events,
                            badge_id="rabbit_hole",
                            event_key=f"rabbit_hole:{artist_low}",
                            event_date=fifth_date.isoformat(),
                            detail=f"{hit_artists[0]} ({len(qualifying)} plays)",
                        )

    for p_key, p_eids in sorted(picks_by_period.items()):
        if len(p_eids) >= 2 and all(
            eid in hits and hits[eid].get("tier") == "radar" for eid in p_eids
        ):
            sweep_date = max(str(hits[eid].get("first_played_date") or "") for eid in p_eids)
            _record_badge_event(
                badges,
                new_badge_events,
                badge_id="clean_sweep",
                event_key=f"clean_sweep:{p_key}",
                event_date=sweep_date,
                detail=f"{p_key} ({len(p_eids)}/{len(p_eids)} picks)",
            )

    for aid, track_dates in sorted(album_unique_tracks.items()):
        if len(track_dates) >= 5:
            fifth_date = sorted(track_dates.values())[4]
            alb_pick = radar_picks[aid]
            alb_label = (
                f"{alb_pick['title']} — {alb_pick['artist']}"
                if alb_pick.get("artist")
                else str(alb_pick.get("title") or aid)
            )
            _record_badge_event(
                badges,
                new_badge_events,
                badge_id="front_to_back",
                event_key=f"front_to_back:{aid}",
                event_date=fifth_date.isoformat(),
                detail=f"{alb_label} ({len(track_dates)} tracks)",
            )

    return store, new_hits, new_badge_events


def get_discovery_summary(
    output_dir: str,
    store: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Computes scoreboard totals, badges, and recent hits from `discovery.yaml`."""
    effective_store = (
        read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
        if store is None
        else store
    )
    tracking_started_at = str((effective_store.get("meta") or {}).get("tracking_started_at") or "")
    radar_picks = effective_store.get("radar_picks") or {}
    hits = effective_store.get("hits") or {}
    badges = effective_store.get("badges") or {}

    radar_hit_items = [
        {"id": eid, **entry} for eid, entry in hits.items() if entry.get("tier") == "radar"
    ]
    shelf_hit_items = [
        {"id": eid, **entry} for eid, entry in hits.items() if entry.get("tier") == "shelf"
    ]
    radar_likes = sum(1 for item in radar_hit_items if item.get("liked_date"))
    radar_pitched = len(radar_picks)
    hit_rate_pct = round((len(radar_hit_items) / radar_pitched) * 100, 1) if radar_pitched else 0.0

    recent_hits = sorted(
        [{"id": eid, **entry} for eid, entry in hits.items()],
        key=lambda x: (str(x.get("first_played_date") or ""), str(x.get("title") or "").lower()),
        reverse=True,
    )

    badge_rows = sorted(
        [{"id": bid, **entry} for bid, entry in badges.items() if int(entry.get("count") or 0) > 0],
        key=lambda b: (-int(b.get("count") or 0), str(b.get("latest_date") or "")),
    )

    return {
        "tracking_started_at": tracking_started_at,
        "radar_pitched": radar_pitched,
        "radar_hits": len(radar_hit_items),
        "radar_likes": radar_likes,
        "shelf_hits": len(shelf_hit_items),
        "hit_rate_pct": hit_rate_pct,
        "badges": badge_rows,
        "recent_hits": recent_hits,
    }


def get_period_discovery(
    output_dir: str,
    start_date: date,
    end_date: date,
    store: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Returns period-filtered discovery hits, badge increments, and summary stats for reports."""
    effective_store = (
        read_discovery(os.path.join(output_dir, "meta", "discovery.yaml"))
        if store is None
        else store
    )
    tracking_started_at = str((effective_store.get("meta") or {}).get("tracking_started_at") or "")
    if not tracking_started_at:
        return {}

    start_iso = start_date.isoformat()
    end_iso = end_date.isoformat()
    hits = effective_store.get("hits") or {}
    badges = effective_store.get("badges") or {}

    radar_hits = [
        {"id": eid, **entry}
        for eid, entry in hits.items()
        if entry.get("tier") == "radar"
        and start_iso <= str(entry.get("first_played_date") or "") <= end_iso
    ]
    shelf_hits = [
        {"id": eid, **entry}
        for eid, entry in hits.items()
        if entry.get("tier") == "shelf"
        and start_iso <= str(entry.get("first_played_date") or "") <= end_iso
    ]

    radar_hits.sort(
        key=lambda x: (str(x.get("first_played_date") or ""), str(x.get("title") or "").lower()),
        reverse=True,
    )
    shelf_hits.sort(
        key=lambda x: (str(x.get("first_played_date") or ""), str(x.get("title") or "").lower()),
        reverse=True,
    )

    badge_events: list[dict[str, Any]] = []
    for bid, b_entry in badges.items():
        for idx, ev in enumerate(b_entry.get("events") or [], start=1):
            ev_date = str(ev.get("date") or "")
            if start_iso <= ev_date <= end_iso:
                badge_events.append(
                    {
                        "badge_id": bid,
                        "title": b_entry.get("title", BADGE_DEFINITIONS.get(bid, bid)),
                        "occurrence": idx,
                        "total_count": int(b_entry.get("count") or idx),
                        "date": ev_date,
                        "detail": str(ev.get("detail") or ""),
                    }
                )
    badge_events.sort(key=lambda b: (b["date"], b["title"]), reverse=True)

    if not radar_hits and not shelf_hits and not badge_events:
        return {}

    return {
        "radar_hits": radar_hits,
        "shelf_hits": shelf_hits,
        "badge_events": badge_events,
        "summary": get_discovery_summary(output_dir, store=effective_store),
    }


def sync_discovery(
    output_dir: str = "output",
    reference_date: date | None = None,
    now_dt: datetime | None = None,
    *,
    parsed_rows: list[tuple[date, dict[str, str]]] | None = None,
    all_likes: list[dict[str, str]] | None = None,
    shared_context: PostSyncContext | None = None,
) -> dict[str, Any]:
    """Evaluates discovery hits & badges and persists `output/meta/discovery.yaml` when changed."""
    meta_path = os.path.join(output_dir, "meta", "discovery.yaml")
    prev_exists = os.path.isfile(meta_path)
    prev_store = read_discovery(meta_path)
    prev_hits = copy.deepcopy(prev_store["hits"])
    prev_badges = copy.deepcopy(prev_store["badges"])
    prev_started = prev_store["meta"].get("tracking_started_at")

    store, new_hits, new_badge_events = evaluate_discovery(
        output_dir=output_dir,
        reference_date=reference_date,
        now_dt=now_dt,
        parsed_rows=parsed_rows,
        all_likes=all_likes,
        existing_store=prev_store,
        shared_context=shared_context,
    )

    changed = (
        not prev_exists
        or store["hits"] != prev_hits
        or store["badges"] != prev_badges
        or store["meta"].get("tracking_started_at") != prev_started
    )
    if changed:
        write_discovery(meta_path, store, now_dt=now_dt)

    summary = get_discovery_summary(output_dir, store=store)
    return {
        "changed": changed,
        "new_hits": len(new_hits),
        "new_badges": len(new_badge_events),
        "radar_hits": summary["radar_hits"],
        "radar_likes": summary["radar_likes"],
        "shelf_hits": summary["shelf_hits"],
    }
