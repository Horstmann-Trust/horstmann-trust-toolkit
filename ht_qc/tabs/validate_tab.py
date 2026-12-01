"""Validate tab — run all checks, show issues + quality metrics."""
from __future__ import annotations

import datetime as dt
from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog,
                               QGridLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QMenu, QPushButton,
                               QSpinBox, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..charts import ERR, INFO, WARN, bar_chart, chart_modal
from ..checks import run_checks, quality_metrics
from ..models import (IssueLevel, KNOWN_SEX_CODES, classify_parent,
                      is_placeholder_location, is_pseudo_id, sex_label)

LEVEL_COLOR = {
    IssueLevel.ERROR: QColor(255, 205, 205),
    IssueLevel.WARNING: QColor(255, 235, 190),
    IssueLevel.INFO: QColor(210, 230, 255),
}


class ValidateTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.issues = []
        self._record_filter = None      # (label, predicate) or None
        self._row_animals = []

        top = QHBoxLayout()
        self.btn_open = QPushButton("Open studbook…")
        self.btn_open.clicked.connect(mw.open_file)
        self.btn_run = QPushButton("Run checks")
        self.btn_run.clicked.connect(self.run)
        self.btn_export = QPushButton("Export report (CSV)…")
        self.btn_export.clicked.connect(self.export_csv)
        self.filter = QComboBox()
        self.filter.addItems(["All severities", "Errors only", "Warnings+",
                              "Info only"])
        self.filter.currentIndexChanged.connect(self.fill_issues)
        self.spin_minage = QSpinBox(); self.spin_minage.setRange(0, 36500)
        self.spin_minage.setValue(30); self.spin_minage.setSuffix(" d")
        self.spin_maxage = QSpinBox(); self.spin_maxage.setRange(1, 500)
        self.spin_maxage.setValue(60); self.spin_maxage.setSuffix(" yr")
        top.addWidget(self.btn_open); top.addWidget(self.btn_run)
        top.addWidget(self.btn_export)
        self.btn_chart_check = QPushButton("Graph: by check")
        self.btn_chart_check.clicked.connect(self.show_check_chart)
        self.btn_chart_check.setEnabled(False)
        self.btn_chart_loc = QPushButton("Graph: by institution")
        self.btn_chart_loc.clicked.connect(self.show_loc_chart)
        self.btn_chart_loc.setEnabled(False)
        top.addWidget(self.btn_chart_check)
        top.addWidget(self.btn_chart_loc)
        top.addStretch(1)
        top.addWidget(QLabel("Min parent age:")); top.addWidget(self.spin_minage)
        self.btn_minage_show = QPushButton("Show")
        self.btn_minage_show.setToolTip(
            "Filter records to offspring whose parent was under this "
            "age at the birth")
        self.btn_minage_show.clicked.connect(self.show_too_young)
        top.addWidget(self.btn_minage_show)
        top.addWidget(QLabel("Max living age:")); top.addWidget(self.spin_maxage)
        self.btn_maxage_show = QPushButton("Show")
        self.btn_maxage_show.setToolTip(
            "Filter records to living animals older than this")
        self.btn_maxage_show.clicked.connect(self.show_old_living)
        top.addWidget(self.btn_maxage_show)
        top.addWidget(self.filter)

        self.metrics_box = QGroupBox("Data quality (PMx-style)")
        self.metrics_grid = QGridLayout(self.metrics_box)
        self.metrics_grid.setHorizontalSpacing(24)

        self.issues_tbl = QTableWidget(0, 4)
        self.issues_tbl.setHorizontalHeaderLabels(
            ["Severity", "Rule", "Animal", "Message"])
        self.issues_tbl.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.Stretch)
        self.issues_tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.issues_tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.issues_tbl.itemSelectionChanged.connect(self.jump_to_animal)

        self.animals_tbl = QTableWidget(0, 0)
        self.animals_tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.animals_tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.animals_tbl.customContextMenuRequested.connect(
            self._records_menu)

        right = QVBoxLayout()
        right.addWidget(QLabel("Issues (click to locate the record)"))
        right.addWidget(self.issues_tbl)

        split = QSplitter(Qt.Vertical)
        issues_w = QWidget(); issues_w.setLayout(right)
        split.addWidget(issues_w)
        animals_wrap = QVBoxLayout()
        self.records_lbl = QLabel("Records (rows with issues shaded)")
        self.records_lbl.setTextInteractionFlags(
            Qt.TextBrowserInteraction)
        self.records_lbl.linkActivated.connect(
            lambda _l: self._clear_filter())
        animals_wrap.addWidget(self.records_lbl)
        animals_wrap.addWidget(self.animals_tbl)
        animals_w = QWidget(); animals_w.setLayout(animals_wrap)
        split.addWidget(animals_w)
        split.setSizes([350, 450])

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.metrics_box)
        lay.addWidget(split, 1)

    # ------------------------------------------------------------------
    def on_studbook_loaded(self):
        self.issues = []
        self._record_filter = None
        self.fill_animals()
        self.fill_metrics()
        self.fill_issues()
        self.run()

    def run(self):
        sb = self.mw.sb
        if not sb:
            return
        self.issues = run_checks(sb, {
            "min_parent_age_days": self.spin_minage.value(),
            "max_living_age_years": self.spin_maxage.value(),
        })
        self.fill_issues()
        self.fill_animals()
        self.btn_chart_check.setEnabled(bool(self.issues))
        self.btn_chart_loc.setEnabled(bool(self.issues))
        counts = {}
        for i in self.issues:
            counts[i.level] = counts.get(i.level, 0) + 1
        self.mw.statusBar().showMessage(
            f"{len(self.issues)} issues — "
            f"{counts.get(IssueLevel.ERROR, 0)} errors, "
            f"{counts.get(IssueLevel.WARNING, 0)} warnings, "
            f"{counts.get(IssueLevel.INFO, 0)} info")

    def _check_chart(self):
        sev = Counter((i.level.value, i.rule) for i in self.issues)
        top = sev.most_common(15)
        cats = [r for (_, r), _ in top]
        return bar_chart(
            "Issues per check", cats,
            [("Errors", [n if lv == "Error" else 0
                         for (lv, _), n in top], ERR),
             ("Warnings", [n if lv == "Warning" else 0
                           for (lv, _), n in top], WARN),
             ("Info", [n if lv == "Info" else 0
                       for (lv, _), n in top], INFO)],
            "issues")

    def _location_chart(self):
        sb = self.mw.sb
        loc = Counter()
        for i in self.issues:
            a = sb.by_id.get(i.animal_id)
            l = (a.location or "") if a else ""
            loc["" if is_placeholder_location(l) else l
                or "no location"] += 1
        top = loc.most_common(15)
        return bar_chart(
            "Issues per institution", [l for l, _ in top],
            [("issues", [n for _, n in top], None)], "issues")

    def show_check_chart(self):
        if self.issues:
            chart_modal(self, self._check_chart(), "Issues per check")

    def show_loc_chart(self):
        if self.issues:
            chart_modal(self, self._location_chart(),
                        "Issues per institution")

    def fill_metrics(self):
        while self.metrics_grid.count():
            it = self.metrics_grid.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        if not self.mw.sb:
            return
        metrics = quality_metrics(self.mw.sb)
        filts = self._record_filters()
        half = (len(metrics) + 1) // 2      # two columns of name/value pairs
        for i, (name, val) in enumerate(metrics):
            col = 0 if i < half else 1
            row = i % half
            if name in filts:
                n = QLabel(f'<a href="{name}">{name}</a>:')
                n.setTextInteractionFlags(Qt.TextBrowserInteraction)
                n.setToolTip(f"Click to show {filts[name][0]} below")
                n.linkActivated.connect(self._apply_record_filter)
            else:
                n = QLabel(name + ":")
            v = QLabel(val)
            v.setWordWrap(True)
            self.metrics_grid.addWidget(n, row, col * 2)
            self.metrics_grid.addWidget(v, row, col * 2 + 1)

    def fill_issues(self):
        self.issues_tbl.setRowCount(0)
        mode = self.filter.currentIndex()
        rows = [i for i in self.issues
                if mode == 0
                or (mode == 1 and i.level == IssueLevel.ERROR)
                or (mode == 2 and i.level != IssueLevel.INFO)
                or (mode == 3 and i.level == IssueLevel.INFO)]
        self._filtered = rows
        self.issues_tbl.setRowCount(len(rows))
        for r, iss in enumerate(rows):
            for c, v in enumerate(
                    [iss.level.value, iss.rule, iss.animal_id, iss.message]):
                item = QTableWidgetItem(str(v))
                item.setBackground(LEVEL_COLOR[iss.level])
                self.issues_tbl.setItem(r, c, item)

    def _record_filters(self) -> dict:
        """{metric name: (subset description, predicate)} — which birds
        each data-quality metric points at. Completeness metrics show
        the *gap* cohort, since that's what needs attention."""
        def real(a):
            return not is_pseudo_id(a.id)

        def pseudo_side(a):
            s, d = classify_parent(a.sire), classify_parent(a.dam)
            return (s != "id" or d != "id") \
                and (s != "wild" or d != "wild")

        def both_unknown(a):
            return pseudo_side(a) and classify_parent(a.sire) != "id" \
                and classify_parent(a.dam) != "id"

        def est(a):
            return bool(
                a.birth_est or a.death_est
                or (a.extras.get("BirthEst") or "").strip().lower()
                not in ("", "none")
                or (a.extras.get("ExitEst") or "").strip().lower()
                not in ("", "none"))

        return {
            "Animals (total / living)":
                ("all records", real),
            "Pseudo-records (MULT/GROUP rows, not animals)":
                ("MULT/GROUP pseudo-records",
                 lambda a: is_pseudo_id(a.id)),
            "Known-sex records":
                ("records without a known sex",
                 lambda a: real(a) and a.sex[0] not in KNOWN_SEX_CODES),
            "Pedigree complete 1/2/3 gen":
                ("records missing a concrete parent",
                 lambda a: real(a) and (classify_parent(a.sire) != "id"
                                        or classify_parent(a.dam)
                                        != "id")),
            "Pseudo-founders — both parents unknown":
                ("both-parents-unknown records", lambda a:
                    real(a) and both_unknown(a)),
            "Pseudo-founders — one parent known, other unknown":
                ("one-parent-known records", lambda a:
                    real(a) and pseudo_side(a) and not both_unknown(a)),
            "Animals with at least one WILD-coded parent":
                ("WILD-parented records", lambda a:
                    real(a) and "wild" in (classify_parent(a.sire),
                                           classify_parent(a.dam))),
            "Estimated dates":
                ("estimated-date records", lambda a: real(a) and est(a)),
            "Missing/unparseable birth dates":
                ("records with no usable birth date",
                 lambda a: real(a) and not a.birth),
            "Dead with no death date":
                ("dead-without-date records",
                 lambda a: real(a) and a.dead and not a.death),
            "Missing Local ID":
                ("records missing a LocalID",
                 lambda a: real(a) and not a.local_id),
            "Records with MULT parents":
                ("MULT-parent records", lambda a:
                    real(a) and "mult" in (classify_parent(a.sire),
                                           classify_parent(a.dam))),
        }

    def _apply_record_filter(self, metric_name):
        filts = self._record_filters()
        if metric_name in filts:
            self._record_filter = filts[metric_name]
            self.fill_animals()

    def _clear_filter(self):
        self._record_filter = None
        self.fill_animals()

    def show_too_young(self):
        sb = self.mw.sb
        if not sb:
            return
        days = self.spin_minage.value()
        minage = dt.timedelta(days=days)

        def too_young(a):
            if not a.birth:
                return False
            return any(p.birth and a.birth - p.birth < minage
                       for _, p in sb.resolve_parent_ids(a))

        self._record_filter = (f"parents under {days} days at birth",
                               too_young)
        self.fill_animals()

    def show_old_living(self):
        years = self.spin_maxage.value()
        today = dt.date.today()

        def old(a):
            return (a.birth and not a.dead and not a.death
                    and (today - a.birth).days > years * 365.25)

        self._record_filter = (f"living animals over {years} years",
                               old)
        self.fill_animals()

    def fill_animals(self):
        sb = self.mw.sb
        self.animals_tbl.setRowCount(0)
        self.animals_tbl.setColumnCount(0)
        self._row_animals = []
        if not sb:
            self.records_lbl.setText(
                "Records (rows with issues shaded)")
            return
        cols = sb.columns or ["StudbookID"]
        self.animals_tbl.setColumnCount(len(cols))
        self.animals_tbl.setHorizontalHeaderLabels(cols)
        worst = {}
        rank = {IssueLevel.ERROR: 0, IssueLevel.WARNING: 1, IssueLevel.INFO: 2}
        for iss in self.issues:
            if iss.animal_id not in worst or \
                    rank[iss.level] < rank[worst[iss.animal_id]]:
                worst[iss.animal_id] = iss.level
        pred = self._record_filter[1] if self._record_filter else None
        rows = [a for a in sb.animals if pred is None or pred(a)]
        self._row_animals = rows
        self.animals_tbl.setRowCount(len(rows))
        for r, a in enumerate(rows):
            color = LEVEL_COLOR.get(worst.get(a.id))
            for c, col in enumerate(cols):
                v = sex_label(a.sex_raw) if col == "Sex" \
                    else a.display(col)
                item = QTableWidgetItem(v)
                if color:
                    item.setBackground(color)
                self.animals_tbl.setItem(r, c, item)
        if self._record_filter:
            self.records_lbl.setText(
                f"Records — {self._record_filter[0]}: "
                f"{len(rows)} shown "
                f"[<a href='clear'>show all</a>]")
        else:
            self.records_lbl.setText(
                "Records (rows with issues shaded)")

    def _copy(self, text, what):
        QApplication.clipboard().setText(text)
        self.mw.statusBar().showMessage(f"Copied {what}")

    def _records_menu_actions(self, item):
        head = self.animals_tbl.horizontalHeaderItem(item.column())
        colname = head.text() if head else ""
        a = self._row_animals[item.row()] \
            if item.row() < len(self._row_animals) else None
        acts = []
        if item.text() and colname.upper() != "GAN":
            acts.append(
                (f"Copy {colname or 'value'}",
                 lambda v=item.text(): self._copy(v, "value")))
        gan = (a.gan or "").strip() if a else ""
        if colname.upper() == "GAN" and item.text():
            gan = item.text()
        if gan:
            acts.append(
                (f"Copy GAN '{gan}'",
                 lambda g=gan: self._copy(g, "GAN")))
        return acts

    def _records_menu(self, pos):
        item = self.animals_tbl.itemAt(pos)
        if item is None:
            return
        acts = self._records_menu_actions(item)
        if not acts:
            return
        menu = QMenu(self)
        for text, cb in acts:
            menu.addAction(text, cb)
        menu.exec(self.animals_tbl.viewport().mapToGlobal(pos))

    def jump_to_animal(self):
        row = self.issues_tbl.currentRow()
        if row < 0 or not self.mw.sb:
            return
        iss = self._filtered[row]
        for r, a in enumerate(self._row_animals):
            if a.id == iss.animal_id:
                self.animals_tbl.selectRow(r)
                self.animals_tbl.scrollToItem(
                    self.animals_tbl.item(r, 0),
                    QTableWidget.PositionAtCenter)
                return
        self.mw.statusBar().showMessage(
            "Record is outside the current filter — "
            "click 'show all' to see it")

    def export_csv(self):
        if not self.issues:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export issue report", "issues.csv", "CSV files (*.csv)")
        if not path:
            return
        import csv
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Severity", "Rule", "AnimalID", "Field", "Message"])
            for i in self.issues:
                w.writerow([i.level.value, i.rule, i.animal_id, i.field,
                            i.message])
        self.mw.statusBar().showMessage(f"Report written to {path}")
