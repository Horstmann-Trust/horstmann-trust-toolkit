"""Breeding-planning layer: mate matrix, recommendations, what-if.
scenarios, demographics and gene-drop simulation.

All quantities derive from the pedigree kinship matrix K and the
per-animal founder-contribution vectors (Fmat) computed by
genetics.compute().
"""
from __future__ import annotations

import numpy as np

from ht_gen import genetics as g
from ht_qc.models import (MALE_CODES, FEMALE_CODES, classify_parent,
                           is_ltf)

# kinship thresholds used for pair ratings (PMx MateRx conventions)
K_OK = 0.0625       # offspring F below ~first-cousin level
K_MARGINAL = 0.125  # half-sib level — breed only with justification

# Only fertile sex codes may produce recommendations — sterile (2,3)
# and contracepted (6,7) animals are excluded from actionable lists.
FERTILE_MALE = {1}
FERTILE_FEMALE = {0}

# Eligibility-cell text for an animal with nothing adverse on record.
# 'Fertile' in the studbook is a classification, not demonstrated
# reproductive success — say so rather than implying proven fertility.
ELIG_OK_TXT = ("no sterility or contraception recorded; "
               "fertility unconfirmed")

# Print rules shared by every report — tidy tables, no headings
# orphaned at a page bottom.
_RPT_STYLE = ("<style>@media print{"
              "body{max-width:none!important;margin:0.5cm}"
              "table{border-collapse:collapse;page-break-inside:auto}"
              "tr{page-break-inside:avoid}"
              "h2,h3{page-break-after:avoid}"
              "}</style>")


def _fmt_chg(dd, dfmt):
    """Format a metric change for the appendix tables. Never emit a
    misleading '+0.0000'/'-0.0000': exact zeros print unsigned, and a
    nonzero value that rounds to zero is shown at extra precision
    (or flagged when even that fails)."""
    pp = " pp" if " pp" in dfmt else ""
    if dd == 0:
        return dfmt.format(0.0)
    s = dfmt.format(abs(dd))
    if float(s.replace(" pp", "")) != 0.0:
        return ("+" if dd >= 0 else "-") + s
    for dec in (6, 9):
        s = f"{abs(dd):.{dec}f}"
        if float(s) != 0.0:
            return ("+" if dd >= 0 else "-") + s + pp
    return "change below displayed precision"


def _pool(res) -> list:
    """Analysis population indices (pool_idx falls back to living)."""
    idx = res.pool_idx if getattr(res, "pool_idx", None) is not None \
        else res.living_idx
    return [int(i) for i in idx] if idx is not None else []


def _loc_disp(a):
    """Readable location: '428842889 (WALSRODE)' → 'WALSRODE';
    plain names pass through unchanged."""
    import re
    m = re.search(r"\(([^)]+)\)", a.location or "")
    return m.group(1).strip() if m else (a.location or "")


def _sex_group(a):
    """'M' / 'F' / None from the recorded sex code."""
    code = a.sex[0]
    return ("M" if code in MALE_CODES else
            "F" if code in FEMALE_CODES else None)


def _breeding_age_lists(res):
    """(all parent ages, {'M': [...], 'F': [...]}) — memoized on res."""
    memo = getattr(res, "_bages", None)
    if memo is not None:
        return memo
    ages, per_sex = [], {"M": [], "F": []}
    for a in res.animals:
        if not a.birth:
            continue
        for pid in (a.sire, a.dam):
            p = res.index.get(pid)
            if p is not None and res.animals[p].birth:
                yrs = (a.birth - res.animals[p].birth).days / 365.25
                ages.append(yrs)
                grp = _sex_group(res.animals[p])
                if grp:
                    per_sex[grp].append(yrs)
    res._bages = (ages, per_sex)
    return ages, per_sex


def window_group(res, sex=None):
    """The sex whose recorded ages actually drive the window —
    'M'/'F' when ≥10 events exist for it, else None (pooled)."""
    if sex in ("M", "F"):
        _, per_sex = _breeding_age_lists(res)
        if len(per_sex[sex]) >= 10:
            return sex
    return None


def breeding_window(res, sex=None):
    """Empirical fertile-age range (min, max years) — the central 95%
    of ages at which recorded parents actually produced offspring in
    this studbook (2.5th/97.5th percentile, so a single bad date
    can't distort the edges — it is NOT the youngest/oldest recorded
    event). `sex` ('M'/'F') restricts to that sex's recorded breeding
    ages when ≥10 events exist; otherwise the pooled range is used.
    Returns (None, None) if undatable."""
    ages, per_sex = _breeding_age_lists(res)
    if not ages:
        return None, None
    g = window_group(res, sex)
    ages = sorted(per_sex[g] if g else ages)
    lo = ages[max(0, int(len(ages) * 0.025))]
    hi = ages[min(len(ages) - 1, int(len(ages) * 0.975))]
    return lo, hi


def age_years(a, today=None):
    import datetime as dt
    today = today or dt.date.today()
    return (today - a.birth).days / 365.25 if a.birth else None


def fertile(res, i, today=None):
    """Is animal i inside the recorded breeding-age range for its
    sex right now?"""
    lo, hi = breeding_window(res, _sex_group(res.animals[i]))
    age = age_years(res.animals[i], today)
    if lo is None or age is None:
        return True                     # can't tell — assume fertile
    return lo <= age <= hi


def breeding_eligible(res, i) -> bool:
    """May this animal be recommended for breeding right now?
    Pool member (living + GenSelected, not LTF) with a fertile sex
    code — sterile (2,3) and contracepted (6,7) animals stay in the
    genetics pool but are never eligible breeders."""
    return int(i) in _pool_set(res) and \
        res.animals[int(i)].sex[0] in FERTILE_MALE | FERTILE_FEMALE


def _pool_set(res) -> set:
    return set(_pool(res))


def sexes(res, fertile_only=False, location=None, today=None,
          include_ineligible=False, exclude=None):
    """(males, females) sorted by id, drawn from the analysis
    population (living + GenSelected, lost-to-follow-up excluded).

    By default this is the *breeding-eligible* set — fertile sex codes
    only (1 male / 0 female); sterile (2,3), contracepted (6,7) and
    unknown-sex animals never appear.  ``include_ineligible=True``
    widens the axes to every sexed pool member for an informational
    relationship view — those animals must never be labelled
    recommendations. ``exclude`` (a set of studbook IDs) withholds
    coordinator-managed animals from both lists."""
    liv = _pool(res)
    if exclude:
        liv = [i for i in liv if res.animals[i].id not in exclude]
    if location:
        liv = [i for i in liv if res.animals[i].location == location]
    if fertile_only:
        liv = [i for i in liv if fertile(res, i, today)]
    mc = MALE_CODES if include_ineligible else FERTILE_MALE
    fc = FEMALE_CODES if include_ineligible else FERTILE_FEMALE
    males = sorted((i for i in liv
                    if res.animals[i].sex[0] in mc),
                   key=lambda i: res.animals[i].id)
    females = sorted((i for i in liv
                      if res.animals[i].sex[0] in fc),
                     key=lambda i: res.animals[i].id)
    return males, females


def mate_matrix(res, fertile_only=False, location=None,
                include_ineligible=False, exclude=None):
    """(males, females, K, elig_m, elig_f) — pair-kinship grid.

    Axes default to the breeding-eligible set; with
    ``include_ineligible=True`` sterile/contracepted animals are added
    and reported in the elig_* lists so displays can mark them as
    informational, not recommendations. ``exclude`` withholds
    coordinator-managed animal IDs from both axes. When the pedigree
    failed identity/acyclicity checks (res.blocked) every elig flag is
    False — the grid becomes inspection-only and no cell may read as a
    breeding recommendation."""
    males, females = sexes(res, fertile_only=fertile_only,
                           location=location,
                           include_ineligible=include_ineligible,
                           exclude=exclude)
    elig_m = [res.animals[i].sex[0] in FERTILE_MALE for i in males]
    elig_f = [res.animals[i].sex[0] in FERTILE_FEMALE for i in females]
    if res.blocked:
        elig_m = [False] * len(males)
        elig_f = [False] * len(females)
    K = (res.K[np.ix_(females, males)] if males and females
         else np.zeros((len(females), len(males))))
    return males, females, K, elig_m, elig_f


def pair_reading(k: float) -> str:
    if k < K_OK:
        return "recommended"
    if k < K_MARGINAL:
        return "acceptable — moderate relatedness"
    if k < 0.25:
        return "avoid — offspring inbred (half-sib level)"
    return "avoid — offspring severely inbred"


def shared_offspring(res, m: int, f: int) -> int:
    """How many recorded offspring this sire/dam pair already has —
    a 'proven pair' marker."""
    sm, dm = res.animals[m].id, res.animals[f].id
    return sum(1 for a in res.animals
               if a.sire == sm and a.dam == dm)


def pair_explanation(res, m: int, f: int) -> str:
    """Multi-part plain-English explanation of a pairing suggestion:
    relatedness, lineage rarity, prior breeding success, fertility,
    logistics."""
    sm, dm = res.animals[m], res.animals[f]
    k = float(res.K[m, f])
    mean_mk = g.pool_mean_kinship(res)
    parts = ["INVALID PEDIGREE — inspection only, not a breeding "
             "recommendation"] if res.blocked else [pair_reading(k)]

    out = []
    for a, i in ((sm, m), (dm, f)):
        lo, hi = breeding_window(res, _sex_group(a))
        age = age_years(a)
        if lo is not None and age is not None:
            if age < lo:
                out.append(f"{a.id} below range "
                           f"({age:.0f}y < {lo:.0f}y)")
            elif age > hi:
                out.append(f"{a.id} above range "
                           f"({age:.0f}y > {hi:.0f}y)")
    parts += out

    if k > 0:
        rel = {0.25: "full-sib/parent-offspring level",
               0.125: "half-sib level",
               0.0625: "first-cousin level"}.get(
            max((t for t in (0.25, 0.125, 0.0625) if k >= t),
                default=None))
        if rel:
            parts.append(f"parents related at ~{rel}")

    n_off = shared_offspring(res, m, f)
    if n_off:
        parts.append(f"proven pair — {n_off} offspring on record")
        if k < K_MARGINAL:
            parts.append("genetically worth repeating")

    low = [a.id for a, i in ((sm, m), (dm, f))
           if res.MK[i] < 0.9 * mean_mk]
    if low:
        parts.append("under-represented lineage: "
                     + " and ".join(low))
    over = [a.id for a, i in ((sm, m), (dm, f))
            if res.MK[i] > 1.1 * mean_mk]
    if over:
        parts.append("over-represented: " + " and ".join(over))

    inbred = [a.id for a, i in ((sm, m), (dm, f))
              if res.F[i] >= 0.125]
    if inbred:
        parts.append("inbred parent(s): " + " and ".join(inbred))

    if sm.location and dm.location:
        parts.append("same institution — no transfer"
                     if sm.location == dm.location
                     else f"transfer needed — move {dm.id}: "
                          f"{dm.location} → {sm.location}")
    return " · ".join(parts)


def _eligibility_notes(res, i) -> list:
    """Why animal i can't be a breeding recommendation right now —
    empty list means eligible. Checks pool membership, fertile sex
    code and the empirical breeding window."""
    a = res.animals[int(i)]
    notes = []
    if int(i) not in _pool_set(res):
        notes.append(f"{a.id} is not in the analysis pool (dead, "
                     "unselected or lost to follow-up)")
    code = a.sex[0]
    if code in (2, 3):
        notes.append(f"{a.id} is recorded sterile")
    elif code in (6, 7):
        notes.append(f"{a.id} is recorded contracepted")
    elif code not in FERTILE_MALE | FERTILE_FEMALE:
        notes.append(f"{a.id} is not recorded as a fertile "
                     "male/female")
    grp = _sex_group(a)
    lo, hi = breeding_window(res, grp)
    age = age_years(a)
    if lo is not None and age is not None:
        # say 'recorded female/male breeding ages' only when the
        # sex-specific window actually applied (>=10 events)
        sex_txt = {"M": "male ", "F": "female "}.get(
            window_group(res, grp), "")
        if age < lo:
            notes.append(f"{a.id} is below the model's central-95% "
                         f"reference range of recorded {sex_txt}"
                         f"breeding ages — {age:.1f}y (range "
                         f"~{lo:.0f}–{hi:.0f}y)")
        elif age > hi:
            notes.append(f"{a.id} is above the model's central-95% "
                         f"reference range of recorded {sex_txt}"
                         f"breeding ages — {age:.1f}y (range "
                         f"~{lo:.0f}–{hi:.0f}y)")
    return notes


def _best_alternatives(res, i, n=3, exclude=None):
    """The best-kinship opposite-sex mates for animal i that are
    eligible AND inside their own recorded breeding-age window —
    the 'is there a better option today' list for the timing
    section. Ranked by pair kinship; equal-kinship ties order by
    studbook ID so the shortlist is reproducible. ``exclude``
    withholds coordinator-managed animal IDs."""
    if res.blocked:
        return []
    a = res.animals[i]
    want = (FERTILE_MALE if a.sex[0] in FEMALE_CODES else
            FERTILE_FEMALE if a.sex[0] in MALE_CODES else set())
    out = []
    for j in _pool(res):
        if j == i or res.animals[j].sex[0] not in want:
            continue
        if exclude and res.animals[j].id in exclude:
            continue
        aj = res.animals[j]
        age = age_years(aj)
        lo_j, hi_j = breeding_window(res, _sex_group(aj))
        if lo_j is not None and age is not None \
                and not lo_j <= age <= hi_j:
            continue
        out.append((float(res.K[i, j]), int(j)))
    out.sort(key=lambda t: (t[0], res.animals[t[1]].id))
    return out[:n]


