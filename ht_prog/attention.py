"""Module A — attention dashboard rules.

evaluate() regenerates the open-item set from live evidence:
- items are keyed (rule + subjects) so re-evaluation deduplicates
  and never recreates a dismissed item while its underlying evidence
  is unchanged
- resolving happens when the evidence disappears; a resolved item
  stays in history
- acknowledging an item changes workflow state only — a calculation
  blocker stays a blocker (A02)
- three queues: data readiness / population & breeding /
  administration & implementation
"""
from __future__ import annotations

import datetime as dt

from . import model as M
from .store import now_iso

_SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _upsert(store, key: str, queue: str, severity: str, title: str,
            detail: str, rule: str, *, animal_ids=(), institution="",
            owner="", due="", data_rev=0) -> M.AttentionItem:
    it = store.attention_item(key)
    if it is None:
        it = M.AttentionItem(
            id=store.new_id("att"), key=key, queue=queue,
            severity=severity, title=title, detail=detail, rule=rule,
            animal_ids=list(animal_ids), institution=institution,
            owner=owner, due=due, status=M.AttnStatus.OPEN.value,
            created=now_iso(), updated=now_iso(), evidence_rev=data_rev,
            history=[f"{now_iso()} raised by {rule}"])
        store.attention.append(it)
        return it
    # existing item: refresh evidence but respect workflow state
    if it.status == M.AttnStatus.RESOLVED.value:
        # regenerate only when the underlying evidence changed (the
        # data revision moved since it was resolved)
        if it.evidence_rev != data_rev:
            it.status = M.AttnStatus.OPEN.value
            it.resolved_reason = ""
            it.history.append(
                f"{now_iso()} reopened — evidence changed")
    if it.status == M.AttnStatus.SNOOZED.value and it.snooze_until \
            and it.snooze_until >= now_iso()[:10]:
        return it                                   # stays asleep
    if it.status == M.AttnStatus.SNOOZED.value:
        it.status = M.AttnStatus.OPEN.value         # snooze elapsed
        it.history.append(f"{now_iso()} snooze elapsed")
    it.title, it.detail = title, detail
    it.animal_ids = list(animal_ids)
    it.evidence_rev = data_rev
    it.updated = now_iso()
    return it


