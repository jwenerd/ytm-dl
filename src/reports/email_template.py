"""HTML email template generator for YTM-DL listening reports.

Produces an Editorial Zine / Vinyl OBI Strip dark-themed HTML email compatible
with Gmail (mobile and desktop), Apple Mail, and standard email clients, rotating
color palettes via `src/reports/palettes.py`.
"""

import html
import re
from typing import Any
from urllib.parse import urlparse

from src.markdown import ascii_bar
from src.reports.milestones import format_milestone_summary
from src.reports.palettes import (
    EMAIL_THEMES,
    EmailTheme,
    select_email_theme,
)

__all__ = [
    "EMAIL_THEMES",
    "EmailTheme",
    "_render_obsessions_block",
    "_render_turntable_artwork",
    "markdown_to_email_html",
    "select_email_theme",
]

_MILESTONES_URL = "https://github.com/jwenerd/ytm-dl/blob/main-output/output/MILESTONES.md"
_PLAYLIST_URL_RE = re.compile(r"https://music\.youtube\.com/playlist\?list=[A-Za-z0-9_-]+")
_COMPACT_STATS_RE = re.compile(
    r"(\d+)\s+plays\s*·\s*([^·]+?)\s*·\s*(\d+)\s+artists\s*·\s*(\d+)\s+new\s+artists",
    re.IGNORECASE,
)
_SPIN_LINE_RE = re.compile(r"^\*\*The Spin:?\*\*:?\s*(.+)$", re.IGNORECASE)
_ALLOWED_LINK_HOSTS = frozenset(
    {"music.youtube.com", "www.youtube.com", "youtube.com", "github.com"}
)
_ALLOWED_IMAGE_HOSTS = frozenset({"yt3.googleusercontent.com", "lh3.googleusercontent.com"})


def _escape(text: str) -> str:
    return html.escape(text, quote=True)


def _encode_non_bmp_entities(html_doc: str) -> str:
    """Encodes supplementary-plane Unicode (> U+FFFF) as ASCII numeric HTML entities.

    Google Apps Script's GmailApp bridge can corrupt UTF-16 surrogate pairs via
    CESU-8 / Modified UTF-8, turning each emoji into six U+FFFD replacement chars.
    Numeric character references keep the payload ASCII-safe for those codepoints
    while preserving BMP typography (such as em-dashes and curly apostrophes).
    """
    return "".join(f"&#{ord(ch)};" if ord(ch) > 0xFFFF else ch for ch in html_doc)


def _sanitize_url(raw_url: str | None) -> str | None:
    """Validates an HTTPS URL against the allowed host set and strips unsafe characters."""
    cleaned = (raw_url or "").strip()
    if not cleaned or any(ord(c) < 32 or ord(c) == 127 or c in " \t\r\n\"'<>" for c in cleaned):
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in _ALLOWED_LINK_HOSTS:
        return None
    return cleaned


def _sanitize_image_url(raw_url: str | None) -> str | None:
    """Validates an HTTPS album artwork URL against the allowed Google image hosts."""
    cleaned = (raw_url or "").strip()
    if not cleaned or any(ord(c) < 32 or ord(c) == 127 or c in " \t\r\n\"'<>" for c in cleaned):
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in _ALLOWED_IMAGE_HOSTS:
        return None
    return cleaned


