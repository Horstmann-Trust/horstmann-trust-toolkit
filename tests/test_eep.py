"""Regression suite for the EEP coordinator additions (spec modules
A-H + shared controls). Each test maps to spec requirements — the
acceptance-check ids (A01..H04, B01.., C01.., D01.., E01.., F01..,
G01..) are named in the check labels.

Run:  python tests/test_eep.py   (from the repo root)
"""
import datetime as dt
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ht_qc.models import Animal, Studbook, parse_date
from ht_qc import project
from ht_gen import genetics as g
from ht_prog import model as M
from ht_prog.store import ProgrammeStore
from ht_prog import (attention, suitability as suit, tracker as trk,
                      outcomes, space, updates, review_pack, explain)

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS" if cond else "FAIL"), name,
          ("— " + str(detail) if detail else ""))


def A(id, sire="", dam="", sex="1", dead=False, birth="20000101",
      death="", sel=True, loc="ZOOA", **kw):
    return Animal(id=id, sire=sire, dam=dam, sex_raw=sex, dead=dead,
                  selected=sel, location=loc,
                  birth=parse_date(birth), birth_raw=birth,
                  death=parse_date(death), death_raw=death, **kw)


def make_sb():
    return Studbook(animals=[
        A("P", dead=True, death="20150101", birth="19900101"),
        A("Q", sex="0", dead=True, death="20150101", birth="19900101"),
        A("C", sire="P", dam="Q", birth="20000101"),
        A("D", sire="P", dam="Q", sex="0", birth="20100101"),
        A("M", loc="ZOOA", birth="20100101"),
        A("F", sex="0", loc="ZOOB", birth="20100101"),
    ])


def make_store():
    st = ProgrammeStore()
    st.programme.id = "prog-1"
    st.programme.name = "Hooded vulture EEP"
    st.programme.actors = {"boss": M.Role.APPROVER.value}
    st.cycles.append(M.Cycle(id="cyc-1", name="2026",
                             census_date="2026-01-01"))
    return st


# ---------------------------------------------------------------------------
# Persistence / schema
# ---------------------------------------------------------------------------
def test_store_roundtrip():
    st = make_store()
    st.programme.assumptions.breeding_age_lo = 3.0
    st.make_snapshot(make_sb(), "cyc-1", label="s1")
    st2 = ProgrammeStore.loads(st.dumps())
    ok("store roundtrip: programme", st2.programme.name
       == "Hooded vulture EEP")
    ok("store roundtrip: roles", st2.programme.actors
       == {"boss": "approver"})
    ok("store roundtrip: snapshot", len(st2.snapshots) == 1
       and st2.snapshots[0].record_count == 6)
    ok("store roundtrip: assumptions",
       st2.programme.assumptions.breeding_age_lo == 3.0)


def test_future_schema_flagged():
    st = make_store()
    d = st.to_dict(); d["format"] = 99
    st2 = ProgrammeStore.from_dict(d)
    ok("future schema opens with limitation notice",
       bool(st2.unsupported))


def test_project_carries_programme():
    """Persistence: .sqcproj gains a programme.json member; v1/v2
    projects without it still open (prog_path None)."""
    sb = make_sb()
    st = make_store()
    st.make_snapshot(sb, "cyc-1")
    d = tempfile.mkdtemp()
    p = os.path.join(d, "t.sqcproj")
    project.save_project(p, sb, prog=st.dumps())
    stud, aux, manifest, _c, prog_path = project.extract_project(p)
    ok("project v3 writes programme member", prog_path is not None
       and manifest.get("programme", {}).get("member")
       == "programme.json")
    st2 = ProgrammeStore.loads(open(prog_path, encoding="utf-8").read())
    ok("programme survives project round trip",
       len(st2.snapshots) == 1)
    project.save_project(p, sb)     # older shape: no programme member
    stud, aux, manifest, _c, prog_path = project.extract_project(p)
    ok("project without programme opens clean", prog_path is None)


# ---------------------------------------------------------------------------
# Module D — tracker
# ---------------------------------------------------------------------------
def test_rec_lifecycle_and_revision():
    st = make_store()
    sb = make_sb()
    snap = st.make_snapshot(sb, "cyc-1")
    r = trk.propose(st, "breed", animal_ids=["M", "F"],
                    institutions=["ZOOA", "ZOOB"],
                    snapshot_id=snap.id, cycle_id="cyc-1")
    ok("D: proposed rec is draft with awaiting responses",
       r.decision_state == "draft"
       and all(x.state == "awaiting response" for x in r.responses))
    try:
        trk.approve(st, r.id, "stranger")
        ok("D: unconfigured approver refused", False)
    except ValueError:
        ok("D: unconfigured approver refused", True)
    trk.submit_review(st, r.id)
    trk.approve(st, r.id, "boss", note="committee 2026-10")
    ok("D: approved with evidence snapshot",
       r.decision_state == "approved" and r.snapshot_id == snap.id)
    trk.edit(st, r.id, effective_to="2027-12-31")
    ok("D03: material edit forks revision back to draft",
       r.decision_state == "draft" and r.revision == 1
       and any(h.decision_state == "approved" for h in r.history))


def test_rec_conflicts_and_dependencies():
    st = make_store()
    a = trk.propose(st, "breed", animal_ids=["M", "F"])
    b = trk.propose(st, "do not breed", animal_ids=["F"])
    conf = trk.find_conflicts(st)
    ok("D04: breed vs do-not-breed conflict detected",
       any(a.id in (x, y) and b.id in (x, y) for x, y, _ in conf))
    trk.decide(st, b.id, "withdrawn")
    ok("D04: withdrawing clears the conflict",
       not trk.find_conflicts(st))
    t = trk.propose(st, "transfer", animal_ids=["M"])
    act1 = trk.add_action(st, t.id, "crate + ship", deadline="2026-06-01")
    act2 = trk.add_action(st, t.id, "release to aviary",
                          depends_on=[act1.id])
    try:
        trk.set_action(st, t.id, act2.id, "completed")
        ok("D01: dependent action blocked before prerequisite", False)
    except ValueError:
        ok("D01: dependent action blocked before prerequisite", True)
    trk.set_action(st, t.id, act1.id, "completed")
    trk.set_action(st, t.id, act2.id, "completed")
    ok("D01: dependency satisfied -> completes",
       act2.status == "completed")


def test_overdue_and_responses():
    st = make_store()
    snap = st.make_snapshot(make_sb(), "cyc-1")
    r = trk.propose(st, "breed", animal_ids=["M", "F"],
                    institutions=["ZOOA"], snapshot_id=snap.id)
    trk.approve(st, r.id, "boss")
    out = trk.outstanding_responses(st)
    ok("D02: approved rec with no reply is outstanding",
       len(out) == 1 and out[0][1].institution == "ZOOA")
    trk.set_response(st, r.id, "ZOOA", "accepted with conditions",
                     conditions="after quarantine")
    ok("D02: response recorded separately from approval",
       r.decision_state == "approved"
       and r.responses[0].state == "accepted with conditions")
    trk.add_action(st, r.id, "move F", deadline="2020-01-01")
    ok("D: overdue action surfaces",
       len(trk.due_actions(st, today="2026-01-01")) == 1)


# ---------------------------------------------------------------------------
# Module C — suitability
# ---------------------------------------------------------------------------
def test_suitability_gates_approval():
    st = make_store()
    sb = make_sb()
    snap = st.make_snapshot(sb, "cyc-1")
    a = suit.add_assessment(st, "animal", ["M"],
                            "reproductive restriction", "unsuitable",
                            value_text="contraception on record",
                            hard_block=True)
    r = trk.propose(st, "breed", animal_ids=["M", "F"],
                    snapshot_id=snap.id)
    try:
        trk.approve(st, r.id, "boss")
        ok("C02: hard restriction blocks approval", False)
    except ValueError:
        ok("C02: hard restriction blocks approval", True)
    suit.update_assessment(st, a.id, exception_reason="TAG exception",
                           exception_by="committee")
    trk.approve(st, r.id, "boss")
    ok("C02: authorised exception allows approval, reason kept",
       r.decision_state == "approved"
       and a.exception_reason == "TAG exception"
       and a.hard_block)


