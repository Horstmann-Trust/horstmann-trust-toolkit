"""Guided open-file dialog shared by the desktop apps.

Explains each accepted file type before the file picker appears —
users often don't realise the .zip downloaded from ZIMS can be opened
directly. Returns the chosen paths (multi-select allowed); the caller
decides how to route them (studbook vs aux merge vs .sqcproj project).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog,
                               QLabel, QPushButton, QVBoxLayout)

_INFO = """<h3 style="margin-top:0">What can I open?</h3>
<table cellspacing="4" cellpadding="2">
<tr><td valign="top"><b>ZIMS export — .zip</b></td>
    <td>The zip you download straight from ZIMS — <b>no need to extract
    it</b>. The studbook and any moves/genetics data inside are read
    automatically.</td></tr>
<tr><td valign="top"><b>Studbook — .zims .ped .csv</b></td>
    <td>A plain studbook export file, e.g. already extracted or saved
    by PMx / SPARKS.</td></tr>
<tr><td valign="top"><b>Extra data — .csv .txt</b></td>
    <td>Moves / genetics / census exports. If a studbook is already
    open these are <b>merged into it</b> (birth &amp; death events,
    census years).</td></tr>
<tr><td valign="top"><b>Project — .sqcproj</b></td>
    <td>A saved session from this app or the online version — reopens
    the studbook plus everything that was merged into it.</td></tr>
</table>
<p><i>You can select several files at once. Everything is processed on
this computer — nothing is uploaded anywhere.</i></p>"""

FILE_FILTER = ("Studbook & auxiliary files (*.zip *.zims *.ped *.csv "
               "*.txt *.sqcproj);;All files (*)")


def choose_files(parent) -> list:
    """Show the wizard, then the file picker. Returns [] on cancel."""
    dlg = QDialog(parent)
    dlg.setWindowTitle("Open files")
    lay = QVBoxLayout(dlg)
    lab = QLabel(_INFO)
    lab.setTextFormat(Qt.RichText)
    lab.setWordWrap(True)
    lay.addWidget(lab)
    btns = QDialogButtonBox(QDialogButtonBox.Cancel)
    choose = QPushButton("Choose files…")
    choose.setDefault(True)
    btns.addButton(choose, QDialogButtonBox.AcceptRole)
    btns.accepted.connect(dlg.accept)
    btns.rejected.connect(dlg.reject)
    lay.addWidget(btns)
    dlg.resize(560, 0)
    if dlg.exec() != QDialog.Accepted:
        return []
    paths, _ = QFileDialog.getOpenFileNames(
        parent, "Open studbook, auxiliary export or project", "",
        FILE_FILTER)
    return paths
