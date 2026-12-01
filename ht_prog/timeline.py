"""Coordinator calendar — a date-sorted view of existing programme
dates. Nothing here invents a schedule: every entry is a field the
coordinator already set (action deadlines, status expiries, return
due-dates, cycle dates, reservations). `named "timeline"` rather than
`calendar` to avoid shadowing the stdlib module."""
from __future__ import annotations

import datetime as dt

from . import model as M
from .store import now_iso

_RESPONSE_DAYS = 30         # matches attention's overdue threshold


def events(store, today: str = "") -> list:
    """[{date, kind, text, ref, overdue}] sorted by date, undated
    sources omitted entirely."""
    today = today or now_iso()[:10]
    out = []

    def put(date, kind, text, ref=""):
        if not date:
            return
        out.append({"date": date[:10], "kind": kind, "text": text,
                    "ref": ref, "overdue": date[:10] < today})

    for r in store.recommendations:
        if r.decision_state in (M.DecState.WITHDRAWN.value,
                                M.DecState.SUPERSEDED.value,
                                M.DecState.REJECTED.value):
            continue
        for a in r.actions:
            if a.status in (M.ImplState.COMPLETED.value,
                            M.ImplState.CANCELLED.value):
                continue
            put(a.deadline, "action deadline",
                f"{a.text} ({r.kind} {r.id}"
                + (f", owner {a.owner}" if a.owner else "") + ")",
                a.id)
        if r.effective_from:
            put(r.effective_from, "recommendation",
                f"{r.kind} {r.id} takes effect", r.id)
        if r.effective_to:
            put(r.effective_to, "recommendation",
                f"{r.kind} {r.id} effective window ends", r.id)

    for s in store.statuses:
        put(s.until, "status expiry",
            f"{s.animal_id} '{s.kind}'"
            + (f" with {s.partner}" if s.partner else "")
            + (f" -> {s.institution}" if s.institution else "")
            + " expires", s.id)

    for req in store.update_requests:
        if req.state != "issued":
            continue
        if req.sent_at:
            try:
                due = (dt.date.fromisoformat(req.sent_at[:10])
                       + dt.timedelta(days=_RESPONSE_DAYS)).isoformat()
            except ValueError:
                continue
            put(due, "return due",
                f"update return due from {req.institution} "
                f"(pack {req.id}, sent {req.sent_at[:10]})", req.id)

    for c in store.cycles:
        if c.status == "archived":
            continue
        put(c.census_date, "cycle", f"{c.name}: census date", c.id)
        put(c.period_start, "cycle", f"{c.name}: period starts", c.id)
        put(c.period_end, "cycle", f"{c.name}: period ends — "
            "issue review pack", c.id)
        for i, rd in enumerate(c.review_dates):
            put(rd, "cycle", f"{c.name}: review #{i + 1}", c.id)

    for rs in store.reservations:
        if rs.state == "cancelled":
            continue
        if rs.date_from:
            unit = store.unit(rs.unit_id)
            label = unit.label if unit else rs.unit_id
            put(rs.date_from, "reservation",
                f"{label}: {'+'.join(rs.animal_ids) or 'booking'} "
                f"({rs.purpose}, {rs.state})", rs.id)

    out.sort(key=lambda e: (e["date"], e["kind"]))
    return out


def upcoming(store, today: str = "", horizon_days: int = 90) -> list:
    """Events inside [today, today + horizon] — the near-term pane."""
    today = today or now_iso()[:10]
    hi = (dt.date.fromisoformat(today)
          + dt.timedelta(days=horizon_days)).isoformat()
    return [e for e in events(store, today)
            if today <= e["date"] <= hi]
