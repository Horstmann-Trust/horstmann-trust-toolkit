"""Irreplaceability / single-point-of-failure scan.

For every animal in the analysis pool: if this individual were lost
tomorrow, what does the population lose?

Two pedigree-derived measures:

- sole-carrier founders — founders whose only living, pool-member
  descendant is this animal (Fmat row positive, every other pool row
  zero). Losing the animal erases that founder's representation
  entirely: `sole_share` is the sum of those founders' contribution
  shares.
- GD delta — gene diversity (1 - mean kinship) with vs without the
  animal. A positive delta means the population is less diverse
  without it; a negative one means the animal is genetically
  'average or surplus' to the pool.

Both are pedigree-derived decision support — they rank which
animals are hardest to replace genetically, they do not prove what a
genome contains. Founder assumptions (unrelated, or the configured
phi) apply to every figure.
"""
from __future__ import annotations

import numpy as np


def _pool(res):
    return [int(i) for i in
            (res.pool_idx if res.pool_idx is not None
             else res.living_idx)]


def insurance_scan(res, top: int = 0) -> list:
    """Ranked rows: {id, location, sex, gd_now, gd_without, gd_delta,
    sole_founders [ids], sole_share, reason}. `top` truncates
    (0 = all). Sorted by sole_share then gd_delta, descending."""
    if res is None or res.blocked:
        return []
    pool = _pool(res)
    if len(pool) < 2 or res.Fmat is None:
        return []

    K = res.K[np.ix_(pool, pool)]
    n = len(pool)
    gd_now = 1.0 - float(K.mean())
    sub = res.Fmat[pool]                      # pool × founders
    fids = [res.animals[fi].id for fi in res.founders]
    carrier_counts = (sub > 0).sum(axis=0)    # founders × 1

    rows = []
    for r, i in enumerate(pool):
        a = res.animals[i]
        keep = np.ones(n, dtype=bool)
        keep[r] = False
        gd_without = 1.0 - float(K[np.ix_(keep, keep)].mean())
        delta = gd_now - gd_without

        sole = [k for k in range(sub.shape[1])
                if sub[r, k] > 0 and carrier_counts[k] == 1]
        sole_share = float(sum(res.contrib[k] for k in sole))
        rare = [k for k in range(sub.shape[1])
                if sub[r, k] > 0 and 1 < carrier_counts[k] <= 3]
        rare_share = float(sum(res.contrib[k] for k in rare))

        if sole:
            reason = ("sole carrier of founder "
                      + ", ".join(fids[k] for k in sole[:4])
                      + ("…" if len(sole) > 4 else "")
                      + " — its loss erases that lineage")
        elif delta > 0.001:
            reason = ("population loses gene diversity without it — "
                      "carries under-represented ancestry")
        elif rare_share > 0:
            reason = ("one of very few carriers of founder "
                      + ", ".join(fids[k] for k in rare[:4]))
        else:
            reason = "genetically well-represented in the pool"
        rows.append({
            "id": a.id, "location": a.location or "",
            "sex": a.sex[1] if a.sex else "",
            "gd_now": gd_now, "gd_without": gd_without,
            "gd_delta": delta,
            "sole_founders": [fids[k] for k in sole],
            "sole_share": sole_share,
            "rare_share": rare_share,
            "reason": reason,
        })
    rows.sort(key=lambda x: (-x["sole_share"], -x["gd_delta"], x["id"]))
    return rows[:top] if top else rows


def irreplaceable(res, min_share: float = 0.005,
                  min_delta: float = 0.002) -> list:
    """Just the animals worth flagging: sole carriers above a small
    share floor, or a meaningful GD loss on removal. `min_share`/
    `min_delta` keep rounding-level noise out of the advisory list."""
    return [r for r in insurance_scan(res)
            if r["sole_share"] >= min_share
            or r["gd_delta"] >= min_delta]
