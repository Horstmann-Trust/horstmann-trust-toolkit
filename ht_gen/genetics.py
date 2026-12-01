"""Pedigree genetics: kinship matrix, F, MK, founders, GD%, projections.

Conventions follow PMx / Lacy:
- Unknown / WILD / special-code parents are treated as founders.
- MULT candidate parents contribute probabilistically (prob-weighted
  expected kinship) — the "ProbParents" variant. Missing probability mass
  is assigned to an unknown (founder) parent.
- Kinship k(i,j) is the coefficient of coancestry; F_i = 2*k(i,i) - 1
  equals the kinship between i's parents.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
from collections import Counter

from ht_qc.models import (Studbook, Animal, classify_parent,
                           is_ltf, is_pseudo_id)

MAX_ANIMALS = 5000          # n^2 matrix: 5000 -> ~190 MB float64


@dataclass
class Result:
    sb: Studbook
    animals: list           # animals in matrix order
    index: dict             # id -> matrix index
    K: np.ndarray           # kinship matrix
    F: np.ndarray           # inbreeding coefficient per animal
    MK: np.ndarray          # mean kinship vs the analysis pool
                            # (living + selected, LTF excluded)
    living_idx: np.ndarray  # matrix indices of living animals
    founders: list          # matrix indices treated as founders
    contrib: np.ndarray     # founder contribution to analysis gene pool
    founder_phi: float = 0.0       # assumed pairwise founder kinship
    founder_inbreeding: float = 0.0  # assumed founder F
    pool_idx: np.ndarray = None    # analysis population (living+selected, LTF excluded)
    warnings: list = field(default_factory=list)
    blocked: list = field(default_factory=list)  # invalid-pedigree reasons
                                               # blocking actionable output
    Fmat: np.ndarray = None        # per-animal founder-contribution rows
    parents_idx: list = None       # per-animal weighted parent lists
    topo_order: list = None        # parents-before-offspring ordering

    def kinship(self, id1, id2) -> float:
        return float(self.K[self.index[id1], self.index[id2]])

    def animal(self, i) -> Animal:
        return self.animals[i]


# ---------------------------------------------------------------------------
# Pedigree preparation
# ---------------------------------------------------------------------------
def _parent_index_lists(sb: Studbook, index: dict):
    """For each animal: ([(sire_idx, weight)], [(dam_idx, weight)])."""
    out = []
    for a in sb.animals:
        lists = []
        for pid, cands in ((a.sire, a.sire_candidates),
                           (a.dam, a.dam_candidates)):
            plist = []
            if cands:
                probs = [c.prob for c in cands]
                if all(p is None for p in probs):
                    weights = [1.0 / len(cands)] * len(cands)
                else:
                    # unspecified candidates get no mass; any remainder
                    # below 1.0 is treated as an unknown founder parent
                    weights = [p if p is not None else 0.0
                               for p in probs]
                for c, w in zip(cands, weights):
                    if w > 0 and classify_parent(c.pid) == "id" \
                            and c.pid in index:
                        plist.append((index[c.pid], w))
            elif classify_parent(pid) == "id" and pid in index:
                plist.append((index[pid], 1.0))
            lists.append(plist)
        out.append(lists)
    return out


def _topo_order(sb: Studbook, index: dict):
    """Order so parents precede offspring. Edges come from direct AND
    candidate parentage (MULT candidates must resolve before the
    offspring's kinship is computed). Returns (ordered, n_cycle):
    cycle members are appended last — their forward parents are
    treated as founders — and reported, never silently dropped."""
    children = {i: set() for i in range(len(sb.animals))}
    indeg = [0] * len(sb.animals)
    for a in sb.animals:
        parents = set()
        for pid in (a.sire, a.dam):
            if classify_parent(pid) == "id" and pid in index \
                    and pid != a.id:
                parents.add(index[pid])
        for c in a.sire_candidates + a.dam_candidates:
            if classify_parent(c.pid) == "id" and c.pid in index \
                    and c.pid != a.id:
                parents.add(index[c.pid])
        for p in parents:
            children[p].add(index[a.id])
            indeg[index[a.id]] += 1
    queue = [i for i, d in enumerate(indeg) if d == 0]
    order = []
    placed = set()
    while queue:
        i = queue.pop()
        if i in placed:
            continue
        placed.add(i)
        order.append(i)
        for c in children[i]:
            indeg[c] -= 1
            if indeg[c] == 0:
                queue.append(c)
    leftover = [i for i in range(len(sb.animals)) if i not in placed]
    return order + sorted(leftover), len(leftover)


# ---------------------------------------------------------------------------
# Core computation
# ---------------------------------------------------------------------------
def compute(sb: Studbook, founder_phi: float = 0.0,
            founder_inbreeding: float = 0.0) -> Result:
    """Kinship matrix + per-animal F / MK + founder contributions.

    ``founder_phi`` is the assumed pairwise kinship between distinct
    founders (PMx "related founders" option) — default 0 keeps the
    classic unrelated-founders assumption. ``founder_inbreeding`` is
    the assumed founder inbreeding coefficient. Both propagate
    through the pedigree: an offspring of two φ-related founders is
    itself inbred, and every descendant's kinship to the founders'
    line rises accordingly."""
    warnings = []
    pseudo = sum(1 for a in sb.animals if is_pseudo_id(a.id))
    if pseudo:
        warnings.append(
            f"{pseudo} MULT/GROUP pseudo-record(s) excluded — they are "
            f"parentage constructs, not individuals.")
    n = len(sb.animals) - pseudo
    if n > MAX_ANIMALS:
        raise ValueError(
            f"{n} animals exceeds the {MAX_ANIMALS}-animal matrix "
            f"limit — the kinship matrix would need ~"
            f"{n * n * 8 // 1_000_000} MB. Analyse a selected subset "
            f"instead of silently dropping records.")
    animals = [a for a in sb.animals if not is_pseudo_id(a.id)]
    index = {a.id: i for i, a in enumerate(animals)}

    sub = Studbook(animals=animals, meta=sb.meta,
                   columns=sb.columns, source_format=sb.source_format,
                   path=sb.path, aux_files=sb.aux_files,
                   census=sb.census, mult_defs=sb.mult_defs)
    order, n_cycles = _topo_order(sub, index)
    blocked = []
    if n_cycles:
        warnings.append(
            f"Pedigree cycle(s) detected involving {n_cycles} "
            f"record(s) — parents inside cycles are treated as "
            f"founders; fix the pedigree before trusting results.")
        blocked.append(
            f"pedigree cycle(s) involving {n_cycles} record(s)")
    dup_ids = sorted(i for i, c in
                     Counter(a.id for a in animals).items() if c > 1)
    if dup_ids:
        blocked.append(
            f"duplicate StudbookID(s): {', '.join(dup_ids)} — the "
            f"identity index cannot resolve parents uniquely")

    parents = _parent_index_lists(sub, index)
    pos = {idx: p for p, idx in enumerate(order)}     # matrix row -> topo pos
    ordered = order                                    # compute in topo order

    K = np.zeros((len(ordered), len(ordered)))

    def wsum(row, plist):
        return sum(w * K[row, pi] for pi, w in plist)

    # founders by the *unfiltered* parent list — an animal whose
    # parents only sort after it (cycle) is not a true founder
    is_found = [not p[0] and not p[1] for p in parents]
    for i in ordered:
        sires, dams = parents[i]
        sires = [(p, w) for p, w in sires if pos.get(p, 1e9) < pos[i]]
        dams = [(p, w) for p, w in dams if pos.get(p, 1e9) < pos[i]]
        for j in ordered[:pos[i]]:
            if is_found[i]:
                if founder_phi and is_found[j]:
                    kij = founder_phi          # related founders
                elif founder_phi:
                    # founder vs descendant of other founders:
                    # f(i,j) = 0.5·(f(i, sire_j) + f(i, dam_j)) —
                    # j's parents precede j, so both columns are
                    # already written on this row
                    sj, dj = parents[j]
                    kij = 0.5 * (wsum(i, sj) + wsum(i, dj))
                else:
                    kij = 0.0
            else:
                kij = 0.5 * (wsum(j, sires) + wsum(j, dams))
            K[i, j] = K[j, i] = kij
        if is_found[i]:
            K[i, i] = 0.5 + 0.5 * founder_inbreeding
        else:
            fsd = sum(ws * wd * K[ps, pd]
                      for ps, ws in sires for pd, wd in dams)
            K[i, i] = 0.5 + 0.5 * fsd

    F = np.array([2.0 * K[i, i] - 1.0 for i in range(len(ordered))])
    F = np.clip(F, 0.0, 1.0)

    if founder_phi or founder_inbreeding:
        warnings.append(
            "Founder assumption in force: founders treated as "
            f"pairwise-related at kinship φ={founder_phi:.3f} and "
            f"inbred at F={founder_inbreeding:.3f} — all kinship, "
            "inbreeding, MK, GD and FGE figures carry this "
            "assumption (the default treats founders as unrelated "
            "and non-inbred).")

    living_idx = np.array(
        [i for i in ordered
         if not animals[i].dead and not animals[i].death
         and not is_ltf(animals[i])], dtype=int)
    # Analysis population = GenSelected records that are alive and not
    # lost to follow-up. Falls back to the living set when nothing is
    # selected, never to dead records.
    pool_idx = np.array([i for i in living_idx if animals[i].selected],
                        dtype=int)
    if len(pool_idx) == 0:
        if len(living_idx):
            warnings.append(
                "No living animals are GenSelected — pool metrics use "
                "the living set instead.")
            pool_idx = living_idx
        else:
            warnings.append("No living, selected animals — population "
                            "metrics are undefined for an empty pool.")
    MK = K[:, pool_idx].mean(axis=1) if len(pool_idx) \
        else np.zeros(len(ordered))

    # ---- founder contribution vectors -------------------------------
    founders = [i for i in ordered
                if not parents[i][0] and not parents[i][1]]
    Fmat = np.zeros((len(ordered), len(founders)))
    fpos = {fi: k for k, fi in enumerate(founders)}
    for i in ordered:
        sires, dams = parents[i]
        if not sires and not dams:
            Fmat[i, fpos[i]] = 1.0
            continue
        for plist in (sires, dams):
            if not plist:
                continue  # unknown parent side -> 0 contribution mass
            for pi, w in plist:
                Fmat[i] += 0.5 * w * Fmat[pi]
    contrib = Fmat[pool_idx].mean(axis=0) if len(pool_idx) \
        else np.zeros(len(founders))

    return Result(sb=sub, animals=animals, index=index, K=K, F=F, MK=MK,
                  living_idx=living_idx, founders=founders,
                  contrib=contrib, pool_idx=pool_idx,
                  warnings=warnings, blocked=blocked, Fmat=Fmat,
                  parents_idx=parents, topo_order=ordered,
                  founder_phi=founder_phi,
                  founder_inbreeding=founder_inbreeding)


# ---------------------------------------------------------------------------
# Population metrics
# ---------------------------------------------------------------------------
def pool_mean_kinship(res: Result) -> float | None:
    """Mean of the kinship submatrix over the analysis pool — the
    quantity PMx's kinship GD and FGE derive from. None if empty."""
    pool = res.pool_idx if res.pool_idx is not None else res.living_idx
    if pool is None or len(pool) == 0:
        return None
    return float(res.K[np.ix_(pool, pool)].mean())


def gene_diversity(res: Result) -> float | None:
    """Kinship GD = 1 - population mean kinship (PMx convention)."""
    pmk = pool_mean_kinship(res)
    return 1.0 - pmk if pmk is not None else None


def founder_genome_equivalents(res: Result) -> float | None:
    """FGE = 1 / (2 · population mean kinship)."""
    pmk = pool_mean_kinship(res)
    return 1.0 / (2.0 * pmk) if pmk else None


def population_metrics(res: Result) -> list[tuple[str, str]]:
    n = len(res.animals)
    liv = res.living_idx
    pool = res.pool_idx if res.pool_idx is not None else liv
    c = res.contrib
    s2 = float((c ** 2).sum())
    pmk = pool_mean_kinship(res)
    def wild_origin(i):
        a = res.animals[i]
        return (classify_parent(a.sire) == "wild"
                or classify_parent(a.dam) == "wild"
                or "wild" in (a.extras.get("BirthType") or "").lower())
    wild_founders = sum(1 for i in res.founders if wild_origin(i))
    n_ltf = sum(1 for a in res.animals
                if is_ltf(a) and not a.dead and not a.death)
    return [
        ("Animals (records / living excl. LTF / "
         "analysis pool)",
         f"{n} / {len(liv)} / {len(pool)}"),
        ("Lost to follow-up (recorded alive, "
         "excluded from living & pool)", str(n_ltf)),
        ("Founders (wild + unknown parents)", str(len(res.founders))),
        ("   of which wild-caught "
         "(incl. ZIMS birth type)", str(wild_founders)),
        ("Gene diversity retained (1 − mean pool kinship)",
         f"{100.0 * gene_diversity(res):.1f}%"
         if pmk is not None else "-"),
        ("Founder genome equivalents (1/2·meanMK)",
         f"{founder_genome_equivalents(res):.1f}"
         if pmk is not None else "-"),
        ("Founder representation balance (1/Σc²)",
         f"{1.0 / s2:.1f}" if s2 > 0 else "-"),
        ("Mean inbreeding F (pool)", f"{res.F[pool].mean():.4f}"
         if len(pool) else "-"),
        ("Max inbreeding F", f"{res.F.max():.3f}"),
        ("Mean kinship (pool)", f"{res.MK[pool].mean():.4f}"
         if len(pool) else "-"),
        ("Effective size Ne (sex ratio)", f"{ne_sex_ratio(res):.1f}"),
        ("Founders represented in pool",
         f"{100.0 * allelic_retention(res):.1f}%"
         if res.founders else "-"),
        ("Founders recorded alive",
         f"{sum(1 for i in res.founders if i in set(liv))}"
         if res.founders else "-"),
    ]


def ne_inbreeding(res: Result) -> float:
    """1/(2·mean MK) over the analysis pool — this is the founder
    genome-equivalents figure, not a true inbreeding-rate Ne."""
    return founder_genome_equivalents(res) or 0.0


def allelic_retention(res: Result) -> float:
    """Fraction of founders still represented in the pool (any
    descendant contributing) — founder representation, NOT the
    fraction of founder alleles retained (see gene_drop for that)."""
    if not res.founders:
        return 0.0
    return float((res.contrib > 0).mean())


def _sexcode(res, i):
    return res.animals[i].sex[0]


def _pool(res) -> list:
    """The analysis population indices (pool_idx falls back to living)."""
    idx = res.pool_idx if res.pool_idx is not None else res.living_idx
    return [int(i) for i in idx] if idx is not None else []


def ne_sex_ratio(res: Result) -> float:
    """Idealized Ne = 4 Nm Nf / (Nm + Nf) over living breeders in the
    analysis pool."""
    bred = set()
    for a in res.animals:
        for pid in (a.sire, a.dam):
            if pid in res.index:
                bred.add(res.index[pid])
    liv = set(_pool(res))
    males = sum(1 for i in bred & liv
                if _sexcode(res, i) in (1, 2, 6))
    females = sum(1 for i in bred & liv
                  if _sexcode(res, i) in (0, 3, 7))
    return 4.0 * males * females / (males + females) \
        if males and females else 0.0


def generation_time(res: Result) -> float:
    """Median parent age (years) at offspring birth."""
    ages = []
    for a in res.animals:
        if not a.birth:
            continue
        for pid in (a.sire, a.dam):
            p = res.sb.by_id.get(pid)
            if p and p.birth:
                ages.append((a.birth - p.birth).days / 365.25)
    return float(np.median(ages)) if ages else 1.0


# ---------------------------------------------------------------------------
# Candidate breeding pairs
# ---------------------------------------------------------------------------
def candidate_pairs(res: Result, top: int = 100,
                    max_per_animal: int = 3):
    """Rank living fertile male x female pairs.

    Score favours low expected-offspring inbreeding (pair kinship) and
    low parental mean kinship (under-represented lineages) — the same
    logic PMx's MateRx module uses for recommendations.

    max_per_animal spreads recommendations across the population —
    without it, tied scores can put a single sire in every row.

    Returns nothing when the pedigree failed identity/acyclicity
    checks (res.blocked) — pairing suggestions computed on an invalid
    pedigree are withheld rather than presented as usable.
    """
    if res.blocked:
        return []
    liv = set(_pool(res))
    males = [i for i in liv if _sexcode(res, i) in (1,)]
    females = [i for i in liv if _sexcode(res, i) in (0,)]
    pairs = []
    for m in males:
        for f in females:
            k = float(res.K[m, f])
            mk = 0.5 * (res.MK[m] + res.MK[f])
            pairs.append((k, mk, m, f))
    pairs.sort(key=lambda t: (t[0], t[1]))
    # de-duplicate *individuals* first: rank each animal by its own MK so
    # the spread is deterministic rather than pair-order luck
    picked, counts = [], Counter()
    pool = pairs if max_per_animal else pairs[:top]
    for k, mk, m, f in pool:
        if counts[m] >= max_per_animal or counts[f] >= max_per_animal:
            continue
        picked.append((k, mk, m, f))
        counts[m] += 1
        counts[f] += 1
        if len(picked) >= top:
            break
    return picked


# ---------------------------------------------------------------------------
# Gene-diversity projection
# ---------------------------------------------------------------------------
def project_gd(res: Result, ne: float, years: int = 50,
               step: int = 5, gen_years: float | None = None,
               ) -> list[tuple[int, float]]:
    """GD(t) = GD0 * (1 - 1/(2Ne))^(t/G) — drift-only projection where
    t is calendar years and G is the mean generation length in years.
    `1/(2Ne)` is a per-generation loss, so raw years are converted to
    generations; G defaults to the pedigree's observed generation
    time. This is a constant-Ne approximation, not an age-structured
    forecast. Returns [] when the pedigree failed identity/acyclicity
    checks — a projection on an invalid pedigree is withheld."""
    if res.blocked:
        return []
    gd0 = gene_diversity(res) or 0.0
    G = gen_years or generation_time(res)
    if not G or G <= 0:
        G = 1.0
    decay = (1.0 - 1.0 / (2.0 * ne)) if ne > 0 else 0.0
    return [(t, 100.0 * gd0 * (decay ** (t / G)))
            for t in range(0, years + 1, step)]


# ---------------------------------------------------------------------------
# Kinship-based anomaly flags
# ---------------------------------------------------------------------------
def anomaly_flags(res: Result) -> list[tuple]:
    """[(severity, ids, message)] — genetics-driven red flags.

    Note: records with identical declared parents always have identical
    expected kinship, so "duplicate entry" can't be detected genetically
    (a dup and a true sibling look the same). What CAN be detected:
    extreme inbreeding and pseudo-founders dominating the gene pool.
    """
    # Each category is emitted worst-first (highest F / highest gene-pool
    # share) so consumers can present them in rank order.
    inbreeding = []
    for i, f in enumerate(res.F):
        a = res.animals[i]
        if f >= 0.5:
            inbreeding.append((f, ("error", (a.id,),
                          f"Inbreeding F = {f:.3f} — extreme; check for a "
                          f"pedigree loop or mis-assigned parent")))
        elif f >= 0.25:
            inbreeding.append((f, ("warn", (a.id,),
                          f"Inbreeding F = {f:.3f} — high (full-sib or "
                          f"parent-offspring level); verify parents are "
                          f"recorded correctly")))
        elif f >= 0.125:
            inbreeding.append((f, ("info", (a.id,),
                          f"Inbreeding F = {f:.3f} — moderate (half-sib "
                          f"level)")))
    founders = []
    for k, fi in enumerate(res.founders):
        a = res.animals[fi]
        wild = classify_parent(a.sire) == "wild" \
            and classify_parent(a.dam) == "wild"
        pct = 100 * res.contrib[k]
        if not wild and pct > 10:
            founders.append((pct, ("warn", (a.id,),
                          f"Unknown-parent record contributes "
                          f"{pct:.1f}% of the living gene "
                          f"pool — verify it's a genuine distinct founder "
                          f"and not a mislinked captive-born record "
                          f"(pseudo-founders silently inflate PMx's "
                          f"founder statistics)")))
        elif not wild and pct > 5:
            founders.append((pct, ("info", (a.id,),
                          f"Unknown-parent record contributes "
                          f"{pct:.1f}% of the living gene pool — worth "
                          f"checking the parentage is truly unknown")))
        elif wild and pct > 3 * (100 / max(1, len(res.founders))):
            founders.append((pct, ("info", (a.id,),
                          f"Wild-caught founder contributes {pct:.1f}% "
                          f"of the living gene pool — over 3× the equal "
                          f"share, heavily over-represented lineage")))
    rank = lambda t: t[0]
    return ([f for _, f in sorted(inbreeding, key=rank, reverse=True)]
            + [f for _, f in sorted(founders, key=rank, reverse=True)])
