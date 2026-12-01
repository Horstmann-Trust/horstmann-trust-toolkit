"""Module E — institution update forms (offline path).

The desktop distribution has no server, so forms travel as versioned
JSON packages: issue -> holder fills -> import -> per-field review
queue -> atomic apply. Security rules honoured offline:

- package carries programme/cycle/institution/request ids + the data
  revision it was built on; re-importing the same file is idempotent
- a checksum detects corruption; it is NOT sender proof — review is
- tampered/mis-scoped submissions are quarantined, never partially
  applied (E04)
- accepted changes apply atomically through Animal.set() and bump
  data_rev so dependent results invalidate
"""
from __future__ import annotations

import hashlib
import json
import os

from . import model as M
from .store import now_iso

PKG_FORMAT = 1
# a return is a small JSON form — refuse anything that isn't
MAX_RETURN_BYTES = 50 * 1024 * 1024
# fields an institution may propose corrections on — never parentage
# or identity, which need the coordinator's own edit path
RETURN_FIELDS = ["Location", "Dead", "DeathDate", "BirthDate",
                 "LocalID", "HouseName", "Notes"]


def issue_return(store, sb, institution: str, period: str, *,
                 cycle_id="", actor="local", questions=None) -> tuple:
    """Build the prefilled package + request record. Returns
    (UpdateRequest, package_dict). `questions` (from
    requests.build_questions) adds the recommendation/breeding/
    data-question sections to the same package."""
    animals = [a for a in sb.animals
               if (a.location or "") == institution]
    rows = []
    for a in animals:
        rows.append({
            "id": a.id,
            "values": {f: a.display(f) for f in RETURN_FIELDS},
            "info": {                 # display-only identification
                "sex": a.sex[1], "born": a.birth_raw,
                "gan": a.gan, "local": a.local_id,
                "dead": bool(a.dead or a.death)},
            "confirm": "",            # holder: yes|no|unknown
            "proposed": {},           # field -> new value
            "comments": "",
        })
    questions = list(questions or [])
    req = M.UpdateRequest(
        id=store.new_id("ureq"), cycle_id=cycle_id,
        institution=institution, issued_at=now_iso(),
        issued_by=actor, period=period, base_rev=store.data_rev,
        question_count=len(questions))
    pkg = {
        "marker": "ht_return",
        "format": PKG_FORMAT,
        "programme": store.programme.name,
        "programme_id": store.programme.id,
        "cycle_id": cycle_id,
        "request_id": req.id,
        "institution": institution,
        "period": period,
        "issued_at": req.issued_at,
        "base_rev": store.data_rev,
        "fields": RETURN_FIELDS,
        "animals": rows,
        "questions": questions,       # rec/breeding/data asks
        "new_births": [],             # holder may add unknown-ID rows
        "instructions": "For each animal: confirm=yes if the values "
                        "are right, unknown if you cannot tell, "
                        "otherwise put corrections in 'proposed'. "
                        "Answer each question in its 'answer' field "
                        "with any detail in 'comment'. "
                        "New births go in new_births with a temporary "
                        "local id.",
    }
    pkg["checksum"] = _checksum(pkg)
    store.update_requests.append(req)
    store.log(actor, "issue", "UpdateRequest", req.id,
              f"{institution} · {len(rows)} animals")
    return req, pkg


def _checksum(pkg: dict) -> str:
    d = {k: v for k, v in pkg.items() if k != "checksum"}
    return hashlib.sha256(
        json.dumps(d, sort_keys=True).encode("utf-8")).hexdigest()


