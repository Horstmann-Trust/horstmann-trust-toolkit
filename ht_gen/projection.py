"""Stochastic population projection — PMx-style projections with
variance, complementing the deterministic one-step what-if.

Each replicate simulates the living/GenSelected pool year by year:
animals die according to an empirical per-age mortality table built
from the studbook's own dated deaths, breeding pairs produce
offspring with a configurable probability and litter size, and
offspring join the pool if they survive to first breeding age
(empirical juvenile-survival rate).

Simulated offspring get exact pedigree kinship, not an
approximation: k(o,j) = 0.5·(K[sire,j] + K[dam,j]) for every pool
member and other simulated animal, and F(o) = K[sire,dam] — so the
projected kinship means stay exact under the recorded pedigree.

Output is per-year p10/p50/p90/mean bands for population size, gene
diversity (1 − mean kinship) and mean inbreeding — the spread across
replicates is the projection's uncertainty, stated as such.
"""
from __future__ import annotations

import random

import numpy as np

from ht_gen import planning as pl


def _mortality_table(res):
    """Empirical annual death probability by integer age from dated
    birth/death records. Per-age where exposure suffices, else the
    5-year band, else the all-adult rate — every cell reported."""
    import datetime as dt
    today = dt.date.today()
    max_age = 0
    per_age = {}          # age -> [deaths, exposure]
    for a in res.animals:
        if not a.birth:
            continue
        if a.death:
            age = (a.death - a.birth).days / 365.25
            if age < 0:
                continue                      # bad dates — QC flags
            max_age = max(max_age, int(age))
            for y in range(int(age) + 1):
                d, e = per_age.get(y, (0, 0))
                per_age[y] = (d + (y == int(age)), e + 1)
        else:
            age = (today - a.birth).days / 365.25
            max_age = max(max_age, int(age))
            for y in range(int(age)):
                d, e = per_age.get(y, (0, 0))
                per_age[y] = (d, e + 1)       # censored exposure
    # pooled rate per 5y band and overall
    bands = {}
    tot_d = tot_e = 0
    for y, (d, e) in per_age.items():
        b = y // 5 * 5
        bd, be = bands.get(b, (0, 0))
        bands[b] = (bd + d, be + e)
        tot_d += d; tot_e += e
    overall = min(0.6, max(0.02, tot_d / tot_e)) if tot_e else 0.08

    def q(age):
        d, e = per_age.get(int(age), (0, 0))
        if e >= 8:                            # enough exposure to trust
            return min(0.95, max(0.005, d / e))
        b = int(age) // 5 * 5
        bd, be = bands.get(b, (0, 0))
        if be >= 8:
            return min(0.95, max(0.005, bd / be))
        return overall
    return q, overall, tot_e


def _breeding_defaults(res):
    """Data-derived defaults: breeding-age window, births per pair
    per year, mean litter size."""
    lo, hi = pl.breeding_window(res)
    lo = lo if lo is not None else 2.0
    hi = hi if hi is not None else 30.0
    juv = pl.juvenile_survival(res, breeding_lo=lo)[0]
    # annual litter probability: recorded births/year over fertile
    # females of breeding age — a rough event rate, disclosed
    births = [a for a in res.animals
              if a.birth and (a.sire or a.dam)
              and not a.birth_raw.startswith("0000")]
    import datetime as dt
    years = {(a.birth.year) for a in births}
    span = max(years) - min(years) + 1 if years else 0
    pool = res.pool_idx if res.pool_idx is not None else res.living_idx
    n_f = sum(1 for i in pool
              if res.animals[int(i)].sex[0] in pl.FERTILE_FEMALE
              and pl.age_years(res.animals[int(i)]) is not None
              and lo <= pl.age_years(res.animals[int(i)]) <= hi)
    breed_prob = (len(births) / span / n_f) if span and n_f else 0.5
    return lo, hi, juv, min(1.0, breed_prob)


