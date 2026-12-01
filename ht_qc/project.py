"""Project files — optional save/load of a working session.

A ``.sqcproj`` is a zip container holding the raw studbook file, any
merged auxiliary exports (moves / census / relatedness tables), the
per-zoo email contacts and a small JSON manifest. Everything is stored
as plain files so a project stays inspectable and each member can be
re-used by other tools.

Projects are opt-in: the apps work exactly as before until the user
chooses "Save project…", at which point File → Open project restores
the same state — including merged aux files and zoo contacts.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import zipfile

FORMAT = 3
EXT = ".sqcproj"
FILTER = "Horstmann Trust Toolkit project (*.sqcproj);;All files (*)"
SETTINGS_ORG = "HorstmannTrust"
_STATE_MEMBER = "working.json"
_STATE_MARKER = "sqcproj_state"
_PROG_MEMBER = "programme.json"      # ht_prog store document
MAX_EXPAND = 500_000_000            # expanded-size guard for archives


# ---------------------------------------------------------------------------
# Working-state serialisation — the *current* dataset, not the source file
# ---------------------------------------------------------------------------
def _animal_to_dict(a) -> dict:
    return {
        "id": a.id, "sire": a.sire, "dam": a.dam, "sex_raw": a.sex_raw,
        "selected": a.selected, "dead": a.dead,
        "birth": a.birth.isoformat() if a.birth else None,
        "birth_raw": a.birth_raw, "birth_est": a.birth_est,
        "death": a.death.isoformat() if a.death else None,
        "death_raw": a.death_raw, "death_est": a.death_est,
        "location": a.location, "local_id": a.local_id,
        "house_name": a.house_name, "gan": a.gan,
        "other_id": a.other_id, "extras": a.extras,
        "sire_candidates": [{"pid": c.pid, "prob": c.prob}
                            for c in a.sire_candidates],
        "dam_candidates": [{"pid": c.pid, "prob": c.prob}
                           for c in a.dam_candidates],
        "moves": a.moves, "row_no": a.row_no,
        "source_fields": a.source_fields,
    }


def _animal_from_dict(d: dict):
    import datetime as _dt
    from .models import Animal, CandidateParent

    def _d(s):
        try:
            return _dt.date.fromisoformat(s) if s else None
        except ValueError:
            return None
    a = Animal(id=d.get("id", ""), sire=d.get("sire", ""),
               dam=d.get("dam", ""), sex_raw=d.get("sex_raw", ""),
               selected=bool(d.get("selected", True)),
               dead=bool(d.get("dead", False)),
               birth=_d(d.get("birth")), birth_raw=d.get("birth_raw", ""),
               birth_est=d.get("birth_est", ""),
               death=_d(d.get("death")), death_raw=d.get("death_raw", ""),
               death_est=d.get("death_est", ""),
               location=d.get("location", ""),
               local_id=d.get("local_id", ""),
               house_name=d.get("house_name", ""),
               gan=d.get("gan", ""), other_id=d.get("other_id", ""),
               extras=dict(d.get("extras") or {}),
               moves=[list(m) for m in (d.get("moves") or [])],
               row_no=int(d.get("row_no", 0)),
               source_fields=list(d.get("source_fields") or []))
    a.sire_candidates = [
        CandidateParent(c.get("pid", ""), c.get("prob"))
        for c in d.get("sire_candidates") or []]
    a.dam_candidates = [
        CandidateParent(c.get("pid", ""), c.get("prob"))
        for c in d.get("dam_candidates") or []]
    return a


def dump_state(sb) -> dict:
    """JSON-able snapshot of the full working dataset."""
    return {
        "marker": _STATE_MARKER,
        "format": FORMAT,
        "meta": sb.meta, "columns": sb.columns,
        "source_format": sb.source_format,
        "mult_defs": {k: {kk: [{"pid": c.pid, "prob": c.prob}
                               for c in vv] for kk, vv in s.items()}
                      for k, s in (sb.mult_defs or {}).items()},
        "census": sb.census,
        "animals": [_animal_to_dict(a) for a in sb.animals],
    }


def load_state(path: str):
    """Load a working-state member. Returns a Studbook, or None when
    `path` is an ordinary studbook file (old-format projects)."""
    from .models import CandidateParent, Studbook
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("marker") != _STATE_MARKER:
        return None
    sb = Studbook(meta=dict(data.get("meta") or {}),
                  columns=list(data.get("columns") or []),
                  source_format=data.get("source_format", ""),
                  path=path)
    sb.census = list(data.get("census") or [])
    sb.mult_defs = {
        k: {kk: [CandidateParent(c.get("pid", ""), c.get("prob"))
                 for c in vv] for kk, vv in s.items()}
        for k, s in (data.get("mult_defs") or {}).items()}
    sb.animals = [_animal_from_dict(d)
                  for d in data.get("animals") or []]
    sb.reindex()
    return sb


def save_project(path: str, sb, *, contacts: dict | None = None,
                 app_name: str = "", prog: str | None = None) -> None:
    """Write a .sqcproj: the CURRENT working dataset (edits, candidate
    parentage, merged aux values) plus the original source file for
    provenance, aux files, contacts, the programme-management store
    (ht_prog JSON) and a manifest."""
    have_source = bool(getattr(sb, "path", None)) \
        and os.path.isfile(sb.path)

    manifest = {
        "format": FORMAT,
        "app": app_name,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "studbook_name": sb.meta.get("Studbook Name", "")
        if getattr(sb, "meta", None) else "",
        "working": {"member": _STATE_MEMBER,
                    "merged_aux": True},
        "aux": [],
    }
    aux = []
    seen = {_STATE_MEMBER}
    if have_source:
        manifest["studbook"] = {
            "member": "studbook/" + os.path.basename(sb.path),
            "source": os.path.abspath(sb.path),
            "format": sb.source_format,
            "animals": len(sb.animals),
        }
        seen.add(manifest["studbook"]["member"])
    for p in getattr(sb, "aux_files", []) or []:
        if not p or not os.path.isfile(p):
            continue
        member = "aux/" + os.path.basename(p)
        if member in seen:                      # duplicate basename
            member = f"aux/{len(aux)}_" + os.path.basename(p)
        seen.add(member)
        aux.append((p, member))
        manifest["aux"].append(
            {"member": member, "source": os.path.abspath(p)})

    if prog is not None:
        manifest["programme"] = {"member": _PROG_MEMBER,
                                 "schema": _prog_schema(prog)}

    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json",
                   json.dumps(manifest, indent=2))
        z.writestr(_STATE_MEMBER, json.dumps(dump_state(sb)))
        if prog is not None:
            z.writestr(_PROG_MEMBER, prog)
        if contacts is not None:
            z.writestr("contacts.json", json.dumps(contacts, indent=2))
        if have_source:
            z.write(sb.path, manifest["studbook"]["member"])
        for p, member in aux:
            z.write(p, member)
    os.replace(tmp, path)


def _prog_schema(text: str) -> int:
    try:
        return int(json.loads(text).get("format", 0))
    except (ValueError, AttributeError):
        return 0


def extract_project(path: str, dest: str | None = None):
    """Extract a .sqcproj -> (stud_path, aux_paths, manifest, contacts,
    prog_path).

    stud_path points at the working-state member when present (new
    format — pass it to load_state()); old projects yield the archived
    source file instead (pass it to load_studbook()). prog_path is the
    extracted programme.json (ht_prog store) or None on pre-v3
    projects."""
    dest = dest or tempfile.mkdtemp(prefix="sqcproj_")
    zf = zipfile.ZipFile(path)
    names = [n for n in zf.namelist()
             if not n.endswith("/") and ".." not in n
             and not os.path.isabs(n)]
    total = sum(i.file_size for i in zf.infolist()
                if i.filename in set(names))
    if total > MAX_EXPAND:
        zf.close()
        raise ValueError(
            f"archive expands to {total // 1_000_000} MB — too large")
    zf.extractall(dest, members=names)
    try:
        manifest = json.loads(
            zf.read("project.json").decode("utf-8"))
    except KeyError:
        raise ValueError(f"{path} is not a Horstmann Trust Toolkit project")
    contacts = None
    if "contacts.json" in names:
        contacts = json.loads(
            zf.read("contacts.json").decode("utf-8"))
    zf.close()

    def _member(rel: str) -> str:
        """Resolve a manifest member inside dest, refusing escapes."""
        p = os.path.realpath(os.path.join(
            dest, rel.replace("/", os.sep)))
        root = os.path.realpath(dest)
        if not (p == root or p.startswith(root + os.sep)):
            raise ValueError(f"project member escapes archive: {rel}")
        return p

    prog_path = _member(_PROG_MEMBER) if _PROG_MEMBER in names \
        else None
    working = manifest.get("working") or {}
    if working.get("member") and working["member"] in names:
        stud = _member(working["member"])
        aux = [] if working.get("merged_aux") else [
            _member(a["member"]) for a in manifest.get("aux", [])]
    else:                                    # format-1 project
        stud = _member(manifest["studbook"]["member"])
        aux = [_member(a["member"]) for a in manifest.get("aux", [])]
    return stud, aux, manifest, contacts, prog_path


# ---------------------------------------------------------------------------
# Contacts (per-location email recipients) — shared QSettings store
# ---------------------------------------------------------------------------
def dump_contacts(org: str = SETTINGS_ORG) -> dict:
    """Snapshot the editable per-zoo email map + GAN setting."""
    from PySide6.QtCore import QSettings
    s = QSettings(org, "StudbookQC")
    s.beginGroup("mailto")
    mailto = {k: s.value(k) for k in s.childKeys()}
    s.endGroup()
    return {"mailto": mailto,
            "include_gan": s.value("include_gan")}


def restore_contacts(data: dict,
                     org: str = SETTINGS_ORG) -> int:
    """Merge project contacts into the local settings (project wins
    only for locations the user hasn't configured locally)."""
    from PySide6.QtCore import QSettings
    if not data:
        return 0
    s = QSettings(org, "StudbookQC")
    n = 0
    for loc, addr in (data.get("mailto") or {}).items():
        key = f"mailto/{loc}"
        if not s.value(key):
            s.setValue(key, addr)
            n += 1
    if data.get("include_gan") is not None \
            and s.value("include_gan") is None:
        s.setValue("include_gan", data["include_gan"])
    return n
