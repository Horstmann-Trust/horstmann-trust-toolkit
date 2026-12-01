"""Module D — recommendation & action tracker UI.

Five state dimensions shown separately; approval gated by role +
evidence + no hard blocks + no conflicts. Actions carry dependencies.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QMessageBox,
                               QPushButton, QTableWidget,
                               QTableWidgetItem, QTextBrowser,
                               QTextEdit, QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import model as M
from ht_prog import tracker as trk

_COLS = ["ID", "Kind", "Animals", "Institutions", "Decision",
         "Comms", "Implementation", "Outcome", "Rev", "Evidence"]


class TrackerTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        for text, fn in (
                ("Suggest drafts…", self._suggest),
                ("Parse reply…", self._parse_reply),
                ("New recommendation…", self._new),
                ("Submit for review", self._submit),
                ("Approve…", self._approve),
                ("Reject / changes / withdraw…", self._other),
                ("Record institution response…", self._response),
                ("Mark comms…", self._comm),
                ("Implementation…", self._impl),
                ("Add action…", self._add_action),
                ("Update action…", self._set_action),
                ("Details…", self._detail),
                ("Check conflicts", self._conflicts)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Recommendations — what this tab is for",
            "The full recommendation lifecycle in one row per item: "
            "draft → in review → approved/rejected → communicated → "
            "implemented → outcome.\n\n"
            "Approval needs four things — an approver-role actor, an "
            "evidence snapshot, no unresolved hard blocks, and no "
            "conflicts. The app enforces all four.\n\n"
            "Institution responses, communication state and "
            "follow-up actions hang off each row; 'Check conflicts' "
            "finds approved recommendations that contradict each "
            "other.\n\n"
            "Approval here is a LOCAL record — it names who clicked "
            "approve; it cannot verify a committee decision."))
        top.addStretch(1)
        lay.addLayout(top)
        self.lbl = QLabel("")
        lay.addWidget(self.lbl)
        self.tbl = QTableWidget(0, len(_COLS))
        self.tbl.setHorizontalHeaderLabels(_COLS)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.setWordWrap(False)
        lay.addWidget(self.tbl)
        note = QLabel("Approval recorded here is a LOCAL record — it "
                      "names the approver but cannot verify a committee "
                      "decision. Communication states record what the "
                      "user reports, not proof of delivery.")
        note.setWordWrap(True); note.setStyleSheet("color:#666;")
        lay.addWidget(note)

    # ------------------------------------------------------------------
    def refresh(self):
        p = self.app.prog
        recs = sorted(p.recommendations, key=lambda r: r.updated,
                      reverse=True)
        self.tbl.setRowCount(len(recs))
        for row, r in enumerate(recs):
            snap = p.snapshot(r.snapshot_id)
            vals = [r.id, r.kind if r.kind != M.RecKind.CUSTOM.value
                    else r.custom_label,
                    "+".join(r.animal_ids), ", ".join(r.institutions),
                    r.decision_state, r.comm_state, r.impl_state,
                    r.outcome_state, str(r.revision),
                    (snap.label or snap.id) if snap else "—"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v or "—")
                it.setData(Qt.UserRole, r.id)
                if r.decision_state == M.DecState.APPROVED.value:
                    it.setForeground(Qt.darkGreen)
                self.tbl.setItem(row, c, it)
        self.tbl.resizeColumnsToContents()
        conf = trk.find_conflicts(p)
        over = trk.due_actions(p)
        self.lbl.setText(
            f"{len(recs)} recommendation(s) · "
            f"{sum(1 for r in recs if r.decision_state == M.DecState.APPROVED.value)} approved"
            + (f" · <b style='color:#b03030'>{len(conf)} conflict(s)"
               f"</b>" if conf else "")
            + (f" · <b style='color:#b03030'>{overdue_count(over)} "
               f"overdue action(s)</b>" if over else ""))

    def _sel(self):
        row = self.tbl.currentRow()
        it = self.tbl.item(row, 0) if row >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _parse_reply(self):
        _ReplyDialog(self.app, self).exec()
        self.refresh()

    def _suggest(self):
        from ht_gen.eep.wizards import SuggestWizard
        if SuggestWizard(self.app, parent=self).exec():
            self.refresh()

    def _new(self):
        from ht_gen.eep.wizards import RecWizard
        if RecWizard(self.app, self).exec():
            self.refresh()

    def _submit(self):
        rid = self._sel()
        if rid:
            trk.submit_review(self.app.prog, rid)
            self.app.mark_dirty(); self.refresh()

    def _approve(self):
        rid = self._sel()
        if not rid:
            return
        who, okd = QInputDialog.getText(
            self, "Approve", "Approver name (must hold an approver "
            "or coordinator role in Programme setup):")
        if not okd:
            return
        note, okn = QInputDialog.getText(self, "Approve",
                                       "Decision note / committee ref:")
        try:
            trk.approve(self.app.prog, rid, who.strip(),
                        note=note if okn else "")
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot approve", str(ex))
            return
        self.app.mark_dirty(); self.refresh()

    def _other(self):
        rid = self._sel()
        if not rid:
            return
        state, okd = QInputDialog.getItem(
            self, "Decision", "Set decision state:",
            [M.DecState.REJECTED.value,
             M.DecState.CHANGES_REQUESTED.value,
             M.DecState.WITHDRAWN.value,
             M.DecState.SUPERSEDED.value], 0, False)
        if not okd:
            return
        note, okn = QInputDialog.getText(self, "Decision", "Reason:")
        trk.decide(self.app.prog, rid, state, note=note if okn else "")
        self.app.mark_dirty(); self.refresh()

    def _response(self):
        rid = self._sel()
        if not rid:
            return
        r = self.app.prog.rec(rid)
        inst, okd = QInputDialog.getItem(
            self, "Institution response", "Institution:",
            [i.code for i in self.app.prog.programme.institutions]
            or r.institutions, 0, False)
        if not okd:
            return
        state, oks = QInputDialog.getItem(
            self, "Institution response", "Response:",
            [s.value for s in M.RespState], 0, False)
        if not oks:
            return
        note, okn = QInputDialog.getText(
            self, "Institution response",
            "Note / conditions:")
        trk.set_response(self.app.prog, rid, inst, state,
                         note=note if okn else "")
        self.app.mark_dirty(); self.refresh()

    def _comm(self):
        rid = self._sel()
        if not rid:
            return
        state, okd = QInputDialog.getItem(
            self, "Communication state",
            "Recorded communication state (a report, not proof of "
            "delivery):", [s.value for s in M.CommState], 0, False)
        if okd:
            trk.set_comm(self.app.prog, rid, state)
            self.app.mark_dirty(); self.refresh()

    def _impl(self):
        rid = self._sel()
        if not rid:
            return
        state, oks = QInputDialog.getItem(
            self, "Implementation state",
            "Where did this plan actually get to? ('on hold' and "
            "'cancelled' are recorded answers — an unexplained "
            "'not started' is what follow-through flags):",
            [s.value for s in M.ImplState], 0, False)
        if not oks:
            return
        note, okn = QInputDialog.getText(
            self, "Implementation state",
            "Note (why, or a delay reason):")
        trk.set_impl(self.app.prog, rid, state,
                     note=note if okn else "")
        self.app.mark_dirty(); self.refresh()

    def _add_action(self):
        rid = self._sel()
        if not rid:
            return
        r = self.app.prog.rec(rid)
        text, okd = QInputDialog.getText(self, "New action",
                                         "Action (e.g. 'transfer 1234 "
                                         "before pairing'):")
        if not okd or not text.strip():
            return
        owner, oko = QInputDialog.getText(self, "New action", "Owner:")
        dl, okdl = QInputDialog.getText(self, "New action",
                                      "Deadline YYYY-MM-DD (blank=none):")
        deps = [a.id for a in r.actions
                if a.status != M.ImplState.COMPLETED.value]
        dep = ""
        if deps:
            dep, okdep = QInputDialog.getItem(
                self, "Dependency",
                "Depends on earlier action? (blank = none)",
                [""] + deps, 0, False)
        trk.add_action(self.app.prog, rid, text.strip(),
                       owner=owner.strip() if oko else "",
                       deadline=dl.strip() if okdl else "",
                       depends_on=[dep] if dep else [])
        self.app.mark_dirty(); self.refresh()

    def _set_action(self):
        rid = self._sel()
        if not rid:
            return
        r = self.app.prog.rec(rid)
        ids = [a.id for a in r.actions]
        if not ids:
            QMessageBox.information(self, "No actions",
                                    "Add an action first.")
            return
        aid, okd = QInputDialog.getItem(self, "Update action",
                                        "Action:", ids, 0, False)
        if not okd:
            return
        state, oks = QInputDialog.getItem(
            self, "Update action", "New status:",
            [s.value for s in M.ImplState], 0, False)
        if not oks:
            return
        note, okn = QInputDialog.getText(
            self, "Update action",
            "Progress note / evidence / delay reason:")
        try:
            trk.set_action(self.app.prog, rid, aid, state,
                           note=note if okn else "")
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot update", str(ex))
            return
        self.app.mark_dirty(); self.refresh()

    def _conflicts(self):
        conf = trk.find_conflicts(self.app.prog)
        QMessageBox.information(
            self, "Conflicts",
            "\n".join(f"{a} ↔ {b}: {why}" for a, b, why in conf)
            or "No conflicting active recommendations.")

    def _detail(self):
        rid = self._sel()
        if not rid:
            return
        r = self.app.prog.rec(rid)
        snap = self.app.prog.snapshot(r.snapshot_id)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Recommendation {r.id}")
        dlg.resize(640, 560)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser()
        hist = "".join(
            f"<tr><td>rev {h.rev}</td><td>{h.decision_state}</td>"
            f"<td>{h.decided_by}</td><td>{h.decided_at[:16]}</td>"
            f"<td>{h.note}</td></tr>" for h in r.history)
        acts = "".join(
            f"<tr><td>{a.id}</td><td>{a.text}</td><td>{a.owner}</td>"
            f"<td>{a.deadline}</td><td>{a.status}</td>"
            f"<td>{a.delay_reason or ''}</td></tr>"
            for a in r.actions)
        resp = "".join(
            f"<tr><td>{x.institution}</td><td>{x.state}</td>"
            f"<td>{x.date}</td><td>{x.conditions or x.note}</td></tr>"
            for x in r.responses)
        tb.setHtml(
            f"<h3>{r.kind} — {'+'.join(r.animal_ids)}</h3>"
            f"<p>cycle {r.cycle_id or '—'} · rev {r.revision} · "
            f"decision <b>{r.decision_state}</b> · comms "
            f"{r.comm_state} · impl {r.impl_state} · outcome "
            f"{r.outcome_state}<br>evidence snapshot: "
            f"{snap.id if snap else '—'} "
            f"({snap.record_count if snap else 0} records, hash "
            f"{(snap.source_hash[:12] + '…') if snap else ''})<br>"
            f"rationale: {r.rationale or '—'}<br>alternatives: "
            f"{', '.join(r.alternatives) or '—'}<br>effective "
            f"{r.effective_from or '?'} → {r.effective_to or '?'}</p>"
            f"<h4>Responses</h4><table border=1 cellspacing=0 "
            f"cellpadding=3>{resp or '<tr><td>none</td></tr>'}</table>"
            f"<h4>Actions</h4><table border=1 cellspacing=0 "
            f"cellpadding=3>{acts or '<tr><td>none</td></tr>'}</table>"
            f"<h4>History</h4><table border=1 cellspacing=0 "
            f"cellpadding=3>{hist}</table>")
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()


def overdue_count(rows):
    return len(rows)



class _ReplyDialog(QDialog):
    """Paste an institution's reply → proposals → confirm → record.

    The parser proposes; the coordinator picks the state and edits
    conditions before anything is written to the record.
    """
    _STATES = ["— pick —", "accepted", "accepted with conditions",
               "declined", "clarification requested"]

    def __init__(self, app, parent):
        super().__init__(parent)
        self.app, self.props = app, []
        self.setWindowTitle("Parse an institution's reply")
        self.resize(860, 620)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "Paste the reply (or the relevant bit of it) below. The "
            "parser matches it to approved recommendations awaiting "
            "that institution's answer and proposes a response — "
            "check each one before recording."))
        self.text = QTextEdit()
        self.text.setPlaceholderText(
            "e.g. \"Hi — yes, we can take 2450 as suggested, but not "
            "until the new enclosure is finished in March. — ROSTOCK\"")
        self.text.setMinimumHeight(130)
        lay.addWidget(self.text)
        pb = QPushButton("Parse reply")
        pb.clicked.connect(self._parse)
        lay.addWidget(pb)
        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(
            ["Record?", "Institution", "Rec", "State",
             "Conditions / note", "Evidence"])
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        self.apply = bb.addButton("Record selected responses",
                                  QDialogButtonBox.AcceptRole)
        self.apply.clicked.connect(self._record)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _parse(self):
        from ht_prog import replies
        self.props = replies.parse_reply(self.app.prog,
                                         self.text.toPlainText())
        self.table.setRowCount(len(self.props))
        for i, p in enumerate(self.props):
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            cb.setCheckState(Qt.Checked if p["state"]
                             else Qt.Unchecked)
            self.table.setItem(i, 0, cb)
            it = QTableWidgetItem(p["institution"])
            it.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(i, 1, it)
            it = QTableWidgetItem(
                f"{p['rec_id']} ({p['kind']})\n{p['confidence']}")
            it.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(i, 2, it)
            combo = QComboBox()
            combo.addItems(self._STATES)
            if p["state"]:
                combo.setCurrentText(p["state"])
            self.table.setCellWidget(i, 3, combo)
            self.table.setItem(i, 4, QTableWidgetItem(p["conditions"]))
            it = QTableWidgetItem(p["evidence"])
            it.setFlags(Qt.ItemIsEnabled)
            it.setToolTip(p["evidence"])
            self.table.setItem(i, 5, it)
        self.table.resizeColumnsToContents()
        self.note.setText(
            f"{len(self.props)} possible match(es) — nothing is "
            "recorded until you press the button below."
            if self.props else
            "No match — check the institution is named in the reply "
            "and has an approved recommendation awaiting a response.")

    def _record(self):
        from ht_prog import replies
        n, acks = 0, []
        for i, p in enumerate(self.props):
            cb = self.table.item(i, 0)
            if not cb or cb.checkState() != Qt.Checked:
                continue
            state = self.table.cellWidget(i, 3).currentText()
            if state == "— pick —":
                continue
            note = self.table.item(i, 4).text().strip()
            trk.set_response(self.app.prog, p["rec_id"],
                             p["institution"], state,
                             note=note,
                             conditions=note if "conditions" in state
                             else "")
            subj, body = replies.ack_draft(
                self.app.prog, p["institution"], p["rec_id"], state)
            acks.append((p["institution"], subj, body))
            n += 1
        self.app.prog.log("coordinator", "reply:import",
                          "recommendations", "",
                          f"{n} response(s) recorded from a pasted "
                          "reply")
        self.app.mark_dirty()
        if acks:
            dlg = QDialog(self)
            dlg.setWindowTitle("Acknowledgement draft(s)")
            lay = QVBoxLayout(dlg)
            lay.addWidget(QLabel(
                "Optional — paste back to the institution so they "
                "know their reply landed:"))
            te = QTextEdit()
            te.setReadOnly(True)
            te.setPlainText("\n\n---\n\n".join(
                f"To: {inst}\nSubject: {subj}\n\n{body}"
                for inst, subj, body in acks))
            lay.addWidget(te)
            copy = QPushButton("Copy all")
            from PySide6.QtWidgets import QApplication
            copy.clicked.connect(
                lambda: QApplication.clipboard().setText(
                    te.toPlainText()))
            lay.addWidget(copy)
            bb = QDialogButtonBox(QDialogButtonBox.Close)
            bb.rejected.connect(dlg.reject)
            lay.addWidget(bb)
            dlg.resize(560, 400)
            dlg.exec()
        self.app.statusBar().showMessage(
            f"{n} response(s) recorded")
        self.accept()