def _pair_report_data(res, m: int, f: int, exclude=None,
                      status_notes=None) -> dict:
    """Shared facts behind pair_report / pair_report_text — prose
    sentences plus the figures backing them, so the HTML view and
    the plain-text memo always tell the same story. ``exclude``
    withholds coordinator-managed animal IDs from the alternative-
    mate lists; ``status_notes`` (animal id -> status text) is
    disclosed beside the animals and in the checklist caption."""
    sm, dm = res.animals[m], res.animals[f]
    k = float(res.K[m, f])
    off_mk = 0.5 * (float(res.MK[m]) + float(res.MK[f]))
    mean_mk = g.pool_mean_kinship(res)
    pool = set(_pool(res))
    cur = pool_stats(res, res.pool_idx if res.pool_idx is not None
                     else res.living_idx)
    ltf_ids = [a.id for a in res.animals
               if a.selected and not a.dead and not a.death
               and is_ltf(a)]
    pool_note = ("living, selected animals"
                 + (f"; {len(ltf_ids)} lost-to-follow-up excluded "
                    f"({', '.join(ltf_ids[:15])}"
                    f"{'…' if len(ltf_ids) > 15 else ''})"
                    if ltf_ids else ""))

    def mk_band(i):
        if not mean_mk:
            return ""
        mk = float(res.MK[i])
        if mk < 0.9 * mean_mk:
            return ("low — potentially valuable for genetic "
                    "representation if breeding is feasible "
                    "(under the stated founder assumptions)")
        if mk > 1.1 * mean_mk:
            return "an over-represented lineage"
        return "a lineage of about average representation"

    def parent_stats(i):
        a = res.animals[i]
        code, sclass, sdesc = a.sex
        age = age_years(a)
        elig = _eligibility_notes(res, i)
        aid = a.id
        n_off = sum(1 for x in res.animals
                    if x.sire == aid or x.dam == aid)
        return {
            "Studbook ID": a.id,
            "GAN": a.gan or "—",
            "Local ID": ("—" if not a.local_id
                         or a.local_id.lower().startswith("undeterm")
                         else a.local_id),
            "House name": a.house_name or "—",
            "Sex / status": (
                f"{sclass} — {f'fertility on record ({n_off} offspring)' if n_off else ELIG_OK_TXT}"
                if code in FERTILE_MALE | FERTILE_FEMALE
                else (f"{sclass}, recorded {sdesc.lower()}"
                      if code is not None
                      else f"unrecorded ({a.sex_raw or 'blank'})")),
            "Born (age)": (f"{a.birth_raw} (~{age:.1f} yrs)"
                           if age is not None
                           else (a.birth_raw or "—")),
            "Location": a.location or "—",
            "Sire × dam": f"{a.sire or '—'} × {a.dam or '—'}",
            "Inbreeding F": f"{float(res.F[i]):.4f}",
            "Mean kinship": f"{float(res.MK[i]):.4f}",
            "Lineage representation": mk_band(i) or "—",
            "Offspring on record": str(n_off),
            "In analysis pool": "yes" if i in pool else "no",
            "Breeding eligibility": (ELIG_OK_TXT
                                     if not elig
                                     else " · ".join(elig)),
        }

    def parent_prose(i):
        a = res.animals[i]
        code, sclass, sdesc = a.sex
        age = age_years(a)
        names = a.id
        if a.house_name:
            names += f" (‘{a.house_name}’)"
        if a.gan:
            names += f" (GAN {a.gan})"
        if age is not None:
            n = int(round(age))
            art = "an" if n in (8, 11, 18) or 80 <= n <= 89 else "a"
            s = f"{names} is {art} ~{age:.1f}-year-old "
        else:
            s = names + " is a "
        s += sclass.lower()
        if code is not None and "fertile" not in sdesc.lower():
            s += f" recorded {sdesc.lower()}"
        if a.location:
            s += f" held at {_loc_disp(a)}"
        if (classify_parent(a.sire) == "wild"
                or classify_parent(a.dam) == "wild"):
            s += ", recorded as wild-caught"
        elif (classify_parent(a.sire) == "id"
              or classify_parent(a.dam) == "id"):
            s += (f", recorded parents {a.sire or 'unknown'} × "
                  f"{a.dam or 'unknown'}")
        s += "."
        f_i = float(res.F[i])
        if f_i < 0.0625:
            s += (f" No recorded inbreeding (F = {f_i:.3f} on the "
                  "recorded pedigree)")
        else:
            s += f" Recorded inbreeding F = {f_i:.3f}"
        if mean_mk:
            s += (f"; mean kinship {float(res.MK[i]):.4f} against a "
                  f"pool mean of {mean_mk:.4f}: "
                  f"{mk_band(i) or 'a typical lineage'}.")
        else:
            s += "."
        n_off = sum(1 for x in res.animals
                    if x.sire == a.id or x.dam == a.id)
        s += (f" {n_off} offspring on record."
              if n_off else " No recorded offspring yet.")
        elig = _eligibility_notes(res, i)
        if elig:
            s += " Caveats: " + "; ".join(elig) + "."
        else:
            win = breeding_window(res, _sex_group(a))
            s += (" No sterility or contraception recorded"
                  + (", inside the age reference range"
                     if win[0] is not None else "")
                  + (f"; fertility on record ({n_off} offspring)."
                     if n_off else "; fertility unconfirmed."))
        return s

    sstat, dstat = parent_stats(m), parent_stats(f)
    role_notes = []
    if sm.sex[0] in FEMALE_CODES:
        role_notes.append(f"{sm.id} is recorded female — check the "
                          "sire/dam assignment")
    if dm.sex[0] in MALE_CODES:
        role_notes.append(f"{dm.id} is recorded male — check the "
                          "sire/dam assignment")
    inelig = _eligibility_notes(res, m) + _eligibility_notes(res, f)

    # ---- breeding timing ----------------------------------------------
    import datetime as dt
    lo_w, hi_w = breeding_window(res)
    timing_par, ready_alt, reach_txt = "", "", ""
    early, late = [], []
    ready_i, rloc, ready_alts = None, None, []
    early_id = early_other_id = None
    early_other_past = False
    timing_only = bool(inelig) and all(
        "below the model's" in n or "above the model's" in n
        for n in inelig)
    if lo_w is not None:
        ages = {i: age_years(res.animals[i]) for i in (m, f)}
        wins = {i: breeding_window(res, _sex_group(res.animals[i]))
                for i in (m, f)}
        early = [(i, ages[i], wins[i]) for i in (m, f)
                 if ages[i] is not None and wins[i][0] is not None
                 and ages[i] < wins[i][0]]
        late = [(i, ages[i], wins[i]) for i in (m, f)
                if ages[i] is not None and wins[i][1] is not None
                and ages[i] > wins[i][1]]
        bits = []
        for i, age, (lo_i, hi_i) in early:
            a = res.animals[i]
            other = dm if i == m else sm
            reach = a.birth + dt.timedelta(days=lo_i * 365.25)
            reach_txt = reach.strftime("%b %Y")
            grp = _sex_group(a)
            # only label the range by sex when the sex-specific
            # window actually applied (else it's the pooled range)
            sex_lbl = {"M": "male ", "F": "female "}.get(
                window_group(res, grp), "")
            s = (f"{a.id} is {age:.1f}y — about {lo_i - age:.1f}y "
                 f"below the lower boundary of the model's central "
                 f"95% reference range of recorded {sex_lbl}"
                 f"breeding ages "
                 f"(~{lo_i:.0f}–{hi_i:.0f}y). {a.id} reaches that "
                 f"boundary around {reach_txt} — a descriptive "
                 f"reference point from the model's range, not an "
                 f"estimate of sexual maturity or first breeding")
            if other.birth:
                o_age = (reach - other.birth).days / 365.25
                o_hi = wins[f if i == m else m][1]
                if o_age > o_hi:
                    early_other_past = True
                    early_other_id = other.id
                early_id = a.id
                s += (f", when {other.id} would be ~{o_age:.0f}y"
                      + (" — still inside its own range"
                         if o_age <= o_hi
                         else f" — itself above the range "
                              f"(~{o_hi:.0f}y)"))
            bits.append(s + ".")
        for i, age, (lo_i, hi_i) in late:
            sex_lbl = {"M": "male ", "F": "female "}.get(
                window_group(res, _sex_group(res.animals[i])), "")
            bits.append(
                f"{res.animals[i].id} is {age:.1f}y — above the "
                f"upper boundary of the model's central 95% "
                f"reference range of recorded {sex_lbl}breeding "
                f"ages (~{hi_i:.0f}y). Breeding this late is "
                "uncommon among this studbook's recorded events; "
                "the animal's current reproductive capacity is "
                "unknown and requires individual assessment.")
        if len(early) == 1 and not late:
            ready_i = f if early[0][0] == m else m
            r_age = ages[ready_i]
            r_lo, r_hi = wins[ready_i]
            if r_age is not None and r_lo <= r_age <= r_hi:
                alts = _best_alternatives(res, ready_i,
                                          exclude=exclude)
                if alts:
                    ready_alts = alts
                    rloc = res.animals[ready_i].location
                    ready_alt = (
                        "If earlier breeding is a priority for "
                        f"{res.animals[ready_i].id}, the "
                        "lowest-kinship candidates inside the "
                        "model's age reference range are "
                        + ", ".join(
                            f"{res.animals[j].id} (kinship {kk:.4f}"
                            + (f", already at {_loc_disp(res.animals[j])}"
                               if res.animals[j].location
                                  and res.animals[j].location == rloc
                               else (f", {_loc_disp(res.animals[j])}"
                                     if res.animals[j].location
                                     else "")) + ")"
                            for kk, j in alts)
                        + " — ranked on recorded kinship only, not "
                          "age or compatibility; see the mate matrix "
                          "for the full ranking.")
        # an age gap only matters for timing when one parent is
        # early — when both are old, a closer-aged mate is still old
        if (len(late) < 2
                and ages[m] is not None and ages[f] is not None
                and abs(ages[m] - ages[f])
                >= max(5.0, (hi_w - lo_w) / 4)):
            bits.append(
                f"The parents' ages differ by "
                f"{abs(ages[m] - ages[f]):.0f}y — if breeding "
                "timing is a concern, compare candidate mates on "
                "reproductive history and condition rather than "
                "age similarity alone.")
        if not bits and ages[m] is not None and ages[f] is not None:
            bits.append(
                f"Both parents are inside the model's central-95% "
                f"reference range of recorded breeding ages — "
                f"{res.animals[m].id} is {ages[m]:.1f}y and "
                f"{res.animals[f].id} is {ages[f]:.1f}y.")
        timing_par = " ".join(bits) + (" " + ready_alt
                                       if ready_alt else "")
    else:
        timing_par = ("This studbook has too little reproductive "
                      "history to estimate a breeding-age range — "
                      "timing cannot be assessed from the data.")

    # ---- verdict -------------------------------------------------------
    # population impact of one offspring — computed ahead of the
    # verdict so its scale can be quoted in the reasoning text
    sc = None
    if not res.blocked:
        try:
            sc = scenario_stats(res, add_pairs=[(m, f)], survival=1.0)
        except ValueError:
            sc = None
    dgd = 100 * (sc["gd"] - cur["gd"]) if sc else None
    dilute_txt = (f" (~{dgd:+.4f} percentage points of gene "
                  f"diversity)"
                  if dgd is not None and dgd < -1e-9 else "")
    rel = ("below first-cousin level — no shared ancestry "
           "identified in the recorded pedigree"
           if k < 0.0625 else
           "~first-cousin level" if k < 0.125 else
           "~half-sib level" if k < 0.25 else
           "~full-sib / parent-offspring level")
    n_shared = shared_offspring(res, m, f)
    if res.blocked:
        rating = ("INVALID PEDIGREE — inspection only, not a "
                  "breeding recommendation")
        verdict = "Do not proceed"
        vreason = ("the pedigree failed identity/acyclicity checks — "
                   "resolve these before planning movements on these "
                   "figures")
    elif k >= 0.25:
        rating = pair_reading(k)
        verdict = "Do not proceed"
        vreason = "an offspring would be severely inbred"
    elif k >= K_MARGINAL:
        rating = pair_reading(k)
        verdict = "Avoid while less-related options exist"
        vreason = "an offspring would be inbred"
    elif inelig:
        rating = pair_reading(k)
        gen_head = ("Low recorded inbreeding risk"
                    if k < K_OK else "Moderate recorded relatedness")
        dilute = bool(mean_mk and off_mk >= mean_mk)
        if timing_only and not late:
            young = [n for n in inelig
                     if "below the model's" in n]
            verdict = (gen_head + " — "
                       + ("review overall pairing value"
                          if dilute else "review")
                       + " before transfer")
            vreason = ("the pairing is not ruled out — flagging the "
                       "age point for awareness: "
                       + (young[0] if young else inelig[0])
                       + "; a move can still establish the pair "
                         "for future breeding"
                       + (f", though {early_other_id} would itself "
                          "be above the range by then"
                          if early_other_past else "")
                       + (f", and the offspring's expected kinship "
                          f"to the pool is above average — it "
                          f"slightly dilutes diversity{dilute_txt}"
                          if mean_mk and off_mk >= mean_mk else ""))
        elif timing_only:
            verdict = (("Potential genetic benefit"
                        if mean_mk and off_mk < mean_mk
                        else gen_head
                        + (" — review overall pairing value"
                           if dilute else ""))
                       + " — assess reproductive feasibility "
                         "before considering a transfer")
            vreason = (("the model predicts a small genetic benefit "
                        "under the stated pedigree assumptions, "
                        "but "
                        if mean_mk and off_mk < mean_mk
                        else ("recorded inbreeding risk is low"
                              if k < K_OK
                              else "recorded relatedness is "
                                   "moderate")
                        + (f", though the offspring's expected "
                           f"kinship to the pool is above average — "
                           f"it slightly dilutes diversity"
                           f"{dilute_txt} — and "
                           if dilute else ", but "))
                       + "; ".join(inelig)
                       + " — breeding at these ages is uncommon in "
                         "this studbook; current reproductive "
                         "capacity is unknown and needs individual "
                         "assessment")
        else:
            verdict = gen_head + " — hold pending eligibility"
            vreason = "; ".join(inelig)
    elif k < K_OK:
        rating = pair_reading(k)
        verdict = "Proceed"
        vreason = ("low recorded inbreeding risk"
                   + (", and the offspring adds under-represented "
                      "ancestry" if mean_mk and off_mk < mean_mk
                      else (f", though the offspring's expected "
                            f"kinship to the pool is above average — "
                            f"it slightly dilutes diversity"
                            f"{dilute_txt}"
                            if mean_mk else "")))
    else:
        rating = pair_reading(k)
        verdict = "Acceptable with justification"
        vreason = ("moderate relatedness — within tolerance, but "
                   "check whether a less-related pairing exists first")

    # ---- logistics ----------------------------------------------------
    if sm.location and dm.location:
        if sm.location == dm.location:
            action_ok = f"Pair in situ at {_loc_disp(sm)}"
            logistics_txt = ("Both animals are already held at "
                             f"{_loc_disp(sm)} — no transfer is "
                             "required.")
        else:
            action_ok = (f"Transfer {dm.id} to {_loc_disp(sm)} "
                         "and pair")
            logistics_txt = (
                "The animals are held at different institutions — "
                f"to action the pairing, {dm.id} would move "
                f"{_loc_disp(dm)} → {_loc_disp(sm)} (the dam moves "
                "to the sire, matching the RecFile convention — a "
                "convention, not a management requirement; choose "
                "whichever direction suits the two institutions).")
    else:
        action_ok = "Confirm locations, then pair"
        logistics_txt = ("Institutional holdings are not fully "
                         "recorded for both animals — confirm "
                         "locations before planning any move.")
    # the stated action must follow the verdict — a timing caveat
    # alone doesn't hold up a move; genuinely ineligible animals do
    if res.blocked:
        action = "Resolve the pedigree problems first"
    elif k >= K_MARGINAL:
        action = ("Do not move either animal for this pairing — "
                  "check the mate matrix for better-matched options")
    elif inelig and timing_only and not late:
        if sm.location and dm.location \
                and sm.location != dm.location:
            # an option, not the preferred next action — in-range
            # candidates already at the ready parent's institution
            # could avoid a transfer entirely
            local = ([res.animals[j].id for _kk, j in ready_alts
                      if res.animals[j].location == rloc]
                     if rloc is not None else [])
            action = (f"One option is moving {dm.id} to "
                      f"{_loc_disp(sm)} to establish the pair for "
                      "future breeding")
            if local:
                action += ("; candidates already at "
                           + _loc_disp(res.animals[ready_i])
                           + f" ({', '.join(local[:3])}) could "
                           "avoid a transfer entirely")
            action += (" — compare with the alternative mates "
                       "below before committing to a move")
        elif sm.location and dm.location:
            action = ("The pair can be established in situ at "
                      f"{_loc_disp(sm)} ahead of breeding")
        else:
            action = ("Confirm locations, then consider a move to "
                      "establish the pair")
        if reach_txt:
            action += (f" — note: "
                       f"{early_id or 'the younger parent'} is "
                       "below the model's reference range of "
                       "recorded breeding ages (see the timing "
                       "note)")
    elif inelig and timing_only:
        if sm.location and dm.location \
                and sm.location != dm.location:
            action = ("Consider a transfer to establish the "
                      "proposed pair, subject to individual "
                      "reproductive assessment and agreement "
                      "between the institutions")
        elif sm.location and dm.location:
            action = ("Assess reproductive feasibility before "
                      f"pairing in situ at {_loc_disp(sm)}")
        else:
            action = ("Assess reproductive feasibility and confirm "
                      "locations before any move")
    elif inelig:
        action = ("Do not arrange a move — the eligibility issues "
                  "above are not resolved by waiting")
    else:
        action = action_ok

    # ---- population impact of one offspring --------------------------
    surv, n_eval, surv_num, surv_cut, surv_unk = \
        juvenile_survival(res)
    if sc:
        impact_par = (
            f"The living analysis pool currently holds "
            f"{cur['n']:.0f} animals, estimated to retain "
            f"{100 * cur['gd']:.1f}% of founder gene diversity under "
            f"the stated founder assumptions (founder genome "
            f"equivalents {cur['fge']:.1f}, mean inbreeding "
            f"{cur['mean_f']:.3f}). ")
        if dgd > 0.005:
            impact_par += (f"One offspring of this pair would raise "
                           f"gene diversity by {dgd:.3f} percentage "
                           f"points to {100 * sc['gd']:.1f}%.")
        elif dgd < -0.005:
            impact_par += (
                f"One offspring of this pair would lower gene "
                f"diversity by {-dgd:.3f} percentage points to "
                f"{100 * sc['gd']:.1f}% — the offspring's kinship to "
                "its own parents adds more shared ancestry than new "
                "diversity.")
        else:
            impact_par += ("One offspring of this pair would leave "
                           "gene diversity essentially unchanged at "
                           f"{100 * sc['gd']:.1f}%.")
        if n_eval:
            impact_par += (
                f" These are scenario figures for one offspring "
                f"joining the pool — as context, {surv_num} of the "
                f"{n_eval} evaluable recorded offspring "
                f"({100 * surv:.0f}%) reached the lower "
                f"breeding-age bound (~{surv_cut:.1f}y).")
            if surv_unk:
                impact_par += (
                    f" A further {surv_unk} recorded offspring are "
                    f"excluded as unclassifiable — undated deaths "
                    f"could have occurred before or after the "
                    f"bound, and lost-to-follow-up records cannot "
                    f"establish survival to it.")
            impact_par += (
                " Offspring still younger than the bound are not "
                "yet counted. This is an approximate studbook-"
                "level rate over the evaluable records — context, "
                "not a reliable survival estimate for this pair.")
        elif surv_unk:
            impact_par += (
                " These are scenario figures for one offspring "
                f"joining the pool — the studbook has {surv_unk} "
                "recorded offspring but none are evaluable "
                "(undated deaths or lost to follow-up), so no "
                "survival rate is offered.")
        else:
            impact_par += (
                " These are scenario figures for one offspring "
                "joining the pool — the studbook has no offspring "
                "old enough to estimate a survival rate from.")
    elif res.blocked:
        dgd = None
        impact_par = ("Withheld — the pedigree failed "
                      "identity/acyclicity checks ("
                      + "; ".join(res.blocked) + "). Fix the pedigree "
                      "before relying on projected figures.")
    else:
        dgd = None
        impact_par = "Unavailable — the scenario could not be computed."

    oc = offspring_contrib(res, m, f)
    n0 = cur["n"] or 0
    fshifts = []
    for kf in np.argsort(-oc):
        share = float(oc[kf])
        if share < 0.005:
            break            # descending order — rest are smaller
        fid = res.animals[res.founders[kf]].id
        pool_share = float(res.contrib[kf])
        new_share = ((n0 * pool_share + share) / (n0 + 1)
                     if n0 else share)
        fshifts.append((fid, share, pool_share, new_share - pool_share))
        if len(fshifts) >= 8:
            break
    founder_par = ""
    if fshifts:
        shares = ", ".join(f"{fid} ~{100 * sh:.0f}%"
                           for fid, sh, _ps, _d in fshifts[:4])
        deltas = ", ".join(
            f"{fid} {100 * ps:.1f}% → ~{100 * (ps + d):.1f}% "
            f"({_fmt_chg(100 * d, '{:.2f} pp')})"
            for fid, _s, ps, d in fshifts[:3])
        founder_par = (f"Expected ancestry contributions: {shares}; "
                       f"adding this offspring would shift founder "
                       f"pool shares: {deltas}.")
    elif len(res.founders):
        founder_par = ("No recorded founder ancestry would pass "
                       "through this pairing — the offspring's "
                       "ancestry would be unallocated.")

    # ---- summary + genetic paragraph ----------------------------------
    verdict_l = verdict.lower()
    summary = (f"{sm.id} × {dm.id}: {verdict_l[0].upper()}"
               + verdict_l[1:] + f" — {vreason}. ")
    if sm.location and dm.location and sm.location != dm.location:
        summary += (f"The pairing needs a move — the conventional "
                    f"direction moves the dam: {dm.id} "
                    f"{_loc_disp(dm)} → {_loc_disp(sm)}.")
    elif sm.location and dm.location:
        summary += "No transfer is required."
    gen_par = (
        f"Pair kinship is {k:.4f} — {rel}. An offspring's expected "
        f"inbreeding is therefore F ≈ {k:.4f} under the stated "
        "pedigree assumptions")
    if k < K_OK:
        gen_par += (" — below the mate matrix's configured 0.0625 "
                    "threshold.")
    elif k < K_MARGINAL:
        gen_par += (" — above the matrix's configured 0.0625 "
                    "threshold but within the 0.125 acceptable "
                    "bound.")
    elif k < 0.25:
        gen_par += (" — at half-sib level or worse, normally a "
                    "reason to avoid.")
    else:
        gen_par += " — severely inbred, a strong reason to avoid."
    if res.blocked:
        gen_par += f" {rating}."
    gen_par += (" Unrecorded ancestry is treated as unrelated "
                "founders — zero kinship means no shared ancestry "
                "was found in the recorded pedigree, not proof that "
                "the pair is biologically unrelated.")
    if n_shared:
        gen_par += (f" The pair is proven — {n_shared} offspring "
                    "already on record.")
    if mean_mk:
        gen_par += (f" Expected offspring mean kinship {off_mk:.4f} "
                    f"is {'below' if off_mk < mean_mk else 'above'} "
                    f"the pool mean {mean_mk:.4f}.")

    # eligibility caveats only belong in the caveat list when the
    # verdict didn't already fold them into its reason
    elig_is_reason = inelig and not res.blocked and k < K_MARGINAL
    caveats = role_notes + (
        ["Eligibility caveats: " + "; ".join(inelig) + "."]
        if inelig and not elig_is_reason else [])
    for a in (sm, dm):
        note = (status_notes or {}).get(a.id)
        if note:
            caveats.append(
                f"Managed status — {a.id}: {note} "
                f"(Programme → Managed list).")
    if exclude:
        caveats.append(
            f"{len(exclude)} coordinator-managed animal(s) withheld "
            "from the alternative-mate lists (Programme → Managed "
            "list records the reason for each).")
    move_ordered = (not res.blocked and k < K_MARGINAL
                    and (not inelig or timing_only))
    before = ("Before recommending the transfer: confirm the "
              "analysis-pool selection and compare alternative "
              "mates — both shown below — then assess current "
              "holdings, reproductive history and condition, and "
              "compatibility, and agree any transfer direction "
              "between the institutions."
              if move_ordered else "")

    # ---- checklist support -------------------------------------------
    # the data behind the two review questions a curator can answer
    # from the studbook: how the analysis pool was selected, and how
    # the proposed mate compares with the best-ranked alternatives
    n_living = sum(1 for a in res.animals
                   if not a.dead and not a.death)
    n_sel_living = sum(1 for a in res.animals
                       if not a.dead and not a.death and a.selected)
    ids_txt = (f" ({', '.join(ltf_ids[:15])}"
               f"{'…' if len(ltf_ids) > 15 else ''})"
               if ltf_ids else "")
    in_pool = " and ".join(
        f"{x.id} {'is' if int(i) in pool else 'is NOT'} in the pool"
        for x, i in ((sm, m), (dm, f)))
    if res.pool_idx is not None:
        pool_par = (
            f"{len(res.animals)} records → {n_living} living, of "
            f"which {n_sel_living} are GenSelected → minus "
            f"{len(ltf_ids)} lost-to-follow-up{ids_txt} → pool of "
            f"{cur['n']:.0f}. {in_pool}.")
    else:
        pool_par = (f"No GenSelected selection on record — the pool "
                    f"is all {n_living} living animals. {in_pool}.")

    def alt_rows(i, partner, n=4, n_out=3):
        """The chosen partner plus the best fertile opposite-sex
        pool candidates for animal i — the comparison behind
        'compare alternative mates in the matrix'. Candidates inside
        the recorded breeding-age range rank first (by kinship);
        candidates outside it are retained as a separate group —
        context, not a recommendation. Each row carries 'outside'
        so renderers can split the groups."""
        a = res.animals[i]
        want = (FERTILE_MALE if a.sex[0] in FEMALE_CODES else
                FERTILE_FEMALE if a.sex[0] in MALE_CODES else set())
        inr, outr = [], []
        for j in _pool(res):
            if j == i or res.animals[j].sex[0] not in want:
                continue
            if exclude and res.animals[j].id in exclude:
                continue
            aj = res.animals[j]
            age = age_years(aj)
            lo_j, hi_j = breeding_window(res, _sex_group(aj))
            inside = (lo_j is None or age is None
                      or lo_j <= age <= hi_j)
            (inr if inside else outr).append(
                (float(res.K[i, j]), int(j)))
        inr.sort(key=lambda t: (t[0], res.animals[t[1]].id))
        outr.sort(key=lambda t: (t[0], res.animals[t[1]].id))
        picks = ([int(partner)] if partner is not None else [])
        picks += [j for _k2, j in inr[:n] if j != partner]
        picks += [j for _k2, j in outr[:n_out] if j != partner]
        out_set = {j for _k2, j in outr}
        rows = []
        for j in picks:
            aj = res.animals[j]
            age = age_years(aj)
            lo_j, hi_j = breeding_window(res, _sex_group(aj))
            pos = ("inside range"
                   if lo_j is None or age is None
                   or lo_j <= age <= hi_j
                   else ("below range" if age < lo_j
                         else "above range"))
            rows.append({
                "id": aj.id,
                "chosen": j == partner,
                "k": float(res.K[i, j]),
                "off_mk": 0.5 * (float(res.MK[i])
                                 + float(res.MK[j])),
                "loc": _loc_disp(aj) or "—",
                "age_pos": (f"{age:.1f}y, {pos}"
                            if age is not None else "age unknown"),
                "elig": "; ".join(_eligibility_notes(res, j)),
                "outside": j in out_set,
            })
        return rows

    alt_s = alt_rows(m, f)
    alt_d = alt_rows(f, m)

    return {
        "sm": sm, "dm": dm, "k": k, "off_mk": off_mk,
        "mean_mk": mean_mk, "cur": cur, "sc": sc, "dgd": dgd,
        "sstat": sstat, "dstat": dstat,
        "parents": [("Sire", parent_prose(m)),
                    ("Dam", parent_prose(f))],
        "rating": rating, "rel": rel, "n_shared": n_shared,
        "verdict": verdict, "vreason": vreason, "action": action,
        "summary": summary, "gen_par": gen_par,
        "impact_par": impact_par, "founder_par": founder_par,
        "logistics_txt": logistics_txt, "fshifts": fshifts,
        "timing_par": timing_par, "caveats": caveats,
        "before": before, "pool_note": pool_note,
        "pool_par": pool_par,
        "alt_s": alt_s, "alt_d": alt_d,
        "blocked": bool(res.blocked),
    }


