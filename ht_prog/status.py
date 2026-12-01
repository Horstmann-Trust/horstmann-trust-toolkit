"""Module M — coordinator-managed animal statuses.

The "managed list": per-animal states the EEP coordinator records
(paired, planned pair, hold, do-not-breed, pending transfer,
do-not-move, excluded) that drive who is still in play for the
suggestion engines — mate matrices, breeding suggestions, pair-report
alternative lists — and which animals are committed elsewhere.

Rules honoured:
- every status names its effect; exclusions are auditable, never
  silent (the Managed list tab + explain_pair exclusions)
- a status with an `until` date stops applying once it has expired —
  expiry raises an attention item instead of silently unblocking
- paired/planned-pair lock both members: a partner committed to one
  animal cannot be suggested to another
"""
from __future__ import annotations

import datetime as dt

from . import model as M
from .store import now_iso

# Which kinds remove an animal from each suggestion scope.
BREED_BLOCKERS = frozenset({
    M.MgmtStatus.PAIRED.value,
    M.MgmtStatus.PLANNED_PAIR.value,
    M.MgmtStatus.HOLD.value,
    M.MgmtStatus.DO_NOT_BREED.value,
    M.MgmtStatus.PENDING_TRANSFER.value,
    M.MgmtStatus.EXCLUDED.value,
})
MOVE_BLOCKERS = frozenset({
    M.MgmtStatus.PAIRED.value,
    M.MgmtStatus.PLANNED_PAIR.value,
    M.MgmtStatus.HOLD.value,
    M.MgmtStatus.PENDING_TRANSFER.value,
    M.MgmtStatus.DO_NOT_MOVE.value,
    M.MgmtStatus.EXCLUDED.value,
})
PAIR_KINDS = frozenset({
    M.MgmtStatus.PAIRED.value,
    M.MgmtStatus.PLANNED_PAIR.value,
})

KIND_HELP = {
    M.MgmtStatus.PAIRED.value:
        "currently paired — no breeding or move suggestions; the "
        "partner is locked too",
    M.MgmtStatus.PLANNED_PAIR.value:
        "committed pairing — both animals leave all suggestion lists",
    M.MgmtStatus.HOLD.value:
        "out of play until the review date — no suggestions either "
        "way",
    M.MgmtStatus.DO_NOT_BREED.value:
        "no breeding suggestions; may still be transferred",
    M.MgmtStatus.PENDING_TRANSFER.value:
        "move already committed — no new breeding or move suggestions",
    M.MgmtStatus.DO_NOT_MOVE.value:
        "stays put — no transfer suggestions; may still breed",
    M.MgmtStatus.EXCLUDED.value:
        "excluded from every suggestion list",
}
KINDS = tuple(M.MgmtStatus)


def _today(today=None) -> str:
    return today or dt.date.today().isoformat()


def _expired(s, today) -> bool:
    return bool(s.until) and s.until < today


def active(store, today=None) -> list:
    """Status records still in force — `until` dates in the past
    mean the status has lapsed (it stays on record for audit)."""
    t = _today(today)
    return [s for s in store.statuses if not _expired(s, t)]


def expiring(store, today=None, within=30) -> list:
    """Records needing coordinator attention: already expired, or
    expiring inside `within` days."""
    t = dt.date.fromisoformat(_today(today))
    horizon = (t + dt.timedelta(days=within)).isoformat()
    out = []
    for s in store.statuses:
        if s.until and s.until <= horizon:
            out.append(s)
    return out


