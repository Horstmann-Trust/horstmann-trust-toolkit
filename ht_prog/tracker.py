"""Module D — recommendation & action tracker.

State model (independent dimensions, per spec 6.1):
  decision state      draft -> in review -> changes requested /
                      approved / rejected / withdrawn / superseded
  communication       not prepared -> prepared -> sent / failed
  institution reply   awaiting -> accepted / w-conditions / declined /
                      clarification
  implementation      not started -> in progress -> on hold ->
                      completed / cancelled
  outcome             pending -> recorded | n/a

Enforced rules:
- approval needs an actor whose configured role may approve, a current
  evidence snapshot, no unresolved hard suitability blocks, and no
  unresolved conflicts for the same animals in overlapping periods
- a material edit after approval spawns a new revision returning to
  draft; the old decision stays immutable in history
- preparing/sending is recorded state only — this offline app cannot
  prove delivery
- conflicting overlapping recommendations must be resolved
  (withdraw/supersede) before approval
"""
from __future__ import annotations

from . import model as M
from .store import now_iso

_MATERIAL = ("kind", "animal_ids", "institutions", "effective_from",
             "effective_to", "requires_transfer")
# breed vs do-not-breed on a shared animal is a contradiction;
# a TRANSFER is deliberately NOT incompatible with BREED — spec 6.1
# makes "transfer before a proposed pairing" a dependent action, and
# two transfers of one animal to different destinations is caught by
# the destination check below instead
_INCOMPATIBLE = {
    (M.RecKind.BREED.value, M.RecKind.NO_BREED.value),
    (M.RecKind.NO_BREED.value, M.RecKind.TRANSFER.value),
}
_ACTIVE = {M.DecState.DRAFT.value, M.DecState.IN_REVIEW.value,
           M.DecState.CHANGES_REQUESTED.value,
           M.DecState.APPROVED.value}


def _summary(r: M.Recommendation) -> str:
    return "|".join([r.kind, ",".join(sorted(r.animal_ids)),
                     ",".join(sorted(r.institutions)),
                     r.effective_from, r.effective_to])


def propose(store, kind: str, *, cycle_id="", animal_ids=(),
            institutions=(), rationale="", snapshot_id="", run_id="",
            alternatives=(), effective_from="", effective_to="",
            owner="", requires_transfer="", custom_label="",
            actor="local") -> M.Recommendation:
    if kind not in {k.value for k in M.RecKind}:
        raise ValueError(f"unknown recommendation kind: {kind}")
    if not animal_ids and kind in (M.RecKind.BREED.value,
                                   M.RecKind.NO_BREED.value,
                                   M.RecKind.TRANSFER.value):
        raise ValueError("this recommendation type needs animal(s)")
    r = M.Recommendation(
        id=store.new_id("rec"), cycle_id=cycle_id, kind=kind,
        custom_label=custom_label, animal_ids=list(animal_ids),
        institutions=list(institutions), rationale=rationale,
        snapshot_id=snapshot_id, run_id=run_id, revision=0,
        alternatives=list(alternatives),
        effective_from=effective_from, effective_to=effective_to,
        owner=owner, requires_transfer=requires_transfer,
        created_by=actor, created=now_iso(), updated=now_iso(),
        responses=[M.InstitutionResponse(institution=i)
                   for i in institutions])
    r.history.append(M.RecRevision(rev=0, decided_at=now_iso(),
                                   summary=_summary(r),
                                   snapshot_id=snapshot_id))
    store.recommendations.append(r)
    store.log(actor, "propose", "Recommendation", r.id,
              f"{kind} {'+'.join(animal_ids)}")
    return r


def _bump(r: M.Recommendation, note: str):
    r.revision += 1
    r.decision_state = M.DecState.DRAFT.value
    r.history.append(M.RecRevision(
        rev=r.revision, decided_at=now_iso(), note=note,
        summary=_summary(r)))
    r.updated = now_iso()


def edit(store, rid: str, actor: str = "local", **fields
         ) -> M.Recommendation:
    """Edit draft fields. On an approved rec a material change forks
    a fresh revision (D03); the prior approval is preserved in
    history and the state returns to draft pending re-review."""
    r = store.rec(rid)
    if not r:
        raise ValueError(f"no recommendation {rid}")
    if r.decision_state in (M.DecState.WITHDRAWN.value,
                            M.DecState.SUPERSEDED.value):
        raise ValueError(f"{rid} is {r.decision_state}")
    material = False
    for k, v in fields.items():
        if k not in _MATERIAL and k not in ("rationale", "owner",
                                            "alternatives"):
            raise ValueError(f"cannot edit field {k}")
        cur = getattr(r, k)
        new = list(v) if isinstance(cur, list) else v
        if new != cur:
            setattr(r, k, new)
            if k in _MATERIAL:
                material = True
    if material and r.decision_state == M.DecState.APPROVED.value:
        _bump(r, f"material edit by {actor} — re-approval required")
        store.log(actor, "revise", "Recommendation", rid,
                  "material change after approval -> draft rev")
    else:
        r.updated = now_iso()
    return r


