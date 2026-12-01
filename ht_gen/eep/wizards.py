"""Guided wizards — the coordinator workflows walked through step by
step instead of a chain of popup dialogs.

Each wizard is a thin shell over the same ht_prog domain calls the
tabs use; nothing here computes or persists anything the direct
buttons didn't already do. Shared shape:

  1. WHAT/WHO   — pick the scope (with plain-English explanation)
  2. PREVIEW    — see exactly what will be produced before it exists
  3. DO IT      — choose destination, finish, get a summary
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox,
                               QPushButton, QRadioButton, QSpinBox,
                               QTableWidget, QTableWidgetItem,
                               QTextEdit, QVBoxLayout, QWidget,
                               QWizard, QWizardPage)

from ht_prog import masterplan as mp
from ht_prog import meeting as mt
from ht_prog import model as M
from ht_prog import refresh as rf
from ht_prog import requests as rq


# ---------------------------------------------------------------------------
# plumbing
# ---------------------------------------------------------------------------
class _Wiz(QWizard):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWizardStyle(QWizard.ModernStyle)
        self.resize(880, 620)

    def _err(self, ex):
        QMessageBox.critical(self, self.windowTitle(), str(ex))


class _Page(QWizardPage):
    """A wizard page whose virtuals come from callables — Qt
    dispatches virtuals on the class, so assigning
    ``page.initializePage = fn`` per instance would never run."""

    def __init__(self, title, sub="", on_enter=None, complete=None):
        super().__init__()
        self.setTitle(title)
        if sub:
            self.setSubTitle(sub)
        self._on_enter = on_enter
        self._complete = complete

    def initializePage(self):
        if self._on_enter:
            self._on_enter()

    def isComplete(self):
        if self._complete is not None:
            return self._complete()
        return super().isComplete()


def _lbl(text):
    w = QLabel(text)
    w.setWordWrap(True)
    return w


def _institutions(app):
    if not app.sb:
        return []
    return sorted({a.location for a in app.sb.animals
                   if a.location and not a.dead})


def _scope_widget(page, institutions, preset="single"):
    """Radio one/all + institution combo; returns (rb_one, rb_all,
    cb, changed-signal hook)."""
    rb_one = QRadioButton("One institution:")
    cb_inst = QComboBox()
    cb_inst.addItems(institutions)
    row = QHBoxLayout()
    row.addWidget(rb_one); row.addWidget(cb_inst)
    page.layout().addLayout(row)
    rb_all = QRadioButton(
        "Every institution holding living animals")
    page.layout().addWidget(rb_all)
    (rb_all if preset == "all" else rb_one).setChecked(True)
    for sig in (cb_inst.currentTextChanged, rb_all.toggled):
        sig.connect(page.completeChanged)
    return rb_one, rb_all, cb_inst


# ---------------------------------------------------------------------------
# 1. Request packs — who, what it asks, where the file goes
# ---------------------------------------------------------------------------
class PackWizard(_Wiz):
    """Issue institution request pack(s): scope -> contents -> save."""

    def __init__(self, app, scope="single", parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Issue request packs")
        self._preview = {}

        pg = _Page("Who gets a pack, and for which period?",
                   "Each collection receives one versioned file: its "
                   "holdings to confirm, recommendations awaiting a "
                   "reply, breeding questions and data gaps.",
                   complete=self._scope_ok)
        lay = QVBoxLayout(pg)
        self.rb_one, self.rb_all, self.cb_inst = _scope_widget(
            pg, _institutions(app), preset=scope)
        lay.addWidget(_lbl("Reporting period — printed on the pack "
                           "and used to skip breeding questions you "
                           "already have outcomes for:"))
        self.ed_period = QLineEdit()
        self.ed_period.setPlaceholderText("e.g. 2026 Q3")
        self.ed_period.textChanged.connect(pg.completeChanged)
        lay.addWidget(self.ed_period)
        lay.addStretch(1)
        self.addPage(pg)

        contents = _Page("What the pack will ask",
                         "Preview — nothing is created yet.",
                         on_enter=self._fill_contents)
        lay = QVBoxLayout(contents)
        self.txt_contents = QTextEdit()
        self.txt_contents.setReadOnly(True)
        lay.addWidget(self.txt_contents)
        self.addPage(contents)

        save = _Page("Save the pack file(s)",
                     "The JSON file is what the collection returns; "
                     "optional copies are for email or print.",
                     complete=lambda: bool(
                         self.ed_dest.text().strip()))
        lay = QVBoxLayout(save)
        row = QHBoxLayout()
        self.ed_dest = QLineEdit()
        self.ed_dest.textChanged.connect(save.completeChanged)
        btn_browse = QPushButton("Browse…")
        btn_browse.clicked.connect(self._browse_dest)
        row.addWidget(self.ed_dest); row.addWidget(btn_browse)
        lay.addLayout(row)
        self.ck_txt = QCheckBox(
            "Also write a readable .txt form next to each pack")
        self.ck_txt.setChecked(True)
        self.ck_sent = QCheckBox("Mark as sent today")
        lay.addWidget(self.ck_txt); lay.addWidget(self.ck_sent)
        lay.addWidget(_lbl(
            "Sending is your action — the programme only records it. "
            "A generated file proves nothing about delivery, so mark "
            "sent only once it has actually gone out."))
        lay.addStretch(1)
        self.addPage(save)

    def _scope_ok(self):
        return bool(self.ed_period.text().strip()) and (
            self.rb_all.isChecked()
            or bool(self.cb_inst.currentText()))

    def _targets(self):
        return (_institutions(self.app) if self.rb_all.isChecked()
                else [self.cb_inst.currentText()])

    def _fill_contents(self):
        app = self.app
        if app.sb is None:
            self.txt_contents.setPlainText("No studbook loaded.")
            return
        if app.res is None:
            app.res = app._compute()
        period = self.ed_period.text().strip()
        lines = []
        for inst in self._targets():
            qs = rq.build_questions(app.prog, app.sb, inst,
                                    res=app.res, period=period)
            self._preview[inst] = qs
            held = sum(1 for a in app.sb.animals
                       if a.location == inst and not a.dead)
            per = {}
            for q in qs:
                per[q["section"]] = per.get(q["section"], 0) + 1
            lines.append(f"{inst}: {held} holding(s) + {len(qs)} "
                         "question(s)"
                         + (" — " + ", ".join(
                             f"{k} {v}" for k, v in per.items())
                            if per else ""))
        self.txt_contents.setPlainText("\n".join(lines))

    def _browse_dest(self):
        if self.rb_all.isChecked():
            d = QFileDialog.getExistingDirectory(
                self, "Folder for every institution pack")
            if d:
                self.ed_dest.setText(d)
        else:
            p, _ = QFileDialog.getSaveFileName(
                self, "Save request package",
                f"request_{self.cb_inst.currentText()}_"
                f"{self.ed_period.text().strip() or 'period'}.json",
                "Request package (*.json)")
            if p:
                self.ed_dest.setText(p)

    def accept(self):
        app = self.app
        period = self.ed_period.text().strip()
        dest = self.ed_dest.text().strip()
        try:
            written = []
            for inst in self._targets():
                req, pkg = rq.issue_pack(
                    app.prog, app.sb, inst, period,
                    cycle_id=app.current_cycle() or "", res=app.res)
                path = (os.path.join(
                            dest,
                            f"request_{inst}_{period or 'period'}.json")
                        if self.rb_all.isChecked() else dest)
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(pkg, fh, indent=1)
                req.package_path = path
                if self.ck_txt.isChecked():
                    with open(os.path.splitext(path)[0] + ".txt",
                              "w", encoding="utf-8") as fh:
                        fh.write(rq.render_form(pkg))
                if self.ck_sent.isChecked():
                    rq.mark_sent(app.prog, req.id)
                written.append(path)
            app.mark_dirty()
        except (OSError, ValueError) as ex:
            self._err(ex)
            return
        QMessageBox.information(
            self, "Packs issued",
            f"{len(written)} pack(s) written.\n\nWhen a collection "
            "returns its file, import it on the Updates tab — every "
            "proposed change is reviewed field-by-field first.")
        super().accept()


# ---------------------------------------------------------------------------
# 2. Masterplan sheets — scope -> preview -> export
# ---------------------------------------------------------------------------
class MasterplanWizard(_Wiz):
    def __init__(self, app, inst="", parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Masterplan sheets")

        pg = _Page("Which collection(s)?",
                   "Each sheet tells one institution what the approved "
                   "plan asks of it: what to hold, which pairs to "
                   "breed, who to send and expect, and who must not "
                   "breed. Draft recommendations never appear.",
                   complete=lambda: self.rb_all.isChecked()
                   or bool(self.cb_inst.currentText()))
        lay = QVBoxLayout(pg)
        self.rb_one, self.rb_all, self.cb_inst = _scope_widget(
            pg, _institutions(app))
        insts = _institutions(app)
        if inst in insts:
            self.cb_inst.setCurrentText(inst)
        lay.addStretch(1)
        self.addPage(pg)

        prev = _Page("Preview", "This is what the collection will see.",
                     on_enter=self._fill_preview)
        lay = QVBoxLayout(prev)
        self.txt_prev = QTextEdit()
        self.txt_prev.setReadOnly(True)
        lay.addWidget(self.txt_prev)
        self.addPage(prev)

        out = _Page("Export",
                    "Written one file per institution, per format.",
                    complete=lambda: bool(self.ed_dir.text().strip())
                    and (self.ck_txt.isChecked()
                         or self.ck_html.isChecked()
                         or self.ck_docx.isChecked()
                         or self.ck_pdf.isChecked()))
        lay = QVBoxLayout(out)
        self.ck_txt = QCheckBox("Plain text (.txt)")
        self.ck_txt.setChecked(True)
        self.ck_html = QCheckBox("Printable HTML (.html)")
        self.ck_docx = QCheckBox("Word (.docx)")
        self.ck_pdf = QCheckBox("PDF (.pdf)")
        for ck in (self.ck_txt, self.ck_html, self.ck_docx,
                   self.ck_pdf):
            ck.toggled.connect(out.completeChanged)
            lay.addWidget(ck)
        row = QHBoxLayout()
        self.ed_dir = QLineEdit()
        self.ed_dir.textChanged.connect(out.completeChanged)
        b = QPushButton("Folder…")
        b.clicked.connect(self._browse_dir)
        row.addWidget(self.ed_dir); row.addWidget(b)
        lay.addLayout(row)
        lay.addStretch(1)
        self.addPage(out)

    def _targets(self):
        return (_institutions(self.app) if self.rb_all.isChecked()
                else [self.cb_inst.currentText()])

    def _fill_preview(self):
        app = self.app
        if self.rb_all.isChecked():
            lines = [f"One sheet per institution "
                     f"({len(self._targets())} in total):", ""]
            lines += [f"  {i} — masterplan_{i}.txt/.html"
                      for i in self._targets()]
            self.txt_prev.setPlainText("\n".join(lines))
            return
        sheet = mp.build_sheet(app.prog, app.sb, app.res,
                               self.cb_inst.currentText(),
                               cycle_id=app.current_cycle() or "")
        self.txt_prev.setPlainText(mp.render_text(sheet))

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(
            self, "Folder for the masterplan sheets")
        if d:
            self.ed_dir.setText(d)

    def accept(self):
        import os
        app = self.app
        out_dir = self.ed_dir.text().strip()
        fmts = [f for f, ck in (("txt", self.ck_txt),
                                ("html", self.ck_html))
                if ck.isChecked()]
        try:
            paths = []
            for fmt in fmts:
                paths += mp.export_all(
                    app.prog, app.sb, app.res, out_dir, fmt=fmt,
                    cycle_id=app.current_cycle() or "",
                    only=self._targets())
            if self.ck_docx.isChecked() or self.ck_pdf.isChecked():
                from ht_gen import docexport
                for inst in self._targets():
                    sheet = mp.build_sheet(
                        app.prog, app.sb, app.res, inst,
                        cycle_id=app.current_cycle() or "")
                    text = mp.render_text(sheet)
                    safe = "".join(
                        c if c.isalnum() or c in "-_" else "_"
                        for c in inst)
                    base = os.path.join(
                        out_dir, f"masterplan_{safe}")
                    if self.ck_docx.isChecked():
                        docexport.export_docx(text, base + ".docx")
                        paths.append(base + ".docx")
                    if self.ck_pdf.isChecked():
                        docexport.export_pdf(text, base + ".pdf")
                        paths.append(base + ".pdf")
                app.prog.log("local", "masterplan:export",
                             "institutions", out_dir,
                             f"docx/pdf for {len(self._targets())} "
                             f"sheet(s)")
        except (OSError, ValueError) as ex:
            self._err(ex)
            return
        app.mark_dirty()
        QMessageBox.information(
            self, "Exported",
            f"{len(paths)} file(s) written to\n{out_dir}")
        super().accept()


# ---------------------------------------------------------------------------
# 3. Annual refresh — pick file -> what changed -> review rows -> apply
# ---------------------------------------------------------------------------
class RefreshWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Annual data refresh")
        self.new_sb = None
        self.rows = []

        self._pick_page = _Page(
            "Load the new studbook export",
            "The annual ritual: compare the fresh export against the "
            "working copy. Nothing changes until you have reviewed "
            "every difference; animals missing from the new file are "
            "never deleted.",
            complete=lambda: self.new_sb is not None)
        lay = QVBoxLayout(self._pick_page)
        lay.addWidget(_lbl(
            "Choose the new ZIMS export (.zims/.zip/.csv). The diff "
            "compares every field of every animal."))
        row = QHBoxLayout()
        self.ed_file = QLineEdit()
        self.ed_file.setReadOnly(True)
        b = QPushButton("Browse…")
        b.clicked.connect(self._pick)
        row.addWidget(self.ed_file); row.addWidget(b)
        lay.addLayout(row)
        lay.addStretch(1)
        self.addPage(self._pick_page)

        summ = _Page("What changed", on_enter=self._fill_summary)
        lay = QVBoxLayout(summ)
        self.lbl_summ = _lbl("")
        lay.addWidget(self.lbl_summ)
        lay.addWidget(_lbl(
            "• new records are only inserted if you accept them\n"
            "• changed fields apply only when you accept — the "
            "working value is otherwise kept\n"
            "• 'missing' means present in the working copy but absent "
            "from the new export — acknowledge keeps the record, it "
            "is never deleted"))
        lay.addStretch(1)
        self.addPage(summ)

        self.review = _ReviewPage()
        self.addPage(self.review)

    def _pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "New studbook export", "",
            "Studbook exports (*.zims *.zip *.csv *.txt);;All (*.*)")
        if not path:
            return
        try:
            from ht_qc.parsers import (detect_format, load_zip,
                                        load_studbook)
            if path.lower().endswith(".zip"):
                sb, _notes = load_zip(path)
            else:
                fmt = detect_format(path)
                if fmt in ("moves", "census"):
                    QMessageBox.information(
                        self, "Auxiliary file",
                        "That looks like a moves/census export — "
                        "merge those from the File menu instead.")
                    return
                sb = load_studbook(path)
        except Exception as ex:
            self._err(ex)
            return
        self.new_sb = sb
        self.ed_file.setText(path)
        self._pick_page.completeChanged.emit()

    def _fill_summary(self):
        self.rows = rf.classify(self.app.sb, self.new_sb)
        sm = rf.summary(self.rows)
        self.lbl_summ.setText(
            f"{sm['added']} new record(s) · {sm['changed']} changed "
            f"field(s) ({sm['fills']} filling blanks, "
            f"{sm['conflicts']} conflicting) · {sm['missing']} "
            "record(s) missing from the new export")
        self.review.set_rows(self.rows)

    def accept(self):
        app = self.app
        if not self.rows:
            super().accept()
            return
        try:
            out = rf.apply_refresh(
                app.prog, app.sb, self.new_sb, self.rows,
                self.review.decisions,
                cycle_id=app.current_cycle() or "")
        except ValueError as ex:
            self._err(ex)
            return
        app.res = app._compute()
        app.prog.sync_institutions(app.sb)
        app.mark_dirty()
        app.fill_all()
        msg = (f"{out['applied_fields']} field change(s) applied, "
               f"{len(out['added_ids'])} new record(s) added, "
               f"{len(out['acknowledged_missing'])} missing record(s) "
               f"acknowledged (kept), {out['rejected']} rejected. "
               f"Snapshot {out['snapshot_id']} records the "
               "pre-refresh state.")
        if out["acknowledged_missing"]:
            msg += ("\n\nMissing-from-export animals stay in the "
                    "working copy — reconcile them via death records "
                    "or the next institution return.")
        QMessageBox.information(self, "Refresh applied", msg)
        super().accept()


class _ReviewPage(_Page):
    """Every diff row reviewed: select rows → accept/reject; Finish
    stays disabled while any row is undecided."""

    def __init__(self):
        super().__init__("Review every change",
                         "Select rows, then accept or reject. "
                         "Suggested defaults are already filled in.")
        self.rows = []
        self.decisions = {}
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        for text, fn in (
                ("Accept selected", lambda: self._set("accept")),
                ("Reject selected", lambda: self._set("reject")),
                ("Undecide selected", lambda: self._set("undecided")),
                ("Accept all clean changes", self._accept_clean)):
            b = QPushButton(text); b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)
        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels(
            ["Decision", "Animal", "Change", "Field",
             "Working copy", "New export", "Note"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.tbl)

    def set_rows(self, rows):
        self.rows = rows
        self.decisions = {r["key"]: (r["default"]
                                     if r["default"] != "review"
                                     else "undecided")
                          for r in rows}
        self._reload()
        self.completeChanged.emit()

    def _reload(self):
        dec_txt = {"accept": "ACCEPT", "reject": "reject",
                   "undecided": "— decide —"}
        dec_col = {"accept": Qt.darkGreen, "reject": Qt.gray,
                   "undecided": Qt.darkYellow}
        self.tbl.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            d = self.decisions.get(row["key"], "undecided")
            vals = [dec_txt[d], row["id"], row["status"],
                    row["field"], row["old"], row["new"],
                    row["detail"]]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setData(Qt.UserRole, row["key"])
                if c == 0:
                    it.setForeground(dec_col[d])
                elif row["cls"] == "missing":
                    it.setForeground(Qt.darkRed)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()

    def _set(self, decision):
        for ix in self.tbl.selectionModel().selectedRows():
            key = self.tbl.item(ix.row(), 0).data(Qt.UserRole)
            self.decisions[key] = decision
        self._reload()
        self.completeChanged.emit()

    def _accept_clean(self):
        for r in self.rows:
            if r["default"] == "accept":
                self.decisions[r["key"]] = "accept"
        self._reload()
        self.completeChanged.emit()

    def isComplete(self):
        return not any(v == "undecided"
                       for v in self.decisions.values())


# ---------------------------------------------------------------------------
# 4. Meeting agenda — preview -> export
# ---------------------------------------------------------------------------
class MeetingWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Species-committee meeting pack")

        who = _Page("Attendance",
                    "Who's in the room — this lands at the top of "
                    "the agenda. Committee members come from the "
                    "actors list in Programme setup; untick anyone "
                    "not expected, and type extra names under "
                    "'Others present'.")
        lay = QVBoxLayout(who)
        form = QFormLayout()
        self.cb_chair = QComboBox()
        self.cb_chair.setEditable(True)
        form.addRow("Chair:", self.cb_chair)
        lay.addLayout(form)
        lay.addWidget(QLabel("Committee members:"))
        self.lst_members = QListWidget()
        self.lst_members.setMaximumHeight(160)
        lay.addWidget(self.lst_members)
        row = QHBoxLayout()
        row.addWidget(QLabel("Others present:"))
        self.ed_others = QLineEdit()
        self.ed_others.setPlaceholderText(
            "comma-separated — guests, staff, minute-taker…")
        row.addWidget(self.ed_others)
        lay.addLayout(row)
        lay.addWidget(_lbl(
            "The committee list is maintained in Programme setup "
            "(actors & roles). Add people there so they appear here "
            "every time."))
        lay.addStretch(1)
        self.addPage(who)
        self._fill_attendance()

        prev = _Page("Agenda",
                     "Built from open attention items, undecided "
                     "recommendations, overdue returns and coming "
                     "deadlines — with a decision-capture section.",
                     on_enter=self._fill)
        lay = QVBoxLayout(prev)
        self.txt = QTextEdit()
        self.txt.setReadOnly(True)
        lay.addWidget(self.txt)
        self.addPage(prev)

        out = _Page("Export (optional)",
                    "Save the agenda as Markdown to circulate before "
                    "the meeting — or just finish to keep the preview.")
        lay = QVBoxLayout(out)
        row = QHBoxLayout()
        self.ed_path = QLineEdit()
        b = QPushButton("Save as…")
        b.clicked.connect(self._browse)
        row.addWidget(self.ed_path); row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(_lbl(
            "Blank = no file written. The decision-capture section "
            "at the end is meant to be filled in during the meeting "
            "and keyed back into the tracker afterwards."))
        lay.addStretch(1)
        self.addPage(out)

    def _fill_attendance(self):
        p = self.app.prog.programme
        names = list(p.actors)
        self.cb_chair.addItems(names)
        if p.coordinator:
            self.cb_chair.setCurrentText(p.coordinator)
        for name in names:
            it = QListWidgetItem(
                f"{name} — {p.actors[name]}")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            it.setData(Qt.UserRole, name)
            self.lst_members.addItem(it)

    def _attendance(self):
        """(chair, attendees, others) from the attendance page."""
        attendees = [self.lst_members.item(i).data(Qt.UserRole)
                     for i in range(self.lst_members.count())
                     if self.lst_members.item(i).checkState()
                     == Qt.Checked]
        others = [x.strip()
                  for x in self.ed_others.text().split(",")
                  if x.strip()]
        return self.cb_chair.currentText().strip(), attendees, others

    def _fill(self):
        chair, attendees, others = self._attendance()
        self.txt.setPlainText(
            mt.build_agenda(self.app.prog, self.app.sb, self.app.res,
                            cycle_id=self.app.current_cycle() or "",
                            chair=chair, attendees=attendees,
                            others=others))

    def _browse(self):
        p, _ = QFileDialog.getSaveFileName(
            self, "Export agenda", "committee_agenda.md",
            "Markdown (*.md);;Text (*.txt)")
        if p:
            self.ed_path.setText(p)

    def accept(self):
        path = self.ed_path.text().strip()
        if path:
            try:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(self.txt.toPlainText())
            except OSError as ex:
                self._err(ex)
                return
            self.app.prog.log("local", "meeting:agenda",
                              "ReportPack", path)
            self.app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 5. Irreplaceability scan — what it means -> results
# ---------------------------------------------------------------------------
class ScanWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Irreplaceable animals")

        intro = _Page("What this scan does",
                      "Single-point-of-failure check on the gene pool.")
        lay = QVBoxLayout(intro)
        lay.addWidget(_lbl(
            "For every living animal the scan asks: if this animal "
            "were lost tomorrow, how much founder genome goes with "
            "it? It uses the pedigree-derived founder-contribution "
            "rows — an animal that is the ONLY living carrier of a "
            "founder's genome is flagged first.\n\n"
            "This is model output, not fact: it trusts the recorded "
            "pedigree and your founder assumptions. High-risk "
            "animals also appear on the Attention list."))
        lay.addStretch(1)
        self.addPage(intro)

        res = _Page("Results", "Ranked by gene-diversity loss.",
                    on_enter=self._fill)
        lay = QVBoxLayout(res)
        self.tbl = QTableWidget(0, 4)
        self.tbl.setHorizontalHeaderLabels(
            ["Animal", "Location", "GD loss if removed",
             "Sole carrier of"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.tbl)
        self.lbl_note = _lbl("")
        lay.addWidget(self.lbl_note)
        self.addPage(res)

    def _fill(self):
        from ht_gen.insurance import insurance_scan
        app = self.app
        if app.res is None:
            app.res = app._compute()
        rows = insurance_scan(app.res)
        top = [r for r in rows
               if r["sole_founders"] or r["gd_delta"] > 0.002][:50]
        self.tbl.setRowCount(len(top))
        for r, x in enumerate(top):
            vals = [x["id"], x["location"],
                    f"{x['gd_delta'] * 100:+.3f}%",
                    ", ".join(x["sole_founders"])]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if x["sole_founders"]:
                    it.setForeground(Qt.darkRed)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()
        self.lbl_note.setText(
            f"{len(top)} of {len(rows)} pool animals stand out."
            if top else
            "No animal stands out — representation is spread evenly "
            "across the pool.")


# ---------------------------------------------------------------------------
# 6. Programme setup — facts -> biology -> alarms -> first cycle
# ---------------------------------------------------------------------------
class SetupWizard(_Wiz):
    """First-run guide through Programme setup — prefilled with the
    current values, so it doubles as a 'check my settings' pass."""

    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Programme setup")
        p = app.prog.programme

        pg1 = _Page("Programme facts",
                    "Who runs this programme — shown on packs and "
                    "review documents.",
                    complete=lambda: bool(self.ed_name.text().strip()))
        form = QFormLayout(pg1)
        self.ed_name = QLineEdit(p.name)
        self.ed_name.textChanged.connect(pg1.completeChanged)
        self.ed_taxon = QLineEdit(p.taxon)
        self.ed_coord = QLineEdit(p.coordinator)
        self.ed_ltmp = QLineEdit(p.ltmp_ref)
        self.ed_ltmpv = QLineEdit(p.ltmp_version)
        self.ed_policy = QLineEdit(p.approval_policy)
        for lbl, w in (("Programme name:", self.ed_name),
                       ("Taxon:", self.ed_taxon),
                       ("Coordinator:", self.ed_coord),
                       ("LTMP reference:", self.ed_ltmp),
                       ("LTMP version:", self.ed_ltmpv),
                       ("Approval arrangements:", self.ed_policy)):
            form.addRow(lbl, w)
        self.addPage(pg1)

        pg2 = _Page("Species assumptions",
                    "Left blank they stay visibly UNSET and block "
                    "dependent calculations — nothing is guessed.")
        form = QFormLayout(pg2)
        a = p.assumptions
        self.cb_bsys = QComboBox()
        self.cb_bsys.setEditable(True)
        self.cb_bsys.addItems(["", "pair", "group", "mixed"])
        self.cb_bsys.setCurrentText(a.breeding_system or "")
        self.ed_ages = QLineEdit(
            f"{a.breeding_age_lo:g}-{a.breeding_age_hi:g}"
            if a.breeding_age_lo is not None
            and a.breeding_age_hi is not None else "")
        self.ed_ages.setPlaceholderText("breeding age range, e.g. 3-30")
        self.ed_season = QLineEdit(a.season)
        self.ed_brood = QLineEdit("" if a.brood_size is None
                                else f"{a.brood_size:g}")
        self.ed_indep = QLineEdit("" if a.independence_age is None
                                  else f"{a.independence_age:g}")
        for lbl, w in (("Breeding system:", self.cb_bsys),
                       ("Breeding ages:", self.ed_ages),
                       ("Season:", self.ed_season),
                       ("Brood size:", self.ed_brood),
                       ("Independence age:", self.ed_indep)):
            form.addRow(lbl, w)
        self.addPage(pg2)

        pg3 = _Page("Projection alarms",
                    "The stochastic projection raises attention items "
                    "when its median band crosses a threshold. Blank "
                    "keeps the current value.")
        form = QFormLayout(pg3)
        from ht_prog import alarms as al
        t = al.thresholds(app.prog)
        self.ed_gd = QLineEdit("" if t["gd_min"] is None
                               else f"{t['gd_min']:g}")
        self.ed_gd.setPlaceholderText("GD floor — default 0.90")
        self.ed_nmin = QLineEdit("" if t["n_min"] is None
                                 else f"{t['n_min']:g}")
        self.ed_nmin.setPlaceholderText("N floor — default 50")
        self.ed_fmax = QLineEdit("" if t["f_max"] is None
                               else f"{t['f_max']:g}")
        self.ed_fmax.setPlaceholderText("F ceiling — blank = no alarm")
        for lbl, w in (("Gene-diversity floor:", self.ed_gd),
                       ("Population floor:", self.ed_nmin),
                       ("Inbreeding ceiling:", self.ed_fmax)):
            form.addRow(lbl, w)
        self.addPage(pg3)

        pg4 = _Page("Recommendation cycle (optional)",
                    "Cycles frame each round of recommendations — "
                    "create the first one here, or skip and add it "
                    "later on the Setup tab.")
        form = QFormLayout(pg4)
        self.ed_cyc = QLineEdit()
        self.ed_cyc.setPlaceholderText("e.g. 2026 recommendations")
        self.ed_census = QLineEdit()
        self.ed_census.setPlaceholderText("census date YYYY-MM-DD")
        self.ed_period = QLineEdit()
        self.ed_period.setPlaceholderText("period YYYY-MM-DD to "
                                          "YYYY-MM-DD")
        form.addRow("Cycle name:", self.ed_cyc)
        form.addRow("Census date:", self.ed_census)
        form.addRow("Period:", self.ed_period)
        self.addPage(pg4)

    def accept(self):
        from ht_prog import alarms as al
        from ht_prog.store import now_iso
        app = self.app
        p = app.prog.programme
        if not p.id:
            p.id = app.prog.new_id("prog")
            p.created = now_iso()
        p.name = self.ed_name.text().strip()
        p.taxon = self.ed_taxon.text().strip()
        p.coordinator = self.ed_coord.text().strip()
        p.ltmp_ref = self.ed_ltmp.text().strip()
        p.ltmp_version = self.ed_ltmpv.text().strip()
        p.approval_policy = self.ed_policy.text().strip()
        a = p.assumptions
        a.breeding_system = self.cb_bsys.currentText().strip()
        rng = self.ed_ages.text().replace("–", "-").split("-")
        try:
            a.breeding_age_lo = float(rng[0]) if rng[0].strip() else None
            a.breeding_age_hi = float(rng[1]) if len(rng) > 1 \
                and rng[1].strip() else None
        except ValueError:
            a.breeding_age_lo = a.breeding_age_hi = None
        a.season = self.ed_season.text().strip()
        for ed, attr in ((self.ed_brood, "brood_size"),
                         (self.ed_indep, "independence_age")):
            try:
                setattr(a, attr, float(ed.text()))
            except ValueError:
                setattr(a, attr, None)
        p.updated = now_iso()

        for ed, key in ((self.ed_gd, "gd_min"),
                        (self.ed_nmin, "n_min"),
                        (self.ed_fmax, "f_max")):
            txt = ed.text().strip()
            if txt:
                try:
                    al.set_threshold(app.prog, key, float(txt))
                except ValueError:
                    pass
        app.prog.log("local", "config", "Programme", p.id, p.name)

        cname = self.ed_cyc.text().strip()
        if cname:
            c = M.Cycle(id=app.prog.new_id("cyc"), name=cname,
                        census_date=self.ed_census.text().strip(),
                        created=now_iso())
            per = self.ed_period.text().split("to")
            if len(per) == 2:
                c.period_start, c.period_end = (per[0].strip(),
                                                per[1].strip())
            app.prog.cycles.append(c)
            app.prog.log("local", "create", "Cycle", c.id, cname)
            app.set_cycle(c.id)
        app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 7. Suitability assessment — subject -> evidence
# ---------------------------------------------------------------------------
class AssessWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("New suitability assessment")

        pg1 = _Page("What does it apply to, and what did you learn?",
                    "Practical status is kept separate from genetic "
                    "rank — 'unknown' is never treated as suitable.",
                    complete=lambda: bool(self.ed_ids.text().strip()))
        form = QFormLayout(pg1)
        self.cb_kind = QComboBox()
        self.cb_kind.addItems([M.SubjKind.ANIMAL.value,
                               M.SubjKind.PAIR.value,
                               M.SubjKind.INSTITUTION.value])
        self.ed_ids = QLineEdit()
        self.ed_ids.setPlaceholderText(
            "animal id(s), 'M,F' for a pair, or institution code")
        self.ed_ids.textChanged.connect(pg1.completeChanged)
        self.cb_field = QComboBox()
        self.cb_field.addItems(M.SUIT_FIELDS)
        self.cb_outcome = QComboBox()
        self.cb_outcome.addItems([o.value for o in M.SuitOutcome])
        for lbl, w in (("Applies to:", self.cb_kind),
                       ("Subject id(s):", self.ed_ids),
                       ("Field:", self.cb_field),
                       ("Outcome:", self.cb_outcome)):
            form.addRow(lbl, w)
        self.addPage(pg1)

        pg2 = _Page("Evidence & restrictions",
                    "Where did this come from, and when should it be "
                    "looked at again?")
        form = QFormLayout(pg2)
        self.ed_value = QLineEdit()
        self.ed_period = QLineEdit()
        self.ed_period.setPlaceholderText("observation period")
        self.ed_source = QLineEdit()
        self.ed_source.setPlaceholderText(
            "report / email / visit — where this came from")
        self.ed_reporter = QLineEdit()
        self.ed_review = QLineEdit()
        self.ed_review.setPlaceholderText("review-by YYYY-MM-DD")
        self.chk_block = QCheckBox(
            "Hard restriction — blocks approval until resolved")
        self.chk_sens = QCheckBox(
            "Sensitive (health detail — restricted display)")
        for lbl, w in (("Detail:", self.ed_value),
                       ("Observation period:", self.ed_period),
                       ("Source:", self.ed_source),
                       ("Reporter:", self.ed_reporter),
                       ("Review date:", self.ed_review)):
            form.addRow(lbl, w)
        form.addRow("", self.chk_block)
        form.addRow("", self.chk_sens)
        self.addPage(pg2)

    def accept(self):
        from ht_prog import suitability as suit
        ids = [x.strip() for x in self.ed_ids.text().split(",")
               if x.strip()]
        try:
            suit.add_assessment(
                self.app.prog, self.cb_kind.currentText(), ids,
                self.cb_field.currentText(),
                self.cb_outcome.currentText(),
                value_text=self.ed_value.text().strip(),
                obs_period=self.ed_period.text().strip(),
                source=self.ed_source.text().strip(),
                reporter=self.ed_reporter.text().strip(),
                review_date=self.ed_review.text().strip(),
                hard_block=self.chk_block.isChecked(),
                sensitive=self.chk_sens.isChecked())
        except ValueError as ex:
            self._err(ex)
            return
        self.app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 8. Managed status — animal+kind -> details
# ---------------------------------------------------------------------------
class StatusWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Set managed status")
        from ht_prog import status as mst
        self._mst = mst

        pg1 = _Page("Which animal, which status?",
                    "Managed statuses steer every suggestion engine — "
                    "a held or committed animal is never proposed "
                    "elsewhere.",
                    complete=lambda: bool(
                        self.ed_animal.currentText().strip()))
        form = QFormLayout(pg1)
        ids = sorted({a.id for a in app.sb.animals} if app.sb else [])
        self.ed_animal = QComboBox()
        self.ed_animal.setEditable(True)
        self.ed_animal.addItems(ids)
        self.ed_animal.setCurrentText("")
        self.ed_animal.currentTextChanged.connect(pg1.completeChanged)
        self.cb_kind = QComboBox()
        self.cb_kind.addItems([k.value for k in M.MgmtStatus])
        self.help = _lbl("")
        self.help.setStyleSheet("color:#555;")
        form.addRow("Animal ID:", self.ed_animal)
        form.addRow("Status:", self.cb_kind)
        form.addRow(self.help)
        self.cb_kind.currentTextChanged.connect(
            lambda k: self.help.setText(mst.KIND_HELP.get(k, "")))
        self.help.setText(
            mst.KIND_HELP.get(self.cb_kind.currentText(), ""))
        self.addPage(pg1)

        pg2 = _Page("Details", on_enter=self._arm_details)
        form = QFormLayout(pg2)
        self.ed_partner = QComboBox()
        self.ed_partner.setEditable(True)
        self.ed_partner.addItem("")
        self.ed_partner.addItems(ids)
        self.ed_inst = QComboBox()
        self.ed_inst.setEditable(True)
        self.ed_inst.addItem("")
        self.ed_inst.addItems(sorted(
            i.code for i in app.prog.programme.institutions))
        self.ed_until = QLineEdit()
        self.ed_until.setPlaceholderText(
            "YYYY-MM-DD — blank = open-ended")
        self.ed_reason = QLineEdit()
        for lbl, w in (("Partner:", self.ed_partner),
                       ("Institution:", self.ed_inst),
                       ("Until:", self.ed_until),
                       ("Reason:", self.ed_reason)):
            form.addRow(lbl, w)
        self.addPage(pg2)

    def _arm_details(self):
        kind = self.cb_kind.currentText()
        self.ed_partner.setEnabled(kind in self._mst.PAIR_KINDS)
        self.ed_inst.setEnabled(
            kind == M.MgmtStatus.PENDING_TRANSFER.value)

    def accept(self):
        try:
            self._mst.set_status(
                self.app.prog,
                animal_id=self.ed_animal.currentText().strip(),
                kind=self.cb_kind.currentText(), actor="local",
                partner=self.ed_partner.currentText().strip(),
                institution=self.ed_inst.currentText().strip(),
                until=self.ed_until.text().strip(),
                reason=self.ed_reason.text().strip())
        except ValueError as ex:
            self._err(ex)
            return
        self.app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 9. Recommendation — kind -> subjects -> why -> evidence
# ---------------------------------------------------------------------------
class RecWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("New recommendation")

        pg1 = _Page("What is being recommended?",
                    "The recommendation starts life as a draft — it "
                    "cannot be issued to institutions until approved.")
        form = QFormLayout(pg1)
        self.cb_kind = QComboBox()
        self.cb_kind.addItems([k.value for k in M.RecKind])
        self.ed_label = QLineEdit()
        self.ed_label.setPlaceholderText(
            "label — only for 'programme action'")
        self.cb_cycle = QComboBox()
        self.cb_cycle.addItem("")
        for c in app.prog.cycles:
            self.cb_cycle.addItem(c.name, c.id)
        cur = app.current_cycle()
        for i in range(self.cb_cycle.count()):
            if self.cb_cycle.itemData(i) == cur:
                self.cb_cycle.setCurrentIndex(i)
        form.addRow("Kind:", self.cb_kind)
        form.addRow("Custom label:", self.ed_label)
        form.addRow("Cycle:", self.cb_cycle)
        self.addPage(pg1)

        pg2 = _Page("Who does it concern?",
                    "Animal ids for breed/transfer kinds are "
                    "required; institutions get a response slot each.")
        form = QFormLayout(pg2)
        self.ed_animals = QLineEdit()
        self.ed_animals.setPlaceholderText(
            "comma-separated ids, e.g. 1279,1102")
        self.ed_insts = QLineEdit()
        self.ed_insts.setPlaceholderText("institution codes, "
                                         "comma-separated")
        form.addRow("Animals:", self.ed_animals)
        form.addRow("Institutions:", self.ed_insts)
        self.addPage(pg2)

        pg3 = _Page("Why, and when?",
                    "The rationale travels with every export and "
                    "pack — write it for the committee, not just for "
                    "yourself.")
        form = QFormLayout(pg3)
        self.ed_why = QLineEdit()
        self.ed_eff = QLineEdit()
        self.ed_eff.setPlaceholderText(
            "effective YYYY-MM-DD to YYYY-MM-DD")
        form.addRow("Rationale:", self.ed_why)
        form.addRow("Effective:", self.ed_eff)
        self.addPage(pg3)

        pg4 = _Page("Evidence & next step",
                    "Attaching a data snapshot makes the "
                    "recommendation reproducible later — approval "
                    "needs one.")
        lay = QVBoxLayout(pg4)
        row = QHBoxLayout()
        self.cb_snap = QComboBox()
        self._snap_items()
        b = QPushButton("Take snapshot of current data now")
        b.clicked.connect(self._snap)
        row.addWidget(self.cb_snap); row.addWidget(b)
        lay.addLayout(row)
        self.chk_submit = QCheckBox(
            "Submit for review straight away")
        lay.addWidget(self.chk_submit)
        lay.addStretch(1)
        self.addPage(pg4)

    def _snap_items(self):
        self.cb_snap.clear()
        self.cb_snap.addItem("(no snapshot yet)", "")
        for s in self.app.prog.snapshots:
            self.cb_snap.addItem(
                f"{s.id} · {s.created[:10]} · {s.record_count} rec",
                s.id)

    def _snap(self):
        app = self.app
        if app.sb is None:
            return
        s = app.prog.make_snapshot(app.sb, app.current_cycle() or "")
        self._snap_items()
        self.cb_snap.setCurrentIndex(self.cb_snap.count() - 1)

    def accept(self):
        from ht_prog import tracker as trk
        app = self.app
        ids = [x.strip() for x in self.ed_animals.text().split(",")
               if x.strip()]
        insts = [x.strip() for x in self.ed_insts.text().split(",")
                 if x.strip()]
        eff = self.ed_eff.text().split("to")
        try:
            r = trk.propose(
                app.prog, self.cb_kind.currentText(),
                cycle_id=self.cb_cycle.currentData() or "",
                animal_ids=ids, institutions=insts,
                rationale=self.ed_why.text().strip(),
                snapshot_id=self.cb_snap.currentData() or "",
                custom_label=self.ed_label.text().strip(),
                effective_from=eff[0].strip() if eff else "",
                effective_to=eff[1].strip() if len(eff) > 1 else "")
            if self.chk_submit.isChecked():
                trk.submit_review(app.prog, r.id)
        except ValueError as ex:
            self._err(ex)
            return
        app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 10. Breeding attempt — the pairing -> optional first event
# ---------------------------------------------------------------------------
class AttemptWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Record a breeding attempt")

        pg1 = _Page("The pairing",
                    "Who was put together, where, and for which "
                    "season. Outcomes stay descriptive — a 'failed' "
                    "attempt is still data.")
        form = QFormLayout(pg1)
        self.ed_sire = QLineEdit()
        self.ed_dam = QLineEdit()
        self.ed_inst = QComboBox()
        self.ed_inst.setEditable(True)
        self.ed_inst.addItem("")
        self.ed_inst.addItems(sorted(
            i.code for i in app.prog.programme.institutions))
        self.ed_season = QLineEdit()
        self.ed_season.setPlaceholderText("e.g. 2026")
        self.ed_from = QLineEdit()
        self.ed_from.setPlaceholderText("period from YYYY-MM-DD")
        self.ed_to = QLineEdit()
        self.ed_to.setPlaceholderText("to YYYY-MM-DD")
        self.ed_notes = QLineEdit()
        for lbl, w in (("Sire:", self.ed_sire),
                       ("Dam:", self.ed_dam),
                       ("Institution:", self.ed_inst),
                       ("Season:", self.ed_season),
                       ("From:", self.ed_from),
                       ("To:", self.ed_to),
                       ("Notes:", self.ed_notes)):
            form.addRow(lbl, w)
        self.addPage(pg1)

        pg2 = _Page("First event (optional)",
                    "Most attempts are logged with their first "
                    "observation — skip this to record events later.")
        lay = QVBoxLayout(pg2)
        self.chk_ev = QCheckBox("Record a first event now")
        lay.addWidget(self.chk_ev)
        self.ev_form = QFormLayout()
        self.cb_stage = QComboBox()
        self.cb_stage.addItems([s.value for s in M.EventStage])
        self.cb_obs = QComboBox()
        self.cb_obs.addItems([s.value for s in M.Obs])
        self.ed_date = QLineEdit()
        self.ed_date.setPlaceholderText("YYYY-MM-DD — blank = unknown")
        self.ed_count = QLineEdit()
        self.ed_count.setPlaceholderText("eggs/young count")
        self.ed_method = QLineEdit()
        self.ed_method.setPlaceholderText(
            "assessment method (required for fertility results)")
        self.cb_rear = QComboBox()
        self.cb_rear.addItems(["", "parent", "hand", "foster", "mixed"])
        self.ed_evn = QLineEdit()
        for lbl, w in (("Stage:", self.cb_stage),
                       ("Status:", self.cb_obs),
                       ("Date:", self.ed_date),
                       ("Count:", self.ed_count),
                       ("Method:", self.ed_method),
                       ("Rearing:", self.cb_rear),
                       ("Notes:", self.ed_evn)):
            self.ev_form.addRow(lbl, w)
        self.ev_w = QWidget()
        self.ev_w.setLayout(self.ev_form)
        self.ev_w.setEnabled(False)
        self.chk_ev.toggled.connect(self.ev_w.setEnabled)
        lay.addWidget(self.ev_w)
        lay.addStretch(1)
        self.addPage(pg2)

    def accept(self):
        from ht_prog import outcomes as out_mod
        app = self.app
        try:
            at = out_mod.new_attempt(
                app.prog, self.ed_sire.text().strip(),
                self.ed_dam.text().strip(),
                cycle_id=app.current_cycle() or "",
                institution=self.ed_inst.currentText().strip(),
                season=self.ed_season.text().strip(),
                period_from=self.ed_from.text().strip(),
                period_to=self.ed_to.text().strip(),
                notes=self.ed_notes.text().strip())
            if self.chk_ev.isChecked():
                cnt = (int(self.ed_count.text())
                       if self.ed_count.text().strip() else None)
                out_mod.add_event(
                    app.prog, at.id, self.cb_stage.currentText(),
                    obs=self.cb_obs.currentText(),
                    date=self.ed_date.text().strip(), count=cnt,
                    method=self.ed_method.text().strip(),
                    rearing=self.cb_rear.currentText(),
                    notes=self.ed_evn.text().strip())
        except ValueError as ex:
            self._err(ex)
            return
        app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 11. Accommodation unit — where/what -> capacity & constraints
# ---------------------------------------------------------------------------
class UnitWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Add accommodation unit")

        pg1 = _Page("Where and what",
                    "A unit is a named enclosure/space whose capacity "
                    "recommendations are checked against.",
                    complete=lambda: bool(self.ed_label.text().strip()))
        form = QFormLayout(pg1)
        self.ed_inst = QComboBox()
        self.ed_inst.setEditable(True)
        self.ed_inst.addItem("")
        self.ed_inst.addItems(sorted(
            i.code for i in app.prog.programme.institutions))
        self.ed_label = QLineEdit()
        self.ed_label.setPlaceholderText("e.g. aviary 3, barn B")
        self.ed_label.textChanged.connect(pg1.completeChanged)
        self.ed_cat = QLineEdit()
        self.ed_cat.setPlaceholderText("housing category (optional)")
        form.addRow("Institution:", self.ed_inst)
        form.addRow("Label:", self.ed_label)
        form.addRow("Category:", self.ed_cat)
        self.addPage(pg1)

        pg2 = _Page("Capacity & constraints",
                    "A free slot does not satisfy a pairing unless "
                    "the unit can hold a pair — and unknown capacity "
                    "stays unknown.")
        form = QFormLayout(pg2)
        self.spin_cap = QSpinBox()
        self.spin_cap.setRange(0, 999)
        self.spin_cap.setValue(2)
        self.chk_cap = QCheckBox("capacity unknown")
        self.chk_cap.toggled.connect(
            lambda on: self.spin_cap.setEnabled(not on))
        row = QHBoxLayout()
        row.addWidget(self.spin_cap); row.addWidget(self.chk_cap)
        rw = QWidget(); rw.setLayout(row)
        form.addRow("Capacity:", rw)
        self.cb_sex = QComboBox()
        self.cb_sex.addItems(["", "M", "F", "mixed"])
        self.ed_age = QLineEdit()
        self.ed_age.setPlaceholderText("age range e.g. 0-30 "
                                       "(blank=any)")
        self.chk_group = QCheckBox("can hold a pair or group")
        self.chk_quar = QCheckBox("quarantine")
        self.ed_dates = QLineEdit()
        self.ed_dates.setPlaceholderText(
            "usable YYYY-MM-DD to YYYY-MM-DD")
        self.ed_notes = QLineEdit()
        for lbl, w in (("Sex:", self.cb_sex),
                       ("Age range:", self.ed_age),
                       ("Usable:", self.ed_dates),
                       ("Notes:", self.ed_notes)):
            form.addRow(lbl, w)
        form.addRow("", self.chk_group)
        form.addRow("", self.chk_quar)
        self.addPage(pg2)

    def accept(self):
        from ht_prog import space as sp
        rng = self.ed_age.text().replace("–", "-").split("-")
        try:
            lo = float(rng[0]) if rng[0].strip() else None
            hi = float(rng[1]) if len(rng) > 1 and rng[1].strip() \
                else None
        except ValueError:
            lo = hi = None
        dts = self.ed_dates.text().split("to")
        sp.add_unit(
            self.app.prog, self.ed_inst.currentText().strip(),
            self.ed_label.text().strip(),
            category=self.ed_cat.text().strip(),
            capacity=None if self.chk_cap.isChecked()
            else self.spin_cap.value(),
            sex=self.cb_sex.currentText(), age_min=lo, age_max=hi,
            group_ok=self.chk_group.isChecked(),
            quarantine=self.chk_quar.isChecked(),
            usable_from=dts[0].strip() if dts else "",
            usable_to=dts[1].strip() if len(dts) > 1 else "",
            notes=self.ed_notes.text().strip())
        self.app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 12. Reservation — unit -> animals & dates
# ---------------------------------------------------------------------------
class ResvWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Reserve a unit")

        pg1 = _Page("Which unit, for what?",
                    "Reservations are plans — 'planned' until you "
                    "confirm them.",
                    complete=lambda: self.cb_unit.count() > 0)
        form = QFormLayout(pg1)
        self.cb_unit = QComboBox()
        for u in app.prog.units:
            self.cb_unit.addItem(f"{u.institution}/{u.label}", u.id)
        self.cb_purpose = QComboBox()
        self.cb_purpose.addItems(["holding", "pairing", "offspring",
                                  "quarantine"])
        form.addRow("Unit:", self.cb_unit)
        form.addRow("Purpose:", self.cb_purpose)
        if not app.prog.units:
            note = _lbl("No units yet — add one first "
                        "(Add unit wizard).")
            note.setStyleSheet("color:#a06000;")
            form.addRow(note)
        self.addPage(pg1)

        pg2 = _Page("Who, and when?",
                    complete=lambda: bool(self.ed_ids.text().strip()))
        form = QFormLayout(pg2)
        self.ed_ids = QLineEdit()
        self.ed_ids.setPlaceholderText(
            "animal id(s), comma-separated")
        self.ed_ids.textChanged.connect(pg2.completeChanged)
        self.ed_dates = QLineEdit()
        self.ed_dates.setPlaceholderText("YYYY-MM-DD to YYYY-MM-DD")
        form.addRow("Animals:", self.ed_ids)
        form.addRow("Dates:", self.ed_dates)
        self.addPage(pg2)

    def accept(self):
        from ht_prog import space as sp
        dts = self.ed_dates.text().split("to")
        try:
            sp.add_reservation(
                self.app.prog, self.cb_unit.currentData(),
                [x.strip() for x in self.ed_ids.text().split(",")
                 if x.strip()],
                date_from=dts[0].strip() if dts else "",
                date_to=dts[1].strip() if len(dts) > 1 else "",
                purpose=self.cb_purpose.currentText())
        except ValueError as ex:
            self._err(ex)
            return
        self.app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# 13. Import a returned pack — pick file -> what arrived -> next steps
# ---------------------------------------------------------------------------
class ImportWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Import an institution return")
        self.sub = None
        self._refused = False

        pg1 = _Page("Choose the returned file",
                    "The file a collection sent back. It is verified "
                    "against the request that issued it — wrong "
                    "institution, tampered checksum or a stale base "
                    "revision is refused.",
                    complete=lambda: bool(
                        self.ed_path.text().strip()))
        lay = QVBoxLayout(pg1)
        row = QHBoxLayout()
        self.ed_path = QLineEdit()
        self.ed_path.setReadOnly(True)
        b = QPushButton("Browse…")
        b.clicked.connect(self._pick)
        row.addWidget(self.ed_path); row.addWidget(b)
        lay.addLayout(row)
        lay.addStretch(1)
        self.addPage(pg1)

        pg2 = _Page("What arrived", on_enter=self._import)
        lay = QVBoxLayout(pg2)
        self.lbl_result = _lbl("")
        lay.addWidget(self.lbl_result)
        self.txt = QTextEdit()
        self.txt.setReadOnly(True)
        self.txt.setMaximumHeight(220)
        lay.addWidget(self.txt)
        lay.addStretch(1)
        self.addPage(pg2)

        pg3 = _Page("Next steps")
        lay = QVBoxLayout(pg3)
        lay.addWidget(_lbl(
            "The submission is now registered and waits for review "
            "on the Updates tab:\n\n"
            "• field-level proposals sit in the reconciliation table "
            "— accept/reject each, then 'Apply accepted'\n"
            "• recommendation answers have already updated the "
            "tracker\n"
            "• free-text replies (parentage reports, comments) are on "
            "the submission — 'Answers…' shows them\n\n"
            "Nothing touched the studbook during import."))
        lay.addStretch(1)
        self.addPage(pg3)

    def _pick(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "Import submitted return", "",
            "Return package (*.json);;All files (*)")
        if p:
            self.ed_path.setText(p)

    def _import(self):
        if self.sub is not None or self._refused:
            return
        from ht_prog import updates as upd
        try:
            sub = upd.import_return(self.app.prog,
                                    self.ed_path.text().strip(),
                                    sb=self.app.sb)
        except (OSError, ValueError) as ex:
            self.lbl_result.setText(f"REFUSED — {ex}")
            self._refused = True
            return
        self.sub = sub
        self.app.mark_dirty()
        n = len(upd.pending_decisions(self.app.prog, sub.id))
        self.lbl_result.setText(
            f"{len(sub.rows)} row(s) received · checksum "
            f"{'OK' if sub.checksum_ok else 'FAILED — quarantined'} "
            f"· {n} proposed change(s) awaiting review"
            + (f" · {len(sub.answers)} free-text answer(s) kept"
               if sub.answers else ""))
        lines = []
        for a in sub.answers[:30]:
            lines.append(f"[{a.get('section', '')}] "
                         f"{a.get('question', '')}\n"
                         f"    -> {a.get('answer', '—')}")
        self.txt.setPlainText("\n".join(lines))


# ---------------------------------------------------------------------------
# 14. Review pack — cycle & audience -> preview -> export
# ---------------------------------------------------------------------------
class ReviewPackWizard(_Wiz):
    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Annual review pack")

        pg1 = _Page("Cycle & audience",
                    "'Reduced-disclosure' strips sensitive detail for "
                    "external circulation.")
        form = QFormLayout(pg1)
        self.cb_cycle = QComboBox()
        for c in app.prog.cycles:
            self.cb_cycle.addItem(c.name, c.id)
        cur = app.current_cycle()
        for i in range(self.cb_cycle.count()):
            if self.cb_cycle.itemData(i) == cur:
                self.cb_cycle.setCurrentIndex(i)
        self.cb_aud = QComboBox()
        self.cb_aud.addItems(["internal", "reduced-disclosure"])
        form.addRow("Cycle:", self.cb_cycle)
        form.addRow("Audience:", self.cb_aud)
        self.chk_hold = QCheckBox(
            "Include the full holdings listing — every living animal "
            "at each collection, described")
        form.addRow("", self.chk_hold)
        self.addPage(pg1)

        pg2 = _Page("Preview", on_enter=self._fill)
        lay = QVBoxLayout(pg2)
        self.txt = QTextEdit()
        self.txt.setReadOnly(True)
        lay.addWidget(self.txt)
        self.addPage(pg2)

        pg3 = _Page("Export",
                    "Writes the review document plus an immutable "
                    ".pkg.zip carrying the data + manifest checksum "
                    "needed to reproduce the figures.")
        lay = QVBoxLayout(pg3)
        self.ck_docx = QCheckBox("Word (.docx)")
        self.ck_docx.setChecked(True)
        self.ck_pdf = QCheckBox("PDF (.pdf)")
        self.ck_pdf.setChecked(True)
        for ck in (self.ck_docx, self.ck_pdf):
            lay.addWidget(ck)
        row = QHBoxLayout()
        self.ed_dir = QLineEdit()
        b = QPushButton("Folder…")
        b.clicked.connect(self._browse)
        row.addWidget(self.ed_dir); row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(_lbl("Blank = skip exporting (preview only)."))
        lay.addStretch(1)
        self.addPage(pg3)

    def _fill(self):
        from ht_prog import review_pack as rp
        try:
            md = rp.build_review(self.app.prog, self.app.sb,
                                 self.app.res,
                                 self.cb_cycle.currentData() or "",
                                 audience=self.cb_aud.currentText(),
                                 holdings=self.chk_hold.isChecked())
        except ValueError as ex:
            md = f"(cannot build: {ex})"
        self.txt.setPlainText(md)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(
            self, "Export review pack to folder")
        if d:
            self.ed_dir.setText(d)

    def accept(self):
        import os
        out_dir = self.ed_dir.text().strip()
        if out_dir:
            from ht_prog import review_pack as rp
            from ht_gen import docexport
            try:
                md_path, zip_path = rp.export_pack(
                    self.app.prog, self.app.sb, self.app.res,
                    self.cb_cycle.currentData() or "", out_dir,
                    audience=self.cb_aud.currentText(),
                    holdings=self.chk_hold.isChecked())
                written = [md_path, zip_path]
                md = open(md_path, encoding="utf-8").read()
                base = os.path.splitext(md_path)[0]
                if self.ck_docx.isChecked():
                    p = base + ".docx"
                    docexport.export_docx(md, p)
                    written.append(p)
                if self.ck_pdf.isChecked():
                    p = base + ".pdf"
                    docexport.export_pdf(md, p)
                    written.append(p)
            except (ValueError, OSError) as ex:
                self._err(ex)
                return
            self.app.mark_dirty()
            QMessageBox.information(
                self, "Pack written",
                "\n".join(written)
                + "\n\nThe package is immutable — regenerate to "
                  "revise it.")
        super().accept()


# ---------------------------------------------------------------------------
# suggested drafts — the engine reads, the coordinator decides
# ---------------------------------------------------------------------------
class SuggestWizard(_Wiz):
    """Engine-drafted recommendations as a checklist. Nothing is
    decided — finishing creates DRAFT recommendations only."""

    def __init__(self, app, cycle_id="", parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Suggest recommendations")
        self.cycle_id = cycle_id
        self.rows = []

        p1 = _Page("What this does", "The engine reads — you decide.")
        lay = QVBoxLayout(p1)
        lay.addWidget(_lbl(
            "This reads the studbook, the genetics results and the "
            "recorded state, then drafts candidate recommendations "
            "with the evidence attached:\n\n"
            "  •  breed — the lowest-kinship pairs already at the "
            "same collection (no transfer needed)\n"
            "  •  transfer — moves that open up a better pairing "
            "than anything local\n"
            "  •  review — rotation advisories and irreplaceable "
            "animals with no clean pairing\n\n"
            "Managed-status animals are never proposed, and anything "
            "already on the table is skipped. Every draft lands as "
            "'draft' — the committee still approves or rejects each "
            "one."))
        lay.addStretch(1)
        self.addPage(p1)

        p2 = _Page("Suggested drafts",
                   "Untick any you don't want; click a row to read "
                   "the full rationale below.")
        lay = QVBoxLayout(p2)
        self.tbl = QTableWidget(0, 4)
        self.tbl.setHorizontalHeaderLabels(
            ["Create?", "Kind", "Animal(s)", "Collection(s)"])
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.itemSelectionChanged.connect(self._show_rationale)
        lay.addWidget(self.tbl, 1)
        self.lbl_rat = _lbl("")
        lay.addWidget(self.lbl_rat)
        self.addPage(p2)

        p3 = _Page("Create drafts")
        lay = QVBoxLayout(p3)
        self.lbl_done = _lbl("")
        lay.addWidget(self.lbl_done)
        lay.addStretch(1)
        self.addPage(p3)

    def initializePage(self, idx):
        if idx == 1:
            self._fill()
        elif idx == 2:
            n = sum(1 for s in self.rows if s["create"])
            self.lbl_done.setText(
                f"{n} draft recommendation(s) will be created. "
                "They appear in the tracker as 'draft' — nothing "
                "is approved or sent until the committee decides.")

    def _fill(self):
        from ht_prog import suggest
        self.rows = suggest.draft_suggestions(
            self.app.prog, self.app.sb, self.app.res,
            cycle_id=self.cycle_id)
        for s in self.rows:
            s["create"] = True
        self.tbl.setRowCount(len(self.rows))
        for i, s in enumerate(self.rows):
            ck = QTableWidgetItem("")
            ck.setFlags(ck.flags() | Qt.ItemIsUserCheckable
                        & ~Qt.ItemIsEditable)
            ck.setCheckState(Qt.Checked)
            self.tbl.setItem(i, 0, ck)
            for c, v in enumerate(
                    (s["kind"], ", ".join(s["animal_ids"]),
                     ", ".join(s["institutions"])), start=1):
                it = QTableWidgetItem(v)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.tbl.setItem(i, c, it)
        self.tbl.resizeColumnsToContents()
        if not self.rows:
            self.lbl_rat.setText(
                "Nothing to suggest — either there's nothing to "
                "work with yet (run the genetics analysis), or "
                "everything sensible is already on the table.")

    def _show_rationale(self):
        r = self.tbl.currentRow()
        if 0 <= r < len(self.rows):
            s = self.rows[r]
            self.lbl_rat.setText(
                f"{s['kind'].upper()} — {s['source']}: "
                + s["rationale"])

    def accept(self):
        from ht_prog import tracker as trk
        made = 0
        try:
            for i, s in enumerate(self.rows):
                if self.tbl.item(i, 0).checkState() != Qt.Checked:
                    continue
                trk.propose(
                    self.app.prog, s["kind"],
                    cycle_id=self.cycle_id,
                    animal_ids=s["animal_ids"],
                    institutions=[x for x in s["institutions"] if x],
                    rationale=s["rationale"],
                    requires_transfer=s["requires_transfer"],
                    actor="suggestion engine")
                made += 1
        except ValueError as ex:
            self._err(ex)
            return
        self.app.prog.log("local", "suggest:apply",
                          "recommendation", "",
                          f"{made} engine draft(s) created")
        self.app.mark_dirty()
        super().accept()


# ---------------------------------------------------------------------------
# chase emails — drafts the reminders so nobody has to compose them
# ---------------------------------------------------------------------------
class ChaseWizard(_Wiz):
    """Builds plain-English chase emails for collections that owe
    a reply or a return. Copies them to the clipboard — the actual
    send stays with the coordinator's mail client."""

    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.setWindowTitle("Draft chase emails")
        self.rows = []
        self.emails = []            # (inst, to, subject, body)

        p1 = _Page("What this does")
        lay = QVBoxLayout(p1)
        lay.addWidget(_lbl(
            "This collects everything a collection still owes — "
            "unanswered recommendations, data returns not yet "
            "submitted, open clarification questions — and drafts "
            "one polite email per collection covering all of it.\n\n"
            "The email is a draft: read it, edit it in your own "
            "mail client, send it yourself. Nothing is sent or "
            "marked here except a note in the audit log that the "
            "draft was produced."))
        lay.addStretch(1)
        self.addPage(p1)

        p2 = _Page("Who owes what")
        lay = QVBoxLayout(p2)
        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels(
            ["Collection", "Contact", "Outstanding items"])
        self.tbl.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.tbl, 1)
        self.lbl_empty = _lbl("")
        lay.addWidget(self.lbl_empty)
        self.addPage(p2)

        p3 = _Page("The drafts",
                   "Read them through — Finish copies all of them "
                   "to the clipboard.")
        lay = QVBoxLayout(p3)
        self.ed = QTextEdit()
        self.ed.setReadOnly(True)
        lay.addWidget(self.ed, 1)
        self.addPage(p3)

    def initializePage(self, idx):
        if idx == 1:
            self._fill()
        elif idx == 2:
            self._render()

    def _fill(self):
        from ht_prog import suggest
        self.rows = suggest.chase_list(self.app.prog)
        self.tbl.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            for c, v in enumerate(
                    (r["institution"], r["to"] or "(no contact "
                     "recorded)", "\n".join("• " + x
                                            for x in r["items"]))):
                it = QTableWidgetItem(v)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(v)
                self.tbl.setItem(i, c, it)
        self.tbl.resizeColumnsToContents()
        self.lbl_empty.setText(
            "" if self.rows else
            "Nobody owes anything right now — every response and "
            "return is accounted for.")

    def _render(self):
        from ht_prog import suggest
        coord = self.app.prog.programme.coordinator or ""
        self.emails = []
        parts = []
        for r in self.rows:
            subj, body = suggest.chase_email(
                self.app.prog, r["institution"], r["items"],
                coordinator=coord)
            self.emails.append((r["institution"], r["to"], subj,
                                body))
            parts.append(
                f"===== {r['institution']} =====\n"
                f"To: {r['to'] or '(add recipient)'}\n"
                f"Subject: {subj}\n\n{body}")
        self.ed.setPlainText("\n\n\n".join(parts)
                             or "Nothing to draft.")

    def accept(self):
        if self.emails:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(self.ed.toPlainText())
            self.app.prog.log(
                "local", "chase:draft", "programme", "",
                "drafted chase emails for "
                + ", ".join(e[0] for e in self.emails))
            self.app.mark_dirty()
            QMessageBox.information(
                self, "Copied",
                f"{len(self.emails)} draft email(s) copied to the "
                "clipboard — paste them into your mail client and "
                "send when ready.")
        super().accept()
