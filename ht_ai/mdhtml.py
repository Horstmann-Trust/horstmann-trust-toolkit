"""Tiny markdown -> HTML renderer for the AI-reply restore path.

Briefings and AI replies are markdown; Qt renders it natively on
a full markdown library would be heavyweight for this, so this
covers the subset the reports actually use — headings, bold/italic,
pipe tables, lists, hr, inline code. Deliberately not a general
markdown implementation.
"""
from __future__ import annotations

import html as _h
import re

_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_IT = re.compile(r"(?<!\w)\*([^*]+)\*(?!\w)")
_HEAD = re.compile(r"^(#{1,4})\s+(.*)")
_HR = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
_LI = re.compile(r"^\s*([-*•]|\d+[.)])\s+")


def _inline(s: str) -> str:
    s = _h.escape(s)
    s = _CODE.sub(r"<code>\1</code>", s)
    s = _BOLD.sub(r"<b>\1</b>", s)
    return _IT.sub(r"<i>\1</i>", s)


def _table(rows: list) -> str:
    grid = [[c.strip() for c in r.strip().strip("|").split("|")]
            for r in rows]
    head = None
    if len(grid) > 1 and all(
            re.fullmatch(r":?-{2,}:?", c) for c in grid[1]):
        head, grid = grid[0], grid[2:]
    parts = ["<table border='1' cellspacing='0' cellpadding='4'>"]
    if head:
        parts.append("<tr>" + "".join(f"<th>{_inline(c)}</th>"
                                      for c in head) + "</tr>")
    for r in grid:
        parts.append("<tr>" + "".join(f"<td>{_inline(c)}</td>"
                                      for c in r) + "</tr>")
    parts.append("</table>")
    return "".join(parts)


def render(md: str) -> str:
    """Markdown text -> an HTML fragment (no <html>/<body>)."""
    out, buf = [], []
    lines = md.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    def flush_par():
        if buf:
            out.append("<p>" + "<br>".join(_inline(x) for x in buf)
                       + "</p>")
            buf.clear()

    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln.strip():
            flush_par()
            i += 1
            continue
        if ln.lstrip().startswith("|"):
            flush_par()
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(lines[i].strip())
                i += 1
            out.append(_table(rows))
            continue
        m = _HEAD.match(ln)
        if m:
            flush_par()
            out.append(f"<h{len(m.group(1))}>"
                       f"{_inline(m.group(2))}</h{len(m.group(1))}>")
            i += 1
            continue
        if _HR.match(ln):
            flush_par()
            out.append("<hr>")
            i += 1
            continue
        if _LI.match(ln):
            flush_par()
            ordered = bool(re.match(r"^\s*\d", ln))
            items = []
            while i < len(lines) and _LI.match(lines[i]):
                items.append(_LI.sub("", lines[i]).strip())
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(
                f"<li>{_inline(x)}</li>" for x in items)
                + f"</{tag}>")
            continue
        buf.append(ln.strip())
        i += 1
    flush_par()
    return "\n".join(out)


def render_doc(md: str, title: str = "") -> str:
    """Standalone HTML page — used for the print/download path."""
    return (f"<html><head><meta charset='utf-8'>"
            f"<title>{_h.escape(title)}</title></head>"
            f"<body style='font-family: Georgia, serif; "
            f"max-width: 46em;'>{render(md)}</body></html>")
