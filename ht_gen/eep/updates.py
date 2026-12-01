"""Module E — institution update returns (offline packages).

The coordinator's outbound/inbound loop in one place:

  top table    — every request pack issued, its state, and how long
                 the holder has been sitting on it
  pack buttons — generate a comprehensive request pack (holdings +
                 recommendations + breeding + data questions), export
                 it as JSON / readable text / spreadsheet, mark it sent
  bottom half  — the inbound side: import a returned package and
                 review every proposed field change before it can
                 touch the studbook
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout,
                               QInputDialog, QLabel, QMessageBox,
                               QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import requests as rq
from ht_prog import updates as upd


class UpdatesTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)

        self.lbl_req = QLabel("")
        lay.addWidget(self.lbl_req)
        top = QHBoxLayout()
        for text, fn in (
                ("Request pack wizard…", self._issue),
                ("Issue all packs wizard…", self._issue_all),
                ("Preview pack…", self._preview),
                ("Export text…", self._export_text),
                ("Export spreadsheet…", self._export_csv),
                ("Mark sent", self._mark_sent),
                ("Mark not sent", self._mark_unsent)):
            b = QPushButton(text); b.clicked.connect(fn)
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Updates — what this tab is for",
            "The annual data loop with collections.\n\n"
            "OUTBOUND: request packs — a generated question sheet "
            "per institution covering holdings to confirm, "
            "transfers, breeding outcomes and data gaps. Mark a "
            "pack sent and overdue replies surface in "
            "Attention.\n\n"
            "INBOUND: import the returned file — it is verified "
            "against what was issued (institution, checksum, base "
            "revision), then its proposed field changes queue in "
            "the reconciliation table below for your "
            "accept/reject.\n\n"
            "Nothing touches the studbook without an explicit "
            "accept. Free-text answers stay on the submission — "
            "'Answers…' shows them."))
        top.addStretch(1)
        lay.addLayout(top)
        self.tbl_req = QTableWidget(0, 7)
        self.tbl_req.setHorizontalHeaderLabels(
            ["Institution", "Period", "Issued", "Sent", "State",
             "Questions", "Package"])
        self.tbl_req.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_req.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl_req.setMaximumHeight(170)
        lay.addWidget(self.tbl_req)

        mid = QHBoxLayout()
        for text, fn in (("Import return…", self._import),
                         ("Answers…", self._answers),
                         ("Accept field", self._accept),
                         ("Reject field", self._reject),
                         ("Ask clarification", self._clarify),
                         ("Apply accepted", self._apply)):
            b = QPushButton(text); b.clicked.connect(fn)
            mid.addWidget(b)
        mid.addStretch(1)
        lay.addLayout(mid)
        self.lbl = QLabel("")
        lay.addWidget(self.lbl)
        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(
            ["Field", "Old value", "Proposed", "Decision", "Reviewer"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.tbl)
        note = QLabel(
            "Request packs ask each collection to confirm holdings, "
            "answer outstanding recommendations, report breeding "
            "outcomes and fill data gaps — one file per institution, "
            "sent by email. Offline returns are data files, not "
            "authenticated messages — the checksum catches corruption "
            "but cannot prove who sent it. Every proposed change waits "
            "in review before touching the studbook.")
        note.setWordWrap(True); note.setStyleSheet("color:#666;")
        lay.addWidget(note)

    # ---- refresh ----------------------------------------------------------
    def refresh(self):
        p = self.app.prog
        overdue, recent = rq.outstanding(p)
        open_ids = {r.id for r, _ in overdue + recent}
        reqs = sorted(p.update_requests,
                      key=lambda r: (r.issued_at, r.id), reverse=True)
        self.tbl_req.setRowCount(len(reqs))
        for r, req in enumerate(reqs):
            sent = req.sent_at[:10] if req.sent_at else ""
            state = req.state
            if req.id in {x.id for x, _ in overdue}:
                state = "overdue"
            elif req.state == "issued" and sent:
                state = "awaiting reply"
            elif req.state == "issued" and not sent:
                state = "not sent"
            vals = [req.institution, req.period, req.issued_at[:10],
                    sent or "—", state, str(req.question_count),
                    os.path.basename(req.package_path or "")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v or "—")
                it.setData(Qt.UserRole, req.id)
                if state == "overdue":
                    it.setForeground(Qt.red)
                elif state == "not sent":
                    it.setForeground(Qt.darkYellow)
                elif req.state == "closed":
                    it.setForeground(Qt.darkGreen)
                self.tbl_req.setItem(r, c, it)
        self.tbl_req.resizeColumnsToContents()
        self.lbl_req.setText(
            f"{len(reqs)} request(s) issued · "
            f"{sum(1 for r in reqs if r.state == 'issued' and not r.sent_at)} "
            f"waiting to be sent · "
            f"{len(overdue)} overdue for a reply")

        decs = p.recon
        self.tbl.setRowCount(len(decs))
        for r, d in enumerate(decs):
            vals = [d.field_key, d.old, d.proposed, d.decision,
                    d.reviewer]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v or "—")
                it.setData(Qt.UserRole, d.id)
                if d.decision == "accept":
                    it.setForeground(Qt.darkGreen)
                elif d.decision == "reject":
                    it.setForeground(Qt.red)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()
        pend = len(upd.pending_decisions(p))
        self.lbl.setText(
            f"{sum(1 for s in p.submissions if s.state == 'submitted')} "
            f"submission(s) in · {pend} field(s) pending review")

    # ---- selection helpers -------------------------------------------------
    def _sel(self):
        r = self.tbl.currentRow()
        it = self.tbl.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _sel_req(self):
        r = self.tbl_req.currentRow()
        it = self.tbl_req.item(r, 0) if r >= 0 else None
        if not it:
            return None
        rid = it.data(Qt.UserRole)
        return next((x for x in self.app.prog.update_requests
                     if x.id == rid), None)

    # ---- pack generation ---------------------------------------------------
    def _issue(self):
        from .wizards import PackWizard
        PackWizard(self.app, "single", self).exec()
        self.refresh()

    def _issue_all(self):
        from .wizards import PackWizard
        PackWizard(self.app, "all", self).exec()
        self.refresh()

    def _preview(self):
        req = self._sel_req()
        if not req or not req.package_path:
            return
        try:
            pkg = json.load(open(req.package_path,
                                 encoding="utf-8"))
        except OSError as ex:
            QMessageBox.warning(self, "Preview", str(ex))
            return
        mb = QMessageBox(self)
        mb.setWindowTitle(f"Request pack — {req.institution}")
        mb.setText(f"{len(pkg.get('animals', []))} holdings row(s) · "
                   f"{len(pkg.get('questions', []))} question(s)")
        mb.setDetailedText(rq.render_form(pkg))
        mb.exec()

    def _export_text(self):
        req = self._sel_req()
        if not req or not req.package_path:
            return
        pkg = json.load(open(req.package_path, encoding="utf-8"))
        path, _ = QFileDialog.getSaveFileName(
            self, "Export readable form",
            f"request_{req.institution}_{req.period}.txt",
            "Text (*.txt)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(rq.render_form(pkg))

    def _export_csv(self):
        req = self._sel_req()
        if not req or not req.package_path:
            return
        pkg = json.load(open(req.package_path, encoding="utf-8"))
        path, _ = QFileDialog.getSaveFileName(
            self, "Export spreadsheet",
            f"request_{req.institution}_{req.period}.csv",
            "Spreadsheet (*.csv)")
        if not path:
            return
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(rq.render_csv(pkg))

    def _mark_sent(self):
        req = self._sel_req()
        if not req:
            return
        rq.mark_sent(self.app.prog, req.id)
        self.app.mark_dirty(); self.refresh()

    def _mark_unsent(self):
        req = self._sel_req()
        if not req:
            return
        req.sent_at = ""
        self.app.prog.log("local", "unsent", "UpdateRequest",
                          req.id, f"sent mark cleared ({req.institution})")
        self.app.mark_dirty(); self.refresh()

    # ---- inbound side -------------------------------------------------------
    def _import(self):
        from ht_gen.eep.wizards import ImportWizard
        wiz = ImportWizard(self.app, self)
        wiz.exec()
        if wiz.sub is not None:
            self.refresh()

    def _answers(self):
        """Show question answers kept on submissions — breeding
        outcomes, parentage reports and other non-field replies."""
        subs = [s for s in self.app.prog.submissions if s.answers]
        if not subs:
            QMessageBox.information(self, "No answers",
                                    "No question answers on file.")
            return
        sid, okd = QInputDialog.getItem(
            self, "Question answers", "Submission:",
            [f"{s.id} — {s.received_at[:10]} ({len(s.answers)})"
             for s in subs], 0, False)
        if not okd:
            return
        s = subs[[f"{x.id} — {x.received_at[:10]} "
                  f"({len(x.answers)})" for x in subs].index(sid)]
        L = []
        for a in s.answers:
            L.append(f"[{a.get('section','')}] {a.get('question','')}")
            L.append(f"    answer: {a.get('answer','—')}")
            if a.get("comment"):
                L.append(f"    comment: {a['comment']}")
            L.append("")
        mb = QMessageBox(self)
        mb.setWindowTitle(f"Answers — {s.id}")
        mb.setText(f"{len(s.answers)} answer(s) — these do not touch "
                   "the studbook; action them yourself.")
        mb.setDetailedText("\n".join(L))
        mb.exec()

    def _verdict(self, v):
        did = self._sel()
        if not did:
            return
        note, okd = QInputDialog.getText(self, "Review",
                                         "Note (optional):")
        try:
            upd.decide_field(self.app.prog, did, v,
                             note=note if okd else "")
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot decide", str(ex))
            return
        self.app.mark_dirty(); self.refresh()

    def _accept(self):
        self._verdict("accept")

    def _reject(self):
        self._verdict("reject")

    def _clarify(self):
        self._verdict("clarify")

    def _apply(self):
        app = self.app
        subs = [s for s in app.prog.submissions
                if s.state == "pending"]
        if not subs:
            QMessageBox.information(self, "Nothing to apply",
                                    "No pending submissions.")
            return
        sid, okd = QInputDialog.getItem(
            self, "Apply", "Submission:", [s.id for s in subs], 0,
            False)
        if not okd:
            return
        try:
            n = upd.apply_accepted(app.prog, app.sb, sid)
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot apply", str(ex))
            return
        app.on_data_edited()
        QMessageBox.information(
            self, "Applied",
            f"{n} accepted change(s) written to the working records. "
            f"Dependent results are now marked for re-check "
            f"(data revision {app.prog.data_rev}).")
        self.refresh()
