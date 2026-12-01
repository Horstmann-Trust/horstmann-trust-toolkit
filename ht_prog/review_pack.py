"""Module H — annual review & coordinator handover pack.

Two artefacts from one cycle snapshot:
1. a plain-language review document (markdown/HTML — Word opens it)
2. a structured machine-readable package (zip): manifest, schemas,
   data hash, decisions, settings, engine/UI versions, timestamps,
   checksums — the reproduction route

Packs are immutable once written: a correction produces a new
revision linked to the previous pack. A proposed recommendation can
never appear in the approved section (H01).
"""
from __future__ import annotations

import hashlib
import json
import os
import zipfile

from . import model as M
from .store import now_iso


def _cycle_or_raise(store, cycle_id):
    c = store.cycle(cycle_id)
    if not c:
        raise ValueError("no cycle selected — create one on the "
                         "Programme tab first")
    return c


def _holdings_appendix(store, sb, res) -> list:
    """Every living animal, grouped by collection, each described —
    id, sex, born, parents, identifiers, genetic metrics and any
    managed status. This is the 'all the animals in that collection'
    listing holders recognise."""
    from . import status as mst
    idx = res.index if res is not None else {}
    stat = {}
    for s in mst.active(store):
        stat.setdefault(s.animal_id, []).append(
            s.kind + (f" until {s.until}" if s.until else ""))
    lines = ["\n## Holdings — every living animal, by collection"]
    insts = sorted({a.location for a in sb.animals
                    if a.location and not a.dead})
    if not insts:
        lines.append("- no living holdings recorded")
        return lines
    for inst in insts:
        animals = sorted((a for a in sb.animals
                          if a.location == inst and not a.dead),
                         key=lambda a: a.id)
        lines.append(f"\n### {inst} — {len(animals)} animal(s)")
        for a in animals:
            bits = [f"{a.id} — {a.sex[1] if len(a.sex) > 1 else a.sex_raw or '?'}",
                    f"born {a.birth_raw or '?'}"]
            if a.sire or a.dam:
                bits.append(f"{a.sire or '?'}×{a.dam or '?'}")
            if a.house_name:
                bits.append(f'"{a.house_name}"')
            if a.local_id:
                bits.append(f"local {a.local_id}")
            if a.gan:
                bits.append(f"GAN {a.gan}")
            i = idx.get(a.id)
            if i is not None:
                bits.append(f"MK {res.MK[i]:.4f} · F {res.F[i]:.3f}")
            if a.id in stat:
                bits.append(f"[{'; '.join(stat[a.id])}]")
            lines.append("- " + " · ".join(bits))
    lines.append("\n*MK = mean kinship to the analysis pool (lower = "
                 "rarer ancestry); F = inbreeding from recorded "
                 "pedigree.*")
    return lines


