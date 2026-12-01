"""Reply ingestion — paste an institution's email reply, get a
proposed response record.

Holders reply to instruction sheets by ordinary email. This reads
the paste, works out which institution and which approved
recommendation it's about, and proposes a response state with the
evidence line quoted. It never records anything — the coordinator
confirms or edits before set_response() runs.

Only responses that are actually AWAITING can match: a reply can
never quietly answer a question nobody asked.
"""
from __future__ import annotations

import re

from . import model as M

_DECLINE = re.compile(
    r"cannot|can'?t|unable|not able|won'?t|will not|decline|"
    r"regret|unfortunately|not possible|no longer|"
    r"won'?t be able|have to decline|must decline", re.I)

_COND = re.compile(
    r"but\b|however|provided (that )?|as long as|subject to|"
    r"only if|once (the|a|we)|until (the|we)|delay|after (the|"
    r"our|a)|if we (can|could)|we'?d need|we would need|"
    r"on condition|pending", re.I)

_ACCEPT = re.compile(
    r"happy to|can proceed|we can|we will|confirm|accept|agree|"
    r"will arrange|go ahead|proceed|fine with|okay|no objection|"
    r"yes\b|support(ed)?|we'?ll (do|arrange|organise|organize)|"
    r"glad to|on board", re.I)

_CLARIFY = re.compile(
    r"could you clarif|please clarif|can you confirm|"
    r"could you confirm|what (do|did) you mean|not sure|"
    r"question(s)? (about|regarding|on)|clarification", re.I)


def _snippet(text: str, pat: re.Pattern, span: int = 130) -> str:
    """The sentence/line containing the first pattern hit, trimmed."""
    m = pat.search(text)
    if not m:
        return ""
    s = m.start()
    lo = max(text.rfind("\n", 0, s), text.rfind(". ", 0, s),
             text.rfind("! ", 0, s)) + 1
    hi = text.find(".", m.end())
    hi = len(text) if hi < 0 else hi + 1
    return " ".join(text[lo:hi].split())[:span]


def _sentiment(text: str):
    """(proposed_state, conditions_text, evidence)."""
    if _DECLINE.search(text):
        return M.RespState.DECLINED.value, "", \
            _snippet(text, _DECLINE)
    if _COND.search(text):
        return M.RespState.ACCEPTED_COND.value, \
            _snippet(text, _COND, 200), _snippet(text, _COND)
    if _CLARIFY.search(text):
        return M.RespState.CLARIFY.value, "", \
            _snippet(text, _CLARIFY)
    if _ACCEPT.search(text):
        return M.RespState.ACCEPTED.value, "", \
            _snippet(text, _ACCEPT)
    return "", "", ""                      # unclear — user picks


def parse_reply(store, text: str, sb=None) -> list:
    """[{institution, rec_id, kind, state, conditions, evidence,
        confidence}] — proposals for awaiting responses only."""
    from . import tracker as trk
    text = text or ""
    low = text.lower()
    out = []
    for r, resp in trk.outstanding_responses(store):
        inst = resp.institution
        # the institution must be identifiable somewhere in the mail
        if not re.search(r"(?<![\w])" + re.escape(inst) + r"(?![\w])",
                         text, re.I):
            continue
        rec_id_hit = r.id.lower() in low
        # an animal id only counts as evidence if it can't pass for
        # an ordinary word — 'M' or 'we' named as ids would hit prose
        animal_hits = [a for a in r.animal_ids
                       if (any(ch.isdigit() for ch in a)
                           or len(a) >= 4)
                       and re.search(r"(?<![\w])" + re.escape(a) +
                                     r"(?![\w])", text)]
        if not rec_id_hit and not animal_hits:
            # an institution with exactly one awaiting item can be
            # matched on name alone — flagged low confidence
            sole = len([x for _, x in trk.outstanding_responses(store)
                        if x.institution == inst]) == 1
            if not sole:
                continue
            conf = "low — institution matched but no rec id or "
            "animal named"
        elif rec_id_hit and animal_hits:
            conf = "high — rec id and animal id both named"
        elif rec_id_hit:
            conf = "high — rec id named"
        else:
            conf = "medium — animal id(s) named: " \
                + ", ".join(animal_hits[:4])
        state, conditions, evidence = _sentiment(text)
        out.append({"institution": inst, "rec_id": r.id,
                    "kind": r.kind, "state": state,
                    "conditions": conditions, "evidence": evidence,
                    "confidence": conf})
    return out


def ack_draft(store, institution: str, rec_id: str,
              state: str) -> tuple:
    """(subject, body) — a short 'received and noted' reply to send
    back. Recording a response and acknowledging it are separate
    steps; this only drafts the words."""
    r = store.rec(rec_id)
    coord = store.programme.coordinator or "the coordinator"
    prog = store.programme.name or "the programme"
    kind = (r.custom_label if r and r.kind == M.RecKind.CUSTOM.value
            else (r.kind if r else "recommendation"))
    animals = "+".join(r.animal_ids) if r else ""
    subject = f"{prog}: your reply on {rec_id} — noted"
    if state == M.RespState.ACCEPTED_COND.value:
        line = ("Thank you — we've noted your acceptance and the "
                "conditions you set out. We'll confirm the details "
                "with you before anything moves.")
    elif state == M.RespState.DECLINED.value:
        line = ("Thank you for letting us know — we've recorded "
                "that this won't be possible on your side, and the "
                "committee will re-plan accordingly.")
    elif state == M.RespState.CLARIFY.value:
        line = ("Thanks for the question — we've logged it and will "
                "come back to you with an answer shortly.")
    else:
        line = "Thank you — we've recorded your response."
    body = (f"Dear {institution} team,\n\n{line}\n\n"
            f"Reference: {rec_id} ({kind}"
            f"{', ' + animals if animals else ''}).\n\n"
            f"Many thanks,\n{coord}")
    return subject, body