def import_return(store, path: str, sb=None, *, actor="local"
                  ) -> M.UpdateSubmission:
    """Read a submitted return file. Scope + integrity checks happen
    here — failures quarantine the submission, never mutate records."""
    try:
        if os.path.getsize(path) > MAX_RETURN_BYTES:
            raise ValueError(
                f"return file is "
                f"{os.path.getsize(path) // 1_000_000} MB — returns "
                f"are small JSON forms; refusing")
        pkg = json.loads(open(path, encoding="utf-8").read())
    except (OSError, ValueError) as ex:
        raise ValueError(f"cannot read return file: {ex}")
    if not isinstance(pkg, dict) or pkg.get("marker") not in ("ht_return", "pmx_return"):
        raise ValueError("not a Horstmann Trust Toolkit return package")
    if int(pkg.get("format", 0)) > PKG_FORMAT:
        raise ValueError(
            f"return package format v{pkg['format']} is newer than "
            f"this app understands (v{PKG_FORMAT})")
    req = store.request(pkg.get("request_id", ""))
    if req is None:
        raise ValueError("return references no issued request — "
                         "refusing unscoped data")
    if pkg.get("institution") != req.institution:
        raise ValueError(
            f"return is for {pkg.get('institution')} but the request "
            f"was issued to {req.institution} — refusing")
    ok = pkg.get("checksum") == _checksum(pkg)
    # E02 — identical re-import must not duplicate
    prev = next((s for s in store.submissions
                 if s.request_id == req.id
                 and s.state != "rejected"), None)
    if prev is not None:
        prev_rows = json.dumps(prev.rows, sort_keys=True)
        new_rows = json.dumps(pkg.get("animals") or [], sort_keys=True)
        if prev_rows == new_rows:
            store.log(actor, "dup-return", "UpdateSubmission",
                      prev.id, "identical re-import ignored")
            return prev
    sub = M.UpdateSubmission(
        id=store.new_id("usub"), request_id=req.id,
        received_at=now_iso(), checksum_ok=ok,
        base_rev=int(pkg.get("base_rev", -1)), source=path,
        state="pending", rows=list(pkg.get("animals") or []))
    store.submissions.append(sub)
    req.state = "submitted"
    # build the pending reconciliation rows
    for row in sub.rows:
        aid = row.get("id", "")
        for f in RETURN_FIELDS:
            old = ""
            if sb is not None and aid in sb.by_id:
                old = sb.by_id[aid].display(f)
            prop = (row.get("proposed") or {}).get(f)
            if prop is None or prop == "" or prop == old:
                continue
            store.recon.append(M.ReconDecision(
                id=store.new_id("rec_d"), submission_id=sub.id,
                field_key=f"animal:{aid}:{f}", old=str(old),
                proposed=str(prop)))
    # new births get temporary local ids and enter the same review
    # queue — accepting one does NOT create an animal automatically,
    # it raises a coordinator action (spec: pending reconciliation)
    for nb in pkg.get("new_births") or []:
        if not isinstance(nb, dict):
            continue
        lid = str(nb.get("local_id") or nb.get("id") or "").strip()
        if not lid:
            continue
        store.recon.append(M.ReconDecision(
            id=store.new_id("rec_d"), submission_id=sub.id,
            field_key=f"new_birth:{lid}", old="",
            proposed=json.dumps(nb, sort_keys=True)))
    # question answers — the non-holdings sections of the pack.
    # Recommendation answers update the tracker's response state;
    # answers naming a reviewable field enter the recon queue like
    # any other correction; everything else stays on the submission
    # for the coordinator to action (parentage/identity questions
    # deliberately do not auto-map — E03 keeps those human-reviewed).
    answered = 0
    for q in pkg.get("questions") or []:
        if not isinstance(q, dict):
            continue
        ans = str(q.get("answer") or "").strip()
        com = str(q.get("comment") or "").strip()
        if not ans and not com:
            continue
        answered += 1
        if q.get("section") == "recommendations" and q.get("rec_id"):
            from . import tracker as trk
            states = {s.value for s in M.RespState}
            if ans.lower() in {s.lower() for s in states}:
                canon = next(s for s in states
                             if s.lower() == ans.lower())
                try:
                    trk.set_response(store, q["rec_id"],
                                     req.institution, canon,
                                     note=com, actor=actor)
                except ValueError:
                    pass
                continue
        fld = str(q.get("field") or "")
        aids = q.get("animal_ids") or []
        aid = str(q.get("animal_id") or (aids[0] if aids else "")
                  or "")
        if fld in RETURN_FIELDS and aid and ans:
            old = ""
            if sb is not None and aid in sb.by_id:
                old = sb.by_id[aid].display(fld)
            if ans != old:
                store.recon.append(M.ReconDecision(
                    id=store.new_id("rec_d"), submission_id=sub.id,
                    field_key=f"animal:{aid}:{fld}", old=str(old),
                    proposed=ans))
                continue
        sub.answers.append({
            "qid": str(q.get("qid") or ""),
            "section": str(q.get("section") or ""),
            "question": str(q.get("text") or ""),
            "animals": list(q.get("animal_ids") or []),
            "answer": ans, "comment": com})
    if sub.answers:
        from . import attention as attn
        attn._upsert(
            store, f"answers:{sub.id}", M.AttnQueue.DATA.value,
            "medium",
            f"{len(sub.answers)} question answer(s) from "
            f"{req.institution} need review",
            "The return answered programme questions that are not "
            "field corrections (breeding outcomes, parentage leads, "
            "status confirmations). Review them against the "
            "submission in the Updates tab.",
            "return:answers", institution=req.institution,
            data_rev=store.data_rev)
    store.log(actor, "import", "UpdateSubmission", sub.id,
              f"{len(sub.rows)} rows · {answered} answers · checksum "
              f"{'ok' if ok else 'FAILED'}")
    return sub


