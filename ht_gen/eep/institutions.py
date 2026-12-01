"""Institutions tab — the collection-facing outputs.

Instructions pane: the per-institution masterplan sheet — "your 2026
instructions" — previewed as text and exported for one collection or
the whole programme.

Breeding matrix pane: the main pair-kinship heatmap filtered to just
the animals at the selected collection — males across, females down,
same colours and managed-out exclusions as the full matrix, click a
cell for the pair's reading.

Scorecards pane: response latency, recommendation replies,
reconciliation cleanliness — plus the irreplaceability scan, which
of their animals the population can least afford to lose.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,
                               QDialog, QDialogButtonBox, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton,
                               QScrollArea, QTabWidget, QTableWidget,
                               QTableWidgetItem, QTextEdit,
                               QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import masterplan as mp
from ht_prog import scorecards as sc


class InstitutionsTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self._mm = None
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Institution:"))
        self.cb_inst = QComboBox()
        self.cb_inst.currentTextChanged.connect(self._inst_changed)
        top.addWidget(self.cb_inst)
        for text, fn in (
                ("Preview sheet", self._preview),
                ("Cover email…", self._cover_email),
                ("Masterplan wizard…", self._wizard)):
            b = QPushButton(text); b.clicked.connect(fn)
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Collections — what this tab is for",
            "Each collection's own view of the programme.\n\n"
            "INSTRUCTIONS is the masterplan sheet — the 'your "
            "instructions' brief a holder actually wants: retain "
            "these animals, breed these pairs, send these, expect "
            "these arrivals, do-not-breed list. Built from APPROVED "
            "recommendations only — drafts never leave your desk.\n\n"
            "BREEDING MATRIX is the same kinship heatmap as the "
            "main Breeding Matrix tab, filtered to just this "
            "collection's animals — males across, females down, "
            "green = unrelated/recommended, red = avoid. Click a "
            "cell for the pair's reading; Ctrl+mousewheel zooms. "
            "Animals on the managed list are already excluded.\n\n"
            "PROBLEMS lists what needs attention at this "
            "collection — data issues on their records, genetic "
            "concerns on their animals, replies you are still "
            "waiting for.\n\n"
            "AI BRIEFING builds a report scoped to this "
            "collection — same tool as the AI report tab: run it "
            "on a local model, or copy the anonymized briefing "
            "into any AI and paste the reply back.\n\n"
            "SCORECARDS show response latency and reconciliation "
            "cleanliness per institution — only as good as what "
            "their returns tell us. The irreplaceability scan "
            "lists living animals whose founder genes few or no "
            "others carry — the 'must breed or lose the lineage' "
            "list."))
        top.addStretch(1)
        lay.addLayout(top)

        self.sub = QTabWidget()
        lay.addWidget(self.sub)

        # --- instructions pane --------------------------------------
        ins = QWidget(); iv = QVBoxLayout(ins)
        self.sheet = QTextEdit()
        self.sheet.setReadOnly(True)
        iv.addWidget(self.sheet)
        self.sub.addTab(ins, "Instructions")

        # --- breeding matrix pane -----------------------------------
        mx = QWidget(); mv = QVBoxLayout(mx)
        mrow = QHBoxLayout()
        self.chk_fert = QCheckBox("Breeding-age only")
        self.chk_fert.toggled.connect(self._fill_matrix)
        mrow.addWidget(self.chk_fert)
        self.chk_inel = QCheckBox("Include ineligible (grey)")
        self.chk_inel.setToolTip(
            "Adds sterile/contracepted animals as greyed rows and "
            "columns — information only, never a recommendation.")
        self.chk_inel.toggled.connect(self._fill_matrix)
        mrow.addWidget(self.chk_inel)
        b = QPushButton("−"); b.setFixedWidth(26)
        b.clicked.connect(lambda: self._mx_zoom(1 / 1.25))
        mrow.addWidget(b)
        b = QPushButton("+"); b.setFixedWidth(26)
        b.clicked.connect(lambda: self._mx_zoom(1.25))
        mrow.addWidget(b)
        mrow.addStretch(1)
        mv.addLayout(mrow)
        self.mx_scroll = QScrollArea()
        mv.addWidget(self.mx_scroll, 1)
        self.mx_detail = QLabel("")
        self.mx_detail.setWordWrap(True)
        mv.addWidget(self.mx_detail)
        self.sub.addTab(mx, "Breeding matrix")

        # --- problems pane --------------------------------------------
        pp = QWidget(); pv = QVBoxLayout(pp)
        prow = QHBoxLayout()
        prow.addWidget(QLabel(
            "Outstanding problems for the selected collection — "
            "data-quality issues on their records, genetic concerns "
            "on their animals, and programme items waiting on them."))
        prow.addStretch(1)
        prow.addWidget(help_btn(
            self, "Problems — what this pane shows",
            "Everything standing between this collection and a clean "
            "year, in one place.\n\n"
            "DATA — record problems the checker found on their "
            "animals (bad dates, impossible parents, missing "
            "fields). These are theirs to fix in the next "
            "return.\n\n"
            "GENETICS — their living animals with high inbreeding "
            "(F ≥ 0.125) or on the anomaly-flag list. Needs a "
            "genetics analysis run first.\n\n"
            "PROGRAMME — approved recommendations they haven't "
            "answered and data returns sent but not yet submitted. "
            "These are what you chase them about.\n\n"
            "Severity colours: red = error/high, amber = warning, "
            "grey = info."))
        pv.addLayout(prow)
        self.prob_tbl = QTableWidget(0, 4)
        self.prob_tbl.setHorizontalHeaderLabels(
            ["Area", "Severity", "Item", "Detail"])
        self.prob_tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.prob_tbl.setWordWrap(True)
        pv.addWidget(self.prob_tbl)
        self.prob_empty = QLabel("")
        self.prob_empty.setStyleSheet("color:#666;")
        pv.addWidget(self.prob_empty)
        self.sub.addTab(pp, "Problems")

        # --- AI briefing pane ------------------------------------------
        from ht_ai.report_tab import ReportTab
        self.ai_tab = ReportTab(
            self._coll_briefing, "PedigreeGen-AI",
            entity_provider=lambda: self.app.sb)
        self.sub.addTab(self.ai_tab, "AI briefing")

        # --- scorecards pane ----------------------------------------
        scp = QWidget(); sv = QVBoxLayout(scp)
        mid = QHBoxLayout()
        mid.addWidget(QLabel("Collection scorecards"))
        mid.addStretch(1)
        b = QPushButton("Draft chase emails…")
        b.clicked.connect(self._chase)
        mid.addWidget(b)
        b = QPushButton("Irreplaceable animals…")
        b.clicked.connect(self._irreplaceable)
        mid.addWidget(b)
        sv.addLayout(mid)
        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels(
            ["Institution", "Packs sent/submitted/issued",
             "Avg days to reply", "Unanswered in a row",
             "Recs awaiting", "Recon acc/rej/pend", "Notes"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        sv.addWidget(self.tbl)
        note = QLabel(
            "Masterplans contain only APPROVED recommendations — "
            "drafts never leave your desk. Scorecards measure "
            "responsiveness, not animal care; an institution with no "
            "history shows blanks, not a score.")
        note.setWordWrap(True); note.setStyleSheet("color:#666;")
        sv.addWidget(note)
        self.sub.addTab(scp, "Scorecards")

    # ------------------------------------------------------------------
    def refresh(self):
        app = self.app
        self.cb_inst.blockSignals(True)
        cur = self.cb_inst.currentText()
        self.cb_inst.clear()
        if app.sb:
            insts = sorted({a.location for a in app.sb.animals
                            if a.location})
            self.cb_inst.addItems(insts)
            if cur in insts:
                self.cb_inst.setCurrentText(cur)
        self.cb_inst.blockSignals(False)

        cards = sc.all_scorecards(app.prog, app.sb) if app.sb else []
        self.tbl.setRowCount(len(cards))
        for r, c in enumerate(cards):
            if c["packs_issued"] == 0:
                sent = "no returns yet"
            else:
                sent = (f"{c['packs_sent']}/{c['packs_submitted']}"
                        f"/{c['packs_issued']}")
            notes = []
            if c["checksum_failures"]:
                notes.append(f"{c['checksum_failures']} checksum "
                             "failure(s)")
            if c["answers_unreviewed"]:
                notes.append(f"{c['answers_unreviewed']} unreviewed "
                             "answer(s)")
            if c["packs_overdue"]:
                notes.append(f"{c['packs_overdue']} overdue")
            vals = [c["institution"], sent,
                    ("—" if c["avg_response_days"] is None
                     else f"{c['avg_response_days']:.0f}"
                          f" (n={c['response_denominator']})"),
                    str(c["consecutive_unanswered"]),
                    f"{c['recs_awaiting']}/{c['recs_addressed']}",
                    f"{c['recon']['accepted']}/"
                    f"{c['recon']['rejected']}/{c['recon']['pending']}",
                    "; ".join(notes)]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c["consecutive_unanswered"] >= 3:
                    it.setForeground(Qt.red)
                self.tbl.setItem(r, col, it)
        self.tbl.resizeColumnsToContents()
        self._preview()
        self._fill_matrix()
        self._fill_problems()

    # ------------------------------------------------------------------
    def _inst_changed(self, _txt=""):
        self._preview()
        self._fill_matrix()
        self._fill_problems()

    def _sheet(self):
        app = self.app
        inst = self.cb_inst.currentText()
        if not app.sb or not inst:
            return None
        return mp.build_sheet(app.prog, app.sb, app.res, inst,
                              cycle_id=app.current_cycle() or "")

    def _preview(self):
        sheet = self._sheet()
        self.sheet.setPlainText(
            mp.render_text(sheet) if sheet else
            "Select an institution to preview its masterplan.")

    def _cover_email(self):
        """Draft the email that goes with this collection's
        instruction sheet — holder edits it, copies it, sends it
        from their own mail client."""
        inst = self.cb_inst.currentText()
        if not self.app.sb or not inst:
            return
        from ht_prog import suggest as _sug
        to, subject, body = _sug.instruction_email(
            self.app.prog, self.app.sb, inst,
            cycle_id=self.app.current_cycle() or "",
            res=self.app.res)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Cover email — {inst}")
        dlg.resize(620, 480)
        v = QVBoxLayout(dlg)
        row = QHBoxLayout()
        row.addWidget(QLabel("To:"))
        ed_to = QLineEdit(to or "(no contact recorded — "
                            "add in Setup → Institutions)")
        row.addWidget(ed_to, 1)
        v.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Subject:"))
        ed_sub = QLineEdit(subject)
        row.addWidget(ed_sub, 1)
        v.addLayout(row)
        ed = QTextEdit(); ed.setPlainText(body)
        v.addWidget(ed, 1)
        btns = QDialogButtonBox(QDialogButtonBox.Close)
        btn_copy = QPushButton("Copy email")
        btn_copy.clicked.connect(lambda: (
            QApplication.clipboard().setText(
                f"To: {ed_to.text()}\nSubject: {ed_sub.text()}"
                f"\n\n{ed.toPlainText()}")))
        btns.addButton(btn_copy, QDialogButtonBox.ActionRole)
        btns.rejected.connect(dlg.reject)
        v.addWidget(btns)
        dlg.exec()
        self.app.prog.log("local", "email:cover", "institution",
                          inst, "cover email drafted")

    def _wizard(self):
        from .wizards import MasterplanWizard
        if not self.app.sb:
            return
        MasterplanWizard(
            self.app, inst=self.cb_inst.currentText(), parent=self
        ).exec()
        self.refresh()

    def _irreplaceable(self):
        from .wizards import ScanWizard
        ScanWizard(self.app, self).exec()

    def _chase(self):
        from .wizards import ChaseWizard
        ChaseWizard(self.app, self).exec()

    # --- mini breeding matrix -----------------------------------------
    def _fill_matrix(self):
        app = self.app
        old = self.mx_scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self._mm = None
        inst = self.cb_inst.currentText()
        if not app.sb or not inst:
            self.mx_scroll.setWidget(
                QLabel("  Load a studbook to see the matrix."))
            self.mx_detail.setText("")
            return
        if not app.res:
            self.mx_scroll.setWidget(QLabel(
                "  Run the genetics analysis first — the matrix "
                "needs kinships."))
            self.mx_detail.setText("")
            return
        from ht_gen.matematrix import MateMatrix
        from ht_prog import suggest as _sug
        self._mm = MateMatrix(
            app.res,
            fertile_only=self.chk_fert.isChecked(),
            include_ineligible=self.chk_inel.isChecked(),
            location=inst,
            exclude=app._managed_excl("breed"),
            highlight=_sug.pair_cells(app.prog, app.sb, app.res,
                                      inst))
        self._mm.pair_picked.connect(self._mx_picked)
        self.mx_scroll.setWidget(self._mm)
        self.mx_detail.setText(
            f"{inst}: {len(self._mm.males)} male(s) × "
            f"{len(self._mm.females)} female(s). Click a cell for "
            "the pair's reading — managed-out birds (paired, hold, "
            "do-not-breed…) are already excluded. A navy dot marks "
            "pairs the draft engine suggests (review, not decided). "
            "Ctrl+wheel to zoom.")

    def _mx_zoom(self, step):
        if self._mm:
            self._mm.set_zoom(self._mm.zoom * step)

    def _mx_picked(self, m, f):
        res = self.app.res
        if not res:
            return
        from ht_gen.planning import pair_reading
        k = float(res.K[m, f])
        sm, dm = res.animals[m], res.animals[f]
        notes = self.app._managed_notes()
        mg = " · ".join(f"{a.id}: {notes[a.id]}"
                        for a in (sm, dm) if a.id in notes)
        self.mx_detail.setText(
            f"<b>{sm.id} × {dm.id}</b> — pair kinship {k:.4f} "
            f"(expected offspring F) · offspring MK ≈ "
            f"{0.5 * (float(res.MK[m]) + float(res.MK[f])):.4f} · "
            f"{pair_reading(k)}"
            f" · parents F: {res.F[m]:.3f} / {res.F[f]:.3f}"
            + (f"<br><i>managed:</i> {mg}" if mg else ""))

    # --- problems pane -------------------------------------------------
    _SEV_RANK = {"error": 0, "high": 1, "warning": 2,
                 "medium": 3, "info": 4, "low": 5}
    _SEV_COLOR = {0: Qt.red, 1: Qt.red, 2: Qt.darkYellow}

    def _fill_problems(self):
        app = self.app
        inst = self.cb_inst.currentText()
        rows = []          # (rank, area, severity, item, detail)
        if not app.sb or not inst:
            self.prob_tbl.setRowCount(0)
            self.prob_empty.setText("")
            return
        up = inst.upper()

        from ht_qc.checks import run_checks
        for i in run_checks(app.sb):
            a = app.sb.by_id.get(i.animal_id)
            if a and (a.location or "").upper() == up:
                rows.append(("data", i.level.value, i.animal_id,
                             f"{i.rule}: {i.message}"))

        res = app.res
        if res:
            from ht_gen import genetics as gg
            loc_of = {a.id: a.location for a in res.animals}
            for i, a in enumerate(res.animals):
                if (a.location or "").upper() == up \
                        and res.F[i] >= 0.125:
                    rows.append(("genetics", "warning", a.id,
                                 f"inbreeding F = {res.F[i]:.3f} "
                                 "(≥0.125)"))
            here = {a.id for a in res.animals
                    if (a.location or "").upper() == up}
            for sev, ids, msg in gg.anomaly_flags(res):
                hits = [x for x in ids if x in here]
                if hits:
                    rows.append(("genetics", sev,
                                 ", ".join(hits), msg))
        else:
            rows.append(("genetics", "info", "—",
                         "run the genetics analysis to check this "
                         "collection's animals"))

        from ht_prog import tracker as trk
        for r, resp in trk.outstanding_responses(app.prog):
            if resp.institution.upper() == up:
                rows.append(("programme", "high", r.id,
                             f"approved {r.kind} recommendation — "
                             "awaiting their reply"))
        for rq_ in app.prog.update_requests:
            if rq_.institution.upper() == up and rq_.sent_at \
                    and rq_.state == "sent":
                rows.append(("programme", "warning", rq_.id,
                             f"data return for {rq_.period} sent "
                             f"{(rq_.sent_at or '')[:10]}, not yet "
                             "submitted"))

        rows.sort(key=lambda t: (self._SEV_RANK.get(
            t[1].lower(), 9), t[0], t[2]))
        self.prob_tbl.setRowCount(len(rows))
        for r, (area, sev, item, detail) in enumerate(rows):
            for c, v in enumerate((area, sev, item, detail)):
                it = QTableWidgetItem(v)
                col = self._SEV_COLOR.get(
                    self._SEV_RANK.get(sev.lower(), 9))
                if col is not None and c <= 1:
                    it.setForeground(col)
                self.prob_tbl.setItem(r, c, it)
        self.prob_tbl.resizeColumnsToContents()
        self.prob_empty.setText(
            "" if rows else f"No outstanding problems at {inst} — "
            "clean slate.")

    # --- AI briefing ----------------------------------------------------
    def _coll_briefing(self, full_pedigree=False):
        app = self.app
        inst = self.cb_inst.currentText()
        if not app.sb or not inst:
            return None
        from ht_ai.briefing import collection_briefing
        from ht_qc.checks import run_checks
        return collection_briefing(
            app.prog, app.sb, app.res, inst,
            cycle_id=app.current_cycle() or "",
            issues=run_checks(app.sb),
            full_pedigree=full_pedigree)
