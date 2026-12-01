"""Parsers and writers for PMx-compatible studbook files.

Formats implemented (per PMx Manual Appendix D):
  .zims  - ZIMS for Studbooks export (semicolon-delimited, '*' metadata header)
  .ped   - PM2000/PopLink pedigree file (records + *SIRE/*DAM/*MOVE/*UDF lines)
  exchange.csv - SPARKS 1.6 export (ID: records, optional ISIRE/etc. anywhere)
  moves  - ZIMS demographics/genetics moves CSV (comma-delimited)
"""
from __future__ import annotations

import csv
import re

from .models import (Animal, CandidateParent, Studbook, classify_parent,
                     FEMALE_CODES, MALE_CODES, parse_date)

TRUE_VALUES = {"t", "true", "1", "y", "yes"}

ZIMS_COLUMNS = [
    "StudbookID", "SireID", "DamID", "Sex", "GenSelected", "DemSelected", "Dead",
    "BirthDate", "DeathDate", "Location", "LocalID", "HouseName", "GAN", "Tags",
    "Bands", "Transponders", "Rearing", "BirthType", "BirthLocation",
    "Contraception", "Taxonomy", "ConceptionDate", "Association", "UDFSampled",
]

_ZIMS_TO_ATTR = {
    "StudbookID": "id", "SireID": "sire", "DamID": "dam", "Sex": "sex_raw",
    "Dead": "dead", "BirthDate": "birth", "DeathDate": "death",
    "Location": "location", "LocalID": "local_id", "HouseName": "house_name",
    "GAN": "gan", "GenSelected": "selected", "BirthDateEst": "birth_est",
    "DeathDateEst": "death_est",
}

# Aliases so SPARKS-1.6-style exchange files map onto the same attributes.
_COL_ALIASES = {
    "ID": "StudbookID", "Sire": "SireID", "Dam": "DamID",
    "DOB": "BirthDate", "DOD": "DeathDate", "Living": "Dead",
    "Selected": "GenSelected", "LocalID": "LocalID",
    "HouseName": "HouseName", "Local ID": "LocalID",
}
_INVERTED_COLS = {"Dead"}          # Living=T means Dead=F
_STRIP_PREFIX = re.compile(r"^(ID|INDIVIDUAL|MULT|GROUP):")

# Canonical logical grid columns shared by all formats
GRID_COLUMNS = [
    "StudbookID", "SireID", "DamID", "Sex", "Selected", "Dead",
    "BirthDate", "DeathDate", "Location", "LocalID", "HouseName", "GAN",
]


def _bool(raw) -> bool:
    return str(raw).strip().lower() in TRUE_VALUES


# ---------------------------------------------------------------------------
# .zims (ZIMS for Studbooks export)
# ---------------------------------------------------------------------------
# A MULT/GROUP definition header: "ID:MULT3;" — a single named token,
# not an animal row. The *SIRES/*SIREPROB lines that follow belong to it.
_RE_DEF_HEADER = re.compile(
    r"^(?:ID|INDIVIDUAL|MULT|GROUP):\s*([A-Za-z0-9_]+)\s*;?\s*$", re.I)
# Candidate-list / probability lines inside a definition block.
_RE_DEF_LINE = re.compile(
    r"^\*?\s*(SIRE|DAM)(S|PROBS?)?\s*:\s*(.*)$", re.I)


def _norm_probs(raw):
    """MULT probabilities: ZIMS writes percentages (50.000000), PED
    may write fractions. Values >1 are percentages -> /100."""
    out = []
    for p in raw:
        try:
            out.append(float(p))
        except (TypeError, ValueError):
            out.append(None)
    if any(p is not None and p > 1.0 for p in out):
        out = [p / 100.0 if p is not None else None for p in out]
    return out


def _def_add(sb, name, kind, parts, probs=None):
    """Store one candidate list under a named MULT definition."""
    if probs is None:
        probs = _norm_probs(parts[1:]) if len(parts) > 1 else []
        parts = parts[:1]
    else:
        probs = _norm_probs(probs)
    cands = [CandidateParent(
        p, probs[i] if i < len(probs) else None)
        for i, p in enumerate(parts) if p]
    if cands:
        sb.mult_defs.setdefault(name, {})[kind] = cands


