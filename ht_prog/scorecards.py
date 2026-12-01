"""Collection scorecards — how each institution is doing at the
paperwork of the programme: return latency, recommendation replies,
reconciliation cleanliness.

Every figure carries its denominator — a collection with no returns
shows 'no returns yet', never an invented 100%. These cards measure
responsiveness, not animal care; the attention item they feed names
the evidence (e.g. '3 consecutive unanswered packs') rather than a
verdict.
"""
from __future__ import annotations

import datetime as dt

from . import model as M
from .store import now_iso

_RESPONSE_DAYS = 30


def _days(a: str, b: str):
    try:
        return (dt.date.fromisoformat(b[:10])
                - dt.date.fromisoformat(a[:10])).days
    except (ValueError, TypeError):
        return None


def scorecard(store, institution: str, today: str = "") -> dict:
    today = today or now_iso()[:10]
    reqs = [r for r in store.update_requests
            if r.institution == institution]
    reqs.sort(key=lambda r: r.issued_at)

    issued = len(reqs)
    sent = sum(1 for r in reqs if r.sent_at)
    submitted = sum(1 for r in reqs if r.state in ("submitted",
                                                 "closed"))
    outstanding = [r for r in reqs if r.state == "issued"]
    overdue = 0
    for r in outstanding:
        base = r.sent_at or r.issued_at
        d = _days(base, today)
        if d is not None and d >= _RESPONSE_DAYS:
            overdue += 1

    lat = [d for d in (_days(r.sent_at or r.issued_at,
                            next((s.received_at for s in
                                  store.submissions
                                  if s.request_id == r.id), ""))
                        for r in reqs if r.state in ("submitted",
                                                     "closed"))
           if d is not None]
    avg_latency = round(sum(lat) / len(lat), 1) if lat else None

    # consecutive unanswered packs, counting back from the latest
    consecutive_unanswered = 0
    for r in reversed(reqs):
        if r.state == "issued":
            consecutive_unanswered += 1
        else:
            break

    # recommendation responses for this institution
    recs_for, answered, awaiting = 0, 0, 0
    for r in store.recommendations:
        for resp in r.responses:
            if resp.institution != institution:
                continue
            if r.decision_state != M.DecState.APPROVED.value:
                continue
            recs_for += 1
            if resp.state == M.RespState.AWAITING.value:
                awaiting += 1
            else:
                answered += 1

    recon = {"accepted": 0, "rejected": 0, "clarified": 0,
             "pending": 0}
    checksum_failures = 0
    unreviewed = 0
    for s in store.submissions:
        req = store.request(s.request_id)
        if req is None or req.institution != institution:
            continue
        if not s.checksum_ok:
            checksum_failures += 1
        for d in store.recon:
            if d.submission_id != s.id:
                continue
            if d.decision in recon:
                recon[d.decision] += 1
            else:
                recon["pending"] += 1
        unreviewed += len(s.answers)

    return {
        "institution": institution,
        "packs_issued": issued,
        "packs_sent": sent,
        "packs_submitted": submitted,
        "packs_outstanding": len(outstanding),
        "packs_overdue": overdue,
        "avg_response_days": avg_latency,
        "response_denominator": len(lat),
        "consecutive_unanswered": consecutive_unanswered,
        "recs_addressed": recs_for,
        "recs_answered": answered,
        "recs_awaiting": awaiting,
        "recon": recon,
        "checksum_failures": checksum_failures,
        "answers_unreviewed": unreviewed,
    }


def all_scorecards(store, sb=None, today: str = "") -> list:
    """One row per institution that has ever been asked — plus any
    holding institution with no history (shown as 'no returns yet')."""
    insts = {r.institution for r in store.update_requests}
    insts |= {resp.institution for r in store.recommendations
              for resp in r.responses}
    if sb is not None:
        insts |= {a.location for a in sb.animals if a.location}
    return [scorecard(store, i, today) for i in sorted(insts)]