def pair_report(res, m: int, f: int, exclude=None,
                status_notes=None) -> str:
    """Narrative HTML pairing assessment for the sire x dam pair
    (m, f), written to send to curators asking about a possible
    movement: summary, the two animals in prose, the genetics,
    population impact and logistics, ending in a clear
    recommendation — with a key-figures appendix for reference.
    ``exclude``/``status_notes`` thread the coordinator-managed
    list into the candidate tables and caveats."""
    import datetime as dt
    import html as _h
    import os
    esc = _h.escape
    d = _pair_report_data(res, m, f, exclude=exclude,
                          status_notes=status_notes)
    sm, dm = d["sm"], d["dm"]
    vcol = ("#b03030" if d["blocked"] or d["k"] >= K_MARGINAL
            else "#a06a00" if d["k"] >= K_OK else "#1a7a1a")
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"

    parent_rows = "".join(
        f"<tr><td>{esc(lbl)}</td><td>{esc(d['sstat'][lbl])}</td>"
        f"<td>{esc(d['dstat'][lbl])}</td></tr>" for lbl in d["sstat"])
    impact_rows = ""
    if d["sc"]:
        rows = [("Animals in pool", d["cur"]["n"], d["sc"]["n"],
                 "{:.0f}", "{:.0f}"),
                ("Gene diversity %", 100 * d["cur"]["gd"],
                 100 * d["sc"]["gd"], "{:.4f}", "{:.4f} pp"),
                ("Founder genome equivalents", d["cur"]["fge"],
                 d["sc"]["fge"], "{:.2f}", "{:.2f}"),
                ("Mean inbreeding F", d["cur"]["mean_f"],
                 d["sc"]["mean_f"], "{:.4f}", "{:.4f}"),
                ("Mean kinship", d["cur"]["mean_mk"],
                 d["sc"]["mean_mk"], "{:.4f}", "{:.4f}")]
        better_up = {"Animals in pool", "Gene diversity %",
                     "Founder genome equivalents"}
        cells = []
        for name, c, s, fmt, dfmt in rows:
            dd = s - c
            style = ""
            if abs(dd) > 1e-9:
                good = dd > 0 if name in better_up else dd < 0
                style = (' style="color:#1a7a1a;"' if good
                         else ' style="color:#b03030;"')
            cells.append(
                f"<tr><td>{name}</td><td>{fmt.format(c)}</td>"
                f"<td>{fmt.format(s)}</td>"
                f"<td{style}>{_fmt_chg(dd, dfmt)}</td></tr>")
        impact_rows = (
            "<br><b>Pool metrics if one offspring joins:</b>"
            "<table border='1' cellspacing='0' cellpadding='4'>"
            "<tr><th>Metric</th><th>Current pool</th>"
            "<th>With offspring</th><th>Change</th></tr>"
            + "".join(cells) + "</table>")
    f_rows = ""
    if d["fshifts"]:
        f_rows = (
            "<br><b>Founder shares carried by an offspring:</b>"
            "<table border='1' cellspacing='0' cellpadding='4'>"
            "<tr><th>Founder</th><th>Share of offspring genome</th>"
            "<th>Current pool share</th><th>Pool-share change if "
            "bred</th></tr>" + "".join(
                f"<tr><td>{esc(fid)}</td><td>{100 * sh:.1f}%</td>"
                f"<td>{100 * ps:.1f}%</td>"
                f"<td>{_fmt_chg(100 * dlt, '{:.2f} pp')}</td></tr>"
                for fid, sh, ps, dlt in d["fshifts"]) + "</table>")
    parents_html = "".join(
        f"<p><b>{esc(role)} {esc(a.id)}.</b> {esc(prose)}</p>"
        for (role, prose), a in zip(d["parents"], (d["sm"], d["dm"])))
    caveat_html = ("".join(f"<br><i>{esc(c)}</i>" for c in d["caveats"])
                   if d["caveats"] else "")
    before_html = (f"<br><i>{esc(d['before'])}</i>"
                   if d["before"] else "")

    def _alt_table(rows):
        def _row(r):
            cmp_cell = (("<td>below</td>"
                         if r["off_mk"] < d["mean_mk"]
                         else "<td>above</td>")
                        if d["mean_mk"] else "<td>—</td>")
            return (
                f"<tr><td>{esc(r['id'])}"
                f"{' <i>(this pair)</i>' if r['chosen'] else ''}</td>"
                f"<td>{r['k']:.4f}</td><td>{r['off_mk']:.4f}</td>"
                f"{cmp_cell}<td>{esc(r['loc'])}</td>"
                f"<td>{esc(r['age_pos'])}</td>"
                f"<td>{esc(r['elig']) or esc(ELIG_OK_TXT)}</td>"
                "</tr>")
        inside = [_row(r) for r in rows if not r["outside"]]
        outside = [_row(r) for r in rows if r["outside"]]
        cells = inside
        if outside:
            cells.append(
                "<tr><td colspan='7'><i>Outside the age reference "
                "range — individual assessment required"
                "</i></td></tr>")
            cells += outside
        return ("<table border='1' cellspacing='0' cellpadding='4'>"
                "<tr><th>Mate</th><th>Pair kinship</th>"
                "<th>Offspring MK</th><th>vs pool mean</th>"
                "<th>Location</th><th>Age / range</th>"
                "<th>Status</th></tr>" + "".join(cells) + "</table>")

    checklist_html = (
        "<h3>Working through the review checklist</h3>"
        "<p><b>1 · Analysis-pool selection.</b> "
        f"{esc(d['pool_par'])}</p>"
        "<p><b>2 · Alternative mates.</b> The proposed partner "
        "first, then up to four candidates inside the age "
        "reference range and up to three outside it, ranked by "
        "recorded pair kinship — equal-kinship ties order by "
        "studbook ID. Kinship only, not compatibility, health or "
        "holdings; the mate matrix holds the full ranking.</p>"
        f"<p><b>For {esc(sm.id)}:</b></p>{_alt_table(d['alt_s'])}"
        f"<p><b>For {esc(dm.id)}:</b></p>{_alt_table(d['alt_d'])}")

    return f"""<html>{_RPT_STYLE}<body style='font-family: Georgia, serif;
max-width: 46em;'>
<h2>Pairing assessment — {esc(sm.id)} &times; {esc(dm.id)}</h2>
<p><i>Prepared {dt.date.today().isoformat()} from
{esc(src)} &middot; analysis pool {d['cur']['n']} animals
({esc(d['pool_note'])})</i></p>
<h3>Summary</h3>
<p>{esc(d['summary'])}</p>
<h3>The animals</h3>
{parents_html}
<h3>Genetic assessment</h3>
<p>{esc(d['gen_par'])}</p>
<h3>Breeding timing</h3>
<p>{esc(d['timing_par'])}</p>
<h3>Population impact</h3>
<p>{esc(d['impact_par'])} {esc(d['founder_par'])}</p>
<h3>Logistics</h3>
<p>{esc(d['logistics_txt'])}</p>
<h3>Recommendation</h3>
<p><b style='color:{vcol};'>{esc(d['verdict'])}</b> —
{esc(d['vreason'])}. <b>{esc(d['action'])}.</b>{caveat_html}
{before_html}</p>
{checklist_html}
<hr>
<h4>Appendix — key figures</h4>
<table border='1' cellspacing='0' cellpadding='4'>
<tr><th></th><th>Sire</th><th>Dam</th></tr>{parent_rows}</table>
{impact_rows}{f_rows}
<p><small>Figures derive from the recorded pedigree only — verify
current holdings, health status and behavioural compatibility
before acting on this assessment.</small></p>
</body></html>"""


