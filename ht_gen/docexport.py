"""Render the programme's markdown-ish documents (review pack,
masterplan sheets, meeting agenda) to Word .docx and PDF.

.docx goes through python-docx; PDF through Qt's own markdown →
QTextDocument → QPrinter pipeline — no third-party PDF library.
Both live here (not ht_prog) because they need desktop
dependencies the web bundle cannot ship (PySide6, python-docx's
lxml)."""
from __future__ import annotations

import re

from PySide6.QtGui import QTextDocument
from PySide6.QtPrintSupport import QPrinter


def export_pdf(md: str, path: str):
    """Real PDF via Qt — markdown headings/bullets/bold all render."""
    doc = QTextDocument()
    doc.setMarkdown(md)
    pr = QPrinter(QPrinter.HighResolution)
    pr.setOutputFormat(QPrinter.PdfFormat)
    pr.setOutputFileName(path)
    doc.print_(pr)


_BOLD = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")


def _runs(p, text: str):
    """Add runs to a docx paragraph, honouring **bold** / *italic*."""
    for part in _BOLD.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            p.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") \
                and len(part) > 2:
            p.add_run(part[1:-1]).italic = True
        else:
            p.add_run(part)


def export_docx(md: str, path: str):
    """Convert the app's markdown-ish text to a Word document —
    # levels → headings, '- ' lines → bullets, **bold** kept."""
    import docx

    d = docx.Document()
    for line in md.splitlines():
        s = line.rstrip()
        if not s:
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            d.add_heading(m.group(2).strip("* "), level=len(m.group(1)))
            continue
        stripped = s.lstrip()
        if stripped.startswith("- "):
            indent = len(s) - len(stripped)
            style = "List Bullet" if indent < 2 else "List Bullet 2"
            try:
                p = d.add_paragraph(style=style)
            except KeyError:
                p = d.add_paragraph(style="List Bullet")
            _runs(p, stripped[2:])
            continue
        if set(stripped) <= {"=", "-"}:      # ===== / ----- rules
            continue
        _runs(d.add_paragraph(), s)
    d.save(path)