def _truncate_label(text: str, max_len: int = 24) -> str:
    """Truncates a card caption label cleanly with an ellipsis."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def _artist_monogram(artist: str) -> str:
    """Builds a 1-2 character uppercase monogram for placeholder vinyl sleeves."""
    words = [w for w in re.split(r"[^A-Za-z0-9]+", artist or "") if w]
    if not words:
        return "LP"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _render_turntable_artwork(
    items: list[dict[str, Any]],
    theme: EmailTheme,
) -> str:
    """
    Renders a 2-4 sleeve visual shelf for the 'On the Turntable' section.

    Top plays with resolved square album art render crisp 132x132 <img> sleeves;
    top plays without an image still appear in rank order as styled vinyl-sleeve
    placeholders matching the active theme palette.
    """
    valid_items = [item for item in (items or []) if isinstance(item, dict)][:4]
    if len(valid_items) < 2:
        return ""

    tile_size = 132
    accents = theme["callout_accents"]
    cells: list[str] = []

    for idx, item in enumerate(valid_items):
        album = str(item.get("album") or item.get("title") or "").strip()
        artist = str(item.get("artist") or "").strip()
        plays = int(item.get("plays") or 0)
        safe_link = _sanitize_url(str(item.get("url") or ""))
        safe_img = _sanitize_image_url(str(item.get("thumbnail_url") or ""))

        alt_text = f"{album} — {artist}" if album and artist else (album or artist or "Album art")
        if safe_img:
            art_inner = (
                f'<img src="{_escape(safe_img)}" alt="{_escape(alt_text)}" '
                f'width="{tile_size}" height="{tile_size}" '
                f'style="display: block; width: {tile_size}px; height: {tile_size}px; '
                f"border-radius: 4px; border: 1px solid {theme['border']}; "
                f'background-color: {theme["obi_bg"]};" />'
            )
            if safe_link:
                sleeve_html = (
                    f'<a href="{_escape(safe_link)}" style="text-decoration: none; display: block;">'
                    f"{art_inner}</a>"
                )
            else:
                sleeve_html = art_inner
        else:
            accent = accents[idx % len(accents)]
            monogram = _escape(_artist_monogram(artist or album))
            placeholder_box = (
                f'<table role="presentation" width="{tile_size}" height="{tile_size}" '
                f'cellpadding="0" cellspacing="0" '
                f'style="width: {tile_size}px; height: {tile_size}px; '
                f"background-color: {theme['obi_bg']}; border: 1px solid {theme['border']}; "
                f'border-top: 2px solid {accent}; border-radius: 4px;">'
                f'<tr><td align="center" valign="middle" style="padding: 8px;">'
                f'<div style="font-family: Georgia, serif; font-size: 26px; font-weight: 700; '
                f'letter-spacing: 0.06em; color: {accent}; line-height: 1.1;">{monogram}</div>'
                f'<div style="margin-top: 6px; font-family: ui-monospace, SFMono-Regular, Menlo, '
                f"Monaco, Consolas, monospace; font-size: 9px; letter-spacing: 0.1em; "
                f'color: {theme["text_muted"]}; text-transform: uppercase;">SLEEVE // LP</div>'
                f"</td></tr></table>"
            )
            if safe_link:
                sleeve_html = (
                    f'<a href="{_escape(safe_link)}" style="text-decoration: none; display: block;">'
                    f"{placeholder_box}</a>"
                )
            else:
                sleeve_html = placeholder_box

        title_display = _escape(_truncate_label(album or artist, 22))
        if safe_link:
            title_html = (
                f'<a href="{_escape(safe_link)}" style="color: {theme["text_primary"]}; '
                f'text-decoration: none; font-weight: 600;">{title_display}</a>'
            )
        else:
            title_html = (
                f'<span style="color: {theme["text_primary"]}; font-weight: 600;">'
                f"{title_display}</span>"
            )

        artist_short = _escape(_truncate_label(artist, 18))
        meta_parts: list[str] = []
        if artist_short:
            meta_parts.append(artist_short)
        if plays > 0:
            meta_parts.append(f"{plays}&times;")
        meta_line = " &middot; ".join(meta_parts)

        cells.append(
            f'<td width="{tile_size}" valign="top" style="width: {tile_size}px; vertical-align: top;">'
            f"{sleeve_html}"
            f'<div style="margin-top: 7px; font-size: 11.5px; line-height: 1.3; '
            f"font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;\">"
            f"{title_html}</div>"
            f'<div style="margin-top: 2px; font-size: 10.5px; line-height: 1.3; '
            f"color: {theme['text_muted']}; "
            f'font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;">'
            f"{meta_line}</div>"
            f"</td>"
        )

    spacer = '<td width="10" style="width: 10px; font-size: 1px; line-height: 1px;">&nbsp;</td>'
    row_html = spacer.join(cells)
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" '
        'style="margin: 12px 0 16px 0;">'
        f"<tr>{row_html}</tr>"
        "</table>"
    )


def _format_emphasis(escaped_text: str, theme: EmailTheme) -> str:
    """Applies bold and italic formatting to already HTML-escaped text."""
    out = re.sub(
        r"\*\*([^*]+)\*\*",
        rf'<strong style="font-weight: 600; color: {theme["text_primary"]};">\1</strong>',
        escaped_text,
    )
    return re.sub(
        r"\*([^*]+)\*",
        rf'<em style="font-style: italic; color: {theme["text_italic"]};">\1</em>',
        out,
    )


def _format_inline(text: str, theme: EmailTheme | None = None) -> str:
    """Formats markdown inline styles (code, allowlisted links, bold, italic) safely."""
    t = theme or EMAIL_THEMES[0]
    tokens: list[str] = []

    def _stash(html_fragment: str) -> str:
        placeholder = f"\x00TOK{len(tokens)}\x00"
        tokens.append(html_fragment)
        return placeholder

    def _replace_code(match: re.Match[str]) -> str:
        code_style = (
            "font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; "
            f"font-size: 12px; background: {t['code_bg']}; padding: 2px 6px; "
            f"border-radius: 4px; color: {t['code_fg']};"
        )
        return _stash(f'<code style="{code_style}">{_escape(match.group(1))}</code>')

    def _replace_link(match: re.Match[str]) -> str:
        label_html = _format_emphasis(_escape(match.group(1)), t)
        safe_url = _sanitize_url(match.group(2))
        if not safe_url:
            return _stash(label_html)
        return _stash(
            f'<a href="{_escape(safe_url)}" style="color: {t["link"]}; '
            f'text-decoration: none; border-bottom: 1px dotted {t["link"]};">{label_html}</a>'
        )

    tokenized = text.replace("\x00", "")
    tokenized = re.sub(r"`([^`]+)`", _replace_code, tokenized)
    tokenized = re.sub(
        r"\[([^\]]+)\]\((https?://(?:[^()\s]|\([^()\s]*\))+)\)",
        _replace_link,
        tokenized,
    )
    out = _format_emphasis(_escape(tokenized), t)
    for idx, fragment in enumerate(tokens):
        out = out.replace(f"\x00TOK{idx}\x00", fragment)
    return out


def _infer_cadence(context: dict[str, Any] | None, doc_title: str) -> str:
    """Resolves report cadence from context or falls back to document title keywords."""
    raw = str((context or {}).get("cadence") or "").strip().lower()
    if raw in ("daily", "weekly", "monthly"):
        return raw
    title_lower = doc_title.lower()
    if "weekly" in title_lower:
        return "weekly"
    if "monthly" in title_lower:
        return "monthly"
    return "daily"


def _render_preheader(
    spin_headline: str,
    telemetry: dict[str, Any],
    doc_title: str,
) -> str:
    """Renders an invisible inbox preview preheader overriding client boilerplate."""
    lead = spin_headline or doc_title
    total = int(telemetry.get("total_tracks") or 0)
    if total > 0:
        dur = str(telemetry.get("total_duration_display", "0m")).upper()
        artists = int(telemetry.get("unique_artists_count") or 0)
        preview_text = f"{lead} — {total} spins / {dur} / {artists} artists"
    else:
        preview_text = lead
    spacer = "&zwnj;&nbsp;" * 24
    return (
        '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;'
        'font-size:1px;line-height:1px;color:transparent;opacity:0;">'
        f"{_escape(preview_text)} {spacer}"
        "</div>"
    )


def _render_obi_ledger(
    telemetry: dict[str, Any],
    theme: EmailTheme,
    playlist_url: str | None = None,
    cadence: str = "daily",
) -> str:
    """
    Renders a single-line Vinyl OBI / Editorial Zine ledger bar bounded by thin hairlines,
    with an inline 'Play Crate' (daily) or 'Full Ledger' (weekly/monthly) pill button.
    """
    safe_playlist_url = _sanitize_url(playlist_url)
    has_stats = bool(telemetry and telemetry.get("total_tracks") is not None)
    if not has_stats and not safe_playlist_url:
        return ""

    ledger_left = ""
    if has_stats:
        tracks = _escape(str(telemetry.get("total_tracks", 0)))
        dur = _escape(str(telemetry.get("total_duration_display", "0m"))).upper()
        artists = _escape(str(telemetry.get("unique_artists_count", 0)))
        new_art = int(telemetry.get("new_artists_count", 0) or 0)
        new_badge = (
            f' <span style="color: {theme["secondary"]};">({new_art} FIRST-TIMERS)</span>'
            if new_art > 0
            else ""
        )
        sep = f'<span style="color: {theme["border"]}; padding: 0 7px;">/</span>'
        ledger_left = (
            f'<span style="color: {theme["text_primary"]}; font-weight: 700;">{tracks}</span> SPINS'
            f"{sep}"
            f'<span style="color: {theme["text_primary"]}; font-weight: 700;">{dur}</span>'
            f"{sep}"
            f'<span style="color: {theme["text_primary"]}; font-weight: 700;">{artists}</span> ARTISTS{new_badge}'
        )

    cta_td = ""
    if safe_playlist_url:
        safe_url = _escape(safe_playlist_url)
        cta_td = f"""
        <td align="right" valign="middle" style="padding-left: 12px; white-space: nowrap;">
          <a href="{safe_url}" style="display: inline-block; background: {theme["cta_bg"]}; color: {theme["cta_text"]}; font-size: 11px; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase; text-decoration: none; padding: 6px 12px; border-radius: 999px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
            &#9654; Play Crate &#8599;
          </a>
        </td>"""
    elif cadence in ("weekly", "monthly") and has_stats:
        cta_td = f"""
        <td align="right" valign="middle" style="padding-left: 12px; white-space: nowrap;">
          <a href="{_MILESTONES_URL}" style="display: inline-block; background: {theme["cta_bg"]}; color: {theme["cta_text"]}; font-size: 11px; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase; text-decoration: none; padding: 6px 12px; border-radius: 999px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
            Full Ledger &#8599;
          </a>
        </td>"""

    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-top: 1px solid {theme["border"]}; border-bottom: 1px solid {theme["border"]}; background-color: {theme["obi_bg"]};">
      <tr>
        <td valign="middle" style="padding: 11px 24px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px; letter-spacing: 0.06em; color: {theme["text_muted"]}; line-height: 1.5;">
          {ledger_left}
        </td>
        {cta_td}
        <td width="16" style="font-size: 1px; line-height: 1px;">&nbsp;</td>
      </tr>
    </table>
    """


