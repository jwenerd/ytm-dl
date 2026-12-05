"""Unit tests for Editorial Zine / Vinyl OBI HTML email template."""

from src.reports.email_template import (
    EMAIL_THEMES,
    _artist_monogram,
    _format_inline,
    _format_liner_target,
    _parse_table,
    _render_callout_card,
    _render_liner_notes,
    _render_obi_ledger,
    _render_obsessions_block,
    _render_turntable_artwork,
    _sanitize_image_url,
    _sanitize_url,
    _truncate_label,
    markdown_to_email_html,
)


def test_markdown_to_email_html_obi_strip_and_modulo_palette():
    # 2026-11-24 -> (24 - 1) % 10 == 3 ('dub_studio_forest')
    sample_md = """# 🎧 Daily Listening Log: 2026-11-24
*Recorded via ytm-dl | Crate-Digger Daily*

**[▶ Play Rolling Daily Radar Playlist](https://music.youtube.com/playlist?list=PLd8VL-RVFUnw)**

- **Stats**: 44 plays · 4h 17m · 25 artists · 8 new artists

**The Spin:** Heavy analog synth-funk grooves swerved hard into 70s outlaw country.

Warm 4-hour run anchored by Octave Cat before taking a sharp detour into classic honky-tonk.

## On the Turntable
- **Heavy Rotation:** Octave Cat (14) · The Disco Biscuits (4)

> **⚡ Double-Take:** Caught two takes on *The World Is Waiting for the Sunrise*.
>
> **🔗 Lineage:** Octave Cat bridges Lotus and Dopapod.

> **🌱 First-Timer:** Seun Kuti entered the crates today.

### Bonus Subhead
| Track | Artist | Shelf |
| :--- | :--- | :--- |
| `quick_picks` | **[Sweet Echo](https://music.youtube.com/watch?v=v1)** | Ezra Collective |
"""

    html = markdown_to_email_html(sample_md, context=None)

    assert 'data-theme="dub_studio_forest"' in html
    assert "#060e0b" in html
    assert "#0b1713" in html
    assert "<title>Daily Listening Log: 2026-11-24</title>" in html
    assert "DAILY LISTENING LOG  //  2026-11-24" in html
    assert "LIBRARY" not in html

    h1_block = html.split("<h1")[1].split("</h1>")[0]
    assert "Heavy analog synth-funk grooves swerved hard into 70s outlaw country." in h1_block

    assert "44</span> SPINS" in html
    assert "4H 17M</span>" in html
    assert "25</span> ARTISTS" in html
    assert "(8 FIRST-TIMERS)" in html
    assert "https://music.youtube.com/playlist?list=PLd8VL-RVFUnw" in html
    assert "Play Crate" in html
    assert "44 plays · 4h 17m" not in html
    assert "Warm 4-hour run anchored by Octave Cat" in html
    assert "Bonus Subhead" in html
    assert "<table" in html


def test_markdown_to_email_html_fallbacks_and_new_palettes():
    legacy_md = """# Weekly Crate Digest
*ytm-dl weekly*

## 1. Session Telemetry
- Total Tracks Observed: 15
- Auditory Duration: 48m
- Unique Artists: 5
- New Artists: 2

## Notes
Plain paragraph.
> Trailing quote at EOF
"""
    html_legacy = markdown_to_email_html(legacy_md, context=None)
    assert "WEEKLY CRATE DIGEST" in html_legacy
    assert "15</span> SPINS" in html_legacy
    assert "48M</span>" in html_legacy
    assert "(2 FIRST-TIMERS)" in html_legacy
    assert "Trailing quote at EOF" in html_legacy

    # 2026-11-18 -> (18 - 1) % 10 == 7 ('pacific_cumbia_teal') + colon outside **The Spin**:
    ctx = {
        "period_label": "2026-11-18",
        "playlist_url": "https://music.youtube.com/playlist?list=PL_CTX",
        "telemetry": {
            "total_tracks": 10,
            "total_duration_display": "35m",
            "unique_artists_count": 4,
            "new_artists_count": 0,
        },
    }
    html_ctx = markdown_to_email_html(
        "# Monthly Crate\n**The Spin**: Outside colon headline.\n", context=ctx
    )
    assert 'data-theme="pacific_cumbia_teal"' in html_ctx
    assert "Outside colon headline." in html_ctx
    assert "PL_CTX" in html_ctx
    assert "FIRST-TIMERS" not in html_ctx

    assert _render_obi_ledger({}, EMAIL_THEMES[0], playlist_url=None) == ""
    assert _render_callout_card(["   "], EMAIL_THEMES[0]) == ""
    assert _parse_table([]) == ""
    assert _parse_table(["| Only One Row |"]) == ""