def _resolve_mult_defs(sb):
    """Attach named MULT definitions to the animals referencing them.

    Handles forward references — definitions often sit at the end of
    the file, after the animals that use them."""
    for a in sb.animals:
        for field_name, cands_attr in (("sire", "sire_candidates"),
                                       ("dam", "dam_candidates")):
            ref = getattr(a, field_name)
            if classify_parent(ref) != "mult":
                continue
            existing = getattr(a, cands_attr)
            if existing:
                continue
            d = sb.mult_defs.get(ref) or sb.mult_defs.get(ref.upper())
            if not d:
                continue
            cands = d.get("SIRE" if field_name == "sire" else "DAM") \
                or d.get("SIRE") or d.get("DAM") or []
            setattr(a, cands_attr, list(cands))


def parse_zims(path: str) -> Studbook:
    sb = Studbook(source_format="zims", path=path)
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        lines = fh.read().splitlines()

    header = None
    header_is_living = False
    slash = _detect_slash_convention(lines)
    cur_def = None           # current MULT/GROUP definition name
    pend_kind = ""           # *SIRES seen, waiting for *SIREPROB
    pend_parts = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not s:
            continue
        if s.startswith("*"):
            m = _RE_DEF_LINE.match(s)
            if m and cur_def:
                kind, suffix, rest = m.group(1).upper(), \
                    (m.group(2) or "").upper(), m.group(3)
                parts = [p.strip() for p in rest.split(";") if p.strip()]
                if suffix == "S":                  # *SIRES: id;id…
                    pend_kind, pend_parts = kind, parts
                elif suffix.startswith("PROB"):    # *SIREPROB(S): p;p…
                    _def_add(sb, cur_def, pend_kind or kind,
                             pend_parts, parts)
                    pend_kind, pend_parts = "", []
                else:                              # *SIRE: id; prob
                    _def_add(sb, cur_def, kind, parts)
                    pend_kind, pend_parts = "", []
            else:
                k, _, v = s.lstrip("* ").partition(":")
                if v:
                    sb.meta[k.strip()] = v.strip()
            continue
        if s.lower().startswith("number of animals"):
            continue
        m = _RE_DEF_HEADER.match(s)
        if m and classify_parent(m.group(1)) in ("mult", "group"):
            # definition header — not an animal record
            cur_def = m.group(1)
            sb.mult_defs.setdefault(cur_def, {})
            pend_kind, pend_parts = "", []
            continue
        if header is None and ";" in s and (
                "StudbookID" in s or re.search(r"(^|;)(ID|Sire|Dam)(;|$)", s)):
            raw_h = [h.strip().split(":", 1)[-1] for h in s.split(";")]
            header = [_COL_ALIASES.get(h, h) for h in raw_h]
            header_is_living = "Living" in raw_h
            sb.columns = header
            continue
        if header is None:
            continue
        cur_def = None                            # animal row ends def block
        s = _STRIP_PREFIX.sub("", s, count=1)
        parts = [p.strip() for p in s.split(";")]
        parts += [""] * (len(header) - len(parts))
        rec = dict(zip(header, parts))
        a = Animal(id=rec.get("StudbookID", ""), row_no=i + 1,
                   source_fields=parts)
        for col, val in rec.items():
            if col == "Dead" and header_is_living:
                val = "" if _bool(val) else "T"   # Living=T -> Dead=F
            attr = _ZIMS_TO_ATTR.get(col)
            if attr == "id":
                a.id = val
            elif attr in ("sire", "dam", "sex_raw", "location", "local_id",
                          "house_name", "gan", "birth_est", "death_est"):
                setattr(a, attr, val)
            elif attr == "dead":
                a.dead = _bool(val)
            elif attr == "selected":
                a.selected = _bool(val)
            elif attr == "birth":
                a.birth_raw = val; a.birth = parse_date(val, slash)
            elif attr == "death":
                a.death_raw = val; a.death = parse_date(val, slash)
            else:
                a.extras[col] = val
        sb.animals.append(a)
    _resolve_mult_defs(sb)
    sb.reindex()
    return sb


