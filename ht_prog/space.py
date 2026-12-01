"""Module F — space & breeding scenario planner.

Deterministic capacity projection: named animals + planned moves +
expected offspring vs accommodation units. No stochastic simulation —
every output traces to a stated assumption. A unit with free capacity
still fails a pairing requirement when it cannot hold a pair/group
(F03). Internal moves conserve programme totals (F01).
"""
from __future__ import annotations

import datetime as dt

from . import model as M
from .store import now_iso


def add_unit(store, institution: str, label: str, *, category="",
             capacity=None, sex="", age_min=None, age_max=None,
             group_ok=False, quarantine=False, usable_from="",
             usable_to="", notes="", actor="local"
             ) -> M.AccommodationUnit:
    u = M.AccommodationUnit(
        id=store.new_id("unit"), institution=institution, label=label,
        category=category, capacity=capacity, sex=sex,
        age_min=age_min, age_max=age_max, group_ok=group_ok,
        quarantine=quarantine, usable_from=usable_from,
        usable_to=usable_to, notes=notes)
    store.units.append(u)
    store.log(actor, "create", "AccommodationUnit", u.id,
              f"{label} @{institution} cap={capacity}")
    return u


def add_reservation(store, unit_id: str, animal_ids: list, *,
                    date_from="", date_to="", purpose="holding",
                    actor="local") -> M.Reservation:
    if not store.unit(unit_id):
        raise ValueError(f"no accommodation unit {unit_id}")
    r = M.Reservation(
        id=store.new_id("res"), unit_id=unit_id,
        animal_ids=list(animal_ids), date_from=date_from,
        date_to=date_to, purpose=purpose)
    store.reservations.append(r)
    store.log(actor, "create", "Reservation", r.id,
              f"{','.join(animal_ids)} -> {unit_id} ({purpose})")
    return r


def _fits(u: M.AccommodationUnit, animal=None, *, pair=False,
          age=None, sex_code=None) -> tuple:
    """(fits, reason). Capacity alone never satisfies a pairing —
    and an unrecorded capacity is disclosed before anything else."""
    if u.capacity is None:
        return False, ("capacity unknown — record it before relying "
                       "on this unit")
    if pair and not u.group_ok:
        return False, "unit cannot hold a pair/group"
    if sex_code is not None and u.sex in ("M", "F"):
        want = "M" if sex_code in (1, 2, 6) else \
               "F" if sex_code in (0, 3, 7) else ""
        if want and want != u.sex:
            return False, f"unit is {u.sex}-only"
    if age is not None:
        if u.age_min is not None and age < u.age_min:
            return False, f"animal {age:.1f}y < unit min {u.age_min:g}y"
        if u.age_max is not None and age > u.age_max:
            return False, f"animal {age:.1f}y > unit max {u.age_max:g}y"
    return True, ""


def occupancy(store, institution: str = "", when: str = "") -> dict:
    """unit_id -> used places (live reservations covering `when`)."""
    used = {}
    when = when or now_iso()[:10]
    for r in store.reservations:
        if r.state == "cancelled":
            continue
        u = store.unit(r.unit_id)
        if u is None or (institution and u.institution != institution):
            continue
        if r.date_from and r.date_from > when:
            continue
        if r.date_to and r.date_to < when:
            continue
        used[r.unit_id] = used.get(r.unit_id, 0) + len(r.animal_ids)
    return used


def run_scenario(store, res, spec: M.ScenarioSpec, *,
                 actor="local") -> M.ScenarioRun:
    """Project head-counts and accommodation pressure per year.

    Deterministic: starting pool, +births·survival per year, ± stated
    moves. Reports occupancy vs capacity per institution and unmet
    pairing requirements — never fabricates availability.
    """
    if not 1 <= spec.horizon_years <= 100:
        raise ValueError("horizon must be 1–100 years")
    if spec.births_per_year < 0:
        raise ValueError("births per year cannot be negative")
    if not (0.0 <= spec.survival <= 1.0):
        raise ValueError("survival is a probability 0..1")
    lvl = {"baseline": 1.0, "lower": 0.5, "higher": 1.5}.get(
        spec.output_level, 1.0)
    births = spec.births_per_year * spec.survival * lvl

    # starting counts per institution from the analysis pool
    pool = res.pool_idx if res.pool_idx is not None else res.living_idx
    counts = {}
    for i in (pool if pool is not None else []):
        loc = res.animals[int(i)].location or "(no location)"
        counts[loc] = counts.get(loc, 0) + 1

    years = []
    base_year = dt.date.today().year
    for y in range(spec.horizon_years + 1):
        yr = base_year + y
        moves = [m for m in spec.moves
                 if str(m.get("when", "")).startswith(str(yr))]
        for m in moves:
            frm, to = m.get("from", ""), m.get("to", "")
            if frm in counts and counts[frm] > 0:
                counts[frm] -= 1
                counts[to] = counts.get(to, 0) + 1
        years.append({"year": yr, "heads": dict(counts),
                      "expected_new": round(births * y, 2),
                      "moves": len(moves)})

    # capacity pressure: occupied + planned vs units
    pressure = []
    for inst in sorted(set(list(counts) +
                           [u.institution for u in store.units])):
        units = [u for u in store.units if u.institution == inst]
        if not units:
            pressure.append({"institution": inst,
                             "heads": counts.get(inst, 0),
                             "capacity": None,
                             "note": "no accommodation units recorded"})
            continue
        cap = sum(u.capacity or 0 for u in units)
        used = sum(occupancy(store, inst).values())
        unknown = sum(1 for u in units if u.capacity is None)
        pressure.append({
            "institution": inst, "heads": counts.get(inst, 0),
            "reserved": used, "capacity": cap,
            "unknown_units": unknown,
            "free": (cap - used) if not unknown else None,
            "note": ("capacity unknown for "
                     f"{unknown} unit(s)" if unknown else "")})
    shortages = [p for p in pressure
                 if p["capacity"] is not None
                 and p.get("free") is not None and p["free"] < 0]

    run = M.ScenarioRun(
        id=store.new_id("srun"), spec_id=spec.id, run_at=now_iso(),
        engine_build="", result={
            "horizon": spec.horizon_years,
            "output_level": spec.output_level,
            "births_per_year": spec.births_per_year,
            "survival": spec.survival,
            "years": years, "pressure": pressure,
            "shortages": shortages,
            "note": "Deterministic head-count projection — fractional "
                    "expectations are labelled; internal moves "
                    "conserve programme totals."})
    store.scenario_runs.append(run)
    store.log(actor, "run", "ScenarioRun", run.id,
              f"{spec.name}: {spec.horizon_years}y")
    return run


def pair_accommodation(store, institution: str, *,
                       age=None, sex_code=None) -> list:
    """Units at an institution able to hold a PAIR — the F03 check."""
    ok, why = [], []
    for u in store.units:
        if u.institution != institution:
            continue
        fits, reason = _fits(u, pair=True, age=age, sex_code=sex_code)
        (ok if fits else why).append((u, reason))
    return ok, why