def build_review(store, sb, res, cycle_id: str, *,
                 audience="internal", holdings=False) -> str:
    """Plain-language markdown review for the selected cycle.
    ``holdings=True`` appends a per-collection listing of every
    living animal with descriptions."""
    c = _cycle_or_raise(store, cycle_id)
    p = store.programme
    out = []
    w = out.append
    w(f"# Annual review — {p.name or 'programme'} · {c.name}")
    w(f"\n*Generated {now_iso()[:10]} · audience: {audience} · "
      f"this pack is a frozen snapshot; corrections create a new "
      f"revision, never an edit.*")
    w(f"\nCensus date: {c.census_date or 'not set'} · "
      f"recommendation period {c.period_start or '?'} → "
      f"{c.period_end or '?'}\n")

    w("## Objectives")
    if p.objectives:
        from . import objectives as obj
        live = {x["id"]: x for x in obj.evaluate(store, sb, res)}
        for o in p.objectives:
            base = f"baseline {o.baseline}" if o.baseline is not None \
                else "no baseline recorded"
            tgt = f"target {o.target} {o.unit}".rstrip() \
                if o.target is not None else "no numeric target"
            stat = live.get(o.id)
            now = f" — **{stat['status']}**: {stat['detail']}" \
                if stat else ""
            w(f"- [{o.kind}] {o.text} — {base}; {tgt} "
              f"(by {o.target_date or 'undated'}; source: "
              f"{o.source or 'unrecorded'}){now}")
    else:
        w("- No objectives recorded for this programme.")
    if p.ltmp_ref:
        w(f"\nLTMP: {p.ltmp_ref} {p.ltmp_version}".rstrip())

    w("\n## Data coverage")
    n = len(sb.animals)
    living = len(res.living_idx) if res else 0
    pool = len(res.pool_idx) if res and res.pool_idx is not None else 0
    w(f"- {n} records on file; {living} recorded living; {pool} in "
      f"the analysis pool")
    if res and res.blocked:
        w(f"- **ANALYSIS BLOCKED**: {'; '.join(res.blocked)}")
    if res and res.warnings:
        for x in res.warnings:
            w(f"- note: {x}")

    if res is not None:
        from ht_gen import genetics as g
        pmk = g.pool_mean_kinship(res)
        w("\n## Genetic summary (recorded pedigree)")
        if pmk is None:
            w("Metrics unavailable — the analysis pool is empty.")
        else:
            w(f"- Gene diversity retained: {100*g.gene_diversity(res):.2f}%")
            w(f"- Founder genome equivalents: "
              f"{g.founder_genome_equivalents(res):.1f}")
            w(f"- Mean inbreeding (pool): "
              f"{res.F[res.pool_idx].mean():.4f}"
              if res.pool_idx is not None and len(res.pool_idx) else "")
            w(f"- Mean kinship (pool): {pmk:.4f}")
        w("\n*Pedigree statistics describe recorded ancestry — not "
          "measured genomic diversity or a health guarantee.*")

    recs = [r for r in store.recommendations
            if not cycle_id or r.cycle_id == cycle_id]
    appr = [r for r in recs
            if r.decision_state == M.DecState.APPROVED.value]
    prop = [r for r in recs
            if r.decision_state in (M.DecState.DRAFT.value,
                                    M.DecState.IN_REVIEW.value,
                                    M.DecState.CHANGES_REQUESTED.value)]
    w("\n## Recommendations — approved")
    for r in appr:
        dec = next((h for h in r.history
                    if h.decision_state == M.DecState.APPROVED.value),
                   None)
        w(f"- **{r.kind}** {'+'.join(r.animal_ids)} "
          f"({', '.join(r.institutions)}) — approved by "
          f"{dec.decided_by if dec else '?'} on "
          f"{(dec.decided_at or '')[:10] if dec else '?'}; "
          f"implementation: {r.impl_state}")
        if r.rationale:
            w(f"  - rationale: {r.rationale}")
    if not appr:
        w("- None approved this cycle.")
    w("\n## Recommendations — proposed (not approved)")
    for r in prop:
        w(f"- {r.kind} {'+'.join(r.animal_ids)} — "
          f"{r.decision_state} (rev {r.revision})")
    if not prop:
        w("- None pending.")

    w("\n## Institution responses")
    any_resp = False
    for r in recs:
        for x in r.responses:
            if x.state != M.RespState.AWAITING.value:
                any_resp = True
                w(f"- {x.institution} on {r.kind} {'+'.join(r.animal_ids)}"
                  f": {x.state} ({x.date or 'undated'})"
                  + (f" — {x.conditions}" if x.conditions else ""))
    if not any_resp:
        w("- No responses recorded yet.")

    from . import tracker as trk, outcomes as out_mod
    w("\n## Actions")
    overdue = trk.due_actions(store)
    done = sum(1 for r in recs for a in r.actions
               if a.status == M.ImplState.COMPLETED.value)
    open_a = sum(1 for r in recs for a in r.actions
                 if a.status not in (M.ImplState.COMPLETED.value,
                                     M.ImplState.CANCELLED.value))
    w(f"- {done} completed · {open_a} open · {len(overdue)} overdue")
    for r, a in overdue:
        w(f"  - OVERDUE {a.deadline}: {a.text} ({r.id})")

    oc = out_mod.analysis(store, cycle_id)
    w("\n## Breeding outcomes")
    w(f"- {oc['attempts']} attempt record(s) this cycle")
    for stage, counts in oc["funnel"].items():
        got = counts["observed"] + counts["not observed"]
        if got or counts["missing"] != oc["attempts"]:
            w(f"  - {stage}: {counts['observed']} observed · "
              f"{counts['not observed']} not observed · "
              f"{counts['unknown']} unknown · "
              f"{counts['missing']} not reported")
    for k, v in oc["rates"].items():
        w(f"  - {k}: {v}")

    w("\n## Space")
    from . import space as sp
    pressure = []
    for inst in {u.institution for u in store.units}:
        pressure += [{"institution": inst}]
        used = sp.occupancy(store, inst)
        for u in store.units:
            if u.institution != inst:
                continue
            occ = used.get(u.id, 0)
            w(f"- {inst} / {u.label}: {occ} reserved of "
              f"{u.capacity if u.capacity is not None else 'capacity unknown'}"
              + (" (pair-capable)" if u.group_ok else ""))

    w("\n## Managed list")
    from . import status as mst
    act = mst.active(store)
    if act:
        by_kind = {}
        for s in act:
            by_kind.setdefault(s.kind, []).append(s)
        for kind, recs_s in sorted(by_kind.items()):
            w(f"- **{kind}** ({len(recs_s)}): "
              + ", ".join(
                  s.animal_id
                  + (f"×{s.partner}" if s.partner else "")
                  + (f"→{s.institution}" if s.institution else "")
                  + (f" (until {s.until})" if s.until else "")
                  for s in recs_s))
        nb, nm = (len(mst.excluded_ids(store, "breed")),
                  len(mst.excluded_ids(store, "move")))
        w(f"- Net effect this cycle: {nb} animal(s) withheld from "
          f"breeding suggestions, {nm} from move suggestions")
    else:
        w("- no coordinator statuses on record")
    expd = mst.expiring(store, within=0)
    if expd:
        w(f"- {len(expd)} status record(s) lapsed — review or clear")

    w("\n## Decisions and reasons")
    for r in recs:
        for h in r.history:
            if h.decision_state not in (M.DecState.DRAFT.value, ""):
                w(f"- {r.id} rev {h.rev}: {h.decision_state} by "
                  f"{h.decided_by or '?'} {h.decided_at[:10]}"
                  + (f" — {h.note}" if h.note else ""))

    w("\n## Priorities for next cycle")
    from .attention import open_items
    opens = open_items(store)
    if opens:
        for it in opens[:20]:
            w(f"- [{it.severity}] {it.title}")
    else:
        w("- None recorded.")

    w("\n## Handover")
    w(f"- Coordinator: {p.coordinator or 'not recorded'}")
    w(f"- Roles: " + (", ".join(f"{k}={v}" for k, v in
                              p.actors.items()) or "not configured"))
    w("- Contacts: " + (", ".join(
        f"{i.code} <{i.contact_email}>" for i in p.institutions
        if i.contact_email) or "none recorded"))
    w("- Reproduce: reopen the .sqcproj with engine build "
      f"{_engine()} — the pack's manifest records the snapshot hash; "
      "an analysis under the same snapshot and settings reproduces "
      "deterministic figures.")
    w("- No passwords, tokens or service credentials are stored in "
      "this pack.")
    if holdings:
        out += _holdings_appendix(store, sb, res)

    w("\n*Approval (a recorded decision) ≠ institution agreement "
      "(a recorded response) ≠ implementation (a completed action). "
      "This pack shows each separately.*")
    return "\n".join(out)