def _mult_defs_for_write(sb):
    """Definitions to emit: stored parse-time defs plus any derived
    from resolved candidate lists the parent fields still reference."""
    defs = {name: dict(sides) for name, sides in
            (sb.mult_defs or {}).items()}
    for a in sb.animals:
        for kind, ref, cands in (("SIRE", a.sire, a.sire_candidates),
                                 ("DAM", a.dam, a.dam_candidates)):
            if classify_parent(ref) == "mult" and cands:
                defs.setdefault(ref, {}).setdefault(kind, cands)
    return defs


def write_zims(sb: Studbook, path: str):
    cols = list(sb.columns if sb.columns else ZIMS_COLUMNS)
    # Carry merged/auxiliary record-level fields so a flat export
    # round-trips the working context: merged event-window columns
    # (ExitMethod -> LTF status, Birth/Exit date estimates, BirthType)
    # live in a.extras and would otherwise be dropped on save.
    # Internal keys (_-prefixed) are never emitted.
    extra_cols = sorted({k for a in sb.animals for k in a.extras
                         if not k.startswith("_") and k not in cols})
    cols += extra_cols
    with open(path, "w", encoding="utf-8", newline="") as fh:
        for k, v in sb.meta.items():
            fh.write(f"*{k}: {v}\n")
        fh.write(f"\nNumber of animals: {len(sb.animals)}\n")
        fh.write(";".join(cols) + "\n")
        for a in sb.animals:
            fh.write(";".join(a.display(c) for c in cols) + "\n")
        # MULT/GROUP candidate-parent definitions, ZIMS style
        for name, sides in _mult_defs_for_write(sb).items():
            fh.write(f"ID:{name};\n")
            for kind, lst, prob in (("SIRE", "SIRES", "SIREPROB"),
                                    ("DAM", "DAMS", "DAMPROB")):
                cands = sides.get(kind)
                if not cands:
                    continue
                fh.write(f"*{lst}:" + ";".join(c.pid for c in cands)
                         + "\n")
                fh.write(f"*{prob}:" + ";".join(
                    "" if c.prob is None else f"{100.0 * c.prob:.6f}"
                    for c in cands) + "\n")


# ---------------------------------------------------------------------------
# .ped (PM2000 / PopLink)
# ---------------------------------------------------------------------------
PED_FIELDS = ["id", "sire", "dam", "sex_raw", "selected", "dead",
              "birth", "death", "location", "local_id", "other_id"]


