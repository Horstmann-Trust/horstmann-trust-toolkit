"""Module H — annual review & handover pack screen."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QTextBrowser, QVBoxLayout,
                               QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import review_pack as rp


class ReviewTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        form = QFormLayout()
        row = QHBoxLayout()
        self.cb_cycle = QComboBox()
        self.cb_aud = QComboBox()
        self.cb_aud.addItems(["internal", "reduced-disclosure"])
        row.addWidget(self.cb_cycle); row.addWidget(self.cb_aud)
        rw = QWidget(); rw.setLayout(row)
        form.addRow("Cycle / audience:", rw)
        lay.addLayout(form)
        top = QHBoxLayout()
        for text, fn in (("Preview review", self._preview),
                         ("Export pack…", self._export),
                         ("Verify a pack…", self._verify)):
            b = QPushButton(text); b.clicked.connect(fn)
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Review pack — what this tab is for",
            "The year-end document for the committee: population "
            "status, what was recommended, what actually happened, "
            "and what is still open.\n\n"
            "Choose the cycle and audience — 'reduced-disclosure' "
            "strips sensitive health detail for external "
            "circulation.\n\n"
            "Export writes the review document plus an immutable "
            ".pkg.zip carrying the data snapshot and a manifest "
            "checksum; 'Verify a pack' re-checks any package "
            "later. Regenerate rather than edit — the figures "
            "must stay reproducible."))
        top.addStretch(1)
        lay.addLayout(top)
        self.out = QTextBrowser()
        lay.addWidget(self.out)
        note = QLabel(
            "Packs are immutable: a correction exports a new revision "
            "linked to the old one. The .pkg.zip carries the programme "
            "data + manifest checksum needed to reproduce the figures; "
            "reopening the .sqcproj under the same engine build is the "
            "documented reproduction path.")
        note.setWordWrap(True); note.setStyleSheet("color:#666;")
        lay.addWidget(note)

    def refresh(self):
        self.cb_cycle.clear()
        for c in self.app.prog.cycles:
            self.cb_cycle.addItem(c.name, c.id)
        cur = self.app.current_cycle()
        if cur:
            for i in range(self.cb_cycle.count()):
                if self.cb_cycle.itemData(i) == cur:
                    self.cb_cycle.setCurrentIndex(i)

    def _cid(self):
        return self.cb_cycle.currentData() or ""

    def _preview(self):
        app = self.app
        if app.sb is None:
            return
        try:
            md = rp.build_review(app.prog, app.sb, app.res,
                                 self._cid(),
                                 audience=self.cb_aud.currentText())
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot build", str(ex))
            return
        self.out.setMarkdown(md)

    def _export(self):
        if self.app.sb is None:
            return
        from ht_gen.eep.wizards import ReviewPackWizard
        wiz = ReviewPackWizard(self.app, self)
        wiz.exec()
        self.refresh()

    def _verify(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Verify a review pack", "",
            "Review package (*.zip);;All files (*)")
        if not path:
            return
        ok, msg = rp.verify_pack(path)
        (QMessageBox.information if ok else QMessageBox.warning)(
            self, "Pack check", msg)
