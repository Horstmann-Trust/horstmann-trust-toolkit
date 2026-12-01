"""Institution request packs — the outbound half of the update-return
loop.

`issue_return` (updates.py) ships a holdings-confirmation form. This
module widens that one file into a full request pack so a coordinator
can ask, in a single send:

- HOLDINGS        — the existing per-animal confirm/correct rows
- RECOMMENDATIONS — approved recs awaiting their response (accept /
                    accept with conditions / decline / clarify)
- TRANSFERS       — pending moves that need their confirmation
- BREEDING        — co-located pairs: did they breed, what came of it
- DATA QUESTIONS  — gaps only the holder can fill: unsexed birds,
                    missing dates, unknown parentage (with candidate
                    lists where the studbook has them)

Everything is still one versioned, checksummed JSON package through
`updates.issue_return`/`import_return`; answers to reviewable fields
land in the same reconciliation queue as corrections, recommendation
answers update the tracker directly, and the rest stay on the
submission for coordinator action. `render_form` produces the
human-readable version for email/print when a holder can't handle the
JSON.
"""
from __future__ import annotations

import datetime as dt
import io
from csv import writer

from . import model as M
from . import updates
from .store import now_iso


def build_questions(store, sb, institution: str, res=None,
                    period: str = "") -> list:
    """Everything this institution needs to answer, as plain dicts —
    {qid, section, text, animal_ids, rec_id?, field?, options,
    answer, comment}. Fields map to RETURN_FIELDS where the answer is
    a legitimate holder correction; identity/parentage questions stay
    free-text and are never auto-applied."""
    from ht_qc.models import classify_parent, decode_sex
    qs = []

    # ---- recommendations awaiting their response ------------------
    for r in store.recommendations:
        if r.decision_state != M.DecState.APPROVED.value:
            continue
        involved = institution in r.institutions or any(
            (sb.by_id.get(str(aid)) is not None
             and sb.by_id[str(aid)].location == institution)
            for aid in r.animal_ids)
        if not involved:
            continue
        resp = next((x for x in r.responses
                     if x.institution == institution), None)
        if resp is not None \
                and resp.state != M.RespState.AWAITING.value:
            continue
        qs.append({
            "qid": f"rec:{r.id}:{institution}",
            "section": "recommendations", "rec_id": r.id,
            "animal_ids": list(r.animal_ids),
            "text": (f"Recommendation {r.id} — {r.kind} "
                     f"{', '.join(map(str, r.animal_ids))}"
                     + (f" to/from {', '.join(r.institutions)}"
                        if r.institutions else "")
                     + (f". Rationale: {r.rationale}"
                        if r.rationale else "")),
            "options": [s.value for s in M.RespState
                        if s is not M.RespState.AWAITING],
            "answer": "", "comment": ""})

    # ---- managed statuses involving them --------------------------
    for s in store.statuses:
        a = sb.by_id.get(s.animal_id)
        held = a is not None and a.location == institution
        dest = s.institution == institution
        if s.kind == M.MgmtStatus.PENDING_TRANSFER.value \
                and (held or dest):
            direction = ("confirm you can receive"
                         if dest else "confirm you can send")
            qs.append({
                "qid": f"xfer:{s.id}", "section": "transfers",
                "animal_ids": [s.animal_id],
                "text": (f"{s.animal_id} is committed to transfer "
                         f"{('to ' + s.institution) if s.institution else ''}"
                         f" — {direction}; what is your timeline?"),
                "options": ["confirmed", "delayed", "cannot do",
                            "clarification needed"],
                "answer": "", "comment": ""})
        elif held and s.kind == M.MgmtStatus.HOLD.value:
            qs.append({
                "qid": f"hold:{s.id}", "section": "status",
                "animal_ids": [s.animal_id],
                "text": (f"{s.animal_id} is on hold"
                         + (f" until {s.until}" if s.until else "")
                         + (f" ({s.reason})" if s.reason else "")
                         + " — still required?"),
                "options": ["still required", "can be lifted",
                            "extend", "clarification needed"],
                "answer": "", "comment": ""})
        elif held and s.kind == M.MgmtStatus.PAIRED.value:
            qs.append({
                "qid": f"pair:{s.id}", "section": "status",
                "animal_ids": [s.animal_id, s.partner],
                "text": (f"{s.animal_id} is recorded as paired with "
                         f"{s.partner} — still together and bonded?"),
                "options": ["still paired", "separated",
                            "bonded but not breeding", "unknown"],
                "answer": "", "comment": ""})

    # ---- breeding outcomes: co-located opposite-sex pairs ----------
    if res is not None:
        from ht_gen import planning as pl
        pool = list(res.pool_idx) if res.pool_idx is not None else []
        males = [i for i in pool
                 if res.animals[int(i)].sex[0] in pl.FERTILE_MALE
                 and res.animals[int(i)].location == institution
                 and pl.breeding_eligible(res, int(i))]
        females = [i for i in pool
                   if res.animals[int(i)].sex[0] in pl.FERTILE_FEMALE
                   and res.animals[int(i)].location == institution
                   and pl.breeding_eligible(res, int(i))]
        yr = period[:4] if period else now_iso()[:4]
        asked = 0
        done = False
        for mi in males:
            if done:
                break
            for fi in females:
                if asked >= 40:
                    qs.append({
                        "qid": "breed:more", "section": "breeding",
                        "animal_ids": [],
                        "text": ("This site holds more co-located "
                                 "breeding pairs than the form lists "
                                 "individually — report any other "
                                 "breeding attempts in comments."),
                        "options": [], "answer": "", "comment": ""})
                    done = True
                    break
                s_id, d_id = res.animals[mi].id, res.animals[fi].id
                covered = any(
                    t.sire_id == s_id and t.dam_id == d_id
                    and t.institution == institution
                    and (not yr or t.season.startswith(yr)
                         or t.period_from.startswith(yr))
                    for t in store.attempts)
                if covered:
                    continue
                asked += 1
                qs.append({
                    "qid": f"breed:{s_id}:{d_id}",
                    "section": "breeding",
                    "animal_ids": [s_id, d_id],
                    "text": (f"Did {s_id} × {d_id} breed this period? "
                             "If yes: offspring count, outcome, "
                             "rearing method (parent/hand/foster)."),
                    "options": ["bred — offspring produced",
                                "paired — no offspring",
                                "not observed together",
                                "not applicable", "unknown"],
                    "answer": "", "comment": ""})

    # ---- data questions on their animals --------------------------
    for a in sb.animals:
        if (a.location or "") != institution:
            continue
        code = a.sex[0]
        if code is None:
            qs.append({
                "qid": f"data:sex:{a.id}", "section": "data",
                "animal_ids": [a.id],
                "text": f"What is the sex of {a.id}? "
                        f"(recorded: {a.sex[1].lower()})",
                "options": ["male", "female", "still unknown"],
                "answer": "", "comment": ""})
        if not a.birth_raw:
            qs.append({
                "qid": f"data:birth:{a.id}", "section": "data",
                "animal_ids": [a.id],
                "field": "BirthDate",
                "text": f"Hatch/birth date for {a.id}? "
                        "(none recorded)",
                "options": [], "answer": "", "comment": ""})
        if (a.dead or a.death) and not a.death_raw:
            qs.append({
                "qid": f"data:death:{a.id}", "section": "data",
                "animal_ids": [a.id],
                "field": "DeathDate",
                "text": f"{a.id} is recorded dead — date of death "
                        "and cause if known?",
                "options": [], "answer": "", "comment": ""})
        for kind, val, cands in (("sire", a.sire, a.sire_candidates),
                                 ("dam", a.dam, a.dam_candidates)):
            cls = classify_parent(val)
            if cls == "id":
                continue                    # concrete — nothing to ask
            cand_txt = ""
            if cands:
                cand_txt = (" Candidates: " + ", ".join(
                    f"{c.pid} ({c.prob:.0%})" if c.prob is not None
                    else c.pid for c in cands) + ".")
            qs.append({
                "qid": f"data:{kind}:{a.id}", "section": "data",
                "animal_ids": [a.id],
                "text": (f"{a.id}'s {kind} is recorded as "
                         f"'{val or 'blank'}' — do keeper records "
                         f"identify the {kind}?{cand_txt}"),
                "options": [], "answer": "", "comment": ""})
    return qs