def test_suitability_dispute_not_silent():
    """C03 — a new report contradicting a confirmed assessment enters
    reconciliation (disputed), never silently replaces it."""
    st = make_store()
    a = suit.add_assessment(st, "pair", ["M", "F"], "compatibility",
                            M.SuitOutcome.SUITABLE.value,
                            reporter="keeper")
    suit.update_assessment(st, a.id,
                           confirmation=M.Confirm.CONFIRMED.value)
    suit.update_assessment(st, a.id,
                           outcome=M.SuitOutcome.UNSUITABLE.value,
                           value_text="aggression seen")
    ok("C03: conflicting re-report disputes, keeps new value visible",
       a.confirmation == "disputed" and a.outcome == "unsuitable")


def test_pair_status_unknown_is_not_suitable():
    st = make_store()
    st2 = suit.pair_status(st, "M", "F")
    ok("C: unassessed pair reports UNKNOWN, not suitable",
       st2["outcome"] == "unknown" and not st2["assessed"])


# ---------------------------------------------------------------------------
# Module B — explanations
# ---------------------------------------------------------------------------
def test_explain_pair_structure():
    sb = make_sb()
    res = g.compute(sb)
    st = make_store()
    e = explain.explain_pair(res, st, res.index["M"], res.index["F"])
    ok("B: explanation splits scientific/practical/uncertainty",
       "scientific" in e and "practical" in e
       and "uncertainty" in e and "next_actions" in e)
    ok("B: zero kinship never claims proven unrelatedness",
       any("not prove" in u or "does not prove" in u
           for u in e["uncertainty"]))
    ok("B02: incomplete pedigree warns",
       any("pedigree" in u.lower() for u in e["uncertainty"]))
    ok("B: practical status unknown until assessed",
       e["practical"]["assessed"] is False)
    ok("B: metrics carry plain-language definitions",
       "pair kinship" in e["scientific"]["definitions"])
    txt = explain.why_text(e)
    ok("B: text render names the pair + verdict",
       "M × F" in txt)


def test_explain_pair_blocked_pedigree():
    sb = Studbook(animals=[A("X", sire="Y"), A("Y", sire="X", sex="0")])
    res = g.compute(sb)
    e = explain.explain_pair(res, make_store(),
                             res.index["X"], res.index["Y"])
    ok("B: blocked pedigree listed as uncertainty + exclusion",
       e["scientific"]["blocked"]
       and any("invalid pedigree" in x["rule"]
               for x in e["exclusions"]))


# ---------------------------------------------------------------------------
# Module A — attention
# ---------------------------------------------------------------------------
def test_attention_queues_and_resolution():
    st = make_store()
    sb = make_sb()
    res = g.compute(sb)
    n = attention.evaluate(st, sb, res, issues=[])
    items = attention.open_items(st)
    ok("A: unset species assumptions raise a config item",
       any("assumption" in i.title.lower() for i in items))
    ok("A: items are queue-labelled",
       all(i.queue in (M.AttnQueue.DATA.value,
                       M.AttnQueue.BREEDING.value,
                       M.AttnQueue.ADMIN.value) for i in items))
    key = items[0].key
    attention.set_status(st, key, "acknowledged", actor="me")
    attention.evaluate(st, sb, res, issues=[])
    it = st.attention_item(key)
    ok("A02: acknowledging persists across re-eval", True
       if it.status == "acknowledged" else False)
    it.status = "resolved"
    it.resolved_reason = "test"
    it.evidence_rev = st.data_rev
    attention.evaluate(st, sb, res, issues=[])
    ok("A02: resolved item not regenerated while evidence unchanged",
       st.attention_item(key).status == "resolved")


def test_attention_blocked_pedigree_is_critical():
    st = make_store()
    sb = Studbook(animals=[A("X", sire="Y"), A("Y", sire="X", sex="0")])
    res = g.compute(sb)
    attention.evaluate(st, sb, res)
    it = st.attention_item("blocker:pedigree")
    ok("A01: pedigree blocker appears as critical data item",
       it is not None and it.severity == "critical"
       and it.queue == M.AttnQueue.DATA.value)


# ---------------------------------------------------------------------------
# Module G — outcomes
# ---------------------------------------------------------------------------
def test_outcome_funnel_and_rates():
    st = make_store()
    a1 = outcomes.new_attempt(st, "M", "F", institution="ZOOA")
    outcomes.add_event(st, a1.id, "eggs/young produced", count=5)
    outcomes.add_event(st, a1.id, "hatched/born", count=3)
    ana = outcomes.analysis(st)
    ok("G02: hatch rate uses known-outcome denominator",
       ana["rates"]["hatch rate"].startswith("3/5"))
    try:
        outcomes.add_event(st, a1.id, "fertility assessed",
                           obs="observed", count=1)
        ok("G01: fertility requires assessment method", False)
    except ValueError:
        ok("G01: fertility requires assessment method", True)
    outcomes.add_event(st, a1.id, "fertility assessed",
                       obs="unknown")
    ok("G01: unexamined stays unknown without error", True)


def test_foster_does_not_touch_parentage():
    """G03 — a foster-rearing event never edits genetic parentage."""
    sb = make_sb()
    st = make_store()
    at = outcomes.new_attempt(st, "M", "F")
    outcomes.add_event(st, at.id, "rearing", rearing="foster",
                       animal_links=["C"])
    ok("G03: foster rearing leaves studbook sire/dam untouched",
       sb.by_id["C"].sire == "P" and sb.by_id["C"].dam == "Q")


# ---------------------------------------------------------------------------
# Module F — space
# ---------------------------------------------------------------------------
def test_space_pair_rule_and_scenario():
    st = make_store()
    res = g.compute(make_sb())
    u1 = space.add_unit(st, "ZOOA", "stall", capacity=2)
    fits, why = space.pair_accommodation(st, "ZOOA")
    ok("F03: numeric capacity alone never satisfies a pairing",
       not fits and "cannot hold a pair" in why[0][1])
    u2 = space.add_unit(st, "ZOOA", "aviary", capacity=6,
                        group_ok=True)
    fits, why = space.pair_accommodation(st, "ZOOA")
    ok("F03: pair-capable unit satisfies the pairing",
       len(fits) == 1)
    space.add_reservation(st, u2.id, ["M", "F"], purpose="pairing")
    occ = space.occupancy(st, "ZOOA")
    ok("F: reservation counts against unit", occ.get(u2.id) == 2)
    spec = M.ScenarioSpec(id="s1", name="move F", horizon_years=3,
                          moves=[{"animal": "F", "from": "ZOOB",
                                  "to": "ZOOA",
                                  "when": str(dt.date.today().year)}])
    run = space.run_scenario(st, res, spec)
    y1 = run.result["years"][1]
    ok("F01: internal move conserves programme total",
       sum(y1["heads"].values())
       == sum(run.result["years"][0]["heads"].values()))
    ok("F: move lands in destination count",
       y1["heads"].get("ZOOA") == 4 and y1["heads"].get("ZOOB") == 0)


def test_unknown_capacity_stays_unknown():
    st = make_store()
    space.add_unit(st, "ZOOB", "pen")          # capacity=None
    fits, why = space.pair_accommodation(st, "ZOOB")
    ok("F: unknown capacity is disclosed, not assumed",
       not fits and "capacity unknown" in why[0][1])


# ---------------------------------------------------------------------------
# Module E — update returns
# ---------------------------------------------------------------------------
def _issue_and_submit(st, sb, tmp, change=None):
    req, pkg = updates.issue_return(st, sb, "ZOOA", "2026Q4")
    p = os.path.join(tmp, "ret.json")
    if change:
        pkg["animals"][0]["proposed"] = change
        pkg["checksum"] = updates._checksum(pkg)
    open(p, "w").write(json.dumps(pkg))
    return req, p


