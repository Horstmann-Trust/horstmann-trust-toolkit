"""UI dogfood — drive every EEP tab's real buttons offscreen against
the sample 824-animal studbook. Modals are patched to auto-accept;
the point is catching crashes/broken wiring, not semantics (unit
tests cover those)."""
import os, sys, tempfile, json, datetime

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# labels can contain non-ASCII (e.g. the − zoom button) — never let a
# console codec turn a passing step into a crash while reporting it
sys.stdout.reconfigure(errors="replace")

from PySide6.QtWidgets import (QApplication, QMessageBox, QDialog,
                               QFileDialog, QInputDialog, QPushButton,
                               QTableWidget, QComboBox)

TMP = tempfile.mkdtemp()

# --- modal patching -------------------------------------------------------
QMessageBox.information = staticmethod(lambda *a, **k: None)
QMessageBox.warning = staticmethod(lambda *a, **k: None)
QMessageBox.critical = staticmethod(lambda *a, **k: None)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QDialog.exec = lambda self: 1
QInputDialog.getText = staticmethod(lambda *a, **k: ("DOGFOOD", True))
QInputDialog.getItem = staticmethod(lambda *a, **k: (a[3][0] if a[3] else "", True))
QInputDialog.getInt = staticmethod(lambda *a, **k: (1, True))
QFileDialog.getSaveFileName = staticmethod(
    lambda *a, **k: (os.path.join(TMP, "out"), ""))
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: TMP)
OPEN_PATH = [None]
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (OPEN_PATH[0], ""))

app = QApplication([])
from ht_gen.app import MainWindow
from ht_prog import model as M
from ht_prog import tracker as trk, suitability as suit, outcomes, space, updates

errors = []
def step(name, fn):
    try:
        fn()
        print("ok   ", name)
    except Exception as ex:
        errors.append((name, repr(ex)))
        print("FAIL ", name, repr(ex))

w = MainWindow()

# 1. real load path -------------------------------------------------------
step("load zims", lambda: w.load("sample_exports/demo.zims"))
print("   animals:", len(w.sb.animals) if w.sb else None,
      "| res:", bool(w.res), "| blocked:", getattr(w.res, "blocked", None))

# 2. programme/cycle prerequisites ----------------------------------------
def _setup():
    w.prog.programme.name = "Artiodactyla EEP"
    w.prog.programme.actors["boss"] = M.Role.APPROVER.value
    w.prog.cycles.append(M.Cycle(id="cyc-1", name="2026",
                                 census_date="2026-01-01"))
    w.set_cycle("cyc-1")
    w.prog.make_snapshot(w.sb, "cyc-1")
step("programme setup", _setup)

# 3. seed domain state through the real domain calls ----------------------
def _seed():
    p = w.res.pool_idx if w.res.pool_idx is not None else w.res.living_idx
    a1 = w.res.animals[p[0]].id
    a2 = w.res.animals[p[1]].id
    suit.add_assessment(w.prog, "animal", [a1],
                        "reproductive restriction", "unsuitable",
                        value_text="contraception on record",
                        hard_block=True)
    r = trk.propose(w.prog, "breed", animal_ids=[a1, a2],
                    cycle_id="cyc-1", snapshot_id=w.prog.snapshots[-1].id)
    trk.add_action(w.prog, r.id, "confirm IDs", deadline="2020-01-01")
    at = outcomes.new_attempt(w.prog, a1, a2, institution="X")
    outcomes.add_event(w.prog, at.id, "eggs/young produced", count=2)
    u = space.add_unit(w.prog, "LUSAKA", "pen 1", capacity=8,
                       group_ok=True)
    space.add_reservation(w.prog, u.id, [a1, a2], purpose="pairing")
    space.run_scenario(w.prog, w.res, M.ScenarioSpec(
        id="scn-1", name="baseline", horizon_years=5,
        births_per_year=4.0, survival=0.9, moves=[]))
    req, pkg = updates.issue_return(w.prog, w.sb, "LUSAKA", "2026Q4")
    ret = os.path.join(TMP, "ret.json")
    pkg["animals"][0]["proposed"] = {"HouseName": "DOGFOOD"}
    pkg["checksum"] = updates._checksum(pkg)
    open(ret, "w").write(json.dumps(pkg))
    OPEN_PATH[0] = ret
step("seed domain state", _seed)

# 4. refresh + click EVERY button in every EEP tab ------------------------
step("eep refresh", w.eep.refresh)
for i in range(w.eep.sub.count()):
    tw = w.eep.sub.widget(i)
    name = w.eep.sub.tabText(i)
    for t in tw.findChildren(QTableWidget):
        if t.rowCount():
            t.selectRow(0)
    for cb in tw.findChildren(QComboBox):
        if cb.count():
            cb.setCurrentIndex(0)
    for btn in tw.findChildren(QPushButton):
        label = btn.text() or btn.objectName()
        step(f"{name} :: {label}", btn.click)
        w.eep.sub.widget(i)  # keep ref alive

# 5. mate-matrix why/propose paths ----------------------------------------
def _mx():
    p = w.res.pool_idx if w.res.pool_idx is not None else w.res.living_idx
    w._mx_pair = (p[0], p[1])
    w._mx_why()
    w._mx_propose()
step("mate matrix why + propose", _mx)

# 6. project save/reopen with programme state -----------------------------
def _roundtrip():
    path = os.path.join(TMP, "dogfood.sqcproj")
    w._write_project(path)
    w2 = MainWindow()
    w2._open_project_path(path)
    assert w2.prog.snapshots, "snapshots lost"
    assert len(w2.prog.recommendations) == \
        len(w.prog.recommendations), "recs lost"
    assert w2.prog.data_rev == w.prog.data_rev, \
        f"data_rev drifted {w.prog.data_rev} -> {w2.prog.data_rev}"
step("project round trip", _roundtrip)

print(f"\n{len(errors)} errors")
for n, e in errors:
    print(" -", n, e)
sys.exit(1 if errors else 0)
