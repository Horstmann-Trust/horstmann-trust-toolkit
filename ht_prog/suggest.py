"""Auto-draft suggestion engine — turns the current state into
proposed recommendations the coordinator only has to review.

Nothing here is a decision: every suggestion is a candidate DRAFT
with a plain-English rationale attached, deduplicated against
recommendations already on record, and managed-out animals are
never proposed. The coordinator's job stays approve / edit /
reject — the engine just does the reading.
"""
from __future__ import annotations

import datetime as dt

from . import model as M

_DONE_STATES = {M.DecState.REJECTED.value,
                M.DecState.WITHDRAWN.value}


def _open_sig(store):
    """(kind, frozenset(animal_ids)) for recs still live — drafts
    through implemented — so we never re-suggest what's already
    on the table."""
    return {(r.kind, frozenset(r.animal_ids))
            for r in store.recommendations
            if r.decision_state not in _DONE_STATES}


def _open_animals(store):
    """Every animal id that's the subject of a live rec — a
    transfer for an animal already being planned is noise."""
    return {aid for r in store.recommendations
            if r.decision_state not in _DONE_STATES
            for aid in r.animal_ids}


def draft_suggestions(store, sb, res, cycle_id="",
                      max_local=6, max_transfer=4,
                      include_rotation=True) -> list:
    """[{kind, animal_ids, institutions, rationale,
        requires_transfer, source}] — proposed drafts, best first.

    Needs the genetics result for pair suggestions; rotation
    advisories still work without it. Returns [] when the pedigree
    is blocked (nothing should be suggested from broken data)."""
    if sb is None:
        return []
    from . import status as mst
    from . import rotation as rot
    out = []
    open_sig = _open_sig(store)
    open_animals = _open_animals(store)
    managed = mst.excluded_ids(store, "breed")
    notes = mst.notes(store)

    irrep_ids = set()
    if res is not None and not res.blocked:
        from ht_gen import insurance
        irrep_ids = {r["id"] for r in insurance.irreplaceable(res)}

    # ---- breed suggestions -------------------------------------------
    if res is not None and not res.blocked:
        from ht_gen import planning
        loc_of = {a.id: (a.location or "") for a in res.animals}
        sex_of = {a.id: (a.sex[0] if a.sex else 0)
                  for a in res.animals}
        # cross-location first so "same-location" pairs stay obvious
        pairs = planning.recommendations(
            res, top=60, exclude=managed)
        local, transfer = [], []
        for k, off_mk, m, f, n_off in pairs:
            sm, dm = res.animals[m], res.animals[f]
            if sm.id in managed or dm.id in managed:
                continue
            same = (loc_of.get(sm.id) and
                    loc_of.get(sm.id) == loc_of.get(dm.id))
            boost = any(x in irrep_ids for x in (sm.id, dm.id))
            row = (not boost, k, sm.id, dm.id, same, m, f, n_off)
            (local if same else transfer).append(row)
        local.sort(key=lambda t: (t[0], t[1]))
        transfer.sort(key=lambda t: (t[0], t[1]))

        for boost, k, sid, did, same, m, f, n_off in local[:max_local]:
            if (M.RecKind.BREED.value, frozenset({sid, did})) \
                    in open_sig:
                continue
            loc = loc_of[sid]
            bits = [
                f"lowest-kinship pairing available without a "
                f"transfer — both at {loc} (pair kinship {k:.4f}, "
                f"offspring F ≈ {k:.3f})"]
            if n_off:
                bits.append(f"proven pair — {n_off} offspring "
                            "on record")
            ir = [x for x in (sid, did) if x in irrep_ids]
            if ir:
                bits.append(
                    f"{', '.join(ir)} carries founder genes few "
                    "others have — losing this animal loses the "
                    "lineage")
            out.append(dict(
                kind=M.RecKind.BREED.value,
                animal_ids=[sid, did], institutions=[loc],
                requires_transfer="",
                pair=[sid, did],
                rationale=". ".join(bits) + ".",
                source="pair engine"))

        for boost, k, sid, did, same, m, f, n_off \
                in transfer[:max_transfer * 3]:
            if len([o for o in out if o["kind"]
                    == M.RecKind.TRANSFER.value]) >= max_transfer:
                break
            # move the male to the female — conventional, and the
            # rationale says so explicitly
            mover, stayer = sid, did
            src, dst = loc_of[mover], loc_of[stayer]
            if not src or not dst:
                continue
            if mover in open_animals:
                continue
            bits = [
                f"move {mover} {src} → {dst} to pair with "
                f"{stayer} — pair kinship {k:.4f} (offspring "
                f"F ≈ {k:.3f}), better than the local options "
                "found"]
            ir = [x for x in (sid, did) if x in irrep_ids]
            if ir:
                bits.append(
                    f"{', '.join(ir)} is on the irreplaceable "
                    "list — this pairing protects the lineage")
            out.append(dict(
                kind=M.RecKind.TRANSFER.value,
                animal_ids=[mover], institutions=[src, dst],
                requires_transfer=src,
                pair=[mover, stayer],
                rationale=". ".join(bits) + ".",
                source="pair engine"))

        # irreplaceable animals nobody suggested a pairing for
        paired = {aid for s in out for aid in s["animal_ids"]}
        lonely = sorted(irrep_ids - paired - managed)
        for aid in lonely:
            if (M.RecKind.REVIEW.value, frozenset({aid})) \
                    in open_sig:
                continue
            a = sb.by_id.get(aid)
            if a is None or a.dead:
                continue
            out.append(dict(
                kind=M.RecKind.REVIEW.value,
                animal_ids=[aid],
                institutions=[loc_of.get(aid) or
                              (a.location or "")],
                requires_transfer="",
                rationale=(
                    f"{aid} carries founder genes held by few or "
                    "no descendants, but no clean pairing was "
                    "found this round — committee attention "
                    "needed, not an automatic pairing."),
                source="irreplaceability scan"))

    # ---- rotation reviews ---------------------------------------------
    if include_rotation:
        for adv in rot.advisories(store, sb, res):
            ids = [adv["sire"], adv["dam"]]
            if any(x in managed for x in ids):
                continue
            if (M.RecKind.REVIEW.value, frozenset(ids)) in open_sig:
                continue
            out.append(dict(
                kind=M.RecKind.REVIEW.value,
                animal_ids=ids,
                institutions=[adv.get("location") or ""],
                requires_transfer="",
                pair=ids,
                rationale=(
                    f"consider splitting {adv['sire']} × "
                    f"{adv['dam']} — {'; '.join(adv['reasons'])}. "
                    "Advisory only; resting the pair is a "
                    "committee call, not a calculation."),
                source="rotation advisory"))
    return out


