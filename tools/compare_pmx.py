"""Matched-setting comparison against PMx reference outputs.

Release gate: before any PMx-equivalence claim, the same studbook
must produce matching K / F / MK / GD / FGE and candidate
eligibility in both tools. This script is the harness — drop PMx
exports into a reference folder and point it here.

Usage:
    python tools/compare_pmx.py <studbook file> <reference dir>
        [--tol 1e-6] [--self-check-only]

Reference files (any subset; missing ones are reported, not failed):

  kinship.csv     — square matrix, header row = animal ids; or a
                    3-column pair list: id1,id2,kinship
  inbreeding.csv  — id,F
  meankinship.csv — id,MK         (PMx mean kinship over its
                                 breeding pool)
  summary.csv     — metric,value  with metric in
                    {GD, FGE, pool_size, living}
  eligible.csv    — id,eligible   eligible = 1|0|yes|no
                    (PMx breeding-candidate list)

Export them from PMx for the SAME studbook file, unchanged, with
PMx's default settings (the comparison is matched-setting: founder
assumptions, pool definition and MULT handling must agree — note
them in the run log).

--self-check-only skips the reference dir and just verifies engine
invariants (K symmetric, K_ii = (1+F_i)/2, MK consistent with the
living pool) — useful CI smoke without PMx data.
"""
import argparse
import csv
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from ht_qc.parsers import load_studbook
from ht_gen import genetics as g
from ht_gen import planning as pl

FAILURES = []


def report(name, ok, detail=""):
    print(("PASS" if ok else "FAIL"), name,
          ("— " + str(detail) if detail else ""))
    if not ok:
        FAILURES.append(name)


# ---------------------------------------------------------------------------
# Reference readers — tolerant of a header row and stray blank lines
# ---------------------------------------------------------------------------
def read_kv(path):
    """id -> float from a 2-col csv (header optional)."""
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.reader(fh):
            if len(row) < 2:
                continue
            try:
                out[row[0].strip()] = float(row[1])
            except ValueError:
                continue                    # header row
    return out


def read_summary(path):
    return {k.strip().upper(): v for k, v in
            (r[:2] for r in csv.reader(open(
                path, newline="", encoding="utf-8-sig"))
             if len(r) >= 2)}


