"""Programme & cycle setup (spec 1.1, 2.2): programme facts, species
assumptions (explicitly unset until entered), actors and roles,
institutions, objectives, and the current recommendation cycle."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox,
                               QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from ht_gen.eep.helpbtn import help_btn
from ht_prog import model as M
from ht_prog.store import now_iso


class SetupTab(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        inner = QWidget(); form = QFormLayout(inner)
        scroll.setWidget(inner)
        lay.addWidget(scroll)

        self.ed_name = QLineEdit(); self.ed_taxon = QLineEdit()
        self.ed_coord = QLineEdit(); self.ed_ltmp = QLineEdit()
        self.ed_ltmpv = QLineEdit(); self.ed_policy = QLineEdit()
        form.addRow("Programme name:", self.ed_name)
        form.addRow("Taxon:", self.ed_taxon)
        form.addRow("Coordinator:", self.ed_coord)
        form.addRow("LTMP reference:", self.ed_ltmp)
        form.addRow("LTMP version:", self.ed_ltmpv)
        form.addRow("Approval arrangements:", self.ed_policy)

        form.addRow(QLabel("Species assumptions — left blank they stay "
                           "visible as UNSET and block dependent "
                           "calculations"))
        self.ed_bsys = QComboBox()
        self.ed_bsys.addItems(["", "pair", "group", "mixed"])
        self.ed_bsys.setEditable(True)
        self.ed_ages = QLineEdit()
        self.ed_ages.setPlaceholderText("breeding age range, e.g. 3-30")
        self.ed_season = QLineEdit()
        self.ed_brood = QLineEdit()
        self.ed_brood.setPlaceholderText("expected brood/litter size")
        self.ed_indep = QLineEdit()
        self.ed_indep.setPlaceholderText("independence age, years")
        form.addRow("Breeding system:", self.ed_bsys)
        form.addRow("Breeding ages:", self.ed_ages)
        form.addRow("Season:", self.ed_season)
        form.addRow("Brood size:", self.ed_brood)
        form.addRow("Independence age:", self.ed_indep)
        self.lbl_missing = QLabel("")
        self.lbl_missing.setStyleSheet("color:#a06000;")
        form.addRow("", self.lbl_missing)

        form.addRow(QLabel("Projection alarms — the stochastic "
                           "projection raises attention items when "
                           "its median band crosses a threshold "
                           "(blank = use default / disable)"))
        self.ed_gd_min = QLineEdit()
        self.ed_gd_min.setPlaceholderText("gene diversity floor, "
                                          "default 0.90")
        self.ed_n_min = QLineEdit()
        self.ed_n_min.setPlaceholderText("median population floor, "
                                         "default 50")
        self.ed_f_max = QLineEdit()
        self.ed_f_max.setPlaceholderText("mean inbreeding ceiling "
                                         "(blank = no alarm)")
        form.addRow("GD floor:", self.ed_gd_min)
        form.addRow("N floor:", self.ed_n_min)
        form.addRow("F ceiling:", self.ed_f_max)

        form.addRow(QLabel("Actors & roles — approvals are only "
                           "recordable by configured approvers"))
        self.actors = QListWidget()
        self.actors.setMaximumHeight(90)
        row = QHBoxLayout()
        self.ed_actor = QLineEdit(); self.ed_actor.setPlaceholderText("name")
        self.cb_role = QComboBox()
        self.cb_role.addItems([r.value for r in M.Role])
        btn_add_actor = QPushButton("Add actor")
        btn_add_actor.clicked.connect(self._add_actor)
        btn_del_actor = QPushButton("Remove")
        btn_del_actor.clicked.connect(self._del_actor)
        row.addWidget(self.ed_actor); row.addWidget(self.cb_role)
        row.addWidget(btn_add_actor); row.addWidget(btn_del_actor)
        rw = QWidget(); rw.setLayout(row)
        form.addRow(rw)
        form.addRow(self.actors)

        row2 = QHBoxLayout()
        btn_wiz = QPushButton("Setup wizard…")
        btn_wiz.clicked.connect(self._wizard)
        btn_inst = QPushButton("Institutions…")
        btn_inst.clicked.connect(self._institutions)
        btn_obj = QPushButton("Objectives…")
        btn_obj.clicked.connect(self._objectives)
        btn_save = QPushButton("Save programme")
        btn_save.clicked.connect(self._save)
        row2.addWidget(btn_wiz); row2.addWidget(btn_inst)
        row2.addWidget(btn_obj)
        row2.addWidget(help_btn(
            self, "Programme setup — what this tab is for",
            "The programme's identity card and ground rules.\n\n"
            "FACTS (name, coordinator, LTMP reference) appear on "
            "every pack and report.\n\n"
            "SPECIES ASSUMPTIONS gate biology-dependent "
            "calculations — left blank they stay 'UNSET' and "
            "block rather than guess.\n\n"
            "ACTORS & ROLES decide whose name can approve "
            "recommendations.\n\n"
            "INSTITUTIONS is the participating-collections list — "
            "auto-filled from the studbook, contact details added "
            "by hand.\n\n"
            "OBJECTIVES record the LTMP targets. The CYCLE frames "
            "each round of recommendations.\n\n"
            "The Setup wizard walks the same fields in order."))
        row2.addStretch(1); row2.addWidget(btn_save)
        rw2 = QWidget(); rw2.setLayout(row2)
        form.addRow(rw2)

        form.addRow(QLabel("Recommendation cycle"))
        self.cb_cycle = QComboBox()
        self.ed_cycle = QLineEdit()
        self.ed_cycle.setPlaceholderText("new cycle name, e.g. "
                                         "2026 recommendations")
        self.ed_census = QLineEdit()
        self.ed_census.setPlaceholderText("census date YYYY-MM-DD")
        self.ed_period = QLineEdit()
        self.ed_period.setPlaceholderText("period YYYY-MM-DD to "
                                          "YYYY-MM-DD")
        row3 = QHBoxLayout()
        btn_new = QPushButton("New cycle"); btn_new.clicked.connect(self._new_cycle)
        row3.addWidget(self.ed_cycle); row3.addWidget(btn_new)
        rw3 = QWidget(); rw3.setLayout(row3)
        form.addRow("Cycles:", self.cb_cycle)
        form.addRow("New:", rw3)
        form.addRow("Census date:", self.ed_census)
        form.addRow("Period:", self.ed_period)
        btn_cyc = QPushButton("Save cycle")
        btn_cyc.clicked.connect(self._save_cycle)
        form.addRow("", btn_cyc)

    # ------------------------------------------------------------------
    def refresh(self):
        p = self.app.prog.programme
        self.ed_name.setText(p.name); self.ed_taxon.setText(p.taxon)
        self.ed_coord.setText(p.coordinator); self.ed_ltmp.setText(p.ltmp_ref)
        self.ed_ltmpv.setText(p.ltmp_version)
        self.ed_policy.setText(p.approval_policy)
        a = p.assumptions
        self.ed_bsys.setCurrentText(a.breeding_system or "")
        self.ed_ages.setText(
            f"{a.breeding_age_lo:g}-{a.breeding_age_hi:g}"
            if a.breeding_age_lo is not None
            and a.breeding_age_hi is not None else "")
        self.ed_season.setText(a.season)
        self.ed_brood.setText("" if a.brood_size is None
                              else f"{a.brood_size:g}")
        self.ed_indep.setText("" if a.independence_age is None
                              else f"{a.independence_age:g}")
        miss = a.missing()
        self.lbl_missing.setText(
            "UNSET: " + ", ".join(miss) if miss else "")
        from ht_prog import alarms as al
        t = al.thresholds(self.app.prog)
        self.ed_gd_min.setText("" if t["gd_min"] is None
                               else f"{t['gd_min']:g}")
        self.ed_n_min.setText("" if t["n_min"] is None
                              else f"{t['n_min']:g}")
        self.ed_f_max.setText("" if t["f_max"] is None
                              else f"{t['f_max']:g}")
        self.actors.clear()
        self.actors.addItems(
            f"{k} — {v}" for k, v in p.actors.items())
        self.cb_cycle.clear()
        self.cb_cycle.addItems(
            [f"{c.name} ({c.status})" for c in self.app.prog.cycles])
        cur = self.app.current_cycle()
        if cur:
            for i, c in enumerate(self.app.prog.cycles):
                if c.id == cur:
                    self.cb_cycle.setCurrentIndex(i)
                    self.ed_census.setText(c.census_date)
                    self.ed_period.setText(
                        f"{c.period_start} to {c.period_end}")

    # ------------------------------------------------------------------
    def _add_actor(self):
        name = self.ed_actor.text().strip()
        if not name:
            return
        self.app.prog.programme.actors[name] = self.cb_role.currentText()
        self.app.prog.log(name, "config", "Actor", name,
                          self.cb_role.currentText())
        self.refresh()

    def _del_actor(self):
        row = self.actors.currentRow()
        keys = list(self.app.prog.programme.actors)
        if 0 <= row < len(keys):
            del self.app.prog.programme.actors[keys[row]]
            self.refresh()

    def _wizard(self):
        from ht_gen.eep.wizards import SetupWizard
        if SetupWizard(self.app, self).exec():
            self.refresh()

    def _institutions(self):
        if self.app.sb:
            self.app.prog.sync_institutions(self.app.sb)
        dlg = _InstDialog(self.app.prog, self)
        dlg.exec()
        self.refresh()

    def _objectives(self):
        dlg = _ObjDialog(self.app.prog, self,
                         sb=self.app.sb, res=self.app.res)
        dlg.exec()
        self.refresh()

    def _save(self):
        p = self.app.prog.programme
        if not p.id:
            p.id = self.app.prog.new_id("prog")
            p.created = now_iso()
        p.name = self.ed_name.text().strip()
        p.taxon = self.ed_taxon.text().strip()
        p.coordinator = self.ed_coord.text().strip()
        p.ltmp_ref = self.ed_ltmp.text().strip()
        p.ltmp_version = self.ed_ltmpv.text().strip()
        p.approval_policy = self.ed_policy.text().strip()
        a = p.assumptions
        a.breeding_system = self.ed_bsys.currentText().strip()
        rng = self.ed_ages.text().replace("–", "-").split("-")
        try:
            a.breeding_age_lo = float(rng[0]) if rng[0].strip() else None
            a.breeding_age_hi = float(rng[1]) if len(rng) > 1 \
                and rng[1].strip() else None
        except ValueError:
            a.breeding_age_lo = a.breeding_age_hi = None
        a.season = self.ed_season.text().strip()
        try:
            a.brood_size = float(self.ed_brood.text())
        except ValueError:
            a.brood_size = None
        try:
            a.independence_age = float(self.ed_indep.text())
        except ValueError:
            a.independence_age = None
        p.updated = now_iso()
        from ht_prog import alarms as al
        def _thr(txt, dflt):
            txt = txt.strip()
            if not txt:
                return dflt
            try:
                return float(txt)
            except ValueError:
                return dflt
        cur = al.thresholds(self.app.prog)
        new = {"gd_min": _thr(self.ed_gd_min.text(), cur["gd_min"]),
               "n_min": _thr(self.ed_n_min.text(), cur["n_min"]),
               "f_max": _thr(self.ed_f_max.text(), None)}
        if new != {k: cur[k] for k in new}:
            for k, v in new.items():
                al.set_threshold(self.app.prog, k, v)
        self.app.prog.log("local", "config", "Programme", p.id,
                          p.name)
        self.app.mark_dirty()
        self.refresh()

    def _new_cycle(self):
        name = self.ed_cycle.text().strip()
        if not name:
            return
        c = M.Cycle(id=self.app.prog.new_id("cyc"), name=name,
                    census_date=self.ed_census.text().strip(),
                    created=now_iso())
        per = self.ed_period.text().replace("to", "-").split("-")
        store = self.app.prog
        store.cycles.append(c)
        store.log("local", "create", "Cycle", c.id, name)
        self.app.set_cycle(c.id)
        self.app.mark_dirty()
        self.refresh()

    def _save_cycle(self):
        c = self.app.prog.cycle(self.app.current_cycle())
        if not c:
            return
        c.census_date = self.ed_census.text().strip()
        per = self.ed_period.text().split("to")
        if len(per) == 2:
            c.period_start, c.period_end = per[0].strip(), per[1].strip()
        self.app.prog.log("local", "config", "Cycle", c.id)
        self.app.mark_dirty()
        self.refresh()


class _InstDialog(QDialog):
    def __init__(self, prog, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Participating institutions")
        self.prog = prog
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        lay.addWidget(self.list)
        form = QFormLayout()
        self.ed_code = QLineEdit(); self.ed_name = QLineEdit()
        self.ed_contact = QLineEdit(); self.ed_email = QLineEdit()
        form.addRow("Code (ZIMS):", self.ed_code)
        form.addRow("Name:", self.ed_name)
        form.addRow("Contact:", self.ed_contact)
        form.addRow("Email:", self.ed_email)
        btn = QPushButton("Add institution")
        btn.clicked.connect(self._add)
        form.addRow("", btn)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self._reload()

    def _reload(self):
        self.list.clear()
        for i in self.prog.programme.institutions:
            label = i.code
            if i.name:
                label += f" — {i.name}"
            if i.contact_email:
                label += f" <{i.contact_email}>"
            self.list.addItem(label)

    def _add(self):
        code = self.ed_code.text().strip()
        if not code:
            return
        i = M.Institution(id=self.prog.new_id("inst"), code=code,
                          name=self.ed_name.text().strip(),
                          contact_name=self.ed_contact.text().strip(),
                          contact_email=self.ed_email.text().strip())
        self.prog.programme.institutions.append(i)
        self.prog.log("local", "create", "Institution", i.id, code)
        self._reload()


class _ObjDialog(QDialog):
    def __init__(self, prog, parent=None, sb=None, res=None):
        super().__init__(parent)
        self.setWindowTitle("Programme objectives")
        self.prog, self.sb, self.res = prog, sb, res
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        self.list = QListWidget(); lay.addWidget(self.list)
        form = QFormLayout()
        self.ed_text = QLineEdit()
        self.cb_kind = QComboBox()
        self.cb_kind.addItems(
            ["demographic", "genetic", "capacity", "other"])
        self.ed_unit = QLineEdit()
        self.ed_base = QLineEdit(); self.ed_tgt = QLineEdit()
        self.ed_date = QLineEdit(); self.ed_src = QLineEdit()
        form.addRow("Objective:", self.ed_text)
        form.addRow("Kind:", self.cb_kind)
        form.addRow("Unit:", self.ed_unit)
        form.addRow("Baseline:", self.ed_base)
        form.addRow("Target:", self.ed_tgt)
        form.addRow("Target date:", self.ed_date)
        form.addRow("Source (LTMP ref etc.):", self.ed_src)
        btn = QPushButton("Add objective"); btn.clicked.connect(self._add)
        form.addRow("", btn)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject); bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self._reload()

    def _reload(self):
        self.list.clear()
        from ht_prog import objectives as objmod
        live = {x["id"]: x
                for x in objmod.evaluate(self.prog, self.sb, self.res)}
        for o in self.prog.programme.objectives:
            stat = live.get(o.id)
            tail = f"  ⟶  {stat['status']}: {stat['detail']}" \
                if stat else ""
            self.list.addItem(f"[{o.kind}] {o.text} "
                              f"({o.baseline}->{o.target} {o.unit})"
                              f"{tail}")

    def _add(self):
        text = self.ed_text.text().strip()
        if not text:
            return

        def f(x):
            try:
                return float(x)
            except (ValueError, TypeError):
                return None
        o = M.Objective(id=self.prog.new_id("obj"), text=text,
                        kind=self.cb_kind.currentText(),
                        unit=self.ed_unit.text().strip(),
                        baseline=f(self.ed_base.text()),
                        target=f(self.ed_tgt.text()),
                        target_date=self.ed_date.text().strip(),
                        source=self.ed_src.text().strip())
        self.prog.programme.objectives.append(o)
        self.prog.log("local", "create", "Objective", o.id, text)
        self._reload()