def set_status(store, animal_id, kind, actor, partner="",
               institution="", reason="", until=""):
    """Upsert one (animal, kind) record. Returns the record."""
    animal_id = str(animal_id).strip()
    if not animal_id:
        raise ValueError("animal ID is required")
    if kind not in KIND_HELP:
        raise ValueError(
            f"unknown status '{kind}' — one of: "
            + ", ".join(KIND_HELP))
    partner = str(partner).strip()
    institution = str(institution).strip()
    if kind in PAIR_KINDS:
        if not partner:
            raise ValueError(f"'{kind}' needs a partner animal ID")
        if partner == animal_id:
            raise ValueError("an animal cannot be paired with itself")
    if kind == M.MgmtStatus.PENDING_TRANSFER.value and not institution:
        raise ValueError("'pending transfer' needs a destination "
                         "institution")
    if until:
        try:
            dt.date.fromisoformat(until)
        except ValueError:
            raise ValueError(
                f"until must be an ISO date (YYYY-MM-DD), got "
                f"'{until}'")
    rec = next((s for s in store.statuses
                if s.animal_id == animal_id and s.kind == kind), None)
    verb = "updated" if rec else "set"
    if rec is None:
        rec = M.ManagedStatus(id=store.new_id("mst"),
                              animal_id=animal_id, kind=kind)
        store.statuses.append(rec)
    rec.partner, rec.institution = partner, institution
    rec.reason, rec.until = reason or "", until or ""
    rec.set_by, rec.set_on = actor or "local", now_iso()
    rec.history.append({
        "when": rec.set_on, "actor": rec.set_by, "event": verb,
        "partner": partner, "institution": institution,
        "reason": rec.reason, "until": rec.until})
    detail = f"{animal_id}: {kind}"
    if partner:
        detail += f" with {partner}"
    if institution:
        detail += f" -> {institution}"
    if rec.until:
        detail += f" until {rec.until}"
    store.log(actor, f"status.{verb}", "ManagedStatus", rec.id,
              detail)
    return rec


def clear_status(store, status_id, actor=""):
    """Remove a status record (the audit log keeps the history)."""
    rec = store.status(status_id)
    if rec is None:
        raise ValueError(f"no status {status_id!r}")
    rec.history.append({"when": now_iso(), "actor": actor or "local",
                        "event": "cleared"})
    store.statuses.remove(rec)
    store.log(actor, "status.clear", "ManagedStatus", rec.id,
              f"{rec.animal_id}: {rec.kind}")


def excluded_ids(store, scope="breed", today=None) -> set:
    """Animal IDs the suggestion engines must withhold for `scope`
    ('breed' = mate matrices, breeding suggestions, pair-report
    candidate lists; 'move' = transfer suggestions). Paired/planned
    animals lock their partner as well."""
    blockers = BREED_BLOCKERS if scope == "breed" else MOVE_BLOCKERS
    out = set()
    for s in active(store, today):
        if s.kind in blockers:
            out.add(s.animal_id)
            if s.kind in PAIR_KINDS and s.partner:
                out.add(s.partner)
    return out


def notes(store, animal_ids=None, today=None) -> dict:
    """animal_id -> human-readable status string for report
    annotation, e.g. 'paired with 1102' / 'hold until 2026-06'."""
    want = set(map(str, animal_ids)) if animal_ids else None
    out = {}
    for s in active(store, today):
        if want is not None and s.animal_id not in want:
            continue
        txt = s.kind
        if s.partner:
            txt += f" with {s.partner}"
        if s.institution:
            txt += f" -> {s.institution}"
        if s.until:
            txt += f" until {s.until}"
        if s.reason:
            txt += f" ({s.reason})"
        out.setdefault(s.animal_id, []).append(txt)
    return {k: "; ".join(v) for k, v in out.items()}


def pair_registry(store, today=None) -> list:
    """Current + planned pairings — (animal, partner, kind, set_on)."""
    return [{"animal": s.animal_id, "partner": s.partner,
             "kind": s.kind, "set_on": s.set_on,
             "reason": s.reason}
            for s in active(store, today)
            if s.kind in PAIR_KINDS]


def conflicts(store, today=None) -> list:
    """Managed-status contradictions worth an attention item:
    (subject, detail) pairs."""
    out = []
    act = active(store, today)
    by_animal = {}
    for s in act:
        by_animal.setdefault(s.animal_id, []).append(s)
    seen_pairs = set()
    for animal_id, recs in by_animal.items():
        kinds = {x.kind for x in recs}
        if M.MgmtStatus.PAIRED.value in kinds \
                and M.MgmtStatus.DO_NOT_BREED.value in kinds:
            out.append((animal_id,
                        "paired but also 'do not breed' — "
                        "clarify intent"))
    for s in act:
        if s.kind == M.MgmtStatus.PLANNED_PAIR.value and s.partner:
            # partner promised to someone else
            for ps in by_animal.get(s.partner, []):
                if ps.kind == M.MgmtStatus.PLANNED_PAIR.value \
                        and ps.partner and ps.partner != s.animal_id:
                    key = tuple(sorted((s.animal_id, s.partner,
                                        ps.partner)))
                    if key not in seen_pairs:
                        seen_pairs.add(key)
                        out.append(
                            (s.animal_id,
                             f"planned pair with {s.partner}, but "
                             f"{s.partner} is planned with "
                             f"{ps.partner}"))
    return out