def parse_ped(path: str) -> Studbook:
    sb = Studbook(source_format="ped", path=path)
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        lines = fh.read().splitlines()

    slash = _detect_slash_convention(lines)
    last: Animal | None = None
    cur_def: str | None = None            # inside an ID:MULTn block
    pend_kind = ""                        # *SIRES awaiting *SIREPROB(S)
    pend_parts: list = []

    def _cands(parts, probs=None):
        probs = _norm_probs(probs or [])
        return [CandidateParent(
            p, probs[i] if i < len(probs) else None)
            for i, p in enumerate(parts) if p != ""]

    def _attach(last, kind, cands):
        if kind == "SIRE":
            last.sire_candidates.extend(cands)
        elif kind == "DAM":
            last.dam_candidates.extend(cands)
        elif kind == "UNK":
            last.sire_candidates.extend(cands)
            last.dam_candidates.extend(cands)

    def _place(kind, cands):
        """Candidate lines go to the open definition block, else the
        most recent animal record."""
        if cur_def is not None:
            if cands:
                sb.mult_defs.setdefault(cur_def, {})[kind] = cands
        elif last is not None:
            _attach(last, kind, cands)

    for i, raw in enumerate(lines):
        s = raw.strip()
        if not s:
            continue
        low = s.lower()
        if i == 0 and low.startswith("analysis date"):
            sb.meta["AnalysisDate"] = s.split(":", 1)[1].strip()
            continue
        if low.startswith("number of animals") or low.startswith("udfs:"):
            continue
        m = re.match(r"^\*?(SIRE|DAM|UNK)(S|PROBS?)?:\s*(.*)$", s, re.I)
        if m:
            kind, suffix, rest = m.group(1).upper(), \
                (m.group(2) or "").upper(), m.group(3)
            parts = [p.strip() for p in rest.split(";")]
            if suffix == "S":               # *SIRES: id;id…
                pend_kind, pend_parts = kind, parts
            elif suffix.startswith("PROB"):  # *SIREPROB(S): p;p…
                _place(pend_kind or kind,
                       _cands(pend_parts, parts))
                pend_kind, pend_parts = "", []
            else:                           # *SIRE: id; prob
                _place(kind, _cands(parts[:1], parts[1:2]))
                pend_kind, pend_parts = "", []
            continue
        m = re.match(r"^\*?MOVE:\s*(.*)$", s, re.I)
        if m and last is not None:
            last.moves.append([p.strip() for p in m.group(1).split(";")])
            continue
        m = re.match(r"^\*?UDF:\s*(.*)$", s, re.I)
        if m and last is not None:
            last.extras.setdefault("_udfs", []).append(m.group(1))
            continue
        m = _RE_DEF_HEADER.match(s)
        if m and classify_parent(m.group(1)) in ("mult", "group"):
            cur_def = m.group(1)
            sb.mult_defs.setdefault(cur_def, {})
            last = None
            pend_kind, pend_parts = "", []
            continue
        if s.startswith("*"):
            continue  # other comment lines
        cur_def = None
        parts = [p.strip() for p in s.split(";")]
        parts += [""] * (len(PED_FIELDS) - len(parts))
        rec = dict(zip(PED_FIELDS, parts))
        a = Animal(id=rec["id"], sire=rec["sire"], dam=rec["dam"],
                   sex_raw=rec["sex_raw"], selected=_bool(rec["selected"]),
                   dead=_bool(rec["dead"]),
                   birth_raw=rec["birth"], birth=parse_date(rec["birth"], slash),
                   death_raw=rec["death"], death=parse_date(rec["death"], slash),
                   location=rec["location"], local_id=rec["local_id"],
                   other_id=rec["other_id"], row_no=i + 1)
        a.extras["_extra_fields"] = parts[len(PED_FIELDS):]
        sb.animals.append(a)
        last = a
        pend_kind, pend_parts = "", []
    if pend_parts:  # *SIRES with no *SIREPROB -> equal probs
        _place(pend_kind, _cands(pend_parts))
    _resolve_mult_defs(sb)
    sb.columns = ["StudbookID", "SireID", "DamID", "Sex", "Selected", "Dead",
                  "BirthDate", "DeathDate", "Location", "LocalID", "OtherID"]
    sb.reindex()
    return sb


def write_ped(sb: Studbook, path: str, analysis_date: str = ""):
    """PED pedigree export.

    Analysis-date policy: an explicit argument wins; otherwise the
    studbook's own recorded analysis date (parsed from a PED header)
    is preserved; otherwise the current date — the same date the
    live briefing shows as the analysis date. The old '20000101'
    placeholder silently pre-dated included animals."""
    import datetime as dt
    from .models import classify_parent, fmt_date
    ad = (analysis_date or sb.meta.get("AnalysisDate")
          or dt.date.today().strftime("%Y%m%d"))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"Analysis date: {ad}\n")
        fh.write(f"Number of animals: {len(sb.animals)}\n")
        for a in sb.animals:
            row = [a.id, a.sire or "UNK", a.dam or "UNK", a.sex_raw,
                   "T" if a.selected else "F", "T" if a.dead else "F",
                   a.birth_raw or fmt_date(a.birth), a.death_raw or fmt_date(a.death),
                   a.location, a.local_id, a.other_id]
            fh.write(";".join(row) + "\n")
            for c in a.sire_candidates:
                if classify_parent(a.sire) != "mult":
                    fh.write(f"*SIRE: {c.pid}; "
                             f"{c.prob if c.prob is not None else ''}\n")
            for c in a.dam_candidates:
                if classify_parent(a.dam) != "mult":
                    fh.write(f"*DAM: {c.pid}; "
                             f"{c.prob if c.prob is not None else ''}\n")
            for mv in a.moves:
                fh.write("*MOVE: " + ";".join(mv) + "\n")
        # named MULT definitions (fractional probs, ped convention)
        for name, sides in _mult_defs_for_write(sb).items():
            fh.write(f"ID:{name}\n")
            for kind, lst, prob in (("SIRE", "SIRES", "SIREPROBS"),
                                    ("DAM", "DAMS", "DAMPROBS")):
                cands = sides.get(kind)
                if not cands:
                    continue
                fh.write(f"*{lst}:" + ";".join(c.pid for c in cands)
                         + "\n")
                fh.write(f"*{prob}:" + ";".join(
                    "" if c.prob is None else f"{c.prob:.4f}"
                    for c in cands) + "\n")


