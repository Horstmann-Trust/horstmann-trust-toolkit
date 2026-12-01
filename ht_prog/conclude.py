"""Plain-English conclusions — reads recorded state and says what
it means in one line each, so the holder doesn't have to assemble
the picture by hand.

Every conclusion is derived only from what's recorded (attention
items, requests, recs, attempts, cached alarms) — never an estimate.
severity: "alert" (act now), "watch" (keep an eye), "ok" (on track).
"""
from __future__ import annotations

import datetime as dt

from . import model as M
from .store import now_iso


def conclusions(store, sb=None, res=None, cycle_id="",
                today="", limit=7) -> list:
    """[{severity, text}] — ordered worst-first, capped at `limit`."""
    today = today or now_iso()[:10]
    out = []
    p = store.programme

    def _days(iso):
        try:
            return (dt.date.fromisoformat(today)
                    - dt.date.fromisoformat(iso[:10])).days
        except (ValueError, TypeError):
            return 0

    if not p.name:
        out.append(("alert",
                    "the programme has no name/facts yet — run "
                    "the setup wizard before anything else"))

    # ---- the year's data ----------------------------------------------
    refreshed = any(e.action == "refresh:apply"
                    for e in store.audit)
    if p.name and store.cycles and not refreshed:
        out.append(("watch",
                    "this year's export hasn't been through the "
                    "annual refresh — the plan may be working off "
                    "last year's data"))

    reqs = [r for r in store.update_requests
            if not cycle_id or r.cycle_id == cycle_id]
    late = [(r, _days(r.sent_at)) for r in reqs
            if r.sent_at and r.state == "issued"]
    late = [(r, d) for r, d in late if d > 0]
    if late:
        r, d = max(late, key=lambda t: t[1])
        others = len(late) - 1
        out.append(("alert",
                    f"{r.institution}'s return is {d} day(s) "
                    f"outstanding" +
                    (f" (plus {others} more collection(s))" if others
                     else "") +
                    " — a chase email is drafted for you in "
                    "Collections → Scorecards"))

    from . import updates as upd
    pend = len(upd.pending_decisions(store))
    if pend:
        out.append(("alert",
                    f"{pend} proposed change(s) from returned data "
                    "still need your accept/reject — nothing is "
                    "applied until you decide"))

    # ---- decisions -----------------------------------------------------
    dec = [r for r in store.recommendations
           if r.decision_state in (M.DecState.DRAFT.value,
                                   M.DecState.IN_REVIEW.value,
                                   M.DecState.CHANGES_REQUESTED.value)]
    if dec:
        out.append(("alert",
                    f"{len(dec)} recommendation(s) are waiting "
                    "for a committee decision — the meeting pack "
                    "lists them all"))
    from . import tracker as trk
    unans = trk.outstanding_responses(store)
    if unans:
        insts = sorted({resp.institution for _, resp in unans})
        out.append(("watch",
                    f"{len(unans)} approved recommendation(s) have "
                    f"no recorded reply from "
                    f"{', '.join(insts[:3])}"
                    + ("…" if len(insts) > 3 else "")))

    # ---- follow-through & targets --------------------------------------
    from . import followthrough as ft
    stalls = ft.stalled(store, today)
    real_stalls = [s for s in stalls if not s["waiting"]]
    if real_stalls:
        s = real_stalls[0]
        out.append(("watch",
                    f"{len(real_stalls)} approved plan(s) went quiet "
                    f"— {s['rec'].id} ({s['rec'].kind}) was approved "
                    f"{s['days']} days ago and nothing's been "
                    "recorded since. Chase it or re-plan it; a "
                    "silent plan is worse than a rejected one"))
    from . import objectives as obj
    for o in obj.evaluate(store, sb, res, today)[:3]:
        if o["status"] == "overdue":
            out.append(("alert",
                        f"programme objective overdue — "
                        f"{o['detail']}"))
        elif o["status"] == "short":
            out.append(("watch",
                        f"programme objective behind — "
                        f"{o['detail']}"))

    # ---- population -----------------------------------------------------
    if res is not None and not res.blocked:
        from ht_gen import insurance
        irrep = insurance.irreplaceable(res)
        attempted = {a.dam_id for a in store.attempts} | \
                    {a.sire_id for a in store.attempts}
        planned = {s.animal_id for s in store.statuses
                   if s.kind in ("paired", "planned pair")}
        unplanned = [r["id"] for r in irrep
                     if r["id"] not in attempted
                     and r["id"] not in planned]
        if unplanned:
            out.append(("watch",
                        f"{len(unplanned)} irreplaceable "
                        "animal(s) have no pairing or attempt "
                        f"recorded ({', '.join(unplanned[:3])}"
                        + ("…" if len(unplanned) > 3 else "")
                        + ") — ask the engine to suggest drafts"))
        try:
            from . import alarms
            chk = alarms.check(store, res)
            for c in chk.get("crossings", [])[:2]:
                out.append(("alert", c["detail"]))
        except Exception:
            pass                       # alarms are advisory only

    # ---- record-keeping --------------------------------------------------
    if store.attempts:
        no_events = sum(1 for a in store.attempts
                        if not a.events)
        if no_events:
            out.append(("watch",
                        f"{no_events} breeding attempt(s) have no "
                        "events recorded — record what actually "
                        "happened so outcomes stay honest"))

    # ---- wrapping up ------------------------------------------------------
    if not out:
        if not store.cycles:
            out.append(("ok",
                        "clean slate — set up the programme, then "
                        "work down the annual loop"))
        else:
            out.append(("ok",
                        "nothing outstanding — the year's loop "
                        "below shows what's next"))
    return [{"severity": s, "text": t}
            for s, t in out[:limit]]
