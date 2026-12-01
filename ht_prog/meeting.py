"""Species-committee meeting pack — an agenda assembled from open
attention items, pending decisions and overdue administration, with a
decision-capture template so the meeting's outcomes write straight
back into the tracker (through the existing record-decision UI —
this document does not parse minutes).

Sections:
1. Items needing a DECISION (draft / in-review recommendations)
2. Population & breeding attention
3. Administration: overdue returns, unanswered recommendations,
   institution scorecards
4. Cycle business: upcoming deadlines, review dates
5. Data readiness notes
"""
from __future__ import annotations

from . import model as M
from . import attention as attn
from . import scorecards as sc
from . import timeline
from .store import now_iso

_SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def build_agenda(store, sb=None, res=None, cycle_id: str = "",
                 today: str = "", chair: str = "",
                 attendees: list | None = None,
                 others: list | None = None) -> str:
    """attendees: committee-member names to list; None = every actor
    on the programme, [] = none.  others: extra names recorded
    manually.  chair: free text, defaults to the programme
    coordinator."""
    today = today or now_iso()[:10]
    prog = store.programme
    actors = getattr(prog, "actors", {}) or {}
    if attendees is None:
        attendees = list(actors)
    others = others or []
    chair = chair or getattr(prog, "coordinator", "") or ""

    L = []
    L += [f"# {prog.name or 'EEP'} — species committee agenda",
          f"Generated {today}"
          + (f" · cycle {cycle_id}" if cycle_id else ""), ""]

    # ---- attendance ---------------------------------------------------
    L += [f"**Chair:** {chair or '____'}    "
          f"**Minutes taken by:** ____", "",
          "### Attendance", ""]
    if attendees:
        L.append("Committee members:")
        for name in attendees:
            role = actors.get(name, "")
            L.append(f"- {name}" + (f" ({role})" if role else ""))
        L += ["- ____", ""]     # blank line for walk-ins
    else:
        L += ["Committee members — none recorded on the programme "
              "yet (add actors in Programme setup):",
              "- ____", "- ____", "- ____", ""]
    L += ["Others present: "
          + (", ".join(others) if others else "____"), ""]

    items = sorted(attn.open_items(store, today),
                   key=lambda a: (_SEV_RANK.get(a.severity, 9),
                                  a.queue, a.title))

    # ---- 1. decisions -------------------------------------------------
    pending = [r for r in store.recommendations
               if r.decision_state in (
                   M.DecState.DRAFT.value, M.DecState.IN_REVIEW.value,
                   M.DecState.CHANGES_REQUESTED.value)]
    L += ["## 1. Decisions needed", ""]
    if pending:
        for r in pending:
            L.append(
                f"- {r.id} [{r.decision_state}] {r.kind} "
                f"{', '.join(r.animal_ids) or r.custom_label}"
                + (f" — {r.rationale[:120]}" if r.rationale else ""))
        L += ["", "### Decision capture — record outcomes in the "
              "tracker after the meeting:", ""]
        for r in pending:
            L.append(f"- [ ] {r.id}:  approve / request changes / "
                     f"reject / withdraw   note: ____")
    else:
        L.append("No recommendations awaiting a decision.")
    L.append("")

    # ---- 2/3. attention by queue ---------------------------------------
    for queue, num in ((M.AttnQueue.BREEDING.value, "2"),
                       (M.AttnQueue.ADMIN.value, "3")):
        qs = [a for a in items if a.queue == queue]
        titles = {M.AttnQueue.BREEDING.value:
                  "Population & breeding",
                  M.AttnQueue.ADMIN.value:
                  "Administration & implementation",
                  M.AttnQueue.DATA.value: "Data readiness"}
        L += [f"## {num}. {titles[queue]} ({len(qs)} open)", ""]
        for a in qs:
            L.append(f"- [{a.severity}] {a.title}"
                     + (f" — due {a.due}" if a.due else ""))
        if not qs:
            L.append("Nothing open.")
        L.append("")

    # ---- outstanding responses ----------------------------------------
    from . import tracker as trk
    outstanding = trk.outstanding_responses(store)
    if outstanding:
        L += ["## 3a. Approved recommendations awaiting a reply", ""]
        for r, resp in outstanding:
            L.append(f"- {r.id} ({r.kind}): {resp.institution} "
                     "has not responded")
        L.append("")

    # ---- 4. cycle business ---------------------------------------------
    L += ["## 4. Coming deadlines", ""]
    evs = timeline.upcoming(store, today, horizon_days=120)
    overdue = [e for e in timeline.events(store, today)
               if e["overdue"]]
    for e in evs[:15]:
        L.append(f"- {e['date']} — {e['text']}")
    if not evs:
        L.append("No dated items in the next 120 days.")
    if overdue:
        L += ["", "Overdue:", ""]
        for e in overdue[:10]:
            L.append(f"- {e['date']} — {e['text']}  ⚠")
    L.append("")

    qs = [a for a in items if a.queue == M.AttnQueue.DATA.value]
    L += [f"## 5. Data readiness ({len(qs)} open)", ""]
    for a in qs:
        L.append(f"- [{a.severity}] {a.title}"
                 + (f" — due {a.due}" if a.due else ""))
    if not qs:
        L.append("Nothing open.")
    L.append("")

    # ---- scorecards -----------------------------------------------------
    cards = sc.all_scorecards(store, sb, today)
    active_cards = [c for c in cards if c["packs_issued"]
                    or c["recs_addressed"]]
    if active_cards:
        L += ["## Appendix — collection responsiveness", "",
              "| Collection | packs (sent/submitted) | avg days | "
              "unanswered | recs awaiting |",
              "|---|---|---|---|---|"]
        for c in active_cards:
            L.append(
                f"| {c['institution']} | "
                f"{c['packs_sent']}/{c['packs_submitted']} of "
                f"{c['packs_issued']} | "
                f"{c['avg_response_days'] if c['avg_response_days'] is not None else '—'} | "
                f"{c['consecutive_unanswered']} | "
                f"{c['recs_awaiting']} |")
        L += ["", "Responsiveness only — these figures measure "
              "paperwork, not animal care."]

    L += ["", "---",
          "Generated by the Horstmann Trust Toolkit programme layer. Attention "
          "items and scorecard figures are evidence-backed; "
          "threshold/projection warnings are model-based and depend "
          "on stated assumptions."]
    return "\n".join(L)
