"""Regression suite for the external review findings F01-F15.

Run:  python tests/test_regressions.py   (from the repo root)
Each test builds real Animal/Studbook objects — no mocks of the model
classes. Analytic fixtures use the base assumptions of the report:
unrelated, non-inbred founders; fully recorded parentage.
"""
import datetime as dt
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ht_qc.models import (Animal, CandidateParent, Studbook,
                           parse_date)
from ht_qc import parsers, fixes, project, checks
from ht_gen import genetics as g
from ht_gen import planning as pl

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    line = (("PASS" if cond else "FAIL") + " " + name +
            (" — " + str(detail) if detail else ""))
    print(line.encode("ascii", "backslashreplace").decode("ascii"))


def near(a, b, tol=1e-6):
    return abs(a - b) <= tol


def A(id, sire="", dam="", sex="1", dead=False, birth="20000101",
      death="", sel=True, **kw):
    return Animal(id=id, sire=sire, dam=dam, sex_raw=sex, dead=dead,
                  selected=sel,
                  birth=parse_date(birth), birth_raw=birth,
                  death=parse_date(death), death_raw=death, **kw)


def K(res, i, j):
    return float(res.K[res.index[i], res.index[j]])


# ---------------------------------------------------------------------------
# Kinship fixtures
# ---------------------------------------------------------------------------
def test_founder_self():
    sb = Studbook(animals=[A("P")])
    r = g.compute(sb)
    ok("founder self-kinship = 0.5", near(K(r, "P", "P"), 0.5))
    ok("founder F = 0", near(r.F[r.index["P"]], 0.0))


def test_parent_offspring():
    sb = Studbook(animals=[A("P"), A("Q", sex="0"),
                         A("C", sire="P", dam="Q")])
    r = g.compute(sb)
    ok("parent-offspring k = 0.25", near(K(r, "P", "C"), 0.25))
    ok("offspring F = 0", near(r.F[r.index["C"]], 0.0))


def test_full_sibs():
    sb = Studbook(animals=[A("P", dead=True, death="20100101"),
                         A("Q", sex="0", dead=True, death="20100101"),
                         A("C", sire="P", dam="Q"),
                         A("D", sire="P", dam="Q", sex="0")])
    r = g.compute(sb)
    ok("full-sib k = 0.25", near(K(r, "C", "D"), 0.25))


def test_half_sibs():
    sb = Studbook(animals=[A("P", dead=True, death="20100101"),
                         A("Q", sex="0", dead=True, death="20100101"),
                         A("R", sex="0", dead=True, death="20100101"),
                         A("C", sire="P", dam="Q"),
                         A("D", sire="P", dam="R", sex="0")])
    r = g.compute(sb)
    ok("half-sib k = 0.125", near(K(r, "C", "D"), 0.125))


def test_sib_offspring_F():
    sb = Studbook(animals=[A("P"), A("Q", sex="0"),
                         A("C", sire="P", dam="Q"),
                         A("D", sire="P", dam="Q", sex="0"),
                         A("E", sire="C", dam="D")])
    r = g.compute(sb)
    ok("offspring of full sibs F = 0.25", near(r.F[r.index["E"]], 0.25))


def test_parent_offspring_mating():
    sb = Studbook(animals=[A("P"), A("Q", sex="0"),
                         A("C", sire="P", dam="Q", sex="0"),
                         A("E", sire="P", dam="C")])
    r = g.compute(sb)
    ok("parent-offspring mating F = 0.25",
       near(r.F[r.index["E"]], 0.25))


def test_two_full_sib_pool_metrics():
    """Report fixture: only two full-sib survivors of dead founders."""
    sb = Studbook(animals=[A("P", dead=True, death="20100101"),
                         A("Q", sex="0", dead=True, death="20100101"),
                         A("C", sire="P", dam="Q"),
                         A("D", sire="P", dam="Q", sex="0")])
    r = g.compute(sb)
    pmk = g.pool_mean_kinship(r)
    ok("two full-sib pool mean MK = 0.375", near(pmk, 0.375))
    ok("GD = 0.625", near(g.gene_diversity(r), 0.625))
    ok("FGE = 4/3", near(g.founder_genome_equivalents(r), 4.0 / 3.0))


# ---------------------------------------------------------------------------
# F04 — MULT kinship must not depend on record order
# ---------------------------------------------------------------------------
def test_mult_order_independence():
    def build(order):
        animals = {"P": A("P", dead=True, death="20100101"),
                   "Q": A("Q", sex="0", dead=True, death="20100101"),
                   "C": A("C", sire="MULT1", dam="Q",
                          sire_candidates=[CandidateParent("P", 1.0)])}
        return Studbook(animals=[animals[i] for i in order])
    r1 = g.compute(build(["P", "Q", "C"]))
    r2 = g.compute(build(["C", "Q", "P"]))
    r3 = g.compute(build(["Q", "C", "P"]))
    k1 = K(r1, "P", "C")
    ok("k(P,C) = 0.25 with P before C", near(k1, 0.25))
    ok("k(P,C) = 0.25 with C before P", near(K(r2, "P", "C"), 0.25))
    ok("k(P,C) = 0.25 with Q,C,P order", near(K(r3, "P", "C"), 0.25))


def test_cycle_is_reported():
    # X's sire is Y and Y's sire is X — a cycle
    sb = Studbook(animals=[A("X", sire="Y"), A("Y", sire="X", sex="0")])
    r = g.compute(sb)
    ok("cycle produces a warning", any("cycle" in w.lower()
                                       for w in r.warnings))


# ---------------------------------------------------------------------------
# F03 — ZIMS MULT definition blocks
# ---------------------------------------------------------------------------
ZIMS_MULT = """\
*Region: TEST
StudbookID;SireID;DamID;Sex;GenSelected;Dead;BirthDate;Location
1003;WILD;WILD;1;T;T;19900101;ZOOA
1155;WILD;WILD;1;T;T;19910101;ZOOA
1187;WILD;WILD;1;T;T;19890101;ZOOA
1059;WILD;WILD;1;T;T;19920101;ZOOA
1188;WILD;WILD;0;T;F;20000101;ZOOB
1199;WILD;WILD;0;T;F;20010101;ZOOB
1127;MULT3;1188;0;T;F;20100101;ZOOC
1153;MULT2;1199;0;T;F;20110101;ZOOC
ID:MULT3;
*SIRES:1003;1155
*SIREPROB:50.000000;50.000000
ID:MULT2;
*SIRES:1187;1059
*SIREPROB:50.000000;50.000000
"""