def _render_callout_card(
    quote_lines: list[str],
    theme: EmailTheme,
    index: int = 0,
) -> str:
    """Renders a Markdown blockquote (`> `) as a left-bordered editorial crate callout card."""
    joined = " ".join(ln.strip() for ln in quote_lines if ln.strip())
    if not joined:
        return ""
    accents = theme["callout_accents"]
    accent = accents[index % len(accents)]
    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin: 14px 0;">
      <tr>
        <td style="background-color: {theme["callout_bg"]}; border: 1px solid {theme["border"]}; border-left: 3px solid {accent}; border-radius: 0 8px 8px 0; padding: 13px 16px; font-size: 13.5px; line-height: 1.6; color: {theme["text_body"]}; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
          {_format_inline(joined, theme)}
        </td>
      </tr>
    </table>
    """


def _parse_table(lines: list[str], theme: EmailTheme | None = None) -> str:
    """Parses markdown table lines into styled HTML table."""
    if not lines:
        return ""
    t = theme or EMAIL_THEMES[0]

    rows = []
    for line in lines:
        raw_cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(raw_cells)

    if len(rows) < 2:
        return ""

    headers = rows[0]
    data_rows = rows[2:] if all(re.match(r"^:?-+:?$", c) for c in rows[1]) else rows[1:]

    th_cells = "".join(
        f'<th style="background: {t["obi_bg"]}; color: {t["text_muted"]}; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; padding: 10px 12px; text-align: left; border-bottom: 1px solid {t["border"]};">{_format_inline(h, t)}</th>'
        for h in headers
    )

    tr_elements = []
    for i, row in enumerate(data_rows):
        bg = t["callout_bg"] if i % 2 == 0 else t["card_bg"]
        td_cells = "".join(
            f'<td style="padding: 10px 12px; border-bottom: 1px solid {t["border"]}; font-size: 13px; color: {t["text_body"]}; vertical-align: top;">{_format_inline(c, t)}</td>'
            for c in row
        )
        tr_elements.append(f'<tr style="background: {bg};">{td_cells}</tr>')

    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="width: 100%; border-collapse: collapse; margin: 16px 0; border: 1px solid {t["border"]}; border-radius: 8px; overflow: hidden;">
      <thead>
        <tr>{th_cells}</tr>
      </thead>
      <tbody>
        {"".join(tr_elements)}
      </tbody>
    </table>
    """