def pending_decisions(store, submission_id: str = "") -> list:
    return [d for d in store.recon
            if d.decision == "pending"
            and (not submission_id or d.submission_id == submission_id)]


def decide_field(store, decision_id: str, verdict: str, *,
                 reviewer="", note="") -> M.ReconDecision:
    d = next((x for x in store.recon if x.id == decision_id), None)
    if not d:
        raise ValueError(f"no reconciliation row {decision_id}")
    if verdict not in ("accept", "reject", "clarify"):
        raise ValueError("verdict is accept|reject|clarify")
    d.decision = verdict
    d.reviewer = reviewer or "local"
    d.date = now_iso()[:10]
    d.note = note
    store.log(reviewer, f"recon:{verdict}", "ReconDecision",
              decision_id, d.field_key)
    return d


def apply_accepted(store, sb, submission_id: str, *,
                   actor="local") -> int:
    """Apply all accepted decisions atomically. A mid-apply failure
    rolls the animal back so a submission never half-lands (E04)."""
    sub = store.submission(submission_id)
    if not sub:
        raise ValueError(f"no submission {submission_id}")
    if sub.state == "applied":
        return 0
    if sub.state == "rejected":
        raise ValueError("submission was rejected — nothing to apply")
    if not sub.checksum_ok:
        raise ValueError("checksum failed — quarantined, review the "
                         "file before applying anything")
    if sub.base_rev != store.data_rev:
        raise ValueError(
            f"submission was built on data revision {sub.base_rev} "
            f"but the dataset is now at {store.data_rev} — re-issue "
            f"the return or review against current records")
    decs = [d for d in store.recon
            if d.submission_id == submission_id]
    pending = [d for d in decs if d.decision == "pending"]
    if pending:
        raise ValueError(f"{len(pending)} field(s) still pending "
                         f"review")
    applied = 0
    for d in decs:
        if d.decision != "accept":
            continue
        if d.field_key.startswith("new_birth:"):
            # accepted birth -> coordinator registration task, not an
            # automatic animal insert (identity assignment stays human)
            from . import attention as attn
            lid = d.field_key[len("new_birth:"):]
            _req = store.request(sub.request_id)
            attn._upsert(
                store, f"new-birth:{lid}:{sub.id}",
                M.AttnQueue.DATA.value, "high",
                f"Register accepted new birth '{lid}'",
                "An institution return proposed this birth and the "
                "coordinator accepted it. Create the animal record "
                "with a real id, then resolve this item.",
                "update-return reconciliation",
                institution=_req.institution if _req else "",
                data_rev=store.data_rev)
            applied += 1
            continue
        head, f = d.field_key.rsplit(":", 1)
        aid = head[len("animal:"):] if head.startswith("animal:") \
            else head
        a = sb.by_id.get(aid)
        if a is None:
            store.log(actor, "recon-skip", "ReconDecision", d.id,
                      f"{aid} no longer in studbook")
            continue
        before = a.display(f)
        snapshot = before
        try:
            a.set(f, d.proposed)
        except Exception:
            a.set(f, snapshot)                 # roll this one back
            raise ValueError(
                f"applying {d.field_key} failed — submission left "
                f"unapplied; fix the value and retry")
        applied += 1
    if applied:
        store.data_rev += 1
        sub.state = "applied"
        req = store.request(sub.request_id)
        if req:
            req.state = "closed"
        store.log(actor, "apply", "UpdateSubmission", submission_id,
                  f"{applied} field(s) applied; data_rev="
                  f"{store.data_rev}")
    return applied
