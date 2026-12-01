"""Per-institution masterplan sheet — the collection-facing "your
2026 instructions" document.

The request pack asks each collection for information; the masterplan
tells them what to do. One sheet per institution assembled from state
the programme already tracks:

- HOLD AND CARE FOR   — their current living holdings
- BREED               — approved breeding recommendations and
                        committed pairings involving their animals
- DO NOT BREED        — animals under a do-not-breed/excluded status
                        or an approved no-breed recommendation
- SEND                — approved transfers / pending transfers they
                        hold the animal for
- EXPECT TO RECEIVE   — the same where they are the destination
- HOLDS               — hold / do-not-move statuses on their animals
- IRREPLACEABLE       — their animals flagged by the insurance scan
- OPEN ITEMS          — unanswered recommendations and overdue
                        returns sitting with this collection

Only APPROVED recommendations appear as instructions — drafts and
in-review items never leave the coordinator's desk. Every line names
its state (confirmed / awaiting your reply) so unconfirmed answers
are never presented as settled.
"""
from __future__ import annotations

from . import model as M
from . import status as mst
from .store import now_iso


def _resp_state(rec: M.Recommendation, institution: str) -> str:
    resp = next((x for x in rec.responses
                 if x.institution == institution), None)
    return resp.state if resp else "no response recorded"


def _a_text(sb, aid: str) -> str:
    a = sb.by_id.get(str(aid))
    if a is None:
        return f"{aid} (not in studbook)"
    return (f"{aid:<10} {a.sex[1]:<8} born {a.birth_raw or '?'}"
            + (f"  GAN {a.gan}" if a.gan else ""))


def build_sheet(store, sb, res, institution: str,
                cycle_id: str = "") -> dict:
    """Assemble one institution's sheet — a dict of named sections,
    each a list of plain-text lines."""
    holds = [a for a in sb.animals
             if (a.location or "") == institution
             and not a.dead and not a.death]
    hold_ids = {a.id for a in holds}

    breed, no_breed, send, expect = [], [], [], []
    for r in store.recommendations:
        if r.decision_state != M.DecState.APPROVED.value:
            continue
        if cycle_id and r.cycle_id != cycle_id:
            continue
        involved = institution in r.institutions or bool(
            hold_ids & set(r.animal_ids))
        if not involved:
            continue
        state = _resp_state(r, institution)
        subj = ", ".join(map(str, r.animal_ids))
        window = (""
                  if not (r.effective_from or r.effective_to)
                  else f" ({r.effective_from or '?'} → "
                       f"{r.effective_to or '?'})")
        line = (f"{r.id}: {subj}{window} — {state}"
                + (f" — {r.rationale}" if r.rationale else ""))
        if r.kind == M.RecKind.BREED.value:
            breed.append(line)
        elif r.kind == M.RecKind.NO_BREED.value:
            no_breed.append(line)
        elif r.kind == M.RecKind.TRANSFER.value:
            if institution in r.institutions and \
                    not (hold_ids & set(r.animal_ids)):
                expect.append(line)
            elif hold_ids & set(r.animal_ids):
                send.append(line)
            else:
                expect.append(line)
        elif r.kind == M.RecKind.MAINTAIN.value:
            breed.append(line)      # maintain = keep arrangement

    active = mst.active(store)
    dnb, holds_sec, pairs_sec = [], [], []
    for s in active:
        a = sb.by_id.get(s.animal_id)
        held = a is not None and a.id in hold_ids
        dest = s.institution == institution
        if s.kind in (M.MgmtStatus.DO_NOT_BREED.value,
                      M.MgmtStatus.EXCLUDED.value) and held:
            dnb.append(
                f"{s.animal_id} — {s.kind}"
                + (f" ({s.reason})" if s.reason else "")
                + (f" until {s.until}" if s.until else ""))
        elif s.kind == M.MgmtStatus.PENDING_TRANSFER.value:
            if held:
                send.append(f"{s.animal_id} → {s.institution} "
                            f"[committed transfer"
                            + (f", {s.reason}" if s.reason else "")
                            + "]")
            elif dest:
                expect.append(f"{s.animal_id} from "
                              f"{a.location if a else '?'} "
                              "[committed transfer"
                              + (f", {s.reason}" if s.reason else "")
                              + "]")
        elif s.kind in (M.MgmtStatus.HOLD.value,
                        M.MgmtStatus.DO_NOT_MOVE.value) and held:
            holds_sec.append(
                f"{s.animal_id} — {s.kind}"
                + (f" until {s.until}" if s.until else "")
                + (f" ({s.reason})" if s.reason else ""))
        elif s.kind in (M.MgmtStatus.PAIRED.value,
                        M.MgmtStatus.PLANNED_PAIR.value) and held:
            pairs_sec.append(
                f"{s.animal_id} × {s.partner} — {s.kind}"
                + (f" ({s.reason})" if s.reason else ""))
        elif s.kind in (M.MgmtStatus.PAIRED.value,
                        M.MgmtStatus.PLANNED_PAIR.value):
            pa = sb.by_id.get(s.partner)
            if pa is not None and pa.id in hold_ids:
                pairs_sec.append(
                    f"{s.partner} × {s.animal_id} — {s.kind} "
                    f"(partner currently at {a.location if a else '?'})")

    # irreplaceable animals at this collection
    irrep = []
    if res is not None:
        from ht_gen.insurance import irreplaceable
        loc_map = {r["id"]: r for r in irreplaceable(res)}
        for aid in sorted(hold_ids & set(loc_map)):
            r = loc_map[aid]
            irrep.append(
                f"{aid} — {r['reason']}"
                + (f"; pool loses ~{r['gd_delta'] * 100:.2f}% GD"
                   if r["gd_delta"] > 0 else ""))

    # items sitting with this collection
    open_items = []
    for r in store.recommendations:
        if r.decision_state != M.DecState.APPROVED.value:
            continue
        for resp in r.responses:
            if resp.institution == institution \
                    and resp.state == M.RespState.AWAITING.value:
                open_items.append(
                    f"reply needed: {r.id} ({r.kind})")
    for req in store.update_requests:
        if req.institution == institution and req.state == "issued":
            open_items.append(
                f"update return {req.id} "
                f"({'sent ' + req.sent_at[:10] if req.sent_at else 'issued, not yet sent'})"
                f" for period {req.period} — not yet submitted")

    return {
        "programme": store.programme.name,
        "institution": institution,
        "generated": now_iso()[:10],
        "cycle_id": cycle_id,
        "hold": [_a_text(sb, a.id) for a in
                 sorted(holds, key=lambda a: a.id)],
        "breed": sorted(set(breed)),
        "planned_pairs": pairs_sec,
        "do_not_breed": sorted(set(dnb + no_breed)),
        "send": sorted(set(send)),
        "expect": sorted(set(expect)),
        "holds": holds_sec,
        "irreplaceable": irrep,
        "open_items": open_items,
        "disclaimer": ("Instructions reflect recommendations APPROVED "
                       "by the programme. 'Awaiting response' lines "
                       "need your reply before the item counts as "
                       "confirmed. Irreplaceability is "
                       "pedigree-derived, not genomic."),
    }


