"""Module F — accommodation units, reservations, deterministic
space scenario runs."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton,
                               QSpinBox, QTableWidget,
                               QTableWidgetItem, QTextBrowser,
                               QVBoxLayout, QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import model as M
from ht_prog import space as sp


class SpaceTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        for text, fn in (("Add unit…", self._unit),
                         ("Add reservation…", self._res),
                         ("Run scenario…", self._scenario)):
            b = QPushButton(text); b.clicked.connect(fn)
            top.addWidget(b)
        top.addWidget(help_btn(
            self, "Space — what this tab is for",
            "Real holding capacity, per institution.\n\n"
            "A UNIT is a named space — 'aviary 3', 'barn B' — with "
            "a capacity, sex/age limits, and whether it can hold a "
            "pair. A RESERVATION parks animals against a unit for a "
            "planned holding, pairing, offspring or quarantine "
            "period.\n\n"
            "'Run scenario' projects head-counts forward under the "
            "current plan and flags which institutions run out of "
            "room.\n\n"
            "Two rules worth knowing: a free slot only satisfies a "
            "pairing if the unit can actually hold a pair — and "
            "capacity you don't know stays 'unknown', it is never "
            "guessed."))
        top.addStretch(1)
        lay.addLayout(top)
        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels(
            ["Unit", "Institution", "Category", "Capacity", "Pair?",
             "Usable", "Reserved"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(self.tbl)
        self.result = QTextBrowser()
        self.result.setMaximumHeight(220)
        lay.addWidget(self.result)
        note = QLabel("Capacity is never just a head-count: a free slot "
                      "does not satisfy a pairing unless the unit can "
                      "hold a pair/group. Unknown capacity stays "
                      "unknown.")
        note.setWordWrap(True); note.setStyleSheet("color:#666;")
        lay.addWidget(note)

    def refresh(self):
        p = self.app.prog
        occ = sp.occupancy(p)
        self.tbl.setRowCount(len(p.units))
        for r, u in enumerate(p.units):
            vals = [u.label, u.institution, u.category,
                    ("unknown" if u.capacity is None
                     else str(u.capacity)),
                    "yes" if u.group_ok else "no",
                    f"{u.usable_from or '?'}→{u.usable_to or '?'}",
                    str(occ.get(u.id, 0))]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if u.capacity is None:
                    it.setForeground(Qt.darkYellow)
                self.tbl.setItem(r, c, it)
        self.tbl.resizeColumnsToContents()

    def _unit(self):
        from ht_gen.eep.wizards import UnitWizard
        if UnitWizard(self.app, self).exec():
            self.refresh()

    def _res(self):
        from ht_gen.eep.wizards import ResvWizard
        if ResvWizard(self.app, self).exec():
            self.refresh()

    def _scenario(self):
        if self.app.res is None:
            return
        dlg = _ScenDialog(self.app, self)
        if not dlg.exec():
            return
        spec = getattr(dlg, "spec", None)
        if spec is None:
            return
        try:
            run = sp.run_scenario(self.app.prog, self.app.res, spec)
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot run", str(ex))
            return
        self.app.mark_dirty()
        r = run.result
        lines = [f"<b>{spec.name}</b> — {r['horizon']}y · "
                 f"{r['output_level']} output · births "
                 f"{r['births_per_year']}/yr · survival "
                 f"{r['survival']}"]
        for y in r["years"]:
            heads = ", ".join(f"{k}:{v}" for k, v in
                              sorted(y["heads"].items()))
            lines.append(f"{y['year']}: {heads} · expected new "
                         f"{y['expected_new']}")
        for p_ in r["pressure"]:
            cap = p_["capacity"]
            lines.append(
                f"{p_['institution']}: {p_['heads']} head(s), "
                f"{p_['reserved']} reserved / "
                f"{'capacity unknown' if cap is None else str(cap) + ' places'}"
                + (f" — {p_['note']}" if p_["note"] else ""))
        if r["shortages"]:
            lines.append("<b style='color:#b03030'>Shortages: "
                         + "; ".join(x["institution"]
                                     for x in r["shortages"]) + "</b>")
        lines.append(f"<small>{r['note']}</small>")
        self.result.setHtml("<br>".join(lines))


class _ScenDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.spec = None
        self.setWindowTitle("Space & breeding scenario")
        form = QFormLayout(self)
        self.ed_name = QLineEdit("baseline")
        self.cb_hor = QComboBox()
        self.cb_hor.addItems(["1", "5", "10", "custom"])
        self.ed_hor = QLineEdit(); self.ed_hor.setPlaceholderText(
            "custom years")
        self.cb_lvl = QComboBox()
        self.cb_lvl.addItems(["baseline", "lower", "higher"])
        self.spin_births = QDoubleSpinBox()
        self.spin_births.setRange(0, 100); self.spin_births.setValue(2)
        self.spin_surv = QDoubleSpinBox()
        self.spin_surv.setRange(0, 1); self.spin_surv.setValue(1.0)
        self.spin_surv.setSingleStep(0.05)
        self.ed_moves = QLineEdit()
        self.ed_moves.setPlaceholderText(
            "moves: animal:to:YYYY,comma-separated")
        form.addRow("Name:", self.ed_name)
        form.addRow("Horizon:", self.cb_hor)
        form.addRow("Custom:", self.ed_hor)
        form.addRow("Output:", self.cb_lvl)
        form.addRow("Births/yr:", self.spin_births)
        form.addRow("Offspring survival:", self.spin_surv)
        form.addRow("Moves:", self.ed_moves)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _ok(self):
        hor = self.cb_hor.currentText()
        if hor == "custom":
            try:
                hor = int(self.ed_hor.text())
            except ValueError:
                QMessageBox.warning(self, "Horizon",
                                    "custom horizon needs years")
                return
        moves = []
        for part in self.ed_moves.text().split(","):
            bits = [b.strip() for b in part.split(":")]
            if len(bits) >= 3:
                moves.append({"animal": bits[0], "from": "",
                              "to": bits[1], "when": bits[2]})
        s = M.ScenarioSpec(
            id=self.app.prog.new_id("scn"),
            cycle_id=self.app.current_cycle() or "",
            name=self.ed_name.text().strip() or "scenario",
            horizon_years=int(hor), births_per_year=self.spin_births.value(),
            survival=self.spin_surv.value(),
            output_level=self.cb_lvl.currentText(), moves=moves,
            assumptions={"births": "expected value, fractional",
                         "survival": "applied to each year's output"})
        self.app.prog.scenarios.append(s)
        self.app.prog.log("local", "create", "ScenarioSpec", s.id,
                          s.name)
        self.spec = s
        self.accept()