def pair_cells(store, sb, res, location=None):
    """{(male_idx, female_idx)} — matrix cells carrying an engine
    suggestion, so the marker lands where the holder is already
    looking. `location` keeps only pairs involving that collection."""
    if res is None or res.blocked or sb is None:
        return set()
    loc_of = {a.id: (a.location or "") for a in res.animals}
    out = set()
    for s in draft_suggestions(store, sb, res):
        pair = s.get("pair") or s.get("animal_ids")
        if not pair or len(pair) != 2:
            continue
        if location and location not in \
                (loc_of.get(pair[0]), loc_of.get(pair[1])):
            continue
        m = res.index.get(pair[0])
        f = res.index.get(pair[1])
        if m is not None and f is not None:
            out.add((m, f))
    return out


def instruction_email(store, sb, inst, cycle_id="", res=None) -> tuple:
    """(to, subject, body) — cover email summarising the approved
    instruction sheet for one collection. Compose-once-and-edit:
    the holder reads, tweaks, pastes."""
    from . import masterplan as mp
    sheet = mp.build_sheet(store, sb, res, inst, cycle_id)
    name = store.programme.name or "EEP"
    coord = store.programme.coordinator or "the programme coordinator"
    contact = next((i for i in store.programme.institutions
                    if i.code == inst), None)
    to = contact.contact_email if contact else ""
    subject = f"{name}: this cycle's instructions for {inst}"
    heads = []
    if sheet["breed"]:
        heads.append(f"  - {len(sheet['breed'])} approved breeding "
                     "instruction(s)")
    if sheet["send"]:
        heads.append(f"  - {len(sheet['send'])} animal(s) to send "
                     "to another collection")
    if sheet["expect"]:
        heads.append(f"  - {len(sheet['expect'])} animal(s) "
                     "expected to arrive")
    if sheet["do_not_breed"]:
        heads.append(f"  - {len(sheet['do_not_breed'])} animal(s) "
                     "marked do-not-breed")
    if sheet["open_items"]:
        heads.append(f"  - {len(sheet['open_items'])} item(s) still "
                     "awaiting your reply")
    body = "\n".join(
        [f"Dear {inst} team,", "",
         f"Please find attached your {name} instruction sheet for "
         f"this cycle. In short, we are asking {inst} for:", ""]
        + (heads or ["  - no new actions this cycle — the sheet "
                     "confirms your holdings and current status"])
        + ["",
           "The sheet lists every item with its reference. Anything "
           "marked 'awaiting response' needs your reply before it "
           "counts as confirmed — a quick yes/no is all we need.",
           "",
           "If anything on our side looks wrong, reply and we'll "
           "correct it.", "",
           "Many thanks,", coord])
    return to, subject, body