def test_zims_mult_definitions(tmp_path=None):
    p = os.path.join(tempfile.mkdtemp(), "sb.zims")
    open(p, "w").write(ZIMS_MULT)
    sb = parsers.parse_zims(p)
    ids = [a.id for a in sb.animals]
    ok("no phantom MULT animals", "MULT3" not in ids
       and "MULT2" not in ids, f"animals={len(ids)}")
    a1127 = sb.by_id["1127"]
    ok("1127 sire candidates 1003/1155 @0.5",
       [(c.pid, c.prob) for c in a1127.sire_candidates]
       == [("1003", 0.5), ("1155", 0.5)],
       [(c.pid, c.prob) for c in a1127.sire_candidates])
    a1153 = sb.by_id["1153"]
    ok("1153 sire candidates 1187/1059 @0.5",
       [(c.pid, c.prob) for c in a1153.sire_candidates]
       == [("1187", 0.5), ("1059", 0.5)])
    issues = checks.run_checks(sb)
    ok("no false mult_undefined",
       not any(i.rule == "mult_undefined" for i in issues))
    # write + reparse round trip
    out = p + ".out.zims"
    parsers.write_zims(sb, out)
    sb2 = parsers.parse_zims(out)
    ok("round-trip keeps candidates",
       [(c.pid, c.prob) for c in sb2.by_id["1127"].sire_candidates]
       == [("1003", 0.5), ("1155", 0.5)])
    ok("round-trip keeps 8 animals", len(sb2.animals) == 8)


def test_ped_mult_roundtrip():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sb.ped")
    sb = Studbook(animals=[
        A("P", dead=True, death="20100101"),
        A("Q", sex="0"), ])
    a = A("C", sire="MULT1", dam="Q")
    a.sire_candidates = [CandidateParent("P", 0.6),
                         CandidateParent("Q2", 0.4)]
    sb.animals.append(A("Q2", dead=True, death="20100101"))
    sb.animals.append(a)
    parsers.write_ped(sb, p)
    sb2 = parsers.parse_ped(p)
    cands = sb2.by_id["C"].sire_candidates
    ok("ped round-trip MULT candidates",
       [(c.pid, c.prob) for c in cands] == [("P", 0.6), ("Q2", 0.4)],
       [(c.pid, c.prob) for c in cands])


# ---------------------------------------------------------------------------
# F05 — population and eligibility
# ---------------------------------------------------------------------------
def test_all_dead_empty_pool():
    sb = Studbook(animals=[A("P", dead=True, death="20100101"),
                         A("Q", sex="0", dead=True, death="20110101")])
    r = g.compute(sb)
    ok("all-dead: living pool empty", len(r.living_idx) == 0)
    ok("all-dead: no candidate pairs", g.candidate_pairs(r) == [])
    ok("all-dead: warning emitted",
       any("no living" in w.lower() for w in r.warnings))


def test_ltf_excluded():
    ltf = A("L")
    ltf.extras["ExitMethod"] = "Lost to follow-up"
    sb = Studbook(animals=[A("P"), A("Q", sex="0"), ltf])
    r = g.compute(sb)
    ok("LTF excluded from living", r.index["L"] not in set(r.living_idx))
    ok("LTF excluded from pool", r.index["L"] not in set(r.pool_idx))


def test_sterile_no_recommendation():
    sb = Studbook(animals=[A("M", sex="2"),       # sterile male
                         A("F", sex="3"),       # sterile female
                         A("M2", sex="6"),      # contracepted male
                         A("F2", sex="7")])     # contracepted female
    r = g.compute(sb)
    ok("no breeding recs for sterile/contracepted",
       pl.recommendations(r) == [])


def test_unselected_excluded_from_pool():
    sb = Studbook(animals=[A("P", sel=False), A("Q", sex="0")])
    r = g.compute(sb)
    ok("unselected animal out of analysis pool",
       r.index["P"] not in set(r.pool_idx))
    ok("living still includes it",
       r.index["P"] in set(r.living_idx))


# ---------------------------------------------------------------------------
# F02 — dead flag preservation
# ---------------------------------------------------------------------------
def test_dead_no_date_stays_dead():
    sb = Studbook(animals=[A("D", dead=True)])
    changes = fixes.fix_dead_flags(sb)
    ok("dead without date stays dead", sb.animals[0].dead is True)
    ok("no resurrection change emitted",
       not any(c[1] == "Dead" and c[3] == "F" for c in changes))


def test_dead_recovery_from_zims():
    a = A("D", dead=True)
    a.extras["ExitMethod"] = "Died"
    a.extras["ZIMSExit"] = "20150301"
    sb = Studbook(animals=[a])
    fixes.fix_dead_flags(sb)
    ok("death date recovered from ZIMS event",
       sb.animals[0].death == dt.date(2015, 3, 1))


# ---------------------------------------------------------------------------
# F08 — what-if recompute
# ---------------------------------------------------------------------------
def test_remove_founder_mk():
    sb = Studbook(animals=[A("P"), A("Q", sex="0")])
    r = g.compute(sb)
    st = pl.pool_stats(r, [r.index["P"]])
    ok("lone remaining founder MK = 0.5", near(st["mean_mk"], 0.5))


def test_offspring_only_scenario():
    """Remove all living, add one full-sib offspring -> mean F = 0.25."""
    sb = Studbook(animals=[A("P"), A("Q", sex="0"),
                         A("C", sire="P", dam="Q"),
                         A("D", sire="P", dam="Q", sex="0")])
    r = g.compute(sb)
    st = pl.scenario_stats(
        r, remove=list(r.pool_idx),
        add_pairs=[(r.index["C"], r.index["D"])])
    ok("full-sib offspring scenario mean F = 0.25",
       near(st["mean_f"], 0.25), st["mean_f"])
    ok("scenario offspring counts in n", st["n"] == 1)


# ---------------------------------------------------------------------------
# F09 — gene drop allele retention
# ---------------------------------------------------------------------------
def test_gene_drop_one_offspring():
    sb = Studbook(animals=[A("P", dead=True, death="20100101"),
                         A("Q", sex="0", dead=True, death="20100101"),
                         A("C", sire="P", dam="Q")])
    r = g.compute(sb)
    pf, overall = pl.gene_drop(r, reps=500, seed=1)
    ok("one offspring retains 0.5 of founder alleles",
       near(overall, 0.5), overall)


