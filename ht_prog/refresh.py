"""Annual data-refresh — the coordinator's year-start ritual made
explicit: load the new export, review every difference, apply only
what was accepted.

Reuses ``ht_qc.diff.diff_studbooks`` for comparison semantics and
adds the review/apply layer the diff tab deliberately lacks:

- every row needs an explicit accept/reject before anything applies —
  nothing is auto-accepted
- accepted additions clone the new export's Animal record wholesale
- accepted changes go through ``Animal.set()`` like the recon queue
- animals missing from the new export are NEVER deleted — the row is
  acknowledgement-only (coordinator decides their fate separately)
- a snapshot + audit event is taken before the first mutation, and
  ``data_rev`` bumps once for the whole batch so attention/projection
  caches invalidate together
"""
from __future__ import annotations

import copy

from ht_qc.diff import diff_studbooks

from . import model as M
from .store import now_iso


def classify(old_sb, new_sb) -> list:
    """Diff rows with stable keys + review classes.

    Each row: {key, cls, id, status, field, old, new, default}.
    cls: 'added' | 'changed' | 'missing'. `default` is the suggested
    decision shown to the reviewer — it does not apply anything."""
    out = []
    for r in diff_studbooks(old_sb, new_sb):
        aid = r["id"]
        if r["status"] == "Added":
            out.append({**r, "key": f"add:{aid}", "cls": "added",
                        "detail": "new record in the export",
                        "default": "accept"})
        elif r["status"] == "Removed":
            out.append({**r, "key": f"missing:{aid}",
                        "cls": "missing",
                        "detail": "not in the new export — records "
                                  "are never deleted; accepting "
                                  "acknowledges the discrepancy",
                        "default": "review"})
        else:
            fills = not r["old"]
            out.append({**r, "key": f"change:{aid}:{r['field']}",
                        "cls": "changed",
                        "detail": ("fills a blank field"
                                   if fills else
                                   "old and new disagree — "
                                   "conflicting values"),
                        "default": "accept" if fills else "review"})
    return out


def summary(rows: list) -> dict:
    out = {"added": 0, "changed": 0, "missing": 0,
           "conflicts": 0, "fills": 0}
    for r in rows:
        out[r["cls"]] += 1
        if r["cls"] == "changed":
            if r["old"]:
                out["conflicts"] += 1
            else:
                out["fills"] += 1
    return out


def apply_refresh(store, old_sb, new_sb, rows: list, decisions: dict,
                  *, actor="local", cycle_id="") -> dict:
    """Apply the reviewer's decisions. `decisions` maps row key ->
    'accept'|'reject'; every row must be decided.

    Returns {applied_fields, added_ids, acknowledged_missing,
    rejected, snapshot_id}."""
    undecided = [r["key"] for r in rows
                 if decisions.get(r["key"]) not in ("accept",
                                                    "reject")]
    if undecided:
        raise ValueError(f"{len(undecided)} row(s) still need a "
                         f"decision — every difference must be "
                         "accepted or rejected first")

    snap = store.make_snapshot(
        old_sb, cycle_id,
        label=f"pre-refresh {now_iso()[:10]}")
    store.log(actor, "refresh:start", "studbook", snap.id,
              f"reviewing {len(rows)} difference(s)")

    applied_fields = 0
    added = []
    acknowledged = []
    rejected = 0
    for r in rows:
        if decisions.get(r["key"]) != "accept":
            rejected += 1
            continue
        if r["cls"] == "added":
            src = new_sb.by_id.get(r["id"])
            if src is None:
                continue
            old_sb.animals.append(copy.deepcopy(src))
            added.append(r["id"])
        elif r["cls"] == "changed":
            a = old_sb.by_id.get(r["id"])
            if a is None:
                continue
            before = a.display(r["field"])
            try:
                a.set(r["field"], r["new"])
            except Exception:
                a.set(r["field"], before)
                raise ValueError(
                    f"applying {r['key']} failed — nothing further "
                    "applied; fix the value and retry")
            applied_fields += 1
        elif r["cls"] == "missing":
            acknowledged.append(r["id"])

    if added:
        old_sb.reindex()
    if applied_fields or added:
        store.data_rev += 1
    store.log(actor, "refresh:apply", "studbook", snap.id,
              f"{applied_fields} field(s), {len(added)} added, "
              f"{len(acknowledged)} missing acknowledged, "
              f"{rejected} rejected")
    return {"applied_fields": applied_fields,
            "added_ids": added,
            "acknowledged_missing": acknowledged,
            "rejected": rejected,
            "snapshot_id": snap.id}
