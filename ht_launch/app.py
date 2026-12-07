"""Horstmann Trust Toolkit — launch hub for Studbook QC and Pedigree Genetics."""
from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow,
                               QPushButton, QVBoxLayout, QWidget)

from ht_qc.app import STYLESHEET

APPS = [
    ("StudbookQC", "Studbook QC",
     "Validate, clean and prepare studbook data for PMx — record-level "
     "checks, safe fixes, export diffs, format conversion, and drafted "
     "emails to holding institutions."),
    ("PedigreeGen", "Pedigree Genetics",
     "Analyse the pedigree — inbreeding and mean kinship per animal, "
     "founder contributions, %GD retained, candidate breeding pairs and "
     "gene-diversity projections."),
]


def _apps_root() -> str:
    """Directory holding the sibling apps.

    Frozen Windows builds are three .exes side by side; frozen macOS
    builds are Foo.app bundles, so climb out of Foo.app/Contents/MacOS
    back to the folder holding the bundles.
    """
    if getattr(sys, "frozen", False):
        here = os.path.dirname(sys.executable)
        if sys.platform == "darwin":
            return os.path.abspath(os.path.join(here, "..", "..", ".."))
        return here
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here,
                        "dist_mac" if sys.platform == "darwin" else "dist")


def _sibling_path(root: str, stem: str, platform: str) -> str:
    """Launchable sibling app path inside *root* for the platform."""
    if platform == "darwin":
        return os.path.join(root, stem + ".app", "Contents", "MacOS", stem)
    if platform == "win32":
        return os.path.join(root, stem + ".exe")
    return os.path.join(root, stem)


def _app_path(stem: str) -> str:
    return _sibling_path(_apps_root(), stem, sys.platform)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Horstmann Trust Toolkit")
        self.setFixedWidth(560)

        lay = QVBoxLayout()
        title = QLabel("Horstmann Trust Toolkit")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        sub = QLabel("Studbook QC + Pedigree Genetics tools")
        lay.addWidget(title); lay.addWidget(sub)
        lay.addSpacing(12)

        frow = QHBoxLayout()
        frow.addWidget(QLabel("Export file (optional):"))
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText(
            "Pick a PMx/ZIMS export (.zip, .zims, .ped…) to open it "
            "directly…")
        btn_browse = QPushButton("Browse…")
        btn_browse.clicked.connect(self.browse)
        frow.addWidget(self.file_edit, 1)
        frow.addWidget(btn_browse)
        lay.addLayout(frow)
        lay.addSpacing(14)

        self.status = QLabel("")
        for stem, name, desc in APPS:
            card = QPushButton()
            card.setCursor(Qt.PointingHandCursor)
            card.setMinimumHeight(86)
            card.setText(f"{name}\n\n{desc}")
            card.setStyleSheet(
                "QPushButton { text-align: left; padding: 12px 16px; "
                "font-weight: normal; }")
            card.clicked.connect(
                lambda _=False, s=stem, n=name: self.launch(s, n))
            lay.addWidget(card)
            lay.addSpacing(8)

        lay.addSpacing(6)
        lay.addWidget(self.status)

        w = QWidget(); w.setLayout(lay)
        self.setCentralWidget(w)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose export file", "",
            "PMx/ZIMS exports (*.zip *.zims *.ped *.csv *.txt);;"
            "All files (*)")
        if path:
            self.file_edit.setText(path)

    def launch(self, stem, name):
        exe_path = _app_path(stem)
        if not os.path.exists(exe_path):
            self.status.setText(f"{name} not found next to this launcher "
                                f"— expected: {exe_path}")
            return
        args = [exe_path]
        f = self.file_edit.text().strip()
        if f:
            if os.path.exists(f):
                args.append(f)
            else:
                self.status.setText(f"File not found: {f}")
                return
        try:
            subprocess.Popen(args)
            self.status.setText(f"Launched {name}"
                                + (f" with {os.path.basename(f)}" if f
                                   else ""))
        except OSError as ex:
            self.status.setText(f"Could not launch {name}: {ex}")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Horstmann Trust Toolkit")
    app.setStyleSheet(STYLESHEET)
    mw = MainWindow()
    mw.show()
    sys.exit(app.exec())
