"""Album artwork selection and thumbnail resolution for On the Turntable email digests."""

import functools
import logging
import re
import threading
from collections import Counter, defaultdict
from datetime import date
from typing import Any
from urllib.parse import urlparse

import requests
from ytmusicapi import YTMusic

from src.api import get_thread_client
from src.reports.telemetry import clean_and_split_artists, clean_artist_display, ytm_watch_url

logger = logging.getLogger(__name__)

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ALLOWED_ARTWORK_HOSTS = frozenset({"yt3.googleusercontent.com", "lh3.googleusercontent.com"})
_artwork_local = threading.local()


def extract_square_thumbnail_url(
    thumbnails: list[dict[str, Any]] | None,
    target_size: int = 226,
) -> str | None:
    """Returns the best square Google artwork URL (>= target_size when available)."""
    if not thumbnails:
        return None

    square_candidates: list[tuple[int, str]] = []
    for thumb in thumbnails:
        if not isinstance(thumb, dict):
            continue
        url = str(thumb.get("url") or "").strip()
        try:
            width = int(thumb.get("width") or 0)
            height = int(thumb.get("height") or 0)
        except (ValueError, TypeError):
            continue
        if width <= 0 or width != height:
            continue
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or (parsed.hostname or "").lower() not in _ALLOWED_ARTWORK_HOSTS
        ):
            continue
        square_candidates.append((width, url))

    if not square_candidates:
        return None

    square_candidates.sort(key=lambda pair: pair[0])
    for width, url in square_candidates:
        if width >= target_size:
            return url
    return square_candidates[-1][1]


def _get_public_client(timeout: float = 5.0) -> YTMusic:
    cached = getattr(_artwork_local, "public_client", None)
    cached_timeout = getattr(_artwork_local, "public_timeout", None)
    if cached is None or cached_timeout != timeout:
        session = requests.Session()
        session.request = functools.partial(session.request, timeout=timeout)  # type: ignore[method-assign]
        cached = YTMusic(requests_session=session)
        _artwork_local.public_client = cached
        _artwork_local.public_timeout = timeout
    return cached


def _extract_watch_thumbnails(
    payload: Any,
    target_size: int = 226,
) -> str | None:
    if not isinstance(payload, dict):
        return None
    tracks = payload.get("tracks")
    if not isinstance(tracks, list) or not tracks or not isinstance(tracks[0], dict):
        return None
    primary = tracks[0]
    url = extract_square_thumbnail_url(primary.get("thumbnail"), target_size=target_size)
    if url:
        return url
    counterpart = primary.get("counterpart")
    if isinstance(counterpart, dict):
        return extract_square_thumbnail_url(counterpart.get("thumbnail"), target_size=target_size)
    return None


def fetch_square_thumbnail(video_id: str, *, timeout: float = 5.0) -> str | None:
    """Fetches a native square album-art URL via YTM watch-playlist metadata (`/youtubei/v1/next`)."""
    vid = (video_id or "").strip()
    if not _VIDEO_ID_RE.match(vid):
        return None

    payload: Any = None
    try:
        auth_client = get_thread_client()
    except Exception:
        auth_client = None

    if auth_client is not None:
        try:
            payload = auth_client.get_watch_playlist(videoId=vid, limit=1)
        except Exception as exc:
            logger.debug("Authenticated artwork lookup failed for %s: %s", vid, exc)
            if "No content returned" in str(exc):
                return None

    if payload is None:
        try:
            payload = _get_public_client(timeout=timeout).get_watch_playlist(videoId=vid, limit=1)
        except Exception as exc:
            logger.debug("Public artwork lookup failed for %s: %s", vid, exc)
            return None

    return _extract_watch_thumbnails(payload)


