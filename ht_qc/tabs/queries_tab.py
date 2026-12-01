"""Queries tab — draft per-institution verification emails from issues."""
from __future__ import annotations

import urllib.parse

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog,
                               QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QSplitter,
                               QVBoxLayout, QWidget, QMessageBox)

from ..checks import run_checks
from ..queries import group_by_location, draft_email


class QueriesTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.groups = {}

        bar = QHBoxLayout()
        self.btn_build = QPushButton("Build queries from current file")
        self.btn_build.clicked.connect(self.build)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Your name (for the sign-off)")
        self.name_edit.setText(
            QSettings("HorstmannTrust", "StudbookQC").value("keeper_name", ""))
        from PySide6.QtWidgets import QComboBox
        self.term_combo = QComboBox()
        self.term_combo.addItems(["hatched", "born"])
        self.term_combo.setCurrentText(
            QSettings("HorstmannTrust", "StudbookQC").value("offspring_term",
                                                          "hatched"))
        self.term_combo.currentTextChanged.connect(self.show_draft)
        self.chk_gan = QCheckBox("Include GAN")
        self.chk_gan.setToolTip(
            "Add each bird's GAN (global accession number) to its "
            "reference in the email")
        self.chk_gan.setChecked(
            QSettings("HorstmannTrust", "StudbookQC").value(
                "include_gan", "1") == "1")
        self.chk_gan.toggled.connect(self.show_draft)
        bar.addWidget(self.btn_build)
        bar.addWidget(QLabel("Signed:")); bar.addWidget(self.name_edit)
        bar.addWidget(QLabel("Wording:")); bar.addWidget(self.term_combo)
        bar.addWidget(self.chk_gan)
        bar.addStretch(1)

        self.loc_list = QListWidget()
        self.loc_list.itemSelectionChanged.connect(self.show_draft)

        right = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(QLabel("To:"))
        self.to_edit = QLineEdit()
        self.to_edit.setPlaceholderText("recipient email — remembered per site")
        row.addWidget(self.to_edit)
        self.btn_mail = QPushButton("Open in mail client")
        self.btn_mail.clicked.connect(self.open_mail)
        self.btn_copy = QPushButton("Copy email")
        self.btn_copy.clicked.connect(self.copy_email)
        self.btn_all = QPushButton("Export all drafts…")
        self.btn_all.clicked.connect(self.export_all)
        row.addWidget(self.btn_mail); row.addWidget(self.btn_copy)
        row.addWidget(self.btn_all)
        right.addLayout(row)
        self.preview = QPlainTextEdit()
        self.preview.setPlaceholderText(
            "Build queries to see a drafted email here — edit freely "
            "before sending.")
        right.addWidget(self.preview)

        left = QVBoxLayout()
        left.addWidget(QLabel("Institutions (by number of flagged records)"))
        scope = QLabel("Location-scoped issues only — studbook-wide "
                       "errors (duplicate IDs, pedigree cycles) are "
                       "listed under Validate.")
        scope.setWordWrap(True)
        scope.setStyleSheet("color: #666; font-size: 11px;")
        left.addWidget(scope)
        left.addWidget(self.loc_list)
        lw = QWidget(); lw.setLayout(left)
        rw = QWidget(); rw.setLayout(right)
        split = QSplitter()
        split.addWidget(lw); split.addWidget(rw)
        split.setSizes([280, 700])

        lay = QVBoxLayout(self)
        lay.addLayout(bar)
        lay.addWidget(split)

    # ------------------------------------------------------------------
    def on_studbook_loaded(self):
        self.groups = {}
        self.loc_list.clear()
        self.preview.clear()
        if self.mw.sb:
            self.build()

    def build(self):
        sb = self.mw.sb
        if not sb:
            self.mw.statusBar().showMessage("Open a studbook first.")
            return
        issues = run_checks(sb)
        self.groups = group_by_location(sb, issues)
        self.loc_list.clear()
        for loc, items in self.groups.items():
            QListWidgetItem(f"{loc}   ({len(items)})", self.loc_list)
        if self.loc_list.count():
            self.loc_list.setCurrentRow(0)
        self.mw.statusBar().showMessage(
            f"{len(self.groups)} institutions to contact")

    def current_loc(self):
        it = self.loc_list.currentItem()
        return it.text().rsplit("   (", 1)[0] if it else None

    def current_draft(self):
        loc = self.current_loc()
        if loc is None or not self.mw.sb:
            return None, None
        return draft_email(self.mw.sb, loc, self.groups[loc],
                           keepers_name=self.name_edit.text(),
                           term=self.term_combo.currentText(),
                           include_gan=self.chk_gan.isChecked())

    def show_draft(self):
        loc = self.current_loc()
        if loc is None:
            return
        subj, body = self.current_draft()
        self.preview.setPlainText(f"Subject: {subj}\n\n{body}")
        self.to_edit.setText(
            QSettings("HorstmannTrust", "StudbookQC").value(
                f"mailto/{loc}", ""))

    def open_mail(self):
        loc = self.current_loc()
        if loc is None:
            return
        subj, body = self.current_draft()
        to = self.to_edit.text().strip()
        QSettings("HorstmannTrust", "StudbookQC").setValue(
            f"mailto/{loc}", to)
        QSettings("HorstmannTrust", "StudbookQC").setValue(
            "offspring_term", self.term_combo.currentText())
        QSettings("HorstmannTrust", "StudbookQC").setValue(
            "include_gan", "1" if self.chk_gan.isChecked() else "0")
        url = ("mailto:" + urllib.parse.quote(to) +
               "?subject=" + urllib.parse.quote(subj) +
               "&body=" + urllib.parse.quote(body))
        QDesktopServices.openUrl(QUrl(url))

    def copy_email(self):
        if self.preview.toPlainText():
            QApplication.clipboard().setText(self.preview.toPlainText())
            self.mw.statusBar().showMessage("Email copied to clipboard")

    def export_all(self):
        if not self.groups or not self.mw.sb:
            return
        path = QFileDialog.getExistingDirectory(
            self, "Folder to write one .txt draft per institution")
        if not path:
            return
        import os, re
        for loc, items in self.groups.items():
            subj, body = draft_email(
                self.mw.sb, loc, items,
                keepers_name=self.name_edit.text(),
                term=self.term_combo.currentText(),
                include_gan=self.chk_gan.isChecked())
            safe = re.sub(r"[^\w\- ]", "_", loc)[:40] or "no_location"
            with open(os.path.join(path, f"query_{safe}.txt"), "w",
                      encoding="utf-8") as fh:
                fh.write(f"Subject: {subj}\n\n{body}")
        self.mw.statusBar().showMessage(
            f"{len(self.groups)} drafts written to {path}")
        QSettings("HorstmannTrust", "StudbookQC").setValue(
            "keeper_name", self.name_edit.text())
        QSettings("HorstmannTrust", "StudbookQC").setValue(
            "offspring_term", self.term_combo.currentText())
        QSettings("HorstmannTrust", "StudbookQC").setValue(
            "include_gan", "1" if self.chk_gan.isChecked() else "0")