def _is_telemetry_bullet(item_text: str) -> bool:
    """Checks if a bullet is a raw telemetry line already shown in the OBI ledger bar."""
    plain = item_text.replace("*", "").strip()
    prefixes = (
        "Stats:",
        "Total Tracks",
        "Auditory Duration:",
        "Unique Artists:",
        "Distinct Artists:",
        "New Artists:",
    )
    return plain.startswith(prefixes)


def _format_liner_target(item: dict[str, Any], theme: EmailTheme) -> str:
    raw_label = str(item.get("label") or "")
    url = _sanitize_url(str(item.get("url") or ""))
    if not url:
        return _format_inline(raw_label, theme)
    safe_url = _escape(url)
    link_style = (
        f"color: {theme['link']}; text-decoration: none; "
        f"border-bottom: 1px dotted {theme['link']}; font-weight: 600;"
    )
    if raw_label.startswith("**") and "**" in raw_label[2:]:
        title_part, rest = raw_label[2:].split("**", 1)
        return f'<a href="{safe_url}" style="{link_style}">{_escape(title_part)}</a>{_format_inline(rest, theme)}'
    return f'<a href="{safe_url}" style="{link_style}">{_escape(raw_label)}</a>'


def _render_obsessions_block(
    obsessions: dict[str, Any],
    theme: EmailTheme,
) -> str:
    """Renders a compact Obsessions & Surges OBI block for weekly and monthly emails."""
    signals = (obsessions.get("artist_signals") or [])[:3]
    repeats = (obsessions.get("tracks_on_repeat") or [])[:3]
    binges = (obsessions.get("album_binges") or [])[:2]
    phases = (obsessions.get("taste_phases") or [])[:2]
    if not (signals or repeats or binges or phases):
        return ""

    badge_style = (
        "font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; "
        f"font-size: 10px; font-weight: 700; background: {theme['code_bg']}; "
        f"color: {theme['code_fg']}; padding: 1px 5px; border-radius: 3px; "
        "letter-spacing: 0.05em; margin-right: 6px;"
    )
    header_html = f"""
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-bottom: 10px;">
        <tr>
          <td style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px; font-weight: 700; letter-spacing: 0.1em; color: {theme["secondary"]}; text-transform: uppercase;">
            OBSESSIONS &amp; SURGES  //  14D WINDOW
          </td>
          <td align="right" style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 10px; letter-spacing: 0.06em;">
            <a href="{_MILESTONES_URL}" style="color: {theme["link"]}; text-decoration: none; text-transform: uppercase;">Full Ledger &#8599;</a>
          </td>
        </tr>
      </table>"""

    rows: list[str] = []
    for sig in signals:
        badge = _escape(str(sig.get("signal") or "SURGE"))
        artist = _escape(str(sig.get("artist") or ""))
        plays = int(sig.get("plays_14d") or 0)
        ctx_txt = _escape(str(sig.get("context") or ""))
        detail = f"{plays} plays &middot; {ctx_txt}" if ctx_txt else f"{plays} plays"
        rows.append(
            f'<div style="margin: 4px 0; font-size: 12.5px; line-height: 1.5; color: {theme["text_body"]};">'
            f'<span style="{badge_style}">{badge}</span>'
            f'<strong style="color: {theme["text_primary"]};">{artist}</strong> '
            f'<span style="color: {theme["text_muted"]};">({detail})</span></div>'
        )

    for rep in repeats:
        title = _escape(str(rep.get("title") or ""))
        artist = _escape(str(rep.get("artist") or ""))
        url = _sanitize_url(str(rep.get("url") or ""))
        plays = int(rep.get("plays_7d") or 0)
        title_html = (
            f'<a href="{_escape(url)}" style="color: {theme["link"]}; text-decoration: none; border-bottom: 1px dotted {theme["link"]}; font-weight: 600;">{title}</a>'
            if url
            else f'<strong style="color: {theme["text_primary"]};">{title}</strong>'
        )
        rows.append(
            f'<div style="margin: 4px 0; font-size: 12.5px; line-height: 1.5; color: {theme["text_body"]};">'
            f'<span style="{badge_style}">LOOP</span>{title_html} &mdash; {artist} '
            f'<span style="color: {theme["text_muted"]};">({plays}x / 7d)</span></div>'
        )

    for alb in binges:
        album = _escape(str(alb.get("album") or ""))
        artist = _escape(str(alb.get("artist") or ""))
        plays = int(alb.get("plays_7d") or 0)
        rows.append(
            f'<div style="margin: 4px 0; font-size: 12.5px; line-height: 1.5; color: {theme["text_body"]};">'
            f'<span style="{badge_style}">ALBUM</span>'
            f'<strong style="color: {theme["text_primary"]};">{album}</strong> &mdash; {artist} '
            f'<span style="color: {theme["text_muted"]};">({plays} plays / 7d)</span></div>'
        )

    if phases:
        phase_parts = " &middot; ".join(
            f'<strong style="color: {theme["text_primary"]};">{_escape(str(p.get("label") or ""))}</strong> '
            f"({float(p.get('lift') or 0):.1f}x)"
            for p in phases
        )
        rows.append(
            f'<div style="margin: 4px 0; font-size: 12.5px; line-height: 1.5; color: {theme["text_body"]};">'
            f'<span style="{badge_style}">PHASE</span>{phase_parts}</div>'
        )

    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color: {theme["obi_bg"]}; border-top: 1px solid {theme["border"]};">
      <tr>
        <td style="padding: 16px 24px 18px 24px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
          {header_html}
          {"".join(rows)}
        </td>
      </tr>
    </table>
    """


def _render_liner_notes(
    milestones: list[dict[str, Any]],
    almost_there: list[dict[str, Any]],
    theme: EmailTheme,
    max_unlocked: int = 4,
) -> str:
    """Renders the compact bottom Liner Notes / On Deck OBI block for milestones and near-misses."""
    if not milestones and not almost_there:
        return ""

    heading_title = "LINER NOTES  //  ON DECK" if almost_there else "LINER NOTES  //  MILESTONES"
    header_html = f"""
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-bottom: 10px;">
        <tr>
          <td style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px; font-weight: 700; letter-spacing: 0.1em; color: {theme["secondary"]}; text-transform: uppercase;">
            {heading_title}
          </td>
          <td align="right" style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 10px; letter-spacing: 0.06em;">
            <a href="{_MILESTONES_URL}" style="color: {theme["link"]}; text-decoration: none; text-transform: uppercase;">Full Ledger &#8599;</a>
          </td>
        </tr>
      </table>"""

    unlocked_html = ""
    if milestones:
        badge_style = (
            "font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; "
            f"font-size: 10px; font-weight: 700; background: {theme['code_bg']}; "
            f"color: {theme['code_fg']}; padding: 1px 5px; border-radius: 3px; "
            "letter-spacing: 0.05em; margin-right: 6px;"
        )
        items_html = []
        for entry in milestones[:max_unlocked]:
            code, text = format_milestone_summary(entry)
            items_html.append(
                f'<div style="margin: 4px 0; font-size: 12.5px; line-height: 1.5; color: {theme["text_body"]};">'
                f'<span style="{badge_style}">{_escape(code)}</span>{_format_inline(text, theme)}'
                "</div>"
            )
        extra = len(milestones) - max_unlocked
        if extra > 0:
            items_html.append(
                f'<div style="margin-top: 4px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px; color: {theme["text_muted"]};">+{extra} more unlocked</div>'
            )
        unlocked_html = (
            f'<div style="margin-bottom: {"12px" if almost_there else "0"};">'
            f'<div style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 10px; letter-spacing: 0.08em; color: {theme["text_muted"]}; text-transform: uppercase; margin-bottom: 4px;">Unlocked</div>'
            f"{''.join(items_html)}"
            "</div>"
        )

    on_deck_html = ""
    if almost_there:
        tag_style = (
            "font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; "
            f"font-size: 10px; font-weight: 700; background: {theme['code_bg']}; "
            f"color: {theme['code_fg']}; padding: 1px 5px; border-radius: 3px; "
            "letter-spacing: 0.04em; margin-right: 6px;"
        )
        rows_html = []
        for item in almost_there:
            tag = _escape(str(item.get("tag") or "HOT"))
            target_cell = _format_liner_target(item, theme)
            bar = ascii_bar(float(item.get("ratio") or 0.0))
            prog = _escape(str(item.get("progress") or ""))
            rem = _escape(str(item.get("remaining_display") or ""))
            rows_html.append(
                "<tr>"
                f'<td style="padding: 4px 8px 4px 0; font-size: 12.5px; line-height: 1.45; color: {theme["text_body"]}; vertical-align: middle;">'
                f'<span style="{tag_style}">{tag}</span>{target_cell}'
                "</td>"
                f'<td align="right" style="padding: 4px 0; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px; color: {theme["text_muted"]}; white-space: nowrap; vertical-align: middle;">'
                f"{bar} {prog} &middot; {rem}"
                "</td>"
                "</tr>"
            )
        on_deck_html = (
            "<div>"
            f'<div style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 10px; letter-spacing: 0.08em; color: {theme["text_muted"]}; text-transform: uppercase; margin-bottom: 4px;">On Deck</div>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{"".join(rows_html)}</table>'
            "</div>"
        )

    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color: {theme["obi_bg"]}; border-top: 1px solid {theme["border"]};">
      <tr>
        <td style="padding: 16px 24px 18px 24px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
          {header_html}
          {unlocked_html}
          {on_deck_html}
        </td>
      </tr>
    </table>
    """


