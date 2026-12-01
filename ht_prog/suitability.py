"""Module C — practical suitability assessments.

Dated, sourced, reviewer-attributed assessments at animal / pair /
institution level. Rules honoured here:

- unknown stays unknown: an unset outcome is UNKNOWN, never treated
  as suitable (C02)
- a confirmed hard_block prevents recommendation approval until
  resolved or excepted with reason+approver (the exception is
  recorded, the original restriction is never erased)
- institution reports do not silently overwrite coordinator-verified
  assessments — a conflicting new report flips confirmation to
  DISPUTED for reconciliation (C03)
- no composite score: genetic rank and practical status stay separate
  dimensions
"""
from __future__ import annotations

from . import model as M
from .store import now_iso


def add_assessment(store, subject_kind: str, subject_ids: list,
                   field_name: str, outcome: str, *,
                   value_text="", obs_period="", source="",
                   reporter="", reviewer="", review_date="",
                   hard_block=False, sensitive=False,
                   actor="local") -> M.SuitabilityAssessment:
    if outcome not in {o.value for o in M.SuitOutcome}:
        raise ValueError(f"unknown suitability outcome: {outcome}")
    if field_name not in M.SUIT_FIELDS:
        raise ValueError(f"unknown suitability field: {field_name}")
    if not subject_ids:
        raise ValueError("assessment needs at least one subject")
    a = M.SuitabilityAssessment(
        id=store.new_id("suit"), subject_kind=subject_kind,
        subject_ids=list(subject_ids), field=field_name,
        outcome=outcome, value_text=value_text, obs_period=obs_period,
        source=source, reporter=reporter,
        confirmation=M.Confirm.UNCONFIRMED.value,
        reviewer=reviewer, review_date=review_date,
        hard_block=hard_block, sensitive=sensitive,
        created_by=actor, created=now_iso(), updated=now_iso())
    store.assessments.append(a)
    store.log(actor, "create", "SuitabilityAssessment", a.id,
              f"{subject_kind} {'+'.join(subject_ids)} — "
              f"{field_name}: {outcome}")
    return a


def update_assessment(store, aid: str, *, outcome=None,
                      value_text=None, confirmation=None,
                      reviewer=None, review_date=None, source=None,
                      reporter=None, actor="local",
                      exception_reason=None, exception_by=None
                      ) -> M.SuitabilityAssessment:
    a = next((x for x in store.assessments if x.id == aid), None)
    if not a:
        raise ValueError(f"no assessment {aid}")
    if outcome is not None:
        if outcome not in {o.value for o in M.SuitOutcome}:
            raise ValueError(f"unknown outcome: {outcome}")
        # C03 — a fresh report contradicting a confirmed assessment
        # enters reconciliation instead of overwriting it
        if a.confirmation == M.Confirm.CONFIRMED.value \
                and outcome != a.outcome:
            a.confirmation = M.Confirm.DISPUTED.value
            store.log(actor, "dispute", "SuitabilityAssessment", aid,
                      f"{a.outcome} -> {outcome} on re-report")
        a.outcome = outcome
    if value_text is not None:
        a.value_text = value_text
    if confirmation is not None:
        a.confirmation = confirmation
    if reviewer is not None:
        a.reviewer = reviewer
    if review_date is not None:
        a.review_date = review_date
    if source is not None:
        a.source = source
    if reporter is not None:
        a.reporter = reporter
    if exception_reason is not None:
        a.exception_reason = exception_reason
        a.exception_by = exception_by or ""
        store.log(actor, "exception", "SuitabilityAssessment", aid,
                  f"authorised by {a.exception_by}: {exception_reason}")
    a.updated = now_iso()
    return a


def for_subject(store, kind: str, ids) -> list:
    """All assessments for an animal / pair / institution, most
    recent first."""
    want = set(ids if isinstance(ids, (list, tuple)) else [ids])
    return sorted(
        [a for a in store.assessments
         if a.subject_kind == kind and want & set(a.subject_ids)],
        key=lambda a: a.updated, reverse=True)


def pair_status(store, sire_id: str, dam_id: str) -> dict:
    """Aggregate pair-level practical status for display + approval
    gating. Returns worst-seen outcome plus blocking info — UNKNOWN
    when nothing is assessed yet (never presented as suitable)."""
    pair = for_subject(store, M.SubjKind.PAIR.value, [sire_id, dam_id])
    pair = [a for a in pair
            if set(a.subject_ids) == {sire_id, dam_id}]
    blocks = [a for a in pair if a.hard_block and not a.exception_reason]
    order = {M.SuitOutcome.UNSUITABLE.value: 3,
             M.SuitOutcome.SPECIALIST.value: 2,
             M.SuitOutcome.CONDITIONAL.value: 1,
             M.SuitOutcome.SUITABLE.value: 0,
             M.SuitOutcome.UNKNOWN.value: -1,
             M.SuitOutcome.NA.value: -1}
    worst = M.SuitOutcome.UNKNOWN.value
    for a in pair:
        if order.get(a.outcome, -1) > order[worst]:
            worst = a.outcome
    disputed = [a for a in pair
                if a.confirmation == M.Confirm.DISPUTED.value]
    return {"outcome": worst if pair else M.SuitOutcome.UNKNOWN.value,
            "assessed": bool(pair),
            "blocked": bool(blocks),
            "block_reasons": [f"{a.field}: {a.value_text}"
                              for a in blocks],
            "disputed": bool(disputed)}


def unresolved(store) -> list:
    """Assessments needing attention: disputed, stale, or hard blocks."""
    return [a for a in store.assessments
            if a.confirmation in (M.Confirm.DISPUTED.value,
                                  M.Confirm.STALE.value)
            or (a.hard_block and not a.exception_reason)]


def stale_check(store, today: str = "") -> int:
    """Mark confirmed assessments past their review date STALE.
    Returns count changed."""
    today = today or now_iso()[:10]
    n = 0
    for a in store.assessments:
        if a.confirmation == M.Confirm.CONFIRMED.value \
                and a.review_date and a.review_date < today:
            a.confirmation = M.Confirm.STALE.value
            n += 1
    if n:
        store.log("system", "stale", "SuitabilityAssessment", "",
                  f"{n} assessment(s) past review date")
    return n
