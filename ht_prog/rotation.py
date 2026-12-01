"""Pair-rotation advisories — flag pairs that have done their job.

A pair earns an advisory when it has produced at least the configured
number of offspring (default 5), or when its two members' combined
mean-kinship share of the pool is high enough that more offspring
concentrate the population further. This is advisory only — the
coordinator decides whether to split or rest a pair; the module never
sets a status or blocks a suggestion by itself.
"""
from __future__ import annotations

from . import model as M
from . import status as mst

DEFAULT_OFFSPRING_LIMIT = 5
DEFAULT_MK_FRACTION = 0.10    # pair holds >10% of pool MK mass


def _offspring(sb, sire_id: str, dam_id: str) -> list:
    return [a for a in sb.animals
            if a.sire == sire_id and a.dam == dam_id]


def _descendants(sb, ids: set) -> set:
    """All recorded descendants of the given id set."""
    out = set()
    changed = True
    while changed:
        changed = False
        for a in sb.animals:
            if a.id in out or a.id in ids:
                continue
            if a.sire in ids | out or a.dam in ids | out:
                out.add(a.id)
                changed = True
    return out


def _candidate_pairs(store, sb, res) -> dict:
    """Pairs worth checking: managed pairings, approved BREED recs,
    recorded attempts — keyed (sire, dam) -> {sources}."""
    pairs = {}
    for p in mst.pair_registry(store):
        key = tuple(sorted((p["animal"], p["partner"])))
        pairs.setdefault(key, {"sources": set()})
        pairs[key]["sources"].add(p["kind"])
    for r in store.recommendations:
        if r.kind == M.RecKind.BREED.value and len(r.animal_ids) == 2 \
                and r.decision_state in (M.DecState.APPROVED.value,
                                         M.DecState.IN_REVIEW.value):
            key = tuple(sorted(r.animal_ids))
            pairs.setdefault(key, {"sources": set()})
            pairs[key]["sources"].add("recommendation")
    for t in store.attempts:
        if t.sire_id and t.dam_id:
            key = tuple(sorted((t.sire_id, t.dam_id)))
            pairs.setdefault(key, {"sources": set()})
            pairs[key]["sources"].add("attempt record")
    return pairs


def advisories(store, sb, res=None, *, offspring_limit=None,
               mk_fraction=None) -> list:
    """[{sire, dam, offspring, descendants, reasons, detail}]."""
    if sb is None:
        return []
    lim = offspring_limit
    if lim is None:
        lim = int(store.settings.get("rotation_offspring",
                                     DEFAULT_OFFSPRING_LIMIT))
    frac = mk_fraction
    if frac is None:
        frac = float(store.settings.get("rotation_mk_fraction",
                                        DEFAULT_MK_FRACTION))

    out = []
    mk_share = {}
    if res is not None and res.MK is not None \
            and res.pool_idx is not None and len(res.pool_idx):
        pool_mk = float(res.MK[[int(i) for i in res.pool_idx]].sum())
        for aid, idx in res.index.items():
            mk_share[aid] = (float(res.MK[idx]) / pool_mk
                             if pool_mk else 0.0)

    for (x, y), meta in _candidate_pairs(store, sb, res).items():
        ax, ay = sb.by_id.get(x), sb.by_id.get(y)
        if ax is None or ay is None:
            continue
        if ax.dead or ay.dead:
            continue                       # pair is over anyway
        s_id, d_id = (x, y) if ax.sex[0] in (1,) else (y, x)
        kids = _offspring(sb, s_id, d_id)
        desc = _descendants(sb, {x, y})
        reasons = []
        if len(kids) >= lim:
            reasons.append(
                f"{len(kids)} recorded offspring together "
                f"(rotation threshold {lim})")
        share = mk_share.get(x, 0.0) + mk_share.get(y, 0.0)
        if share >= frac:
            reasons.append(
                f"pair holds ~{share:.0%} of the pool's mean-kinship "
                f"mass (threshold {frac:.0%}) — more offspring "
                "concentrate the population further")
        if not reasons:
            continue
        out.append({
            "sire": s_id, "dam": d_id,
            "location": ax.location or ay.location,
            "offspring": len(kids),
            "living_offspring": sum(1 for k in kids if not k.dead),
            "descendants": len(desc),
            "mk_share": share,
            "sources": sorted(meta["sources"]),
            "reasons": reasons,
            "detail": (
                f"{s_id} × {d_id}: " + "; ".join(reasons)
                + ". Advisory only — consider splitting or resting "
                  "this pair and review alternatives; no status is "
                  "set automatically."),
        })
    out.sort(key=lambda a: (-len(a["reasons"]), -a["offspring"],
                            a["sire"]))
    return out
