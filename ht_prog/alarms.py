"""Threshold alarms on the stochastic projection — turn the bands
into dated red-lines.

The projection already reports p10/p50/p90 series for population
size, gene diversity and mean inbreeding. This module answers 'when
does it cross the line?': the first modelled year where the median
series breaches a configured threshold — 'GD falls below 90% around
2031' or 'median population drops below 50 around 2029'.

Running the projection is expensive, so results are cached in
programme settings keyed on the data revision and the threshold
parameters — attention evaluation re-reads the cache and only the
first evaluation after a data change pays the simulation cost.

Every crossing is disclosed as model-based: it depends on the
projection's empirical mortality, breeding and founder assumptions —
a date the plan should beat, not a prediction.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json

_DEFAULTS = {"gd_min": 0.90, "n_min": 50.0, "f_max": None,
             "years": 30, "reps": 100, "seed": 42}


def thresholds(store) -> dict:
    """Effective thresholds — stored settings over defaults. A
    threshold set to None disables that metric's alarm."""
    t = dict(_DEFAULTS)
    t.update(store.settings.get("alarms") or {})
    return t


def _params_key(t: dict) -> str:
    return hashlib.sha256(json.dumps(t, sort_keys=True)
                          .encode()).hexdigest()[:16]


def check(store, res, today: str = "", force: bool = False) -> dict:
    """Crossings for the current data + thresholds.

    Returns {"ok", "crossings": [{metric, threshold, year, median,
    band_lo, band_hi, detail}], "ran": bool}. When nothing changed
    since the last run the cached result is returned (ran=False)."""
    t = thresholds(store)
    if res is None or getattr(res, "blocked", None):
        return {"ok": False, "crossings": [], "ran": False,
                "reason": "no valid analysis result"}
    key = f"{store.data_rev}:{_params_key(t)}"
    cache = (store.settings.get("alarm_cache") or {})
    if not force and cache.get("key") == key:
        cache["ran"] = False
        return dict(cache, ran=False)

    from ht_gen import projection as proj
    out = proj.project(res, years=int(t["years"]),
                       reps=int(t["reps"]), seed=int(t["seed"]))
    if not out.get("ok"):
        return {"ok": False, "crossings": [], "ran": True,
                "reason": "; ".join(out.get("explain") or [])}

    year0 = dt.date.today().year
    crossings = []
    specs = [("gd", t.get("gd_min"), "below", "gene diversity"),
             ("n", t.get("n_min"), "below", "population size"),
             ("f", t.get("f_max"), "above", "mean inbreeding")]
    for metric, limit, direction, label in specs:
        if limit is None:
            continue
        band = out["series"][metric]
        p50 = band["p50"]
        first = None
        for yi, v in enumerate(p50):
            hit = v < limit if direction == "below" else v > limit
            if hit:
                first = yi
                break
        if first is None:
            continue
        year = year0 + out["years"][first]
        is_pct = metric != "n"
        fmt = (lambda v: f"{v * 100:.1f}%") if is_pct \
            else (lambda v: f"{v:.0f}")
        lim_txt = fmt(limit)
        crossings.append({
            "metric": metric, "direction": direction,
            "threshold": limit, "year": year,
            "median": p50[first],
            "band_lo": band["p10"][first],
            "band_hi": band["p90"][first],
            "detail": (
                f"Median projected {label} crosses {lim_txt} around "
                f"{year} (median {fmt(p50[first])}, p10–p90 "
                f"{fmt(band['p10'][first])}–"
                f"{fmt(band['p90'][first])} at that year). Model-based "
                "— driven by empirical mortality, breeding and founder "
                "assumptions; a deadline for the plan to beat, not a "
                "prediction.")})
    result = {"ok": True, "key": key, "crossings": crossings,
              "thresholds": {k: t[k] for k in
                             ("gd_min", "n_min", "f_max")},
              "years": t["years"], "reps": t["reps"],
              "ran": True}
    store.settings["alarm_cache"] = {
        "key": key, "crossings": crossings,
        "thresholds": result["thresholds"],
        "years": t["years"], "reps": t["reps"], "ok": True}
    return result


def set_threshold(store, name: str, value, actor="local") -> None:
    """Update one threshold ('gd_min'|'n_min'|'f_max'|'years'|'reps'|
    'seed'); None disables a metric. Invalidates the cache."""
    if name not in _DEFAULTS:
        raise ValueError(f"unknown alarm setting {name}")
    t = thresholds(store)
    t[name] = value
    store.settings["alarms"] = t
    store.settings.pop("alarm_cache", None)
    store.log(actor, "alarm:set", "settings", name,
              f"{name}={value}")