def chase_list(store, today="") -> list:
    """[{institution, to, days_late, owes}] — collections that owe
    a reply or a return, worst first. `owes` lists plain-English
    items; `to` is the recorded contact email (may be blank)."""
    from . import tracker as trk
    from . import scorecards as sc
    from .store import now_iso
    today = today or now_iso()[:10]
    contact = {i.code: (i.contact_email or i.contact_name or "")
               for i in store.programme.institutions}
    owes = {}

    def add(inst, item):
        owes.setdefault(inst, []).append(item)

    for r, resp in trk.outstanding_responses(store):
        add(resp.institution,
            f"recommendation {r.id} ({r.kind}) — approved "
            f"{(r.updated or '')[:10] or '?'}, no reply recorded")
    # replied 'yes' and then silence — either it didn't happen, or
    # it happened and nobody told us; both need an answer
    from . import followthrough as ft
    for s in ft.stalled(store, today, min_age_days=30):
        for resp in s["rec"].responses:
            if resp.state in (M.RespState.ACCEPTED.value,
                              M.RespState.ACCEPTED_COND.value) \
                    and resp.institution:
                add(resp.institution,
                    f"recommendation {s['rec'].id} "
                    f"({s['rec'].kind}) — accepted "
                    f"{resp.date or s['approved']}, no progress "
                    "recorded. Has it happened?")
    for rq in store.update_requests:
        if rq.sent_at and rq.state == "issued":
            days = (dt.date.fromisoformat(today)
                    - dt.date.fromisoformat(
                        rq.sent_at[:10])).days \
                if rq.sent_at[:4].isdigit() else 0
            add(rq.institution,
                f"data return {rq.id} for {rq.period} — sent "
                f"{rq.sent_at[:10]}, {days} day(s) ago")
    for c in sc.all_scorecards(store, None, today):
        if c["answers_unreviewed"]:
            add(c["institution"],
                f"{c['answers_unreviewed']} clarification "
                "question(s) still open from your last return")

    rows = []
    for inst, items in owes.items():
        rows.append(dict(institution=inst,
                         to=contact.get(inst, ""),
                         items=items,
                         n=len(items)))
    rows.sort(key=lambda r: -r["n"])
    return rows


def chase_email(store, inst, items, coordinator="") -> tuple:
    """(subject, body) — a plain-English chase email for one
    institution. No promises the data doesn't support."""
    name = store.programme.name or "the EEP"
    lines = "\n".join(f"  - {i}" for i in items)
    subj = f"{name}: outstanding items for {inst}"
    body = (
        f"Dear {inst} team,\n\n"
        f"A few items for {inst} are still open on the {name} "
        "programme — could you take a look when you have a "
        "moment?\n\n"
        f"{lines}\n\n"
        "If anything looks wrong on our side just reply and "
        "we'll correct it.\n\n"
        "Many thanks,\n" + (coordinator or "the programme "
                            "coordinator"))
    return subj, body
