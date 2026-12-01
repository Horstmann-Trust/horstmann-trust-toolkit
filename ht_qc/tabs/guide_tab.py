"""Guide tab — step-by-step walkthrough of the cleaning workflow."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QFrame, QFileDialog, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ..checks import run_checks
from ..fixes import FIXES, fix_location_codes, location_clusters
from ..models import IssueLevel
from ..parsers import write_zims, write_ped, ZIMS_COLUMNS
from .clean_tab import LocationDialog

# Which auto-fix matches which issue rule
RULE_TO_FIX = {
    "slash_date": "Normalise dates to yyyymmdd",
    "bad_date": "Normalise dates to yyyymmdd",
    "illegal_char": "Remove illegal characters (; : tab)",
    "wild_x_unk": "Normalise parent codes / repair WILD×UNK",
    "dead_no_date": "Sync Dead flag with death dates",
    "living_with_death": "Sync Dead flag with death dates",
    "duplicate_id": "Remove duplicate-ID records (keep first)",
    "inferred_sex": "Infer sex from breeding roles",
}

FIX_BY_NAME = {name: fn for name, fn in FIXES}


class StepBox(QFrame):
    """Panel with a bold title label and normal-weight body text."""

    def __init__(self, num, title, body):
        super().__init__()
        self.setObjectName("StepBox")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(4)
        t = QLabel(f"Step {num} — {title}")
        f = t.font()
        f.setBold(True)
        f.setPointSize(f.pointSize() + 1)
        t.setFont(f)
        lay.addWidget(t)
        lbl = QLabel(body)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.PlainText)
        lay.addWidget(lbl)
        self.inner = lay


class GuideTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.issues = []

        outer = QVBoxLayout(self)
        head = QLabel(
            "Studbook QC prepares studbook exports for analysis in PMx.\n"
            "It finds data problems that PMx only reports as aggregate scores, "
            "lets you fix them record by record, and writes a clean file "
            "PMx can import.")
        head.setWordWrap(True)
        hf = QFont(); hf.setPointSize(hf.pointSize() + 1)
        head.setFont(hf)
        outer.addWidget(head)

        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        body = QWidget(); vlay = QVBoxLayout(body)
        vlay.setSpacing(6)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        # ---- Step 1 -------------------------------------------------------
        s1 = StepBox(1, "Open a studbook file",
            "In ZIMS for Studbooks use Tools → 'Export to PMx' and choose the "
            "resulting .zims file. PopLink and PM2000 .ped files also work.\n\n"
            "Nothing is sent anywhere — files are read and written only on "
            "this computer.")
        r = QHBoxLayout()
        self.btn_open = QPushButton("Open studbook…")
        self.btn_open.clicked.connect(mw.open_file)
        self.lbl_open = QLabel("No file loaded")
        r.addWidget(self.btn_open); r.addWidget(self.lbl_open); r.addStretch(1)
        s1.inner.addLayout(r)
        vlay.addWidget(s1)
        self.s1 = s1

        # ---- Step 2 -------------------------------------------------------
        s2 = StepBox(2, "Check the data",
            "Runs about 20 checks: date logic (born before parents, after a "
            "parent's death, impossible dates), parent sex mismatches, "
            "duplicate or missing IDs, undefined MULT parents, location "
            "spelling variants, dead/living flag conflicts, and more.\n\n"
            "Errors (red) will distort PMx results. Warnings (amber) should be "
            "reviewed — some may be real biology, e.g. posthumous AI births.")
        r = QHBoxLayout()
        self.btn_check = QPushButton("Run checks")
        self.btn_check.clicked.connect(self.run_checks)
        self.btn_check.setEnabled(False)
        self.lbl_check = QLabel("")
        r.addWidget(self.btn_check); r.addWidget(self.lbl_check); r.addStretch(1)
        self.btn_valtab = QPushButton("See details in Validate tab →")
        self.btn_valtab.clicked.connect(lambda: mw.tabs.setCurrentIndex(1))
        r.addWidget(self.btn_valtab)
        s2.inner.addLayout(r)
        vlay.addWidget(s2)
        self.s2 = s2

        # ---- Step 3 -------------------------------------------------------
        s3 = StepBox(3, "Apply safe fixes",
            "Only fixes relevant to the problems found are offered below. "
            "Every change is recorded in the Clean tab's change log, and "
            "nothing is written back until you save in Step 4.\n\n"
            "Location spellings are standardised through a review dialog "
            "(Clean tab → 'Location variants…'). Problems with no safe "
            "automatic fix — like a dam coded male — still need a keeper's "
            "judgment: fix them in the Clean tab grid or at the source in "
            "ZIMS, then re-export.")
        self.fix_checks: dict[str, QCheckBox] = {}
        self.fix_box = QVBoxLayout()
        self.fix_hint = self._wrap_label("Run checks first.")
        self.fix_box.addWidget(self.fix_hint)
        s3.inner.addLayout(self.fix_box)
        r = QHBoxLayout()
        self.btn_fix = QPushButton("Apply selected fixes")
        self.btn_fix.clicked.connect(self.apply_fixes)
        self.btn_fix.setEnabled(False)
        self.lbl_fix = QLabel("")
        r.addWidget(self.btn_fix); r.addWidget(self.lbl_fix); r.addStretch(1)
        self.btn_cleantab = QPushButton("Fix manually in Clean tab →")
        self.btn_cleantab.clicked.connect(lambda: mw.tabs.setCurrentIndex(2))
        r.addWidget(self.btn_cleantab)
        s3.inner.addLayout(r)
        vlay.addWidget(s3)

        # ---- Step 4 -------------------------------------------------------
        s4 = StepBox(4, "Save the cleaned file",
            "Write the corrected data as a .zims (or .ped) file. Keep the "
            "original export untouched so you can always go back.\n\n"
            "Then create a new PMx project from the cleaned file — or, if "
            "you fix data in ZIMS instead, re-export and use 'Diff exports' "
            "to confirm exactly what changed.")
        r = QHBoxLayout()
        self.btn_save = QPushButton("Save cleaned file…")
        self.btn_save.clicked.connect(self.save)
        self.btn_save.setEnabled(False)
        self.lbl_save = QLabel("")
        r.addWidget(self.btn_save); r.addWidget(self.lbl_save); r.addStretch(1)
        s4.inner.addLayout(r)
        vlay.addWidget(s4)

        # ---- Step 5 -------------------------------------------------------
        s5 = StepBox(5, "Other tools",
            "• Zoo queries — groups the flagged records by institution and "
            "drafts an email per site asking them to verify or correct the "
            "data; opens straight into your mail client.\n"
            "• Diff exports — point it at the folder where you keep your "
            "exports; it lists them newest-first, pre-selects the latest "
            "pair, and shows every record added, removed or edited "
            "(catches records silently dropped by export filters).\n"
            "• Convert — turn .zims into .ped for PopLink/PM2000, .ped into "
            ".zims, or export the CSV that the Lineage pedigree-drawer reads.\n"
            "• Validate — re-run after every fix round; it also shows "
            "PMx-style data-quality scores so you can watch them improve.")
        vlay.addWidget(s5)
        vlay.addStretch(1)

    # ------------------------------------------------------------------
    def on_studbook_loaded(self):
        sb = self.mw.sb
        self.lbl_open.setText(
            f"{sb.path}  —  {len(sb.animals)} animals ({sb.source_format})")
        self.btn_check.setEnabled(True)
        self.btn_save.setEnabled(True)
        self.lbl_check.setText("")
        self.lbl_fix.setText("")
        self._clear_fix_box()
        self.fix_box.addWidget(self.fix_hint)
        self.fix_hint.show()
        self.fix_hint.setText("Run checks first.")

    def run_checks(self):
        if not self.mw.sb:
            return
        self.issues = run_checks(self.mw.sb)
        counts = {}
        for i in self.issues:
            counts[i.level] = counts.get(i.level, 0) + 1
        e = counts.get(IssueLevel.ERROR, 0)
        w = counts.get(IssueLevel.WARNING, 0)
        n = counts.get(IssueLevel.INFO, 0)
        if not self.issues:
            self.lbl_check.setText("No problems found — data looks clean.")
        else:
            self.lbl_check.setText(
                f"{e} errors, {w} warnings, {n} info")
        self.populate_fixes()

    def populate_fixes(self):
        self._clear_fix_box()
        if not self.issues:
            self.fix_box.addWidget(self._wrap_label("Nothing to fix."))
            self.btn_fix.setEnabled(False)
            return
        wanted = []
        for iss in self.issues:
            name = RULE_TO_FIX.get(iss.rule)
            if iss.fixable and name and name not in wanted:
                wanted.append(name)
        if any(i.rule == "location_variant" for i in self.issues):
            wanted.append("__locations__")
        if not wanted:
            self.fix_box.addWidget(self._wrap_label(
                "No safe automatic fixes apply — review the issues in the "
                "Validate tab and correct them manually in the Clean tab "
                "or in ZIMS."))
            self.btn_fix.setEnabled(False)
            return
        self.fix_checks = {}
        for name in wanted:
            if name == "__locations__":
                cb = QCheckBox("Standardise location spellings "
                               "(opens review dialog)")
            else:
                cb = QCheckBox(name)
            cb.setChecked(True)
            self.fix_checks[name] = cb
            self.fix_box.addWidget(cb)
        self.btn_fix.setEnabled(True)

    def apply_fixes(self):
        sb = self.mw.sb
        if not sb:
            return
        total = 0
        for name, cb in self.fix_checks.items():
            if not cb.isChecked():
                continue
            if name == "__locations__":
                clusters = location_clusters(sb)
                if clusters:
                    dlg = LocationDialog(clusters, self)
                    if dlg.exec():
                        total += len(fix_location_codes(
                            sb, mapping=dlg.mapping()))
                continue
            changes = FIX_BY_NAME[name](sb)
            total += len(changes)
        self.lbl_fix.setText(f"{total} changes applied.")
        self.btn_fix.setEnabled(False)
        self.mw.refresh_all()
        self.lbl_check.setText(self.lbl_check.text() +
                               "  (re-run checks to verify)")

    def save(self):
        sb = self.mw.sb
        if not sb:
            return
        path, flt = QFileDialog.getSaveFileName(
            self, "Save cleaned studbook", "cleaned.zims",
            "ZIMS studbook (*.zims);;PED pedigree (*.ped)")
        if not path:
            return
        if path.lower().endswith(".ped") or "PED" in flt:
            write_ped(sb, path)
        else:
            if not path.lower().endswith(".zims"):
                path += ".zims"
            sb.columns = sb.columns or ZIMS_COLUMNS
            write_zims(sb, path)
        import os
        self.lbl_save.setText(f"Saved: {os.path.basename(path)}")
        QMessageBox.information(
            self, "Saved",
            "Cleaned file written.\n\nNext: open it as a new project in PMx, "
            "or re-run checks here to confirm everything is resolved.")

    def _wrap_label(self, text):
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.PlainText)
        return lbl

    def _clear_fix_box(self):
        while self.fix_box.count():
            it = self.fix_box.takeAt(0)
            w = it.widget()
            if w is None:
                continue
            # removeWidget alone leaves the widget painted in place —
            # detach everything; delete all but the reusable hint
            w.setParent(None)
            if w is not self.fix_hint:
                w.deleteLater()
        self.fix_checks = {}