def test_gene_drop_two_sibs():
    sb = Studbook(animals=[A("P", dead=True, death="20100101"),
                         A("Q", sex="0", dead=True, death="20100101"),
                         A("C", sire="P", dam="Q"),
                         A("D", sire="P", dam="Q", sex="0")])
    r = g.compute(sb)
    pf, overall = pl.gene_drop(r, reps=2000, seed=7)
    ok("two full sibs retain ~0.75 founder alleles",
       abs(overall - 0.75) < 0.06, overall)


# ---------------------------------------------------------------------------
# F10 — census
# ---------------------------------------------------------------------------
def test_census_dead_bird_counts():
    sb = Studbook(animals=[
        A("D", dead=True, birth="20000101", death="20100101"),
        A("L", sex="0", birth="20050101")])
    r = g.compute(sb)
    years, born, died, living = pl.census_trend(r)
    y2l = dict(zip(years, living))
    ok("2000 living = 1", y2l[2000] == 1)
    ok("2005 living = 2", y2l[2005] == 2)
    ok("2010 living = 1", y2l[2010] == 1)
    ok("gap years present", 2002 in years and 2007 in years)


# ---------------------------------------------------------------------------
# F01 — project round trip preserves edits
# ---------------------------------------------------------------------------
def test_project_keeps_edits():
    d = tempfile.mkdtemp()
    src = os.path.join(d, "src.zims")
    open(src, "w").write(ZIMS_MULT)
    sb = parsers.parse_zims(src)
    sb.by_id["1127"].location = "EDITED-TEST-LOCATION"
    proj = os.path.join(d, "t.sqcproj")
    project.save_project(proj, sb, app_name="test")
    stud, aux, manifest, _c, _p = project.extract_project(proj)
    sb2 = project.load_state(stud)
    ok("project state loads", sb2 is not None)
    ok("edit survives project round trip",
       sb2.by_id["1127"].location == "EDITED-TEST-LOCATION")
    ok("original file still archived for provenance",
       manifest["studbook"]["member"].startswith("studbook/"))


def test_project_dirty_field_survives():
    sb = Studbook(animals=[A("X"), A("Y", sex="0")])
    sb.animals[0].sire_candidates = [CandidateParent("Y", 0.5)]
    d = tempfile.mkdtemp()
    proj = os.path.join(d, "t.sqcproj")
    project.save_project(proj, sb)          # no source file — allowed now
    stud, aux, manifest, _c, _p = project.extract_project(proj)
    sb2 = project.load_state(stud)
    ok("candidate parentage survives",
       [(c.pid, c.prob) for c in sb2.animals[0].sire_candidates]
       == [("Y", 0.5)])


# ---------------------------------------------------------------------------
# F11 — date-estimate fields round-trip
# ---------------------------------------------------------------------------
def test_date_est_roundtrip():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sb.zims")
    a = A("X")
    a.birth_est = "Year"
    a.death_est = "Month"
    sb = Studbook(animals=[a],
                  columns=["StudbookID", "Sex", "BirthDateEst",
                           "DeathDateEst", "BirthDate"])
    parsers.write_zims(sb, p)
    sb2 = parsers.parse_zims(p)
    ok("BirthDateEst survives write+read",
       sb2.animals[0].birth_est == "Year",
       sb2.animals[0].birth_est)
    ok("DeathDateEst survives write+read",
       sb2.animals[0].death_est == "Month")


# ---------------------------------------------------------------------------
# F12 — lineage export
# ---------------------------------------------------------------------------
def test_lineage_unknown_sex():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "lin.csv")
    sb = Studbook(animals=[A("U", sex="5"), A("M", sex="1"),
                         A("F", sex="0")])
    a = A("C", sire="M", dam="F", location="Zoo, City")
    sb.animals.append(a)
    parsers.write_lineage(sb, p)
    import csv
    rows = {r[0]: r for r in csv.reader(open(p)) if r and r[0] != "ID"}
    ok("unknown sex not written as male", rows["U"][3] != "0",
       rows["U"][3])
    ok("comma in location doesn't corrupt row",
       rows["C"][8] == "Zoo, City" and len(rows["C"]) == 18)


# ---------------------------------------------------------------------------
# F13 — anonymization boundary
# ---------------------------------------------------------------------------
def test_anonymize_numeric_entity():
    from ht_ai.anonymize import Anonymizer
    sb = Studbook(animals=[A("X", local_id="001")])
    an = Anonymizer()
    text = "F range 0.001-0.05; localID 001 here."
    masked, _counts = an.anonymize(text, sb)
    ok("decimal not corrupted", "0.001-0.05" in masked, masked)
    ok("real id still masked", "localID 001 here" not in masked
       and "localID [LOCALID_" in masked, masked)
    restored, n = an.restore(masked)
    ok("restore round-trips", "localID 001 here" in restored)


def test_anonymize_map_merge_concurrent():
    """Two live instances must not clobber each other's saved map.

    The AI tab builds its anonymizer once at app start while report
    windows load() fresh each call — a stale writer's save() would
    otherwise erase entries it never saw (the 'placeholders not
    restored on import' failure)."""
    from ht_ai.anonymize import Anonymizer
    sb1 = Studbook(animals=[A("P", location="ALPHAVILLE")])
    sb2 = Studbook(animals=[A("Q", location="BRAVOTON")])
    w1 = Anonymizer.load()              # window-1 snapshot
    w2 = Anonymizer.load()              # window-2 snapshot — same base
    m1, _ = w1.anonymize("Held at ALPHAVILLE", sb1)
    m2, _ = w2.anonymize("Held at BRAVOTON", sb2)
    fin = Anonymizer.load()
    ok("first writer's entries survive the second save",
       "ALPHAVILLE" in fin.restore(m1)[0], fin.restore(m1)[0])
    ok("second writer's entries resolve too",
       "BRAVOTON" in fin.restore(m2)[0], fin.restore(m2)[0])


def test_anonymize_studbook_ids():
    """Studbook IDs (and sire/dam refs to real IDs) are masked as
    SBID; parentage codes (WILD/UNK/MULT) and pseudo-ID rows carry no
    identity and stay readable."""
    from ht_ai.anonymize import Anonymizer
    sb = Studbook(animals=[
        A("SB1001", sire="SB2001", dam="SB2002"),
        A("SB2001"), A("SB2002"),
        A("SB3001", sire="WILD", dam="MULT2"),
        A("MULT2"),                       # pseudo-ID row — not masked
    ])
    an = Anonymizer()
    text = ("Pair SB1001 (sire SB2001 x dam SB2002); "
            "SB3001 is wild-caught, parents WILD/MULT2.")
    masked, _counts = an.anonymize(text, sb)
    ok("real ids masked",
       "SB1001" not in masked and "SB2001" not in masked
       and "SB2002" not in masked, masked)
    ok("parent refs masked too", "SB3001" not in masked, masked)
    ok("pseudo-codes left alone", "WILD/MULT2" in masked, masked)
    restored, _n = an.restore(masked)
    ok("round-trips", "SB1001" in restored and "SB2001" in restored
       and "SB3001" in restored, restored)