def select_turntable_selections(
    parsed_rows: list[tuple[date, dict[str, str]]],
    start_date: date,
    end_date: date,
    *,
    max_items: int = 4,
    min_items: int = 2,
) -> list[dict[str, Any]]:
    """
    Selects 2-4 top-played releases for the On the Turntable visual shelf.

    Ranks by artist total plays first (1 top release per artist) to mirror
    Heavy Rotation, then fills any remaining slots with additional distinct albums.
    """
    if max_items <= 0:
        return []

    artist_totals: Counter[str] = Counter()
    artist_display_by_key: dict[str, str] = {}
    release_counts: Counter[tuple[str, str]] = Counter()
    release_meta: dict[tuple[str, str], dict[str, Any]] = {}
    release_vids: dict[tuple[str, str], list[str]] = defaultdict(list)

    for play_date, row in parsed_rows:
        if not (start_date <= play_date <= end_date):
            continue
        raw_artist = row.get("artists", "")
        split_artists = clean_and_split_artists(raw_artist)
        primary_artist = split_artists[0] if split_artists else clean_artist_display(raw_artist)
        if not primary_artist:
            continue

        artist_key = primary_artist.lower()
        canonical_artist = artist_display_by_key.setdefault(artist_key, primary_artist)
        artist_totals[artist_key] += 1

        title = (row.get("title") or "").strip()
        album = (row.get("album") or "").strip() or title
        if not album:
            continue

        rel_key = (artist_key, album.lower())
        release_counts[rel_key] += 1
        if rel_key not in release_meta:
            release_meta[rel_key] = {
                "artist": canonical_artist,
                "album": album,
                "title": title or album,
            }

        vid = (row.get("videoId") or "").strip()
        if vid and vid not in release_vids[rel_key]:
            release_vids[rel_key].append(vid)

    if not release_counts:
        return []

    releases_by_artist: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for rel_key in release_counts:
        releases_by_artist[rel_key[0]].append(rel_key)
    for keys in releases_by_artist.values():
        keys.sort(key=lambda k: (-release_counts[k], release_meta[k]["album"].lower()))

    ordered_artists = sorted(
        releases_by_artist.keys(),
        key=lambda a: (-artist_totals[a], artist_display_by_key[a].lower()),
    )

    chosen_keys: list[tuple[str, str]] = []
    # Pass 1: top release for each top artist (mirrors Heavy Rotation)
    for artist_key in ordered_artists:
        if len(chosen_keys) >= max_items:
            break
        chosen_keys.append(releases_by_artist[artist_key][0])

    # Pass 2: fill remaining slots with additional distinct albums
    if len(chosen_keys) < max_items:
        remaining = [k for k in release_counts if k not in chosen_keys]
        remaining.sort(
            key=lambda k: (
                -release_counts[k],
                -artist_totals[k[0]],
                release_meta[k]["album"].lower(),
            )
        )
        for rel_key in remaining:
            if len(chosen_keys) >= max_items:
                break
            chosen_keys.append(rel_key)

    if len(chosen_keys) < min_items:
        return []

    selections: list[dict[str, Any]] = []
    for rel_key in chosen_keys:
        meta = release_meta[rel_key]
        vids = release_vids[rel_key]
        selections.append(
            {
                "artist": meta["artist"],
                "album": meta["album"],
                "title": meta["title"],
                "plays": release_counts[rel_key],
                "video_ids": vids[:2],
                "url": ytm_watch_url(vids[0]) if vids else "",
                "thumbnail_url": None,
            }
        )
    return selections


def resolve_turntable_artwork(
    parsed_rows: list[tuple[date, dict[str, str]]],
    start_date: date,
    end_date: date,
    *,
    max_items: int = 4,
    min_items: int = 2,
    fetch_fn=None,
) -> list[dict[str, Any]]:
    """
    Selects 2-4 top plays on the turntable and resolves square album art when available.

    Top plays without a public thumbnail are preserved in rank order with
    `thumbnail_url=None` so the email template renders a styled vinyl placeholder.
    """
    selections = select_turntable_selections(
        parsed_rows,
        start_date,
        end_date,
        max_items=max_items,
        min_items=min_items,
    )
    if not selections:
        return []

    resolver = fetch_square_thumbnail if fetch_fn is None else fetch_fn
    resolved: list[dict[str, Any]] = []
    for item in selections:
        thumb_url: str | None = None
        for vid in item.get("video_ids") or []:
            thumb_url = resolver(vid)
            if thumb_url:
                break
        if not thumb_url:
            logger.warning(
                "Turntable artwork unresolved for %s — %s (videoIds=%s); using placeholder sleeve",
                item["artist"],
                item["album"],
                item.get("video_ids") or [],
            )
        resolved.append(
            {
                "artist": item["artist"],
                "album": item["album"],
                "title": item["title"],
                "plays": item["plays"],
                "url": item["url"],
                "thumbnail_url": thumb_url,
            }
        )
    return resolved