def markdown_to_email_html(
    md_content: str,
    context: dict[str, Any] | None = None,
    theme_index: int | None = None,
) -> str:
    """
    Converts a Markdown listening report into an Editorial Zine / Vinyl OBI HTML email.
    Selects a palette from `src.reports.palettes` using `(day_of_month - 1) % len(EMAIL_THEMES)`.
    """
    lines = md_content.splitlines()

    doc_title = "Daily Listening Log"
    kicker_label = "CRATE LOG"
    subtitle = "Crate-Digger Daily"
    spin_headline = ""
    has_h1 = False
    playlist_url = (context or {}).get("playlist_url") or ""
    period_hint = str((context or {}).get("period_label") or "")

    for ln in lines[:5]:
        if ln.strip().startswith("# "):
            period_hint = f"{period_hint} {ln.strip()}"
            break

    theme = select_email_theme(period_hint=period_hint, theme_index=theme_index)

    table_buffer: list[str] = []
    list_buffer: list[str] = []
    quote_buffer: list[str] = []
    callout_idx = 0
    html_parts: list[str] = []
    turntable_artwork = (context or {}).get("turntable_artwork") or []
    turntable_artwork_injected = False

    def flush_list():
        nonlocal list_buffer
        if list_buffer:
            items = "".join(
                f'<li style="margin-bottom: 11px; line-height: 1.6; color: {theme["text_body"]};">{_format_inline(item, theme)}</li>'
                for item in list_buffer
            )
            html_parts.append(
                f'<ul style="margin: 8px 0 18px 18px; padding: 0; list-style-type: disc;">{items}</ul>'
            )
            list_buffer = []

    def flush_table():
        nonlocal table_buffer
        if table_buffer:
            html_parts.append(_parse_table(table_buffer, theme))
            table_buffer = []

    def flush_quote():
        nonlocal quote_buffer, callout_idx
        if quote_buffer:
            html_parts.append(_render_callout_card(quote_buffer, theme, callout_idx))
            callout_idx += 1
            quote_buffer = []

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("# ") and not has_h1:
            has_h1 = True
            title_text = stripped[2:].strip()
            clean_title = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]+", "", title_text)
            clean_title = re.sub(r"^[\W_]+", "", clean_title).strip()
            doc_title = clean_title or title_text
            if ":" in doc_title:
                left, right = doc_title.split(":", 1)
                kicker_label = f"{left.strip().upper()}  //  {right.strip()}"
            else:
                kicker_label = doc_title.upper()
            continue

        if stripped.startswith("*Recorded via ytm-dl") or (
            stripped.startswith("*") and stripped.endswith("*") and "ytm-dl" in stripped
        ):
            raw_sub = stripped.strip("*").strip()
            subtitle = raw_sub.split("|")[-1].strip() if "|" in raw_sub else raw_sub
            continue

        if "Play Rolling Daily Radar Playlist" in stripped:
            m_url = _PLAYLIST_URL_RE.search(stripped)
            if m_url and not playlist_url:
                playlist_url = m_url.group(0)
            continue

        spin_match = _SPIN_LINE_RE.match(stripped)
        if spin_match and not spin_headline:
            spin_headline = spin_match.group(1).strip().strip("*").strip()
            continue

        if stripped.startswith(("## 1. Session Telemetry", "## 1. Macro Analysis")):
            continue

        if stripped.startswith(">"):
            flush_list()
            flush_table()
            quote_text = stripped[1:].strip()
            if quote_text:
                quote_buffer.append(quote_text)
            else:
                flush_quote()
            continue
        if quote_buffer:
            flush_quote()

        if stripped.startswith("|") and stripped.endswith("|"):
            flush_list()
            table_buffer.append(stripped)
            continue
        if table_buffer:
            flush_table()

        if stripped.startswith(("- ", "* ")):
            item_text = stripped[2:].strip()
            if not _is_telemetry_bullet(item_text):
                list_buffer.append(item_text)
            continue
        if list_buffer:
            flush_list()

        if stripped.startswith("## "):
            h2_text = stripped[3:].strip()
            html_parts.append(
                f'<h2 style="margin: 26px 0 12px 0; font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.1em; color: {theme["secondary"]}; border-bottom: 1px solid {theme["border"]}; padding-bottom: 7px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;">{_format_inline(h2_text, theme)}</h2>'
            )
            if (
                not turntable_artwork_injected
                and turntable_artwork
                and h2_text.lower() == "on the turntable"
            ):
                art_html = _render_turntable_artwork(turntable_artwork, theme)
                if art_html:
                    html_parts.append(art_html)
                    turntable_artwork_injected = True
            continue

        if stripped.startswith("### "):
            h3_text = stripped[4:].strip()
            html_parts.append(
                f"<h3 style=\"margin: 18px 0 8px 0; font-size: 13px; font-weight: 600; color: {theme['link']}; text-transform: uppercase; letter-spacing: 0.04em; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;\">{_format_inline(h3_text, theme)}</h3>"
            )
            continue

        if stripped:
            html_parts.append(
                f"<p style=\"margin: 6px 0 16px 0; font-size: 15px; line-height: 1.65; color: {theme['text_primary']}; font-family: Georgia, 'Iowan Old Style', 'Apple Garamond', Baskerville, serif;\">{_format_inline(stripped, theme)}</p>"
            )

    flush_quote()
    flush_list()
    flush_table()

    telemetry = (
        context["telemetry"]
        if (context and context.get("telemetry"))
        else _extract_telemetry_from_lines(lines)
    )
    cadence = _infer_cadence(context, doc_title)
    obi_ledger_html = _render_obi_ledger(
        telemetry, theme=theme, playlist_url=playlist_url, cadence=cadence
    )
    obsessions = (context or {}).get("obsessions") or {}
    obsessions_html = _render_obsessions_block(obsessions, theme=theme)
    obsessions_tr = (
        f'\n          <!-- Obsessions & Surges OBI Block -->\n          <tr><td style="padding: 0;">{obsessions_html}</td></tr>'
        if obsessions_html
        else ""
    )
    milestones = (context or {}).get("milestones") or []
    almost_there = (context or {}).get("almost_there") or []
    max_unlocked = 6 if cadence in ("weekly", "monthly") else 4
    liner_notes_html = _render_liner_notes(
        milestones, almost_there, theme=theme, max_unlocked=max_unlocked
    )
    liner_notes_tr = (
        f'\n          <!-- Liner Notes / On Deck OBI Block -->\n          <tr><td style="padding: 0;">{liner_notes_html}</td></tr>'
        if liner_notes_html
        else ""
    )
    masthead_headline = spin_headline or doc_title
    preheader_html = _render_preheader(spin_headline, telemetry, doc_title)
    edition_label = {"weekly": "WEEKLY EDITION", "monthly": "MONTHLY SPECIAL"}.get(cadence, "")
    edition_badge_html = (
        f'<span style="display: inline-block; margin-left: 8px; padding: 1px 6px; '
        f"border: 1px solid {theme['secondary']}; border-radius: 3px; font-size: 9px; "
        f'font-weight: 700; letter-spacing: 0.08em; color: {theme["secondary"]};">'
        f"{edition_label}</span>"
        if edition_label
        else ""
    )
    monthly_rule_tr = (
        f'\n          <tr><td style="height: 2px; line-height: 2px; font-size: 1px; background-color: {theme["secondary"]};">&nbsp;</td></tr>'
        if cadence == "monthly"
        else ""
    )
    body_content = "".join(html_parts)

    rendered = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="color-scheme" content="dark">
  <title>{_escape(doc_title)}</title>