def issue_pack(store, sb, institution: str, period: str, *,
               cycle_id="", res=None, actor="local") -> tuple:
    """Full request pack for one institution: holdings rows plus the
    question sections, in the same checksummed package."""
    qs = build_questions(store, sb, institution, res=res,
                         period=period)
    return updates.issue_return(
        store, sb, institution, period, cycle_id=cycle_id,
        actor=actor, questions=qs)


def issue_all(store, sb, period: str, *, cycle_id="", res=None,
              actor="local") -> dict:
    """One click — a pack per institution that holds at least one
    animal. Returns {institution: (UpdateRequest, package)}."""
    insts = sorted({a.location for a in sb.animals if a.location})
    out = {}
    for inst in insts:
        out[inst] = issue_pack(store, sb, inst, period,
                               cycle_id=cycle_id, res=res, actor=actor)
    return out


# ---------------------------------------------------------------------------
# Human-readable rendering
# ---------------------------------------------------------------------------
_SECTIONS = (("recommendations", "RECOMMENDATIONS — your decision"),
             ("transfers", "TRANSFERS — confirm"),
             ("status", "MANAGED STATUSES — confirm"),
             ("breeding", "BREEDING OUTCOMES this period"),
             ("data", "DATA QUESTIONS — gaps only you can fill"))