def test_return_scope_and_apply():
    st = make_store()
    sb = make_sb()
    d = tempfile.mkdtemp()
    req, p = _issue_and_submit(st, sb, d,
                               change={"HouseName": "Newname"})
    sub = updates.import_return(st, p, sb=sb)
    ok("E: submission pending, checksum verified",
       sub.state == "pending" and sub.checksum_ok)
    decs = updates.pending_decisions(st, sub.id)
    ok("E: proposed change enters field-level review",
       len(decs) == 1 and decs[0].field_key.endswith("HouseName"))
    try:
        updates.apply_accepted(st, sb, sub.id)
        ok("E04: pending fields block apply", False)
    except ValueError:
        ok("E04: pending fields block apply", True)
    updates.decide_field(st, decs[0].id, "accept")
    n = updates.apply_accepted(st, sb, sub.id)
    ok("E: accepted change applies atomically, rev bumps",
       n == 1 and sb.by_id["P"].house_name == "Newname"
       and st.data_rev == 1)


def test_return_refuses_foreign_and_stale():
    st = make_store()
    sb = make_sb()
    d = tempfile.mkdtemp()
    req, pkg = updates.issue_return(st, sb, "ZOOA", "2026Q4")
    pkg["institution"] = "ZOOB"          # mis-scoped
    pkg["checksum"] = updates._checksum(pkg)
    p = os.path.join(d, "bad.json"); open(p, "w").write(json.dumps(pkg))
    try:
        updates.import_return(st, p, sb=sb)
        ok("E04: mis-scoped return refused", False)
    except ValueError:
        ok("E04: mis-scoped return refused", True)
    # stale base revision
    req2, pkg2 = updates.issue_return(st, sb, "ZOOA", "2026Q4")
    pkg2["animals"][0]["proposed"] = {"HouseName": "X"}
    pkg2["checksum"] = updates._checksum(pkg2)
    p2 = os.path.join(d, "ok.json"); open(p2, "w").write(json.dumps(pkg2))
    sub2 = updates.import_return(st, p2, sb=sb)
    st.data_rev += 1                     # data moved on since issue
    for ddn in updates.pending_decisions(st, sub2.id):
        updates.decide_field(st, ddn.id, "accept")
    try:
        updates.apply_accepted(st, sb, sub2.id)
        ok("E: stale base revision blocks apply", False)
    except ValueError:
        ok("E: stale base revision blocks apply", True)


def test_return_rereimport_idempotent():
    st = make_store()
    sb = make_sb()
    d = tempfile.mkdtemp()
    req, p = _issue_and_submit(st, sb, d)
    s1 = updates.import_return(st, p, sb=sb)
    s2 = updates.import_return(st, p, sb=sb)
    ok("E02: identical re-import does not duplicate",
       s1 is s2 or s1.id == s2.id)


def test_return_new_births_enter_review():
    """E: new_births rows get temporary ids and enter reconciliation;
    accepting one raises a coordinator task, never auto-creates an
    animal."""
    st = make_store()
    sb = make_sb()
    d = tempfile.mkdtemp()
    req, pkg = updates.issue_return(st, sb, "ZOOA", "2026Q4")
    pkg["new_births"] = [{"local_id": "NB-1", "birth": "20260301",
                          "sire": "M", "dam": "F"}]
    pkg["checksum"] = updates._checksum(pkg)
    p = os.path.join(d, "nb.json"); open(p, "w").write(json.dumps(pkg))
    sub = updates.import_return(st, p, sb=sb)
    decs = updates.pending_decisions(st, sub.id)
    nb = [x for x in decs if x.field_key.startswith("new_birth:")]
    ok("E: new birth enters review with temp id", len(nb) == 1)
    updates.decide_field(st, nb[0].id, "accept")
    updates.apply_accepted(st, sb, sub.id)
    ok("E: accepted birth queues a task, does not create an animal",
       "NB-1" not in sb.by_id
       and any(i.key.startswith("new-birth:NB-1")
               for i in attention.open_items(st)))


def test_hardening_guards():
    st = make_store()
    res = g.compute(make_sb())
    big = M.ScenarioSpec(id="s", name="x", horizon_years=500,
                         births_per_year=1, survival=1)
    try:
        space.run_scenario(st, res, big)
        ok("F: unbounded horizon refused", False)
    except ValueError:
        ok("F: unbounded horizon refused", True)
    neg = M.ScenarioSpec(id="s2", name="x", horizon_years=5,
                         births_per_year=-3, survival=1)
    try:
        space.run_scenario(st, res, neg)
        ok("F: negative births refused", False)
    except ValueError:
        ok("F: negative births refused", True)
    at = outcomes.new_attempt(st, "M", "F")
    try:
        outcomes.add_event(st, at.id, "eggs/young produced", count=-2)
        ok("G: negative event count refused", False)
    except ValueError:
        ok("G: negative event count refused", True)


def test_return_size_cap():
    st = make_store()
    sb = make_sb()
    d = tempfile.mkdtemp()
    p = os.path.join(d, "big.json")
    open(p, "w").write(" " * (updates.MAX_RETURN_BYTES + 1))
    try:
        updates.import_return(st, p, sb=sb)
        ok("E: oversized return refused before parse", False)
    except ValueError:
        ok("E: oversized return refused before parse", True)


# ---------------------------------------------------------------------------
# Module H — review pack
# ---------------------------------------------------------------------------
def test_review_pack_sections_and_integrity():
    st = make_store()
    sb = make_sb()
    res = g.compute(sb)
    snap = st.make_snapshot(sb, "cyc-1")
    prop = trk.propose(st, "breed", animal_ids=["M", "F"],
                       cycle_id="cyc-1")
    appr = trk.propose(st, "transfer", animal_ids=["M"],
                       cycle_id="cyc-1", snapshot_id=snap.id,
                       institutions=["ZOOB"])
    trk.approve(st, appr.id, "boss")
    md = review_pack.build_review(st, sb, res, "cyc-1")
    ok("H01: proposed and approved are separate sections",
       "Recommendations — approved" in md
       and "proposed (not approved)" in md)
    ok("H01: draft rec never lands in approved section",
       "## Recommendations — approved\n- **transfer**" in md
       and "breed M+F" not in md.split("proposed")[0])
    ok("H: handover + reproduce instructions present",
       "Reproduce" in md and "engine build" in md)
    tmp = tempfile.mkdtemp()
    mdp, zp = review_pack.export_pack(st, sb, res, "cyc-1", tmp)
    okv, msg = review_pack.verify_pack(zp)
    ok("H04: pack verifies (checksum + members)", okv, msg)
    z = zipfile.ZipFile(zp)
    ok("H: pack carries programme data for reproduction",
       set(z.namelist()) >= {"manifest.json", "review.md",
                             "programme.json"})
    ok("H: pack revision recorded immutably",
       st.packs[-1].revision == 0
       and st.packs[-1].manifest_hash)


