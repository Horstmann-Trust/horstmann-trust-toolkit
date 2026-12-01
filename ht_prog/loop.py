"""The coordinator's annual loop as a checklist — one entry per
step, status derived from recorded programme state (never guessed).

Used by the desktop 'Today' tab and the web Programme pane so both
show the same picture of where the year is up to. Each step carries
a semantic ``key`` the UI maps to its own navigation target.
"""
from __future__ import annotations

from . import model as M

# (key, label) — order is the workflow order
STEPS = [
    ("setup",    "Set up the programme"),
    ("refresh",  "Refresh this year's studbook"),
    ("recs",     "Draft and approve recommendations"),
    ("packs",    "Send collections their instructions & packs"),
    ("recon",    "Reconcile the returned data"),
    ("outcomes", "Record breeding outcomes"),
    ("review",   "Export the annual review pack"),
]

DONE, PROGRESS, NOT_STARTED = "done", "in progress", "not started"


def annual_loop(store, cycle_id="") -> list:
    """[{n, key, label, status, hint}] in workflow order."""
    from . import updates as upd
    p = store.programme
    recs = [r for r in store.recommendations
            if not cycle_id or r.cycle_id == cycle_id
            or not r.cycle_id]
    appr = any(r.decision_state == M.DecState.APPROVED.value
               for r in recs)
    drafts = sum(1 for r in recs
                 if r.decision_state != M.DecState.APPROVED.value)
    reqs = [r for r in store.update_requests
            if not cycle_id or r.cycle_id == cycle_id
            or not r.cycle_id]
    n_sent = sum(1 for r in reqs if r.sent_at)
    n_sub = sum(1 for r in reqs if r.state in ("submitted", "closed"))
    pending = len(upd.pending_decisions(store))
    attempts = [a for a in store.attempts
                if not cycle_id or a.cycle_id == cycle_id]
    packs = [x for x in store.packs
             if not cycle_id or x.cycle_id == cycle_id]
    refreshed = any(e.action == "refresh:apply" for e in store.audit)

    stats = [
        (DONE if p.name else NOT_STARTED,
         p.name or "no programme name set"),
        (DONE if refreshed else NOT_STARTED,
         "a refresh has been applied" if refreshed else
         "no refresh applied — run the wizard after loading the "
         "new export"),
        (DONE if appr else PROGRESS if drafts or recs
         else NOT_STARTED,
         f"{len(recs)} recommendation(s)"
         + (f", {drafts} not yet approved" if drafts else "")),
        (DONE if reqs and n_sub == len(reqs)
         else PROGRESS if reqs or n_sent else NOT_STARTED,
         f"{len(reqs)} pack(s): {n_sent} sent, {n_sub} back"),
        (PROGRESS if pending else DONE if n_sub else NOT_STARTED,
         f"{pending} proposed change(s) awaiting your decision"
         if pending else "nothing waiting"),
        (PROGRESS if attempts else NOT_STARTED,
         f"{len(attempts)} attempt(s) recorded this cycle"),
        (DONE if packs else NOT_STARTED,
         f"{len(packs)} pack(s) exported" if packs
         else "no pack exported this cycle"),
    ]
    return [{"n": i, "key": key, "label": label,
             "status": st, "hint": hint}
            for i, ((key, label), (st, hint))
            in enumerate(zip(STEPS, stats), 1)]