def test_liner_notes_obi_block_and_one_tap_links():
    assert _render_liner_notes([], [], EMAIL_THEMES[0]) == ""

    milestones = [
        {"category": "catalog_hours", "entity": "Library", "threshold": 7000, "date": "2026-11-26"},
        {"category": "artist_plays", "entity": "Tim Hecker", "threshold": 25, "date": "2026-11-26"},
        {"category": "artist_tracks", "entity": "Brian Eno", "threshold": 25, "date": "2026-11-26"},
        {
            "category": "track_plays",
            "entity": "Looped — Act",
            "threshold": 10,
            "date": "2026-11-26",
        },
        {"category": "album_plays", "entity": "LP — Act", "threshold": 25, "date": "2026-11-26"},
    ]
    almost_there = [
        {
            "label": "**Tim Hecker** — 50 plays",
            "tag": "HOT",
            "ratio": 0.96,
            "progress": "48/50",
            "remaining_display": "2 plays",
            "url": "",
        },
        {
            "label": "**Human Destiny — Ivan the Tolerable** — 10 plays",
            "tag": "TRACK",
            "ratio": 0.90,
            "progress": "9/10",
            "remaining_display": "1 play",
            "url": "https://music.youtube.com/watch?v=v_human",
        },
        {
            "label": "Plain Track Title",
            "tag": "DUSTY",
            "ratio": 0.90,
            "progress": "9/10",
            "remaining_display": "1 play (100d idle)",
            "url": "https://music.youtube.com/watch?v=v_plain",
        },
    ]

    md = (
        "# Daily Listening Log: 2026-11-26\n"
        "- **Stats**: 12 plays · 48m · 5 artists · 1 new artists\n\n"
        "**The Spin:** Ambient swells.\n\nWarm session.\n"
    )
    rendered = markdown_to_email_html(
        md, context={"milestones": milestones, "almost_there": almost_there}
    )
    # Telemetry still extracted from markdown lines even when context omits 'telemetry'
    assert "12</span> SPINS" in rendered
    assert "LINER NOTES  //  ON DECK" in rendered
    assert "FULL LEDGER" in rendered or "Full Ledger" in rendered
    assert "output/MILESTONES.md" in rendered
    assert "+1 more unlocked" in rendered
    assert 'href="https://music.youtube.com/watch?v=v_human"' in rendered
    assert 'href="https://music.youtube.com/watch?v=v_plain"' in rendered
    assert "Tim Hecker</strong>" in rendered
    assert "[#########-] 48/50 &middot; 2 plays" in rendered

    unlocked_only = _render_liner_notes(milestones[:1], [], EMAIL_THEMES[0])
    assert "Unlocked" in unlocked_only
    assert "On Deck" not in unlocked_only

    on_deck_only = _render_liner_notes([], almost_there[:1], EMAIL_THEMES[0])
    assert "Unlocked" not in on_deck_only
    assert "On Deck" in on_deck_only