</head>
<body data-theme="{theme["id"]}" style="margin: 0; padding: 0; background-color: {theme["outer_bg"]}; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; -webkit-font-smoothing: antialiased;">
  {preheader_html}
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color: {theme["outer_bg"]}; padding: 24px 10px;">
    <tr>
      <td align="center">
        <!-- Main Zine / Vinyl Sleeve Container -->
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width: 640px; background-color: {theme["card_bg"]}; border: 1px solid {theme["border"]}; border-top: 4px solid {theme["primary"]}; border-radius: 4px; overflow: hidden; box-shadow: 0 12px 32px rgba(0,0,0,0.6);">{monthly_rule_tr}
          <!-- Editorial Masthead -->
          <tr>
            <td style="padding: 24px 24px 18px 24px; background-color: {theme["card_bg"]};">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px; font-weight: 700; letter-spacing: 0.1em; color: {theme["primary"]}; text-transform: uppercase;">
                    {_escape(kicker_label)}
                  </td>
                  <td align="right" style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 10px; letter-spacing: 0.08em; color: {theme["text_muted"]}; text-transform: uppercase;">
                    {_escape(subtitle)}{edition_badge_html}
                  </td>
                </tr>
              </table>
              <h1 style="margin: 12px 0 2px 0; font-size: 22px; font-weight: 700; color: {theme["text_primary"]}; line-height: 1.32; letter-spacing: -0.01em; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
                {_format_inline(masthead_headline, theme)}
              </h1>
            </td>
          </tr>

          <!-- Vinyl OBI Strip Ledger Bar -->
          <tr>
            <td style="padding: 0;">
              {obi_ledger_html}
            </td>
          </tr>

          <!-- Editorial Body -->
          <tr>
            <td style="padding: 22px 24px 24px 24px;">
              {body_content}
            </td>
          </tr>{obsessions_tr}{liner_notes_tr}

          <!-- Colophon Footer -->
          <tr>
            <td style="padding: 14px 24px; background: {theme["footer_bg"]}; border-top: 1px solid {theme["border"]};">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px; color: {theme["text_muted"]};">
                    ytm-dl {_escape(cadence)} log · {_escape(theme["id"].replace("_", "-"))}
                  </td>
                  <td align="right" style="font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 11px;">
                    <a href="https://github.com/jwenerd/ytm-dl" style="color: {theme["link"]}; text-decoration: none;">archives &#8599;</a>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""
    return _encode_non_bmp_entities(rendered)