def evaluate(store, sb, res=None, issues=(), today: str = "") -> int:
    """Re-run every rule against current evidence. Returns the count
    of open items after evaluation.

    Evidence sources:
    - engine blockers (res.blocked) and QC Error issues   -> DATA
    - stale/disputed suitability, ageing breeders, breeding
      recommendations without offspring accommodation          -> BREEDING
    - outstanding institution replies, overdue actions, unsubmitted
      update returns                                              -> ADMIN
    """
    from . import suitability as suit
    from . import tracker as trk
    today = today or now_iso()[:10]
    seen = set()

    def touch(key, q, sev, title, detail, rule, **kw):
        seen.add(key)
        return _upsert(store, key, q, sev, title, detail, rule,
                       data_rev=store.data_rev, **kw)

    # ---- data readiness -------------------------------------------------
    if res is not None and res.blocked:
        touch("blocker:pedigree", M.AttnQueue.DATA.value, "critical",
              "Analysis blocked — invalid pedigree",
              "; ".join(res.blocked) + ". Fix the records in "
              "Studbook QC, then re-run the analysis. Pairing "
              "suggestions stay withheld while this is open.",
              "engine:blocked")
    if issues:
        from collections import Counter
        by_rule = Counter(i.rule for i in issues
                          if i.level.name == "ERROR")
        for rule, n in by_rule.items():
            ids = [i.animal_id for i in issues
                   if i.rule == rule][:8]
            touch(f"qcerr:{rule}", M.AttnQueue.DATA.value, "high",
                  f"{n} record-level error(s) — {rule}",
                  f"Rule '{rule}' flags {n} records (e.g. "
                  f"{', '.join(ids)}). Resolve in the Clean/Validate "
                  f"tabs before relying on recommendations.",
                  f"qc:{rule}", animal_ids=ids)

    # ---- population & breeding ------------------------------------------
    missing = store.programme.assumptions.missing()
    if missing:
        touch("assumptions:unset", M.AttnQueue.BREEDING.value, "high",
              "Species assumptions not configured",
              "Unset: " + ", ".join(missing) + ". Age-window and "
              "planning checks that need them are withheld until "
              "set on the Programme tab.",
              "config:assumptions")

    asm = store.programme.assumptions
    if res is not None and asm.breeding_age_hi is not None:
        # ageing animals: inside the pool, fertile, approaching the
        # configured upper breeding-age bound
        from ht_gen import planning as pl
        hi = asm.breeding_age_hi
        warn_from = hi * 0.8
        names = []
        for i in (res.pool_idx if res.pool_idx is not None else []):
            a = res.animals[int(i)]
            age = pl.age_years(a)
            if age is not None and warn_from <= age <= hi \
                    and pl.breeding_eligible(res, int(i)):
                names.append(f"{a.id} (~{age:.0f}y)")
        if names:
            touch("ageing:window", M.AttnQueue.BREEDING.value,
                  "medium",
                  f"{len(names)} animal(s) nearing the configured "
                  f"breeding-age bound",
                  "Inside the configured "
                  f"{asm.breeding_age_lo:g}–{hi:g}y window but past "
                  f"80% of it: {', '.join(names[:10])}. Review their "
                  "breeding priority — opportunities are limited.",
                  "breeding:ageing", animal_ids=[
                      n.split(" ")[0] for n in names])

    for a in suit.unresolved(store):
        ids = a.subject_ids
        touch(f"suit:{a.id}", M.AttnQueue.BREEDING.value,
              "high" if a.hard_block else "medium",
              f"Suitability needs review — {a.field} on "
              f"{'/'.join(ids)}",
              f"Outcome '{a.outcome}' is {a.confirmation}"
              + (" — hard restriction blocks approval"
                 if a.hard_block else "") + ".",
              "suitability:unresolved", animal_ids=ids)

    if res is not None:
        for r in store.recommendations:
            if r.kind != M.RecKind.BREED.value or \
                    r.decision_state not in (
                        M.DecState.APPROVED.value,
                        M.DecState.IN_REVIEW.value):
                continue
            if len(r.animal_ids) < 2:
                continue
            hold = next((a for a in store.assessments
                         if "offspring accommodation" == a.field
                         and a.outcome == M.SuitOutcome.SUITABLE.value
                         and a.confirmation
                         == M.Confirm.CONFIRMED.value
                         and set(a.subject_ids)
                         & set(r.animal_ids)), None)
            if hold is None:
                touch(f"space:rec:{r.id}", M.AttnQueue.BREEDING.value,
                      "medium",
                      f"Breeding {r.id} lacks confirmed offspring "
                      f"accommodation",
                      "Record an 'offspring accommodation' suitability "
                      "assessment (or a space reservation) before "
                      "implementation.", "breeding:no-space",
                      animal_ids=r.animal_ids)
            # evidence staleness
            snap = store.snapshot(r.snapshot_id)
            cur_hash = store.studbook_hash(res.sb) if res.sb else ""
            if snap and cur_hash and snap.source_hash != cur_hash:
                touch(f"stale:rec:{r.id}", M.AttnQueue.BREEDING.value,
                      "medium",
                      f"{r.id} evidence predates the current data",
                      "The dataset changed since this recommendation's "
                      "evidence snapshot. Re-check the pair before "
                      "proceeding; approved items keep their original "
                      "evidence.", "rec:stale",
                      animal_ids=r.animal_ids)

    # ---- managed statuses (the coordinator's animal list) ----------------
    from . import status as mst
    sb_ids = {a.id for a in sb.animals} if sb is not None else set()
    for s in mst.expiring(store, today):
        overdue = s.until < today
        touch(f"mstatus:exp:{s.id}", M.AttnQueue.BREEDING.value,
              "medium" if overdue else "low",
              f"{'Expired' if overdue else 'Expiring'} managed status "
              f"— {s.animal_id} '{s.kind}'",
              f"Status '{s.kind}' on {s.animal_id} "
              f"{'lapsed' if overdue else 'ends'} {s.until}. "
              "Renew, update or clear it on the Managed list tab; "
              "expired statuses stop filtering suggestions.",
              "status:expiry", animal_ids=[s.animal_id], due=s.until)
    for s in store.statuses:
        if sb_ids and s.animal_id not in sb_ids:
            touch(f"mstatus:unknown:{s.id}", M.AttnQueue.DATA.value,
                  "high",
                  f"Managed status on unknown animal {s.animal_id}",
                  f"Status '{s.kind}' references {s.animal_id}, which "
                  "is not in the loaded studbook — a typo, a "
                  "different dataset, or a record needing "
                  "reconciliation.", "status:unknown-animal",
                  animal_ids=[s.animal_id])
        if s.partner and sb_ids and s.partner not in sb_ids:
            touch(f"mstatus:unknown-partner:{s.id}",
                  M.AttnQueue.DATA.value, "medium",
                  f"Status partner {s.partner} not in studbook",
                  f"{s.animal_id} is '{s.kind}' with {s.partner}, "
                  "who is not in the loaded studbook.",
                  "status:unknown-partner",
                  animal_ids=[s.animal_id])
    for aid, why in mst.conflicts(store, today):
        touch(f"mstatus:conflict:{aid}", M.AttnQueue.BREEDING.value,
              "high", f"Conflicting managed statuses — {aid}",
              why + ". Resolve on the Managed list tab.",
              "status:conflict", animal_ids=[aid])
    for r in store.recommendations:
        if r.kind != M.RecKind.BREED.value or \
                r.decision_state not in (M.DecState.APPROVED.value,
                                        M.DecState.IN_REVIEW.value):
            continue
        dnb = [aid for aid in r.animal_ids
               if any(s.kind in (M.MgmtStatus.DO_NOT_BREED.value,
                                 M.MgmtStatus.EXCLUDED.value)
                      for s in store.statuses_for(aid))]
        if dnb:
            touch(f"mstatus:vsrec:{r.id}", M.AttnQueue.BREEDING.value,
                  "high",
                  f"Breeding recommendation vs managed status — "
                  f"{r.id}",
                  f"{', '.join(dnb)} carry a 'do not breed'/"
                  f"'excluded' status but {r.id} proposes breeding. "
                  "Withdraw the recommendation or clear the status "
                  "with a recorded reason.",
                  "status:vs-rec", animal_ids=dnb)

    # ---- modelled advisories --------------------------------------------
    if res is not None and not res.blocked:
        from . import alarms
        chk = alarms.check(store, res)
        for c in chk.get("crossings") or []:
            soon = c["year"] - int(today[:4]) <= 5
            touch(f"thresh:{c['metric']}",
                  M.AttnQueue.BREEDING.value,
                  "high" if soon else "medium",
                  f"Projection: {c['metric'].upper()} crosses "
                  f"{c['threshold']} around {c['year']}",
                  c["detail"] + " Thresholds are configurable in "
                  "Programme setup; the item stays while the "
                  "projection still crosses the line.",
                  "alarm:threshold")

        from ht_gen.insurance import irreplaceable
        for r in irreplaceable(res)[:8]:
            sole = bool(r["sole_founders"])
            touch(f"irrep:{r['id']}",
                  M.AttnQueue.BREEDING.value,
                  "high" if sole else "medium",
                  f"Irreplaceable animal — {r['id']}"
                  + (f" ({r['location']})" if r["location"] else ""),
                  r["reason"]
                  + (f"; pool loses ~{r['gd_delta'] * 100:.2f}% GD "
                     "without it" if r["gd_delta"] > 0 else "")
                  + ". Pedigree-derived decision support — "
                    "prioritise breeding/husbandry accordingly.",
                  "insurance:irreplaceable",
                  animal_ids=[r["id"]],
                  institution=r["location"])

        from . import rotation
        for adv in rotation.advisories(store, sb, res):
            touch(f"rotate:{adv['sire']}:{adv['dam']}",
                  M.AttnQueue.BREEDING.value, "medium",
                  f"Consider rotating pair {adv['sire']} × "
                  f"{adv['dam']}",
                  adv["detail"], "rotation:advisory",
                  animal_ids=[adv["sire"], adv["dam"]],
                  institution=adv["location"])

    # ---- administration & implementation ---------------------------------
    for r, resp in trk.outstanding_responses(store):
        touch(f"resp:{r.id}:{resp.institution}",
              M.AttnQueue.ADMIN.value, "medium",
              f"No reply from {resp.institution} — {r.kind} {r.id}",
              "The recommendation is approved but the institution's "
              "response is still recorded as awaiting. Send a "
              "reminder via Zoo queries if needed.",
              "comms:awaiting", institution=resp.institution)
    for r, a in trk.due_actions(store, today):
        touch(f"overdue:{a.id}", M.AttnQueue.ADMIN.value, "high",
              f"Overdue action — {a.text}",
              f"Due {a.deadline}; owner {a.owner or 'unassigned'}. "
              f"Part of {r.kind} {r.id}.",
              "action:overdue", animal_ids=r.animal_ids)
    # approved plans that went quiet — institutions replied (or had
    # nothing to reply to) and nothing has been recorded since
    from . import followthrough as ft
    for s in ft.stalled(store, today):
        r = s["rec"]
        if s["waiting"]:
            continue                    # already covered by resp:*
        touch(f"stalled:{r.id}", M.AttnQueue.ADMIN.value, "medium",
              f"Plan went quiet — {r.kind} {r.id}",
              f"Approved {s['approved']} ({s['days']} days ago); "
              "no implementation or progress recorded since. "
              "Re-plan it, chase it, or mark it cancelled — silent "
              "approved recommendations are how a cycle ends up "
              "with nothing done.",
              "rec:stalled", animal_ids=r.animal_ids,
              institution=", ".join(r.institutions[:2]))
    for req in store.update_requests:
        if req.state == "issued":
            age = (dt.date.fromisoformat(today)
                   - dt.date.fromisoformat(req.issued_at[:10])).days \
                if req.issued_at[:10] else 0
            overdue = age >= 30
            if req.sent_at:
                state = "overdue" if overdue else "awaiting response"
                title = f"Update return {state} — {req.institution}"
                detail = (f"Sent {req.sent_at[:10]} for period "
                          f"{req.period}; {age} day(s) since issue "
                          "with no submission"
                          + (" — chase the holder." if overdue
                             else "."))
            else:
                title = f"Update return not sent — {req.institution}"
                detail = (f"Generated {req.issued_at[:10]} but not "
                          "marked sent — export it and email the "
                          "holder, then mark sent.")
            touch(f"return:{req.id}", M.AttnQueue.ADMIN.value,
                  "high" if overdue else "medium",
                  title, detail,
                  "updates:outstanding", institution=req.institution)

    # repeated non-response — evidence for escalation to the TAG
    from . import scorecards as sc
    lim = int(store.settings.get("noresp_threshold", 3))
    if store.update_requests:
        for c in sc.all_scorecards(store, sb, today):
            if c["consecutive_unanswered"] >= lim:
                touch(f"noresp:{c['institution']}",
                      M.AttnQueue.ADMIN.value, "high",
                      f"{c['institution']}: "
                      f"{c['consecutive_unanswered']} consecutive "
                      "unanswered packs",
                      f"{c['consecutive_unanswered']} consecutive "
                      f"request packs with no return; "
                      f"{c['recs_awaiting']} recommendation(s) also "
                      "awaiting their reply. Escalate via the TAG "
                      "or arrange direct follow-up.",
                      "scorecard:unresponsive",
                      institution=c["institution"])
            elif c["consecutive_unanswered"] >= lim - 1 \
                    and c["consecutive_unanswered"] > 0:
                touch(f"noresp:{c['institution']}",
                      M.AttnQueue.ADMIN.value, "medium",
                      f"{c['institution']}: "
                      f"{c['consecutive_unanswered']} unanswered "
                      "pack(s) in a row",
                      "Chase before this becomes a pattern; the "
                      "pack list on the Updates tab shows which "
                      "return is missing.",
                      "scorecard:unresponsive",
                      institution=c["institution"])

    # ---- resolve vanished evidence --------------------------------------
    resolved = 0
    for it in store.attention:
        if it.key not in seen and it.status in (
                M.AttnStatus.OPEN.value, M.AttnStatus.ACKED.value,
                M.AttnStatus.SNOOZED.value):
            it.status = M.AttnStatus.RESOLVED.value
            it.resolved_reason = "evidence cleared on re-evaluation"
            it.updated = now_iso()
            it.history.append(f"{now_iso()} resolved — evidence gone")
            resolved += 1
    return len(open_items(store, today))


def open_items(store, today: str = "") -> list:
    today = today or now_iso()[:10]
    return [a for a in store.attention
            if a.status in (M.AttnStatus.OPEN.value,
                            M.AttnStatus.ACKED.value)
            or (a.status == M.AttnStatus.SNOOZED.value
                and a.snooze_until and a.snooze_until <= today)]


def set_status(store, key: str, status: str, *, actor="local",
               reason="", snooze_until="") -> M.AttentionItem:
    it = store.attention_item(key)
    if not it:
        raise ValueError(f"no attention item {key}")
    if status not in {s.value for s in M.AttnStatus}:
        raise ValueError(f"unknown status {status}")
    if status == M.AttnStatus.RESOLVED.value and not reason:
        raise ValueError("resolving needs a reason")
    it.status = status
    if status == M.AttnStatus.SNOOZED.value:
        if not snooze_until:
            raise ValueError("snooze needs a date")
        it.snooze_until = snooze_until
    if status == M.AttnStatus.RESOLVED.value:
        it.resolved_reason = reason
    it.updated = now_iso()
    it.history.append(f"{now_iso()} {status} by {actor}: {reason}")
    store.log(actor, f"attn:{status}", "AttentionItem", it.id, reason)
    return it