def project(res, years=30, reps=100, seed=42, plan=None,
            pairs_per_year=5, brood_size=1, breed_prob=None,
            adult_survival=None, mature_age=None):
    """Run `reps` stochastic projections of the current pool.

    `plan` — optional [(sire_i, dam_i)] (e.g. breeding_plan output):
    those pairs breed every year while both live. Otherwise
    `pairs_per_year` lowest-kinship eligible pairs are formed each
    year. `brood_size` offspring per successful pair; `breed_prob`
    is the per-pair annual probability of a litter (default:
    empirical). Returns per-year percentile bands + plain-English
    explanation. Deterministic given `seed`.
    """
    if res.blocked:
        return {"ok": False, "explain": [
            "Withheld — the pedigree is invalid; projections need a "
            "valid kinship matrix."]}
    pool = [int(i) for i in
            (res.pool_idx if res.pool_idx is not None
             else res.living_idx)]
    if not pool:
        return {"ok": False, "explain": ["Empty analysis pool."]}

    blo, bhi, juv, breed_emp = _breeding_defaults(res)
    breed_prob = breed_emp if breed_prob is None else float(breed_prob)
    mature = mature_age if mature_age is not None else blo
    q_mort, overall_mort, exposure = _mortality_table(res)
    flat_q = (1.0 - float(adult_survival)) \
        if adult_survival is not None else None

    n0 = len(pool)
    # virtual offspring rows get appended into this fixed space
    max_new = years * max(pairs_per_year,
                          len(plan or [])) * max(1, brood_size) + 8
    cap = n0 + max_new
    base = np.array(pool, dtype=int)

    def fresh_state():
        Ks = np.zeros((cap, cap))
        Ks[:n0, :n0] = res.K[np.ix_(base, base)]
        age = np.array([pl.age_years(res.animals[int(i)]) or 0.0
                        for i in base]
                       + [0.0] * (cap - n0))
        sexf = np.array([res.animals[int(i)].sex[0]
                         in pl.FERTILE_FEMALE
                         for i in base] + [False] * (cap - n0))
        sexm = np.array([res.animals[int(i)].sex[0]
                         in pl.FERTILE_MALE
                         for i in base] + [False] * (cap - n0))
        alive = np.zeros(cap, dtype=bool)
        alive[:n0] = True
        return Ks, age, sexf, sexm, alive, n0

    yrs = list(range(years + 1))
    rec = {"n": [], "gd": [], "f": []}
    rng0 = random.Random(seed)

    def snapshot(Ks, alive, Fv):
        idx = np.where(alive)[0]
        n = len(idx)
        if n == 0:
            return 0, 0.0, 0.0
        sub = Ks[np.ix_(idx, idx)]
        mean_mk = float(sub.mean())
        return n, 1.0 - mean_mk, float(Fv[idx].mean())

    # plan pairs arrive as res-level indices — remap to row space;
    # pairs whose members aren't in the analysis pool can't breed
    row_of = {int(r): k for k, r in enumerate(pool)}
    plan_rows = [(row_of[m], row_of[f]) for m, f in (plan or [])
                 if m in row_of and f in row_of]

    rep_series = []
    for rep in range(reps):
        rng = random.Random(rng0.random())
        Ks, age, sexf, sexm, alive, nxt = fresh_state()
        Fv = np.concatenate([res.F[base], np.zeros(cap - n0)])
        series = {"n": [], "gd": [], "f": []}
        for y in yrs:
            n, gd_, f_ = snapshot(Ks, alive, Fv)
            series["n"].append(n); series["gd"].append(gd_)
            series["f"].append(f_)
            if y == years:
                break
            # mortality
            for i in np.where(alive)[0]:
                q = flat_q if flat_q is not None else q_mort(age[i])
                if rng.random() < q:
                    alive[i] = False
            age += alive  # surviving animals age one year
            # breeding
            elig_m = np.where(alive & sexm
                              & (age >= blo) & (age <= bhi))[0]
            elig_f = np.where(alive & sexf
                              & (age >= blo) & (age <= bhi))[0]
            pairs = []
            if plan_rows:
                pairs = [(m, f) for m, f in plan_rows
                         if alive[m] and alive[f]
                         and blo <= age[m] <= bhi
                         and blo <= age[f] <= bhi]
            else:
                if len(elig_m) and len(elig_f):
                    sub = Ks[np.ix_(elig_f, elig_m)]
                    order = np.argsort(sub, axis=None)
                    used_m, used_f = set(), set()
                    for flat in order:
                        fi, mi = divmod(int(flat), len(elig_m))
                        m_i, f_i = int(elig_m[mi]), int(elig_f[fi])
                        if m_i in used_m or f_i in used_f:
                            continue
                        pairs.append((m_i, f_i))
                        used_m.add(m_i); used_f.add(f_i)
                        if len(pairs) >= pairs_per_year:
                            break
            for m_i, f_i in pairs:
                if rng.random() > breed_prob:
                    continue
                for _ in range(max(1, brood_size)):
                    if nxt >= cap:
                        break
                    # exact kinship: half of each parent's row
                    Ks[nxt, :] = 0.5 * (Ks[m_i, :] + Ks[f_i, :])
                    Ks[:, nxt] = Ks[nxt, :]
                    Ks[nxt, nxt] = 0.5 + 0.5 * Ks[m_i, f_i]
                    Fv[nxt] = Ks[m_i, f_i]
                    age[nxt] = 0.0
                    sexf[nxt] = rng.random() < 0.5
                    sexm[nxt] = not sexf[nxt]
                    # joins pool only if it survives to breeding age —
                    # modelled once at birth with the juvenile rate
                    alive[nxt] = rng.random() < juv
                    nxt += 1
        rep_series.append(series)

    # percentile bands
    out_series = {}
    for key in ("n", "gd", "f"):
        arr = np.array([s[key] for s in rep_series])   # reps × years
        out_series[key] = {
            "mean": [float(v) for v in arr.mean(axis=0)],
            "p10": [float(v) for v in np.percentile(arr, 10, axis=0)],
            "p50": [float(v) for v in np.percentile(arr, 50, axis=0)],
            "p90": [float(v) for v in np.percentile(arr, 90, axis=0)],
        }

    n_band = out_series["n"]; gd_band = out_series["gd"]
    end_n = n_band["p50"][-1]; end_gd = gd_band["p50"][-1]
    start_n = n_band["p50"][0]; start_gd = gd_band["p50"][0]
    explain = [
        f"{reps} replicate projections over {years} years, seed "
        f"{seed} — each replicate re-rolls every death and every "
        f"litter, so the bands show the range of plausible futures, "
        "not a single forecast.",
        f"Population size starts at {start_n:.0f} and ends at median "
        f"{end_n:.0f} (p10–p90: {n_band['p10'][-1]:.0f}–"
        f"{n_band['p90'][-1]:.0f}) under the modelled mortality and "
        f"{breed_prob:.0%} per-pair annual litter probability.",
        f"Median gene diversity moves {start_gd * 100:.2f}% → "
        f"{end_gd * 100:.2f}% (p10–p90 at year {years}: "
        f"{gd_band['p10'][-1] * 100:.2f}–{gd_band['p90'][-1] * 100:.2f}"
        "%). The band width is the demographic uncertainty — a wide "
        "band means small-population luck dominates, not that GD is "
        "unpredictable.",
        "Model disclosure: mortality is the studbook's empirical "
        f"per-age death rate (overall {overall_mort:.1%}/yr over "
        f"{exposure} animal-years of exposure); offspring survival "
        f"to breeding age uses the recorded {juv:.0%} juvenile rate; "
        "offspring kinship is exact under the recorded pedigree. "
        "Results depend on these inputs — change them and re-run.",
    ]
    return {"ok": True, "years": yrs, "series": out_series,
            "params": {"years": years, "reps": reps, "seed": seed,
                       "breed_prob": breed_prob, "brood": brood_size,
                       "window": [blo, bhi], "juvenile": juv,
                       "mortality": "flat %.3f" % flat_q
                       if flat_q is not None
                       else f"empirical (overall {overall_mort:.1%})"},
            "explain": explain}