def test_weekly_monthly_editions_preheader_and_obsessions():
    assert _render_obsessions_block({}, EMAIL_THEMES[0]) == ""

    obs = {
        "artist_signals": [
            {"artist": "Acid Pauli", "signal": "SURGE", "plays_14d": 23, "context": "3.2x vs 90d"},
            {"artist": "Meitei", "signal": "BREAKOUT", "plays_14d": 12, "context": ""},
        ],
        "tracks_on_repeat": [
            {
                "title": "Edda's Cumbia",
                "artist": "Acid Pauli",
                "url": "https://music.youtube.com/watch?v=v_edda",
                "plays_7d": 5,
            },
            {"title": "Unlinked Loop", "artist": "Artist B", "url": "", "plays_7d": 4},
        ],
        "album_binges": [{"album": "Virgins", "artist": "Tim Hecker", "plays_7d": 11}],
        "taste_phases": [{"label": "Ethio-jazz", "lift": 2.8}],
    }
    milestones = [
        {"category": "catalog_hours", "entity": "Library", "threshold": 7000, "date": "2026-11-05"},
        *[
            {
                "category": "artist_plays",
                "entity": f"Artist {i}",
                "threshold": 25,
                "date": "2026-11-10",
            }
            for i in range(5)
        ],
    ]

    weekly_md = (
        "# Weekly Crate Digest: 2026-W47 (Nov 16 - Nov 22)\n"
        "*Recorded via ytm-dl | Crate-Digger Weekly*\n\n"
        "- **Stats**: 189 plays · 20h 19m · 126 artists · 14 new artists\n\n"
        "**The Spin:** Organic house drift met acoustic flatpicking.\n\n"
        "Warm week across the shop.\n"
    )
    weekly_html = markdown_to_email_html(
        weekly_md,
        context={"cadence": "weekly", "obsessions": obs, "milestones": milestones},
    )
    assert "WEEKLY EDITION" in weekly_html
    assert "Full Ledger" in weekly_html
    assert (
        "Organic house drift met acoustic flatpicking. — 189 spins / 20H 19M / 126 artists"
        in weekly_html
    )
    assert "OBSESSIONS &amp; SURGES  //  14D WINDOW" in weekly_html
    assert "BREAKOUT" in weekly_html
    assert "https://music.youtube.com/watch?v=v_edda" in weekly_html
    assert "Unlinked Loop" in weekly_html
    assert "Virgins" in weekly_html
    assert "Ethio-jazz" in weekly_html
    assert "LINER NOTES  //  MILESTONES" in weekly_html
    assert "ytm-dl weekly log" in weekly_html
    # Weekly Liner Notes cap is 6 (6 milestones rendered, +0 more -> no '+1 more')
    assert "more unlocked" not in weekly_html

    monthly_md = (
        "# Monthly Crate Retrospective: October 2026\n"
        "*Recorded via ytm-dl | Crate-Digger Monthly*\n\n"
        "- **Stats**: 954 plays · 72h 46m · 414 artists · 45 new artists\n\n"
        "A month of deep archival listening.\n"
    )
    monthly_html = markdown_to_email_html(
        monthly_md,
        context={"obsessions": obs, "milestones": [*milestones, milestones[0]]},
    )
    assert 'data-theme="tokyo_kissaten_olive"' in monthly_html
    assert "MONTHLY SPECIAL" in monthly_html
    assert (
        "height: 2px; line-height: 2px; font-size: 1px; background-color: #f59e0b;" in monthly_html
    )
    assert "+1 more unlocked" in monthly_html
    assert "ytm-dl monthly log" in monthly_html
    assert len(monthly_html.encode("utf-8")) < 102400


def test_format_inline_tokenization_and_url_allowlist():
    out = _format_inline(
        "Code `a * b * c` and [Live *Set*](https://music.youtube.com/watch?v=ab*cd*ef) "
        "and [Wiki](https://github.com/jwenerd/ytm-dl/wiki/Guide_(v1)) "
        "and [Phish](https://evil.example/phish) "
        "and [Insecure](http://music.youtube.com/watch?v=v1) "
        "with **bold**."
    )
    # Asterisks inside code span must remain literal, not converted to <em>
    code_part = out.split("</code>")[0]
    assert "a * b * c" in code_part
    assert "<em" not in code_part

    # Allowlisted URL with asterisks keeps href intact while italicizing link text
    assert 'href="https://music.youtube.com/watch?v=ab*cd*ef"' in out
    assert 'Live <em style="font-style: italic;' in out

    # Balanced parentheses in allowlisted URL are preserved
    assert 'href="https://github.com/jwenerd/ytm-dl/wiki/Guide_(v1)"' in out

    # Disallowed host and non-HTTPS URL render as plain escaped text without <a>
    assert "evil.example" not in out
    assert "Phish" in out
    assert "http://music.youtube.com" not in out
    assert "Insecure" in out
    assert "<strong" in out

    # Direct URL sanitizer edge cases (empty, control chars/quotes, disallowed scheme/host)
    assert _sanitize_url("") is None
    assert _sanitize_url("https://music.youtube.com/watch?v=a\nb") is None
    assert _sanitize_url('https://music.youtube.com/watch?v=a"b') is None
    assert _sanitize_url("javascript:alert(1)") is None

    # Disallowed URL in _format_liner_target falls back to unlinked formatted label
    unlinked = _format_liner_target(
        {"label": "**Blocked Target**", "url": "https://evil.example/x"}, EMAIL_THEMES[0]
    )
    assert "<a " not in unlinked
    assert "Blocked Target</strong>" in unlinked

    # Disallowed playlist URL in OBI ledger does not render CTA button
    assert _render_obi_ledger({}, EMAIL_THEMES[0], playlist_url="https://evil.example/pl") == ""


