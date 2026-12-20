"""Pure-Python Markdown to clean, escaped semantic HTML converter for site reports."""

from __future__ import annotations

import html
import re

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
_HR_RE = re.compile(r"^ {0,3}(?:---+|\*\*\*+|___+)\s*$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^\s*\d+\.\s+(.*)$")
_BQ_RE = re.compile(r"^\s*>\s?(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_FENCE_RE = re.compile(r"^```([\w-]*)\s*$")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_CODE_SPAN_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
_STRIKE_RE = re.compile(r"~~(.+?)~~")

_SAFE_SCHEMES = ("http://", "https://", "#", "/")


def _sanitize_href(raw_url: str) -> str:
    url = raw_url.strip()
    lower = url.lower()
    if lower.startswith("//"):
        return "#"
    if any(lower.startswith(scheme) for scheme in _SAFE_SCHEMES):
        return html.escape(url, quote=True)
    return "#"


def _render_inline(text: str) -> str:
    """Renders inline Markdown safely using placeholder tokens for code spans and links."""
    placeholders: list[str] = []

    def stash(fragment: str) -> str:
        idx = len(placeholders)
        placeholders.append(fragment)
        return f"\x00PH{idx}\x00"

    def replace_code(match: re.Match[str]) -> str:
        return stash(f"<code>{html.escape(match.group(1))}</code>")

    def replace_link(match: re.Match[str]) -> str:
        label = _render_inline_emphasis(html.escape(match.group(1)))
        href = _sanitize_href(match.group(2))
        is_external = href.startswith(("http://", "https://"))
        attrs = ' target="_blank" rel="noopener noreferrer"' if is_external else ""
        return stash(f'<a href="{href}"{attrs}>{label}</a>')

    working = _CODE_SPAN_RE.sub(replace_code, text)
    working = _LINK_RE.sub(replace_link, working)
    escaped = _render_inline_emphasis(html.escape(working))

    for idx, fragment in enumerate(placeholders):
        escaped = escaped.replace(f"\x00PH{idx}\x00", fragment)
    return escaped


def _render_inline_emphasis(escaped: str) -> str:
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    escaped = _ITALIC_RE.sub(r"<em>\1</em>", escaped)
    return _STRIKE_RE.sub(r"<del>\1</del>", escaped)


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def markdown_to_clean_html(md_text: str) -> str:
    """Converts a Markdown report into clean semantic HTML inheriting site typography."""
    lines = md_text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    total = len(lines)

    while i < total:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        fence = _FENCE_RE.match(stripped)
        if fence:
            lang = fence.group(1).lower()
            code_lines: list[str] = []
            i += 1
            while i < total and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < total:
                i += 1
            if lang == "mermaid":
                out.append('<p class="report-note">Chart omitted in minimal text view.</p>')
            else:
                cls = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
                out.append(f"<pre><code{cls}>{html.escape(chr(10).join(code_lines))}</code></pre>")
            continue

        heading = _HEADING_RE.match(stripped)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{_render_inline(heading.group(2).strip())}</h{level}>")
            i += 1
            continue

        if _HR_RE.match(line):
            out.append("<hr>")
            i += 1
            continue

        if "|" in stripped and i + 1 < total and _TABLE_SEP_RE.match(lines[i + 1]):
            headers = _split_table_row(line)
            i += 2
            rows: list[list[str]] = []
            while i < total and "|" in lines[i] and lines[i].strip():
                rows.append(_split_table_row(lines[i]))
                i += 1
            thead_cells = "".join(f'<th scope="col">{_render_inline(h)}</th>' for h in headers)
            body_rows = []
            for row in rows:
                padded = row + [""] * max(0, len(headers) - len(row))
                cells = "".join(
                    f"<td>{_render_inline(cell)}</td>" for cell in padded[: len(headers)]
                )
                body_rows.append(f"<tr>{cells}</tr>")
            out.append(
                '<div class="table-wrapper" tabindex="0" role="region" aria-label="Report table">'
                f"<table><thead><tr>{thead_cells}</tr></thead>"
                f"<tbody>{''.join(body_rows)}</tbody></table></div>"
            )
            continue

        if _BQ_RE.match(line):
            bq_lines: list[str] = []
            while i < total:
                m = _BQ_RE.match(lines[i])
                if not m:
                    break
                bq_lines.append(m.group(1))
                i += 1
            inner = markdown_to_clean_html("\n".join(bq_lines))
            out.append(f"<blockquote>{inner}</blockquote>")
            continue

        if _UL_RE.match(line):
            items: list[str] = []
            while i < total:
                m = _UL_RE.match(lines[i])
                if not m:
                    break
                items.append(f"<li>{_render_inline(m.group(1))}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue

        if _OL_RE.match(line):
            items = []
            while i < total:
                m = _OL_RE.match(lines[i])
                if not m:
                    break
                items.append(f"<li>{_render_inline(m.group(1))}</li>")
                i += 1
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        para_lines: list[str] = []
        while i < total:
            cur = lines[i]
            cur_s = cur.strip()
            if (
                not cur_s
                or _FENCE_RE.match(cur_s)
                or _HEADING_RE.match(cur_s)
                or _HR_RE.match(cur)
                or _BQ_RE.match(cur)
                or _UL_RE.match(cur)
                or _OL_RE.match(cur)
                or ("|" in cur_s and i + 1 < total and _TABLE_SEP_RE.match(lines[i + 1]))
            ):
                break
            para_lines.append(cur_s)
            i += 1
        out.append(f"<p>{_render_inline(' '.join(para_lines))}</p>")

    return "\n".join(out)