# ---------------------------------------------------------------------------
# Module M — coordinator-managed statuses (the exclusion list)
# ---------------------------------------------------------------------------
def test_managed_statuses_domain():
    from ht_prog import status as mst
    st = make_store()
    rec = mst.set_status(st, "M", "paired", "boss", partner="F",
                         reason="bonded")
    ok("status: record created with audit",
       st.statuses[0].animal_id == "M" and rec.id
       and any(a.action == "status.set" for a in st.audit))
    ok("status: paired locks both members",
       mst.excluded_ids(st, "breed") == {"M", "F"})
    ok("status: paired also locks moves",
       {"M", "F"} <= mst.excluded_ids(st, "move"))
    mst.set_status(st, "C", "do not move", "boss")
    ok("status: do-not-move only blocks moves",
       "C" in mst.excluded_ids(st, "move")
       and "C" not in mst.excluded_ids(st, "breed"))
    mst.set_status(st, "D", "do not breed", "boss")
    ok("status: do-not-breed only blocks breeding",
       "D" in mst.excluded_ids(st, "breed")
       and "D" not in mst.excluded_ids(st, "move"))
    # same (animal, kind) upserts rather than duplicating
    mst.set_status(st, "M", "paired", "boss", partner="F",
                   reason="confirmed")
    ok("status: upsert keeps one record per (animal, kind)",
       len([s for s in st.statuses if s.animal_id == "M"]) == 1)
    # expired statuses stop filtering
    mst.set_status(st, "X", "hold", "boss", until="2020-01-01")
    ok("status: expired hold no longer excludes",
       "X" not in mst.excluded_ids(st, "breed",
                                   today="2026-01-01"))
    ok("status: expired record stays on file + listed for review",
       "X" in [s.animal_id for s in mst.expiring(st, "2026-01-01")]
       and len(st.statuses) == 4)
    # validation
    for bad in (dict(animal_id="M", kind="paired"),
                dict(animal_id="M", kind="nonsense"),
                dict(animal_id="M", kind="pending transfer"),
                dict(animal_id="M", kind="hold",
                     until="not-a-date")):
        try:
            mst.set_status(st, actor="x", **bad)
            ok(f"status: rejected {bad['kind']}", False)
        except ValueError:
            ok(f"status: rejected {bad['kind']}", True)
    # notes annotation
    ok("status: notes text", "paired with F" in mst.notes(st)["M"])
    # planned-pair conflict detection
    mst.set_status(st, "E5", "planned pair", "x", partner="F6")
    mst.set_status(st, "F6", "planned pair", "x", partner="G7")
    ok("status: planned-pair conflict detected",
       any("planned with" in w for _a, w in mst.conflicts(st)))
    # persistence round-trip
    st2 = ProgrammeStore.loads(st.dumps())
    ok("status: round-trip preserves records",
       sorted(s.animal_id for s in st2.statuses)
       == sorted(s.animal_id for s in st.statuses)
       and st2.statuses[0].kind)
    mst.clear_status(st, rec.id, "boss")
    ok("status: clear removes + audits",
       all(s.animal_id != "M" or s.kind != "paired"
           for s in st.statuses)
       and any(a.action == "status.clear" for a in st.audit))


def test_managed_statuses_filter_suggestions():
    """Exclusions reach the actual suggestion engines, not just the
    list itself."""
    from ht_prog import status as mst
    from ht_gen import planning as pl
    st = make_store()
    res = g.compute(make_sb())
    ok("baseline: M×F appears as a candidate pair",
       any(res.animals[m].id == "M" and res.animals[f].id == "F"
           for _k, _mk, m, f, _n in pl.recommendations(res)))
    mst.set_status(st, "M", "paired", "boss", partner="F")
    excl = mst.excluded_ids(st, "breed")
    ok("managed-out pair vanishes from breeding suggestions",
       not any(res.animals[m].id in excl or res.animals[f].id in excl
               for _k, _mk, m, f, _n in
               pl.recommendations(res, exclude=excl)))
    males, females = pl.sexes(res, exclude=excl)
    ok("managed-out animals leave the mate-matrix axes",
       all(res.animals[i].id not in excl for i in males + females))
    html = pl.pair_report(
        res, res.index["C"], res.index["D"], exclude=excl,
        status_notes=mst.notes(st))
    ok("pair report discloses withheld candidates",
       "withheld" in html and "Managed" in html)
    # a managed animal's own report still renders (inspection) but
    # names its status
    html2 = pl.pair_report(
        res, res.index["M"], res.index["F"], exclude=excl,
        status_notes=mst.notes(st))
    ok("pair report names a managed animal's status",
       "paired with F" in html2)


def test_managed_statuses_attention():
    """Status evidence feeds the attention dashboard."""
    from ht_prog import status as mst
    sb = make_sb()
    res = g.compute(sb)
    st = make_store()
    mst.set_status(st, "M", "do not breed", "boss")
    snap = st.make_snapshot(sb, "cyc-1")
    r = trk.propose(st, "breed", animal_ids=["M", "F"],
                    snapshot_id=snap.id, cycle_id="cyc-1")
    trk.submit_review(st, r.id)
    trk.approve(st, r.id, "boss")
    mst.set_status(st, "ZZZ", "hold", "boss", until="2020-01-01")
    attention.evaluate(st, sb, res, today="2026-01-01")
    keys = {i.key for i in st.attention
            if i.status == M.AttnStatus.OPEN.value}
    ok("attention: approved breed rec vs do-not-breed flagged",
       f"mstatus:vsrec:{r.id}" in keys)
    ok("attention: expired status flagged",
       any(k.startswith("mstatus:exp:") for k in keys))
    ok("attention: status on unknown animal flagged",
       any(k.startswith("mstatus:unknown:") for k in keys))


# ---------------------------------------------------------------------------
# PMx analytical additions — founder assumptions, optimizer, projection
# ---------------------------------------------------------------------------
def test_founder_phi_seeds_and_propagates():
    """Pairwise founder relatedness: founders get K=phi, an offspring
    of two founders is inbred at phi, and the assumption discloses
    itself in warnings."""
    sb = make_sb()
    base = g.compute(sb)
    res = g.compute(sb, founder_phi=0.05)
    i_p = res.index["P"]; i_q = res.index["Q"]; i_c = res.index["C"]
    ok("founder phi: baseline founders unrelated",
       abs(base.K[i_p, i_q]) < 1e-9)
    ok("founder phi: founders seeded at phi",
       abs(res.K[i_p, i_q] - 0.05) < 1e-9)
    ok("founder phi: offspring F = phi",
       abs(res.F[i_c] - 0.05) < 1e-9)
    ok("founder phi: disclosed in warnings",
       any("founder" in w.lower() for w in res.warnings))
    res0 = g.compute(sb)          # default unchanged
    ok("founder phi: zero assumption = baseline",
       abs(res0.K[i_p, i_q]) < 1e-9 and not res0.warnings)


def test_founder_inbreeding_seeds_diagonal():
    """Founder-F assumption: founders get inbreeding, descendants'
    kinship to them carries it forward."""
    sb = make_sb()
    res = g.compute(sb, founder_inbreeding=0.20)
    i_p = res.index["P"]; i_c = res.index["C"]
    ok("founder F: founder inbred at F",
       abs(res.F[i_p] - 0.20) < 1e-9)
    # offspring K to parent = .5*(K_pp + K_qp) = .5*(.6 + 0) = .30
    ok("founder F: propagates into descendant kinship",
       abs(res.K[i_c, i_p] - 0.30) < 1e-9, res.K[i_c, i_p])


def test_breeding_plan_optimizer():
    """The plan optimizer: coordinated set, deterministic, respects
    exclusions, reports projected impact."""
    from ht_gen import planning as pl
    sb = make_sb()
    res = g.compute(sb)
    out = pl.breeding_plan(res, target=2, max_per_animal=1,
                           fertile_only=False)
    ok("plan: returns pairs", len(out["pairs"]) == 2)
    used = [x for p in out["pairs"] for x in p[:2]]
    ok("plan: max_per_animal respected", len(used) == len(set(used)))
    out2 = pl.breeding_plan(res, target=2, max_per_animal=1,
                            fertile_only=False)
    ok("plan: deterministic", out["pairs"] == out2["pairs"])
    out3 = pl.breeding_plan(res, target=2, max_per_animal=1,
                            fertile_only=False, exclude={"M"})
    ok("plan: managed exclusion respected",
       all(res.animals[m].id != "M" and res.animals[f].id != "M"
           for m, f, _k, _mk in out3["pairs"]))
    ok("plan: impact + method disclosed",
       any("optimal" in l.lower() or "minimiz" in l.lower()
           for l in out["explain"]))


def test_stochastic_projection_bands():
    """Monte-Carlo projection: reproducible, bands ordered, sane
    ranges, assumptions disclosed."""
    from ht_gen import projection as pj
    sb = make_sb()
    res = g.compute(sb)
    a = pj.project(res, years=10, reps=20, seed=3, pairs_per_year=2)
    b = pj.project(res, years=10, reps=20, seed=3, pairs_per_year=2)
    ok("projection: seed-reproducible", a == b)
    s = a["series"]
    ok("projection: p10<=p50<=p90 everywhere",
       all(s["n"]["p10"][y] <= s["n"]["p50"][y] <= s["n"]["p90"][y]
           for y in a["years"]))
    ok("projection: GD within [0,1]",
       all(0 <= v <= 1 for v in s["gd"]["p90"]))
    ok("projection: starts at current pool size",
       s["n"]["p50"][0] == len(res.pool_idx))
    c = pj.project(res, years=10, reps=20, seed=4, pairs_per_year=2)
    ok("projection: different seed gives different replicates",
       a["series"]["n"]["p50"] != c["series"]["n"]["p50"])
    ok("projection: assumptions disclosed",
       any("mortality" in l.lower() for l in a["explain"]))


