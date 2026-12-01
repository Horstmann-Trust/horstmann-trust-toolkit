"""Objective tracking — the programme's own targets checked
against current data every refresh, in plain English.

An Objective records a LTMP/TAG target (gene diversity ≥90%,
population ≤250, mean inbreeding ≤0.10). Nothing was watching
them; evaluate() reads the metric the objective is about, compares
it to the target, and says 'met / short by X / overdue / not
measurable from this data'.
"""
from __future__ import annotations

import re

from .store import now_iso

_CEILING = re.compile(
    r"below|under|no more than|at most|max(imum)?|ceiling|limit|"
    r"cap|not exceed|reduce|fewer|≤", re.I)
_FLOOR = re.compile(
    r"at least|minimum|reach|grow|increase|above|more than|≥", re.I)


def _metric(store, obj, sb, res):
    """(current, label, higher_is_better) for the metric the
    objective is about, or None when we can't measure it."""
    text = " ".join([obj.text or "", obj.unit or "",
                     obj.kind or ""]).lower()
    if re.search(r"gene diversity|\bgd\b|diversity", text):
        if res is None or res.blocked or res.K is None:
            return None
        import numpy as np
        cur = 1.0 - float(res.K.mean())
        return cur, "gene diversity", True
    if re.search(r"inbreed|\bmean f\b|\bf\b", text):
        if res is None or res.blocked or res.F is None:
            return None
        import numpy as np
        living = [a for a in res.animals if not a.dead]
        if not living:
            return None
        idx = [res.index[a.id] for a in living if a.id in res.index]
        if not idx:
            return None
        cur = float(np.mean(res.F[idx]))
        return cur, "mean inbreeding", False
    if re.search(r"population|living|size|head|\bn\b|target number",
                 text) or obj.kind == "demographic":
        if sb is None:
            return None
        cur = float(sum(1 for a in sb.animals if not a.dead))
        # population goals go both ways — 'reach 250' is a floor,
        # 'keep below 250' a ceiling; the words decide, not a guess
        if _CEILING.search(text) and not _FLOOR.search(text):
            return cur, "living population", False
        return cur, "living population", True
    if re.search(r"institutions|collections|holders", text):
        cur = float(len({a.location for a in sb.animals
                         if a.location and not a.dead})) \
            if sb is not None else 0.0
        return cur, "holding collections", True
    return None


def evaluate(store, sb=None, res=None, today: str = "") -> list:
    """[{id, text, metric, current, target, status, detail}].
    status: met | short | overdue | not measurable."""
    today = today or now_iso()[:10]
    out = []
    for o in store.programme.objectives:
        if o.target is None:
            continue
        got = _metric(store, o, sb, res)
        if got is None:
            out.append({"id": o.id, "text": o.text,
                        "metric": "", "current": None,
                        "target": o.target,
                        "status": "not measurable",
                        "detail": "no matching measure in the "
                                  "loaded data — set a metric the "
                                  "objective's text names (GD, "
                                  "inbreeding, population, "
                                  "collections)"})
            continue
        cur, label, higher = got
        # bounded metrics (GD, F) may be targeted as 0.9 or 90 —
        # normalise a percent-styled target into the metric's scale
        bounded = label in ("gene diversity", "mean inbreeding")
        target = o.target / 100.0 \
            if bounded and o.target > 1.5 else o.target
        met = (cur >= target) if higher else (cur <= target)
        late = bool(o.target_date) and o.target_date < today
        if met:
            status = "met"
        elif late:
            status = "overdue"
        else:
            status = "short"
        gap = abs(target - cur)
        pct = "%" if bounded else ""
        cur_txt = (f"{cur * 100:.1f}" if pct else f"{cur:.0f}") + pct
        tgt_txt = (f"{target * 100:.1f}" if pct
                   else f"{target:.0f}") + pct
        detail = (
            f"{label}: now {cur_txt}, target "
            f"{'≥' if higher else '≤'} {tgt_txt}"
            + ("" if met else
               f" — {'past the ' + o.target_date + ' date' if late else 'short by ' + (f'{gap * 100:.1f}' if pct else f'{gap:.0f}') + pct}"))
        out.append({"id": o.id, "text": o.text or label,
                    "metric": label, "current": cur,
                    "target": o.target, "status": status,
                    "detail": detail})
    return out
