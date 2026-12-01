"""Compare two studbooks record-by-record."""
from __future__ import annotations

from .models import Studbook

DIFF_FIELDS = ["SireID", "DamID", "Sex", "Selected", "Dead", "BirthDate",
               "DeathDate", "Location", "LocalID", "HouseName", "GAN"]


def diff_studbooks(old: Studbook, new: Studbook,
                   extra_fields: list | None = None) -> list[dict]:
    fields = DIFF_FIELDS + [f for f in (extra_fields or [])
                            if f not in DIFF_FIELDS]
    rows = []
    old_ids = set(old.by_id)
    new_ids = set(new.by_id)
    for aid in sorted(new_ids - old_ids):
        rows.append({"id": aid, "status": "Added", "field": "",
                     "old": "", "new": ""})
    for aid in sorted(old_ids - new_ids):
        rows.append({"id": aid, "status": "Removed", "field": "",
                     "old": "", "new": ""})
    for aid in sorted(old_ids & new_ids):
        o, n = old.by_id[aid], new.by_id[aid]
        for f in fields:
            ov, nv = o.display(f), n.display(f)
            if ov != nv:
                rows.append({"id": aid, "status": "Changed", "field": f,
                             "old": ov, "new": nv})
    return rows