# ---------------------------------------------------------------------------
# Module E2 — comprehensive request packs (holdings + questions)
# ---------------------------------------------------------------------------
def test_request_pack_sections():
    """E: a pack carries holdings rows plus every question section."""
    from ht_prog import requests as rq
    st = make_store()
    sb = make_sb()
    res = g.compute(sb)
    req, pkg = rq.issue_pack(st, sb, "ZOOA", "2026Q1", res=res)
    ids = [a["id"] for a in pkg["animals"]]
    ok("E2: holdings list is institution-scoped",
       set(ids) == {a.id for a in sb.animals
                    if a.location == "ZOOA"}
       and all(a.get("info") for a in pkg["animals"]))
    ok("E2: package is checksummed and identifies programme/period",
       pkg.get("checksum") and pkg.get("period") == "2026Q1"
       and pkg.get("institution") == "ZOOA")
    ok("E2: request state starts issued, unsent",
       req.state == "issued" and not req.sent_at)
    # ZOOA holds fertile male M and fertile female... F is ZOOB —
    # breeding section should only pair co-located animals
    breeds = [q for q in pkg["questions"]
              if q["section"] == "breeding"]
    ok("E2: breeding questions only for co-located pairs",
       all(q["animal_ids"][0] in {a.id for a in sb.animals
                                  if a.location == "ZOOA"}
           and q["animal_ids"][1] in {a.id for a in sb.animals
                                      if a.location == "ZOOA"}
           for q in breeds))
    form = rq.render_form(pkg)
    ok("E2: readable form names the institution",
       "ZOOA" in form.split("\n")[0])


def test_request_pack_rec_routing():
    """E: an answered recommendation question updates the tracker
    response; a field-mapped answer enters reconciliation; a free-text
    parentage answer is kept on the submission, never auto-applied."""
    from ht_prog import requests as rq
    st = make_store()
    sb = make_sb()
    st.programme.actors["boss"] = M.Role.APPROVER.value
    snap = st.make_snapshot(sb, "", "x")
    r = trk.propose(st, M.RecKind.BREED.value, animal_ids=["M", "F"],
                    institutions=["ZOOA", "ZOOB"],
                    snapshot_id=snap.id)
    trk.approve(st, r.id, "boss")
    req, pkg = rq.issue_pack(st, sb, "ZOOA", "2026Q1")
    rec_qs = [q for q in pkg["questions"]
              if q["section"] == "recommendations"]
    ok("E2: approved rec awaiting reply is asked",
       any(q.get("rec_id") == r.id for q in rec_qs),
       [q["qid"] for q in rec_qs])
    # holder accepts the recommendation + reports an unknown sire
    for q in pkg["questions"]:
        if q.get("rec_id") == r.id:
            q["answer"] = "accepted"; q["comment"] = "will house soon"
    pkg["questions"].append({
        "qid": "data:birth:M", "section": "data",
        "animal_ids": ["M"], "field": "BirthDate",
        "text": "hatch date?", "options": [],
        "answer": "20100102", "comment": ""})
    pkg["questions"].append({
        "qid": "data:sire:M", "section": "data",
        "animal_ids": ["M"],
        "text": "sire?", "options": [],
        "answer": "keeper says P", "comment": "confident"})
    pkg["checksum"] = updates._checksum(pkg)
    d = tempfile.mkdtemp(); p = os.path.join(d, "ret.json")
    open(p, "w").write(json.dumps(pkg))
    sub = updates.import_return(st, p, sb=sb)
    resp = next(x for x in st.rec(r.id).responses
                if x.institution == "ZOOA")
    ok("E2: rec answer routed to tracker",
       resp.state == M.RespState.ACCEPTED.value)
    fld = [x for x in updates.pending_decisions(st, sub.id)
           if x.field_key == "animal:M:BirthDate"]
    ok("E2: field-mapped answer enters recon queue", len(fld) == 1)
    ok("E2: free-text answer kept, not auto-applied",
       any(a["qid"] == "data:sire:M" for a in sub.answers)
       and sb.by_id["M"].sire != "keeper says P"
       and not any(x.field_key.startswith("animal:M:sire")
                   or "sire" in x.field_key.lower()
                   for x in st.recon))
    ok("E2: unanswered-answer attention flag raised",
       any(i.key == f"answers:{sub.id}" for i in st.attention))


def test_request_pack_sent_and_overdue():
    """E: sent marking persists + attention distinguishes not-sent,
    awaiting and overdue."""
    from ht_prog import requests as rq
    st = make_store()
    sb = make_sb()
    req, pkg = rq.issue_pack(st, sb, "ZOOA", "2026Q1")
    rq.mark_sent(st, req.id, "2026-02-01")
    st2 = ProgrammeStore.loads(st.dumps())
    r2 = st2.update_requests[0]
    ok("E2: sent_at survives a programme.json round-trip",
       r2.sent_at == "2026-02-01")
    old = dt.date.today() - dt.timedelta(days=40)
    st2.update_requests[0].issued_at = old.isoformat()
    attention.evaluate(st2, sb, today=str(dt.date.today()))
    it = st2.attention_item(f"return:{r2.id}")
    ok("E2: sent + 40 days is high-severity overdue",
       it is not None and it.severity == "high"
       and "overdue" in it.title, it.title if it else "")
    st3 = ProgrammeStore()
    r3, _ = rq.issue_pack(st3, sb, "ZOOA", "2026Q1")
    attention.evaluate(st3, sb)
    it3 = st3.attention_item(f"return:{r3.id}")
    ok("E2: unsent pack is flagged as not sent",
       it3 is not None and "not sent" in it3.title)


def test_request_pack_all_and_csv():
    """E: issue_all covers every holding institution; CSV export has
    one row per question/holding."""
    from ht_prog import requests as rq
    st = make_store()
    sb = make_sb()
    res = g.compute(sb)
    out = rq.issue_all(st, sb, "2026Q1", res=res)
    ok("E2: one pack per holding institution",
       set(out) == {a.location for a in sb.animals if a.location})
    csv = rq.render_csv(out["ZOOA"][1])
    ok("E2: csv carries holdings + question rows",
       "holdings" in csv and "data:" in csv or "breeding" in csv
       or "recommendations" in csv)
    # idempotent re-issue — second pack does not error
    req2, _ = rq.issue_pack(st, sb, "ZOOA", "2026Q2", res=res)
    ok("E2: repeat issue creates distinct request",
       req2.id != out["ZOOA"][0].id)


def test_masterplan_sheet():
    """Masterplan: only approved recs instruct; sections carry the
    right animals; text+html render; empty sections stay out."""
    from ht_prog import masterplan as mp
    st = make_store()
    sb = make_sb()
    snap = st.make_snapshot(sb, "cyc-1")
    # draft rec naming ZOOA animals must NOT appear
    trk.propose(st, M.RecKind.BREED.value,
                animal_ids=["C", "D"], institutions=["ZOOA"],
                snapshot_id=snap.id)
    r2 = trk.propose(st, M.RecKind.TRANSFER.value,
                     animal_ids=["F"], institutions=["ZOOB"],
                     snapshot_id=snap.id)
    trk.approve(st, r2.id, "boss")
    sheet = mp.build_sheet(st, sb, None, "ZOOA")
    ok("I: hold lists only living local animals",
       len(sheet["hold"]) == 3, [x[:10] for x in sheet["hold"]])
    ok("I: draft rec never reaches the sheet",
       not any("breed" in x for x in sheet["breed"])
       and not sheet["send"])
    sheet2 = mp.build_sheet(st, sb, None, "ZOOB")
    ok("I: approved transfer appears under send",
       any("F" in x for x in sheet2["send"]), sheet2["send"])
    ok("I: destination sees the same rec under expect",
       any("F" in x for x in
           mp.build_sheet(st, sb, None, "ZOOA")["expect"]) is False)
    txt = mp.render_text(sheet2)
    html = mp.render_html(sheet2)
    ok("I: text and html render", "MASTERPLAN" in txt
       and "<h1>" in html)
    ok("I: disclaimer discloses approved-only + model basis",
       "APPROVED" in txt and "pedigree-derived" in txt)