# ---------------------------------------------------------------------------
# ZIMS moves CSVs (demographics.csv / genetics.csv)
# ---------------------------------------------------------------------------
MOVES_HEADER = "Studbook ID"


def parse_moves(path: str) -> list[dict]:
    """Parse a ZIMS Demographic/Genetic moves export into row dicts."""
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        rows = list(csv.reader(fh))
    header_i = next((i for i, r in enumerate(rows)
                     if r and r[0].strip() == MOVES_HEADER), None)
    if header_i is None:
        return []
    header = [h.strip() for h in rows[header_i]]
    out = []
    for r in rows[header_i + 1:]:
        if not any(c.strip() for c in r):
            continue
        r += [""] * (len(header) - len(r))
        out.append(dict(zip(header, [c.strip() for c in r])))
    return out


# Columns from a ZIMS event-window export -> names used in a.extras
_EVENT_COLS = {
    "Sex": "ZIMSSex",
    "Birth Type": "BirthType",
    "Birth Date": "ZIMSBirth",
    "Birth Date Est.": "BirthEst",
    "Entry Date": "ZIMSEntry",
    "Entry Date Est.": "EntryEst",
    "Entry Method": "EntryMethod",
    "Exit Date": "ZIMSExit",
    "Exit Date Est.": "ExitEst",
    "Exit Method": "ExitMethod",
    "Censored/Complete": "Censor",
}


def merge_events(sb: Studbook, path: str) -> tuple:
    """Merge a ZIMS demographic/genetic event-window export into the
    loaded studbook as auxiliary fields on each animal.

    Returns (matched, unmatched_ids)."""
    rows = parse_moves(path)
    matched, unmatched = 0, []
    for r in rows:
        a = sb.by_id.get(r.get("Studbook ID", "").strip())
        if a is None:
            if r.get("Studbook ID", "").strip():
                unmatched.append(r.get("Studbook ID").strip())
            continue
        matched += 1
        for col, key in _EVENT_COLS.items():
            val = r.get(col, "").strip()
            if val:
                a.extras[key] = val
    if matched:
        sb.aux_files.append(path)
        if "BirthType" not in sb.columns:
            sb.columns += ["BirthType", "EntryMethod", "ExitMethod"]
    return matched, unmatched


def parse_census(path: str) -> list:
    """Parse a PMx exchange census file (Exchcens.txt): one row per
    year with totals by sex and origin."""
    out = []
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        for ln in fh:
            p = ln.split()
            if len(p) < 9 or not p[0].isdigit():
                continue
            try:
                out.append({
                    "year": int(p[0]), "total": int(p[1]),
                    "male": int(p[2]), "female": int(p[3]),
                    "unk_sex": int(p[4]), "born": int(p[5]),
                    "wildborn": int(p[6]), "captive": int(p[7]),
                    "unk_origin": int(p[8]),
                })
            except ValueError:
                continue
    return out


# ---------------------------------------------------------------------------
# Lineage export (pedigree drawing input)
# ---------------------------------------------------------------------------
LINEAGE_HEADER = ("ID,Dam,Sire,Sex,Selected,Living,Age,Vx,Location,Generation,"
                  "Known,#Progeny,Inbreeding,MK,KV,GU_all,GU_desc,PrLoss")


