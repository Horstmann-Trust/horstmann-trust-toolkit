"""Module C — practical suitability editor + list."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import model as M
from ht_prog import suitability as suit

_COLS = ["Subject", "Field", "Outcome", "Confirmation", "Source",
         "Reporter", "Review date", "Hard block", "Updated"]


class SuitabilityTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.lbl = QLabel("")
        btn_add = QPushButton("New assessment…")
        btn_add.clicked.connect(self._add)
        btn_confirm = QPushButton("Mark confirmed")
        btn_confirm.clicked.connect(lambda: self._edit(
            confirmation=M.Confirm.CONFIRMED.value))
        btn_stale = QPushButton("Run stale check")
        btn_stale.clicked.connect(self._stale)
        for b in (btn_add, btn_confirm, btn_stale):
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Suitability — what this tab is for",
            "Practical facts about animals, pairs or institutions — "
            "compatibility, transport permits, quarantine, health "
            "restrictions — kept strictly separate from genetic "
            "rank. An unsuitable animal can still be genetically "
            "valuable; there is deliberately no combined score.\n\n"
            "'Unknown' is never treated as suitable.\n\n"
            "A HARD BLOCK stops any recommendation covering that "
            "subject from being approved until it is resolved or "
            "explicitly excepted.\n\n"
            "Confirmed assessments past their review date go stale "
            "automatically — 'Run stale check' refreshes the flags."))
        top.addStretch(1)
        lay.addLayout(top)
        lay.addWidget(self.lbl)
        self.tbl = QTableWidget(0, len(_COLS))
        self.tbl.setHorizontalHeaderLabels(_COLS)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.tbl)
        note = QLabel("Practical status is tracked separately from "
                      "genetic rank — there is deliberately no combined "
                      "score. 'Unknown' is never treated as suitable.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#666;")
        lay.addWidget(note)

    def refresh(self):
        p = self.app.prog
        self.tbl.setRowCount(len(p.assessments))
        for r, a in enumerate(sorted(p.assessments,
                                     key=lambda x: x.updated,
                                     reverse=True)):
            vals = ["+".join(a.subject_ids), a.field, a.outcome,
                    a.confirmation, a.source, a.reporter,
                    a.review_date,
                    "YES" if a.hard_block else "",
                    a.updated[:10]]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v or "—")
                it.setData(Qt.UserRole, a.id)
                if a.hard_block and not a.exception_reason:
                    it.setForeground(Qt.red)
                elif a.confirmation == M.Confirm.DISPUTED.value:
                    it.setForeground(Qt.darkMagenta)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()
        un = suit.unresolved(p)
        self.lbl.setText(
            f"{len(p.assessments)} assessment(s) — "
            f"{len(un)} need review" if p.assessments else
            "No assessments yet — record compatibility, capacity and "
            "restrictions as they arrive from institutions.")

    def _sel_id(self):
        r = self.tbl.currentRow()
        it = self.tbl.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _add(self):
        from ht_gen.eep.wizards import AssessWizard
        if AssessWizard(self.app, self).exec():
            self.refresh()

    def _edit(self, **kw):
        aid = self._sel_id()
        if not aid:
            return
        try:
            suit.update_assessment(self.app.prog, aid,
                                   actor="local", **kw)
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot update", str(ex))
            return
        self.app.mark_dirty()
        self.refresh()

    def _stale(self):
        n = suit.stale_check(self.app.prog)
        QMessageBox.information(
            self, "Stale check",
            f"{n} confirmed assessment(s) passed their review date "
            f"and are now marked stale." if n else
            "Nothing went stale.")
        if n:
            self.app.mark_dirty()
        self.refresh()