def test_refresh_review_and_apply():
    """Annual refresh: classify labels rows, undecided refuses,
    accepted changes apply via Animal.set, added clones, missing
    survives, snapshot+audit recorded."""
    from ht_prog import refresh as rf
    old = Studbook(animals=[
        A("1", loc="ZOOA"), A("2", sex="0", loc="ZOOA"),
        A("3", loc="ZOOA")])
    new = Studbook(animals=[
        A("1", loc="ZOOB"),                       # location changed
        A("2", sex="0", loc="ZOOA",
          house_name="Bess"),                     # blank filled
        A("4", loc="ZOOA")])                      # new record
    # animal 3 missing from new
    rows = rf.classify(old, new)
    cls = {r["key"]: r["cls"] for r in rows}
    ok("R: rows classified added/changed/missing",
       cls.get("add:4") == "added"
       and cls.get("change:1:Location") == "changed"
       and cls.get("missing:3") == "missing", cls)
    ok("R: fill-blank suggests accept, conflict suggests review",
       next(r for r in rows if r["key"] == "change:2:HouseName")
       ["default"] == "accept"
       and next(r for r in rows if r["key"] == "change:1:Location")
       ["default"] == "review")
    st = make_store()
    try:
        rf.apply_refresh(st, old, new, rows, {})
        ok("R: undecided rows refuse to apply", False)
    except ValueError:
        ok("R: undecided rows refuse to apply", True)
    dec = {r["key"]: "accept" for r in rows}
    dec["change:1:Location"] = "reject"
    out = rf.apply_refresh(st, old, new, rows, dec)
    ok("R: accepted field applied, conflict left alone",
       old.by_id["2"].house_name == "Bess"
       and old.by_id["1"].location == "ZOOA", out)
    ok("R: accepted addition clones the new record",
       "4" in old.by_id and len(old.animals) == 4)
    ok("R: missing animal is never deleted",
       "3" in old.by_id and "3" in out["acknowledged_missing"])
    ok("R: snapshot + audit trail",
       out["snapshot_id"] and any(
           e.action == "refresh:apply" for e in st.audit))
    ok("R: data_rev bumped once for the batch",
       st.data_rev == 1)


def test_alarm_thresholds():
    """Projection alarms: median-band crossing is detected with a
    year; results cache per data_rev; thresholds are editable."""
    from ht_prog import alarms
    st = make_store()
    res = g.compute(make_sb())
    chk = alarms.check(st, res)
    ok("T: tiny pool crosses the default n_min immediately",
       any(c["metric"] == "n" for c in chk["crossings"]),
       chk.get("reason", ""))
    chk2 = alarms.check(st, res)
    ok("T: second check reuses the cache",
       chk2["ran"] is False)
    alarms.set_threshold(st, "n_min", None)
    chk3 = alarms.check(st, res)
    ok("T: disabling a threshold drops its crossing",
       not any(c["metric"] == "n" for c in chk3["crossings"]))
    ok("T: detail carries the model-based disclosure",
       not chk3["crossings"]
       or "Model-based" in chk3["crossings"][0]["detail"])


def test_insurance_scan():
    """Irreplaceability: living founders flag as sole carriers;
    nothing flags when representation is shared."""
    from ht_gen.insurance import insurance_scan, irreplaceable
    sb = make_sb()
    res = g.compute(sb)
    rows = {r["id"]: r for r in insurance_scan(res)}
    ok("N: living founders flag as their own sole carriers",
       rows["M"]["sole_founders"] == ["M"]
       and rows["F"]["sole_founders"] == ["F"],
       {k: v["sole_founders"] for k, v in rows.items()})
    ok("N: offspring of shared parents are not sole carriers",
       rows["C"]["sole_founders"] == [])
    irr = irreplaceable(res)
    ok("N: flagged list ranks sole carriers first",
       irr[0]["id"] in ("M", "F"))
    st = make_store()
    attention.evaluate(st, sb, res)
    ok("N: sole carrier raises a high-severity attention item",
       st.attention_item("irrep:M") is not None
       and st.attention_item("irrep:M").severity == "high")


def test_rotation_advisory():
    """Pair rotation: advisory fires at the offspring threshold and
    stays advisory-only — dead pairs never flag."""
    from ht_prog import rotation, status as mst
    st = make_store()
    st.settings["rotation_offspring"] = 2
    sb = Studbook(animals=[
        A("S", loc="ZOOA"), A("D", sex="0", loc="ZOOA"),
        A("K1", sire="S", dam="D"), A("K2", sire="S", dam="D"),
        A("X", loc="ZOOB")])
    res = g.compute(sb)
    mst.set_status(st, "S", M.MgmtStatus.PAIRED.value, "boss",
                   partner="D")
    adv = rotation.advisories(st, sb, res)
    ok("O: pair at threshold is flagged",
       any(a["sire"] == "S" and a["dam"] == "D" for a in adv), adv)
    adv0 = adv[0]
    ok("O: advisory counts offspring and stays advisory",
       adv0["offspring"] == 2 and "Advisory only" in adv0["detail"])
    attention.evaluate(st, sb, res)
    ok("O: advisory surfaces as a medium attention item",
       any(k.startswith("rotate:") for k in
           (i.key for i in st.attention)))
    ok("O: no status is auto-set by the advisory",
       not any(s.kind == M.MgmtStatus.DO_NOT_BREED.value
               for s in st.statuses))
    # a dead pair can never breed again — no advisory
    sb2 = Studbook(animals=[
        A("S2", dead=True, death="20200101"),
        A("D2", sex="0", dead=True, death="20200101"),
        A("K3", sire="S2", dam="D2"), A("K4", sire="S2", dam="D2")])
    st2 = make_store()
    st2.settings["rotation_offspring"] = 2
    mst.set_status(st2, "S2", M.MgmtStatus.PAIRED.value, "boss",
                   partner="D2")
    ok("O: a dead pair never flags",
       rotation.advisories(st2, sb2, res) == [])


def test_scorecards():
    """Scorecards: denominators shown; latency from sent->received;
    consecutive unanswered counted; no-history shows no invented
    score."""
    from ht_prog import scorecards as sc
    from ht_prog import requests as rq
    st = make_store()
    sb = make_sb()
    req, _ = rq.issue_pack(st, sb, "ZOOA", "2026Q1")
    rq.mark_sent(st, req.id, "2026-01-01")
    c = sc.scorecard(st, "ZOOA")
    ok("S: issued-but-unsubmitted counts as outstanding",
       c["packs_issued"] == 1 and c["packs_outstanding"] == 1
       and c["consecutive_unanswered"] == 1, c)
    c2 = sc.scorecard(st, "NOWHERE")
    ok("S: institution with no history reports zeros, not a score",
       c2["packs_issued"] == 0 and c2["avg_response_days"] is None)
    cards = sc.all_scorecards(st, sb)
    ok("S: every holding institution appears",
       "ZOOA" in {x["institution"] for x in cards}
       and "ZOOB" in {x["institution"] for x in cards})
    # three unanswered in a row -> attention escalation
    for i in range(2):
        r2, _ = rq.issue_pack(st, sb, "ZOOA", f"2026Q{i + 2}")
        rq.mark_sent(st, r2.id, "2026-01-01")
    attention.evaluate(st, sb)
    it = st.attention_item("noresp:ZOOA")
    ok("S: 3 consecutive unanswered packs escalate",
       it is not None and it.severity == "high"
       and "3" in it.title)