def read_kinship(path):
    """-> {frozenset(id1,id2): k}. Accepts square matrix or pair list."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.reader(fh) if r]
    if not rows:
        return {}
    # pair-list form: exactly 3 columns, second/third are id+float
    if all(len(r) >= 3 for r in rows[1:]) and \
            len(rows[0]) == 3:
        try:
            float(rows[1][2])
            return {_pair(r[0], r[1]): float(r[2]) for r in rows[1:]}
        except ValueError:
            pass
    # square matrix: header row of ids
    ids = [c.strip() for c in rows[0][1:]]
    out = {}
    for r in rows[1:]:
        rid = r[0].strip()
        for j, cid in enumerate(ids):
            try:
                out[_pair(rid, cid)] = float(r[j + 1])
            except (ValueError, IndexError):
                continue
    return out


def _pair(a, b):
    """Order-independent pair key that keeps self-pairs (i,i)."""
    a, b = a.strip(), b.strip()
    return (a, b) if a <= b else (b, a)


def read_eligible(path):
    out = {}
    for row in csv.reader(open(path, newline="",
                               encoding="utf-8-sig")):
        if len(row) < 2:
            continue
        v = row[1].strip().lower()
        if v in ("1", "yes", "true", "y"):
            out[row[0].strip()] = True
        elif v in ("0", "no", "false", "n"):
            out[row[0].strip()] = False
    return out


# ---------------------------------------------------------------------------
# Comparisons
# ---------------------------------------------------------------------------
def cmp_kinship(res, ref, tol):
    worst, tot, n = 0.0, 0.0, 0
    missing = 0
    for pair, refk in ref.items():
        i1, i2 = tuple(pair)
        if i1 not in res.index or i2 not in res.index:
            missing += 1
            continue
        d = abs(res.kinship(i1, i2) - refk)
        tot += d; n += 1
        if d > worst:
            worst, wp = d, pair
    report("kinship matrix vs PMx",
           n > 0 and worst <= tol,
           f"{n} pairs compared, max|Δ|={worst:.6g}"
           + (f" at {sorted(wp)}" if n and worst > tol else "")
           + (f", {missing} reference ids not in studbook"
              if missing else ""))


def cmp_column(res, vec, ref, tol, label):
    worst, n, extra = 0.0, 0, 0
    for aid, rv in ref.items():
        if aid not in res.index:
            extra += 1
            continue
        d = abs(float(vec[res.index[aid]]) - rv)
        n += 1
        worst = max(worst, d)
    report(f"{label} vs PMx", n > 0 and worst <= tol,
           f"{n} ids, max|Δ|={worst:.6g}"
           + (f", {extra} reference ids not in studbook"
              if extra else ""))


def cmp_summary(res, ref, tol):
    ours = {"GD": g.gene_diversity(res),
            "FGE": g.founder_genome_equivalents(res),
            "POOL_SIZE": len(res.pool_idx)
            if res.pool_idx is not None else None,
            "LIVING": len(res.living_idx)}
    for k, v in ref.items():
        if k not in ours:
            continue
        try:
            rv = float(v)
        except ValueError:
            continue
        ov = ours[k]
        report(f"summary {k} vs PMx", ov is not None
               and abs(ov - rv) <= max(tol, abs(rv) * 1e-4),
               f"ours={ov} pmx={rv}")


def cmp_eligible(res, ref):
    males, females = pl.sexes(res)      # eligible set
    our_set = {res.animals[i].id for i in males} | \
              {res.animals[i].id for i in females}
    mism = [aid for aid, ok in ref.items()
            if (aid in our_set) != ok]
    report("candidate eligibility vs PMx", not mism,
           f"{len(ref)} ids checked"
           + (f" — disagree on: {', '.join(mism[:10])}"
              if mism else ""))


# ---------------------------------------------------------------------------
# Engine self-checks (no PMx data needed)
# ---------------------------------------------------------------------------
def self_check(res, tol):
    K, F = res.K, res.F
    n = K.shape[0]
    import numpy as np
    report("K symmetric", np.allclose(K, K.T, atol=tol))
    diag_ok = all(abs(K[i, i] - (1.0 + F[i]) / 2.0) <= tol
                  for i in range(n))
    report("K_ii = (1+F_i)/2", diag_ok)
    pool = res.pool_idx if res.pool_idx is not None \
        else res.living_idx
    if len(pool):
        mk = K[np.ix_(range(n), pool)].mean(axis=1)
        report("MK = mean kinship vs analysis pool",
               np.allclose(res.MK, mk, atol=tol))
    inb = np.clip(2.0 * np.diag(K) - 1.0, 0, None)
    report("F = 2K_ii - 1", np.allclose(F, inb, atol=tol))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("studbook")
    ap.add_argument("refdir", nargs="?")
    ap.add_argument("--tol", type=float, default=1e-6)
    ap.add_argument("--self-check-only", action="store_true")
    args = ap.parse_args()

    sb = load_studbook(args.studbook)
    res = g.compute(sb)
    print(f"{len(sb.animals)} animals · "
          f"pool={len(res.pool_idx) if res.pool_idx is not None else '?'}"
          f" · blocked={len(res.blocked)}")
    if res.blocked:
        print("NOTE: pedigree blockers —", "; ".join(res.blocked))

    self_check(res, args.tol)
    if args.self_check_only or not args.refdir:
        if not args.refdir:
            print("\nno reference dir — self-check only")
    else:
        d = args.refdir
        for fname, fn in (
                ("kinship.csv", lambda p: cmp_kinship(
                    res, read_kinship(p), args.tol)),
                ("inbreeding.csv", lambda p: cmp_column(
                    res, res.F, read_kv(p), args.tol, "inbreeding F")),
                ("meankinship.csv", lambda p: cmp_column(
                    res, res.MK, read_kv(p), args.tol, "mean kinship")),
                ("summary.csv", lambda p: cmp_summary(
                    res, read_summary(p), args.tol)),
                ("eligible.csv", lambda p: cmp_eligible(
                    res, read_eligible(p)))):
            path = os.path.join(d, fname)
            if os.path.isfile(path):
                fn(path)
            else:
                print("SKIP", fname, "(not in reference dir)")

    print(f"\n{len(FAILURES)} failures")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