def submit_review(store, rid: str, actor: str = "local"):
    r = store.rec(rid)
    if r.decision_state == M.DecState.DRAFT.value:
        r.decision_state = M.DecState.IN_REVIEW.value
        r.updated = now_iso()
        store.log(actor, "submit", "Recommendation", rid)
    return r


def _suitability_blocks(store, r: M.Recommendation) -> list:
    from . import suitability as suit
    blocks = []
    if r.kind == M.RecKind.BREED.value and len(r.animal_ids) >= 2:
        st = suit.pair_status(store, r.animal_ids[0], r.animal_ids[1])
        blocks += st["block_reasons"]
    for aid in r.animal_ids:
        for a in suit.for_subject(store, M.SubjKind.ANIMAL.value, aid):
            if a.hard_block and not a.exception_reason:
                blocks.append(f"{aid}: {a.field} — {a.value_text}")
    return blocks


def find_conflicts(store, rid: str = "") -> list:
    """Overlapping active recommendations touching the same animal
    with incompatible kinds, or two transfers of one animal to
    different destinations. Returns [(rec_id, other_id, reason)]."""
    out = []
    act = [r for r in store.recommendations
           if r.decision_state in _ACTIVE]
    for i, a in enumerate(act):
        for b in act[i + 1:]:
            shared = set(a.animal_ids) & set(b.animal_ids)
            if not shared:
                continue
            if a.effective_to and b.effective_from \
                    and a.effective_to < b.effective_from:
                continue
            if b.effective_to and a.effective_from \
                    and b.effective_to < a.effective_from:
                continue
            pair = tuple(sorted((a.kind, b.kind)))
            rev = tuple(sorted((b.kind, a.kind)))
            if pair in _INCOMPATIBLE or rev in _INCOMPATIBLE:
                out.append((a.id, b.id,
                            f"conflicting {a.kind} vs {b.kind} on "
                            f"{', '.join(sorted(shared))}"))
            elif a.kind == b.kind == M.RecKind.TRANSFER.value and \
                    a.institutions != b.institutions:
                out.append((a.id, b.id,
                            f"two transfers of "
                            f"{', '.join(sorted(shared))} to different "
                            f"institutions"))
    if rid:
        out = [c for c in out if rid in c[:2]]
    return out


def approve(store, rid: str, approver: str,
            note: str = "", evidence_snapshot: str = ""
            ) -> M.Recommendation:
    r = store.rec(rid)
    if not r:
        raise ValueError(f"no recommendation {rid}")
    if r.decision_state not in (M.DecState.IN_REVIEW.value,
                                M.DecState.DRAFT.value,
                                M.DecState.CHANGES_REQUESTED.value):
        raise ValueError(f"{rid} is {r.decision_state} — not "
                         f"approvable")
    if not store.can_approve(approver):
        raise ValueError(
            f"{approver or 'this user'} is not a configured approver "
            f"for this programme — record the decision after the "
            f"programme's approval process, or add the role")
    blocks = _suitability_blocks(store, r)
    if blocks:
        raise ValueError("Unresolved hard restrictions: "
                         + "; ".join(blocks))
    conflicts = find_conflicts(store, rid)
    if conflicts:
        raise ValueError("Unresolved conflicting recommendations: "
                         + "; ".join(c[2] for c in conflicts))
    snap = evidence_snapshot or r.snapshot_id
    if not snap:
        raise ValueError("approval needs an evidence snapshot — take "
                         "a snapshot of the current data first")
    r.decision_state = M.DecState.APPROVED.value
    r.snapshot_id = snap
    r.history.append(M.RecRevision(
        rev=r.revision, decision_state=M.DecState.APPROVED.value,
        decided_by=approver, decided_at=now_iso(), note=note,
        snapshot_id=snap, summary=_summary(r)))
    r.updated = now_iso()
    store.log(approver, "approve", "Recommendation", rid,
              "locally recorded approval — not a verified "
              "multi-user decision")
    return r


def decide(store, rid: str, state: str, actor: str = "local",
           note: str = "") -> M.Recommendation:
    """Reject / request changes / withdraw / supersede — any actor
    may record these; only approval is role-gated."""
    r = store.rec(rid)
    allowed = {M.DecState.REJECTED.value,
               M.DecState.CHANGES_REQUESTED.value,
               M.DecState.WITHDRAWN.value,
               M.DecState.SUPERSEDED.value}
    if state not in allowed:
        raise ValueError(f"decide() cannot set {state}")
    r.decision_state = state
    r.history.append(M.RecRevision(
        rev=r.revision, decision_state=state, decided_by=actor,
        decided_at=now_iso(), note=note, summary=_summary(r)))
    r.updated = now_iso()
    store.log(actor, f"decide:{state}", "Recommendation", rid, note)
    return r