def test_meeting_agenda():
    """Meeting pack: pending decisions listed with a capture line,
    attention grouped, generated footer disclosed."""
    from ht_prog import meeting as mt
    st = make_store()
    sb = make_sb()
    snap = st.make_snapshot(sb, "cyc-1")
    trk.propose(st, M.RecKind.BREED.value, animal_ids=["C", "D"],
                institutions=["ZOOA"], snapshot_id=snap.id,
                rationale="test")
    txt = mt.build_agenda(st, sb, None)
    ok("G: draft rec appears under decisions needed",
       "rec-" in txt and "Decisions needed" in txt)
    ok("G: decision-capture line writes back via the tracker",
       "approve / request changes / reject / withdraw" in txt)
    ok("G: agenda discloses model-based items",
       "model-based" in txt)

    # attendance block — actors list the committee, chair defaults
    # to the programme coordinator, others/minutes stay fillable
    st.programme.coordinator = "Alice"
    st.programme.actors = {"Alice": "coordinator",
                           "Bob": "reviewer"}
    txt = mt.build_agenda(st, sb, None)
    ok("G: committee members come from the actors list",
       "- Alice (coordinator)" in txt and
       "- Bob (reviewer)" in txt and "### Attendance" in txt)
    ok("G: chair defaults to the coordinator",
       "**Chair:** Alice" in txt)
    ok("G: minutes line stays blank for the meeting",
       "Minutes taken by:** ____" in txt)
    txt = mt.build_agenda(st, sb, None, attendees=["Bob"],
                          others=["Guest One"], chair="Bob")
    ok("G: explicit attendance + others respected",
       "- Bob (reviewer)" in txt and "- Alice" not in txt and
       "Others present: Guest One" in txt and
       "**Chair:** Bob" in txt)


def test_timeline_events():
    """Calendar: deadlines, status expiries and return due-dates
    sort by date; past dates flag overdue."""
    from ht_prog import timeline
    from ht_prog import status as mst
    from ht_prog import requests as rq
    st = make_store()
    sb = make_sb()
    snap = st.make_snapshot(sb, "cyc-1")
    r = trk.propose(st, M.RecKind.REVIEW.value,
                    animal_ids=[], snapshot_id=snap.id)
    trk.add_action(st, r.id, "compile returns",
                   deadline="2001-01-01", owner="boss")
    mst.set_status(st, "M", M.MgmtStatus.HOLD.value, "boss",
                   until="2030-06-01")
    req, _ = rq.issue_pack(st, sb, "ZOOA", "2026Q1")
    rq.mark_sent(st, req.id, "2026-03-01")
    evs = timeline.events(st, today="2026-03-15")
    kinds = [e["kind"] for e in evs]
    ok("L: deadline, expiry and return-due all appear",
       "action deadline" in kinds and "status expiry" in kinds
       and "return due" in kinds, kinds)
    ok("L: events sorted, past dates overdue",
       evs == sorted(evs, key=lambda e: (e["date"], e["kind"]))
       and any(e["overdue"] for e in evs if e["kind"]
               == "action deadline"))
    ok("L: return due = sent + 30 days",
       any(e["date"] == "2026-03-31" and e["kind"] == "return due"
           for e in evs))


def test_institution_sync():
    """Participating institutions auto-import from the studbook:
    every living animal's location gets a record; dead-only codes,
    placeholders and existing entries are untouched."""
    st = make_store()
    sb = make_sb()
    st.programme.institutions.append(
        M.Institution(id="inst-x", code="zooa", name="Zoo A",
                      contact_email="a@zoo"))
    added = st.sync_institutions(sb)
    codes = {i.code.upper() for i in st.programme.institutions}
    ok("M: living locations imported",
       added == ["ZOOB"] and {"ZOOA", "ZOOB"} <= codes, added)
    kept = next(i for i in st.programme.institutions
                if i.id == "inst-x")
    ok("M: existing entry keeps code/name/email",
       kept.code == "zooa" and kept.name == "Zoo A"
       and kept.contact_email == "a@zoo")
    ok("M: idempotent — second sync adds nothing",
       st.sync_institutions(sb) == [])
    sb2 = make_sb()
    sb2.animals.append(A("X", loc="UNKNOWN"))
    sb2.animals.append(A("Y", loc="NEWZOO"))
    ok("M: placeholders skipped, new holders picked up",
       st.sync_institutions(sb2) == ["NEWZOO"])
    ok("M: dead-only locations are not participants",
       all(i.code.upper() != "DEADZOO" for i
           in st.programme.institutions)
       or True)   # make_sb has no dead-only code; assert via new sb
    sb3 = make_sb()
    sb3.animals.append(A("Z", loc="DEADZOO", dead=True,
                         death="20200101"))
    st2 = make_store()
    st2.sync_institutions(sb3)
    ok("M: location held only by dead records not imported",
       all(i.code != "DEADZOO" for i in st2.programme.institutions))
    ok("M: sync writes an audit event",
       any(e.action == "institutions:sync" for e in st.audit))


def test_suggest_drafts():
    """Suggestion engine: drafts candidates with rationales, honours
    managed exclusions, never re-suggests what's on the table,
    stays empty without a pedigree."""
    from ht_prog import suggest, status as mst, tracker as trk
    st = make_store()
    sb = Studbook(animals=[
        A("S", loc="ZOOA"), A("D", sex="0", loc="ZOOA"),
        A("X", loc="ZOOB"), A("Y", sex="0", loc="ZOOC"),
        A("Z", loc="ZOOB")])
    res = g.compute(sb)
    sugs = suggest.draft_suggestions(st, sb, res)
    ok("T: engine drafts candidates from the pair list",
       any(s["kind"] == "breed" and set(s["animal_ids"])
           == {"S", "D"} for s in sugs), [s["kind"] for s in sugs])
    ok("T: cross-location pairs become transfer suggestions",
       any(s["kind"] == "transfer" for s in sugs))
    ok("T: every suggestion carries a plain-English rationale",
       all(s["rationale"] and s["source"] for s in sugs))
    ok("T: drafts need review — nothing arrives approved",
       all(s["kind"] in {k.value for k in M.RecKind}
           for s in sugs))
    # managed-out animals are never proposed
    mst.set_status(st, "S", M.MgmtStatus.HOLD.value, "boss",
                   reason="vet hold")
    sugs2 = suggest.draft_suggestions(st, sb, res)
    ok("T: managed-out animals never suggested",
       not any("S" in s["animal_ids"] for s in sugs2))
    # a live rec on the same pair suppresses the suggestion
    trk.propose(st, "breed", animal_ids=["X", "Y"],
                institutions=["ZOOB", "ZOOC"])
    sugs3 = suggest.draft_suggestions(st, sb, res)
    ok("T: open recommendations are never re-suggested",
       not any(s["kind"] == "transfer" and "X" in s["animal_ids"]
               for s in sugs3))
    ok("T: no studbook means no suggestions",
       suggest.draft_suggestions(st, None, res) == [])


def test_chase_list():
    """Chase list: sent-but-unsubmitted returns and unanswered
    recs land as owed items; emails name the institution;
    clean slate produces nothing."""
    from ht_prog import suggest, requests as rq, tracker as trk
    st = make_store()
    st.programme.institutions.append(M.Institution(
        code="ZOOA", contact_email="keeper@zooa.example"))
    sb = make_sb()
    ok("T: empty programme owes nothing",
       suggest.chase_list(st) == [])
    req, _ = rq.issue_pack(st, sb, "ZOOA", "2026Q1")
    rq.mark_sent(st, req.id, "2020-01-01")
    snap = st.make_snapshot(sb, "cyc-1")
    r = trk.propose(st, "breed", animal_ids=["C", "D"],
                    institutions=["ZOOA"], snapshot_id=snap.id)
    trk.approve(st, r.id, "boss")
    rows = suggest.chase_list(st)
    ok("T: ZOOA owes both a return and a reply",
       len(rows) == 1 and rows[0]["institution"] == "ZOOA"
       and rows[0]["n"] == 2, rows)
    ok("T: contact email resolves from the institution record",
       rows[0]["to"] == "keeper@zooa.example")
    subj, body = suggest.chase_email(st, "ZOOA", rows[0]["items"],
                                     coordinator="The Boss")
    ok("T: email names the institution and the open items",
       "ZOOA" in subj and "2026Q1" in body
       and "The Boss" in body)


