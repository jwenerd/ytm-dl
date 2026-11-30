import math
import re

from py_markdown_table.markdown_table import markdown_table


def md_lines(*args):
    def recs(arg):
        if isinstance(arg, str):
            return arg
        if isinstance(arg, list):
            return md_lines(*arg)
        return str(arg)

    return "\n\n".join([recs(a) for a in args])


def md_table(data):
    if len(data) == 0:
        return ""
    return (
        markdown_table(data)
        .set_params(row_sep="markdown", padding_weight="right", quote=False)
        .get_markdown()
    )


def escape_cell(text: str) -> str:
    """Normalizes newlines and escapes pipe characters for safe inclusion in a Markdown table cell."""
    return re.sub(r"[\r\n]+", " ", str(text)).replace("|", "\\|")


def ascii_bar(ratio: float, width: int = 10) -> str:
    """Renders a compact `[###-------]` ASCII progress bar for `ratio` in `[0.0, 1.0]`."""
    if width <= 0 or math.isnan(ratio):
        return "[]"
    filled = max(0, min(width, round(ratio * width)))
    if ratio < 1.0 and filled >= width:
        filled = width - 1
    return "[" + ("#" * filled) + ("-" * (width - filled)) + "]"