def render_form(pkg: dict) -> str:
    """Plain-text version of a pack — paste into an email or print."""
    L = []
    L.append(f"EEP UPDATE REQUEST — {pkg.get('institution', '')}")
    L.append(f"Programme: {pkg.get('programme', '')} · "
             f"Period: {pkg.get('period', '')} · "
             f"Issued: {str(pkg.get('issued_at', ''))[:10]} · "
             f"Ref: {pkg.get('request_id', '')}")
    L.append("")
    L.append(pkg.get("instructions", ""))
    L.append("")
    L.append("=" * 72)
    L.append("1) HOLDINGS — please confirm each animal, or correct the "
             "values")
    L.append("=" * 72)
    for row in pkg.get("animals", []):
        v = row.get("values", {})
        inf = row.get("info") or {}
        L.append(f"  {row.get('id', ''):<10} {inf.get('sex', '?'):<8}"
                 f"  born {v.get('BirthDate', '?')}"
                 f"  house {v.get('HouseName', '—')}"
                 f"  GAN {inf.get('gan') or '—'}"
                 + ("  [recorded dead]" if inf.get("dead") else ""))
        L.append(f"      confirm [yes/no/unknown]: ____   "
                 f"correction / comment: ____")
    qs = list(pkg.get("questions") or [])
    for i, (sec, label) in enumerate(_SECTIONS, start=2):
        items = [q for q in qs if q.get("section") == sec]
        if not items:
            continue
        L.append("")
        L.append("=" * 72)
        L.append(f"{i}) {label}")
        L.append("=" * 72)
        for q in items:
            L.append(f"  {q.get('text', '')}")
            if q.get("options"):
                L.append("      [ " + " / ".join(q["options"]) + " ]")
            L.append("      answer: ____   comment: ____")
    if pkg.get("new_births") is not None:
        L.append("")
        L.append("=" * 72)
        L.append("NEW BIRTHS / ARRIVALS NOT LISTED ABOVE")
        L.append("=" * 72)
        L.append("  id (temp): ____  sex: ____  hatch date: ____  "
                 "parents: ____")
    L.append("")
    L.append("Return to the EEP coordinator when complete. Thank you.")
    return "\n".join(L)


def render_csv(pkg: dict) -> str:
    """Spreadsheet version — one flat row per question and per
    holding, with answer/comment columns to fill."""
    buf = io.StringIO()
    w = writer(buf)
    w.writerow(["section", "ref", "animals", "item",
                "current_value", "options", "answer", "comment"])
    for row in pkg.get("animals", []):
        cur = "; ".join(f"{k}={v}" for k, v in
                        (row.get("values") or {}).items() if v)
        w.writerow(["holdings", row.get("id", ""),
                    row.get("id", ""), "confirm holdings row",
                    cur, "yes|no|unknown", row.get("confirm", ""),
                    row.get("comments", "")])
    for q in pkg.get("questions") or []:
        w.writerow([q.get("section", ""), q.get("qid", ""),
                    "+".join(map(str, q.get("animal_ids") or [])),
                    q.get("text", ""), "",
                    "|".join(q.get("options") or []),
                    q.get("answer", ""), q.get("comment", "")])
    return buf.getvalue()


def mark_sent(store, request_id: str, when: str = "",
              actor="local"):
    """User-entered record that the pack was actually dispatched —
    a generated file proves nothing about delivery."""
    req = next((r for r in store.update_requests
                if r.id == request_id), None)
    if req is None:
        raise KeyError(f"no update request {request_id}")
    req.sent_at = when or now_iso()[:10]
    store.log(actor, "sent", "UpdateRequest", req.id,
              f"marked sent {req.sent_at} ({req.institution})")
    return req


def outstanding(store, days: int = 30, today: str = "") -> list:
    """Issued-but-unsubmitted requests older than `days`."""
    today = today or now_iso()[:10]
    out = []
    for r in store.update_requests:
        if r.state != "issued":
            continue
        age = (dt.date.fromisoformat(today)
               - dt.date.fromisoformat(r.issued_at[:10])).days \
            if r.issued_at[:10] else 0
        out.append((r, age))
    return ([(r, a) for r, a in out if a >= days],
            [(r, a) for r, a in out if a < days])