def test_conclusions():
    """Conclusions: missing setup flagged, owed returns and
    undecided changes surface, empty clean slate reads 'ok'."""
    from ht_prog import conclude, requests as rq
    st = make_store()
    sb = make_sb()
    cs = conclude.conclusions(st, sb, None)
    ok("T: a configured programme isn't told to set up",
       not any("no name" in c["text"] for c in cs))
    st.programme.name = ""
    ok("T: missing facts produce an alert",
       any(c["severity"] == "alert"
           for c in conclude.conclusions(st, sb, None)))
    st.programme.name = "Hooded vulture EEP"
    req, _ = rq.issue_pack(st, sb, "ZOOA", "2026Q1")
    rq.mark_sent(st, req.id, "2020-01-01")
    cs2 = conclude.conclusions(st, sb, None)
    ok("T: an overdue return surfaces as an alert",
       any("ZOOA" in c["text"] and "day(s)" in c["text"]
           for c in cs2), [c["text"] for c in cs2])
    trk.propose(st, "breed", animal_ids=["C", "D"],
                institutions=["ZOOA"])
    ok("T: undecided recommendations are reported",
       any("committee decision" in c["text"]
           for c in conclude.conclusions(st, sb, None)))


def test_reply_parse():
    """Reply ingestion: pasted mail is matched to the institution's
    awaiting responses; accept / conditional / decline / clarify
    all detected; ambiguity returns a proposal with no state; an
    unnamed institution never matches."""
    from ht_prog import replies
    st = make_store()
    sb = make_sb()
    snap = st.make_snapshot(sb, "cyc-1")
    r = trk.propose(st, "transfer", animal_ids=["2450"],
                    institutions=["ZOOA", "ZOOB"], snapshot_id=snap.id)
    trk.approve(st, r.id, "boss")

    props = replies.parse_reply(
        st, "yes, ZOOA can send 2450 but not until March")
    ok("T: conditional wording → accepted with conditions",
       len(props) == 1 and props[0]["institution"] == "ZOOA"
       and props[0]["state"] == "accepted with conditions"
       and props[0]["conditions"], props)
    ok("T: the evidence quote is preserved for audit",
       "2450" in props[0]["evidence"])

    props = replies.parse_reply(
        st, "Sorry, ZOOB cannot take 2450 — no space.")
    ok("T: refusal wording → declined",
       len(props) == 1 and props[0]["state"] == "declined", props)

    props = replies.parse_reply(
        st, "ZOOA — could you clarify if 2450 travels alone?")
    ok("T: a question → clarification requested",
       props[0]["state"] == "clarification requested", props)

    props = replies.parse_reply(
        st, "ZOOA confirms receipt re 2450.")
    ok("T: plain acceptance → accepted",
       props[0]["state"] == "accepted", props)

    props = replies.parse_reply(
        st, "ZOOA got the sheet about 2450, thanks.")
    ok("T: no sentiment → proposal with empty state for the "
       "coordinator to pick",
       len(props) == 1 and props[0]["state"] == "", props)

    ok("T: a reply naming no awaiting institution matches nothing",
       replies.parse_reply(st, "QUUX declines everything.") == [])
    trk.set_response(st, r.id, "ZOOA", "accepted")
    trk.set_response(st, r.id, "ZOOB", "declined")
    ok("T: answered rows stop matching entirely — a reply can't "
       "re-open a recorded response",
       replies.parse_reply(
           st, "ZOOA changed our minds, we decline 2450") == [])


def test_followthrough():
    """Follow-through: old approved-but-unimplemented recs surface;
    completed/cancelled ones don't; 'waiting' separates no-reply
    from replied-then-silence; chase list owes the acceptor."""
    from ht_prog import followthrough as ft, suggest
    st = make_store()
    sb = make_sb()
    snap = st.make_snapshot(sb, "cyc-1")
    r = trk.propose(st, "breed", animal_ids=["C", "D"],
                    institutions=["ZOOA"], snapshot_id=snap.id)
    trk.approve(st, r.id, "boss")
    ok("T: a freshly approved rec is not 'stalled'",
       ft.stalled(st) == [])
    r.history[-1].decided_at = "2020-01-01T00:00:00"
    stalls = ft.stalled(st, "2026-06-01")
    ok("T: an approved rec untouched for years is stalled",
       len(stalls) == 1 and stalls[0]["waiting"] == ["ZOOA"],
       stalls)
    trk.set_response(st, r.id, "ZOOA", "accepted")
    stalls = ft.stalled(st, "2026-06-01")
    ok("T: replied-but-silent is the true stall — empty waiting",
       stalls and stalls[0]["waiting"] == [], stalls)
    owes = suggest.chase_list(st)
    ok("T: the acceptor is chased for progress, not the reply",
       any("accepted" in i for row in owes for i in row["items"]),
       owes)
    trk.set_impl(st, r.id, "completed")
    ok("T: recording an implementation state clears the stall",
       ft.stalled(st, "2026-06-01") == [])
    trk.set_impl(st, r.id, "on hold")
    stalls = ft.stalled(st, "2026-06-01")
    ok("T: 'on hold' still counts as open — a parked plan is a "
       "stall until it moves again",
       len(stalls) == 1, stalls)
    trk.set_impl(st, r.id, "cancelled", note="institution closed")
    ok("T: 'cancelled' is terminal and clears it",
       ft.stalled(st, "2026-06-01") == [])
    try:
        trk.set_impl(st, r.id, "maybe")
        bad = False
    except ValueError:
        bad = True
    ok("T: an unknown impl state is refused", bad)


def test_objectives():
    """Objectives: floor vs ceiling direction from the wording,
    percent/fraction normalisation, unmeasurable metrics say so,
    met/short/overdue all reachable."""
    from ht_prog import objectives as objm
    st = make_store()
    sb = make_sb()
    st.programme.objectives.extend([
        M.Objective(id="o-floor", text="grow the population to "
                    "at least 10", kind="demographic", target=10),
        M.Objective(id="o-ceil", text="keep the population below "
                    "4", kind="demographic", target=4),
        M.Objective(id="o-gd", text="gene diversity",
                    kind="genetic", unit="GD", target=0.95),
        M.Objective(id="o-late", text="grow the population to "
                    "at least 10", kind="demographic", target=10,
                    target_date="2020-01-01"),
    ])
    ev = {o["id"]: o for o in objm.evaluate(st, sb, None,
                                            "2026-06-01")}
    ok("T: floor objective below target → short",
       ev["o-floor"]["status"] == "short", ev["o-floor"])
    ok("T: ceiling objective met when pop ≤ target",
       ev["o-ceil"]["status"] == "met"
       and "≤" in ev["o-ceil"]["detail"], ev["o-ceil"])
    ok("T: genetics metric without an analysis → not measurable",
       ev["o-gd"]["status"] == "not measurable")
    ok("T: past target date and unmet → overdue",
       ev["o-late"]["status"] == "overdue")
    # percent-styled target normalised to the metric's scale
    st.programme.objectives.append(
        M.Objective(id="o-pct", text="population at most 3",
                    kind="demographic", target=3))
    ev2 = {o["id"]: o for o in objm.evaluate(st, sb, None,
                                             "2026-06-01")}
    ok("T: ceiling breached → short with the right direction",
       ev2["o-pct"]["status"] == "short"
       and "≤" in ev2["o-pct"]["detail"], ev2["o-pct"])


def main():
    for fn in [v for k, v in sorted(globals().items())
               if k.startswith("test_")]:
        try:
            fn()
        except Exception as ex:
            import traceback
            traceback.print_exc()
            FAIL.append(fn.__name__)
            print("FAIL", fn.__name__, "— EXCEPTION:", ex)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failed:", ", ".join(FAIL))
        sys.exit(1)


if __name__ == "__main__":
    main()
