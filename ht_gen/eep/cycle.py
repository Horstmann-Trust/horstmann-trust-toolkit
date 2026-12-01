"""Annual-cycle tab — the coordinator's year-start and in-year
rhythm in one place.

- ANNUAL REFRESH — guided review of a new export against the working
  copy: every difference gets an explicit accept/reject before the
  studbook changes; animals missing from the new file are
  acknowledged, never deleted
- CALENDAR — dated programme events (deadlines, status expiries,
  return due-dates, cycle dates, reservations), overdue in red
- MEETING PACK — a species-committee agenda generated from open
  attention, pending decisions and overdue administration, with a
  decision-capture section
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import timeline


class CycleTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        for text, fn in (
                ("Annual refresh wizard…", self._refresh),
                ("Meeting pack wizard…", self._agenda)):
            b = QPushButton(text); b.clicked.connect(fn)
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Cycle — what this tab is for",
            "The programme's annual rhythm.\n\n"
            "REFRESH WIZARD: load the new ZIMS export, see every "
            "difference classified row by row, accept what "
            "applies — animals missing from the new file are "
            "never deleted, and nothing applies unreviewed.\n\n"
            "CALENDAR: every date the programme already records "
            "in one view — action deadlines, status expiries, "
            "request-pack due dates. It displays dates; it does "
            "not schedule anything itself.\n\n"
            "MEETING PACK: an auto-built committee agenda from "
            "open items, with a decision-capture template for "
            "writing outcomes back into the tracker."))
        top.addStretch(1)
        lay.addLayout(top)

        lay.addWidget(QLabel("Coordinator calendar"))
        self.tbl = QTableWidget(0, 4)
        self.tbl.setHorizontalHeaderLabels(
            ["Date", "Kind", "Item", "Ref"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.tbl)

        note = QLabel(
            "The refresh reviews a new studbook export line by line — "
            "nothing applies without an explicit accept, and animals "
            "missing from the new file are never deleted. The "
            "calendar only shows dates the programme already "
            "records; it does not schedule anything itself.")
        note.setWordWrap(True); note.setStyleSheet("color:#666;")
        lay.addWidget(note)

    # ------------------------------------------------------------------
    def refresh(self):
        evs = timeline.events(self.app.prog)
        self.tbl.setRowCount(len(evs))
        for r, e in enumerate(evs):
            for c, v in enumerate(
                    (e["date"], e["kind"], e["text"], e["ref"])):
                it = QTableWidgetItem(v)
                if e["overdue"]:
                    it.setForeground(Qt.red)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()

    # ------------------------------------------------------------------
    def _refresh(self):
        from .wizards import RefreshWizard
        if self.app.sb is None:
            return
        RefreshWizard(self.app, self).exec()
        self.refresh()

    def _agenda(self):
        from .wizards import MeetingWizard
        MeetingWizard(self.app, self).exec()
