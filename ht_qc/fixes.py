"""Safe auto-fix operations for studbook data. Each returns a change log."""
from __future__ import annotations

import re
from collections import defaultdict

from collections import Counter

from .models import (Studbook, classify_parent, fmt_date, parse_date,
                     KNOWN_SEX_CODES)

Change = tuple  # (animal_id, field, old, new)


def _log(changes, a, field, old, new):
    if old != new:
        changes.append((a.id, field, old, new))


def fix_normalize_dates(sb: Studbook) -> list[Change]:
    """Rewrite all recognised dates to yyyymmdd."""
    changes = []
    for a in sb.animals:
        for f, raw, parsed in (("BirthDate", a.birth_raw, a.birth),
                               ("DeathDate", a.death_raw, a.death)):
            if not parsed and raw and raw.strip():
                # a.birth/a.death may be None only because the ambiguous
                # slash order assumed at load failed (e.g. '15/01/1990'
                # under mdy). Retry both orders — mdy first so genuinely
                # ambiguous dates keep PMx's mm/dd convention.
                parsed = parse_date(raw, "mdy") or parse_date(raw, "dmy")
            if parsed:
                new = fmt_date(parsed)
                _log(changes, a, f, raw, new)
                if f == "BirthDate":
                    a.birth_raw = new
                    a.birth = parsed
                else:
                    a.death_raw = new
                    a.death = parsed
    return changes


def fix_illegal_chars(sb: Studbook) -> list[Change]:
    """Remove characters PMx forbids in strings (; : tab)."""
    changes = []
    for a in sb.animals:
        for f in ("id", "sire", "dam", "location", "local_id", "house_name",
                  "gan", "other_id", "sex_raw"):
            old = getattr(a, f, "") or ""
            new = re.sub(r"[;:\t]", "", old)
            _log(changes, a, f, old, new)
            setattr(a, f, new)
    return changes


def fix_parent_codes(sb: Studbook) -> list[Change]:
    """Normalise blank/NONE/UNKNOWN parents to UNK; repair WILD x UNK pairs."""
    changes = []
    for a in sb.animals:
        for f in ("sire", "dam"):
            old = (getattr(a, f) or "").strip()
            if old.upper() in ("", "NONE", "UNKNOWN"):
                _log(changes, a, f, old, "UNK")
                setattr(a, f, "UNK")
        s, d = classify_parent(a.sire), classify_parent(a.dam)
        if s == "wild" and d == "unk":
            _log(changes, a, "dam", a.dam, "WILD"); a.dam = "WILD"
        elif d == "wild" and s == "unk":
            _log(changes, a, "sire", a.sire, "WILD"); a.sire = "WILD"
    return changes


def fix_dead_flags(sb: Studbook) -> list[Change]:
    """Set Dead=T when a death date exists. A missing death date never
    clears Dead=T — instead we recover the date from a merged ZIMS
    event export when one records a death."""
    changes = []
    for a in sb.animals:
        if (a.death or a.death_raw) and not a.dead:
            _log(changes, a, "Dead", "F", "T")
            a.dead = True
        elif a.dead and not (a.death or a.death_raw):
            # Evidence-based recovery only: ZIMS says it died + a date.
            em = (a.extras.get("ExitMethod") or "").lower()
            zd = parse_date(a.extras.get("ZIMSExit", ""))
            if "died" in em and zd:
                _log(changes, a, "DeathDate", "",
                     a.extras["ZIMSExit"])
                a.death = zd
                a.death_raw = a.extras["ZIMSExit"]
            # otherwise leave Dead=T — the dead_no_date check keeps
            # flagging it; never resurrect on a guess.
    return changes


def fix_trim_fields(sb: Studbook) -> list[Change]:
    """Strip leading/trailing whitespace everywhere."""
    changes = []
    for a in sb.animals:
        for f in ("id", "sire", "dam", "sex_raw", "location", "local_id",
                  "house_name", "gan", "other_id", "birth_raw", "death_raw"):
            old = getattr(a, f, "") or ""
            new = old.strip()
            _log(changes, a, f, old, new)
            setattr(a, f, new)
    return changes


def fix_location_codes(sb: Studbook, mapping: dict | None = None,
                       auto: bool = True) -> list[Change]:
    """Map variant spellings to canonical ones.

    mapping: {raw_variant: canonical}. If auto and mapping is None, canonical
    is the most common spelling in each normalized cluster.
    """
    if mapping is None:
        mapping = {}
        if auto:
            groups = defaultdict(list)
            for a in sb.animals:
                loc = (a.location or "").strip()
                if loc:
                    groups[re.sub(r"[^A-Z0-9]", "", loc.upper())].append(loc)
            for variants in groups.values():
                canon = max(set(variants), key=variants.count)
                for v in set(variants):
                    if v != canon:
                        mapping[v] = canon
    changes = []
    for a in sb.animals:
        loc = (a.location or "").strip()
        if loc in mapping:
            _log(changes, a, "Location", loc, mapping[loc])
            a.location = mapping[loc]
    return changes


def location_clusters(sb: Studbook) -> list[tuple[str, list[str]]]:
    """(canonical_guess, [variants]) for the Clean-tab dialog."""
    groups = defaultdict(list)
    for a in sb.animals:
        loc = (a.location or "").strip()
        if loc:
            groups[re.sub(r"[^A-Z0-9]", "", loc.upper())].append(loc)
    out = []
    for variants in groups.values():
        uniq = sorted(set(variants))
        if len(uniq) > 1:
            canon = max(uniq, key=lambda v: variants.count(v))
            out.append((canon, uniq))
    return out


def fix_deduplicate(sb: Studbook) -> list[Change]:
    """Drop later occurrences of duplicate StudbookIDs (keep first)."""
    seen = set()
    keep = []
    changes = []
    for a in sb.animals:
        if a.id in seen:
            changes.append((a.id, "record", "duplicate row", "removed"))
            continue
        seen.add(a.id)
        keep.append(a)
    sb.animals = keep
    sb.reindex()
    return changes


def fix_inferred_sex(sb: Studbook) -> list[Change]:
    """Set Sex to 1 (male) for animals that only ever appear as sire,
    0 (female) for those that only appear as dam — when sex is unknown."""
    sires, dams = Counter(), Counter()
    for a in sb.animals:
        if classify_parent(a.sire) == "id":
            sires[a.sire] += 1
        if classify_parent(a.dam) == "id":
            dams[a.dam] += 1
        for c in a.sire_candidates:
            sires[c.pid] += 1
        for c in a.dam_candidates:
            dams[c.pid] += 1
    changes = []
    for a in sb.animals:
        if a.sex[0] in KNOWN_SEX_CODES:
            continue
        if sires[a.id] and not dams[a.id]:
            _log(changes, a, "Sex", a.sex_raw or "unknown", "1")
            a.sex_raw = "1"
        elif dams[a.id] and not sires[a.id]:
            _log(changes, a, "Sex", a.sex_raw or "unknown", "0")
            a.sex_raw = "0"
    return changes


FIXES = [
    ("Normalise dates to yyyymmdd", fix_normalize_dates),
    ("Remove illegal characters (; : tab)", fix_illegal_chars),
    ("Normalise parent codes / repair WILD×UNK", fix_parent_codes),
    ("Sync Dead flag with death dates", fix_dead_flags),
    ("Trim whitespace in all fields", fix_trim_fields),
    ("Standardise location spellings", fix_location_codes),
    ("Remove duplicate-ID records (keep first)", fix_deduplicate),
    ("Infer sex from breeding roles", fix_inferred_sex),
]