def _engine() -> str:
    try:
        from ht_qc.build_info import VERSION, ENGINE_BUILD
        return f"v{VERSION} · {ENGINE_BUILD}"
    except Exception:
        return "unknown build"


def export_pack(store, sb, res, cycle_id: str, out_dir: str, *,
                audience="internal", holdings=False) -> tuple:
    """Write the review markdown + a structured .zip package.
    Returns (md_path, zip_path). Registers an immutable ReportPack."""
    c = _cycle_or_raise(store, cycle_id)
    md = build_review(store, sb, res, cycle_id, audience=audience,
                      holdings=holdings)
    safe = (c.name or cycle_id).replace(" ", "_")
    md_path = os.path.join(out_dir, f"review_{safe}.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(md)

    manifest = {
        "marker": "ht_review_pack",
        "cycle_id": cycle_id,
        "created": now_iso(),
        "audience": audience,
        "engine": _engine(),
        "holdings_listing": holdings,
        "snapshot_hash": store.studbook_hash(sb),
        "records": len(sb.animals),
        "schemas": {"programme": "ht_prog v" + str(store.format),
                    "return": "ht_return v1"},
        "members": ["review.md", "programme.json",
                    "manifest.json"],
    }
    manifest["checksum"] = hashlib.sha256(
        json.dumps({k: v for k, v in manifest.items()
                    if k != "checksum"},
                   sort_keys=True).encode("utf-8")).hexdigest()

    zip_path = os.path.join(out_dir, f"review_{safe}.pkg.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("review.md", md)
        z.writestr("programme.json", store.dumps())
    # immutable record — a later correction is a new revision
    prev = [p for p in store.packs if p.cycle_id == cycle_id]
    pack = M.ReportPack(
        id=store.new_id("pack"), cycle_id=cycle_id, created=now_iso(),
        audience=audience, path=zip_path,
        manifest_hash=manifest["checksum"],
        revision=len(prev),
        supersedes=prev[-1].id if prev else "",
        note="frozen export — corrections produce a new revision")
    store.packs.append(pack)
    store.log("local", "export", "ReportPack", pack.id,
              f"{os.path.basename(zip_path)} rev {pack.revision}")
    return md_path, zip_path


def verify_pack(path: str) -> tuple:
    """Check a written pack: manifest checksum + member integrity.
    Returns (ok, message)."""
    try:
        z = zipfile.ZipFile(path)
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
    except Exception as ex:
        return False, f"cannot open pack: {ex}"
    calc = hashlib.sha256(
        json.dumps({k: v for k, v in manifest.items()
                    if k != "checksum"},
                   sort_keys=True).encode("utf-8")).hexdigest()
    if calc != manifest.get("checksum"):
        return False, "manifest checksum mismatch — pack was altered"
    bad = z.testzip()
    if bad:
        return False, f"corrupt member: {bad}"
    z.close()
    return True, (f"pack ok — cycle {manifest.get('cycle_id')}, "
                  f"{manifest.get('records')} records, "
                  f"engine {manifest.get('engine')}")