def pair_report_text(res, m: int, f: int, width: int = 78,
                     exclude=None, status_notes=None) -> str:
    """Plain-text version of pair_report — same narrative laid out
    for pasting into an email or a Word memo."""
    import datetime as dt
    import os
    import textwrap
    d = _pair_report_data(res, m, f, exclude=exclude,
                          status_notes=status_notes)
    sm, dm = d["sm"], d["dm"]
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"
    w = lambda s: textwrap.fill(s, width)

    def heading(t):
        return "\n" + t + "\n" + "-" * len(t)

    out = [
        f"PAIRING ASSESSMENT — {sm.id} x {dm.id}",
        "=" * (len(sm.id) + len(dm.id) + 24),
        f"Prepared {dt.date.today().isoformat()} from {src} "
        f"- analysis pool {d['cur']['n']} animals ({d['pool_note']})",
        heading("SUMMARY"), w(d["summary"]),
        heading("THE ANIMALS"),
    ]
    for (role, prose), a in zip(d["parents"], (sm, dm)):
        out.append(w(f"{role} {a.id}.  {prose}"))
        out.append("")
    out.pop()                        # drop trailing blank line
    out += [
        heading("GENETIC ASSESSMENT"), w(d["gen_par"]),
        heading("BREEDING TIMING"), w(d["timing_par"]),
        heading("POPULATION IMPACT"),
        w((d["impact_par"] + " " + d["founder_par"]).strip()),
        heading("LOGISTICS"), w(d["logistics_txt"]),
        heading("RECOMMENDATION"),
        w(f"{d['verdict'].upper()} - {d['vreason']}.  "
          f"{d['action']}."),
    ]
    if d["before"]:
        out.append(w(d["before"]))
    for c in d["caveats"]:
        out.append(w("Note: " + c))
    out += [heading("WORKING THROUGH THE REVIEW CHECKLIST"),
            w("1. Analysis-pool selection. " + d["pool_par"]),
            w("2. Alternative mates — the proposed partner first, "
              "then up to four candidates inside the age reference "
              "range and up to three outside it, ranked by "
              "recorded pair kinship (equal-kinship ties order by "
              "studbook ID; the mate matrix holds the full "
              "ranking):")]
    for pid, rows in ((sm.id, d["alt_s"]), (dm.id, d["alt_d"])):
        out.append(f"  For {pid}:")

        def emit(r):
            cmp_txt = (f" ({'below' if r['off_mk'] < d['mean_mk'] else 'above'}"
                       " pool mean)" if d["mean_mk"] else "")
            out.append("    " + r["id"]
                       + ("  (this pair)" if r["chosen"] else "")
                       + f"  k={r['k']:.4f}"
                       + f"  offspring MK {r['off_mk']:.4f}"
                       + cmp_txt
                       + f"  {r['loc']}  {r['age_pos']}"
                       + (f"  [{r['elig']}]" if r["elig"] else ""))
        inside = [r for r in rows if not r["outside"]]
        outside = [r for r in rows if r["outside"]]
        for r in inside:
            emit(r)
        if outside:
            out.append("    -- outside the age reference range "
                       "(individual assessment required) --")
            for r in outside:
                emit(r)
    out += [heading("APPENDIX - KEY FIGURES")]
    for lbl in d["sstat"]:
        out.append(textwrap.fill(
            f"{lbl} — sire: {d['sstat'][lbl]} | dam: "
            f"{d['dstat'][lbl]}",
            width, subsequent_indent="    "))
    if d["sc"]:
        out.append("")
        out.append(f"{'Pool metrics':<28}{'Now':>10}{'+offspring':>12}"
                   f"{'Change':>10}")
        for name, c, s, fmt, dfmt in [
                ("Animals in pool", d["cur"]["n"], d["sc"]["n"],
                 "{:.0f}", "{:.0f}"),
                ("Gene diversity %", 100 * d["cur"]["gd"],
                 100 * d["sc"]["gd"], "{:.4f}", "{:.4f} pp"),
                ("Founder genome equiv.", d["cur"]["fge"],
                 d["sc"]["fge"], "{:.2f}", "{:.2f}"),
                ("Mean inbreeding F", d["cur"]["mean_f"],
                 d["sc"]["mean_f"], "{:.4f}", "{:.4f}"),
                ("Mean kinship", d["cur"]["mean_mk"],
                 d["sc"]["mean_mk"], "{:.4f}", "{:.4f}")]:
            dd = s - c
            out.append(f"{name:<28}{fmt.format(c):>10}"
                       f"{fmt.format(s):>12}"
                       f"{_fmt_chg(dd, dfmt):>10}")
    out += [
        "",
        w("Figures derive from the recorded pedigree only - verify "
          "current holdings, health status and behavioural "
          "compatibility before acting on this assessment."),
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Single-animal mate prospects — every living opposite-sex candidate
# ---------------------------------------------------------------------------
def mate_prospects(res, i: int, exclude=None, status_notes=None) -> dict:
    """Every recorded-living animal of the opposite sex assessed as a
    mate for animal i — the data behind mate_report /
    mate_report_text.

    Candidates are all opposite-sexed animals with no death on record,
    whether or not they sit in the analysis pool — dead records are
    not mates, but unselected, lost-to-follow-up, sterile and
    contracepted records are listed with the reason they can't
    currently be recommended. Coordinator-managed IDs in ``exclude``
    are likewise listed, flagged withheld rather than dropped, so the
    report shows the whole field. ``status_notes`` (animal id ->
    status text) is disclosed beside the animals it names.

    Each candidate row carries the reasons FOR the pairing (``pros``)
    and AGAINST it (``cons``), an availability flag and a verdict.
    When the pedigree is blocked every verdict reads 'inspection
    only' — nothing may present as a recommendation.
    """
    a = res.animals[int(i)]
    grp = _sex_group(a)
    want = (FEMALE_CODES if grp == "M" else
            MALE_CODES if grp == "F" else set())
    mean_mk = g.pool_mean_kinship(res)
    pool = _pool_set(res)
    excl = set(exclude or ())
    notes_map = status_notes or {}
    cands = []
    for j in range(len(res.animals)):
        if j == int(i):
            continue
        aj = res.animals[j]
        if aj.dead or aj.death or aj.sex[0] not in want:
            continue
        k = float(res.K[int(i), j])
        off_mk = 0.5 * (float(res.MK[int(i)]) + float(res.MK[j]))
        n_off = (shared_offspring(res, int(i), j) if grp == "M"
                 else shared_offspring(res, j, int(i)))
        n_bred = sum(1 for x in res.animals
                     if x.sire == aj.id or x.dam == aj.id)
        elig = _eligibility_notes(res, j)
        # soft = outside the recorded breeding-age window only; the
        # rest (not in pool / sterile / contracepted / unsexed) is
        # hard unavailability, matching pair_report's timing_only
        # split
        soft = [n for n in elig
                if "below the model's" in n or "above the model's" in n]
        hard = len(elig) > len(soft)
        age = age_years(aj)
        lo_j, hi_j = breeding_window(res, _sex_group(aj))
        inside = (lo_j is None or age is None
                  or lo_j <= age <= hi_j)
        pos = ("inside range" if inside else
               "below range" if age is not None and age < lo_j
               else "above range") if age is not None \
            else "age unknown"
        withheld = aj.id in excl
        pros, cons = [], []
        if k < K_OK:
            pros.append("unrelated on the recorded pedigree")
        elif k < K_MARGINAL:
            cons.append("moderate relatedness — inside the "
                        "acceptable bound but not the recommended "
                        "tier")
        elif k < 0.25:
            cons.append("half-sib-level relatedness — offspring "
                        "would be inbred")
        else:
            cons.append("severely related — offspring severely "
                        "inbred")
        if mean_mk:
            if off_mk < mean_mk:
                pros.append("offspring would carry "
                            "under-represented ancestry")
            else:
                cons.append("offspring's expected kinship to the "
                            "pool is above average — slightly "
                            "dilutes diversity")
        if n_off:
            pros.append(f"proven pair — {n_off} offspring on record")
        if n_bred:
            pros.append(f"proven breeder — {n_bred} offspring on "
                        "record")
        if float(res.F[j]) >= 0.125:
            cons.append(f"candidate is itself inbred "
                        f"(F {float(res.F[j]):.3f})")
        if aj.location and a.location:
            if aj.location == a.location:
                pros.append("already at the same institution — "
                            "no transfer")
            else:
                # the dam conventionally moves to the sire
                mover, dest = ((aj, a) if grp == "M" else (a, aj))
                cons.append(f"needs a transfer — {mover.id} "
                            f"{_loc_disp(mover)} → {_loc_disp(dest)}")
        else:
            cons.append("holdings not fully recorded — confirm "
                        "location before planning a move")
        cons += soft
        if withheld:
            verdict = "withheld — coordinator-managed"
        elif hard:
            verdict = "not currently available"
        elif res.blocked:
            verdict = "inspection only"
        else:
            verdict = pair_reading(k)
        cands.append({
            "j": int(j), "id": aj.id, "loc": _loc_disp(aj) or "—",
            "age_pos": (f"{age:.1f}y, {pos}"
                        if age is not None else "age unknown"),
            "k": k, "off_mk": off_mk, "n_off": n_off,
            "available": not hard, "withheld": withheld,
            "managed": notes_map.get(aj.id, ""),
            "elig": "; ".join(elig), "pros": pros, "cons": cons,
            "verdict": verdict,
        })
    # best first inside each display group — available, then
    # withheld, then unavailable — by kinship; id breaks ties so the
    # order is reproducible
    rank = {"recommended": 0, "acceptable — moderate relatedness": 1}
    cands.sort(key=lambda c: (
        1 if c["withheld"] else 0 if c["available"] else 2,
        rank.get(c["verdict"], 3), c["k"], c["id"]))
    return {
        "subject": a, "i": int(i), "grp": grp,
        "subject_elig": _eligibility_notes(res, i),
        "subject_managed": notes_map.get(a.id, ""),
        "cands": cands, "mean_mk": mean_mk,
        "n_excl": len(excl), "blocked": bool(res.blocked),
    }


def _mate_summary(res, d) -> str:
    """Closing summary for the mate-prospects report: the field size,
    the verdict spread, the best matches and the transfer they need.
    Only mates inside the acceptable kinship bound (< 0.125) are
    ever named as options — an avoid-tier pairing is never offered
    as an alternative."""
    a = d["subject"]
    cs = d["cands"]
    avail = [c for c in cs if c["available"] and not c["withheld"]]
    usable = [c for c in avail if c["k"] < K_MARGINAL]
    rec = [c for c in avail if c["k"] < K_OK]
    acc = [c for c in avail if K_OK <= c["k"] < K_MARGINAL]
    avoid = [c for c in avail if c["k"] >= K_MARGINAL]
    with_ = [c for c in cs if c["withheld"]]
    unav = [c for c in cs if not c["available"] and not c["withheld"]]
    opp = ("males" if d["grp"] == "F" else
           "females" if d["grp"] == "M" else "mates")
    s = (f"{a.id} has {len(cs)} recorded-living {opp} on record: "
         f"{len(rec)} recommended (kinship < 0.0625), "
         f"{len(acc)} acceptable (0.0625–0.125), "
         f"{len(avoid)} to avoid on relatedness (≥0.125)")
    if with_:
        s += f", {len(with_)} withheld by the managed list"
    s += f", and {len(unav)} not currently available."
    if d["blocked"]:
        s += (" The pedigree failed identity/acyclicity checks — "
              "every figure above is for inspection only; resolve "
              "the pedigree before acting on any pairing.")
    elif not avail:
        s += (" No usable mate exists under the current data — "
              "review the managed list, the analysis-pool selection "
              "and the withheld animals before concluding none is "
              "possible.")
    elif not usable:
        best = avail[0]
        s += (f" None is recommended or acceptable — the "
              f"least-related available bird, {best['id']}, sits at "
              f"kinship {best['k']:.4f}, inside the avoid band. "
              "Releasing withheld or unavailable animals (managed "
              "list, pool selection) would widen the field more "
              "than pairing the least-bad option.")
    else:
        top = usable[:3]
        best = top[0]
        s += " Best matches: " + ", ".join(
            f"{c['id']} (kinship {c['k']:.4f}"
            + (f", {c['n_off']} offspring on record"
               if c["n_off"] else "")
            + f", {c['loc']})" for c in top) + "."
        if best["loc"] != "—" and \
                (d["subject"].location or "") and \
                _loc_disp(d["subject"]) != best["loc"]:
            mover = (best["id"] if d["grp"] == "M" else a.id)
            s += (f" The top pick needs a transfer of {mover}.")
        elif best["loc"] != "—" and \
                _loc_disp(d["subject"]) == best["loc"]:
            s += " The top pick is already co-located — no transfer."
        else:
            s += " Confirm locations before planning a move."
        same_loc = [c for c in usable
                    if c["loc"] != "—"
                    and c["loc"] == _loc_disp(d["subject"])]
        if same_loc and same_loc[0] is not best:
            s += (f" Best option already at "
                  f"{_loc_disp(d['subject'])} — no transfer needed: "
                  f"{same_loc[0]['id']} (kinship "
                  f"{same_loc[0]['k']:.4f}).")
        elif not same_loc and (d["subject"].location or ""):
            s += (f" No recommended or acceptable mate is held at "
                  f"{_loc_disp(d['subject'])} — every usable option "
                  "means a transfer.")
    if d["subject_elig"]:
        s += (" Caveat on the subject itself: "
              + "; ".join(d["subject_elig"]) + ".")
    return s


def _mate_strip(cands) -> list:
    """One (color, tooltip) cell per candidate, best first — the
    single-row 'mate matrix' for the report. Green/amber/red by
    pair kinship for usable mates; grey for withheld and
    unavailable, matching the matrix's informational shading."""
    out = []
    for c in cands:
        if not c["available"] or c["withheld"]:
            col = "#aaaeb4"
        else:
            col = "#{:02x}{:02x}{:02x}".format(*k_color(c["k"]))
        out.append((col, f"{c['id']} — kinship {c['k']:.4f} — "
                         f"{c['verdict']}"))
    return out


def mate_report(res, i: int, exclude=None, status_notes=None) -> str:
    """HTML mate-prospects report for one animal: every living
    opposite-sex bird, available or not, the reasons each pairing
    would be a good match or not — ending in a summary. The
    single-animal counterpart of pair_report, written for curators
    asking 'who could this bird breed with?'. ``exclude``/
    ``status_notes`` thread the coordinator-managed list into the
    candidate table — those animals are shown, flagged withheld."""
    import datetime as dt
    import html as _h
    import os
    esc = _h.escape
    d = mate_prospects(res, i, exclude=exclude,
                       status_notes=status_notes)
    a = d["subject"]
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"
    ltf_ids = [x.id for x in res.animals
               if x.selected and not x.dead and not x.death
               and is_ltf(x)]
    pool_note = ("living, selected animals"
                 + (f"; {len(ltf_ids)} lost-to-follow-up excluded "
                    f"({', '.join(ltf_ids[:15])}"
                    f"{'…' if len(ltf_ids) > 15 else ''})"
                    if ltf_ids else ""))
    cur = pool_stats(res, res.pool_idx if res.pool_idx is not None
                     else res.living_idx)

    # the subject in prose — a leaner parent_prose for the
    # single-animal framing
    code, sclass, sdesc = a.sex
    names = a.id
    if a.house_name:
        names += f" (‘{a.house_name}’)"
    if a.gan:
        names += f" (GAN {a.gan})"
    age = age_years(a)
    subj = f"{names} is a " + (f"~{age:.1f}-year-old "
                               if age is not None else "")
    subj += sclass.lower()
    if code is not None and "fertile" not in sdesc.lower():
        subj += f" recorded {sdesc.lower()}"
    if a.location:
        subj += f" held at {_loc_disp(a)}"
    subj += "."
    subj += (f" No recorded inbreeding (F = {float(res.F[i]):.3f})"
             if float(res.F[i]) < 0.0625 else
             f" Recorded inbreeding F = {float(res.F[i]):.3f}")
    if d["mean_mk"]:
        subj += (f"; mean kinship {float(res.MK[i]):.4f} against a "
                 f"pool mean of {d['mean_mk']:.4f}.")
    else:
        subj += "."
    if d["subject_elig"]:
        subj += " Caveats: " + "; ".join(d["subject_elig"]) + "."
    if d["subject_managed"]:
        subj += (f" Managed status — {a.id}: "
                 f"{d['subject_managed']} (Programme → Managed "
                 "list).")

    def _vcol(c):
        if not c["available"] or c["withheld"]:
            return "#777"
        return ("#b03030" if c["k"] >= K_MARGINAL
                else "#a06a00" if c["k"] >= K_OK else "#1a7a1a")

    def _row(c):
        pros = "<br>".join(esc(p) for p in c["pros"]) or "—"
        cons_bits = list(c["cons"])
        if c["elig"]:
            cons_bits.append(c["elig"])
        if c["managed"]:
            cons_bits.append(f"managed: {c['managed']}")
        cons = "<br>".join(esc(x) for x in cons_bits) or "—"
        return (f"<tr><td>{esc(c['id'])}</td><td>{esc(c['loc'])}</td>"
                f"<td>{esc(c['age_pos'])}</td>"
                f"<td>{c['k']:.4f}</td><td>{c['off_mk']:.4f}</td>"
                f"<td>{c['n_off'] or '—'}</td>"
                f"<td>{pros}</td><td>{cons}</td>"
                f"<td style='color:{_vcol(c)}'>"
                f"{esc(c['verdict'])}</td></tr>")

    def _table(rows):
        return ("<table border='1' cellspacing='0' cellpadding='4'>"
                "<tr><th>Mate</th><th>Location</th><th>Age / range"
                "</th><th>Pair kinship</th><th>Offspring MK</th>"
                "<th>Prior offspring together</th>"
                "<th>Reasons for</th><th>Reasons against / status"
                "</th><th>Verdict</th></tr>"
                + "".join(_row(c) for c in rows) + "</table>")

    avail = [c for c in d["cands"] if c["available"]
             and not c["withheld"]]
    rec = [c for c in avail if c["k"] < K_OK]
    acc = [c for c in avail if K_OK <= c["k"] < K_MARGINAL]
    avoid = [c for c in avail if c["k"] >= K_MARGINAL]
    with_ = [c for c in d["cands"] if c["withheld"]]
    unav = [c for c in d["cands"] if not c["available"]
            and not c["withheld"]]

    sections = []
    if rec:
        sections.append("<h3>Recommended mates "
                        f"({len(rec)})</h3>" + _table(rec))
    if acc:
        sections.append("<h3>Acceptable — moderate relatedness "
                        f"({len(acc)})</h3>" + _table(acc))
    if avoid:
        sections.append("<h3>Avoid — inbred offspring "
                        f"({len(avoid)})</h3>" + _table(avoid))
    if with_:
        sections.append("<h3>Withheld — coordinator-managed "
                        f"({len(with_)})</h3>" + _table(with_))
    if unav:
        sections.append("<h3>Not currently available "
                        f"({len(unav)})</h3>"
                        "<p><i>Listed for completeness — each row's "
                        "status column says why it cannot currently "
                        "be a recommendation.</i></p>"
                        + _table(unav))
    if not d["cands"]:
        sections.append("<p>No recorded-living animals of the "
                        "opposite sex — there is no one to assess "
                        f"{a.id} against.</p>")
    if d["blocked"]:
        sections.insert(0, "<p><b style='color:#b03030'>INVALID "
                           "PEDIGREE — inspection only:</b> "
                           + esc("; ".join(res.blocked))
                           + ". No row below is a breeding "
                           "recommendation.</p>")
    n_hidden_note = (f"<p><i>{d['n_excl']} coordinator-managed "
                     "animal(s) are flagged withheld rather than "
                     "dropped — the table shows the whole field "
                     "(Programme → Managed list records the reason "
                     "for each).</i></p>" if d["n_excl"] else "")

    # one-line grid — a single-cell-high mate matrix for the
    # subject, one cell per candidate in the report's own order
    strip_html = ""
    if d["cands"]:
        cells = "".join(
            f"<td bgcolor='{col}' width='10' height='16' "
            f"title='{esc(tip)}'></td>"
            for col, tip in _mate_strip(d["cands"]))
        strip_html = (
            "<table cellspacing='1' cellpadding='0' border='0'>"
            f"<tr>{cells}</tr></table>"
            "<p><i>One cell per candidate, best first — green "
            "recommended, amber acceptable, red avoid, grey "
            "withheld or unavailable.</i></p>")

    return f"""<html>{_RPT_STYLE}<body style='font-family: Georgia, serif;
max-width: 64em;'>
<h2>Mate prospects — {esc(a.id)}</h2>
<p><i>Prepared {dt.date.today().isoformat()} from
{esc(src)} &middot; analysis pool {cur['n']} animals
({esc(pool_note)})</i></p>
<h3>The animal</h3>
<p>{esc(subj)}</p>
<h3>Every possible mate — available or not</h3>
{strip_html}
{''.join(sections)}
{n_hidden_note}
<h3>Summary</h3>
<p><b>{esc(_mate_summary(res, d))}</b></p>
<p><small>Figures derive from the recorded pedigree only — unrecorded
ancestry is treated as unrelated founders, so zero kinship means no
shared ancestry was found, not proof the pair is biologically
unrelated. Verify current holdings, health status and behavioural
compatibility before acting on this assessment.</small></p>
</body></html>"""


def mate_report_text(res, i: int, width: int = 78,
                     exclude=None, status_notes=None) -> str:
    """Plain-text version of mate_report — the same tables and
    summary laid out for pasting into an email or a Word memo."""
    import datetime as dt
    import os
    import textwrap
    d = mate_prospects(res, i, exclude=exclude,
                       status_notes=status_notes)
    a = d["subject"]
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"
    w = lambda s: textwrap.fill(s, width)

    def heading(t):
        return "\n" + t + "\n" + "-" * len(t)

    out = [
        f"MATE PROSPECTS - {a.id}",
        "=" * (len(a.id) + 17),
        f"Prepared {dt.date.today().isoformat()} from {src}",
    ]
    if d["blocked"]:
        out.append(w("INVALID PEDIGREE - inspection only: "
                     + "; ".join(res.blocked)
                     + ". Nothing below is a breeding "
                     "recommendation."))
    out += [heading("THE ANIMAL"),
            w(f"{a.id} ({a.sex[1].lower()}"
              + (f", ~{age_years(a):.1f}y" if age_years(a) is not None
                 else "")
              + (f", {_loc_disp(a)}" if a.location else "")
              + f") - F {float(res.F[i]):.4f}, "
                f"MK {float(res.MK[i]):.4f}"
              + (("; caveats: " + "; ".join(d["subject_elig"]))
                 if d["subject_elig"] else "")
              + (("; managed: " + d["subject_managed"])
                 if d["subject_managed"] else ""))]

    if d["cands"]:
        # one-mark-per-candidate field map, same order as the tables
        glyph = []
        for c in d["cands"]:
            if c["withheld"]:
                glyph.append("w")
            elif not c["available"]:
                glyph.append(".")
            elif c["k"] < K_OK:
                glyph.append("R")
            elif c["k"] < K_MARGINAL:
                glyph.append("a")
            else:
                glyph.append("x")
        out.append(w("Field map (one mark per candidate, best "
                     "first): " + "".join(glyph)))
        out.append(w("R recommended · a acceptable · x avoid · "
                     "w withheld · . unavailable"))
        out.append("")

    avail = [c for c in d["cands"] if c["available"]
             and not c["withheld"]]
    groups = [
        ("RECOMMENDED MATES",
         [c for c in avail if c["k"] < K_OK]),
        ("ACCEPTABLE - MODERATE RELATEDNESS",
         [c for c in avail if K_OK <= c["k"] < K_MARGINAL]),
        ("AVOID - INBRED OFFSPRING",
         [c for c in avail if c["k"] >= K_MARGINAL]),
        ("NOT CURRENTLY AVAILABLE",
         [c for c in d["cands"] if not c["available"]
          and not c["withheld"]]),
        ("WITHHELD - COORDINATOR-MANAGED",
         [c for c in d["cands"] if c["withheld"]])]
    for title, rows in groups:
        if not rows:
            continue
        out.append(heading(f"{title} ({len(rows)})"))
        for c in rows:
            out.append(w(f"{c['id']}  ({c['loc']}, {c['age_pos']})"
                         f"  k={c['k']:.4f}"
                         f"  offspring MK {c['off_mk']:.4f}"
                         + (f"  {c['n_off']} prior offspring together"
                            if c["n_off"] else "")
                         + f"  [{c['verdict']}]"))
            for p in c["pros"]:
                out.append("    + " + p)
            for x in c["cons"]:
                out.append("    - " + x)
            if c["elig"]:
                out.append("    - status: " + c["elig"])
            if c["managed"]:
                out.append("    - managed: " + c["managed"])
            out.append("")
        out.pop()
    if not d["cands"]:
        out.append(w("No recorded-living animals of the opposite "
                     f"sex - there is no one to assess {a.id} "
                     "against."))
    out += [heading("SUMMARY"), w(_mate_summary(res, d)), "",
            w("Figures derive from the recorded pedigree only - "
              "unrecorded ancestry is treated as unrelated "
              "founders. Verify current holdings, health status and "
              "behavioural compatibility before acting on this "
              "assessment.")]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Recorded breeding pairs + all-animals mate survey
# ---------------------------------------------------------------------------
def breeding_pairs(res, exclude=None, status_notes=None) -> dict:
    """Every sire x dam combination that has offspring on record —
    the pairs that have actually bred, current or historical.
    Each row: both parents (living/dead, location, managed status),
    the pair's recorded kinship and offspring count, and the latest
    offspring on record. Pairs where both members are recorded
    living sort first."""
    notes_map = status_notes or {}
    excl = set(exclude or ())
    rec = {}
    for a in res.animals:
        s, d = a.sire, a.dam
        if classify_parent(s) != "id" or classify_parent(d) != "id":
            continue
        key = (s, d)
        row = rec.setdefault(key, {"sire": s, "dam": d, "n_off": 0,
                                   "latest": None, "latest_id": ""})
        row["n_off"] += 1
        if a.birth and (row["latest"] is None
                        or a.birth > row["latest"]):
            row["latest"], row["latest_id"] = a.birth, a.id

    def member(pid):
        i = res.index.get(pid)
        a = (res.animals[i] if i is not None
             else res.sb.by_id.get(pid))
        if a is None:
            return {"i": None, "id": pid, "alive": False,
                    "norec": True, "loc": "—", "managed": ""}
        return {"i": i, "id": pid, "alive": not a.dead
                and not a.death, "norec": False,
                "loc": _loc_disp(a) or "—",
                "managed": notes_map.get(a.id, ""),
                "withheld": a.id in excl}

    pairs = []
    for (s, d), row in rec.items():
        sm, dm = member(s), member(d)
        si, di = sm["i"], dm["i"]
        k = (float(res.K[si, di])
             if si is not None and di is not None else None)
        band = (None if k is None else
                "recommended" if k < K_OK else
                "acceptable" if k < K_MARGINAL else
                "avoid" if k < 0.25 else "severe")
        pairs.append({
            **row, "s": sm, "d": dm, "k": k, "band": band,
            "current": sm["alive"] and dm["alive"],
            "together": (sm["alive"] and dm["alive"]
                         and sm["loc"] != "—"
                         and sm["loc"] == dm["loc"]),
            "managed": bool(sm["managed"] or dm["managed"]
                            or sm.get("withheld")
                            or dm.get("withheld")),
        })
    pairs.sort(key=lambda p: (
        not p["current"], -p["n_off"],
        -(p["latest"].toordinal() if p["latest"] else 0),
        p["sire"], p["dam"]))
    return {"pairs": pairs, "blocked": bool(res.blocked),
            "n_current": sum(1 for p in pairs if p["current"]),
            "n_together": sum(1 for p in pairs if p["together"])}


def breeding_pairs_report(res, programme_pairs=None,
                          conflicts=None, exclude=None,
                          status_notes=None) -> str:
    """HTML 'breeding pairs' report: coordinator-stored pairings
    (Programme -> Managed list) on top, then every recorded
    sire x dam pair with offspring — kinship, offspring count,
    locations and whether the pair still stands together."""
    import datetime as dt
    import html as _h
    import os
    esc = _h.escape
    d = breeding_pairs(res, exclude=exclude,
                       status_notes=status_notes)
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"

    def bandcol(b):
        return {"recommended": "#1a7a1a",
                "acceptable": "#a06a00",
                "avoid": "#b03030",
                "severe": "#7a1010"}.get(b, "#777")

    sections = []
    if programme_pairs is not None:
        if conflicts:
            sections.append(
                "<p><b style='color:#b03030'>Conflicts in the stored "
                "pairings:</b><br>" +
                "<br>".join(esc(f"{who}: {txt}")
                            for who, txt in conflicts) + "</p>")
        rows = "".join(
            f"<tr><td>{esc(p['animal'])}</td>"
            f"<td>{esc(p['partner'])}</td>"
            f"<td>{esc(p['kind'])}</td>"
            f"<td>{esc(p.get('set_on') or '—')}</td>"
            f"<td>{esc(p.get('reason') or '—')}</td></tr>"
            for p in programme_pairs)
        sections.append(
            "<h3>Stored pairings — coordinator's list "
            f"({len(programme_pairs)})</h3>"
            + ("<table border='1' cellspacing='0' cellpadding='4'>"
               "<tr><th>Animal</th><th>Partner</th><th>Status</th>"
               "<th>Set</th><th>Reason</th></tr>" + rows + "</table>"
               if programme_pairs else
               "<p><i>No pairings stored — use 'Record pairing' in "
               "the mate matrix or the managed list to record one."
               "</i></p>"))

    def prow(p):
        s, dm = p["s"], p["d"]
        ktxt = "—" if p["k"] is None else f"{p['k']:.4f}"
        band = (f"<span style='color:{bandcol(p['band'])}'>"
                f"{p['band']}</span>" if p["band"] else "—")
        def mdesc(m):
            st = ("no record" if m["norec"] else
                  "living" if m["alive"] else "dead")
            bits = [f"{esc(m['id'])} ({esc(m['loc'])}, {st}"]
            if m.get("withheld"):
                bits.append(", managed")
            elif m["managed"]:
                bits.append(f", {esc(m['managed'])}")
            return "".join(bits) + ")"
        latest = (p["latest"].isoformat()
                  + (f" ({esc(p['latest_id'])})"
                     if p["latest_id"] else "")
                  if p["latest"] else "—")
        loc = ("together at " + esc(s["loc"]) if p["together"]
               else "—" if s["loc"] == dm["loc"]
               else f"{esc(s['loc'])} / {esc(dm['loc'])}")
        return (f"<tr><td>{mdesc(s)}</td><td>{mdesc(dm)}</td>"
                f"<td>{ktxt}</td><td>{band}</td>"
                f"<td>{p['n_off']}</td><td>{latest}</td>"
                f"<td>{loc}</td></tr>")

    pthead = ("<table border='1' cellspacing='0' cellpadding='4'>"
              "<tr><th>Sire</th><th>Dam</th><th>Pair kinship</th>"
              "<th>Band</th><th>Offspring</th><th>Latest</th>"
              "<th>Location(s)</th></tr>")
    cur = [p for p in d["pairs"] if p["current"]]
    hist = [p for p in d["pairs"] if not p["current"]]
    if cur:
        sections.append(
            "<h3>Recorded breeding pairs — both members living "
            f"({len(cur)})</h3>" + pthead
            + "".join(prow(p) for p in cur) + "</table>")
    if hist:
        sections.append(
            "<h3>Historical pairs — a member dead or unrecorded "
            f"({len(hist)})</h3><p><i>Kept for reference — these "
            "pairs cannot breed again but explain the pedigree's "
            "existing relatedness.</i></p>" + pthead
            + "".join(prow(p) for p in hist) + "</table>")
    if not d["pairs"]:
        sections.append("<p>No sire x dam pairings recorded in "
                        "this studbook.</p>")
    if d["blocked"]:
        sections.insert(0, "<p><b style='color:#b03030'>INVALID "
                           "PEDIGREE — inspection only:</b> "
                           + esc("; ".join(res.blocked)) + ".</p>")
    s = (f"{len(d['pairs'])} recorded sire x dam combinations: "
         f"{d['n_current']} with both members still recorded "
         f"living ({d['n_together']} currently housed together).")
    return f"""<html>{_RPT_STYLE}<body style='font-family: Georgia, serif;
max-width: 64em;'>
<h2>Breeding pairs</h2>
<p><i>Prepared {dt.date.today().isoformat()} from
{esc(src)}</i></p>
{''.join(sections)}
<h3>Summary</h3>
<p><b>{esc(s)}</b></p>
<p><small>Kinship derives from the recorded pedigree only.
'Stored pairings' reflect the coordinator's managed list —
recording a pairing here locks both animals out of the
suggestion engines until cleared.</small></p>
</body></html>"""


def breeding_pairs_text(res, programme_pairs=None, conflicts=None,
                        exclude=None, status_notes=None,
                        width: int = 78) -> str:
    """Plain-text version of breeding_pairs_report."""
    import datetime as dt
    import os
    import textwrap
    d = breeding_pairs(res, exclude=exclude,
                       status_notes=status_notes)
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"
    w = lambda s: textwrap.fill(s, width)

    def heading(t):
        return "\n" + t + "\n" + "-" * len(t)

    out = ["BREEDING PAIRS", "==============",
           f"Prepared {dt.date.today().isoformat()} from {src}"]
    if d["blocked"]:
        out.append(w("INVALID PEDIGREE - inspection only: "
                     + "; ".join(res.blocked)))
    if programme_pairs is not None:
        out.append(heading("STORED PAIRINGS - COORDINATOR'S LIST"))
        for c in (conflicts or []):
            out.append(w(f"CONFLICT - {c[0]}: {c[1]}"))
        if not programme_pairs:
            out.append("(none stored)")
        for p in programme_pairs:
            out.append(w(f"{p['animal']} x {p['partner']}  "
                         f"[{p['kind']}]"
                         + (f"  set {p['set_on']}"
                            if p.get("set_on") else "")
                         + (f"  - {p['reason']}"
                            if p.get("reason") else "")))

    def mline(m):
        st = ("no record" if m["norec"] else
              "living" if m["alive"] else "dead")
        return f"{m['id']} ({m['loc']}, {st})"

    for title, rows in (
            ("RECORDED BREEDING PAIRS - BOTH MEMBERS LIVING",
             [p for p in d["pairs"] if p["current"]]),
            ("HISTORICAL PAIRS - A MEMBER DEAD OR UNRECORDED",
             [p for p in d["pairs"] if not p["current"]])):
        if not rows:
            continue
        out.append(heading(f"{title} ({len(rows)})"))
        for p in rows:
            out.append(w(
                f"{mline(p['s'])}  x  {mline(p['d'])}"
                + ("" if p["k"] is None else f"  k={p['k']:.4f}")
                + (f" [{p['band']}]" if p["band"] else "")
                + f"  {p['n_off']} offspring"
                + (f", latest "
                   + p["latest"].isoformat()
                   if p["latest"] else "")
                + ("  - still together" if p["together"] else "")))
    out += [heading("SUMMARY"),
            w(f"{len(d['pairs'])} recorded sire x dam combinations: "
              f"{d['n_current']} with both members still living "
              f"({d['n_together']} currently housed together)."),
            "",
            w("Kinship derives from the recorded pedigree only. "
              "Stored pairings reflect the coordinator's managed "
              "list.")]
    return "\n".join(out)


def _prospect_counts(res, i: int, excl) -> dict:
    """Lean mate_prospects for the survey — counts and best usable
    candidate only, skipping the per-candidate prose so it can run
    once per animal."""
    a = res.animals[int(i)]
    grp = _sex_group(a)
    want = (FEMALE_CODES if grp == "M" else
            MALE_CODES if grp == "F" else set())
    c = dict(rec=0, acc=0, avoid=0, withheld=0, unavail=0,
             total=0, best=None)
    for j in range(len(res.animals)):
        if j == int(i):
            continue
        aj = res.animals[j]
        if aj.dead or aj.death or aj.sex[0] not in want:
            continue
        c["total"] += 1
        if aj.id in excl:
            c["withheld"] += 1
            continue
        elig = _eligibility_notes(res, j)
        soft = [n for n in elig
                if "below the model's" in n
                or "above the model's" in n]
        if len(elig) > len(soft):
            c["unavail"] += 1
            continue
        k = float(res.K[int(i), j])
        if k < K_OK:
            c["rec"] += 1
        elif k < K_MARGINAL:
            c["acc"] += 1
        else:
            c["avoid"] += 1
            continue
        if c["best"] is None or k < c["best"][0] \
                or (k == c["best"][0] and aj.id < c["best"][1]):
            c["best"] = (k, aj.id, int(j))
    return c


def mate_survey(res, exclude=None, status_notes=None) -> dict:
    """Every recorded-living sexed animal's mate field at a glance —
    the batch counterpart of mate_prospects. Per animal: how many
    opposite-sex candidates fall in each verdict band, the best
    usable mate (k < 0.125), and where it is held. Rows with no
    usable candidate form the watchlist — the animals the programme
    can currently do nothing with."""
    notes_map = status_notes or {}
    excl = set(exclude or ())
    rows = []
    for i in range(len(res.animals)):
        a = res.animals[i]
        grp = _sex_group(a)
        if a.dead or a.death or grp is None:
            continue
        c = _prospect_counts(res, i, excl)
        usable = c["rec"] + c["acc"]
        if c["best"] is not None:
            bk, bid, bj = c["best"]
            best = {"id": bid, "k": bk,
                    "loc": _loc_disp(res.animals[bj]) or "—"}
        else:
            best = None
        if not c["total"]:
            flag = "no recorded-living mates"
        elif a.id in excl:
            flag = "withheld — coordinator-managed"
        elif usable == 0 and res.blocked:
            flag = "inspection only"
        elif usable == 0:
            flag = "NO USABLE MATE"
        elif c["rec"] == 0:
            flag = "acceptable only"
        else:
            flag = ""
        rows.append({
            "i": int(i), "id": a.id, "sex": grp,
            "loc": _loc_disp(a) or "—",
            "age": age_years(a),
            "F": float(res.F[i]),
            "managed": notes_map.get(a.id, ""),
            "elig": _eligibility_notes(res, i),
            "best": best, "usable": usable, "flag": flag,
            **{k: c[k] for k in ("total", "rec", "acc", "avoid",
                                 "withheld", "unavail")},
        })
    watch = [r for r in rows
             if r["flag"] == "NO USABLE MATE"]
    return {"rows": rows, "watchlist": watch,
            "blocked": bool(res.blocked),
            "n_excl": len(excl)}


def survey_report(res, exclude=None, status_notes=None) -> str:
    """HTML all-animals mate survey — the 'no usable mate' watchlist
    first, then one line per animal summarising its whole field."""
    import datetime as dt
    import html as _h
    import os
    esc = _h.escape
    d = mate_survey(res, exclude=exclude, status_notes=status_notes)
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"
    cur = pool_stats(res, res.pool_idx if res.pool_idx is not None
                     else res.living_idx)
    sections = []
    if d["blocked"]:
        sections.append("<p><b style='color:#b03030'>INVALID "
                        "PEDIGREE — inspection only:</b> "
                        + esc("; ".join(res.blocked)) + ".</p>")
    if d["watchlist"]:
        rows = "".join(
            f"<tr><td>{esc(r['id'])}</td><td>{r['sex']}</td>"
            f"<td>{esc(r['loc'])}</td>"
            f"<td>{'' if r['age'] is None else f'{r['age']:.1f}'}</td>"
            f"<td>{r['total']}</td><td>{r['avoid']}</td>"
            f"<td>{r['withheld']}</td><td>{r['unavail']}</td>"
            f"<td>{esc('; '.join(r['elig'])) if r['elig'] else '—'}"
            f"</td></tr>"
            for r in d["watchlist"])
        sections.append(
            "<h3 style='color:#b03030'>Watchlist — no usable mate "
            f"({len(d['watchlist'])})</h3>"
            "<p>Every recorded-living candidate for these animals is "
            "either too related (k ≥ 0.125), withheld by the "
            "coordinator's list, or currently unavailable. These are "
            "the animals the programme can do nothing with today — "
            "widening the field (releasing managed statuses, "
            "importing mates) matters more for them than any pairing "
            "choice.</p>"
            "<table border='1' cellspacing='0' cellpadding='4'>"
            "<tr><th>ID</th><th>Sex</th><th>Location</th><th>Age</th>"
            "<th>Mates on record</th><th>Avoid-tier</th>"
            "<th>Withheld</th><th>Unavailable</th>"
            "<th>Own caveats</th></tr>" + rows + "</table>")
    else:
        sections.append("<h3>Watchlist — no usable mate</h3>"
                        "<p><i>None — every living sexed animal has "
                        "at least one usable candidate "
                        "(k &lt; 0.125).</i></p>")

    def srow(r):
        best = (f"{esc(r['best']['id'])} — k "
                f"{r['best']['k']:.4f} ({esc(r['best']['loc'])})"
                if r["best"] else "—")
        flag = (f"<b style='color:#b03030'>{esc(r['flag'])}</b>"
                if r["flag"] == "NO USABLE MATE" else esc(r["flag"]))
        managed = esc(r["managed"]) if r["managed"] else ""
        return (f"<tr><td>{esc(r['id'])}</td><td>{r['sex']}</td>"
                f"<td>{esc(r['loc'])}</td>"
                f"<td>{'' if r['age'] is None else f'{r['age']:.1f}'}"
                f"</td><td>{r['F']:.3f}</td><td>{r['total']}</td>"
                f"<td>{r['rec']}</td><td>{r['acc']}</td>"
                f"<td>{r['avoid']}</td><td>{r['withheld']}</td>"
                f"<td>{r['unavail']}</td><td>{best}</td>"
                f"<td>{flag}{' ' + managed if managed else ''}"
                f"</td></tr>")
    sections.append(
        "<h3>Survey — every living sexed animal "
        f"({len(d['rows'])})</h3>"
        "<table border='1' cellspacing='0' cellpadding='4'>"
        "<tr><th>ID</th><th>Sex</th><th>Location</th><th>Age</th>"
        "<th>F</th><th>Mates</th><th>Recommended</th>"
        "<th>Acceptable</th><th>Avoid</th><th>Withheld</th>"
        "<th>Unavailable</th><th>Best usable mate</th>"
        "<th>Flag</th></tr>"
        + "".join(srow(r) for r in d["rows"]) + "</table>")
    n_ok = sum(1 for r in d["rows"] if not r["flag"])
    s = (f"{len(d['rows'])} living sexed animals surveyed: "
         f"{n_ok} have a recommended mate, "
         f"{sum(1 for r in d['rows'] if r['flag'] == 'acceptable only')} "
         "acceptable-only, "
         f"{len(d['watchlist'])} have no usable mate at all"
         + (f"; {d['n_excl']} coordinator-managed animals are "
            "counted withheld rather than dropped" if d["n_excl"]
            else "") + ".")
    return f"""<html>{_RPT_STYLE}<body style='font-family: Georgia, serif;
max-width: 72em;'>
<h2>Mate survey — the whole collection</h2>
<p><i>Prepared {dt.date.today().isoformat()} from
{esc(src)} &middot; analysis pool {cur['n']} animals</i></p>
{''.join(sections)}
<h3>Summary</h3>
<p><b>{esc(s)}</b></p>
<p><small>Figures derive from the recorded pedigree only; a
'recommended'/'acceptable'/'avoid' cell counts candidates at
kinship &lt; 0.0625 / &lt; 0.125 / ≥ 0.125. Managed-list animals
are counted withheld, never dropped.</small></p>
</body></html>"""


def survey_report_text(res, exclude=None, status_notes=None,
                       width: int = 90) -> str:
    """Plain-text version of survey_report."""
    import datetime as dt
    import os
    import textwrap
    d = mate_survey(res, exclude=exclude, status_notes=status_notes)
    src = os.path.basename(res.sb.path) if res.sb.path else \
        "loaded studbook"
    w = lambda s: textwrap.fill(s, width)

    def heading(t):
        return "\n" + t + "\n" + "-" * len(t)

    out = ["MATE SURVEY - THE WHOLE COLLECTION",
           "=" * 37,
           f"Prepared {dt.date.today().isoformat()} from {src}"]
    if d["blocked"]:
        out.append(w("INVALID PEDIGREE - inspection only: "
                     + "; ".join(res.blocked)))
    if d["watchlist"]:
        out.append(heading(f"WATCHLIST - NO USABLE MATE "
                           f"({len(d['watchlist'])})"))
        out.append(w("Every recorded-living candidate for these "
                     "animals is too related, withheld, or "
                     "unavailable."))
        for r in d["watchlist"]:
            out.append(w(f"{r['id']} ({r['sex']}, {r['loc']}) - "
                         f"{r['total']} mates on record: "
                         f"{r['avoid']} avoid, {r['withheld']} "
                         f"withheld, {r['unavail']} unavailable"
                         + (f"; own caveats: "
                            + "; ".join(r["elig"])
                            if r["elig"] else "")))
    else:
        out += [heading("WATCHLIST - NO USABLE MATE"),
                "(none)"]
    out.append(heading(f"SURVEY - EVERY LIVING SEXED ANIMAL "
                       f"({len(d['rows'])})"))
    for r in d["rows"]:
        best = (f" -> best usable {r['best']['id']} "
                f"k={r['best']['k']:.4f} ({r['best']['loc']})"
                if r["best"] else "")
        out.append(w(
            f"{r['id']} ({r['sex']}, {r['loc']})  F={r['F']:.3f}  "
            f"mates {r['total']}: {r['rec']} rec / {r['acc']} acc / "
            f"{r['avoid']} avoid / {r['withheld']} withheld / "
            f"{r['unavail']} unavail" + best
            + (f"  [{r['flag']}]" if r["flag"] else "")
            + (f"  managed: {r['managed']}" if r["managed"] else "")))
    n_ok = sum(1 for r in d["rows"] if not r["flag"])
    out += [heading("SUMMARY"),
            w(f"{len(d['rows'])} living sexed animals surveyed: "
              f"{n_ok} have a recommended mate, "
              f"{len(d['watchlist'])} have no usable mate at all."),
            "",
            w("Figures derive from the recorded pedigree only; "
              "managed-list animals are counted withheld, never "
              "dropped.")]
    return "\n".join(out)


def pair_transfer_email(res, m: int, f: int) -> tuple:
    """(subject, body) for a transfer-request email about the
    proposed pair — drafted from the same computed facts as the
    pair report. Convention: the dam moves to the sire (RecFile
    convention); if both are co-located the email asks to confirm
    the pairing instead of a move."""
    d = _pair_report_data(res, m, f)
    sm, dm = d["sm"], d["dm"]
    species = (res.sb.meta.get("Common Name")
               or res.sb.meta.get("Scientific Name") or "")
    sloc, dloc = _loc_disp(sm), _loc_disp(dm)
    if sloc and dloc and sloc != dloc:
        mover, frm, to = dm, dloc, sloc
        ask = (f"{mover.id} is currently held at {frm}; the pairing "
               f"would be established by moving {mover.id} to {to} "
               f"(the dam conventionally moves to the sire — "
               f"whichever direction suits both institutions "
               f"works).")
        to_team = frm
    elif sloc and dloc:
        mover, frm, to = None, sloc, sloc
        ask = (f"Both animals are already held at {sloc}, so no "
               "transfer is required — this message is to agree the "
               "pairing and its timing.")
        to_team = sloc
    else:
        mover, frm, to = dm, dloc or "their current institution", \
            sloc or "the partner institution"
        ask = (f"Holdings are not fully recorded for both animals — "
               f"please confirm {dm.id}'s and {sm.id}'s current "
               "locations so the move can be planned.")
        to_team = frm
    subj = (f"Breeding recommendation — {sm.id} x {dm.id}"
            + (f" ({species})" if species else ""))
    lines = [
        f"Dear {to_team} team,", "",
        f"As part of the {species + ' ' if species else ''}breeding "
        "programme review, the following pairing has been assessed "
        "against the studbook pedigree:", "",
        f"  Pair:            {sm.id} (sire, "
        f"{sloc or 'location not recorded'}) x {dm.id} (dam, "
        f"{dloc or 'location not recorded'})",
        f"  Pair kinship:    {d['k']:.4f} — {d['rel']}",
        f"  Assessment:      {d['verdict']} — {d['vreason']}",
    ]
    if d["n_shared"]:
        lines.append(f"  Prior offspring: {d['n_shared']} on "
                     "record for this pair")
    if d["dgd"] is not None:
        lines.append(f"  Pool impact:     one offspring moves gene "
                     f"diversity ~{d['dgd']:+.4f} percentage points")
    lines += ["", ask, "",
              "Could you confirm the animal is available for a move "
              "at this time, and share any health or behaviour "
              "considerations that should feed into the plan? "
              "A provisional timeline can then be agreed between "
              "the two institutions.", "",
              "Many thanks,",
              f"{species + ' ' if species else ''}studbook "
              "coordinator"]
    return subj, "\n".join(lines)


def recfile_rows(res, top=50):
    """Committed pairing-plan rows for PMx's RecFile format:
    [Unique ID;Disposition;New Location;Breeding;With;#offspring;
    Recs Notes]. One row per animal — the best-ranked eligible
    pairing each belongs to (not the ranked candidate list). The dam
    transfers to the sire's institution when locations differ; every
    column derives from that single action so disposition,
    destination, mate and note always agree. Raises on a blocked
    pedigree — an invalid studbook gets no pairing plan."""
    if res.blocked:
        raise ValueError("Analysis blocked — "
                         + "; ".join(res.blocked))
    rows = []
    for k, mk, m, f, n_off in recommendations(
            res, int(top), max_per_animal=1):
        ma, fa = res.animals[m], res.animals[f]
        if fa.location and ma.location \
                and fa.location == ma.location:
            disp, dest = "Breed at current institution", ""
        elif ma.location and fa.location:
            disp, dest = "Transfer to mate", ma.location
        else:
            disp, dest = "Pair — location not fully recorded", ""
        note = pair_explanation(res, m, f).replace("→", "->")
        rows.append([fa.id, disp, dest, "Y", ma.id,
                     str(n_off), note])
    return rows


def k_color(k: float):
    """Heatmap colour for a pair-kinship value (green good -> red bad)."""
    if k < K_OK:
        t = k / K_OK
        return (int(60 + 180 * t), 190, int(60 + 120 * t))
    if k < K_MARGINAL:
        t = (k - K_OK) / (K_MARGINAL - K_OK)
        return (240, int(190 - 90 * t), 60)
    if k < 0.25:
        t = (k - K_MARGINAL) / 0.125
        return (235, int(95 - 45 * t), 45)
    return (210, 30, 30)


def k_color_cb(k: float):
    """Colourblind-safe variant of k_color — Okabe-Ito ramp
    (green -> sky blue -> orange -> vermillion) readable for
    red-green colourblind users."""
    if k < K_OK:
        t = k / K_OK
        return (int(140 * t), int(158 + 57 * t), int(115 + 75 * t))
    if k < K_MARGINAL:
        t = (k - K_OK) / (K_MARGINAL - K_OK)
        return (int(86 + 84 * t), int(180 + 35 * t), int(233 + 12 * t))
    if k < 0.25:
        t = (k - K_MARGINAL) / 0.125
        return (int(230 - 17 * t), int(159 - 65 * t), 0)
    return (160, 45, 25)


def recommendations(res, top=100, max_per_animal=3,
                    fertile_only=False, same_location=False,
                    exclude=None):
    """Enriched candidate-pair rows for the Breeding tab.

    Returns [(k, off_mk, m_idx, f_idx, n_off)] sorted best-first.
    Genetics still lead (kinship, then offspring MK) but proven pairs
    get a bonus so reproductive track record counts, not just pedigree
    math. `fertile_only` restricts both parents to the empirical
    breeding window; `same_location` only pairs animals already at the
    same institution (no transfer needed). ``exclude`` withholds
    coordinator-managed animal IDs from both sides.
    """
    from collections import Counter
    if res.blocked:
        return []  # invalid pedigree — no pairing suggestions
    males, females = sexes(res, fertile_only=fertile_only,
                           exclude=exclude)
    # sterile/contracepted animals never get breeding recommendations
    males = [i for i in males if breeding_eligible(res, i)]
    females = [i for i in females if breeding_eligible(res, i)]
    # count prior offspring per sire/dam pair in one pass
    bred = Counter()
    for a in res.animals:
        if classify_parent(a.sire) == "id" \
                and classify_parent(a.dam) == "id":
            bred[(a.sire, a.dam)] += 1
    pairs = []
    for m in males:
        for f in females:
            if same_location and \
                    res.animals[m].location != res.animals[f].location:
                continue
            k = float(res.K[m, f])
            off_mk = 0.5 * (res.MK[m] + res.MK[f])
            n_off = bred.get((res.animals[m].id, res.animals[f].id), 0)
            # proven-pair bonus: small credit for track record that
            # can reorder within a tier but never promotes a pair
            # across a kinship threshold
            bonus = min(0.03, 0.008 * n_off) if k < K_MARGINAL else 0.0
            floor = 0.0 if k < K_OK else K_OK
            pairs.append((max(k - bonus, floor), k, off_mk, m, f,
                          n_off))
    pairs.sort(key=lambda t: (t[0], t[2]))
    picked, counts = [], Counter()
    for _s, k, mk, m, f, n_off in pairs:
        if counts[m] >= max_per_animal or counts[f] >= max_per_animal:
            continue
        picked.append((k, mk, m, f, n_off))
        counts[m] += 1
        counts[f] += 1
        if len(picked) >= top:
            break
    return picked


# ---------------------------------------------------------------------------
# Optimized breeding plan — population-level mate assignment
# ---------------------------------------------------------------------------
def breeding_plan(res, target=10, max_per_animal=1,
                  fertile_only=False, transfer_penalty=0.005,
                  exclude=None):
    """Population-level breeding plan: choose `target` pairs that
    MINIMIZE total plan cost rather than ranking pairs independently.

    Cost per pair = offspring mean kinship + 3× pair kinship
    (offspring inbreeding) + `transfer_penalty` when the two animals
    sit at different institutions. Pair kinship at or above the
    full-sib/parent–offspring level (≥0.25) is never planned.
    ``exclude`` withholds coordinator-managed animal IDs.

    Method: greedy seeding by cost, then deterministic 2-swap and
    replacement local search to a local optimum — a genuine global
    optimization (assignment) rather than a ranked list with a cap.
    Returns {"pairs": [...], "cost", "cur", "sc", "explain": [...]}.
    """
    if res.blocked:
        return {"pairs": [], "explain": [
            "Withheld — the pedigree is invalid; no plan can be "
            "generated from it."]}
    from collections import Counter
    males, females = sexes(res, fertile_only=fertile_only,
                           exclude=exclude)
    males = [i for i in males if breeding_eligible(res, i)]
    females = [i for i in females if breeding_eligible(res, i)]
    if not males or not females:
        return {"pairs": [], "explain": [
            "No eligible animals on one or both axes — widen the "
            "filters or clear managed-list exclusions."]}

    # ---- cost matrix ------------------------------------------------------
    cost = {}
    for m in males:
        am = res.animals[m]
        for f in females:
            af = res.animals[f]
            k = float(res.K[m, f])
            if k >= 0.25:
                continue                  # never plan full-sib/PO pairs
            off_mk = 0.5 * (float(res.MK[m]) + float(res.MK[f]))
            c = (off_mk + 3.0 * k
                 + (transfer_penalty
                    if (am.location or "") != (af.location or "")
                    else 0.0))
            cost[(m, f)] = (c, k, off_mk)
    if not cost:
        return {"pairs": [], "explain": [
            "Every candidate pair sits at or above the 0.25 kinship "
            "ceiling — no plan can avoid severe inbreeding; this "
            "itself is a critical EEP finding."]}

    # ---- seed: maximum b-matching (cheapest-first augmenting paths) -------
    # Reaching `target` pairs is the primary objective; cost descent is
    # secondary.  A greedy pick order dead-ends (cheapest pairs cap the
    # animals a second feasible pair needs), so the seed is a proper
    # bipartite matching: every male tries cheapest-cost first, and a
    # blocked female can re-match one of her current partners —
    # classic Kuhn augmentation, each animal capped at
    # `max_per_animal` slots and never paired with the same mate twice.
    adjacency = {}
    for m in males:
        adjacency[m] = sorted((f for f in females if (m, f) in cost),
                              key=lambda f: (cost[(m, f)][0],
                                             res.animals[f].id))
    assign = {}                       # f -> [m, ...] (len <= cap)
    for m in males:
        while sum(1 for f in females if m in assign.get(f, ())) \
                < max_per_animal:
            seen = set()

            def try_assign(mm):
                if sum(1 for f in females
                       if mm in assign.get(f, ())) >= max_per_animal:
                    return False
                for f in adjacency[mm]:
                    if f in seen or mm in assign.get(f, ()):
                        continue
                    seen.add(f)
                    slots = assign.setdefault(f, [])
                    if len(slots) < max_per_animal:
                        slots.append(mm)
                        return True
                    for i, m2 in enumerate(slots):
                        if try_assign(m2):
                            slots[i] = mm
                            return True
                return False
            if not try_assign(m):
                break
    matching = [(m, f) for f, ms in assign.items() for m in ms]
    matching.sort(key=lambda p: (cost[p][0],
                                 res.animals[p[0]].id,
                                 res.animals[p[1]].id))
    plan = matching[:target]          # feasibility survives subsetting
    if not plan:
        return {"pairs": [], "explain": [
            "No feasible plan under the animal-use cap."]}
    counts_m, counts_f = Counter(), Counter()
    for m, f in plan:
        counts_m[m] += 1
        counts_f[f] += 1
    plan_set = set(plan)

    def total(pl):
        return sum(cost[p][0] for p in pl)

    # ---- local search: pairwise swap + single replacement -----------------
    for _ in range(200):
        improved = False
        base = total(plan)
        # swap partners between two chosen pairs
        for a_i in range(len(plan)):
            for b_i in range(a_i + 1, len(plan)):
                m1, f1 = plan[a_i]
                m2, f2 = plan[b_i]
                for p1, p2 in (((m1, f2), (m2, f1)),):
                    if p1 not in cost or p2 not in cost:
                        continue
                    new = (base - cost[(m1, f1)][0] - cost[(m2, f2)][0]
                           + cost[p1][0] + cost[p2][0])
                    if new < base - 1e-12:
                        plan[a_i], plan[b_i] = p1, p2
                        plan_set.discard((m1, f1))
                        plan_set.discard((m2, f2))
                        plan_set.update((p1, p2))
                        base, improved = new, True
        # replace a chosen pair with an unused candidate
        if True:
            for a_i in range(len(plan)):
                m1, f1 = plan[a_i]
                for (m2, f2), (c2, _k, _mk) in cost.items():
                    if (m2, f2) in plan_set:
                        continue
                    # feasibility under the per-animal cap
                    cm = counts_m.copy(); cf = counts_f.copy()
                    cm[m1] -= 1; cf[f1] -= 1
                    if cm[m2] >= max_per_animal or \
                            cf[f2] >= max_per_animal:
                        continue
                    new = base - cost[(m1, f1)][0] + c2
                    if new < base - 1e-12:
                        counts_m, counts_f = cm, cf
                        counts_m[m2] += 1; counts_f[f2] += 1
                        plan[a_i] = (m2, f2)
                        plan_set.discard((m1, f1))
                        plan_set.add((m2, f2))
                        base, improved = new, True
                        break
                if improved:
                    break
        if not improved:
            break
    plan.sort(key=lambda p: cost[p][0])

    # ---- projected impact ---------------------------------------------------
    cur = pool_stats(res, res.pool_idx if res.pool_idx is not None
                     else res.living_idx)
    try:
        sc = scenario_stats(res, add_pairs=plan, survival=1.0)
    except Exception:
        sc = None
    juv_rate, juv_eval = juvenile_survival(res)[0:2]
    surv_note = (f"plan impact scored at full survival; the "
                 f"studbook's juvenile-survival rate is "
                 f"{juv_rate:.0%} ({juv_eval} evaluable "
                 "records) — rerun in What-If with that weighting "
                 "for the expected-value version")

    mean_k = sum(cost[p][1] for p in plan) / len(plan)
    mean_mk = sum(cost[p][2] for p in plan) / len(plan)
    n_move = sum(1 for m, f in plan
                 if (res.animals[m].location or "")
                 != (res.animals[f].location or ""))
    lines = []
    if len(plan) < target:
        lines.append(
            f"Only {len(plan)} of {target} requested pairs are "
            "feasible under the per-animal cap, kinship ceiling and "
            "exclusions — widen the filters or raise the cap for "
            "more.")
    lines += [
        f"{len(plan)} pairs chosen to minimize total offspring mean "
        f"kinship plus inbreeding and transfer penalties — mean pair "
        f"kinship {mean_k:.4f}, mean expected offspring MK "
        f"{mean_mk:.4f}.",
        f"{n_move} pair(s) need a transfer; {len(plan) - n_move} "
        "are already co-located.",
    ]
    if sc:
        d = sc["gd"] - cur["gd"]
        lines.append(
            f"Projected pool gene diversity {cur['gd']:.4f} → "
            f"{sc['gd']:.4f} ({_fmt_chg(100 * d, '{:.2f} pp')}): the "
            "plan's effect if every pair breeds once at full "
            "survival — an optimistic bound, not a forecast.")
        if surv_note:
            lines.append(surv_note)
    lines.append(
        "Selection rule: min-cost assignment over eligible pairs "
        "(offspring MK + 3× pair kinship + transfer penalty; kinship "
        "≥0.25 barred). Cost-optimal under this model — genetics "
        "only, not compatibility or holdings.")
    return {"pairs": [(m, f, cost[(m, f)][1], cost[(m, f)][2])
                      for m, f in plan],
            "cost": total(plan), "cur": cur, "sc": sc,
            "n_move": n_move, "explain": lines,
            "blocked": bool(res.blocked)}
# ---------------------------------------------------------------------------
def scenario_explain(res, cur, sc, remove=(), add_pairs=(),
                     survival=1.0, survival_note=""):
    """Plain-English readings of a what-if scenario — one line per
    result metric plus context, so every figure in the table/cards
    arrives with its meaning attached. `cur`/`sc` are pool_stats()
    dicts for the current and hypothetical pools."""
    rm_ids = [res.animals[int(i)].id for i in remove]
    pair_ids = [f"{res.animals[int(m)].id}×{res.animals[int(f)].id}"
                for m, f in add_pairs]
    out = []
    bits = []
    if rm_ids:
        bits.append(f"removing {len(rm_ids)} animal(s): "
                    + ", ".join(rm_ids))
    if pair_ids:
        w = ("" if survival >= 1.0 else
             f" — each weighted at {100 * survival:.0f}%")
        bits.append(f"adding offspring of "
                    + "; ".join(pair_ids) + w)
    if not bits:
        return ["No removals or offspring were added — the "
                "scenario is identical to the current pool."]
    out.append("The scenario tests " + " and ".join(bits) + ".")

    n0, n1 = cur["n"], sc["n"]
    d_n = n1 - n0
    out.append(
        f"Animals in pool {n0:.0f} → {n1:.0f} "
        f"({_fmt_chg(d_n, '{:.1f}')}): "
        + ("just the headcount — says nothing about diversity "
           "on its own." if abs(d_n) > 1e-9 else "unchanged."))
    if not n1:
        out.append("The scenario leaves no surviving population — "
                   "the remaining metrics cannot be computed.")
        return out

    gd0, gd1 = 100 * cur["gd"], 100 * sc["gd"]
    dgd = gd1 - gd0
    if dgd > 0.005:
        gd_tail = "rises — the scenario improves the pool's " \
                  "long-term genetic health."
    elif dgd < -0.005:
        gd_tail = "falls — the scenario erodes the pool's " \
                  "genetic diversity."
    else:
        gd_tail = "is essentially unchanged."
    out.append(
        f"Gene diversity {gd0:.2f}% → {gd1:.2f}% "
        f"({_fmt_chg(dgd, '{:.4f} pp')}): the share of founder "
        f"genetic diversity the pool retains {gd_tail}")
    out.append(
        f"Founder genome equivalents {cur['fge']:.2f} → "
        f"{sc['fge']:.2f} "
        f"({_fmt_chg(sc['fge'] - cur['fge'], '{:.2f}')}): how "
        f"many unrelated founder genomes the pool's diversity "
        f"is worth — more is better.")
    out.append(
        f"Mean inbreeding {cur['mean_f']:.4f} → "
        f"{sc['mean_f']:.4f} "
        f"({_fmt_chg(sc['mean_f'] - cur['mean_f'], '{:.4f}')}): "
        f"average relatedness of pool animals to their own "
        f"ancestors — lower is better.")
    out.append(
        f"Mean kinship {cur['mean_mk']:.4f} → "
        f"{sc['mean_mk']:.4f} "
        f"({_fmt_chg(sc['mean_mk'] - cur['mean_mk'], '{:.4f}')}): "
        f"how related the average pool animal is to the rest "
        f"of the pool — lower means ancestry is spread more "
        f"evenly.")
    if pair_ids:
        note = survival_note or "the survival weighting used"
        out.append(
            f"Offspring are weighted at {100 * survival:.0f}% "
            f"({note}) — expected-value figures, not a guarantee "
            f"that any offspring survives.")
    verdict = ("a small net genetic gain" if dgd > 0.005 else
               "a small net genetic loss" if dgd < -0.005 else
               "roughly neutral for diversity")
    out.append(f"Overall: {verdict} — a projection from the "
               f"recorded pedigree, not a recommendation.")
    return out


def pool_stats(res, living_idx) -> dict:
    """GD%, founder genome equivalents, mean F/MK for an arbitrary set —
    recomputed over the given pool, not averaged from stored values."""
    idx = np.asarray(list(living_idx), dtype=int)
    out = {"n": len(idx)}
    if len(idx) == 0:
        return {**out, "gd": 0.0, "fge": 0.0, "mean_f": 0.0,
                "mean_mk": 0.0, "contrib": np.zeros(len(res.founders))}
    contrib = res.Fmat[idx].mean(axis=0)
    pmk = float(res.K[np.ix_(idx, idx)].mean())
    out.update(gd=max(0.0, 1.0 - pmk),
               fge=1.0 / (2.0 * pmk) if pmk > 0 else 0.0,
               mean_f=float(res.F[idx].mean()),
               mean_mk=pmk,
               contrib=contrib)
    return out


def offspring_contrib(res, sire_i, dam_i):
    """Founder-contribution vector of a hypothetical offspring."""
    return 0.5 * (res.Fmat[sire_i] + res.Fmat[dam_i])


def juvenile_survival(res, breeding_lo=None):
    """Fraction of recorded offspring that survived to first breeding
    age (or to 1yr if no window is estimable) — from the studbook's own
    mortality records. Returns (rate, n_evaluated, n_reached,
    cutoff_years, n_unknown).

    Only evaluable records enter the rate: offspring still younger
    than the cutoff are excluded, as are records that cannot
    establish survival to it — undated deaths (the animal could
    have died before or long after the bound) and lost-to-follow-up
    animals (their recorded 'alive' status is stale). Those are
    counted in n_unknown so callers can disclose them; the rate is
    over evaluable records only."""
    if breeding_lo is None:
        breeding_lo, _ = breeding_window(res)
    cutoff = breeding_lo if breeding_lo else 1.0
    import datetime as dt
    today = dt.date.today()
    reached = 0
    total = 0
    unknown = 0
    for a in res.animals:
        if not a.birth or (classify_parent(a.sire) != "id"
                           and classify_parent(a.dam) != "id"):
            continue                         # founders, not offspring
        age_now = (today - a.birth).days / 365.25
        if a.death:
            # dated death — did it live past the bound?
            total += 1
            if (a.death - a.birth).days / 365.25 >= cutoff:
                reached += 1
        elif a.dead:
            unknown += 1        # dead, no date — can't classify
        elif is_ltf(a):
            unknown += 1        # status unconfirmed — can't establish
        elif age_now >= cutoff:
            reached += 1
            total += 1
        # still young — not yet evaluable, skip
    rate = reached / total if total else 1.0
    return rate, total, reached, cutoff, unknown


def scenario_stats(res, remove=(), add_pairs=(), survival=1.0):
    """Pool stats after removing `remove` indices and adding
    hypothetical offspring per (sire, dam) in `add_pairs`.

    F and MK are recomputed over the hypothetical pool using real
    kinship: offspring k(o,j) = 0.5·(K[sire,j]+K[dam,j]) and
    K[o,o] = 0.5 + 0.5·K[sire,dam] (so F_offspring = K[sire,dam]).

    `survival` (0..1) is the probability each hypothetical offspring
    joins the pool. The model is expected-value throughout: offspring
    are weighted by `survival` in the head-count, the founder
    contribution, and the pool mean F/MK alike — survival=0 adds
    nothing, 1.0 treats offspring as full members, and intermediate
    values report expected (fractional) population statistics."""
    if res.blocked:
        raise ValueError("Analysis blocked — "
                         + "; ".join(res.blocked))
    s = float(survival)
    if not 0.0 <= s <= 1.0:
        raise ValueError(
            f"survival must be a probability in [0, 1] — got {survival}")
    pool = _pool(res)
    keep = [int(i) for i in pool if int(i) not in set(remove)]
    idx = np.asarray(keep, dtype=int)
    extra = [(offspring_contrib(res, m, f), s, m, f)
             for m, f in add_pairs]
    if len(idx) == 0 and (not extra or s == 0.0):
        return {"n": 0, "gd": 0.0, "fge": 0.0, "mean_f": 0.0,
                "mean_mk": 0.0}
    # ---- expected founder contribution (survival-weighted) ---------
    mats = [res.Fmat[idx]] if len(idx) else []
    wts = [np.ones(len(idx))] if len(idx) else []
    for vec, w, _m, _f in extra:
        mats.append(np.asarray(vec).reshape(1, -1))
        wts.append(np.array([w]))
    mat = np.vstack(mats)
    wv = np.concatenate(wts).reshape(-1, 1)
    contrib = ((mat * wv).sum(axis=0) / wv.sum()) if wv.sum() > 0 \
        else np.zeros(len(res.founders))

    # ---- hypothetical pool kinship --------------------------------
    # extended K block over kept members + each added offspring
    n_keep = len(keep)
    n_off = len(extra)
    Kx = np.zeros((n_keep + n_off, n_keep + n_off))
    Kx[:n_keep, :n_keep] = res.K[np.ix_(idx, idx)] if n_keep \
        else np.zeros((0, 0))
    for o, (_v, _w, m, f) in enumerate(extra):
        krow = 0.5 * (res.K[m, idx] + res.K[f, idx]) if n_keep \
            else np.zeros(0)
        Kx[n_keep + o, :n_keep] = krow
        Kx[:n_keep, n_keep + o] = krow
        for o2, (_v2, _w2, m2, f2) in enumerate(extra):
            Kx[n_keep + o, n_keep + o2] = (
                0.5 + 0.5 * res.K[m, f] if o == o2 else
                0.5 * (0.5 * (res.K[m, m2] + res.K[m, f2]) +
                       0.5 * (res.K[f, m2] + res.K[f, f2])))
    # weighted pool mean kinship: kept members weight 1, each
    # hypothetical offspring weights `survival` — consistent with the
    # expected-value model above
    wk = np.ones(n_keep + n_off)
    wk[n_keep:] = s
    denom = float(wk.sum() ** 2)
    pmk = float((wk[:, None] * wk[None, :] * Kx).sum() / denom) \
        if denom > 0 else 0.0
    f_vals = list(res.F[idx]) if n_keep else []
    f_wts = [1.0] * len(f_vals)
    for _v, _w, m, f in extra:
        f_vals.append(float(res.K[m, f]))
        f_wts.append(s)
    mean_f = (float(np.average(f_vals, weights=f_wts))
              if sum(f_wts) > 0 else 0.0)
    n = round(len(idx) + s * n_off, 3)
    return {"n": n,
            "gd": max(0.0, 1.0 - pmk),
            "fge": 1.0 / (2.0 * pmk) if pmk > 0 else 0.0,
            "mean_f": mean_f,
            "mean_mk": pmk,
            "contrib": contrib}


# ---------------------------------------------------------------------------
# Demographics
# ---------------------------------------------------------------------------
def census_trend(res):
    """(years, born_per_year, died_per_year, living_est_per_year).

    Every calendar year in the span is present — a year with no events
    still appears. 'Living' uses an end-of-year convention: an animal
    counts in year y when birth.year <= y and it has no death dated
    on or before y. A dead-flagged animal with no death date counts as
    living until the current year (its exit date is unknowable), the
    same convention that books it into `died` today."""
    import datetime as dt
    today = dt.date.today().year
    ys = {a.birth.year for a in res.animals if a.birth} | \
         {a.death.year for a in res.animals if a.death} | {today}
    for c in getattr(res, "sb", None) and res.sb.census or []:
        ys.add(c["year"])
    if not ys:
        return [], [], [], []
    years = list(range(min(ys), max(ys) + 1))
    born, died, living = [], [], []
    for y in years:
        b = sum(1 for a in res.animals
                if a.birth and a.birth.year == y)
        d = sum(1 for a in res.animals
                if (a.death and a.death.year == y)
                or (a.dead and a.death is None and y == today))
        live = sum(1 for a in res.animals
                   if a.birth and a.birth.year <= y
                   and (a.death is None or a.death.year > y)
                   and not (a.dead and a.death is None and y >= today))
        born.append(b); died.append(d); living.append(live)
    return years, born, died, living


def growth_lambda(res, recent=5):
    """Geometric mean annual growth factor (lambda) over the last
    `recent` calendar years: (N_end / N_start)^(1/n). Returns None
    when the series can't support it."""
    years, _b, _d, living = census_trend(res)
    if len(living) < 2:
        return None
    tail = living[-(recent + 1):]
    if tail[0] <= 0 or tail[-1] <= 0:
        return None
    return float((tail[-1] / tail[0]) ** (1.0 / (len(tail) - 1)))


# ---------------------------------------------------------------------------
# Gene drop (Monte Carlo founder-allele tracking)
# ---------------------------------------------------------------------------
def gene_drop(res, reps=200, seed=42):
    """Simulate Mendelian segregation of founder alleles.

    Each founder starts with two unique allele labels; descendants draw
    one allele at random from each parent. MULT candidates are sampled
    by their stated probabilities; probability mass below 1.0 falls to
    an unknown (untracked) founder side.

    Returns (per_founder_retention, overall): the fraction of each
    founder's two alleles still present in the analysis pool —
    1.0 = both alleles retained, 0.5 = one retained. Returns
    ([], None) when the pedigree failed identity/acyclicity checks —
    simulated allele paths on an invalid pedigree are withheld."""
    if res.blocked:
        return [], None
    rng = np.random.default_rng(seed)
    founders = list(res.founders)
    n_alleles = 2 * len(founders)
    fpos = {fi: k for k, fi in enumerate(founders)}
    order = _topo(res)
    pool = _pool(res)
    results = np.zeros((reps, len(founders)))
    for r in range(reps):
        alleles = np.full((len(res.animals), 2), -1, dtype=np.int64)
        done = np.zeros(len(res.animals), dtype=bool)
        for i in order:
            ps = res.parents_idx[i]
            if not ps[0] and not ps[1]:
                alleles[i] = (2 * fpos[i], 2 * fpos[i] + 1)
                done[i] = True
                continue
            for side, plist in enumerate(ps):
                if not plist:
                    continue                    # unknown founder side
                ws = np.array([w for _p, w in plist], dtype=float)
                tot = float(ws.sum())
                if tot <= 0:
                    continue
                # sample the actual parent by candidate probability;
                # leftover mass -> unknown side (allele untracked)
                p_idx = -1
                if tot >= 0.999:
                    p_idx = int(rng.choice(len(plist), p=ws / tot))
                else:
                    draw = rng.random() * 1.0
                    acc = 0.0
                    for ci, w in enumerate(ws):
                        acc += w
                        if draw <= acc:
                            p_idx = ci
                            break
                if p_idx < 0:
                    continue
                p = plist[p_idx][0]
                if not done[p]:
                    continue      # cycle member — treat as unknown
                alleles[i, side] = alleles[p, rng.integers(0, 2)]
            done[i] = True
        liv = alleles[pool] if pool else np.zeros((0, 2), dtype=np.int64)
        present = np.zeros(n_alleles, dtype=bool)
        if liv.size:
            present[liv[liv >= 0].ravel()] = True
        results[r] = present.reshape(-1, 2).sum(axis=1) / 2.0
    per_founder = results.mean(axis=0)
    return per_founder, float(per_founder.mean()) if len(founders) \
        else 0.0


def _topo(res):
    """Order parents before offspring (reused for gene drop)."""
    return res.topo_order