def write_lineage(sb: Studbook, path: str):
    import datetime as dt
    from .models import decode_sex
    today = dt.date.today()
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(LINEAGE_HEADER.split(","))
        for a in sb.animals:
            code, _, _ = decode_sex(a.sex_raw)
            # 1=female, 0=male; unknown/invalid stays blank rather
            # than silently becoming male
            sex_bit = "1" if code in FEMALE_CODES \
                else "0" if code in MALE_CODES else ""
            age = ""
            ref = a.death or today
            if a.birth:
                age = str((ref - a.birth).days // 365)
            living = "1" if not a.dead and not a.death else "0"
            w.writerow([
                a.id, a.dam or "UNK", a.sire or "UNK", sex_bit,
                "1" if a.selected else "0", living, age, "0.00",
                a.location, "0.00", "", "", "", "", "", "", "", "",
            ])


# ---------------------------------------------------------------------------
# Format detection / generic loader
# ---------------------------------------------------------------------------
def detect_format(path: str) -> str:
    low = path.lower()
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        head = fh.read(8192)
    if low.endswith(".zims") or "StudbookID;SireID;DamID" in head:
        return "zims"
    if low.endswith(".ped") or "Analysis date" in head.splitlines()[0:2].__str__():
        return "ped"
    if "Demographic Moves Data" in head or "Genetic Moves Data" in head:
        return "moves"
    if "Tot_sex" in head and "Wildborn" in head:
        return "census"
    if low.endswith(".csv"):
        return "exchange" if "ID:" in head else "moves"
    return "unknown"


def load_studbook(path: str) -> Studbook:
    fmt = detect_format(path)
    if fmt == "zims":
        return parse_zims(path)
    if fmt == "ped":
        return parse_ped(path)
    if fmt == "exchange":
        return parse_zims(path)  # semicolon exchange shares the column model
    raise ValueError(f"Unrecognised studbook format: {path}")


MAX_ZIP_EXPAND = 500_000_000   # refuse archives expanding past 500 MB


def _safe_names(zf) -> list:
    """Extractable member names: no dirs, traversal or absolutes, and
    the archive must not expand unreasonably (zip-bomb guard)."""
    import os
    names = [n for n in zf.namelist()
             if not n.endswith("/") and ".." not in n
             and not os.path.isabs(n)]
    total = sum(i.file_size for i in zf.infolist() if i.filename in set(names))
    if total > MAX_ZIP_EXPAND:
        raise ValueError(
            f"archive expands to {total // 1_000_000} MB — too large")
    return names


def load_zip(path: str, dest: str | None = None) -> tuple:
    """Load a whole PMx/ZIMS export zip: extract it, open the studbook
    inside, and merge any event-window CSVs and census files.

    Returns (Studbook, [notes]) — notes describe what was merged."""
    import os
    import tempfile
    import zipfile
    dest = dest or tempfile.mkdtemp(prefix="ht_export_")
    zf = zipfile.ZipFile(path)
    names = _safe_names(zf)
    zf.extractall(dest, members=names)

    sb = None
    notes = []
    # studbook first, then auxiliaries
    for name in sorted(names):
        p = os.path.join(dest, name)
        fmt = detect_format(p)
        if fmt in ("zims", "ped", "exchange") and sb is None:
            sb = load_studbook(p)
            notes.append(f"studbook: {name} "
                         f"({len(sb.animals)} animals)")
    if sb is None:
        raise ValueError(f"No studbook (.zims/.ped) found in {path}")
    for name in sorted(names):
        p = os.path.join(dest, name)
        fmt = detect_format(p)
        if fmt == "moves":
            n, unmatched = merge_events(sb, p)
            notes.append(f"merged {n} event records from {name}"
                         + (f" ({len(unmatched)} IDs not in studbook)"
                            if unmatched else ""))
        elif fmt == "census":
            sb.census = parse_census(p)
            sb.aux_files.append(p)
            notes.append(f"census: {len(sb.census)} years from {name}")
    return sb, notes


def _detect_slash_convention(lines) -> str:
    """Guess mdy vs dmy for a/b/yyyy dates within a file."""
    mdy_ok = dmy_ok = True
    for ln in lines[:400]:
        for m in re.finditer(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b", ln):
            a, b = int(m.group(1)), int(m.group(2))
            if a > 12:
                mdy_ok = False
            if b > 12:
                dmy_ok = False
    if mdy_ok and not dmy_ok:
        return "mdy"
    if dmy_ok and not mdy_ok:
        return "dmy"
    return "mdy"  # manual default; ambiguous case flagged separately