_SECTION_TITLES = [
    ("hold", "HOLD AND CARE FOR — your living holdings"),
    ("breed", "BREED — approved recommendations & commitments"),
    ("planned_pairs", "PAIRED / PLANNED PAIRS"),
    ("do_not_breed", "DO NOT BREED"),
    ("send", "SEND — approved/committed outgoing moves"),
    ("expect", "EXPECT TO RECEIVE"),
    ("holds", "HOLDS — do not move / out of play"),
    ("irreplaceable", "IRREPLACEABLE ANIMALS — prioritise these"),
    ("open_items", "OPEN ITEMS WAITING ON YOU"),
]


def render_text(sheet: dict) -> str:
    L = [f"EEP MASTERPLAN — {sheet['institution']}",
         f"{sheet['programme']} · generated {sheet['generated']}"
         + (f" · cycle {sheet['cycle_id']}"
            if sheet.get("cycle_id") else ""),
         "=" * 72]
    for key, title in _SECTION_TITLES:
        lines = sheet.get(key) or []
        if not lines:
            continue
        L += ["", title, "-" * 72]
        L += [f"  {x}" for x in lines]
    if sheet.get("irreplaceable"):
        L += ["",
              "The animals listed under IRREPLACEABLE carry ancestry "
              "few or no other living animals share — prioritise their "
              "breeding opportunities and husbandry this year."]
    L += ["", sheet["disclaimer"], "",
          "Questions → the EEP coordinator. Thank you."]
    return "\n".join(L)


def render_html(sheet: dict) -> str:
    import html as H
    esc = lambda s: H.escape(str(s))
    out = ["<!doctype html><meta charset=utf-8>",
           "<style>body{font:14px/1.45 system-ui,sans-serif;"
           "max-width:880px;margin:2em auto;color:#111}"
           "h2{border-bottom:2px solid #333;padding-bottom:2px;"
           "margin-top:1.6em}li{margin:2px 0}footer{color:#555;"
           "font-size:12px;margin-top:3em;border-top:1px solid #999;"
           "padding-top:1em}</style>",
           f"<h1>EEP Masterplan — {esc(sheet['institution'])}</h1>",
           f"<p>{esc(sheet['programme'])} · generated "
           f"{esc(sheet['generated'])}"
           + (f" · cycle {esc(sheet['cycle_id'])}"
              if sheet.get("cycle_id") else "") + "</p>"]
    for key, title in _SECTION_TITLES:
        lines = sheet.get(key) or []
        if not lines:
            continue
        out.append(f"<h2>{esc(title.title())}</h2><ul>")
        out += [f"<li>{esc(x)}</li>" for x in lines]
        out.append("</ul>")
    out.append(f"<footer><p>{esc(sheet['disclaimer'])}</p>"
               "<p>Questions → the EEP coordinator.</p></footer>")
    return "\n".join(out)


def export_all(store, sb, res, out_dir: str, fmt: str = "txt",
               cycle_id: str = "", only=None) -> list:
    """One sheet per current holder (living animals) — or per the
    `only` list when a subset is wanted. Returns written paths."""
    import os
    os.makedirs(out_dir, exist_ok=True)
    insts = sorted(only) if only is not None else sorted(
        {a.location for a in sb.animals
         if a.location and not a.dead})
    paths = []
    ext = "html" if fmt == "html" else "txt"
    for inst in insts:
        sheet = build_sheet(store, sb, res, inst, cycle_id=cycle_id)
        body = (render_html(sheet) if fmt == "html"
                else render_text(sheet))
        safe = "".join(c if c.isalnum() or c in "-_" else "_"
                       for c in inst)
        path = os.path.join(out_dir, f"masterplan_{safe}.{ext}")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        paths.append(path)
    store.log("local", "masterplan:export", "institutions", out_dir,
              f"{len(paths)} {fmt} sheet(s)")
    return paths
