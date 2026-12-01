"""Module A — attention dashboard: three labelled queues, counts,
acknowledge/snooze/resolve with history. Acknowledging a blocker never
unblocks a calculation — the engine gate is separate."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QGroupBox, QHBoxLayout, QInputDialog,
                               QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import model as M
from ht_prog import attention as attn


class AttentionTab(QWidget):
    # loop-step key -> (top-level tab, inner tab)
    _NAV = {
        "setup":    ("Setup", ""),
        "refresh":  ("Year", "Annual cycle"),
        "recs":     ("Plan", "Recommendations"),
        "packs":    ("Collections", "Packs & returns"),
        "recon":    ("Collections", "Packs & returns"),
        "outcomes": ("Record", "Outcomes"),
        "review":   ("Year", "Review pack"),
    }

    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.lbl_counts = QLabel("")
        btn_run = QPushButton("Re-evaluate")
        btn_run.clicked.connect(self._run)
        top.addWidget(self.lbl_counts)
        top.addStretch(1)
        top.addWidget(help_btn(
            self, "Today — what this tab is for",
            "Two things: WHERE YOU ARE and WHAT NEEDS YOU.\n\n"
            "'This year's loop' at the top is the annual workflow "
            "as a checklist — each step shows its state (read from "
            "what is actually recorded) and an Open button that "
            "takes you straight to the tab that does it.\n\n"
            "'In plain English' sits under it — the conclusions the "
            "record actually supports right now (what's late, what's "
            "undecided, what's at risk), each traceable to the "
            "tab it names.\n\n"
            "Below that, the coordinator's to-do list — everything "
            "on it is raised automatically by the rules engine, "
            "nothing is typed in by hand.\n\n"
            "Three queues: DATA (returns to review, studbook gaps), "
            "BREEDING (statuses expiring, rotation advisories, "
            "projection alarms), ADMIN (unanswered institution "
            "requests, collections not responding). Colour = "
            "urgency: amber needs attention, red is blocking or "
            "overdue.\n\n"
            "'Acknowledge' means 'I've seen it' — the item stays on "
            "record but drops out of the open count. 'Resolve' marks "
            "it handled; if the underlying problem is still real it "
            "comes back on the next Re-evaluate. 'Snooze' hides it "
            "until a date."))
        top.addWidget(btn_run)
        lay.addLayout(top)

        # "This year's loop" — the annual workflow as a checklist,
        # each step jumping straight to the tab that does it
        self._go = lambda *a: None
        grp = QGroupBox("This year's loop — where you are")
        grp.setStyleSheet("QGroupBox{font-weight:bold}")
        self._loop_lay = QVBoxLayout(grp)
        self._step_chips = []
        from ht_prog import loop as loop_mod
        for i, (key, label) in enumerate(loop_mod.STEPS, 1):
            top, leaf = self._NAV[key]
            row = QHBoxLayout()
            row.addWidget(QLabel(f"<b>{i}.</b>"))
            row.addWidget(QLabel(label))
            chip = QLabel("")
            chip.setMinimumWidth(88)
            row.addWidget(chip)
            self._step_chips.append(chip)
            row.addStretch(1)
            b = QPushButton("Open ›")
            b.setFixedHeight(20)
            b.clicked.connect(
                lambda _c, t=top, l=leaf: self._go(t, l))
            row.addWidget(b)
            self._loop_lay.addLayout(row)
        lay.addWidget(grp)

        # "In plain English" — the conclusions the data supports,
        # assembled so nobody has to read five tables to see them
        cg = QGroupBox("In plain English — what the record says")
        cg.setStyleSheet("QGroupBox{font-weight:bold}")
        self._concl_lay = QVBoxLayout(cg)
        self.lbl_concl = QLabel("")
        self.lbl_concl.setWordWrap(True)
        self.lbl_concl.setTextFormat(Qt.RichText)
        self._concl_lay.addWidget(self.lbl_concl)
        lay.addWidget(cg)

        queues = QHBoxLayout()
        self.lists = {}
        for q in (M.AttnQueue.DATA.value, M.AttnQueue.BREEDING.value,
                  M.AttnQueue.ADMIN.value):
            col = QVBoxLayout()
            col.addWidget(QLabel(f"<b>{q}</b>"))
            lw = QListWidget()
            lw.itemSelectionChanged.connect(self._sel)
            col.addWidget(lw)
            queues.addLayout(col)
            self.lists[q] = lw
        lay.addLayout(queues)

        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        lay.addWidget(self.detail)

        ops = QHBoxLayout()
        self.btn_ack = QPushButton("Acknowledge")
        self.btn_snooze = QPushButton("Snooze to date…")
        self.btn_resolve = QPushButton("Resolve…")
        self.btn_note = QPushButton("Assign owner…")
        for b in (self.btn_ack, self.btn_snooze, self.btn_resolve,
                  self.btn_note):
            ops.addWidget(b)
        ops.addStretch(1)
        lay.addLayout(ops)
        self.btn_ack.clicked.connect(lambda: self._status(
            M.AttnStatus.ACKED.value, reason="acknowledged"))
        self.btn_snooze.clicked.connect(self._snooze)
        self.btn_resolve.clicked.connect(self._resolve)
        self.btn_note.clicked.connect(self._owner)

    # ------------------------------------------------------------------
    def set_go(self, fn):
        """The host hands us its navigator: fn(top_tab, leaf_tab)."""
        self._go = fn

    _CHIP_STYLE = {
        "done": "color:#207a3a;font-weight:bold",
        "in progress": "color:#a06000;font-weight:bold",
        "not started": "color:#888",
    }

    def _update_loop(self):
        from ht_prog import loop as loop_mod
        cur = self.app.current_cycle()
        for chip, step in zip(self._step_chips,
                              loop_mod.annual_loop(
                                  self.app.prog, cur or "")):
            chip.setText(step["status"])
            chip.setStyleSheet(self._CHIP_STYLE[step["status"]])
            chip.setToolTip(step["hint"])

    _SEV_STYLE = {
        "alert": "#a01818",
        "watch": "#a06000",
        "ok":    "#207a3a",
    }

    def _update_conclusions(self):
        from ht_prog import conclude
        rows = conclude.conclusions(
            self.app.prog, self.app.sb, self.app.res)
        self.lbl_concl.setText("<br>".join(
            f"<span style='color:{self._SEV_STYLE[c['severity']]}'>"
            f"●</span> {c['text']}" for c in rows))

    def _run(self):
        app = self.app
        if app.sb is None:
            return
        issues = app.qc_issues() if hasattr(app, "qc_issues") else []
        attn.evaluate(app.prog, app.sb, res=app.res, issues=issues)
        app.mark_dirty()
        self.refresh()

    def refresh(self):
        app = self.app
        if app.sb is None:
            return
        self._update_loop()
        self._update_conclusions()
        if not app.prog.attention:
            self._run()
        today_items = attn.open_items(app.prog)
        counts = {q: 0 for q in self.lists}
        for it in today_items:
            counts[it.queue] = counts.get(it.queue, 0) + 1
        self.lbl_counts.setText(
            " · ".join(f"{q.split(' ')[0]}: {counts.get(q, 0)}"
                       for q in self.lists))
        for q, lw in self.lists.items():
            lw.clear()
            for it in sorted((x for x in today_items if x.queue == q),
                             key=lambda x: x.severity):
                li = QListWidgetItem(f"[{it.severity}] {it.title}")
                li.setData(Qt.UserRole, it.key)
                if it.severity == "critical":
                    li.setForeground(Qt.red)
                lw.addItem(li)

    def _sel(self):
        lw = self.sender()
        it = lw.currentItem()
        if not it:
            return
        key = it.data(Qt.UserRole)
        item = self.app.prog.attention_item(key)
        if item:
            self.detail.setText(
                f"<b>{item.title}</b> — {item.detail}<br>"
                f"<small>rule {item.rule} · owner "
                f"{item.owner or '—'} · due {item.due or '—'} · "
                f"{item.status}</small>")

    def _key(self):
        for lw in self.lists.values():
            it = lw.currentItem()
            if it:
                return it.data(Qt.UserRole)
        return None

    def _status(self, status, reason=""):
        key = self._key()
        if not key:
            return
        try:
            attn.set_status(self.app.prog, key, status,
                            actor="local", reason=reason)
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot update", str(ex))
            return
        self.app.mark_dirty()
        self.refresh()

    def _snooze(self):
        key = self._key()
        if not key:
            return
        date, okd = QInputDialog.getText(
            self, "Snooze", "Snooze until (YYYY-MM-DD):")
        if okd and date.strip():
            try:
                attn.set_status(self.app.prog, key,
                                M.AttnStatus.SNOOZED.value,
                                snooze_until=date.strip())
            except ValueError as ex:
                QMessageBox.warning(self, "Cannot snooze", str(ex))
                return
            self.app.mark_dirty()
            self.refresh()

    def _resolve(self):
        key = self._key()
        if not key:
            return
        reason, okd = QInputDialog.getText(
            self, "Resolve", "Resolution reason (required):")
        if okd and reason.strip():
            self._status(M.AttnStatus.RESOLVED.value,
                         reason=reason.strip())

    def _owner(self):
        key = self._key()
        if not key:
            return
        who, okd = QInputDialog.getText(self, "Assign owner", "Owner:")
        if okd and who.strip():
            it = self.app.prog.attention_item(key)
            it.owner = who.strip()
            it.history.append(f"owner -> {who.strip()}")
            self.app.mark_dirty()
            self.refresh()
