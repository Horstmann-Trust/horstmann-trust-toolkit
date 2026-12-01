"""Follow-through — recommendations the committee approved that
never actually happened.

PMx plans one year; EEP plans die quietly across years: a pairing
is approved, the email goes out, and nothing is ever recorded
again. This module finds them: approved recommendations still in
a non-terminal implementation state, split into 'still waiting
for a reply' and 'replied, but nothing happened since'.
"""
from __future__ import annotations

import datetime as dt

from . import model as M
from .store import now_iso

_OPEN_IMPL = {M.ImplState.NOT_STARTED.value,
              M.ImplState.IN_PROGRESS.value,
              M.ImplState.ON_HOLD.value}


def approved_on(rec: M.Recommendation) -> str:
    """ISO date of the most recent approval revision ('' if none)."""
    for h in reversed(rec.history):
        if h.decision_state == M.DecState.APPROVED.value:
            return (h.decided_at or "")[:10]
    return (rec.updated or "")[:10]


def stalled(store, today: str = "", min_age_days: int = 90) -> list:
    """[{rec, days, waiting}] — approved recs not yet implemented
    and older than `min_age_days`. `waiting` = institutions that
    still haven't replied (they can't act on what they never saw);
    recs with replies but no recorded progress are the true stalls."""
    today = today or now_iso()[:10]
    out = []
    for r in store.recommendations:
        if r.decision_state != M.DecState.APPROVED.value:
            continue
        if r.impl_state not in _OPEN_IMPL:
            continue
        on = approved_on(r)
        try:
            days = (dt.date.fromisoformat(today)
                    - dt.date.fromisoformat(on)).days
        except (ValueError, TypeError):
            days = 0
        if days < min_age_days:
            continue
        waiting = [x.institution for x in r.responses
                   if x.state == M.RespState.AWAITING.value]
        out.append({"rec": r, "days": days, "approved": on,
                    "waiting": waiting})
    out.sort(key=lambda x: -x["days"])
    return out
