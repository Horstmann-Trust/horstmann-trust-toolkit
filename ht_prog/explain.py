"""Module B — structured 'Why this recommendation' explanations.

Deterministic explanation data (no AI needed): the same engine
numbers the report/memo/export paths consume, split into the four
sections the spec requires — scientific assessment, practical
assessment, uncertainty, next actions — plus ties and exclusions.

Rules honoured:
- pair comparison, explanation and export share one result object
- an incomplete pedigree warns about ancestry uncertainty, never
  claims animals are 'definitely unrelated' (B02)
- equal-ranked candidates are reported as ties (B03)
- every exclusion names its rule; a missing result explains itself
  rather than showing 0/empty (spec 4.1)
"""
from __future__ import annotations

from . import model as M


def explain_pair(res, store, m: int, f: int) -> dict:
    """Structured explanation for pair (m, f) — indices into res."""
    from ht_gen import planning as pl
    from . import status as mst
    from . import suitability as suit

    excl = mst.excluded_ids(store, "breed") if store else set()
    d = pl._pair_report_data(
        res, m, f, exclude=excl,
        status_notes=(mst.notes(store) if store else None))
    sm, dm = d["sm"], d["dm"]
    practical = suit.pair_status(store, sm.id, dm.id)

    scientific = {
        "pair_kinship": d["k"],
        "kinship_reading": pl.pair_reading(d["k"]),
        "expected_offspring_mk": d["off_mk"],
        "pool_mean_mk": d["mean_mk"],
        "verdict": d["verdict"],
        "reason": d["vreason"],
        "blocked": d["blocked"],
        "gen_paragraph": d["gen_par"],
        "in_pool": {"sire": d["sstat"].get("In analysis pool"),
                    "dam": d["dstat"].get("In analysis pool")},
        "parent_stats": {"sire": d["sstat"], "dam": d["dstat"]},
        "definitions": {
            "pair kinship": "Expected inbreeding (F) of an offspring "
                            "of this pair, from the recorded pedigree.",
            "offspring MK": "The offspring's expected mean kinship to "
                            "the analysis pool — low means the chick "
                            "carries under-represented ancestry.",
            "verdict": "Banding of pair kinship against the "
                           "configured 0.0625 / 0.125 thresholds — a "
                           "ranking aid, not an approval.",
        },
    }

    uncertainty = []
    if d["blocked"]:
        uncertainty.append(
            "The pedigree is invalid — figures are inspection-only "
            "and must not be used for a decision.")
    if d["k"] == 0.0:
        uncertainty.append(
            "Zero kinship means no shared ancestry was found in the "
            "recorded pedigree — it does not prove the pair is "
            "biologically unrelated.")
    for role in ("sire", "dam"):
        if scientific["in_pool"][role] == "no":
            uncertainty.append(
                f"The {role} is outside the analysis pool — its "
                "metrics describe the record, not a live pool member.")
    uncertainty += list(d["caveats"])
    if not practical["assessed"]:
        uncertainty.append(
            "No practical suitability has been assessed for this "
            "pair — compatibility and accommodation are unknown.")

    what_changes = [
        "Resolving unknown or candidate (MULT) parentage could raise "
        "the pair kinship",
        "Identity corrections (duplicate IDs, merged records)",
        "New compatibility or health evidence from the institutions",
        "A confirmed offspring-accommodation shortage",
        "Changed programme objectives or pool selection",
    ]

    # ties among the alternatives tables — same k AND same offspring
    # MK to 4 decimals reads as an equal rank, stated explicitly
    ties = []
    for tbl_key, parent in (("alt_s", sm), ("alt_d", dm)):
        rows = d[tbl_key]
        seen = {}
        for r in rows:
            key = (round(r["k"], 4), round(r["off_mk"], 4))
            seen.setdefault(key, []).append(r["id"])
        ties += [{"for": parent.id, "ids": ids}
                 for key, ids in seen.items() if len(ids) > 1]

    exclusions = []
    for lbl, stats in (("sire", d["sstat"]), ("dam", d["dstat"])):
        elig = stats.get("Breeding eligibility", "")
        if elig and elig != pl.ELIG_OK_TXT:
            exclusions.append({"who": stats.get("Studbook ID", lbl),
                               "rule": elig})
    if store:
        for aid, txt in mst.notes(
                store, [sm.id, dm.id]).items():
            exclusions.append({"who": aid,
                               "rule": f"managed status: {txt}"})
    if d["blocked"]:
        exclusions.append({"who": f"{sm.id} × {dm.id}",
                           "rule": "invalid pedigree — analysis "
                                   "blocked"})

    next_actions = [d["action"]] if d.get("action") else []
    if practical["blocked"]:
        next_actions.append(
            "Resolve the hard suitability restriction before any "
            "approval: " + "; ".join(practical["block_reasons"]))
    if practical["disputed"]:
        next_actions.append(
            "Reconcile the disputed suitability report before "
            "trusting it")

    return {
        "pair": f"{sm.id} × {dm.id}",
        "scientific": scientific,
        "practical": practical,
        "uncertainty": uncertainty,
        "what_could_change": what_changes,
        "ties": ties,
        "exclusions": exclusions,
        "alternatives": {"for_sire": d["alt_s"], "for_dam": d["alt_d"]},
        "next_actions": next_actions,
        "evidence": {"snapshot": "", "engine": "",
                     "note": "Attach a data snapshot when proposing "
                             "this pair — the tracker stores it on "
                             "the recommendation."},
    }


def why_text(expl: dict) -> str:
    """Compact plain-text rendering for the desktop pair pane."""
    s = expl["scientific"]
    lines = [
        f"{expl['pair']} — {s['verdict']}",
        f"Pair kinship {s['pair_kinship']:.4f} "
        f"({s['kinship_reading']}) · offspring MK "
        f"{s['expected_offspring_mk']:.4f}",
        s["reason"],
    ]
    p = expl["practical"]
    lines.append("Practical: " + (
        f"{p['outcome']}" + (" — BLOCKED: "
                             + "; ".join(p["block_reasons"])
                             if p["blocked"] else "")
        if p["assessed"] else "not assessed"))
    if expl["uncertainty"]:
        lines.append("Uncertainty: " + " ".join(expl["uncertainty"]))
    if expl["ties"]:
        for t in expl["ties"]:
            lines.append(f"Tie for {t['for']}: "
                         + ", ".join(t["ids"]) + " rank equally")
    if expl["exclusions"]:
        for x in expl["exclusions"]:
            lines.append(f"Excluded — {x['who']}: {x['rule']}")
    if expl["next_actions"]:
        lines.append("Next: " + " | ".join(expl["next_actions"]))
    return "\n".join(lines)