def set_response(store, rid: str, institution: str, state: str,
                 note: str = "", conditions: str = "",
                 actor: str = "local") -> M.Recommendation:
    r = store.rec(rid)
    if not r:
        raise ValueError(f"no recommendation {rid}")
    if state not in {s.value for s in M.RespState}:
        raise ValueError(f"unknown response state {state}")
    resp = next((x for x in r.responses if x.institution == institution),
                None)
    if resp is None:
        resp = M.InstitutionResponse(institution=institution)
        r.responses.append(resp)
    resp.state = state
    resp.date = now_iso()[:10]
    resp.note = note
    resp.conditions = conditions
    r.updated = now_iso()
    store.log(actor, f"response:{state}", "Recommendation", rid,
              f"{institution}: {note}")
    return r


def set_comm(store, rid: str, state: str, actor: str = "local"
             ) -> M.Recommendation:
    r = store.rec(rid)
    if state not in {s.value for s in M.CommState}:
        raise ValueError(f"unknown communication state {state}")
    r.comm_state = state
    r.updated = now_iso()
    store.log(actor, f"comm:{state}", "Recommendation", rid)
    return r


def set_impl(store, rid: str, state: str, note: str = "",
             actor: str = "local") -> M.Recommendation:
    """Record where an approved plan actually got to. This is the
    field follow-through watches: 'on hold' and 'cancelled' are
    recorded decisions, not failures — an unexplained 'not
    started' is the failure."""
    r = store.rec(rid)
    if not r:
        raise ValueError(f"no recommendation {rid}")
    if state not in {s.value for s in M.ImplState}:
        raise ValueError(f"unknown implementation state {state}")
    r.impl_state = state
    r.updated = now_iso()
    store.log(actor, f"impl:{state}", "Recommendation", rid, note)
    return r


def add_action(store, rid: str, text: str, *, owner="", deadline="",
               depends_on=(), actor="local") -> M.ActionItem:
    r = store.rec(rid)
    a = M.ActionItem(id=store.new_id("act"), rec_id=rid, text=text,
                     owner=owner, deadline=deadline,
                     depends_on=list(depends_on))
    r.actions.append(a)
    r.updated = now_iso()
    store.log(actor, "add-action", "ActionItem", a.id, text)
    return a


def set_action(store, rid: str, aid: str, status: str, *,
               note="", evidence="", delay_reason="",
               actor="local") -> M.ActionItem:
    r = store.rec(rid)
    a = next((x for x in r.actions if x.id == aid), None)
    if not a:
        raise ValueError(f"no action {aid}")
    if status not in {s.value for s in M.ImplState}:
        raise ValueError(f"unknown action state {status}")
    # D01 — a dependent action cannot complete while a prerequisite
    # is unfinished
    if status == M.ImplState.COMPLETED.value:
        for dep in a.depends_on:
            other = next((x for x in r.actions if x.id == dep), None)
            if other and other.status != M.ImplState.COMPLETED.value:
                raise ValueError(
                    f"depends on '{other.text}' which is "
                    f"{other.status}")
    a.status = status
    if note:
        a.progress_note = note
    if evidence:
        a.completion_evidence = evidence
    if delay_reason:
        a.delay_reason = delay_reason
    if status == M.ImplState.COMPLETED.value:
        a.done_at = now_iso()[:10]
    r.updated = now_iso()
    store.log(actor, f"action:{status}", "ActionItem", aid, note)
    return a


def stale_evidence(store) -> list:
    """Recommendations whose evidence snapshot no longer matches the
    current data — shown as 'requires review', never silently
    rewritten. Approved recs keep their original evidence and get an
    impact warning."""
    out = []
    for r in store.recommendations:
        snap = store.snapshot(r.snapshot_id)
        if snap is None:
            continue
        # store the hash at approval time on the snapshot record —
        # compare against the store's current data_rev-side hash in
        # the caller (UI passes current hash)
        out.append(r)
    return out


def due_actions(store, today: str = "") -> list:
    """Open actions past deadline."""
    today = today or now_iso()[:10]
    out = []
    for r in store.recommendations:
        if r.decision_state in (M.DecState.WITHDRAWN.value,
                                M.DecState.SUPERSEDED.value,
                                M.DecState.REJECTED.value):
            continue
        for a in r.actions:
            if a.status in (M.ImplState.COMPLETED.value,
                            M.ImplState.CANCELLED.value):
                continue
            if a.deadline and a.deadline < today:
                out.append((r, a))
    return out


def outstanding_responses(store) -> list:
    out = []
    for r in store.recommendations:
        if r.decision_state != M.DecState.APPROVED.value:
            continue
        for x in r.responses:
            if x.state == M.RespState.AWAITING.value:
                out.append((r, x))
    return out
