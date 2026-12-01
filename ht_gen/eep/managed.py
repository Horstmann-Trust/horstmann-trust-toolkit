"""Module M — coordinator-managed animal statuses UI.

The "managed list": per-animal states (paired, planned pair, hold,
do-not-breed, pending transfer, do-not-move, excluded) that steer
every suggestion engine — mate matrix axes, breeding suggestions,
pair-report candidate lists — so an animal committed, held or
restricted is never proposed elsewhere. Exclusions are visible and
auditable here; nothing is silently dropped.
"""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import model as M
from ht_prog import status as mst

_COLS = ["Animal", "Status", "Partner", "Institution", "Reason",
         "Set by", "Set on", "Until", "State"]
_FILTERS = ["All", "Pairs (current & planned)", "Exclusions",
            "Expiring / expired"]


def _state_of(rec, today) -> str:
    if rec.until and rec.until < today:
        return "expired"
    if rec.until:
        return f"until {rec.until}"
    return "active"


class _StatusDialog(QDialog):
    """Set or update one status record."""

    def __init__(self, app, rec=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Managed status")
        lay = QVBoxLayout(self)
        form = QFormLayout()

        ids = sorted({a.id for a in app.sb.animals} if app.sb else [])
        self.ed_animal = QComboBox(); self.ed_animal.setEditable(True)
        self.ed_animal.addItems(ids)
        self.cb_kind = QComboBox()
        self.cb_kind.addItems([k.value for k in M.MgmtStatus])
        self.ed_partner = QComboBox(); self.ed_partner.setEditable(True)
        self.ed_partner.addItem("")
        self.ed_partner.addItems(ids)
        self.ed_inst = QComboBox(); self.ed_inst.setEditable(True)
        self.ed_inst.addItem("")
        self.ed_inst.addItems(sorted(
            i.code for i in app.prog.programme.institutions))
        self.ed_until = QLineEdit()
        self.ed_until.setPlaceholderText(
            "YYYY-MM-DD — blank = open-ended")
        self.ed_reason = QLineEdit()
        self.help = QLabel(""); self.help.setWordWrap(True)
        self.help.setStyleSheet("color:#555;")

        form.addRow("Animal ID:", self.ed_animal)
        form.addRow("Status:", self.cb_kind)
        form.addRow("Partner:", self.ed_partner)
        form.addRow("Institution:", self.ed_inst)
        form.addRow("Until:", self.ed_until)
        form.addRow("Reason:", self.ed_reason)
        form.addRow(self.help)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok
                              | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        def _help(kind):
            self.help.setText(mst.KIND_HELP.get(kind, ""))
            self.ed_partner.setEnabled(kind in mst.PAIR_KINDS)
            self.ed_inst.setEnabled(
                kind == M.MgmtStatus.PENDING_TRANSFER.value)
        self.cb_kind.currentTextChanged.connect(_help)
        _help(self.cb_kind.currentText())

        if rec:
            self.ed_animal.setCurrentText(rec.animal_id)
            self.cb_kind.setCurrentText(rec.kind)
            self.ed_partner.setCurrentText(rec.partner or "")
            self.ed_inst.setCurrentText(rec.institution or "")
            self.ed_until.setText(rec.until or "")
            self.ed_reason.setText(rec.reason or "")

    def values(self):
        return dict(
            animal_id=self.ed_animal.currentText().strip(),
            kind=self.cb_kind.currentText(),
            partner=self.ed_partner.currentText().strip(),
            institution=self.ed_inst.currentText().strip(),
            until=self.ed_until.text().strip(),
            reason=self.ed_reason.text().strip())


class ManagedTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        self.summary = QLabel(""); self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        top = QHBoxLayout()
        for text, fn in (
                ("Set status…", self._set),
                ("Edit selected…", self._edit),
                ("Clear selected", self._clear),
                ("History…", self._history)):
            b = QPushButton(text); b.clicked.connect(fn)
            top.addWidget(b)
        top.addWidget(QLabel("Show:"))
        self.cb_filter = QComboBox(); self.cb_filter.addItems(_FILTERS)
        self.cb_filter.currentTextChanged.connect(
            lambda _t: self.refresh())
        top.addWidget(self.cb_filter)
        top.addWidget(help_btn(
            self, "Managed list — what this tab is for",
            "Animals the coordinator has taken in or out of the "
            "pool by hand: paired, planned pair, hold, do-not-breed, "
            "pending transfer, do-not-move, excluded.\n\n"
            "These statuses steer every suggestion engine — a held "
            "or committed animal is never proposed elsewhere, in "
            "the mate matrix, breeding suggestions or pair "
            "reports.\n\n"
            "Every record carries a reason and an audit trail; an "
            "'Until' date makes a status self-expiring. Nothing "
            "here is written automatically — statuses are your "
            "decisions, recorded."))
        top.addStretch(1)
        lay.addLayout(top)

        self.tbl = QTableWidget()
        self.tbl.setColumnCount(len(_COLS))
        self.tbl.setHorizontalHeaderLabels(_COLS)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.itemDoubleClicked.connect(lambda _i: self._edit())
        lay.addWidget(self.tbl)

        self.note = QLabel(
            "Statuses here remove animals from every suggestion "
            "engine — mate matrix axes, breeding suggestions and "
            "pair-report candidate lists — so committed or held "
            "animals are never proposed elsewhere. Nothing is "
            "silently dropped: the reason stays on record and in the "
            "audit log.")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#555;")
        lay.addWidget(self.note)

    # --------------------------------------------------------------
    def _today(self) -> str:
        return dt.date.today().isoformat()

    def refresh(self):
        store = self.app.prog
        today = self._today()
        recs = list(store.statuses)
        filt = self.cb_filter.currentText()
        if filt == "Pairs (current & planned)":
            recs = [s for s in recs if s.kind in mst.PAIR_KINDS]
        elif filt == "Exclusions":
            recs = [s for s in recs
                    if s.kind in (M.MgmtStatus.DO_NOT_BREED.value,
                                  M.MgmtStatus.DO_NOT_MOVE.value,
                                  M.MgmtStatus.EXCLUDED.value)]
        elif filt == "Expiring / expired":
            horizon = (dt.date.today()
                       + dt.timedelta(days=30)).isoformat()
            recs = [s for s in recs if s.until and s.until <= horizon]
        recs.sort(key=lambda s: (s.animal_id, s.kind))

        self.tbl.setRowCount(len(recs))
        for r, s in enumerate(recs):
            vals = [s.animal_id, s.kind, s.partner or "—",
                    s.institution or "—", s.reason or "—",
                    s.set_by, s.set_on, s.until or "—",
                    _state_of(s, today)]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                it.setData(Qt.UserRole, s.id)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()

        from collections import Counter
        cnt = Counter(s.kind for s in store.statuses)
        n_exp = sum(1 for s in store.statuses
                    if s.until and s.until < today)
        n_breed = len(mst.excluded_ids(store, "breed"))
        n_move = len(mst.excluded_ids(store, "move"))
        parts = " · ".join(f"{v} {k}" for k, v in sorted(cnt.items()))
        self.summary.setText(
            f"{len(store.statuses)} status records"
            + (f" — {parts}" if parts else "")
            + (f" · {n_exp} expired" if n_exp else "")
            + f" · {n_breed} animal(s) out of breeding suggestions, "
              f"{n_move} out of move suggestions"
            + (" — filters/locks propagate to the mate matrix, "
               "breeding suggestions and pair reports"
               if store.statuses else ""))

    def _selected(self):
        row = self.tbl.currentRow()
        if row < 0:
            return None
        sid = self.tbl.item(row, 0).data(Qt.UserRole)
        return self.app.prog.status(sid)

    def _set(self):
        from ht_gen.eep.wizards import StatusWizard
        if StatusWizard(self.app, self).exec():
            self.refresh()

    def _edit(self):
        rec = self._selected()
        if rec is None:
            QMessageBox.information(
                self, "Managed status",
                "Select a status row first.")
            return
        dlg = _StatusDialog(self.app, rec=rec, parent=self)
        if not dlg.exec():
            return
        self._apply(dlg.values())

    def _apply(self, v):
        try:
            mst.set_status(self.app.prog, actor="local", **v)
        except ValueError as ex:
            QMessageBox.warning(self, "Managed status", str(ex))
            return
        self.app.mark_dirty()
        self.refresh()

    def _clear(self):
        rec = self._selected()
        if rec is None:
            QMessageBox.information(
                self, "Managed status",
                "Select a status row first.")
            return
        if QMessageBox.question(
                self, "Clear status",
                f"Clear '{rec.kind}' on {rec.animal_id}? "
                "The record is removed; the audit log keeps the "
                "history.") != QMessageBox.Yes:
            return
        mst.clear_status(self.app.prog, rec.id, actor="local")
        self.app.mark_dirty()
        self.refresh()

    def _history(self):
        rec = self._selected()
        if rec is None:
            QMessageBox.information(
                self, "Managed status",
                "Select a status row first.")
            return
        lines = [f"{h.get('when', '')} — {h.get('actor', '')}: "
                 f"{h.get('event', '')}"
                 + (f" partner={h['partner']}" if h.get('partner')
                    else "")
                 + (f" until={h['until']}" if h.get('until') else "")
                 + (f" ({h['reason']})" if h.get('reason') else "")
                 for h in rec.history]
        QMessageBox.information(
            self, f"Status history — {rec.animal_id}",
            "\n".join(lines) or "no events recorded")