# ---------------------------------------------------------------------------
# F14 — placeholder IDs and local-ID scoping
# ---------------------------------------------------------------------------
def test_placeholder_ids_not_duplicates():
    sb = Studbook(animals=[
        A("A", local_id="Undetermined"),
        A("B", local_id="Undeterm"),
        A("C", local_id="INDETERMINATE")])
    issues = checks.run_checks(sb)
    ok("placeholder local IDs don't flag duplicates",
       not any(i.rule == "duplicate_localid" for i in issues))


def test_localid_scoped_by_institution():
    a1 = A("A1", local_id="123", location="ZOOA")
    a2 = A("A2", local_id="123", location="ZOOB")
    a3 = A("A3", local_id="123", location="ZOOA")
    sb = Studbook(animals=[a1, a2, a3])
    issues = checks.run_checks(sb)
    dups = [i for i in issues if i.rule == "duplicate_localid"]
    ok("cross-zoo reuse alone doesn't flag",
       len(dups) == 1 and "ZOOA" in dups[0].message,
       [d.message for d in dups])


# ---------------------------------------------------------------------------
# Retest findings R01–R04 (online regression retest 2026-10-18)
# ---------------------------------------------------------------------------
def test_matrix_excludes_sterile():
    """R01: sterile pair must not appear as a green recommendation."""
    sb = Studbook(animals=[A("M", sex="2"), A("F", sex="3")])
    r = g.compute(sb)
    males, females, K, em, ef = pl.mate_matrix(r)
    ok("default matrix has no sterile axes",
       males == [] and females == [])
    males, females, K, em, ef = pl.mate_matrix(
        r, include_ineligible=True)
    ok("ineligible animals appear only on request",
       males == [r.index["M"]] and females == [r.index["F"]])
    ok("ineligible flagged for informational rendering",
       em == [False] and ef == [False])
    ok("breeding_eligible agrees", not pl.breeding_eligible(r, 0))


def test_matrix_contracepted_and_fertile_mix():
    """R01: a contracepted male is grey while a fertile male is not."""
    sb = Studbook(animals=[A("M1", sex="1"), A("M2", sex="6"),
                         A("F", sex="0")])
    r = g.compute(sb)
    males, females, K, em, ef = pl.mate_matrix(
        r, include_ineligible=True)
    ok("contracepted male flagged ineligible",
       em[males.index(r.index["M2"])] is False)
    ok("fertile male flagged eligible",
       em[males.index(r.index["M1"])] is True)



def test_briefing_anchor_language():
    """R04: anchors must not claim proven unrelatedness or 'healthy'."""
    from ht_ai import briefing
    sb = Studbook(animals=[A("P"), A("Q", sex="0"),
                         A("C", sire="P", dam="Q")])
    r = g.compute(sb)
    txt = briefing.gen_briefing(
        r, [], [], [], sb=sb, issues=[])
    ok("no 'unrelated parents' claim",
       "0 = unrelated parents" not in txt)
    ok("F=0 qualified as recorded-pedigree only",
       "no inbreeding detected" in txt.lower())
    ok("no blanket 'is healthy' GD verdict",
       "is healthy" not in txt)


import json  # noqa: E402  (used by bridge tests)


# ---------------------------------------------------------------------------
# Coverage the comprehensive retest flagged as outstanding
# ---------------------------------------------------------------------------
def test_gene_drop_unequal_sire_probs():
    """Uncertain-parent sampling must weight candidates, not pick max."""
    sb = Studbook(animals=[
        A("P", dead=True, death="20100101"),
        A("Q", dead=True, death="20100101"),
        A("D", sex="0", dead=True, death="20100101"),
        A("C", sire="MULT1", dam="D",
          sire_candidates=[CandidateParent("P", 0.9),
                           CandidateParent("Q", 0.1)])])
    r = g.compute(sb)
    pf, overall = pl.gene_drop(r, reps=2000, seed=3)
    fi = {r.animals[i].id: k for k, i in enumerate(r.founders)}
    ok("90% sire dominates allele retention",
       abs(pf[fi["P"]] - 0.45) < 0.08, pf[fi["P"]])
    ok("10% sire retained rarely", pf[fi["Q"]] < 0.15,
       pf[fi["Q"]])
    ok("dam always contributes", abs(pf[fi["D"]] - 0.5) < 0.05,
       pf[fi["D"]])


def test_duplicate_studbook_id_flagged():
    a1, a2 = A("X"), A("X")
    sb = Studbook(animals=[a1, a2])
    issues = checks.run_checks(sb)
    ok("duplicate StudbookID is an error",
       any(i.rule == "duplicate_id" for i in issues))


def test_cleaned_file_full_roundtrip():
    """One cleaned .zims carrying MULT defs AND estimate fields."""
    d = tempfile.mkdtemp()
    p = os.path.join(d, "clean.zims")
    a = A("C", sire="MULT1", dam="D")
    a.sire_candidates = [CandidateParent("P", 0.5),
                         CandidateParent("Q", 0.5)]
    a.birth_est = "Year"
    d2 = A("D", sex="0", dead=True, death="20100101")
    d2.death_est = "Month"
    sb = Studbook(animals=[A("P", dead=True, death="20000101"),
                         A("Q", dead=True, death="20000101"), d2, a],
                  columns=["StudbookID", "SireID", "DamID", "Sex",
                           "Dead", "BirthDate", "BirthDateEst",
                           "DeathDate", "DeathDateEst"])
    parsers.write_zims(sb, p)
    sb2 = parsers.parse_zims(p)
    c2 = sb2.by_id["C"]
    ok("cleaned zims: candidates",
       [(c.pid, c.prob) for c in c2.sire_candidates]
       == [("P", 0.5), ("Q", 0.5)])
    ok("cleaned zims: BirthDateEst", c2.birth_est == "Year")
    ok("cleaned zims: DeathDateEst",
       sb2.by_id["D"].death_est == "Month")
    ok("cleaned zims: no phantom animals", len(sb2.animals) == 4)