def test_markdown_to_email_html_encodes_non_bmp_emojis_as_numeric_entities():
    md = (
        "# Daily Listening Log: 2026-12-01\n"
        "- **Stats**: 10 plays · 40m · 8 artists · 2 new artists\n\n"
        "**The Spin:** Hiroshi Yoshimura’s *Green* — pure calm.\n\n"
        "> **🔗 Lineage & Personnel:** Yoshimura’s 1986 blueprint.\n"
        ">\n"
        "> **🎯 Radar Hit / Discovery:** **🎯 Same-Day Spin** and **🕰️ Time Capsule**.\n"
        ">\n"
        "> **🏅 Milestones & Obsessions:** Crossed 25 plays.\n"
    )
    rendered = markdown_to_email_html(md, context={"cadence": "daily"})

    assert all(ord(ch) <= 0xFFFF for ch in rendered)
    assert "&#128279;" in rendered  # 🔗
    assert "&#127919;" in rendered  # 🎯
    assert "&#128368;" in rendered  # 🕰
    assert "&#127941;" in rendered  # 🏅
    assert "Yoshimura’s" in rendered
    assert "—" in rendered


def test_turntable_artwork_strip_rendering_and_placeholders():
    theme = EMAIL_THEMES[0]

    # Image URL sanitizer allows Google artwork hosts over HTTPS only
    assert (
        _sanitize_image_url("https://yt3.googleusercontent.com/abc=w226-h226-l90-rj")
        == "https://yt3.googleusercontent.com/abc=w226-h226-l90-rj"
    )
    assert (
        _sanitize_image_url("https://lh3.googleusercontent.com/xyz=w226-h226")
        == "https://lh3.googleusercontent.com/xyz=w226-h226"
    )
    assert _sanitize_image_url("") is None
    assert _sanitize_image_url("http://yt3.googleusercontent.com/insecure") is None
    assert _sanitize_image_url("https://evil.example/art.jpg") is None
    assert _sanitize_image_url("https://yt3.googleusercontent.com/a\nb") is None

    # Monogram and truncation helpers
    assert _artist_monogram("") == "LP"
    assert _artist_monogram("KREAM") == "KR"
    assert _artist_monogram("Railroad Earth") == "RE"
    assert _truncate_label("Short", 20) == "Short"
    assert _truncate_label("A Very Long Concert Bootleg Album Title", 15).endswith("…")

    # Fewer than 2 items omits the strip cleanly
    assert _render_turntable_artwork([], theme) == ""
    assert _render_turntable_artwork([{"artist": "Solo", "album": "LP"}], theme) == ""

    items = [
        {
            "artist": "naran ratan",
            "album": "Untitled",
            "plays": 11,
            "url": "https://music.youtube.com/watch?v=027lboVg5DU",
            "thumbnail_url": "https://yt3.googleusercontent.com/naran=w226-h226-l90-rj",
        },
        {
            "artist": "Railroad Earth",
            "album": "2012.12.31 Portland, OR",
            "plays": 8,
            "url": "https://music.youtube.com/watch?v=8hNUWl_MQE8",
            "thumbnail_url": None,
        },
        {
            "artist": "Sturgill Simpson",
            "album": "High Top Mountain",
            "plays": 1,
            "url": "",
            "thumbnail_url": "https://lh3.googleusercontent.com/sturgill=w226-h226",
        },
        {
            "artist": "",
            "album": "Mystery Tape",
            "plays": 2,
            "url": "",
            "thumbnail_url": "https://evil.example/blocked.jpg",
        },
    ]

    md = (
        "# Daily Listening Log: 2026-12-04\n"
        "- **Stats**: 22 plays · 1h 30m · 4 artists · 1 new artists\n\n"
        "**The Spin:** Analog synth meets live strings.\n\n"
        "## On the Turntable\n"
        "- **Heavy Rotation:** naran ratan (11) · Railroad Earth (8)\n\n"
        "## Today's Radar\n"
        "- Pick 1\n"
    )
    rendered = markdown_to_email_html(md, context={"cadence": "daily", "turntable_artwork": items})

    # Real album art renders as 132x132 <img>
    assert 'src="https://yt3.googleusercontent.com/naran=w226-h226-l90-rj"' in rendered
    assert 'src="https://lh3.googleusercontent.com/sturgill=w226-h226"' in rendered
    assert "evil.example" not in rendered

    # Top play without an image STILL appears as a styled vinyl-sleeve placeholder
    assert "SLEEVE // LP" in rendered
    assert ">RE<" in rendered
    assert "2012.12.31 Portland" in rendered
    assert "Railroad Earth &middot; 8&times;" in rendered
    assert "Mystery Tape" in rendered

    # Injected inside On the Turntable (after its H2, before Today's Radar)
    h2_pos = rendered.index("On the Turntable")
    art_pos = rendered.index("yt3.googleusercontent.com/naran")
    radar_pos = rendered.index("Today&#x27;s Radar")
    assert h2_pos < art_pos < radar_pos
