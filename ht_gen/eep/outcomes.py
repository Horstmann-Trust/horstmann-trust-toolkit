"""Module G — breeding outcomes: attempts, stage events, funnel."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import model as M
from ht_prog import outcomes as out_mod

_COLS = ["Attempt", "Sire × dam", "Institution", "Season",
         "Latest stage", "Events"]


class OutcomesTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        btn_new = QPushButton("New attempt…")
        btn_new.clicked.connect(self._new)
        btn_ev = QPushButton("Record event…")
        btn_ev.clicked.connect(self._event)
        btn_det = QPushButton("Events…")
        btn_det.clicked.connect(self._events)
        for b in (btn_new, btn_ev, btn_det):
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Outcomes — what this tab is for",
            "What happened when pairs were actually tried.\n\n"
            "An ATTEMPT records who was put together, where and for "
            "which season. EVENTS then log how far it got — "
            "opportunity → pair established → eggs/young → "
            "hatched/born → rearing → independence — each as "
            "observed / not observed / unknown. Unknown is never "
            "counted as failure.\n\n"
            "The funnel below the table shows how far the cycle's "
            "attempts progressed.\n\n"
            "Comparisons between institutions or rearing methods "
            "are confounded — shown as description, never as a "
            "quality ranking."))
        top.addStretch(1)
        lay.addLayout(top)
        self.tbl = QTableWidget(0, len(_COLS))
        self.tbl.setHorizontalHeaderLabels(_COLS)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.tbl)
        self.funnel = QLabel("")
        self.funnel.setWordWrap(True)
        lay.addWidget(self.funnel)
        note = QLabel("Outcomes are descriptive — a comparison of "
                      "rearing methods or institutions is confounded "
                      "and is not a quality ranking. Unknown outcomes "
                      "are disclosed, never counted as zero.")
        note.setWordWrap(True); note.setStyleSheet("color:#666;")
        lay.addWidget(note)

    def refresh(self):
        p = self.app.prog
        cyc = self.app.current_cycle()
        rows = [a for a in p.attempts
                if not cyc or a.cycle_id == cyc or not a.cycle_id]
        self.tbl.setRowCount(len(rows))
        for r, a in enumerate(rows):
            vals = [a.id, f"{a.sire_id}×{a.dam_id}", a.institution,
                    a.season, out_mod.attempt_status(a),
                    str(len(a.events))]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v or "—")
                it.setData(Qt.UserRole, a.id)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()
        oc = out_mod.analysis(p, cyc or "")
        lines = [f"<b>{oc['attempts']} attempt(s)</b>"]
        for stage, cts in oc["funnel"].items():
            if cts["observed"] or cts["unknown"] \
                    or cts["not observed"]:
                lines.append(
                    f"{stage}: {cts['observed']} observed · "
                    f"{cts['not observed']} not observed · "
                    f"{cts['unknown']} unknown · "
                    f"{cts['missing']} not reported")
        for k, v in oc["rates"].items():
            lines.append(f"{k}: {v}")
        lines.append(f"<small>{oc['note']}</small>")
        self.funnel.setText("<br>".join(lines))

    def _sel(self):
        r = self.tbl.currentRow()
        it = self.tbl.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _new(self):
        from ht_gen.eep.wizards import AttemptWizard
        if AttemptWizard(self.app, self).exec():
            self.refresh()

    def _event(self):
        aid = self._sel()
        if not aid:
            QMessageBox.information(self, "Pick a row",
                                    "Select an attempt first.")
            return
        dlg = _EventDialog(self.app, aid, self)
        if dlg.exec():
            self.app.mark_dirty(); self.refresh()

    def _events(self):
        aid = self._sel()
        if not aid:
            return
        at = self.app.prog.attempt(aid)
        dlg = QDialog(self); dlg.setWindowTitle(f"Events — {aid}")
        dlg.resize(560, 360)
        lay = QVBoxLayout(dlg)
        t = QTableWidget(0, 6)
        t.setHorizontalHeaderLabels(
            ["Stage", "Status", "Date", "Count", "Method", "Notes"])
        t.setRowCount(len(at.events))
        for r, e in enumerate(at.events):
            for c, v in enumerate([e.stage, e.obs, e.date,
                                   "" if e.count is None
                                   else str(e.count),
                                   e.method, e.notes]):
                t.setItem(r, c, QTableWidgetItem(v or "—"))
        t.resizeColumnsToContents()
        lay.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject); lay.addWidget(bb)
        dlg.exec()


class _EventDialog(QDialog):
    def __init__(self, app, attempt_id, parent=None):
        super().__init__(parent)
        self.app = app; self.attempt_id = attempt_id
        self.setWindowTitle("Record event")
        form = QFormLayout(self)
        self.cb_stage = QComboBox()
        self.cb_stage.addItems([s.value for s in M.EventStage])
        self.cb_obs = QComboBox()
        self.cb_obs.addItems([s.value for s in M.Obs])
        self.ed_date = QLineEdit(); self.ed_date.setPlaceholderText(
            "YYYY-MM-DD (blank = unknown)")
        self.ed_count = QLineEdit(); self.ed_count.setPlaceholderText(
            "eggs/young count — blank = not counted")
        self.ed_method = QLineEdit(); self.ed_method.setPlaceholderText(
            "assessment method (required for fertility results)")
        self.ed_rear = QComboBox()
        self.ed_rear.addItems(["", "parent", "hand", "foster", "mixed"])
        self.ed_obs = QLineEdit(); self.ed_obs.setPlaceholderText("observer")
        self.ed_notes = QLineEdit()
        self.ed_links = QLineEdit(); self.ed_links.setPlaceholderText(
            "offspring studbook id(s), comma-separated")
        form.addRow("Stage:", self.cb_stage)
        form.addRow("Status:", self.cb_obs)
        form.addRow("Date:", self.ed_date)
        form.addRow("Count:", self.ed_count)
        form.addRow("Method:", self.ed_method)
        form.addRow("Rearing:", self.ed_rear)
        form.addRow("Observer:", self.ed_obs)
        form.addRow("Notes:", self.ed_notes)
        form.addRow("Links:", self.ed_links)
        bb = QDialogButtonBox(QDialogButtonBox.Ok
                              | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _ok(self):
        try:
            count = int(self.ed_count.text()) \
                if self.ed_count.text().strip() else None
        except ValueError:
            count = None
        try:
            out_mod.add_event(
                self.app.prog, self.attempt_id,
                self.cb_stage.currentText(),
                obs=self.cb_obs.currentText(),
                date=self.ed_date.text().strip(),
                count=count,
                method=self.ed_method.text().strip(),
                observer=self.ed_obs.text().strip(),
                rearing=self.ed_rear.currentText(),
                notes=self.ed_notes.text().strip(),
                animal_links=[x.strip() for x in
                              self.ed_links.text().split(",")
                              if x.strip()])
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot record", str(ex))
            return
        self.accept()