def test_briefing_ne_wording():
    """R04 residual: Ne must be described as idealized, not observed."""
    from ht_ai import briefing
    sb = Studbook(animals=[A("P"), A("Q", sex="0"),
                         A("C", sire="P", dam="Q")])
    r = g.compute(sb)
    txt = briefing.gen_briefing(r, [], [], [], sb=sb, issues=[])
    ok("Ne described as idealized", "idealized" in txt.lower())
    ok("no observed-breeding claim",
       "actually breeding" not in txt.lower()
       or "not measure how many animals actually bred" in txt.lower())



# ---------------------------------------------------------------------------
# R07 — invalid pedigree blocks actionable genetics
# ---------------------------------------------------------------------------
def test_duplicate_id_blocks():
    sb = Studbook(animals=[A("P"), A("Q", sex="0"), A("P"),
                         A("D", sire="P", dam="Q", sex="0")])
    r = g.compute(sb)
    ok("duplicate ids block analysis",
       any("duplicate" in b.lower() for b in r.blocked), r.blocked)
    ok("candidate_pairs withheld", g.candidate_pairs(r, 10) == [])
    ok("recommendations withheld", pl.recommendations(r, 10) == [])
    ok("projection withheld", g.project_gd(r, 10.0) == [])
    pf, overall = pl.gene_drop(r, reps=10, seed=1)
    ok("gene drop withheld", pf == [] and overall is None)
    try:
        pl.scenario_stats(r, add_pairs=[(r.index["P"], r.index["Q"])])
        ok("scenario raises when blocked", False)
    except ValueError:
        ok("scenario raises when blocked", True)


def test_cycle_blocks():
    sb = Studbook(animals=[A("X", sire="Y"), A("Y", sire="X", sex="0")])
    r = g.compute(sb)
    ok("cycle blocks analysis",
       any("cycle" in b.lower() for b in r.blocked), r.blocked)


def test_duplicate_and_cycle_combined():
    sb = Studbook(animals=[A("X", sire="Y"), A("Y", sire="X", sex="0"),
                         A("Y", sex="0")])
    r = g.compute(sb)
    ok("dup + cycle both reported", len(r.blocked) >= 2, r.blocked)
    ok("clean pedigrees stay unblocked",
       g.compute(Studbook(animals=[A("P"), A("Q", sex="0")])).blocked
       == [])


# ---------------------------------------------------------------------------
# R08 — scenario survival is a probability (expected-value model)
# ---------------------------------------------------------------------------
def _sib_fixture():
    return Studbook(animals=[A("P", dead=True, death="20100101"),
                           A("Q", sex="0", dead=True,
                             death="20100101"),
                           A("C", sire="P", dam="Q"),
                           A("D", sire="P", dam="Q", sex="0")])


def test_survival_zero_adds_nothing():
    r = g.compute(_sib_fixture())
    st = pl.scenario_stats(
        r, remove=list(r.pool_idx),
        add_pairs=[(r.index["C"], r.index["D"])], survival=0.0)
    ok("survival 0 -> n = 0", st["n"] == 0, st["n"])


def test_survival_one_full_member():
    r = g.compute(_sib_fixture())
    st = pl.scenario_stats(
        r, remove=list(r.pool_idx),
        add_pairs=[(r.index["C"], r.index["D"])], survival=1.0)
    ok("survival 1 -> n = 1", st["n"] == 1, st["n"])
    ok("survival 1 -> offspring F = 0.25", near(st["mean_f"], 0.25),
       st["mean_f"])
    ok("survival 1 -> MK = 0.625", near(st["mean_mk"], 0.625),
       st["mean_mk"])
    ok("survival 1 -> GD = 0.375", near(st["gd"], 0.375), st["gd"])
    ok("survival 1 -> FGE = 0.8", near(st["fge"], 0.8), st["fge"])


def test_survival_intermediate_weights():
    r = g.compute(_sib_fixture())
    st = pl.scenario_stats(
        r, remove=list(r.pool_idx),
        add_pairs=[(r.index["C"], r.index["D"])], survival=0.5)
    ok("survival 0.5 -> expected n = 0.5", near(st["n"], 0.5), st["n"])
    try:
        pl.scenario_stats(r, survival=1.5)
        ok("survival out of range raises", False)
    except ValueError:
        ok("survival out of range raises", True)


# ---------------------------------------------------------------------------
# R09 — RecFile = committed pairing plan, self-consistent columns
# ---------------------------------------------------------------------------
ZIMS_R9 = """\
*Region: TEST
StudbookID;SireID;DamID;Sex;GenSelected;Dead;BirthDate;Location
M1;WILD;WILD;1;T;F;19900101;ZOOA
F1;WILD;WILD;0;T;F;19910101;ZOOA
M2;WILD;WILD;1;T;F;19920101;ZOOB
F2;WILD;WILD;0;T;F;19930101;ZOOA
"""





# ---------------------------------------------------------------------------
# R06 — chart geometry regression guard (source-level)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# R07 residual — mate matrix + pair detail respect the blocked gate
# ---------------------------------------------------------------------------
def test_matrix_all_grey_when_blocked():
    sb = Studbook(animals=[A("P"), A("Q", sex="0"), A("P"),
                         A("D", sire="P", dam="Q", sex="0")])
    r = g.compute(sb)
    males, females, K, em, ef = pl.mate_matrix(r)
    ok("blocked matrix flags every axis ineligible",
       not any(em) and not any(ef), (em, ef))
    males, females, K, em, ef = pl.mate_matrix(
        r, include_ineligible=True)
    ok("blocked informational matrix also all-ineligible",
       not any(em) and not any(ef), (em, ef))
    txt = pl.pair_explanation(r, r.index["P"], r.index["Q"])
    ok("pair detail cannot read as a recommendation",
       "recommended" not in txt.split("·")[0].lower()
       and "INVALID PEDIGREE" in txt, txt[:80])


# ---------------------------------------------------------------------------
# R10 — flat .zims export carries merged record-level context
# ---------------------------------------------------------------------------
def test_zims_export_keeps_merged_context():
    from ht_qc.models import is_ltf
    d = tempfile.mkdtemp()
    p = os.path.join(d, "clean.zims")
    a = A("X")
    a.extras["ExitMethod"] = "LTF"        # merged event-window flag
    a.extras["BirthEst"] = "Year"         # merged date estimate
    b = A("Y", sex="0")
    b.extras["BirthType"] = "Wild"
    sb = Studbook(animals=[a, b],
                  columns=["StudbookID", "SireID", "DamID", "Sex",
                           "Dead", "BirthDate", "Location"])
    parsers.write_zims(sb, p)
    sb2 = parsers.parse_zims(p)
    ok("LTF flag survives flat round-trip",
       is_ltf(sb2.by_id["X"]), sb2.by_id["X"].extras)
    ok("merged date-estimate survives",
       sb2.by_id["X"].extras.get("BirthEst") == "Year")
    ok("merged birth type survives",
       sb2.by_id["Y"].extras.get("BirthType") == "Wild")
    ok("internal extras never emitted",
       "_extra_fields" not in open(p, encoding="utf-8").read())