def _extract_telemetry_from_lines(lines: list[str]) -> dict[str, Any]:
    """Fallback extractor for telemetry stats directly from markdown lines."""
    telemetry: dict[str, Any] = {
        "total_tracks": 0,
        "total_duration_display": "0m",
        "unique_artists_count": 0,
        "new_artists_count": 0,
    }

    for line in lines:
        s = line.strip()
        compact = _COMPACT_STATS_RE.search(s)
        if compact:
            telemetry["total_tracks"] = int(compact.group(1))
            telemetry["total_duration_display"] = compact.group(2).strip()
            telemetry["unique_artists_count"] = int(compact.group(3))
            telemetry["new_artists_count"] = int(compact.group(4))
            return telemetry

        if "Total Tracks Observed" in s or "Total Tracks" in s:
            m = re.search(r"(\d+)", s)
            if m:
                telemetry["total_tracks"] = int(m.group(1))
        elif "Auditory Duration" in s or "Duration" in s:
            m = re.search(r":\s*(\d+m|\d+h\s*\d+m|[\d\w\s]+)", s)
            if m:
                telemetry["total_duration_display"] = m.group(1).strip()
        elif "Unique Artists" in s or "Distinct Artists" in s:
            m = re.search(r"(\d+)", s)
            if m:
                telemetry["unique_artists_count"] = int(m.group(1))
        elif "New Artists" in s:
            m = re.search(r"(\d+)", s)
            if m:
                telemetry["new_artists_count"] = int(m.group(1))

    return telemetry
