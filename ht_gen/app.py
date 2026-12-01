"""Pedigree Genetics — GUI for kinship / inbreeding / GD analysis."""
from __future__ import annotations

import datetime as dt
import os
import sys

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QAction, QColor, QTextDocument
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,
                               QDialog, QDialogButtonBox, QFileDialog,
                               QGridLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QScrollArea,
                               QDoubleSpinBox, QSpinBox, QTableWidget,
                               QTableWidgetItem,
                               QTabWidget, QTextBrowser, QVBoxLayout,
                               QWidget)

from ht_qc.app import STYLESHEET
from ht_qc.charts import (PSEUDO, WILD, age_pyramid, bar_chart,
                           chart_modal, histogram, line_chart)
from ht_qc.models import FEMALE_CODES, MALE_CODES
from ht_qc.parsers import load_studbook
from ht_ai.briefing import gen_briefing
from ht_ai.report_tab import ReportTab
from ht_qc.build_info import (VERSION as _VERSION,
                               ENGINE_BUILD as _BUILD_ID)
from ht_prog.store import ProgrammeStore
from . import genetics as g

HI_F = QColor(255, 205, 205)
MED_F = QColor(255, 235, 190)


def _tbl(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSortingEnabled(True)
    t.horizontalHeader().setSectionResizeMode(
        len(headers) - 1, QHeaderView.Stretch)
    return t


def _help(parent, title, text):
    """Small round '?' button that opens a plain-English explainer."""
    b = QPushButton("?")
    b.setFixedSize(20, 20)
    b.setStyleSheet(
        "QPushButton{border-radius:10px;border:1px solid #9ab;"
        "background:#eaf1f5;color:#264d66;font-weight:bold;padding:0}"
        "QPushButton:hover{background:#d7e6ef}")
    b.setToolTip(title)
    b.clicked.connect(lambda: QMessageBox.information(
        parent, title, text))
    return b


def _num(x):
    it = QTableWidgetItem()
    it.setData(Qt.DisplayRole, x)
    return it


def _mk_reading(mk: float, mean_mk: float) -> str:
    """Plain-English reading of an animal's MK vs the living mean."""
    if mean_mk <= 0:
        return ""
    if mk < 0.9 * mean_mk:
        return "under-represented — priority breeder"
    if mk > 1.1 * mean_mk:
        return "over-represented lineage"
    return "about average"


def _contrib_reading(pct: float, wild: bool) -> str:
    """Plain-English reading of a founder's gene-pool share."""
    if pct >= 10:
        return ("dominant contributor"
                + ("" if wild else " — verify not a mislinked record"))
    if pct >= 3:
        return "major contributor"
    if pct >= 1:
        return "moderate contributor"
    return "minor contributor"


CHARTS_GUIDE = """\
<h3>F distribution (inbreeding) — living animals</h3>
<p><b>What it shows:</b> how many living animals fall at each level of
inbreeding. F is the probability that the two gene copies an animal
carries at a locus came from the same ancestor — i.e. how related its
parents are.</p>
<p><b>Anchor values:</b> 0 = unrelated parents &middot; 0.0625 = first
cousins &middot; 0.125 = half-sib parents &middot; 0.25 = full-sib or
parent&times;offspring.</p>
<p><b>Good:</b> a tall bar at or near 0 — most animals are outbred.</p>
<p><b>Bad:</b> mass shifting right. Animals at &ge;0.125 are inbred
(amber in the Animals table), &ge;0.25 (red) risks inbreeding
depression — lower survival and fertility, recessive defects
surfacing. A second hump away from zero means a family or
sub-population is being bred within itself.</p>
<hr>
<h3>MK distribution (mean kinship) — living animals</h3>
<p><b>What it shows:</b> how related each living animal is, on average,
to every other living animal — how common its ancestry already is in
the population.</p>
<p><b>Left side (low MK):</b> under-represented lineages — these
animals carry genes few others have, so they are the
<b>priority breeders</b>: each of their offspring preserves rare
ancestry.</p>
<p><b>Right side (high MK):</b> over-represented lineages — their
genes are already widespread; breeding them again further skews the
gene pool.</p>
<p><b>Good:</b> many animals on the left — plenty of under-represented
options to breed from. <b>Bad:</b> almost everyone piled high —
a few lineages dominate and the rare ones have already been lost.</p>
<hr>
<h3>Age–sex pyramid — living animals</h3>
<p><b>What it shows:</b> the living population broken into age bands —
males (blue) to the left, females (pink) to the right, unknown sex in
grey.</p>
<p><b>Healthy:</b> a wide base of young animals tapering toward the
top — steady breeding with recruitment outpacing deaths.</p>
<p><b>Warning signs:</b> missing or thin young bands = breeding has
stalled and the population is aging — founders' genes can be lost as
they die; a bulge in middle ages = a past import or breeding pulse
without follow-through; lopsided sexes at breeding age = fewer pairing
options and a smaller effective population (Ne); grey unknown-sex
animals = a data gap worth chasing down with the holders.</p>
"""


def _gd_reading(cur: float, dbl: float) -> str:
    """Plain-English reading of projected GD and the 2x-Ne gain."""
    if cur >= 95:
        base = "low drift — healthy"
    elif cur >= 90:
        base = "moderate drift"
    elif cur >= 80:
        base = "high drift — diversity eroding"
    else:
        base = "severe drift — urgent action needed"
    gain = dbl - cur
    if gain >= 2:
        base += f"; 2x Ne retains +{gain:.1f}%"
    return base


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Pedigree Genetics — Horstmann Trust Toolkit")
        self.resize(1200, 780)
        self.sb = None
        self.res = None
        self.prog = ProgrammeStore()
        self._cycle_id = ""
        self._proj_path = None
        self._proj_dirty = False

        open_act = QAction("&Open studbook…", self)
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self.open_file)
        proj_open = QAction("Open proj&ect…", self)
        proj_open.setShortcut("Ctrl+Shift+O")
        proj_open.triggered.connect(self.open_project)
        save_act = QAction("&Save project", self)
        save_act.setShortcut("Ctrl+S")
        save_act.triggered.connect(self.save_project)
        save_as_act = QAction("Save project &as…", self)
        save_as_act.triggered.connect(self.save_project_as)
        quit_act = QAction("&Quit", self)
        quit_act.triggered.connect(self.close)
        m = self.menuBar().addMenu("&File")
        m.addAction(open_act); m.addSeparator()
        m.addAction(proj_open); m.addAction(save_act)
        m.addAction(save_as_act); m.addSeparator()
        m.addAction(quit_act)

        help_act = QAction("&Help, FAQ && support…", self)
        help_act.setShortcut("F1")
        help_act.triggered.connect(self.show_help)
        about_act = QAction("&About…", self)
        about_act.triggered.connect(self.about)
        hm = self.menuBar().addMenu("&Help")
        hm.addAction(help_act)
        hm.addAction(about_act)

        top = QHBoxLayout()
        self.btn_open = QPushButton("Open studbook…")
        self.btn_open.clicked.connect(self.open_file)
        self.btn_export = QPushButton("Export animals (CSV)…")
        self.btn_export.clicked.connect(self.export_csv)
        self.btn_export.setEnabled(False)
        self.lbl = QLabel("Open a .zims or .ped file to begin")
        top.addWidget(self.btn_open); top.addWidget(self.btn_export)
        top.addWidget(self.lbl, 1)

        self.metrics_box = QGroupBox("Population genetics (PMx-style)")
        self.metrics_grid = QGridLayout(self.metrics_box)
        self.metrics_grid.setHorizontalSpacing(24)

        self.tabs = QTabWidget()
        self._build_tabs()

        lay = QVBoxLayout()
        lay.addLayout(top)
        lay.addWidget(self.metrics_box)

        # --- founder-assumption row (PMx-style unknown parentage) ---
        fa = QHBoxLayout()
        fa.addWidget(QLabel("Unknown parents treated as:"))
        self.fa_mode = QComboBox()
        self.fa_mode.addItems(
            ["unrelated founders (default)",
             "related — pairwise phi", "inbred founders"])
        self.fa_mode.setToolTip(
            "PMx-style founder assumptions. Animals with unknown / "
            "wild / placeholder parents are founders of convenience. "
            "'related — phi' seeds every founder pair at the given "
            "kinship (an offspring of two founders is inbred at phi); "
            "'inbred founders' gives each founder inbreeding F. Both "
            "propagate through all descendants. Analyses computed "
            "with an assumption say so in the warnings.")
        self.fa_phi = QDoubleSpinBox()
        self.fa_phi.setRange(0.001, 0.49)
        self.fa_phi.setDecimals(3)
        self.fa_phi.setSingleStep(0.01)
        self.fa_phi.setValue(0.05)
        self.fa_phi.setPrefix("phi = ")
        self.fa_finb = QDoubleSpinBox()
        self.fa_finb.setRange(0.001, 0.9)
        self.fa_finb.setDecimals(3)
        self.fa_finb.setSingleStep(0.05)
        self.fa_finb.setValue(0.10)
        self.fa_finb.setPrefix("F = ")
        self.fa_phi.setVisible(False)
        self.fa_finb.setVisible(False)
        self.fa_mode.currentIndexChanged.connect(
            lambda _i: (self.fa_phi.setVisible(
                            self.fa_mode.currentIndex() == 1),
                        self.fa_finb.setVisible(
                            self.fa_mode.currentIndex() == 2)))
        self.btn_fa = QPushButton("Apply + recompute")
        self.btn_fa.setToolTip(
            "Store the assumption with the project and rebuild the "
            "kinship matrix — every metric, pairing and projection "
            "then reflects it.")
        self.btn_fa.clicked.connect(self._apply_founder)
        fa.addWidget(_help(self, "Unknown parents — what this means",
            "Some studbook records don't name a sire or dam, or list "
            "'wild'/'unknown'. For the maths, every such parent is "
            "treated as a founder — an animal that arrived with no "
            "known ancestry.\n\n"
            "• Unrelated founders (default) — each unknown parent is "
            "assumed to share no ancestry with any other. This is "
            "the standard treatment, but inbreeding can be "
            "UNDER-estimated if they were actually related.\n\n"
            "• Related — pairwise phi — assumes every founder pair "
            "shares ancestry at the kinship you enter (e.g. 0.05 is "
            "roughly the relatedness of second cousins; 0.0625 is "
            "first cousins once removed). An offspring of two "
            "founders is then inbred at phi. Use this when founders "
            "probably came from the same wild source population.\n\n"
            "• Inbred founders — assumes each founder was itself "
            "inbred at the F you enter, as if its own parents were "
            "related.\n\n"
            "Both propagate through every descendant. Every kinship, "
            "inbreeding, MK, GD and FGE figure is then computed "
            "UNDER that assumption and says so in its warnings — it "
            "is an assumption you chose, not a recorded fact. "
            "Different values can give different answers, so record "
            "the assumption you used."))
        fa.addWidget(self.fa_mode)
        fa.addWidget(self.fa_phi)
        fa.addWidget(self.fa_finb)
        fa.addWidget(self.btn_fa)
        fa.addStretch(1)
        lay.addLayout(fa)
        lay.addWidget(self.tabs, 1)
        w = QWidget(); w.setLayout(lay)
        self.setCentralWidget(w)
        self.statusBar().showMessage("Ready")

    # ------------------------------------------------------------------
    def _build_tabs(self):
        self.animals_tbl = _tbl(["ID", "Sex", "Birth", "Location",
                                 "Dead", "F (inbreeding)", "Mean kinship",
                                 "MK reading"])
        self.animals_tbl.horizontalHeaderItem(5).setToolTip(
            "Inbreeding coefficient — probability that the two gene "
            "copies an animal carries at a locus are identical by "
            "descent.\n0 = unrelated parents · 0.125 = half-sib parents "
            "· 0.25 = full-sib or parent-offspring")
        self.animals_tbl.horizontalHeaderItem(6).setToolTip(
            "The animal's average kinship (shared ancestry) with every "
            "living member of the population.\nBelow the population "
            "mean = under-represented lineage (priority breeder); "
            "above = over-represented.")
        self.pairs_tbl = _tbl(["Sire", "Sire location", "Dam",
                               "Dam location",
                               "Pair kinship (= offspring F)",
                               "Expected offspring MK",
                               "Prior offspring", "Recommendation"])
        self.pairs_tbl.horizontalHeaderItem(4).setToolTip(
            "Kinship between the two parents — equals the expected "
            "inbreeding (F) of any offspring.\n"
            "<0.0625 recommended · <0.125 acceptable · "
            "≥0.125 avoid — inbred offspring")
        self.pairs_tbl.horizontalHeaderItem(5).setToolTip(
            "The offspring's expected mean kinship — half the parents' "
            "average. Low = the chick carries under-represented "
            "ancestry.")
        self.founders_tbl = _tbl(["Founder ID", "Wild?", "% of living "
                                  "gene pool", "Reading"])
        self.founders_tbl.horizontalHeaderItem(2).setToolTip(
            "The share of the living population's genes that descend "
            "from this founder.\nShares may total less than 100% — "
            "animals with unknown parents leave part of their "
            "ancestry unallocated.")
        self.proj_tbl = _tbl(["Years ahead", "GD% at current Ne",
                              "GD% at 2x Ne", "Reading"])
        self.flags_tbl = _tbl(["Severity", "ID(s)", "Location", "GAN",
                               "Finding"])

        # ---------------- what-if scenario tab ----------------
        whatif_w = QWidget(); wv = QVBoxLayout(whatif_w)
        wr = QHBoxLayout()
        wr.addWidget(QLabel("Remove from living pool:"))
        wr.addWidget(_help(self, "Remove from the pool",
            "Pretends the chosen animals leave the living "
            "population — as if they died, transferred out, or "
            "were contracepted.\n\n"
            "Every metric then recalculates WITHOUT them. Use it to "
            "answer 'what happens to gene diversity if we lose "
            "these birds?' before deciding a move or cull."))
        self.whatif_rem = QComboBox(); self.whatif_rem.setEditable(True)
        self.whatif_rem.setInsertPolicy(QComboBox.NoInsert)
        self.whatif_rem.completer().setFilterMode(Qt.MatchContains)
        wr.addWidget(self.whatif_rem, 1)
        self.btn_rem_add = QPushButton("Add")
        self.btn_rem_add.clicked.connect(self._whatif_add_rem)
        wr.addWidget(self.btn_rem_add)
        wr.addSpacing(16)
        wr.addWidget(QLabel("Add offspring of:"))
        wr.addWidget(_help(self, "Add a hypothetical offspring",
            "Pretends the chosen sire and dam produce one chick "
            "that joins the living pool.\n\n"
            "The chick's kinship to every animal is computed "
            "exactly from the pedigree (half of each parent's "
            "kinship), and its inbreeding equals its parents' "
            "kinship.\n\n"
            "The 'survival' weight says how likely that chick is "
            "to reach the pool: 1.0 counts it fully, 0.5 weights "
            "it at half — the studbook's real juvenile-survival "
            "rate is shown so you can use a realistic value."))
        self.whatif_sire = QComboBox(); self.whatif_sire.setEditable(True)
        self.whatif_sire.setInsertPolicy(QComboBox.NoInsert)
        self.whatif_sire.completer().setFilterMode(Qt.MatchContains)
        self.whatif_dam = QComboBox(); self.whatif_dam.setEditable(True)
        self.whatif_dam.setInsertPolicy(QComboBox.NoInsert)
        self.whatif_dam.completer().setFilterMode(Qt.MatchContains)
        wr.addWidget(self.whatif_sire, 1)
        wr.addWidget(QLabel("×"))
        wr.addWidget(self.whatif_dam, 1)
        self.btn_off_add = QPushButton("Add")
        self.btn_off_add.clicked.connect(self._whatif_add_off)
        wr.addWidget(self.btn_off_add)
        wv.addLayout(wr)
        mid = QHBoxLayout()
        self.whatif_removals = QLabel("Removing: none")
        self.whatif_offspring = QLabel("New offspring: none")
        mid.addWidget(self.whatif_removals, 1)
        mid.addWidget(self.whatif_offspring, 1)
        wv.addLayout(mid)
        btns = QHBoxLayout()
        self.btn_whatif_run = QPushButton("Run scenario")
        self.btn_whatif_run.clicked.connect(self.run_whatif)
        self.btn_whatif_clear = QPushButton("Clear")
        self.btn_whatif_clear.clicked.connect(self.clear_whatif)
        btns.addWidget(self.btn_whatif_run)
        btns.addWidget(self.btn_whatif_clear)
        btns.addStretch(1)
        wv.addLayout(btns)
        self.whatif_tbl = _tbl(["Metric", "Current pool", "Scenario",
                                "Δ change"])
        self.whatif_tbl.setSortingEnabled(False)   # keep metric order
        wv.addWidget(self.whatif_tbl, 1)
        self.whatif_surv = QLabel("")
        self.whatif_surv.setStyleSheet("color: #666;")
        wv.addWidget(self.whatif_surv)
        self.whatif_explain = QLabel("")
        self.whatif_explain.setWordWrap(True)
        self.whatif_explain.setStyleSheet(
            "color: #333; background: #f4f6f8; padding: 6px;")
        wv.addWidget(self.whatif_explain)
        # --- stochastic projection (PMx-style, with variance) ---
        pv_grp = QGroupBox(
            "Stochastic projection — Monte-Carlo population forecast")
        pvl = QVBoxLayout(pv_grp)
        prow2 = QHBoxLayout()
        prow2.addWidget(QLabel("Years:"))
        self.spin_proj_years = QSpinBox()
        self.spin_proj_years.setRange(1, 100)
        self.spin_proj_years.setValue(30)
        prow2.addWidget(self.spin_proj_years)
        prow2.addWidget(QLabel("Replicates:"))
        self.spin_proj_reps = QSpinBox()
        self.spin_proj_reps.setRange(10, 1000)
        self.spin_proj_reps.setValue(100)
        prow2.addWidget(self.spin_proj_reps)
        prow2.addWidget(QLabel("Seed:"))
        self.spin_proj_seed = QSpinBox()
        self.spin_proj_seed.setRange(0, 999999)
        self.spin_proj_seed.setValue(42)
        self.spin_proj_seed.setToolTip(
            "Fixes the random draws — same seed + same inputs "
            "reproduce the same projection, so results are "
            "auditable.")
        prow2.addWidget(self.spin_proj_seed)
        prow2.addWidget(QLabel("Pairs/yr:"))
        self.spin_proj_pairs = QSpinBox()
        self.spin_proj_pairs.setRange(0, 50)
        self.spin_proj_pairs.setValue(5)
        self.spin_proj_pairs.setToolTip(
            "Pairs formed each year — the lowest-kinship eligible "
            "pairs are picked automatically.")
        prow2.addWidget(self.spin_proj_pairs)
        self.chk_proj_plan = QCheckBox("use optimized plan")
        self.chk_proj_plan.setToolTip(
            "Project the most recent 'Optimize plan' pairs — they "
            "breed every year while both members live. Run the "
            "optimizer first; unchecked = auto pairs.")
        prow2.addWidget(self.chk_proj_plan)
        prow2.addWidget(_help(self, "Stochastic projection",
            "Runs many simulated futures, not one.\n\n"
            "Each replicate steps the population forward year by "
            "year: every animal may die (chance set by the "
            "studbook's own recorded death rates at each age), and "
            "each breeding pair may produce a litter (the "
            "studbook's observed litter rate). Offspring that "
            "survive to breeding age join the pool with kinship "
            "computed exactly from the pedigree.\n\n"
            "Options:\n"
            "  • Years — how far ahead to project.\n"
            "  • Replicates — how many simulated futures to run "
            "(more = smoother bands, slower).\n"
            "  • Seed — fixes the random draws; the same seed and "
            "inputs always give the same result, so a projection "
            "can be reproduced and audited.\n"
            "  • Pairs/yr — how many pairs breed each year; the "
            "lowest-kinship eligible pairs are chosen each year.\n"
            "  • Use optimized plan — instead project your last "
            "'Optimize plan' result: those pairs breed every year "
            "while both members live.\n\n"
            "The table and graph show the MEDIAN outcome plus the "
            "10%–90% band across replicates. A wide band means "
            "outcomes vary a lot with luck — typical of small "
            "populations — not that the result is uncertain in a "
            "bad way."))
        self.btn_proj_run = QPushButton("Run projection")
        self.btn_proj_run.clicked.connect(self._run_projection)
        prow2.addWidget(self.btn_proj_run)
        self.btn_proj_graph = QPushButton("Graph…")
        self.btn_proj_graph.clicked.connect(self._projection_graph)
        prow2.addWidget(self.btn_proj_graph)
        prow2.addStretch(1)
        pvl.addLayout(prow2)
        self.pj_tbl = _tbl(["Year", "N (median, p10–p90)",
                            "GD% (median, p10–p90)",
                            "Mean F (median)"])
        self.pj_tbl.setSortingEnabled(False)
        self.pj_tbl.setMaximumHeight(190)
        pvl.addWidget(self.pj_tbl)
        self.proj_expl = QLabel("")
        self.proj_expl.setWordWrap(True)
        self.proj_expl.setStyleSheet(
            "color: #333; background: #f4f6f8; padding: 6px;")
        pvl.addWidget(self.proj_expl)
        wv.addWidget(pv_grp)
        wnote = QLabel(
            "What-if compares the living pool against a hypothetical "
            "scenario: animals removed (death, transfer out, or "
            "contraception) and/or offspring added from a chosen "
            "sire × dam pair. GD% and founder genome equivalents are "
            "recomputed from each animal's founder-ancestry share. "
            "Hypothetical offspring are weighted by the survival "
            "probability shown below — an expected-value model: "
            "survival 0 adds no offspring, 1 counts them fully, and "
            "0.6 counts each as 0.6 of an animal in every scenario "
            "statistic.")
        wnote.setWordWrap(True); wnote.setStyleSheet("color: #666;")
        wv.addWidget(wnote)
        self._whatif_removed = []      # animal indices
        self._whatif_pairs = []        # (sire_i, dam_i)

        # ---------------- demographics tab ----------------
        demo_w = QWidget(); dv = QVBoxLayout(demo_w)
        drow = QHBoxLayout()
        self.btn_census_chart = QPushButton("Graph: census trend")
        self.btn_census_chart.setEnabled(False)
        self.btn_census_chart.clicked.connect(self.show_census_chart)
        self.btn_genedrop = QPushButton("Run gene-drop simulation…")
        self.btn_genedrop.setEnabled(False)
        self.btn_genedrop.clicked.connect(self.show_genedrop)
        drow.addWidget(self.btn_census_chart)
        drow.addWidget(_help(self, "Census trend",
            "Counts births, deaths and the estimated living "
            "population for each year the studbook records.\n\n"
            "The x-axis starts at the first year with data — it "
            "does not pad back to year 0."))
        drow.addWidget(self.btn_genedrop)
        drow.addWidget(_help(self, "Gene-drop simulation",
            "Simulates how each founder's alleles survive into "
            "today's population.\n\n"
            "Starting from each founder, the simulation repeatedly "
            "deals alleles down the pedigree (each parent passes "
            "one of its two copies at random, many times). The "
            "result estimates what share of each founder's genes "
            "still exist in the living population — founders whose "
            "contribution has decayed most are the ones new blood "
            "or their remaining descendants could recover.\n\n"
            "It's a simulation: rerun and the numbers shift "
            "slightly. The ranking is the reliable part."))
        drow.addStretch(1)
        dv.addLayout(drow)
        self.demo_lbl = QLabel("Load a studbook for demographics.")
        dv.addWidget(self.demo_lbl)
        self.census_tbl = _tbl(["Year", "Births", "Deaths",
                                "Est. living at year end"])
        self.census_tbl.setSortingEnabled(False)
        dv.addWidget(self.census_tbl, 1)

        pairs_w = QWidget(); pv = QVBoxLayout(pairs_w)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Top pairings:"))
        prow.addWidget(_help(self, "Top pairings — ranked candidates",
            "This list ranks every possible sire×dam pair, best "
            "first.\n\n"
            "Pairs are ranked mainly on kinship — how related the "
            "two animals are. Kinship IS the offspring's expected "
            "inbreeding coefficient, so lower is better:\n"
            "  • below 0.0625 — recommended\n"
            "  • below 0.125  — acceptable\n"
            "  • below 0.25   — borderline\n"
            "  • 0.25 or more — never shown as a suggestion "
            "(full-sib or parent-offspring level)\n\n"
            "The 'offspring MK' column estimates how well a chick "
            "from that pair would fit the population — low-MK "
            "offspring boost gene diversity most.\n\n"
            "This is a RANKED LIST, not a coordinated plan: each "
            "row is scored on its own, so the same high-value animal "
            "can top many rows. For a plan that picks a set of "
            "pairs that work together, use 'Optimize plan…'."))
        self.spin_pairs = QSpinBox(); self.spin_pairs.setRange(10, 1000)
        self.spin_pairs.setValue(100)
        self.spin_pairs.valueChanged.connect(self.fill_pairs)
        prow.addWidget(self.spin_pairs)
        self.chk_fertile = QCheckBox("Breeding-age only")
        self.chk_fertile.setToolTip(
            "Only show pairs where both parents are inside the "
            "empirical breeding window — the youngest-to-oldest ages "
            "at which this studbook's parents actually produced "
            "offspring.")
        self.chk_fertile.toggled.connect(self.fill_pairs)
        prow.addWidget(self.chk_fertile)
        prow.addWidget(_help(self, "Breeding-age only",
            "Only shows pairs where BOTH animals are inside the age "
            "range at which this studbook's parents actually "
            "produced offspring — measured from the records, not "
            "assumed.\n\n"
            "An animal outside that window isn't proven infertile; "
            "the studbook just has no evidence it breeds at that "
            "age. Turn this off to see every fertile-sex pairing."))
        self.chk_sameloc = QCheckBox("Same institution only")
        self.chk_sameloc.setToolTip(
            "Only show pairs already held at the same location — "
            "no transfer needed.")
        self.chk_sameloc.toggled.connect(self.fill_pairs)
        prow.addWidget(self.chk_sameloc)
        prow.addWidget(_help(self, "Same institution only",
            "Only shows pairs where sire and dam are already held "
            "at the same location — no transfer needed.\n\n"
            "Pairs needing a move are hidden. Useful when you want "
            "recommendations that can happen without shipping "
            "birds."))
        self.btn_recfile = QPushButton("Save RecFile.txt (PMx)…")
        self.btn_recfile.setToolTip(
            "Committed pairing plan — one row per animal, the "
            "best-ranked eligible pairing each belongs to. The dam "
            "transfers to the sire's institution when they differ.")
        self.btn_recfile.clicked.connect(self.export_recfile)
        prow.addWidget(self.btn_recfile)
        self.btn_plan = QPushButton("Optimize plan…")
        self.btn_plan.setToolTip(
            "Population-level plan: choose a coordinated set of "
            "pairs by minimizing offspring mean kinship + inbreeding "
            "risk + transfer cost — the PMx-style optimized plan, "
            "not just a ranked list.")
        self.btn_plan.clicked.connect(self._breeding_plan_dlg)
        prow.addWidget(self.btn_plan)
        prow.addWidget(_help(self, "Optimize plan — coordinated picks",
            "Unlike the ranked list, this chooses a SET of pairs "
            "that work together — like PMx's breeding-plan "
            "optimization.\n\n"
            "It searches all eligible sire×dam combinations for the "
            "collection of pairs that minimizes TOTAL offspring mean "
            "kinship plus inbreeding risk, with a small penalty for "
            "pairs needing a transfer. Each animal is used at most "
            "'Max per animal' times, and no pair at or above "
            "full-sib kinship (0.25) is ever planned.\n\n"
            "The result shows the projected population impact if "
            "every pair bred once. It's a model of genetics + "
            "logistics — it does not know about compatibility, "
            "health or holdings, so treat it as a strong candidate "
            "plan to review, not an order.\n\n"
            "From the dialog you can record the pairs as 'planned "
            "pair' managed statuses, or create draft breed "
            "recommendations for the tracker."))
        prow.addStretch(1)
        pv.addLayout(prow); pv.addWidget(self.pairs_tbl)

        matrix_w = QWidget(); mv = QVBoxLayout(matrix_w)
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel(
            "Living males × living females, coloured by pair kinship "
            "(= expected offspring inbreeding):"))
        mrow.addWidget(_help(self, "How to read this matrix",
            "Every cell is one possible sire×dam pair, coloured by "
            "their kinship — which equals the offspring's expected "
            "inbreeding.\n\n"
            "  • green — recommended (below 0.0625)\n"
            "  • amber — acceptable (below 0.125)\n"
            "  • red   — avoid, inbred offspring (below 0.25)\n"
            "  • grey/empty — at or above 0.25, or an ineligible "
            "animal\n\n"
            "Click a cell for the pair's detail; use the Manual "
            "pair row to inspect two IDs directly."))
        self.btn_mx_out = QPushButton("− Zoom out")
        self.btn_mx_in = QPushButton("+ Zoom in")
        self.btn_mx_out.clicked.connect(lambda: self._mx_zoom(1 / 1.25))
        self.btn_mx_in.clicked.connect(lambda: self._mx_zoom(1.25))
        self.btn_mx_out.setEnabled(False)
        self.btn_mx_in.setEnabled(False)
        mrow.addStretch(1)
        mrow.addWidget(QLabel("Location:"))
        self.mx_loc = QComboBox()
        self.mx_loc.currentTextChanged.connect(self.fill_matrix)
        mrow.addWidget(self.mx_loc)
        self.chk_mx_fertile = QCheckBox("Breeding-age only")
        self.chk_mx_fertile.toggled.connect(self.fill_matrix)
        mrow.addWidget(self.chk_mx_fertile)
        self.chk_mx_inel = QCheckBox(
            "Include ineligible (grey, informational)")
        self.chk_mx_inel.setToolTip(
            "Adds sterile/contracepted pool animals to the matrix as "
            "greyed rows and columns — relationship information only, "
            "never a breeding recommendation.")
        self.chk_mx_inel.toggled.connect(self.fill_matrix)
        mrow.addWidget(self.chk_mx_inel)
        mrow.addWidget(_help(self, "Include ineligible",
            "Sterile and contracepted animals (sex codes 2,3,6,7) "
            "are normally left out — they can never breed.\n\n"
            "This adds them as greyed rows/columns so you can see "
            "their relationships, e.g. to check kinship before a "
            "contraception decision. Greyed animals are information "
            "only — never a breeding suggestion."))
        mrow.addWidget(self.btn_mx_out)
        mrow.addWidget(self.btn_mx_in)
        self.chk_mx_cb = QCheckBox("Colourblind palette")
        self.chk_mx_cb.setToolTip(
            "Switches the cell ramp to the Okabe-Ito palette "
            "(green → sky blue → orange → vermillion) — readable "
            "for red-green colourblind users.")
        self.chk_mx_cb.toggled.connect(
            lambda on: (self._mate_matrix.set_cb(on)
                        if self._mate_matrix else None))
        mrow.addWidget(self.chk_mx_cb)
        self.btn_mx_png = QPushButton("Export PNG…")
        self.btn_mx_png.setToolTip(
            "The coloured grid as an image — for committee papers "
            "and emails.")
        self.btn_mx_png.clicked.connect(self._mx_export_png)
        self.btn_mx_png.setEnabled(False)
        mrow.addWidget(self.btn_mx_png)
        self.btn_mx_csv = QPushButton("Export CSV…")
        self.btn_mx_csv.setToolTip(
            "Male × female kinship values as a spreadsheet.")
        self.btn_mx_csv.clicked.connect(self._mx_export_csv)
        self.btn_mx_csv.setEnabled(False)
        mrow.addWidget(self.btn_mx_csv)
        mv.addLayout(mrow)
        prow2 = QHBoxLayout()
        prow2.addWidget(QLabel("Manual pair — male:"))
        self.mx_male = QComboBox(); self.mx_male.setEditable(True)
        self.mx_male.setInsertPolicy(QComboBox.NoInsert)
        self.mx_male.completer().setFilterMode(Qt.MatchContains)
        self.mx_male.lineEdit().returnPressed.connect(
            self._mx_inspect_manual)
        prow2.addWidget(self.mx_male, 1)
        prow2.addWidget(QLabel("× female:"))
        self.mx_female = QComboBox(); self.mx_female.setEditable(True)
        self.mx_female.setInsertPolicy(QComboBox.NoInsert)
        self.mx_female.completer().setFilterMode(Qt.MatchContains)
        self.mx_female.lineEdit().returnPressed.connect(
            self._mx_inspect_manual)
        prow2.addWidget(self.mx_female, 1)
        self.btn_mx_pair = QPushButton("Inspect pair")
        self.btn_mx_pair.setToolTip(
            "Inspect the typed male/female IDs as a pairing — the "
            "cell is crosshaired when it is on the visible matrix.")
        self.btn_mx_pair.clicked.connect(self._mx_inspect_manual)
        self.btn_mx_pair.setEnabled(False)
        prow2.addWidget(self.btn_mx_pair)
        self.btn_mx_report = QPushButton("Full pair report…")
        self.btn_mx_report.setToolTip(
            "Detailed report for the inspected pair — parent records "
            "and genetics, relatedness, eligibility, and the "
            "offspring's expected effect on the living population's "
            "gene diversity.")
        self.btn_mx_report.clicked.connect(self._mx_pair_report)
        self.btn_mx_report.setEnabled(False)
        prow2.addWidget(self.btn_mx_report)
        self.btn_mx_why = QPushButton("Why?…")
        self.btn_mx_why.setToolTip(
            "Structured 'why this recommendation' view — scientific "
            "assessment, practical status, uncertainty and next "
            "actions kept separate, with ties and exclusions named.")
        self.btn_mx_why.clicked.connect(self._mx_why)
        self.btn_mx_why.setEnabled(False)
        prow2.addWidget(self.btn_mx_why)
        self.btn_mx_prop = QPushButton("Propose…")
        self.btn_mx_prop.setToolTip(
            "Record this pair as a draft programme recommendation — "
            "snapshots the current data as its evidence.")
        self.btn_mx_prop.clicked.connect(self._mx_propose)
        self.btn_mx_prop.setEnabled(False)
        prow2.addWidget(self.btn_mx_prop)
        mv.addLayout(prow2)
        prow3 = QHBoxLayout()
        prow3.addWidget(QLabel("Mate report — animal:"))
        self.mx_any = QComboBox(); self.mx_any.setEditable(True)
        self.mx_any.setInsertPolicy(QComboBox.NoInsert)
        self.mx_any.completer().setFilterMode(Qt.MatchContains)
        self.mx_any.lineEdit().returnPressed.connect(
            self._mx_mate_report)
        prow3.addWidget(self.mx_any, 1)
        self.btn_mx_mates = QPushButton("All mates report…")
        self.btn_mx_mates.setToolTip(
            "Pick one bird — male or female — and get a full report "
            "on every living bird of the opposite sex: who's "
            "available, who isn't and why, the reasons each pairing "
            "would be a good match or not, ending in a summary.")
        self.btn_mx_mates.clicked.connect(self._mx_mate_report)
        self.btn_mx_mates.setEnabled(False)
        prow3.addWidget(self.btn_mx_mates)
        self.btn_mx_pairs = QPushButton("Breeding pairs…")
        self.btn_mx_pairs.setToolTip(
            "Every recorded sire × dam pair with offspring — "
            "kinship, offspring count, locations and whether the "
            "pair still stands together — plus the coordinator's "
            "stored pairings.")
        self.btn_mx_pairs.clicked.connect(self._mx_pairs_report)
        self.btn_mx_pairs.setEnabled(False)
        prow3.addWidget(self.btn_mx_pairs)
        self.btn_mx_survey = QPushButton("All-animals survey…")
        self.btn_mx_survey.setToolTip(
            "Every living sexed animal's mate field at a glance — "
            "including the 'no usable mate' watchlist.")
        self.btn_mx_survey.clicked.connect(self._mx_survey_report)
        self.btn_mx_survey.setEnabled(False)
        prow3.addWidget(self.btn_mx_survey)
        prow3.addWidget(_help(self, "Mate report — all candidates",
            "Select any single bird, male or female.\n\n"
            "The report lists EVERY recorded-living bird of the "
            "opposite sex and assesses each as a mate:\n\n"
            "  • Recommended — unrelated on the recorded pedigree "
            "(pair kinship below 0.0625)\n"
            "  • Acceptable — moderate relatedness (below 0.125)\n"
            "  • Avoid — the offspring would be inbred\n"
            "  • Withheld — coordinator-managed (Programme → "
            "Managed list)\n"
            "  • Not currently available — sterile, contracepted, "
            "outside the analysis pool or lost to follow-up\n\n"
            "Each row gives the pair's kinship, expected offspring "
            "MK, prior offspring together, the reasons FOR the "
            "match and the reasons AGAINST it — including transfers "
            "and eligibility problems. A summary at the end names "
            "the best genetic match and the best option that needs "
            "no transfer."))
        mv.addLayout(prow3)
        self.mx_scroll = QScrollArea()
        self.mx_scroll.setWidgetResizable(False)
        self.mx_scroll.setWidget(QLabel(
            "Load a studbook to build the mate matrix."))
        mv.addWidget(self.mx_scroll, 1)
        self.mx_detail = QLabel(
            "Click a cell to inspect a pairing — or hover for details.")
        self.mx_detail.setStyleSheet("color: #444;")
        mv.addWidget(self.mx_detail)
        mleg = QLabel(
            "Green = recommended (<0.0625) · "
            "amber = acceptable (<0.125) · "
            "orange/red = avoid — inbred offspring (≥0.125, "
            "deep red ≥0.25)")
        mleg.setStyleSheet("color: #666;")
        mv.addWidget(mleg)
        self._mate_matrix = None
        self._mx_pair = None        # last inspected (male, female) idx

        proj_w = QWidget(); jv = QVBoxLayout(proj_w)
        jrow = QHBoxLayout()
        jrow.addWidget(QLabel("Projection horizon (yrs):"))
        jrow.addWidget(_help(self, "GD projection — what it shows",
            "Projects how gene diversity (GD) decays over time if "
            "nothing changes — the 'do nothing' trajectory.\n\n"
            "GD is the share of the founders' original genetic "
            "variation still present. It decays each generation by "
            "a factor set by effective population size (Ne, "
            "estimated from the sex ratio). Two lines are "
            "projected: current Ne, and what doubling Ne would buy "
            "you.\n\n"
            "This is the DETERMINISTIC view — one expected line. "
            "For the spread of possible futures (p10–p90 bands), "
            "use the stochastic projection on the What-If tab."))
        self.spin_years = QSpinBox(); self.spin_years.setRange(10, 200)
        self.spin_years.setValue(50)
        self.spin_years.valueChanged.connect(self.fill_projection)
        jrow.addWidget(self.spin_years)
        self.btn_proj_chart = QPushButton("Graph: projection")
        self.btn_proj_chart.setEnabled(False)
        self.btn_proj_chart.clicked.connect(self.show_proj_chart)
        jrow.addWidget(self.btn_proj_chart)
        self.chk_living = QCheckBox("Living animals only (animal table)")
        self.chk_living.setChecked(True)
        self.chk_living.toggled.connect(self.fill_animals)
        jrow.addStretch(1)
        jv.addLayout(jrow)
        jv.addWidget(self.proj_tbl, 1)

        founders_w = QWidget(); fv = QVBoxLayout(founders_w)
        frow = QHBoxLayout()
        self.btn_founders_chart = QPushButton("Graph: contributions")
        self.btn_founders_chart.setEnabled(False)
        self.btn_founders_chart.clicked.connect(
            self.show_founder_chart)
        frow.addWidget(self.btn_founders_chart)
        frow.addStretch(1)
        fv.addLayout(frow)
        fv.addWidget(self.founders_tbl, 1)
        fnote = QLabel(
            "% of living gene pool = the share of the living "
            "population's genes that trace back to this founder. "
            "Even shares across founders = healthy representation; "
            "a few dominant founders = skewed gene pool and faster "
            "diversity loss. Shares may total under 100% — "
            "unknown-parent sides contribute no recorded ancestry.")
        fnote.setWordWrap(True)
        fnote.setStyleSheet("color: #666;")
        fv.addWidget(fnote)

        charts_w = QWidget(); cv = QVBoxLayout(charts_w)
        crow = QHBoxLayout()
        self._chart_btns = []
        for label, slot in [("Graph: F distribution",
                             self.show_f_chart),
                            ("Graph: MK distribution",
                             self.show_mk_chart),
                            ("Graph: age-sex pyramid",
                             self.show_pyr_chart)]:
            b = QPushButton(label)
            b.setEnabled(False)
            b.clicked.connect(slot)
            self._chart_btns.append(b)
            crow.addWidget(b)
        expl = QPushButton("What do these mean?")
        expl.clicked.connect(self.show_charts_guide)
        crow.addWidget(expl)
        crow.addStretch(1)
        cv.addLayout(crow)
        cv.addStretch(1)

        animals_w = QWidget(); av = QVBoxLayout(animals_w)
        arow = QHBoxLayout(); arow.addWidget(self.chk_living)
        arow.addStretch(1)
        av.addLayout(arow); av.addWidget(self.animals_tbl)
        note = QLabel(
            "Mean kinship (MK) = an animal's average kinship with the "
            "living population — how much pedigree it shares with "
            "everyone else. Animals BELOW the mean come from "
            "under-represented lineages and are priority breeders; "
            "animals ABOVE the mean are over-represented. F = "
            "inbreeding coefficient (0 = unrelated parents, 0.25 = "
            "full-sib or parent-offspring mating).")
        note.setWordWrap(True)
        note.setStyleSheet("color: #666;")
        av.addWidget(note)

        self.map_w = QWidget()
        self.map_lay = QVBoxLayout(self.map_w)
        self.map_lay.setContentsMargins(0, 0, 0, 0)
        self.map_lay.addWidget(
            QLabel("Load a studbook to build the 3D family map."))
        self._map_widget = None

        for w, name in [(animals_w, "Animals (F & MK)"),
                        (pairs_w, "Breeding suggestions"),
                        (matrix_w, "Mate matrix"),
                        (founders_w, "Founders"),
                        (proj_w, "GD projection"),
                        (whatif_w, "What-if"),
                        (demo_w, "Demographics"),
                        (charts_w, "Charts"),
                        (self.map_w, "3D map"),
                        (self.flags_tbl, "Anomaly flags")]:
            self.tabs.addTab(w, name)
        from .eep import ProgrammeHost
        self.eep = ProgrammeHost(self)
        self.tabs.addTab(self.eep, "Programme")
        self.ai_tab = ReportTab(self._gen_briefing, "PedigreeGen-AI",
                                entity_provider=lambda: self.sb)
        self.tabs.addTab(self.ai_tab, "AI report")

    # ------------------------------------------------------------------
    def open_file(self):
        from ht_qc.openwizard import choose_files
        for path in choose_files(self):
            if path.lower().endswith(".sqcproj"):
                self._open_project_path(path)
            else:
                self.load(path)

    def load(self, path):
        from ht_qc.parsers import (detect_format, load_zip,
                                    merge_events, parse_census)
        notes = []
        try:
            if path.lower().endswith(".zip"):
                self.sb, notes = load_zip(path)
            else:
                fmt = detect_format(path)
                if fmt == "moves" or fmt == "census":
                    if not self.sb:
                        QMessageBox.information(
                            self, "No studbook",
                            "Load a studbook first, then merge "
                            "auxiliary exports.")
                        return
                    if fmt == "moves":
                        n, unmatched = merge_events(self.sb, path)
                        msg = (f"Merged event-window data for {n} "
                               "animals"
                               + (f" ({len(unmatched)} IDs not in "
                                  "studbook)" if unmatched else ""))
                    else:
                        self.sb.census = parse_census(path)
                        self.sb.aux_files.append(path)
                        msg = (f"Loaded census: "
                               f"{len(self.sb.census)} years")
                    self.statusBar().showMessage(msg)
                    self.prog.sync_institutions(self.sb)
                    self.res = self._compute()
                    self.fill_all()
                    self._proj_dirty = True
                    return
                self.sb = load_studbook(path)
        except Exception as ex:
            QMessageBox.critical(self, "Load failed", str(ex))
            return
        if notes:
            self.statusBar().showMessage("; ".join(notes))
        else:
            self.statusBar().showMessage("Computing kinship matrix…")
        QApplication.processEvents()
        try:
            self.res = self._compute()
        except Exception as ex:
            QMessageBox.critical(self, "Analysis failed", str(ex))
            return
        self.lbl.setText(f"{path} — {len(self.sb.animals)} animals "
                         f"({self.sb.source_format})")
        self.btn_export.setEnabled(True)
        self.prog.data_rev += 1            # dataset replaced
        self.prog.sync_institutions(self.sb)
        self.fill_all()
        self.statusBar().showMessage("Done")
        self._proj_dirty = True

    # ------------------------------------------------------------------
    # Projects — optional .sqcproj save/load
    # ------------------------------------------------------------------
    def open_project(self):
        from ht_qc import project as proj
        path, _ = QFileDialog.getOpenFileName(
            self, "Open project", "", proj.FILTER)
        if path:
            self._open_project_path(path)

    def _open_project_path(self, path):
        from ht_qc import project as proj
        try:
            stud, aux, manifest, contacts, prog_path = \
                proj.extract_project(path)
        except Exception as ex:
            QMessageBox.critical(self, "Open project failed", str(ex))
            return
        if prog_path:
            try:
                self.prog = ProgrammeStore.loads(
                    open(prog_path, encoding="utf-8").read())
                if self.prog.unsupported:
                    QMessageBox.warning(
                        self, "Programme data",
                        self.prog.unsupported)
            except (OSError, ValueError) as ex:
                QMessageBox.warning(
                    self, "Programme data",
                    f"could not read the programme store — starting "
                    f"empty ({ex})")
        self._sync_founder_ui()
        sb = proj.load_state(stud)          # working-state member?
        if sb is not None:
            self.sb = sb
            self.prog.sync_institutions(sb)
            try:
                self.res = self._compute()
            except Exception as ex:
                QMessageBox.critical(self, "Analysis failed", str(ex))
                return
            self.lbl.setText(
                f"{os.path.basename(path)} — {len(sb.animals)} animals "
                f"(project)")
            self.btn_export.setEnabled(True)
            self.fill_all()
        else:
            self.load(stud)                 # old-format source file
            if not self.sb or getattr(self.sb, "path", "") != stud:
                return                      # member failed to load
        for p in aux:
            self.load(p)
        n = proj.restore_contacts(contacts)
        self._proj_path = path
        self._proj_dirty = False
        self.statusBar().showMessage(
            f"Opened project {os.path.basename(path)}"
            + (f" — {n} zoo contacts imported" if n else ""))

    def save_project(self):
        if not self.sb:
            self.statusBar().showMessage(
                "Nothing to save — open a studbook first")
            return
        if not self._proj_path:
            self.save_project_as()
            return
        self._write_project(self._proj_path)

    def save_project_as(self):
        if not self.sb:
            self.statusBar().showMessage(
                "Nothing to save — open a studbook first")
            return
        from ht_qc import project as proj
        path, _ = QFileDialog.getSaveFileName(
            self, "Save project", "", proj.FILTER)
        if not path:
            return
        if not path.lower().endswith(proj.EXT):
            path += proj.EXT
        self._write_project(path)

    def _write_project(self, path):
        from ht_qc import project as proj
        try:
            proj.save_project(path, self.sb,
                              contacts=proj.dump_contacts(),
                              app_name="PedigreeGen",
                              prog=self.prog.dumps())
        except Exception as ex:
            QMessageBox.critical(self, "Save failed", str(ex))
            return
        self._proj_path = path
        self._proj_dirty = False
        self.statusBar().showMessage(f"Saved project to {path}")

    def closeEvent(self, event):
        if self.sb and self._proj_dirty:
            btn = QMessageBox.question(
                self, "Save as project?",
                "You haven't saved this session as a project.\n\n"
                "A project (.sqcproj) keeps the studbook, merged "
                "files and zoo contacts together so you can reopen "
                "the same state later — it's optional.",
                QMessageBox.Save | QMessageBox.Discard
                | QMessageBox.Cancel, QMessageBox.Save)
            if btn == QMessageBox.Cancel:
                event.ignore()
                return
            if btn == QMessageBox.Save:
                self.save_project()
                if self._proj_dirty:      # save cancelled or failed
                    event.ignore()
                    return
        event.accept()

    def fill_all(self):
        res = self.res
        while self.metrics_grid.count():
            it = self.metrics_grid.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        metrics = g.population_metrics(res)
        half = (len(metrics) + 1) // 2
        for i, (name, val) in enumerate(metrics):
            col, row = (0, i) if i < half else (1, i - half)
            self.metrics_grid.addWidget(QLabel(name + ":"), row, col * 2)
            self.metrics_grid.addWidget(QLabel(val), row, col * 2 + 1)
        if res.blocked:
            QMessageBox.warning(
                self, "Analysis blocked — invalid pedigree",
                "The pedigree failed identity/acyclicity checks:\n\n· "
                + "\n· ".join(res.blocked)
                + "\n\nPool metrics are shown for inspection only. "
                  "Pairing recommendations, scenario figures and "
                  "gene-drop results are withheld until this is "
                  "resolved in the studbook data.")
        for w in res.warnings:
            if w.startswith("Founder assumption"):
                # standing assumption, not a fault — shown on the
                # status bar + in every warnings list rather than a
                # modal on every recompute
                self.statusBar().showMessage(w)
                continue
            QMessageBox.warning(self, "Analysis note", w)
        self.fill_animals()
        self.fill_pairs()
        self.fill_founders()
        self.fill_projection()
        self.fill_flags()
        self.fill_charts()
        self.fill_matrix()
        self.fill_whatif()
        self.fill_demo()
        self.fill_map()
        self.eep.refresh()

    # ------------------------------------------------------------------
    # Programme (EEP) helpers — shared by the ht_prog module tabs
    # ------------------------------------------------------------------
    def current_cycle(self):
        return self._cycle_id

    def set_cycle(self, cid):
        self._cycle_id = cid

    def _compute(self):
        """Kinship matrix with the project's founder assumptions —
        unknown-parentage animals treated as unrelated founders
        unless a pairwise relatedness φ / founder-F assumption is
        set (PMx-style; disclosed as an assumption, not recorded
        fact)."""
        phi = self.prog.settings.get("founder_phi")
        finb = self.prog.settings.get("founder_inbreeding")
        return g.compute(
            self.sb,
            founder_phi=float(phi) if phi not in (None, "") else 0.0,
            founder_inbreeding=float(finb)
            if finb not in (None, "") else 0.0)

    def _apply_founder(self):
        """Store the founder assumption in programme settings and
        rebuild the kinship matrix so every downstream metric,
        pairing and projection uses it."""
        if not self.sb:
            return
        mode = self.fa_mode.currentIndex()
        self.prog.settings["founder_phi"] = \
            round(self.fa_phi.value(), 4) if mode == 1 else None
        self.prog.settings["founder_inbreeding"] = \
            round(self.fa_finb.value(), 4) if mode == 2 else None
        self.statusBar().showMessage("Recomputing kinship matrix…")
        QApplication.processEvents()
        try:
            self.res = self._compute()
        except Exception as ex:
            QMessageBox.critical(self, "Analysis failed", str(ex))
            return
        self.fill_all()
        self.mark_dirty()
        msg = "Kinship matrix rebuilt — "
        if mode == 0:
            msg += "founders treated as unrelated."
        elif mode == 1:
            msg += (f"founder pairs assumed related at phi "
                    f"{self.fa_phi.value():.3f}.")
        else:
            msg += (f"founders assumed inbred at F "
                    f"{self.fa_finb.value():.3f}.")
        if self.res.warnings:
            msg += " " + self.res.warnings[0]
        self.statusBar().showMessage(msg)

    def _sync_founder_ui(self):
        """Reflect stored founder assumptions in the controls (e.g.
        after a project open)."""
        phi = self.prog.settings.get("founder_phi")
        finb = self.prog.settings.get("founder_inbreeding")
        self.fa_mode.blockSignals(True)
        if phi not in (None, ""):
            self.fa_mode.setCurrentIndex(1)
            self.fa_phi.setValue(float(phi))
        elif finb not in (None, ""):
            self.fa_mode.setCurrentIndex(2)
            self.fa_finb.setValue(float(finb))
        else:
            self.fa_mode.setCurrentIndex(0)
        self.fa_mode.blockSignals(False)
        self.fa_phi.setVisible(self.fa_mode.currentIndex() == 1)
        self.fa_finb.setVisible(self.fa_mode.currentIndex() == 2)

    def _breeding_plan_dlg(self):
        """Population-level plan: a min-cost assignment of pairs
        against offspring-MK + inbreeding + transfer cost, with the
        projected pool impact — the PMx-style coordinated plan, as
        opposed to the ranked candidate list."""
        res = self.res
        if not res:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Optimized breeding plan")
        dlg.resize(860, 560)
        v = QVBoxLayout(dlg)
        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Pairs:"))
        sp_target = QSpinBox(); sp_target.setRange(1, 200)
        sp_target.setValue(10); ctrl.addWidget(sp_target)
        ctrl.addWidget(QLabel("Max per animal:"))
        sp_max = QSpinBox(); sp_max.setRange(1, 10)
        sp_max.setValue(1); ctrl.addWidget(sp_max)
        chk_fert = QCheckBox("Breeding-age only")
        chk_fert.setChecked(True); ctrl.addWidget(chk_fert)
        ctrl.addWidget(QLabel("Transfer penalty:"))
        sp_pen = QDoubleSpinBox(); sp_pen.setRange(0.0, 0.5)
        sp_pen.setSingleStep(0.005); sp_pen.setDecimals(3)
        sp_pen.setValue(0.02)
        sp_pen.setToolTip(
            "Added to a pair's cost when sire and dam are at "
            "different locations — trades genetic merit against "
            "logistics. 0 = ignore location.")
        ctrl.addWidget(sp_pen)
        btn_run = QPushButton("Optimize")
        ctrl.addWidget(btn_run)
        ctrl.addStretch(1)
        v.addLayout(ctrl)
        tbl = _tbl(["#", "Sire", "Dam", "Kinship", "Offspring MK",
                    "Sire loc", "Dam loc", "Transfer?"])
        tbl.setSortingEnabled(False)
        v.addWidget(tbl, 1)
        expl = QTextBrowser(); expl.setMaximumHeight(140)
        v.addWidget(expl)
        box = QDialogButtonBox()
        btn_pairs = box.addButton("Mark as planned pairs",
                                  QDialogButtonBox.ActionRole)
        btn_recs = box.addButton("Create draft recommendations",
                                 QDialogButtonBox.ActionRole)
        box.addButton(QDialogButtonBox.Close)
        box.rejected.connect(dlg.reject)
        v.addWidget(box)
        state = {}

        def run():
            out = pl.breeding_plan(
                res, target=sp_target.value(),
                max_per_animal=sp_max.value(),
                fertile_only=chk_fert.isChecked(),
                transfer_penalty=sp_pen.value(),
                exclude=self._managed_excl())
            state["out"] = out
            self._plan_pairs = [(m, f)
                                for m, f, _k, _mk in out["pairs"]]
            tbl.setRowCount(len(out["pairs"]))
            for r, (m, f, k, mk) in enumerate(out["pairs"]):
                sa, da = res.animals[m], res.animals[f]
                xfer = "" if sa.location == da.location else "yes"
                for c, val in enumerate(
                        (str(r + 1), sa.id, da.id, f"{k:.4f}",
                         f"{mk:.4f}", sa.location, da.location,
                         xfer)):
                    tbl.setItem(r, c, QTableWidgetItem(val))
            expl.setPlainText("\n".join("• " + l
                                        for l in out["explain"]))
        btn_run.clicked.connect(run)
        run()

        def mark_pairs():
            out = state.get("out")
            if not out or not out["pairs"]:
                return
            from ht_prog import status as mst
            from ht_prog import model as pm
            for m, f, _k, _mk in out["pairs"]:
                mst.set_status(
                    self.prog, res.animals[m].id,
                    pm.MgmtStatus.PLANNED_PAIR.value,
                    "breeding-plan", partner=res.animals[f].id,
                    reason="optimized breeding plan")
                mst.set_status(
                    self.prog, res.animals[f].id,
                    pm.MgmtStatus.PLANNED_PAIR.value,
                    "breeding-plan", partner=res.animals[m].id,
                    reason="optimized breeding plan")
            self.mark_dirty()
            self.statusBar().showMessage(
                f"{len(out['pairs'])} planned pair(s) recorded on the "
                f"Managed list — both animals of each pair now "
                f"leave suggestion lists.")
            dlg.accept()
        btn_pairs.clicked.connect(mark_pairs)

        def make_recs():
            out = state.get("out")
            if not out or not out["pairs"]:
                return
            from ht_prog import tracker as trk
            snap = self.prog.make_snapshot(
                self.sb, self.current_cycle() or "")
            n = 0
            for m, f, k, mk in out["pairs"]:
                trk.propose(
                    self.prog, "breed",
                    animal_ids=(res.animals[m].id,
                                res.animals[f].id),
                    rationale=(f"optimized plan pair — kinship {k:.4f},"
                               f" expected offspring MK {mk:.4f}"),
                    snapshot_id=snap.id,
                    actor="breeding-plan")
                n += 1
            self.mark_dirty()
            self.statusBar().showMessage(
                f"{n} draft 'breed' recommendation(s) added to the "
                f"tracker — review and approve there.")
            dlg.accept()
        btn_recs.clicked.connect(make_recs)
        dlg.exec()

    def _run_projection(self):
        """Seeded Monte-Carlo projection — the PMx-style stochastic
        counterpart to the one-step what-if."""
        res = self.res
        if not res:
            return
        from ht_gen import projection as pj
        plan = getattr(self, "_plan_pairs", None) \
            if self.chk_proj_plan.isChecked() else None
        QApplication.processEvents()
        self.statusBar().showMessage("Running replicates…")
        out = pj.project(
            res, years=self.spin_proj_years.value(),
            reps=self.spin_proj_reps.value(),
            seed=self.spin_proj_seed.value(),
            plan=plan,
            pairs_per_year=self.spin_proj_pairs.value())
        self._last_projection = out
        if not out["ok"]:
            self.proj_expl.setText("\n".join(out["explain"]))
            return
        s = out["series"]
        yrs = out["years"]
        step = max(1, len(yrs) // 10)
        rows = [y for y in yrs if y % step == 0 or y == yrs[-1]]
        self.pj_tbl.setRowCount(len(rows))
        for r, y in enumerate(rows):
            vals = (f"+{y}",
                    f"{s['n']['p50'][y]:.0f} "
                    f"({s['n']['p10'][y]:.0f}–{s['n']['p90'][y]:.0f})",
                    f"{s['gd']['p50'][y] * 100:.2f}% "
                    f"({s['gd']['p10'][y] * 100:.2f}–"
                    f"{s['gd']['p90'][y] * 100:.2f})",
                    f"{s['f']['p50'][y]:.4f}")
            for c, v in enumerate(vals):
                self.pj_tbl.setItem(r, c, QTableWidgetItem(v))
        self.proj_expl.setText("\n".join("• " + l
                                         for l in out["explain"]))
        self.statusBar().showMessage("Projection done")

    def _projection_graph(self):
        out = getattr(self, "_last_projection", None)
        if not out or not out["ok"]:
            return
        from ht_qc import charts
        yrs = out["years"]; s = out["series"]
        series = [
            ("median N", [(y, s["n"]["p50"][i])
                          for i, y in enumerate(yrs)]),
            ("p10 N", [(y, s["n"]["p10"][i])
                       for i, y in enumerate(yrs)]),
            ("p90 N", [(y, s["n"]["p90"][i])
                       for i, y in enumerate(yrs)]),
            ("median GD%", [(y, s["gd"]["p50"][i] * 100)
                            for i, y in enumerate(yrs)]),
        ]
        chart_modal(self, line_chart(
            "Stochastic projection — population size & gene diversity",
            series, x_title="years ahead",
            y_title="animals / GD%"),
            "Population projection")

    def mark_dirty(self):
        self._proj_dirty = True

    def on_data_edited(self):
        """Studbook records changed outside load — bump the data
        revision so evidence snapshots and returns see the change."""
        self.prog.data_rev += 1
        self.mark_dirty()

    def qc_issues(self):
        if self.sb is None:
            return []
        from ht_qc.checks import run_checks
        return run_checks(self.sb)

    def _mx_why(self):
        res = self.res
        if not res or not self._mx_pair:
            return
        m, f = self._mx_pair
        from ht_prog.explain import explain_pair, why_text
        expl = explain_pair(res, self.prog, m, f)
        dlg = QDialog(self)
        sm, dm = res.animals[m], res.animals[f]
        dlg.setWindowTitle(f"Why this recommendation — "
                           f"{sm.id} × {dm.id}")
        dlg.resize(680, 540)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser(); tb.setPlainText(why_text(expl))
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def _mx_propose(self):
        res = self.res
        if not res or not self._mx_pair:
            return
        m, f = self._mx_pair
        sm, dm = res.animals[m], res.animals[f]
        from ht_prog import tracker as trk
        from ht_prog import model as pm
        if res.blocked:
            QMessageBox.warning(
                self, "Invalid pedigree",
                "The pedigree failed checks — pairing suggestions are "
                "inspection-only and cannot be proposed as "
                "recommendations.")
            return
        snap = self.prog.make_snapshot(
            self.sb, self._cycle_id, label=f"pair {sm.id}×{dm.id}",
            engine_build=_BUILD_ID)
        insts = sorted({x for x in (sm.location, dm.location) if x})
        r = trk.propose(
            self.prog, pm.RecKind.BREED.value,
            cycle_id=self._cycle_id,
            animal_ids=[sm.id, dm.id], institutions=insts,
            rationale=f"pair kinship {float(res.K[m, f]):.4f} — "
                      f"proposed from the mate matrix",
            snapshot_id=snap.id)
        self.mark_dirty()
        self.eep.refresh()
        QMessageBox.information(
            self, "Draft recorded",
            f"{r.id}: breed {sm.id} × {dm.id} is now a DRAFT "
            f"recommendation on the Programme → Recommendations tab — "
            f"evidence snapshot {snap.id} ({snap.record_count} "
            f"records). It needs review and approval before it counts "
            f"as a programme decision.")

    # ------------------------------------------------------------------
    # What-if scenarios
    # ------------------------------------------------------------------
    def fill_whatif(self):
        res = self.res
        if not res:
            return
        from .planning import sexes
        males, females = sexes(res)
        self.whatif_rem.clear()
        self.whatif_rem.addItems(
            f"{res.animals[i].id}  ({res.animals[i].location or '—'})"
            for i in (res.pool_idx if res.pool_idx is not None
                      else res.living_idx))
        self.whatif_sire.clear()
        self.whatif_sire.addItems(res.animals[i].id for i in males)
        self.whatif_dam.clear()
        self.whatif_dam.addItems(res.animals[i].id for i in females)
        self.clear_whatif()

    def _id_of(self, combo):
        txt = combo.currentText().split("  (")[0].strip()
        return self.res.index.get(txt)

    def _whatif_add_rem(self):
        i = self._id_of(self.whatif_rem)
        if i is not None and i not in self._whatif_removed:
            self._whatif_removed.append(i)
            self._whatif_refresh_labels()

    def _whatif_add_off(self):
        m = self._id_of(self.whatif_sire)
        f = self._id_of(self.whatif_dam)
        if m is not None and f is not None:
            self._whatif_pairs.append((m, f))
            self._whatif_refresh_labels()

    def _whatif_refresh_labels(self):
        res = self.res
        self.whatif_removals.setText(
            "Removing: " + (", ".join(res.animals[i].id
                                     for i in self._whatif_removed)
                            or "none"))
        self.whatif_offspring.setText(
            "New offspring: " + (", ".join(
                f"{res.animals[m].id}×{res.animals[f].id}"
                for m, f in self._whatif_pairs) or "none"))

    def run_whatif(self):
        res = self.res
        if not res:
            return
        from .planning import pool_stats, scenario_stats, \
            juvenile_survival, scenario_explain
        surv, n_eval, _sv_num, _sv_cut, surv_unk = \
            juvenile_survival(res)
        cur = pool_stats(res, res.pool_idx if res.pool_idx is not None
                         else res.living_idx)
        try:
            sc = scenario_stats(res, remove=self._whatif_removed,
                                add_pairs=self._whatif_pairs,
                                survival=surv)
        except ValueError as ex:
            QMessageBox.warning(self, "Scenario unavailable", str(ex))
            return
        if self._whatif_pairs:
            self.whatif_surv.setText(
                f"Offspring enter at {surv * 100:.0f}% weight — the "
                f"studbook's survival-to-breeding-age rate "
                f"({n_eval} offspring evaluated)")
        rows = [
            ("Animals in pool", cur["n"], sc["n"], sc["n"] - cur["n"]),
            ("Gene diversity %", 100 * cur["gd"], 100 * sc["gd"],
             100 * (sc["gd"] - cur["gd"])),
            ("Founder genome equiv.", cur["fge"], sc["fge"],
             sc["fge"] - cur["fge"]),
            ("Mean inbreeding F", cur["mean_f"], sc["mean_f"],
             sc["mean_f"] - cur["mean_f"]),
            ("Mean kinship", cur["mean_mk"], sc["mean_mk"],
             sc["mean_mk"] - cur["mean_mk"]),
        ]
        self.whatif_tbl.setSortingEnabled(False)
        self.whatif_tbl.setRowCount(len(rows))
        empty_sc = not sc["n"]
        for r, (name, c, s, d) in enumerate(rows):
            self.whatif_tbl.setItem(r, 0, QTableWidgetItem(name))
            self.whatif_tbl.setItem(r, 1, _num(round(c, 4))
                                    if cur["n"]
                                    else QTableWidgetItem("unavailable"))
            if empty_sc and name != "Animals in pool":
                self.whatif_tbl.setItem(
                    r, 2, QTableWidgetItem("unavailable — "
                                           "no surviving population"))
                self.whatif_tbl.setItem(r, 3, QTableWidgetItem("—"))
                continue
            self.whatif_tbl.setItem(r, 2, _num(round(s, 4)))
            it = _num(round(d, 4))
            good = d > 0 if name in ("Animals in pool",
                                     "Gene diversity %",
                                     "Founder genome equiv.") \
                else d < 0
            if abs(d) > 1e-9:
                it.setBackground(QColor(205, 235, 205) if good
                                 else QColor(255, 215, 205))
            self.whatif_tbl.setItem(r, 3, it)
        surv_note = (f"the studbook's survival-to-breeding-age "
                     f"rate — {n_eval} evaluable offspring "
                     f"records"
                     + (f", {surv_unk} unclassifiable"
                        if surv_unk else ""))
        self.whatif_explain.setText("\n".join(
            "• " + s for s in scenario_explain(
                res, cur, sc, remove=self._whatif_removed,
                add_pairs=self._whatif_pairs, survival=surv,
                survival_note=surv_note)))

    def clear_whatif(self):
        self._whatif_removed = []
        self._whatif_pairs = []
        self._whatif_refresh_labels()
        self.whatif_tbl.setRowCount(0)
        self.whatif_surv.setText("")
        self.whatif_explain.setText("")

    def fill_map(self):
        while self.map_lay.count():
            it = self.map_lay.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        if self._map_widget:
            self._map_widget.deleteLater()
            self._map_widget = None
        try:
            from .map3d import Map3D
            self._map_widget = Map3D(self.res, self.sb)
            self.map_lay.addWidget(self._map_widget)
        except Exception as ex:
            self.map_lay.addWidget(QLabel(
                f"3D map unavailable in this environment: {ex}"))

    def fill_animals(self):
        res = self.res
        if not res:
            return
        idxs = list(res.living_idx) if self.chk_living.isChecked() \
            else list(range(len(res.animals)))
        order = sorted(idxs, key=lambda i: -res.F[i])
        liv = list(res.living_idx)
        mean_mk = float(res.MK[liv].mean()) if liv else 0.0
        self.animals_tbl.setSortingEnabled(False)
        self.animals_tbl.setRowCount(len(order))
        for r, i in enumerate(order):
            a = res.animals[i]
            code, sclass, _ = a.sex
            row = [a.id, sclass, a.birth_raw, a.location,
                   "Y" if (a.dead or a.death) else ""]
            for c, v in enumerate(row):
                self.animals_tbl.setItem(r, c, QTableWidgetItem(str(v)))
            self.animals_tbl.setItem(r, 5, _num(round(float(res.F[i]), 4)))
            mk = float(res.MK[i])
            self.animals_tbl.setItem(r, 6, _num(round(mk, 4)))
            self.animals_tbl.setItem(
                r, 7, QTableWidgetItem(_mk_reading(mk, mean_mk)))
            if res.F[i] >= 0.25:
                for c in range(8):
                    self.animals_tbl.item(r, c).setBackground(HI_F)
            elif res.F[i] >= 0.125:
                for c in range(8):
                    self.animals_tbl.item(r, c).setBackground(MED_F)
        self.animals_tbl.setSortingEnabled(True)

    def _managed_excl(self, scope="breed"):
        """IDs the coordinator has managed out of suggestions
        (Programme → Managed list)."""
        from ht_prog import status as mst
        return mst.excluded_ids(self.prog, scope) if self.prog \
            else set()

    def _managed_notes(self):
        from ht_prog import status as mst
        return mst.notes(self.prog) if self.prog else {}

    def fill_pairs(self):
        res = self.res
        if not res:
            return
        from .planning import (recommendations, pair_reading,
                               pair_explanation)
        pairs = recommendations(
            res, self.spin_pairs.value(),
            fertile_only=self.chk_fertile.isChecked(),
            same_location=self.chk_sameloc.isChecked(),
            exclude=self._managed_excl())
        self.pairs_tbl.setSortingEnabled(False)
        self.pairs_tbl.setRowCount(len(pairs))
        for r, (k, mk, m, f, n_off) in enumerate(pairs):
            sm, dm = res.animals[m], res.animals[f]
            self.pairs_tbl.setItem(r, 0, QTableWidgetItem(sm.id))
            self.pairs_tbl.setItem(r, 1, QTableWidgetItem(
                sm.location or "—"))
            self.pairs_tbl.setItem(r, 2, QTableWidgetItem(dm.id))
            self.pairs_tbl.setItem(r, 3, QTableWidgetItem(
                dm.location or "—"))
            kit = _num(round(k, 4))
            if k >= 0.125:
                kit.setBackground(HI_F if k >= 0.25 else MED_F)
            self.pairs_tbl.setItem(r, 4, kit)
            self.pairs_tbl.setItem(r, 5, _num(round(mk, 4)))
            off_it = _num(n_off)
            if n_off:
                off_it.setBackground(QColor(205, 235, 205))
                off_it.setToolTip(
                    "Proven pair — this sire and dam already have "
                    f"{n_off} offspring on record, so they're ranked "
                    "ahead of genetically-similar unproven pairs.")
            self.pairs_tbl.setItem(r, 6, off_it)
            self.pairs_tbl.setItem(r, 7, QTableWidgetItem(
                pair_explanation(res, m, f)))
        self.pairs_tbl.setSortingEnabled(True)

    def _mx_zoom(self, step):
        if self._mate_matrix:
            self._mate_matrix.set_zoom(self._mate_matrix.zoom * step)

    def _mx_picked(self, m, f):
        self._mx_show_pair(m, f)

    def _mx_show_pair(self, m, f):
        res = self.res
        k = float(res.K[m, f])
        sm, dm = res.animals[m], res.animals[f]
        from .planning import pair_reading
        self._mx_pair = (m, f)
        self.mx_male.setEditText(sm.id)
        self.mx_female.setEditText(dm.id)
        in_view = bool(self._mate_matrix
                       and self._mate_matrix.select_pair(m, f))
        self.mx_detail.setText(
            f"<b>{sm.id} × {dm.id}</b> — pair kinship {k:.4f} "
            f"(expected offspring F) · offspring MK ≈ "
            f"{0.5 * (float(res.MK[m]) + float(res.MK[f])):.4f} · "
            f"{sm.location or '—'} → {dm.location or '—'} · "
            f"{pair_reading(k)}"
            + (f" · parents F: {res.F[m]:.3f} / {res.F[f]:.3f}")
            + ("" if in_view else
               " · not on the current matrix view (filtered out)"))

    def _mx_inspect_manual(self):
        res = self.res
        if not res:
            return
        m = self._id_of(self.mx_male)
        f = self._id_of(self.mx_female)
        missing = ([self.mx_male.currentText() if m is None else ""] +
                   [self.mx_female.currentText() if f is None else ""])
        if m is None or f is None:
            self.mx_detail.setText(
                "Studbook ID not found: "
                + ", ".join(t for t in missing if t))
            return
        self._mx_show_pair(m, f)

    def _mx_pair_report(self):
        res = self.res
        if not res:
            return
        m = self._id_of(self.mx_male)
        f = self._id_of(self.mx_female)
        if m is None or f is None:
            if self._mx_pair:
                m, f = self._mx_pair
            else:
                self.mx_detail.setText(
                    "Enter a male and female studbook ID (or click a "
                    "matrix cell) before requesting a report.")
                return
        self._mx_show_pair(m, f)
        from .planning import pair_report
        sm, dm = res.animals[m], res.animals[f]
        html = pair_report(res, m, f, exclude=self._managed_excl(),
                           status_notes=self._managed_notes())
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Pairing report — {sm.id} × {dm.id}")
        dlg.resize(700, 640)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser(); tb.setHtml(html)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Save
                              | QDialogButtonBox.Close)
        bb.accepted.connect(lambda: self._save_pair_report(m, f))
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        btn_ai = bb.addButton("Copy AI briefing",
                              QDialogButtonBox.ActionRole)
        btn_ai.clicked.connect(
            lambda: self._copy_report_brief("pair", m, f))
        btn_air = bb.addButton("Copy AI briefing (real names)",
                               QDialogButtonBox.ActionRole)
        btn_air.setToolTip(
            "Same briefing but unmasked — the AI's reply needs no "
            "restore step, but the data leaves your machine with "
            "real institution and animal names")
        btn_air.clicked.connect(
            lambda: self._copy_report_brief("pair", m, f, anon=False))
        btn_rs = bb.addButton("Restore AI report…",
                              QDialogButtonBox.ActionRole)
        btn_rs.clicked.connect(
            lambda _=False: self._restore_ai_report())
        btn_em = bb.addButton("Transfer email…",
                              QDialogButtonBox.ActionRole)
        btn_em.setToolTip(
            "Draft a transfer-request email for this pair — paste "
            "into your mail client.")
        btn_em.clicked.connect(
            lambda: self._transfer_email_dialog(m, f))
        btn_pr = bb.addButton("Record pairing",
                              QDialogButtonBox.ActionRole)
        btn_pr.setToolTip(
            "Store this as a 'planned pair' on the coordinator's "
            "managed list — both animals are then withheld from "
            "other suggestions until cleared.")
        btn_pr.clicked.connect(lambda: self._record_pairing(m, f))
        dlg.exec()

    def _transfer_email_dialog(self, m, f):
        """Drafted transfer-request email for the pair — shown for
        review, 'Copy' puts subject+body on the clipboard."""
        from .planning import pair_transfer_email
        try:
            subj, body = pair_transfer_email(self.res, m, f)
        except Exception as ex:
            QMessageBox.critical(self, "Email draft failed", str(ex))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Transfer email draft")
        dlg.resize(560, 480)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(f"Subject: {subj}"))
        tb = QTextBrowser(); tb.setPlainText(body)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        btn = bb.addButton("Copy subject + body",
                           QDialogButtonBox.ActionRole)
        btn.clicked.connect(lambda: (
            QApplication.clipboard().setText(
                f"Subject: {subj}\n\n{body}"),
            self.statusBar().showMessage(
                "Email draft copied — paste into your mail client")))
        lay.addWidget(bb)
        dlg.exec()

    def _record_pairing(self, m, f):
        """Store the pair as a 'planned pair' on the coordinator's
        managed list — locked out of suggestions until cleared."""
        if self.prog is None:
            QMessageBox.information(
                self, "No programme",
                "The coordinator's managed list lives in the "
                "programme store — it is unavailable without a "
                "programme.")
            return
        from ht_prog import status as mst
        sm, dm = self.res.animals[m], self.res.animals[f]
        try:
            mst.set_status(self.prog, sm.id, "planned pair",
                           "local", partner=dm.id,
                           reason="recorded from the mate matrix "
                                  "report")
        except ValueError as ex:
            QMessageBox.critical(self, "Record failed", str(ex))
            return
        self.statusBar().showMessage(
            f"Pairing stored — {sm.id} planned with {dm.id} (both "
            "withheld from other suggestions until cleared)")
        QMessageBox.information(
            self, "Pairing recorded",
            f"{sm.id} planned with {dm.id}.\n\n"
            "Both animals are now withheld from mate reports, "
            "breeding suggestions and the optimiser until the "
            "record is cleared.\n\n"
            "View or clear it: Programme → Plan → Managed list.")

    def _copy_report_brief(self, kind, *idx, anon=True):
        """AI briefing pack for the pair/mate report. anon=True
        runs the same anonymize pipeline as the PedigreeGen-AI tab —
        'Import AI report'/'Restore AI report…' puts the real names
        back afterwards. anon=False copies the briefing unmasked:
        the reply needs no restore step, but real identifiers leave
        the machine."""
        from ht_ai import briefing as bf
        kw = {"exclude": self._managed_excl(),
              "status_notes": self._managed_notes()}
        if kind == "pair":
            text = bf.pair_briefing(self.res, *idx, sb=self.sb, **kw)
        else:
            text = bf.mate_briefing(self.res, *idx, sb=self.sb, **kw)
        detail = ""
        if anon and self.sb is not None:
            from ht_ai.anonymize import Anonymizer
            an = Anonymizer.load()
            text, counts = an.anonymize(text, self.sb)
            detail = (", ".join(f"{n} {c.lower()}"
                                for c, n in sorted(counts.items()))
                      or "nothing to mask")
        QApplication.clipboard().setText(text)
        if anon:
            QMessageBox.information(
                self, "AI briefing copied",
                f"The anonymized briefing is on the clipboard "
                f"({len(text):,} characters"
                + (f"; {detail} replaced" if detail else "") + ").\n\n"
                "Paste it into your AI tool (ChatGPT, Claude, a "
                "local model…), copy its reply, then use 'Restore "
                "AI report…' here (or 'Import AI report' in the "
                "PedigreeGen-AI tab) to put the real names back.")
        else:
            QMessageBox.information(
                self, "AI briefing copied — real names",
                f"The briefing is on the clipboard ({len(text):,} "
                "characters) with REAL institution and animal "
                "names.\n\nPaste it into your AI tool — the reply "
                "comes back already named, no restore step needed.")

    def _restore_ai_report(self):
        """Paste/import an AI's reply and swap the anonymized
        placeholders back to real names using the saved map — the
        same restore the PedigreeGen-AI tab does, offered inside the
        report windows for convenience."""
        from ht_ai.anonymize import Anonymizer
        text = QApplication.clipboard().text()
        source = "clipboard"
        if not text.strip():
            path, _ = QFileDialog.getOpenFileName(
                self, "Import AI report", "",
                "Reports (*.md *.txt);;All files (*)")
            if not path:
                return
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            source = path
        an = Anonymizer.load()
        restored, n = an.restore(text)
        leftover = an.unresolved(restored)
        dlg = QDialog(self)
        dlg.setWindowTitle("AI report — names restored")
        dlg.resize(760, 620)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(
            f"Restored {n} placeholder(s) from {source}"
            + (f" — still unresolved: {', '.join(leftover[:8])}"
               if leftover else "")))
        tb = QTextBrowser()
        tb.setMarkdown(restored)     # renders headings/tables/bold
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Save
                              | QDialogButtonBox.Close)
        bb.accepted.connect(
            lambda: self._save_restored_report(restored))
        bb.rejected.connect(dlg.reject)
        btn_copy = bb.addButton("Copy formatted",
                                QDialogButtonBox.ActionRole)
        btn_copy.setToolTip(
            "Rich copy — headings, bold and tables paste "
            "properly into Word and email")

        def _copy_rich():
            mime = QMimeData()
            mime.setText(restored)
            mime.setHtml(tb.toHtml())
            QApplication.clipboard().setMimeData(mime)

        btn_copy.clicked.connect(_copy_rich)
        lay.addWidget(bb)
        dlg.exec()

    def _save_restored_report(self, text):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save AI report", "ai_report.md",
            "Markdown (*.md);;Text (*.txt)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.statusBar().showMessage(f"Saved {path}")

    def _save_pair_report(self, m, f):
        sm, dm = self.res.animals[m], self.res.animals[f]
        path, filt = QFileDialog.getSaveFileName(
            self, "Save pairing report",
            f"pairing_{sm.id}x{dm.id}.html",
            "HTML report (*.html);;Word document (*.doc);;"
            "PDF document (*.pdf);;Plain text memo (*.txt);;"
            "AI briefing — anonymized (*.md);;"
            "AI briefing — real names (*.md)")
        if not path:
            return
        low = path.lower()
        try:
            kw = {"exclude": self._managed_excl(),
                  "status_notes": self._managed_notes()}
            content = None
            if low.endswith(".md") or "AI briefing" in filt:
                from ht_ai import briefing as bf
                if not low.endswith(".md"):
                    path += ".md"
                content = bf.pair_briefing(
                    self.res, m, f, sb=self.sb, **kw)
                if "real names" not in filt and self.sb is not None:
                    from ht_ai.anonymize import Anonymizer
                    content, _c = Anonymizer.load().anonymize(
                        content, self.sb)
            elif low.endswith(".txt"):
                from .planning import pair_report_text
                content = pair_report_text(self.res, m, f, **kw)
            elif low.endswith(".pdf") or "PDF" in filt:
                from .planning import pair_report
                if not low.endswith(".pdf"):
                    path += ".pdf"
                doc = QTextDocument()
                doc.setHtml(pair_report(self.res, m, f, **kw))
                printer = QPrinter(QPrinter.HighResolution)
                printer.setOutputFormat(QPrinter.PdfFormat)
                printer.setOutputFileName(path)
                doc.print_(printer)
            else:
                from .planning import pair_report
                content = pair_report(self.res, m, f, **kw)
                if "Word" in filt \
                        and not low.endswith((".doc", ".html")):
                    path += ".doc"
                elif not low.endswith((".html", ".doc")):
                    path += ".html"
                if path.lower().endswith(".doc"):
                    # Word opens HTML .doc files — the charset meta
                    # keeps — → × and friends intact
                    content = content.replace(
                        "<html>",
                        "<html><head><meta http-equiv='Content-Type' "
                        "content='text/html; charset=utf-8'></head>",
                        1)
            if content is not None:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
        except OSError as ex:
            QMessageBox.critical(self, "Save failed", str(ex))
            return
        self.statusBar().showMessage(f"Pairing report saved: {path}")

    def _mx_mate_report(self):
        """Single-animal mate report: every living opposite-sex
        bird, available or not, the reasons each pairing would be
        a good match or not — ending in a summary."""
        res = self.res
        if not res:
            return
        i = self._id_of(self.mx_any)
        if i is None:
            txt = self.mx_any.currentText().strip()
            self.mx_detail.setText(
                "Enter a living bird's studbook ID for the mate "
                f"report"
                + (f" — '{txt}' was not found." if txt else "."))
            return
        from .planning import mate_report
        a = res.animals[i]
        html = mate_report(res, i, exclude=self._managed_excl(),
                           status_notes=self._managed_notes())
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Mate prospects — {a.id}")
        dlg.resize(980, 640)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser(); tb.setHtml(html)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Save
                              | QDialogButtonBox.Close)
        bb.accepted.connect(lambda: self._save_mate_report(i))
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        btn_ai = bb.addButton("Copy AI briefing",
                              QDialogButtonBox.ActionRole)
        btn_ai.clicked.connect(
            lambda: self._copy_report_brief("mate", i))
        btn_air = bb.addButton("Copy AI briefing (real names)",
                               QDialogButtonBox.ActionRole)
        btn_air.setToolTip(
            "Same briefing but unmasked — the AI's reply needs no "
            "restore step, but the data leaves your machine with "
            "real institution and animal names")
        btn_air.clicked.connect(
            lambda: self._copy_report_brief("mate", i, anon=False))
        btn_rs = bb.addButton("Restore AI report…",
                              QDialogButtonBox.ActionRole)
        btn_rs.clicked.connect(
            lambda _=False: self._restore_ai_report())
        dlg.exec()

    def _save_mate_report(self, i):
        a = self.res.animals[i]
        path, filt = QFileDialog.getSaveFileName(
            self, "Save mate report",
            f"mates_{a.id}.html",
            "HTML report (*.html);;Word document (*.doc);;"
            "PDF document (*.pdf);;Plain text memo (*.txt);;"
            "AI briefing — anonymized (*.md);;"
            "AI briefing — real names (*.md)")
        if not path:
            return
        low = path.lower()
        try:
            kw = {"exclude": self._managed_excl(),
                  "status_notes": self._managed_notes()}
            content = None
            if low.endswith(".md") or "AI briefing" in filt:
                from ht_ai import briefing as bf
                if not low.endswith(".md"):
                    path += ".md"
                content = bf.mate_briefing(
                    self.res, i, sb=self.sb, **kw)
                if "real names" not in filt and self.sb is not None:
                    from ht_ai.anonymize import Anonymizer
                    content, _c = Anonymizer.load().anonymize(
                        content, self.sb)
            elif low.endswith(".txt"):
                from .planning import mate_report_text
                content = mate_report_text(self.res, i, **kw)
            elif low.endswith(".pdf") or "PDF" in filt:
                from .planning import mate_report
                if not low.endswith(".pdf"):
                    path += ".pdf"
                doc = QTextDocument()
                doc.setHtml(mate_report(self.res, i, **kw))
                printer = QPrinter(QPrinter.HighResolution)
                printer.setOutputFormat(QPrinter.PdfFormat)
                printer.setOutputFileName(path)
                doc.print_(printer)
            else:
                from .planning import mate_report
                content = mate_report(self.res, i, **kw)
                if "Word" in filt \
                        and not low.endswith((".doc", ".html")):
                    path += ".doc"
                elif not low.endswith((".html", ".doc")):
                    path += ".html"
                if path.lower().endswith(".doc"):
                    content = content.replace(
                        "<html>",
                        "<html><head><meta http-equiv='Content-Type' "
                        "content='text/html; charset=utf-8'></head>",
                        1)
            if content is not None:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
        except OSError as ex:
            QMessageBox.critical(self, "Save failed", str(ex))
            return
        self.statusBar().showMessage(f"Mate report saved: {path}")

    def _report_dialog(self, title, html, save_fn,
                       default="report"):
        """Shared 'HTML report in a dialog' shell used by the
        pairs/survey reports — Save routes through save_fn."""
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.resize(980, 640)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser(); tb.setHtml(html)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Save
                              | QDialogButtonBox.Close)
        bb.accepted.connect(save_fn)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def _save_report_file(self, title, default, html_fn, text_fn):
        """HTML/Word/PDF/TXT save for reports without a dedicated
        format — same conventions as the pair/mate report saves."""
        path, filt = QFileDialog.getSaveFileName(
            self, f"Save {title}", f"{default}.html",
            "HTML report (*.html);;Word document (*.doc);;"
            "PDF document (*.pdf);;Plain text memo (*.txt)")
        if not path:
            return
        low = path.lower()
        try:
            content = None
            if low.endswith(".txt"):
                content = text_fn()
            elif low.endswith(".pdf") or "PDF" in filt:
                if not low.endswith(".pdf"):
                    path += ".pdf"
                doc = QTextDocument()
                doc.setHtml(html_fn())
                printer = QPrinter(QPrinter.HighResolution)
                printer.setOutputFormat(QPrinter.PdfFormat)
                printer.setOutputFileName(path)
                doc.print_(printer)
            else:
                content = html_fn()
                if "Word" in filt \
                        and not low.endswith((".doc", ".html")):
                    path += ".doc"
                elif not low.endswith((".html", ".doc")):
                    path += ".html"
                if path.lower().endswith(".doc"):
                    content = content.replace(
                        "<html>",
                        "<html><head><meta http-equiv='Content-Type' "
                        "content='text/html; charset=utf-8'></head>",
                        1)
            if content is not None:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
        except OSError as ex:
            QMessageBox.critical(self, "Save failed", str(ex))
            return
        self.statusBar().showMessage(f"{title} saved: {path}")

    def _pairs_kwargs(self):
        """managed-list kwargs (+ programme pairings) for the
        pairs/survey engines."""
        kw = {"exclude": self._managed_excl(),
              "status_notes": self._managed_notes()}
        if self.prog is not None:
            from ht_prog import status as mst
            kw["programme_pairs"] = mst.pair_registry(self.prog)
            kw["conflicts"] = mst.conflicts(self.prog)
        return kw

    def _mx_pairs_report(self):
        """Breeding-pairs report: stored pairings plus every
        recorded sire × dam pair with offspring."""
        res = self.res
        if not res:
            return
        from .planning import breeding_pairs_report, \
            breeding_pairs_text
        kw = self._pairs_kwargs()
        self._report_dialog(
            "Breeding pairs", breeding_pairs_report(res, **kw),
            lambda: self._save_report_file(
                "Breeding pairs report", "breeding_pairs",
                lambda: breeding_pairs_report(res, **kw),
                lambda: breeding_pairs_text(res, **kw)))

    def _mx_survey_report(self):
        """All-animals mate survey — watchlist first, then one
        line per living sexed animal."""
        res = self.res
        if not res:
            return
        from .planning import survey_report, survey_report_text
        kw = {"exclude": self._managed_excl(),
              "status_notes": self._managed_notes()}
        self.statusBar().showMessage(
            "Surveying every living sexed animal — large "
            "collections take a moment…")
        self._report_dialog(
            "Mate survey", survey_report(res, **kw),
            lambda: self._save_report_file(
                "Mate survey", "mate_survey",
                lambda: survey_report(res, **kw),
                lambda: survey_report_text(res, **kw)))

    def _mx_export_png(self):
        """The mate-matrix widget rendered to a PNG file."""
        mm = self._mate_matrix
        if mm is None:
            return
        path, _f = QFileDialog.getSaveFileName(
            self, "Export mate matrix", "mate_matrix.png",
            "PNG image (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if mm.grab().save(path, "PNG"):
            self.statusBar().showMessage(f"Matrix saved: {path}")
        else:
            QMessageBox.critical(self, "Export failed",
                                 "Could not write the image.")

    def _mx_export_csv(self):
        """Male × female kinship values behind the visible matrix
        as a spreadsheet."""
        mm = self._mate_matrix
        if mm is None:
            return
        path, _f = QFileDialog.getSaveFileName(
            self, "Export matrix values", "mate_matrix_kinship.csv",
            "CSV (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        res = self.res
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("female \\ male,"
                         + ",".join(res.animals[m].id
                                    for m in mm.males) + "\n")
                for r, f in enumerate(mm.females):
                    fh.write(res.animals[f].id + "," + ",".join(
                        f"{float(mm.Km[r, c]):.4f}"
                        for c in range(len(mm.males))) + "\n")
        except OSError as ex:
            QMessageBox.critical(self, "Export failed", str(ex))
            return
        self.statusBar().showMessage(f"Matrix values saved: {path}")

    def fill_matrix(self):
        res = self.res
        if not res:
            return
        try:
            from .matematrix import MateMatrix
            # refresh the location list for this book, keeping the
            # selection when it's still valid
            prev = self.mx_loc.currentText()
            locs = sorted({res.animals[i].location
                           for i in (res.pool_idx if res.pool_idx
                                     is not None else res.living_idx)
                           if res.animals[i].location})
            self.mx_loc.blockSignals(True)
            self.mx_loc.clear()
            self.mx_loc.addItem("All")
            self.mx_loc.addItems(locs)
            self.mx_loc.setCurrentIndex(
                max(0, self.mx_loc.findText(prev)))
            self.mx_loc.blockSignals(False)
            old = self.mx_scroll.takeWidget()
            if old:
                old.deleteLater()
            loc = self.mx_loc.currentText()
            try:
                from ht_prog import suggest as _sug
                hi = _sug.pair_cells(
                    self.prog, self.sb, res,
                    None if loc == "All" else loc)
            except Exception:
                hi = set()
            self._mate_matrix = MateMatrix(
                res,
                fertile_only=self.chk_mx_fertile.isChecked(),
                include_ineligible=self.chk_mx_inel.isChecked(),
                location=None if loc == "All" else loc,
                exclude=self._managed_excl(),
                highlight=hi)
            self._mate_matrix.set_cb(self.chk_mx_cb.isChecked())
            self._mate_matrix.pair_picked.connect(self._mx_picked)
            # manual-entry lists cover every sexed pool animal —
            # sterile/contracepted animals stay inspectable even
            # though they can never be recommendations
            from .planning import sexes
            males_all, females_all = sexes(res, include_ineligible=True)
            for combo, idxs in ((self.mx_male, males_all),
                                (self.mx_female, females_all)):
                prev_txt = combo.currentText()
                combo.clear()
                combo.addItems(
                    f"{res.animals[i].id}  "
                    f"({res.animals[i].location or '—'})"
                    for i in idxs)
                combo.setEditText(prev_txt)
            # the mate-report picker offers every recorded-living
            # sexed animal, not just the pool — the report itself
            # judges each candidate's availability
            any_liv = sorted(
                (i for i in range(len(res.animals))
                 if not res.animals[i].dead
                 and not res.animals[i].death
                 and res.animals[i].sex[0]
                 in MALE_CODES | FEMALE_CODES),
                key=lambda i: res.animals[i].id)
            prev_txt = self.mx_any.currentText()
            self.mx_any.clear()
            self.mx_any.addItems(
                f"{res.animals[i].id}  "
                f"({res.animals[i].sex[1][0]}, "
                f"{res.animals[i].location or '—'})"
                for i in any_liv)
            self.mx_any.setEditText(prev_txt)
            nm, nf = (len(self._mate_matrix.males),
                      len(self._mate_matrix.females))
            if nm and nf:
                self.mx_scroll.setWidget(self._mate_matrix)
            else:
                self.mx_scroll.setWidget(QLabel(
                    f"No pairs to show — {nm} living males × "
                    f"{nf} living females"
                    + (f" at {loc}" if loc != "All" else "")
                    + (", breeding-age only"
                       if self.chk_mx_fertile.isChecked() else "")
                    + ". Widen the filters or load a studbook with "
                      "living animals of both sexes."))
            self.btn_mx_in.setEnabled(True)
            self.btn_mx_out.setEnabled(True)
            self.btn_mx_pair.setEnabled(True)
            self.btn_mx_report.setEnabled(True)
            self.btn_mx_why.setEnabled(True)
            self.btn_mx_prop.setEnabled(True)
            self.btn_mx_mates.setEnabled(True)
            self.btn_mx_pairs.setEnabled(True)
            self.btn_mx_survey.setEnabled(True)
            self.btn_mx_png.setEnabled(True)
            self.btn_mx_csv.setEnabled(True)
            nel = sum(1 for e in self._mate_matrix.elig_m if not e) \
                + sum(1 for e in self._mate_matrix.elig_f if not e)
            n_mgd = len(self._managed_excl())
            self.mx_detail.setText(
                f"{nm} living males × {nf} living females"
                + (f" at {loc}" if loc != "All" else "")
                + (" — breeding-age only"
                   if self.chk_mx_fertile.isChecked() else "")
                + (f" — {n_mgd} managed animals withheld (Programme "
                   "→ Managed list)" if n_mgd else "")
                + (f" — {nel} ineligible (grey, informational)"
                   if nel else "")
                + " — click a cell to inspect a pairing.")
        except Exception as ex:
            import traceback
            traceback.print_exc()
            self.mx_scroll.setWidget(QLabel(
                f"Mate matrix unavailable: {ex}"))

    def fill_founders(self):
        res = self.res
        if not res:
            return
        order = sorted(range(len(res.founders)),
                       key=lambda k: -res.contrib[k])
        self.founders_tbl.setSortingEnabled(False)
        self.founders_tbl.setRowCount(len(order))
        for r, k in enumerate(order):
            i = res.founders[k]
            a = res.animals[i]
            wild = g.classify_parent(a.sire) == "wild" \
                and g.classify_parent(a.dam) == "wild"
            self.founders_tbl.setItem(r, 0, QTableWidgetItem(a.id))
            self.founders_tbl.setItem(r, 1, QTableWidgetItem(
                "wild-caught" if wild else "pseudo-founder"))
            pct = 100 * float(res.contrib[k])
            self.founders_tbl.setItem(r, 2, _num(round(pct, 2)))
            self.founders_tbl.setItem(
                r, 3, QTableWidgetItem(_contrib_reading(pct, wild)))
        self.founders_tbl.setSortingEnabled(True)

        self.btn_founders_chart.setEnabled(True)

    def _founder_chart(self):
        res = self.res
        top = sorted(range(len(res.founders)),
                     key=lambda k: -res.contrib[k])[:30]
        cats, wild_v, unk_v = [], [], []
        for k in top:
            a = res.animals[res.founders[k]]
            wild = g.classify_parent(a.sire) == "wild" \
                and g.classify_parent(a.dam) == "wild"
            pct = 100 * float(res.contrib[k])
            cats.append(a.id)
            wild_v.append(pct if wild else 0.0)
            unk_v.append(0.0 if wild else pct)
        return bar_chart(
            "Founder share of the living gene pool (top 30)",
            cats, [("wild-caught", wild_v, WILD),
                   ("unknown parents", unk_v, PSEUDO)],
            "% of gene pool")

    def show_founder_chart(self):
        if self.res:
            chart_modal(self, self._founder_chart(),
                        "Founder contribution")

    def fill_projection(self):
        res = self.res
        if not res:
            return
        ne = g.ne_sex_ratio(res)
        cur = dict(g.project_gd(res, ne, self.spin_years.value()))
        dbl = dict(g.project_gd(res, 2 * ne, self.spin_years.value()))
        years = sorted(cur)
        self.proj_tbl.setSortingEnabled(False)
        self.proj_tbl.setRowCount(len(years))
        for r, t in enumerate(years):
            self.proj_tbl.setItem(r, 0, _num(t))
            self.proj_tbl.setItem(r, 1, _num(round(cur[t], 1)))
            self.proj_tbl.setItem(r, 2, _num(round(dbl[t], 1)))
            self.proj_tbl.setItem(r, 3, QTableWidgetItem(
                _gd_reading(cur[t], dbl[t])))
        self.proj_tbl.setSortingEnabled(True)
        self.btn_proj_chart.setEnabled(bool(years))

    def show_proj_chart(self):
        res = self.res
        if not res:
            return
        ne = g.ne_sex_ratio(res)
        yrs = self.spin_years.value()
        chart_modal(self, line_chart(
            "Gene-diversity decay (drift only)",
            [(f"GD% at Ne = {ne:.1f}",
              g.project_gd(res, ne, yrs)),
             (f"GD% at Ne = {2 * ne:.1f}",
              g.project_gd(res, 2 * ne, yrs))],
            "Years ahead", "GD % retained"), "GD projection")

    def fill_charts(self):
        if not self.res:
            return
        for b in self._chart_btns:
            b.setEnabled(True)

    def show_f_chart(self):
        res = self.res
        if res:
            chart_modal(self, histogram(
                "Inbreeding F — analysis population",
                [float(res.F[i]) for i in (res.pool_idx if res.pool_idx
                                           is not None
                                           else res.living_idx)], "F"),
                "F distribution")

    def show_mk_chart(self):
        res = self.res
        if res:
            chart_modal(self, histogram(
                "Mean kinship — analysis population",
                [float(res.MK[i]) for i in (res.pool_idx if res.pool_idx
                                            is not None
                                            else res.living_idx)], "MK"),
                "MK distribution")

    def show_pyr_chart(self):
        res = self.res
        if not res:
            return
        today = dt.date.today()
        ages_m, ages_f, ages_u = [], [], []
        buckets = {"Males": {}, "Females": {}, "Unknown sex": {}}
        for i in res.living_idx:
            a = res.animals[int(i)]
            if not a.birth:
                continue
            age = (today - a.birth).days / 365.25
            code = a.sex[0]
            grp = ("Males" if code in MALE_CODES
                   else "Females" if code in FEMALE_CODES
                   else "Unknown sex")
            (ages_m if grp == "Males" else ages_f if grp == "Females"
             else ages_u).append(age)
            buckets[grp].setdefault(int(age), []).append(a)
        nb = int(max(ages_m + ages_f + ages_u, default=0)) + 1
        chart_modal(self, age_pyramid(
            "Living population — age × sex",
            ages_m, ages_f, ages_u,
            on_pick=lambda idx, name: self._pyramid_pick(
                idx, name, buckets)), "Age-sex pyramid",
            min_chart_height=max(0, min(nb, 200) * 24))

    def _pyramid_pick(self, year, set_name, buckets):
        """Modal listing the living animals in one pyramid cell."""
        animals = sorted(buckets.get(set_name, {}).get(int(year), []),
                         key=lambda a: a.id)
        dlg = QDialog(self)
        dlg.setWindowTitle(
            f"{set_name} — age {int(year)}y ({len(animals)})")
        dlg.resize(720, 520)
        dlg.setSizeGripEnabled(True)
        lay = QVBoxLayout(dlg)
        tbl = _tbl(["ID", "Sex", "Age", "Birth", "Location", "GAN"])
        tbl.setSortingEnabled(False)
        tbl.setRowCount(len(animals))
        today = dt.date.today()
        for r, a in enumerate(animals):
            cells = [a.id, a.sex[1],
                     f"{(today - a.birth).days / 365.25:.1f}",
                     a.birth.isoformat() if a.birth else "",
                     a.location or "", a.gan or ""]
            for c, v in enumerate(cells):
                tbl.setItem(r, c, QTableWidgetItem(str(v)))
        tbl.setSortingEnabled(True)
        lay.addWidget(tbl)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def show_charts_guide(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Reading the charts")
        dlg.resize(660, 580)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setHtml(CHARTS_GUIDE)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def fill_flags(self):
        res = self.res
        if not res:
            return
        flags = g.anomaly_flags(res)
        sev_rank = {"error": 0, "warn": 1, "info": 2}
        flags.sort(key=lambda f: sev_rank.get(f[0], 3))
        sev_col = {"error": QColor(255, 205, 205),
                   "warn": QColor(255, 235, 190),
                   "info": QColor(210, 230, 255)}
        by_id = {a.id: a for a in res.animals}
        self.flags_tbl.setSortingEnabled(False)
        self.flags_tbl.setRowCount(len(flags) or 1)
        if not flags:
            self.flags_tbl.setSpan(0, 0, 1, 5)
            it = QTableWidgetItem("No genetic anomalies detected — "
                                  "no high inbreeding and no "
                                  "over-represented pseudo-founders.")
            it.setFlags(Qt.ItemIsEnabled)
            self.flags_tbl.setItem(0, 0, it)
            self.flags_tbl.setSortingEnabled(True)
            return
        self.flags_tbl.setSpan(0, 0, 1, 1)
        for r, (sev, ids, msg) in enumerate(flags):
            a = by_id.get(ids[0])
            cells = [QTableWidgetItem(sev),
                     QTableWidgetItem(", ".join(ids)),
                     QTableWidgetItem(a.location if a else ""),
                     QTableWidgetItem(
                         (a.gan if a else "") or "")]
            cells.append(QTableWidgetItem(msg))
            for c, it in enumerate(cells):
                it.setBackground(sev_col.get(sev, QColor(255, 255, 255)))
                self.flags_tbl.setItem(r, c, it)
        self.flags_tbl.setSortingEnabled(True)

    # ------------------------------------------------------------------
    # Demographics + gene drop
    # ------------------------------------------------------------------
    def fill_demo(self):
        res = self.res
        if not res:
            return
        from .planning import census_trend, growth_lambda
        years, born, died, living = census_trend(res)
        self.census_tbl.setRowCount(len(years))
        for r, y in enumerate(years):
            self.census_tbl.setItem(r, 0, _num(y))
            self.census_tbl.setItem(r, 1, _num(born[r]))
            self.census_tbl.setItem(r, 2, _num(died[r]))
            self.census_tbl.setItem(r, 3, _num(living[r]))
        lam = growth_lambda(res)
        gt = g.generation_time(res)
        trend = ("growing" if lam and lam > 1.02
                 else "declining" if lam and lam < 0.98
                 else "stable")
        self.demo_lbl.setText(
            f"Generation time ~{gt:.1f} yrs · "
            f"recent growth λ ≈ {lam:.3f} ({trend})"
            if lam else
            f"Generation time ~{gt:.1f} yrs — too few years for λ")
        self.btn_census_chart.setEnabled(True)
        self.btn_genedrop.setEnabled(True)

    def show_census_chart(self):
        res = self.res
        if not res:
            return
        from .planning import census_trend
        years, born, died, living = census_trend(res)
        chart_modal(self, line_chart(
            "Population size over time",
            [("Born / year", list(zip(years, born))),
             ("Died / year", list(zip(years, died))),
             ("Est. living", list(zip(years, living)))],
            "Year", "Animals"), "Census trend")

    def show_genedrop(self):
        res = self.res
        if not res:
            return
        from .planning import gene_drop
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            per_f, retention = gene_drop(res, reps=200)
        finally:
            QApplication.restoreOverrideCursor()
        if retention is None:
            QMessageBox.warning(
                self, "Gene drop unavailable",
                "Withheld — the pedigree failed identity/acyclicity "
                "checks:\n\n· " + "\n· ".join(res.blocked))
            return
        lost = [(res.animals[res.founders[k]].id, p)
                for k, p in enumerate(per_f) if p < 0.5]
        lost.sort(key=lambda t: t[1])
        txt = (f"<b>Allelic retention (simulated): "
               f"{100.0 * retention:.1f}%</b> of founder lineages are "
               f"still represented in the living pool after random "
               f"segregation over 200 runs.<br><br>")
        if lost:
            txt += ("<b>Founders at risk of disappearing "
                    "(present in &lt;50% of runs):</b><br>")
            txt += "<br>".join(f"• {fid} — retained in "
                              f"{100.0 * p:.0f}% of runs"
                              for fid, p in lost[:20])
        else:
            txt += ("No founder lineage is at serious risk — every "
                    "founder's alleles survive in most simulated "
                    "segregations.")
        dlg = QDialog(self)
        dlg.setWindowTitle("Gene-drop simulation")
        dlg.resize(560, 460)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser(); tb.setHtml(txt)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def _gen_briefing(self, full_pedigree=False):
        res = self.res
        if not res:
            return None
        from ht_qc.checks import run_checks
        return gen_briefing(
            res, g.candidate_pairs(res, 15),
            g.project_gd(res, g.ne_sex_ratio(res)),
            g.anomaly_flags(res),
            sb=self.sb, issues=run_checks(self.sb),
            full_pedigree=full_pedigree)

    def show_help(self):
        from ht_qc.helpbrowser import show_help
        show_help("PedigreeGen", self)

    def start_tour(self, guide_id):
        """'Guided tour' links in the help centre's walkthroughs start
        an on-screen spotlight tour over the real controls."""
        from .tour import start
        start(self, guide_id)

    # Walkthrough "Go →" targets (ht_qc.guides) -> real screens
    _GO_TABS = {
        "animals": "Animals (F & MK)", "suggest": "Breeding suggestions",
        "mx": "Mate matrix", "founders": "Founders",
        "proj": "GD projection", "whatif": "What-if",
        "demo": "Demographics", "charts": "Charts",
        "map": "3D map", "flags": "Anomaly flags",
        "ai": "AI report",
    }
    _GO_PROG = {
        "prog": ("Today", ""),
        "prog-recs": ("Plan", "Recommendations"),
        "prog-managed": ("Plan", "Managed list"),
        "prog-suit": ("Plan", "Suitability"),
        "prog-coll": ("Collections", "Collections"),
        "prog-packs": ("Collections", "Packs & returns"),
        "prog-out": ("Record", "Outcomes"),
        "prog-space": ("Record", "Space"),
        "prog-cycle": ("Year", "Annual cycle"),
        "prog-review": ("Year", "Review pack"),
        "prog-setup": ("Setup", ""),
    }

    _GO_KEYS = set(_GO_TABS) | set(_GO_PROG)

    def _goto(self, key):
        if key in self._GO_PROG:
            self.eep.go(*self._GO_PROG[key])
            return
        name = self._GO_TABS.get(key)
        if name:
            for i in range(self.tabs.count()):
                if self.tabs.tabText(i) == name:
                    self.tabs.setCurrentIndex(i)
                    return

    def about(self):
        QMessageBox.about(
            self, "About PedigreeGen",
            "PedigreeGen — Horstmann Trust Toolkit.\n\n"
            "Computes kinship, inbreeding, mean kinship, founder "
            "contributions and gene diversity from studbook exports, "
            "with breeding recommendations, a mate matrix, what-if "
            "scenarios and demographics.\n\n"
            "PMx itself is © Species Conservation Toolkit Initiative. "
            "This is an independent companion tool.\n\n"
            f"Version {_VERSION}\n"
            f"Build {_BUILD_ID}")

    def export_recfile(self):
        """PMx-format committed pairing plan — identical rows to the
        web app's RecFile (planning.recfile_rows is the shared
        implementation)."""
        res = self.res
        if not res:
            return
        from .planning import recfile_rows
        path, _ = QFileDialog.getSaveFileName(
            self, "Save PMx pairing plan", "RecFile.txt",
            "PMx RecFile (*.txt)")
        if not path:
            return
        try:
            rows = recfile_rows(res, self.spin_pairs.value())
        except ValueError as ex:
            QMessageBox.warning(self, "RecFile unavailable", str(ex))
            return
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("Unique ID;Disposition;New Location;Breeding;"
                     "With;#offspring;Recs Notes\n")
            for row in rows:
                fh.write(";".join(row) + "\n")
        self.statusBar().showMessage(
            f"RecFile written: {path} — {len(rows)} committed "
            f"pairing(s)")

    def export_csv(self):
        if not self.res:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export genetics table", "genetics.csv",
            "CSV files (*.csv)")
        if not path:
            return
        import csv
        res = self.res
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["StudbookID", "Sex", "Birth", "Location", "Dead",
                        "F", "MeanKinship"])
            for i, a in enumerate(res.animals):
                w.writerow([a.id, a.sex[1], a.birth_raw, a.location,
                            a.dead or bool(a.death),
                            f"{res.F[i]:.4f}", f"{res.MK[i]:.4f}"])
        self.statusBar().showMessage(f"Exported {path}")


def main():
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    app.setApplicationName("Pedigree Genetics")
    app.setStyleSheet(STYLESHEET)
    mw = MainWindow()
    mw.show()
    if len(sys.argv) > 1:
        mw.load(sys.argv[1])
    sys.exit(app.exec())