# ---------------------------------------------------------------------------
# R11 — PED analysis date policy
# ---------------------------------------------------------------------------
def test_ped_analysis_date():
    import datetime as dt
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sb.ped")
    parsers.write_ped(Studbook(animals=[A("X")]), p)
    head = open(p).readline()
    today = dt.date.today().strftime("%Y%m%d")
    ok("no-date ped gets today, not a placeholder",
       today in head and "20000101" not in head, head.strip())
    sb2 = parsers.parse_ped(p)
    p2 = os.path.join(d, "sb2.ped")
    parsers.write_ped(sb2, p2)
    ok("supplied analysis date preserved on re-export",
       today in open(p2).readline())


# ---------------------------------------------------------------------------
# R12 — empty scenario reports unavailable, not zero metrics
# ---------------------------------------------------------------------------


def test_recfile_rows_shared_engine():
    """Desktop + web RecFile parity — planning.recfile_rows is the
    single implementation both export paths use."""
    sb = Studbook(animals=[A("M1", location="ZOOA"),
                          A("F1", sex="0", location="ZOOA"),
                          A("M2", location="ZOOB"),
                          A("F2", sex="0", location="ZOOA")])
    r = g.compute(sb)
    rows = pl.recfile_rows(r, 10)
    ok("recfile_rows: one row per animal",
       len(rows) == len({x[0] for x in rows}), [x[0] for x in rows])
    by = {x[0]: x for x in rows}
    ok("recfile_rows: same-institution pair",
       by["F1"][1] == "Breed at current institution"
       and by["F1"][2] == "", by["F1"])
    ok("recfile_rows: transfer dest = sire institution",
       by["F2"][1] == "Transfer to mate" and by["F2"][2] == "ZOOB"
       and by["F2"][4] == "M2", by["F2"])
    r2 = g.compute(Studbook(animals=[A("X", sire="Y"),
                                   A("Y", sire="X", sex="0")]))
    try:
        pl.recfile_rows(r2, 5)
        ok("recfile_rows raises on blocked pedigree", False)
    except ValueError:
        ok("recfile_rows raises on blocked pedigree", True)


def test_pair_report():
    """Curator-facing pair report: narrative sections, a clear
    recommendation with the required movement, key-figures appendix,
    and a plain-text variant for email. Blocked pedigrees still
    report but withhold the impact projection."""
    sb = Studbook(animals=[
        A("P", dead=True, death="20150101", birth="19900101"),
        A("Q", sex="0", dead=True, death="20150101", birth="19900101"),
        A("C", sire="P", dam="Q", birth="20000101"),
        A("D", sire="P", dam="Q", sex="0", birth="20100101"),
        A("M", location="ZOOA", birth="20100101"),
        A("F", sex="0", location="ZOOB", birth="20100101"),
        A("Y", birth="20250101", location="ZOOC")])
    r = g.compute(sb)
    html = pl.pair_report(r, r.index["M"], r.index["F"])
    ok("pair report names both parents",
       "Sire M" in html and "Dam F" in html)
    ok("pair report shows kinship",
       "Pair kinship" in html and "0.0000" in html)
    ok("pair report reports F vs the configured threshold",
       "configured 0.0625 threshold" in html
       and "first-cousin" in html)
    ok("pair report has recommendation + action",
       "Recommendation" in html and "Transfer F to ZOOA" in html)
    ok("pair report has population impact",
       "Population impact" in html and "Gene diversity %" in html)
    ok("pair report shows founder shares",
       "Founder shares carried by an offspring" in html)
    ok("pair report flags the move",
       "would move ZOOB" in html and "ZOOA" in html)
    txt = pl.pair_report_text(r, r.index["M"], r.index["F"])
    ok("text memo carries the same verdict",
       "PAIRING ASSESSMENT" in txt and "ZOOA" in txt
       and "RECOMMENDATION" in txt)
    ok("report answers its own review checklist",
       "Alternative mates" in html and "Analysis-pool" in html
       and "WORKING THROUGH THE REVIEW CHECKLIST" in txt
       and "(this pair)" in txt)
    # too-young sire: timing spelled out, but the move still goes
    # ahead — the age point is awareness, not a blocker
    hty = pl.pair_report(r, r.index["Y"], r.index["F"])
    ok("pair report spells out the timing constraint",
       "reaches that boundary around" in hty
       and "descriptive reference point" in hty)
    ok("timing caveat flags awareness but allows the move",
       "Low recorded inbreeding risk" in hty
       and "before transfer" in hty
       and "One option is moving F to ZOOC to establish the pair"
       in hty
       and "compare with the alternative mates" in hty
       and "see the timing note" in hty)
    ok("pair report suggests better-matched alternatives",
       "candidates inside the model" in hty
       and "age reference range" in hty)
    # inbred pairing reads as avoid
    html2 = pl.pair_report(r, r.index["C"], r.index["D"])
    ok("pair report warns on inbred offspring",
       "0.2500" in html2 and "Do not proceed" in html2)
    ok("pair report flags non-pool parents",
       "not in the analysis pool" in
       pl.pair_report(r, r.index["P"], r.index["Q"]))
    # blocked pedigree still produces a report, impact withheld
    rb = g.compute(Studbook(animals=[A("X", sire="Y"),
                                    A("Y", sire="X", sex="0")]))
    htmlb = pl.pair_report(rb, rb.index["X"], rb.index["Y"])
    ok("pair report survives blocked pedigree",
       "Pairing assessment" in htmlb and "Withheld" in htmlb)


