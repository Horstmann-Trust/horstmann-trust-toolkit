"""Diff tab — compare two studbook exports, folder-first workflow."""
from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..diff import diff_studbooks
from ..parsers import load_studbook, detect_format

STATUS_COLOR = {"Added": QColor(200, 240, 200), "Removed": QColor(255, 200, 200),
                "Changed": QColor(255, 235, 180)}
STUDBOOK_EXTS = (".zims", ".ped", ".csv")


class DiffTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.rows = []
        self.files = []           # [(path, mtime), ...] newest first

        # --- folder row -------------------------------------------------
        bar1 = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setPlaceholderText(
            "Folder containing your studbook exports (e.g. a folder of "
            "ZIMS 'Export to PMx' files)")
        self.folder.returnPressed.connect(self.scan_folder)
        b = QPushButton("Browse…"); b.clicked.connect(self.pick_folder)
        bar1.addWidget(QLabel("Folder:")); bar1.addWidget(self.folder)
        bar1.addWidget(b)

        # --- pair selection row ------------------------------------------
        bar2 = QHBoxLayout()
        self.old_combo = QComboBox()
        self.new_combo = QComboBox()
        self.old_combo.currentIndexChanged.connect(self._update_hint)
        self.new_combo.currentIndexChanged.connect(self._update_hint)
        btn_swap = QPushButton("Swap ⇄")
        btn_swap.clicked.connect(self.swap)
        self.btn_diff = QPushButton("Compare")
        self.btn_diff.clicked.connect(self.run)
        self.btn_export = QPushButton("Export diff (CSV)…")
        self.btn_export.clicked.connect(self.export)
        bar2.addWidget(QLabel("Old:")); bar2.addWidget(self.old_combo, 2)
        bar2.addWidget(btn_swap)
        bar2.addWidget(QLabel("New:")); bar2.addWidget(self.new_combo, 2)
        bar2.addWidget(self.btn_diff); bar2.addWidget(self.btn_export)

        # --- results ------------------------------------------------------
        self.summary = QLabel(
            "Pick a folder to list its studbook exports — the two newest "
            "are pre-selected for comparison.")
        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(
            ["StudbookID", "Status", "Field", "Old value", "New value"])
        self.tbl.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)

        lay = QVBoxLayout(self)
        lay.addLayout(bar1)
        lay.addLayout(bar2)
        lay.addWidget(self.summary)
        lay.addWidget(self.tbl)

        last = QSettings("HorstmannTrust", "StudbookQC").value("diff_folder", "")
        if last and os.path.isdir(last):
            self.folder.setText(last)
            self.scan_folder()

    # ------------------------------------------------------------------
    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(
            self, "Folder containing studbook exports",
            self.folder.text() or "")
        if path:
            self.folder.setText(path)
            self.scan_folder()

    def scan_folder(self):
        folder = self.folder.text().strip()
        self.files = []
        self.old_combo.clear(); self.new_combo.clear()
        if not os.path.isdir(folder):
            if folder:
                self.summary.setText("Not a folder: " + folder)
            return
        entries = []
        for name in os.listdir(folder):
            p = os.path.join(folder, name)
            if not os.path.isfile(p):
                continue
            if not name.lower().endswith(STUDBOOK_EXTS):
                continue
            try:
                if detect_format(p) in ("zims", "ped", "exchange"):
                    entries.append((p, os.path.getmtime(p)))
            except Exception:
                continue
        entries.sort(key=lambda x: x[1], reverse=True)
        self.files = entries
        for p, mt in entries:
            label = f"{os.path.basename(p)}   ({datetime.fromtimestamp(mt):%Y-%m-%d %H:%M})"
            self.old_combo.addItem(label, p)
            self.new_combo.addItem(label, p)
        if len(entries) >= 2:
            # newest pair pre-selected: older file on the left
            self.new_combo.setCurrentIndex(0)
            self.old_combo.setCurrentIndex(1)
            self.summary.setText(
                f"{len(entries)} studbook files found — two newest "
                f"pre-selected. Press Compare.")
            self.run()
        elif entries:
            self.new_combo.setCurrentIndex(0)
            self.old_combo.setCurrentIndex(0)
            self.summary.setText("Only one studbook file found — "
                                 "add another export to compare.")
        else:
            self.summary.setText("No .zims / .ped / studbook .csv files "
                                 "found in that folder.")
        QSettings("HorstmannTrust", "StudbookQC").setValue(
            "diff_folder", folder)

    def _update_hint(self):
        # files are newest-first; correct order needs old_index > new_index
        i_old, i_new = self.old_combo.currentIndex(), self.new_combo.currentIndex()
        if -1 < i_old < i_new:
            self.summary.setText(
                "Note: 'Old' is newer than 'New' — press Swap ⇄.")

    def swap(self):
        i = self.old_combo.currentIndex()
        self.old_combo.setCurrentIndex(self.new_combo.currentIndex())
        self.new_combo.setCurrentIndex(i)

    # ------------------------------------------------------------------
    def run(self):
        old_p = self.old_combo.currentData()
        new_p = self.new_combo.currentData()
        if not old_p or not new_p:
            return
        try:
            old = load_studbook(old_p)
            new = load_studbook(new_p)
        except Exception as ex:
            self.summary.setText(f"Load error: {ex}")
            return
        self.rows = diff_studbooks(old, new)
        n_add = sum(1 for r in self.rows if r["status"] == "Added")
        n_rem = sum(1 for r in self.rows if r["status"] == "Removed")
        n_chg = len({r["id"] for r in self.rows if r["status"] == "Changed"})
        base = (f"{os.path.basename(old_p)} ({len(old.animals)})  vs  "
                f"{os.path.basename(new_p)} ({len(new.animals)}):  ")
        if not self.rows:
            self.summary.setText(base + "identical — no differences.")
        else:
            self.summary.setText(
                base + f"{n_add} added, {n_rem} removed, {n_chg} changed "
                f"({sum(1 for r in self.rows if r['status']=='Changed')} "
                f"field edits)")
        self.tbl.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            for c, k in enumerate(["id", "status", "field", "old", "new"]):
                it = QTableWidgetItem(str(row[k]))
                it.setBackground(STATUS_COLOR[row["status"]])
                self.tbl.setItem(r, c, it)

    def export(self):
        if not self.rows:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export diff", "diff.csv",
                                              "CSV files (*.csv)")
        if not path:
            return
        import csv
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["StudbookID", "Status", "Field", "Old", "New"])
            for r in self.rows:
                w.writerow([r["id"], r["status"], r["field"], r["old"],
                            r["new"]])
