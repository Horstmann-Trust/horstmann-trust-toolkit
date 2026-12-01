"""Data model for PMx studbook / pedigree data."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from enum import Enum

# ---------------------------------------------------------------------------
# Sex codes (SPARKS convention, PMx manual Appendix D)
# ---------------------------------------------------------------------------
SEX_CODES = {
    0: ("Female", "Fertile"),
    1: ("Male", "Fertile"),
    2: ("Male", "Sterile"),
    3: ("Female", "Sterile"),
    4: ("Unknown", "Sterile/Abnormal"),
    5: ("Unknown", "Fertile"),
    6: ("Male", "Contracepted"),
    7: ("Female", "Contracepted"),
}
FEMALE_CODES = {0, 3, 7}
MALE_CODES = {1, 2, 6}
KNOWN_SEX_CODES = FEMALE_CODES | MALE_CODES

_SEX_TEXT = {
    "f": 0, "female": 0, "m": 1, "male": 1,
    "u": 5, "unk": 5, "unknown": 5, "?": 5,
}


def decode_sex(raw) -> tuple[int | None, str, str]:
    """Return (code, sex_class, description). code is None if unrecognised."""
    if raw is None:
        return None, "Unknown", "Missing"
    s = str(raw).strip()
    if s == "":
        return None, "Unknown", "Missing"
    try:
        code = int(s)
    except ValueError:
        code = _SEX_TEXT.get(s.lower())
        if code is None:
            return None, "Unknown", f"Unrecognised ({s})"
    sex_class, desc = SEX_CODES.get(code, ("Unknown", "Unrecognised"))
    if code not in SEX_CODES:
        return None, "Unknown", f"Out of range ({code})"
    return code, sex_class, desc


def sex_label(raw) -> str:
    """Grid display label for a stored sex code, e.g.
    '0 — Female (Fertile)', '5 — Unknown (Fertile)'."""
    code, sex_class, desc = decode_sex(raw)
    if code is None:
        s = str(raw).strip()
        return f"{s} — unrecognised" if s else ""
    return f"{code} — {sex_class} ({desc})"


# Everything a user might type into a sex cell -> stored code.
_SEX_EDIT = {str(c): str(c) for c in SEX_CODES}
for _c, (_cls, _d) in SEX_CODES.items():
    _SEX_EDIT[f"{_cls.lower()} {_d.lower()}"] = str(_c)      # female sterile
    _SEX_EDIT[f"{_cls.lower()} ({_d.lower()})"] = str(_c)
    _SEX_EDIT[f"{_c} — {_cls.lower()} ({_d.lower()})"] = str(_c)
_SEX_EDIT.update({k: str(v) for k, v in _SEX_TEXT.items()})


def sex_to_code(text: str) -> str | None:
    """Normalise a typed sex value to a stored code ('0'..'7').
    Returns '' for blank, None when unrecognised — callers keep the
    raw text so QC checks can flag it."""
    v = (text or "").strip().lower()
    if not v:
        return ""
    if v in _SEX_EDIT:
        return _SEX_EDIT[v]
    m = re.match(r"^(\d+)", v)                  # "3 — Female …" or "3x"
    if m and int(m.group(1)) in SEX_CODES:
        return m.group(1)
    return None


# ---------------------------------------------------------------------------
# Parent codes (PMx manual Appendix D)
# ---------------------------------------------------------------------------
ASEXUAL_SIRE_CODES = {"GROUP", "MERGE", "SPLIT", "CLONE", "SELF", "EXTRACT", "HAPLOID"}
_RE_WILD = re.compile(r"^(WILD|WLD\d*)$", re.I)
_RE_UNK = re.compile(r"^(UNK|NONE|UNKNOWN|UND|UKN)?$", re.I)
_RE_MULT = re.compile(r"^(MULT|MLT)\d*$", re.I)
_RE_GROUP = re.compile(r"^GROUP\d*$", re.I)
_RE_MATEOF = re.compile(r"^MATEOF", re.I)


def classify_parent(raw) -> str:
    """Classify a sire/dam field: 'id','wild','unk','mult','group','asexual','none'."""
    s = (raw or "").strip()
    if s == "" or _RE_UNK.match(s):
        return "unk"
    if _RE_WILD.match(s):
        return "wild"
    if _RE_MATEOF.match(s):
        return "id"          # pseudo-founder reference
    if _RE_GROUP.match(s):
        return "group"
    if _RE_MULT.match(s):
        return "mult"
    if s.upper() in ASEXUAL_SIRE_CODES:
        return "asexual"
    return "id"


_RE_PSEUDO_ID = re.compile(r"^(MULT|MLT|GROUP|UNK|UNKNOWN|UND)\d*$",
                           re.I)


def is_pseudo_id(value) -> bool:
    """Record IDs that are parentage constructs, not individuals
    (MULT2, GROUP1, …). They appear as rows in the file but must be
    excluded from animal-level checks and from genetics matrices."""
    return bool(_RE_PSEUDO_ID.match((value or "").strip()))


_PLACEHOLDER_LOCS = {"undetermined", "undetermi", "unknown", "unk",
                     "n/a", "na", "none", "-", "?", "not recorded",
                     "no location"}


def is_placeholder_location(loc) -> bool:
    """Location values that carry no institutional information
    (UNDETERMINED — often truncated to UNDETERMI — UNKNOWN, etc.).
    Treat them as 'no location', not as pseudo-institutions."""
    s = (loc or "").strip().lower()
    return s in _PLACEHOLDER_LOCS or s.startswith("undeterm")


def is_ltf(a: "Animal") -> bool:
    """True when a merged ZIMS event export marks this animal
    'lost to follow-up' — status unconfirmed, not verifiably living."""
    em = (a.extras.get("ExitMethod") or "").lower()
    return "ltf" in em or "lost" in em


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
_MONTH_NAMES = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5,
                "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
                "oct": 10, "nov": 11, "dec": 12}
_MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _month_no(s: str) -> int | None:
    s = s.lower().rstrip(".")
    return _MONTH_NAMES.get(s) or _MONTH_NAMES.get(s[:3])


def parse_date(raw, slash="mdy") -> dt.date | None:
    """Parse PMx-accepted date formats. slash: 'mdy'|'dmy' for ambiguous a/b/c dates."""
    s = (raw or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
        return _safe_date(y, mo, d)
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
        return _safe_date(y, mo, d)
    m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})", s)
    if m:
        a, b, y = m.groups()
        y = int(y)
        if y < 100:
            y += 1900 if y > 40 else 2000
        a, b = int(a), int(b)
        mo, d = (a, b) if slash == "mdy" else (b, a)
        return _safe_date(y, mo, d)
    # month-name forms, e.g. typed edits: "19 Jan 2020", "19-Jan-2020"
    m = re.fullmatch(r"(\d{1,2})[ .\-]*([A-Za-z]{3,9})[ .\-]*(\d{2,4})", s)
    if m:
        d_s, mon_s, y_s = m.groups()
        mo = _month_no(mon_s)
        if mo:
            y = int(y_s)
            if y < 100:
                y += 1900 if y > 40 else 2000
            return _safe_date(y, mo, int(d_s))
    # "Jan 19, 2020" / "January 19 2020"
    m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})"
                     r"(?:st|nd|rd|th)?[,.]?\s*(\d{2,4})", s)
    if m:
        mon_s, d_s, y_s = m.groups()
        mo = _month_no(mon_s)
        if mo:
            y = int(y_s)
            if y < 100:
                y += 1900 if y > 40 else 2000
            return _safe_date(y, mo, int(d_s))
    return None


def _safe_date(y, mo, d) -> dt.date | None:
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None


def fmt_date(d: dt.date | None) -> str:
    return d.strftime("%Y%m%d") if d else ""


def pretty_date(raw) -> str:
    """Human-readable form for grid display: '19270101' -> '1 Jan 1927'.
    Unparseable values pass through unchanged so QC can still flag them."""
    d = parse_date(raw) if raw else None
    if not d:
        return raw if isinstance(raw, str) else ""
    return f"{d.day} {_MONTH_ABBR[d.month - 1]} {d.year}"


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
@dataclass
class CandidateParent:
    pid: str
    prob: float | None = None


@dataclass
class Animal:
    id: str
    sire: str = ""
    dam: str = ""
    sex_raw: str = ""
    selected: bool = True
    dead: bool = False
    birth: dt.date | None = None
    birth_raw: str = ""
    birth_est: str = ""
    death: dt.date | None = None
    death_raw: str = ""
    death_est: str = ""
    location: str = ""
    local_id: str = ""
    house_name: str = ""
    gan: str = ""
    other_id: str = ""
    extras: dict = field(default_factory=dict)      # all remaining named fields
    sire_candidates: list = field(default_factory=list)   # [CandidateParent]
    dam_candidates: list = field(default_factory=list)
    moves: list = field(default_factory=list)
    row_no: int = 0
    source_fields: list = field(default_factory=list)     # raw column values (zims round-trip)

    @property
    def sex(self):
        return decode_sex(self.sex_raw)

    def get(self, field_name: str):
        return getattr(self, field_name, self.extras.get(field_name, ""))

    def display(self, col: str) -> str:
        """Value used in the data grid for a logical column name."""
        if col == "BirthDate":
            return self.birth_raw
        if col == "DeathDate":
            return self.death_raw
        attr = {
            "StudbookID": "id", "SireID": "sire", "DamID": "dam", "Sex": "sex_raw",
            "Selected": "selected", "GenSelected": "selected", "Dead": "dead",
            "Location": "location", "LocalID": "local_id",
            "HouseName": "house_name", "GAN": "gan", "OtherID": "other_id",
            "BirthDateEst": "birth_est", "DeathDateEst": "death_est",
        }.get(col)
        if attr:
            v = getattr(self, attr)
            if isinstance(v, bool):
                return "T" if v else "F"
            return "" if v is None else str(v)
        return str(self.extras.get(col, ""))

    def set(self, col: str, value: str):
        attr = {
            "StudbookID": "id", "SireID": "sire", "DamID": "dam", "Sex": "sex_raw",
            "Location": "location", "LocalID": "local_id", "HouseName": "house_name",
            "GAN": "gan", "OtherID": "other_id",
            "BirthDateEst": "birth_est", "DeathDateEst": "death_est",
        }.get(col)
        if col in ("Selected", "GenSelected"):
            self.selected = value.strip().lower() in ("t", "true", "1", "y", "yes")
            return
        if col == "Dead":
            self.dead = value.strip().lower() in ("t", "true", "1", "y", "yes")
            return
        if col == "BirthDate":
            self.birth_raw = value
            self.birth = parse_date(value)
            return
        if col == "DeathDate":
            self.death_raw = value
            self.death = parse_date(value)
            return
        if attr:
            setattr(self, attr, value)
        else:
            self.extras[col] = value


class IssueLevel(Enum):
    ERROR = "Error"
    WARNING = "Warning"
    INFO = "Info"


@dataclass
class Issue:
    level: IssueLevel
    rule: str
    animal_id: str
    field: str
    message: str
    fixable: bool = False


@dataclass
class Studbook:
    meta: dict = field(default_factory=dict)
    columns: list = field(default_factory=list)     # logical column names for the grid
    animals: list = field(default_factory=list)
    source_format: str = ""
    path: str = ""
    aux_files: list = field(default_factory=list)   # merged auxiliary exports
    census: list = field(default_factory=list)      # Exchcens annual rows
    mult_defs: dict = field(default_factory=dict)   # MULTn -> {"SIRE": [CandidateParent], "DAM": [...]}

    def __post_init__(self):
        self.reindex()

    def reindex(self):
        self.by_id = {}
        self.duplicate_ids = set()
        for a in self.animals:
            if a.id in self.by_id:
                self.duplicate_ids.add(a.id)
            else:
                self.by_id[a.id] = a

    def resolve_parent_ids(self, a: Animal):
        """Concrete parent IDs that exist in the file (excl. special codes)."""
        out = []
        for kind, val in (("sire", a.sire), ("dam", a.dam)):
            if classify_parent(val) == "id" and val in self.by_id:
                out.append((kind, self.by_id[val]))
        for c in a.sire_candidates:
            if c.pid in self.by_id:
                out.append(("sire", self.by_id[c.pid]))
        for c in a.dam_candidates:
            if c.pid in self.by_id:
                out.append(("dam", self.by_id[c.pid]))
        return out