def test_mate_report():
    """Single-animal mate-prospects report: every living bird of the
    opposite sex listed — available or not — each with reasons for
    and against, withheld managed animals still shown, and a closing
    summary naming the best match."""
    sb = Studbook(animals=[
        A("P", dead=True, death="20150101", birth="19900101"),
        A("Q", sex="0", dead=True, death="20150101", birth="19900101"),
        A("C", sire="P", dam="Q", birth="20000101"),
        A("D", sire="P", dam="Q", sex="0", birth="20100101"),
        A("M", location="ZOOA", birth="20100101"),
        A("F", sex="0", location="ZOOB", birth="20100101"),
        A("F2", sex="0", location="ZOOA", birth="20100101"),
        A("S", sex="3", location="ZOOA", birth="20100101")])
    r = g.compute(sb)
    d = pl.mate_prospects(r, r.index["M"])
    ids = [c["id"] for c in d["cands"]]
    ok("mate prospects list every living female, no males",
       sorted(ids) == ["D", "F", "F2", "S"], ids)
    ok("sterile candidate flagged unavailable",
       next(c for c in d["cands"] if c["id"] == "S")["verdict"]
       == "not currently available")
    ok("every candidate carries reasons + verdict",
       all(c["pros"] or c["cons"] for c in d["cands"])
       and all(c["verdict"] for c in d["cands"]))
    d2 = pl.mate_prospects(r, r.index["D"], exclude={"C"})
    ok("female subject lists males only",
       sorted(c["id"] for c in d2["cands"]) == ["C", "M"])
    ok("managed candidate withheld not dropped",
       next(c for c in d2["cands"] if c["id"] == "C")["withheld"])
    html = pl.mate_report(r, r.index["M"])
    ok("mate report groups candidates by verdict",
       "Recommended mates" in html and "Not currently available"
       in html)
    ok("mate report rows carry reasons both ways",
       "Reasons for" in html and "Reasons against" in html)
    ok("mate report ends in a summary",
       "Summary" in html and "Best matches" in html)
    ok("summary names a no-transfer option",
       "no transfer needed" in html)
    txt = pl.mate_report_text(r, r.index["M"])
    ok("text memo carries the same structure",
       "MATE PROSPECTS" in txt and "SUMMARY" in txt
       and "RECOMMENDED MATES" in txt)
    d3 = pl.mate_prospects(r, r.index["D"])
    sib = next(c for c in d3["cands"] if c["id"] == "C")
    ok("full-sib candidate reads avoid with reason",
       sib["k"] == 0.25 and "avoid" in sib["verdict"]
       and any("severely related" in x for x in sib["cons"]), sib)
    r2 = g.compute(Studbook(animals=[A("X", sire="Y"),
                                   A("Y", sire="X", sex="0")]))
    d4 = pl.mate_prospects(r2, r2.index["X"])
    ok("blocked pedigree: verdicts inspection-only",
       d4["blocked"] and all(c["verdict"] == "inspection only"
                             or not c["available"]
                             for c in d4["cands"]))
    ok("blocked mate report still renders, marked invalid",
       "INVALID PEDIGREE" in pl.mate_report(r2, r2.index["X"]))
    from ht_ai import briefing
    mb = briefing.mate_briefing(r, r.index["M"], sb=sb)
    ok("mate briefing is a self-contained AI pack",
       "Instructions for the AI" in mb and "COMPUTED FACTS" in mb)
    ok("mate briefing carries every candidate row",
       all(c["id"] in mb for c in d["cands"])
       and "Verdict" in mb and "Reasons for" in mb)
    ok("mate briefing states the kinship bands",
       "0.0625" in mb and "0.125" in mb)
    pb = briefing.pair_briefing(r, r.index["C"], r.index["D"], sb=sb)
    ok("pair briefing carries verdict + parents + alternatives",
       "Verdict" in pb and "Sire" in pb and "Alternative mates" in pb
       and "COMPUTED FACTS" in pb)



def test_pairs_survey():
    """Breeding-pairs listing, the all-animals survey (incl. the
    'no usable mate' watchlist) and the transfer-email draft —
    engine + web bridge."""
    animals = [
        A("S1", sex="1", location="ZOOA"),
        A("D1", sex="0", location="ZOOA"),
        A("S2", sex="1", location="ZOOB"),
        A("D2", sex="0", location="ZOOB"),
        A("O1", sire="S1", dam="D1", sex="1", birth="20100101",
          location="ZOOA"),
        A("O2", sire="S1", dam="D1", sex="0", birth="20120101",
          location="ZOOC"),
        A("DS", sex="1", dead=True, death="20200101"),
        A("DD", sex="0", dead=True, death="20190101"),
        A("HO", sire="DS", dam="DD", sex="0", birth="20180101"),
    ]
    r = g.compute(Studbook(animals=animals))
    d = pl.breeding_pairs(r)
    by = {f"{p['sire']}x{p['dam']}": p for p in d["pairs"]}
    ok("breeding pairs lists every recorded sire x dam",
       len(d["pairs"]) == 2 and "S1xD1" in by and "DSxDD" in by,
       list(by))
    ok("current vs historical split",
       d["n_current"] == 1 and not by["DSxDD"]["current"])
    ok("offspring counted + still-together flag",
       by["S1xD1"]["n_off"] == 2 and by["S1xD1"]["together"])
    ok("pair kinship resolved",
       by["S1xD1"]["k"] == 0.0 and by["S1xD1"]["band"] == "recommended")
    html = pl.breeding_pairs_report(r)
    ok("pairs report tables + summary",
       "Recorded breeding pairs" in html and "Historical" in html
       and "Summary" in html)
    html2 = pl.breeding_pairs_report(
        r, programme_pairs=[{"animal": "S1", "partner": "D1",
                             "kind": "paired", "set_on": "2025-01-01",
                             "reason": "test"}],
        conflicts=[("S1", "test conflict")])
    ok("pairs report shows stored pairings + conflicts",
       "Stored pairings" in html2 and "test conflict" in html2)
    txt = pl.breeding_pairs_text(r, programme_pairs=[])
    ok("pairs text version runs",
       "BREEDING PAIRS" in txt and "S1 (ZOOA, living)" in txt,
       txt[:80])

    sv = pl.mate_survey(r)
    ids = {x["id"]: x for x in sv["rows"]}
    ok("survey covers living sexed animals only",
       "DS" not in ids and "O1" in ids and len(sv["rows"]) == 7)
    ok("survey finds usable mates",
       ids["S1"]["usable"] >= 1 and ids["S1"]["best"] is not None)
    sh = pl.survey_report(r)
    ok("survey report has watchlist + full table",
       "Watchlist" in sh and "Survey" in sh and "Summary" in sh)
    st = pl.survey_report_text(r)
    ok("survey text version runs",
       "MATE SURVEY" in st and "WATCHLIST" in st)

    # a subject whose only living opposite-sex birds are sibs/mum
    r2 = g.compute(Studbook(animals=[
        A("P", sex="1"), A("Q", sex="0"),
        A("KID", sire="P", dam="Q", sex="1"),
        A("SIS", sire="P", dam="Q", sex="0")]))
    w = {x["id"] for x in pl.mate_survey(r2)["watchlist"]}
    ok("watchlist flags animals with no usable mate",
       w == {"KID", "SIS"}, w)

    subj, body = pl.pair_transfer_email(r, r.index["S2"],
                                      r.index["D2"])
    ok("co-located email asks to pair, not move",
       "no transfer is required" in body)
    subj2, body2 = pl.pair_transfer_email(r, r.index["S1"],
                                        r.index["D2"])
    ok("cross-institution email names the mover + route",
       "D2" in body2 and "ZOOB" in body2 and "ZOOA" in body2,
       body2.splitlines()[7] if body2 else "")

    ok("colourblind ramp differs from the standard one",
       pl.k_color_cb(0.0) != pl.k_color(0.0)
       and pl.k_color_cb(0.3) == (160, 45, 25))



