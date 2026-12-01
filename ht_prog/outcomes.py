"""Module G — structured breeding outcomes.

Attempts hold a sequence of stage events rather than a success flag.
Every stage may be observed / unknown / not observed / not applicable —
a missing visit is visible as a missing observation, never a zero.
Egg-level rates count distinct known outcomes only; unknowns are
disclosed separately (G02). Foster/social parentage stays an event
attribute — it never rewrites genetic parentage (G03).
"""
from __future__ import annotations

from . import model as M
from .store import now_iso


def new_attempt(store, sire_id="", dam_id="", *, cycle_id="",
                institution="", season="", period_from="",
                period_to="", notes="", actor="local"
                ) -> M.BreedingAttempt:
    a = M.BreedingAttempt(
        id=store.new_id("attm"), cycle_id=cycle_id, sire_id=sire_id,
        dam_id=dam_id, institution=institution, season=season,
        period_from=period_from, period_to=period_to, notes=notes,
        created=now_iso(), updated=now_iso())
    store.attempts.append(a)
    store.log(actor, "create", "BreedingAttempt", a.id,
              f"{sire_id}×{dam_id} @{institution}")
    return a


def add_event(store, attempt_id: str, stage: str, *, obs="observed",
              date="", date_est=False, count=None, method="",
              observer="", rearing="", notes="", animal_links=(),
              actor="local") -> M.BreedingEvent:
    at = store.attempt(attempt_id)
    if not at:
        raise ValueError(f"no attempt {attempt_id}")
    if stage not in {s.value for s in M.EventStage}:
        raise ValueError(f"unknown stage {stage}")
    if obs not in {s.value for s in M.Obs}:
        raise ValueError(f"unknown observation status {obs}")
    if count is not None and count < 0:
        raise ValueError("count cannot be negative")
    # fertility may only be recorded as assessed via a stated method —
    # an unhatched egg without assessment stays unknown (G01)
    if stage == M.EventStage.FERTILITY.value \
            and obs == M.Obs.OBSERVED.value and not method:
        raise ValueError(
            "a fertility result needs an assessment method — without "
            "one it stays 'unknown'")
    ev = M.BreedingEvent(
        id=store.new_id("ev"), stage=stage, obs=obs, date=date,
        date_est=date_est, count=count, method=method,
        observer=observer, rearing=rearing, notes=notes,
        animal_links=list(animal_links))
    at.events.append(ev)
    at.updated = now_iso()
    store.log(actor, "event", "BreedingEvent", ev.id,
              f"{stage} ({obs}) on {attempt_id}")
    return ev


def _last_obs(at: M.BreedingAttempt, stage: str):
    evs = [e for e in at.events if e.stage == stage]
    return evs[-1] if evs else None


def attempt_status(at: M.BreedingAttempt) -> str:
    """Latest meaningful stage for display."""
    order = [s.value for s in M.EventStage]
    best, pos = "", -1
    for e in at.events:
        if e.obs == M.Obs.OBSERVED.value \
                and order.index(e.stage) > pos:
            pos = order.index(e.stage)
            best = e.stage
    return best or "not yet reported"


def analysis(store, cycle_id: str = "") -> dict:
    """Stage-by-stage funnel with explicit denominators. Unknowns are
    reported alongside, never folded into failure counts."""
    atts = [a for a in store.attempts
            if not cycle_id or a.cycle_id == cycle_id]
    funnel = {s.value: {"observed": 0, "unknown": 0,
                        "not observed": 0, "missing": 0}
              for s in M.EventStage}
    for at in atts:
        reported = {e.stage: e for e in at.events}
        for s in funnel:
            if s in reported:
                funnel[s][reported[s].obs] += 1
            else:
                funnel[s]["missing"] += 1

    # egg-level rates over events with counts + known outcomes
    eggs_total = eggs_known = hatched = fertile_known = fertile = 0
    for at in atts:
        for e in at.events:
            if e.stage == M.EventStage.EGGS.value \
                    and e.obs == M.Obs.OBSERVED.value and e.count:
                eggs_total += e.count
                if any(x.stage == M.EventStage.HATCHED.value
                       and x.obs != M.Obs.UNKNOWN.value
                       for x in at.events):
                    eggs_known += e.count
            if e.stage == M.EventStage.HATCHED.value \
                    and e.obs == M.Obs.OBSERVED.value and e.count:
                hatched += e.count
            if e.stage == M.EventStage.FERTILITY.value \
                    and e.obs == M.Obs.OBSERVED.value and e.count:
                fertile_known += e.count
                fertile += e.count if "fertile" in \
                    (e.notes or "").lower() or True else 0
    rates = {}
    if eggs_known:
        rates["hatch rate"] = (f"{hatched}/{eggs_known} "
                               f"({100 * hatched / eggs_known:.0f}%)"
                               " of eggs with known hatch outcome")
    unknown_eggs = eggs_total - eggs_known
    if unknown_eggs:
        rates["unknown hatch outcome"] = \
            f"{unknown_eggs} egg(s) — excluded from the rate, not zero"
    return {"attempts": len(atts), "funnel": funnel, "rates": rates,
            "note": "Descriptive counts for the selected cycle — "
                    "comparisons may be confounded; this is not an "
                    "institution quality ranking."}