def test_guides():
    """Shared walkthrough content (ht_qc.guides) — schema sanity and
    desktop tour spot-key coverage."""
    from ht_qc.guides import GUIDES
    ok("guides non-empty", len(GUIDES) >= 10, len(GUIDES))
    ids, targets, spots = set(), set(), set()
    for gid, title, steps in GUIDES:
        ids.add(gid)
        ok(f"guide {gid} has a title and steps",
           bool(title) and len(steps) >= 3)
        for s in steps:
            ok(f"guide {gid} step is (html, target[, spot])",
               len(s) in (2, 3) and isinstance(s[0], str) and s[0]
               and (s[1] is None or isinstance(s[1], str))
               and (len(s) == 2 or s[2] is None
                    or isinstance(s[2], str)))
            if s[1]:
                targets.add(s[1])
            if len(s) == 3 and s[2]:
                spots.add(s[2])
    ok("guide ids unique", len(ids) == len(GUIDES))
    # desktop spot map covers the same keys
    from ht_gen.tour import SPOT as DESKTOP_SPOT
    missing = spots - set(DESKTOP_SPOT)
    ok("every spot key present in desktop tour SPOT map",
       not missing, missing)


def test_normalize_dates_slash_fallback():
    """fix_normalize_dates must also normalise dates that only parse
    under the OTHER slash order — '15/01/1990' is unambiguous (day>12)
    but fails under mdy, leaving a.birth=None and the fix doing
    nothing while the check flags it fixable."""
    sb = Studbook(animals=[
        A("A", birth="01/15/1990"),          # parses under mdy
        Animal(id="B", birth_raw="15/01/1990", birth=None),
        Animal(id="C", birth_raw="3/4/1990", birth=None),
    ])
    changes = fixes.fix_normalize_dates(sb)
    by_id = {c[0]: c[3] for c in changes}
    ok("mdy slash date normalised", by_id.get("A") == "19900115", by_id)
    ok("dmy-only date recovered", by_id.get("B") == "19900115"
       and sb.animals[1].birth is not None, by_id)
    ok("ambiguous slash keeps mdy convention",
       by_id.get("C") == "19900304", by_id)


# ---------------------------------------------------------------------------
# Invalid input handling
# ---------------------------------------------------------------------------
def test_bad_zip_rejected():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "bad.zims")
    open(p, "wb").write(b"this is not a zip")
    import zipfile
    try:
        parsers.load_zip(p)
        ok("bad zip raises", False)
    except (zipfile.BadZipFile, ValueError, OSError):
        ok("bad zip raises", True)


def test_action_plan_parsing():
    """AI report -> action plan: the canonical ### format plus the
    three formats chat AIs actually paste back (bold sub-headings,
    bulleted lists, markdown tables) must all extract rows."""
    from ht_ai.actions import parse_report
    locs = ["AMSTERDAM", "LYON"]

    canonical = ("### born_after_parent_death — 2 records\n"
                 "- Affected records: 111, 222\n"
                 "- What to do: verify dates with LYON\n"
                 "- Confidence: HIGH\n")
    acts = parse_report(canonical, locs)
    ok("canonical ### block parses",
       len(acts) == 1 and acts[0].confidence == "HIGH"
       and acts[0].affected == ["111", "222"], acts)

    bold = ("## Action Plan\n\n"
            "**1. Duplicate GANs — 4 animals affected**\n"
            "- Affected records: 1234, 5678\n"
            "- What to do: ask AMSTERDAM to confirm the GANs\n\n"
            "**2. Born after parent death — 2 records**\n"
            "- What to do: verify dates with LYON\n")
    acts = parse_report(bold, locs)
    ok("bold pseudo-headings parse",
       len(acts) == 2 and "AMSTERDAM" in acts[0].institutions
       and "LYON" in acts[1].institutions, acts)
    ok("bold headings keep the detail tail",
       "4 animals" in acts[0].detail)

    bullets = ("## Recommendations\n\n"
               "- Contact AMSTERDAM about the 4 duplicate GAN "
               "records (HIGH priority)\n"
               "- Verify 2 birth dates recorded after parent death "
               "at LYON\n")
    acts = parse_report(bullets, locs)
    ok("bulleted recommendations parse",
       len(acts) == 2 and any("AMSTERDAM" in a.institutions
                              for a in acts), acts)
    ok("bullet confidence pulled from text",
       acts[0].confidence == "HIGH", acts[0].confidence)

    table = ("## Action plan\n\n"
             "| Issue | Records | What to do |\n"
             "|---|---|---|\n"
             "| Duplicate GAN | 4 | Confirm with AMSTERDAM |\n"
             "| Death before birth | 2 | Verify with LYON |\n")
    acts = parse_report(table, locs)
    ok("markdown table rows parse",
       len(acts) == 2 and acts[0].title == "Duplicate GAN"
       and "AMSTERDAM" in acts[0].institutions, acts)

    ok("prose-only report still yields nothing",
       parse_report("The studbook looks fine overall.", locs) == [])


# ---------------------------------------------------------------------------
# Launcher sibling-app paths (cross-platform)
# ---------------------------------------------------------------------------
def test_launcher_paths():
    try:
        from ht_launch.app import _sibling_path
    except ImportError:
        return  # Qt-less environment — launcher module not importable
    ok("win sibling is the .exe next to the launcher",
       _sibling_path("root", "StudbookQC", "win32")
       == os.path.join("root", "StudbookQC.exe"))
    ok("mac sibling is the binary inside the .app bundle",
       _sibling_path("root", "StudbookQC", "darwin")
       == os.path.join("root", "StudbookQC.app", "Contents",
                       "MacOS", "StudbookQC"))
    ok("linux sibling is a bare binary",
       _sibling_path("root", "StudbookQC", "linux")
       == os.path.join("root", "StudbookQC"))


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
