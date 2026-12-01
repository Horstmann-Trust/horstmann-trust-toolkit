"""Validation rules + PMx-style data-quality metrics for studbook data."""
from __future__ import annotations

import datetime as dt
import difflib
import re
from collections import Counter, defaultdict

from .models import (Animal, Issue, IssueLevel, Studbook, classify_parent,
                     decode_sex, is_ltf, is_pseudo_id,
                     is_placeholder_location,
                     FEMALE_CODES, MALE_CODES, KNOWN_SEX_CODES)

E, W, I = IssueLevel.ERROR, IssueLevel.WARNING, IssueLevel.INFO

# Bumped whenever a rule's logic or wording changes, so two briefings
# on the same source file can be told apart. Format: date + same-day
# revision number.
CHECKER_VERSION = "2026-10-19r1"

DEFAULTS = {
    "min_parent_age_days": 30,      # offspring born this soon after parent's birth -> suspicious
    "max_living_age_years": 60,     # living animal older than this -> verify
    "post_death_margin_days": 0,    # offspring born > margin days after parent's death
    "posthumous_max_days": 400,     # beyond this, posthumous birth is implausible -> error
    "enabled": None,                # set of rule ids; None = all
}


def _iss(level, rule, a, field, msg, fixable=False):
    return Issue(level, rule, a.id, field, msg, fixable)


def run_checks(sb: Studbook, opts: dict | None = None) -> list:
    o = {**DEFAULTS, **(opts or {})}
    issues: list[Issue] = []
    rules = [
        _check_required, _check_duplicate_ids, _check_dates,
        _check_parent_links, _check_parent_sex, _check_parent_dates,
        _check_parent_codes, _check_mults, _check_sex_codes,
        _check_cycles, _check_longevity, _check_location_variants,
        _check_flags_vs_dates, _check_birthtype, _check_illegal_chars,
        _check_date_formats, _check_duplicate_alt_ids,
        _check_placeholder_ids, _check_nonstandard_parents,
        _check_duplicate_animals, _check_related_parents,
        _check_near_duplicate_ids, _check_moves_chronology,
        _check_sterile_breeders, _check_inferred_sex,
        _check_event_windows,
    ]
    for fn in rules:
        for iss in fn(sb, o):
            if o["enabled"] is None or iss.rule in o["enabled"]:
                issues.append(iss)
    # MULT/GROUP rows are parentage constructs, not animals — they get
    # no record-level issues
    issues = [i for i in issues if not is_pseudo_id(i.animal_id)]
    sev = {IssueLevel.ERROR: 0, IssueLevel.WARNING: 1, IssueLevel.INFO: 2}
    issues.sort(key=lambda x: (sev[x.level], x.rule, x.animal_id))
    return issues


# ---------------------------------------------------------------------------
# Record-level checks
# ---------------------------------------------------------------------------
def _check_required(sb, o):
    for a in sb.animals:
        if not a.id.strip():
            yield _iss(E, "missing_id", a, "StudbookID", "Record has no StudbookID")


def _check_duplicate_ids(sb, o):
    counts = Counter(a.id for a in sb.animals if a.id)
    seen = set()
    for a in sb.animals:
        if a.id in seen:
            continue
        if counts.get(a.id, 0) > 1:
            seen.add(a.id)
            yield _iss(E, "duplicate_id", a, "StudbookID",
                       f"StudbookID '{a.id}' appears {counts[a.id]} times")


def _check_dates(sb, o):
    today = dt.date.today()
    for a in sb.animals:
        if a.birth_raw and a.birth is None:
            yield _iss(E, "bad_date", a, "BirthDate",
                       f"Unparseable birth date '{a.birth_raw}'", fixable=True)
        if a.death_raw and a.death is None:
            yield _iss(E, "bad_date", a, "DeathDate",
                       f"Unparseable death date '{a.death_raw}'", fixable=True)
        if a.birth and a.death and a.death < a.birth:
            yield _iss(E, "death_before_birth", a, "DeathDate",
                       f"Death {a.death} before birth {a.birth}")
        if a.birth and a.birth > today:
            yield _iss(E, "future_birth", a, "BirthDate",
                       f"Birth date {a.birth} is in the future")
        if a.death and a.death > today:
            yield _iss(W, "future_death", a, "DeathDate",
                       f"Death date {a.death} is in the future")
        cd = a.extras.get("ConceptionDate")
        if cd:
            cdate = None
            from .models import parse_date
            cdate = parse_date(cd)
            if a.birth and cdate and cdate > a.birth:
                yield _iss(E, "conception_after_birth", a, "ConceptionDate",
                           f"Conception {cdate} after birth {a.birth}")


def _check_flags_vs_dates(sb, o):
    for a in sb.animals:
        if a.dead and not (a.death or a.death_raw):
            yield _iss(W, "dead_no_date", a, "DeathDate",
                       "Marked dead but no death date", fixable=True)
        if not a.dead and (a.death or a.death_raw):
            yield _iss(W, "living_with_death", a, "Dead",
                       "Marked living but has a death date", fixable=True)


def _check_parent_links(sb, o):
    ids = list(sb.by_id)
    for a in sb.animals:
        for role, pid in (("SireID", a.sire), ("DamID", a.dam)):
            if classify_parent(pid) == "id" and pid not in sb.by_id:
                close = difflib.get_close_matches(pid, ids, n=1, cutoff=0.75)
                hint = f" — did you mean '{close[0]}'?" if close else ""
                yield _iss(W, "parent_not_found", a, role,
                           f"{role} '{pid}' not in studbook{hint} — PMx will "
                           f"insert a pseudo-founder with UNK parents")
        for role, cands in (("SireID", a.sire_candidates),
                            ("DamID", a.dam_candidates)):
            for c in cands:
                if classify_parent(c.pid) == "id" and c.pid not in sb.by_id:
                    close = difflib.get_close_matches(c.pid, ids, n=1,
                                                      cutoff=0.75)
                    hint = f" (did you mean '{close[0]}'?)" if close else ""
                    yield _iss(W, "candidate_not_found", a, role,
                               f"Candidate parent '{c.pid}' not in "
                               f"studbook{hint}")


def _role_counts(sb) -> tuple[Counter, Counter]:
    """How many times each ID is referenced as sire / as dam."""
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
    return sires, dams


def _check_parent_sex(sb, o):
    sires, dams = _role_counts(sb)

    def hint(pid, wrong_role):
        """If the ID only ever plays the 'wrong' role, its Sex code is
        probably the error rather than every parent link."""
        right = dams[pid] if wrong_role == "sire" else sires[pid]
        wrong = sires[pid] if wrong_role == "sire" else dams[pid]
        if wrong >= 2 and right == 0:
            return (f" — '{pid}' is recorded as {wrong_role} of {wrong} "
                    f"offspring and never as the other sex, so its Sex "
                    f"code is likely the error")
        return ""

    for a in sb.animals:
        pairs = [(c.pid, "sire") for c in a.sire_candidates] + \
                [(c.pid, "dam") for c in a.dam_candidates]
        if classify_parent(a.sire) == "id":
            pairs.append((a.sire, "sire"))
        if classify_parent(a.dam) == "id":
            pairs.append((a.dam, "dam"))
        for pid, role in pairs:
            p = sb.by_id.get(pid)
            if not p:
                continue
            code, sclass, desc = p.sex
            if role == "sire" and code in FEMALE_CODES:
                yield _iss(E, "sire_is_female", a, "SireID",
                           f"Sire '{pid}' is sex-coded {code} "
                           f"({sclass}, {desc}){hint(pid, 'sire')}")
            if role == "dam" and code in MALE_CODES:
                yield _iss(E, "dam_is_male", a, "DamID",
                           f"Dam '{pid}' is sex-coded {code} "
                           f"({sclass}, {desc}){hint(pid, 'dam')}")


def _check_parent_dates(sb, o):
    margin = dt.timedelta(days=o["post_death_margin_days"])
    minage = dt.timedelta(days=o["min_parent_age_days"])
    for a in sb.animals:
        if not a.birth:
            continue
        for role, p in sb.resolve_parent_ids(a):
            if p.birth and a.birth < p.birth:
                yield _iss(E, "born_before_parent", a,
                           "SireID" if role == "sire" else "DamID",
                           f"Born {a.birth} before {role} '{p.id}' "
                           f"was born ({p.birth})")
            elif p.birth and a.birth - p.birth < minage:
                yield _iss(W, "parent_too_young", a,
                           "SireID" if role == "sire" else "DamID",
                           f"{role.capitalize()} '{p.id}' was only "
                           f"{(a.birth - p.birth).days}d old at this birth — "
                           f"check for day/month-swapped dates")
            if p.death and a.birth > p.death + margin:
                gap = (a.birth - p.death).days
                if gap > o["posthumous_max_days"]:
                    yield _iss(E, "born_after_parent_death", a,
                               "SireID" if role == "sire" else "DamID",
                               f"Born {a.birth}, {gap} days after {role} "
                               f"'{p.id}' died ({p.death}) — beyond any "
                               f"plausible posthumous conception window; "
                               f"a date or the parentage is almost "
                               f"certainly wrong")
                else:
                    expl = (
                        "an egg or pregnancy already underway when the "
                        "dam died may explain it; verify the dates "
                        "and the maternity"
                        if role == "dam" else
                        "posthumous conception (e.g. AI from stored "
                        "semen) may explain it; verify the dates and "
                        "the parentage")
                    yield _iss(W, "born_after_parent_death", a,
                               "SireID" if role == "sire" else "DamID",
                               f"Born {a.birth}, {gap} days after {role} "
                               f"'{p.id}' died ({p.death}) — {expl}")


def _check_parent_codes(sb, o):
    for a in sb.animals:
        s, d = classify_parent(a.sire), classify_parent(a.dam)
        pair = {s, d}
        if pair == {"wild", "unk"}:
            yield _iss(W, "wild_x_unk", a, "SireID/DamID",
                       "WILD × UNK parents — PMx cannot tell if the animal is "
                       "wild-caught; use the same code for both parents", fixable=True)
        elif "wild" in pair and pair != {"wild"}:
            yield _iss(I, "single_wild_parent", a, "SireID/DamID",
                       "Only one parent WILD — PMx inserts a MateOf pseudo-founder")
        if s == "mult" and not a.sire_candidates:
            yield _iss(W, "mult_undefined", a, "SireID",
                       f"Sire '{a.sire}' has no candidate list — PMx treats it as UNK")
        if d == "mult" and not a.dam_candidates:
            yield _iss(W, "mult_undefined", a, "DamID",
                       f"Dam '{a.dam}' has no candidate list — PMx treats it as UNK")


def _check_mults(sb, o):
    for a in sb.animals:
        for role, cands in (("SireID", a.sire_candidates),
                            ("DamID", a.dam_candidates)):
            if not cands:
                continue
            probs = [c.prob for c in cands if c.prob is not None]
            if len(cands) == 1:
                yield _iss(I, "mult_single_candidate", a, role,
                           "Only one candidate parent — could be a plain ID")
            if probs and abs(sum(probs) - 1.0) > 0.01:
                yield _iss(W, "mult_probs", a, role,
                           f"Candidate probabilities sum to {sum(probs):.3f}, "
                           f"not 1.0 (PMx rescales or assigns remainder to UNK)")
            ids = [c.pid for c in cands]
            if len(ids) != len(set(ids)):
                yield _iss(W, "mult_duplicate", a, role,
                           "Same candidate listed more than once")


def _check_sex_codes(sb, o):
    for a in sb.animals:
        code, _, desc = a.sex
        if code is None:
            yield _iss(W, "bad_sex_code", a, "Sex",
                       f"Unrecognised sex code '{a.sex_raw}' ({desc})", fixable=True)


def _check_cycles(sb, o):
    color = {}
    sys_lim = 10000

    def visit(a, stack):
        if color.get(a.id) == "done":
            return
        if color.get(a.id) == "open":
            yield a
            return
        color[a.id] = "open"
        if len(stack) < sys_lim:
            for _, p in sb.resolve_parent_ids(a):
                yield from visit(p, stack + [a.id])
        color[a.id] = "done"

    reported = set()
    for a in sb.animals:
        color.clear()
        for hit in visit(a, []):
            if hit.id not in reported:
                reported.add(hit.id)
                yield _iss(E, "pedigree_cycle", hit, "SireID/DamID",
                           f"Animal '{hit.id}' is an ancestor of itself — "
                           f"circular pedigree")


def _check_longevity(sb, o):
    """Adaptive ceiling: the studbook's own 95th-percentile lifespan (×1.5)
    tightens the flat limit, so a 45-year-old vulture flags even under 60."""
    ages = sorted((a.death - a.birth).days for a in sb.animals
                  if a.birth and a.death)
    maxdays = o["max_living_age_years"] * 365.25
    if len(ages) >= 20:
        p95 = ages[int(0.95 * (len(ages) - 1))]
        maxdays = min(maxdays, p95 * 1.5)
    ceil_y = int(maxdays // 365.25)
    today = dt.date.today()
    for a in sb.animals:
        if not a.birth:
            continue
        if a.death and (a.death - a.birth).days > maxdays:
            yield _iss(W, "implausible_lifespan", a, "DeathDate",
                       f"Lived {(a.death - a.birth).days // 365} years — "
                       f"exceeds the checker's longevity threshold "
                       f"(~{ceil_y}y); verify birth/death dates")
        elif not a.dead and not a.death and \
                (today - a.birth).days > maxdays:
            yield _iss(I, "very_old_living", a, "BirthDate",
                       f"Listed living at ~{(today - a.birth).days // 365} "
                       f"years old — exceeds the checker's longevity "
                       f"threshold (~{ceil_y}y); verify status and "
                       f"birth-date evidence")


def _check_location_variants(sb, o):
    groups: dict[str, set] = defaultdict(set)
    for a in sb.animals:
        loc = (a.location or "").strip()
        if loc:
            groups[re.sub(r"[^A-Z0-9]", "", loc.upper())].add(loc)
    for norm, variants in groups.items():
        if len(variants) > 1:
            canon = max(variants, key=lambda v: sum(
                1 for a in sb.animals if a.location == v))
            for v in sorted(variants):
                if v != canon:
                    for a in sb.animals:
                        if a.location == v:
                            yield _iss(I, "location_variant", a, "Location",
                                       f"Location '{v}' may be a variant of "
                                       f"'{canon}'", fixable=True)


def _check_birthtype(sb, o):
    for a in sb.animals:
        bt = a.extras.get("BirthType", "")
        s, d = classify_parent(a.sire), classify_parent(a.dam)
        if bt == "Wild" and (s == "id" or d == "id"):
            yield _iss(I, "wild_birth_captive_parents", a, "BirthType",
                       "BirthType 'Wild' but parents are captive IDs")
        if bt == "Captive" and s == "wild" and d == "wild":
            yield _iss(I, "captive_birth_wild_parents", a, "BirthType",
                       "BirthType 'Captive' but both parents are WILD")


def _check_illegal_chars(sb, o):
    for a in sb.animals:
        for f in ("id", "sire", "dam", "location", "local_id", "house_name",
                  "gan", "other_id"):
            v = getattr(a, f, "") or ""
            if re.search(r"[;:\t]", v):
                yield _iss(E, "illegal_char", a, f,
                           f"Illegal character (; : or tab) in '{v}'", fixable=True)


def _check_date_formats(sb, o):
    for a in sb.animals:
        for f, raw in (("BirthDate", a.birth_raw), ("DeathDate", a.death_raw)):
            if raw and re.fullmatch(r"\d{1,2}[/.]\d{1,2}[/.]\d{2,4}", raw.strip()):
                yield _iss(I, "slash_date", a, f,
                           f"Date '{raw}' is mm/dd/yyyy style — yyyymmdd is "
                           f"preferred by PMx and less ambiguous", fixable=True)


_PLACEHOLDER_IDS = {"indeterminate", "undetermined", "undeterm",
                    "unknown", "unk", "und", "?", "n/a", "na",
                    "none", "tbd", "tbc", "not recorded", "no name",
                    "unidentified", "-"}

_STANDARD_UNK = {"", "unk", "none", "unknown"}


def _check_nonstandard_parents(sb, o):
    """Codes like UND/UKN are treated as unknown — surface them as info so
    the keeper knows they exist without crying 'missing ID'."""
    for a in sb.animals:
        for f, pid in (("SireID", a.sire), ("DamID", a.dam)):
            s = (pid or "").strip()
            if s.lower() not in _STANDARD_UNK and \
                    classify_parent(pid) == "unk":
                yield _iss(I, "nonstandard_parent_code", a, f,
                           f"{f} is coded '{s}' — a recognised alias "
                           f"for 'unknown'; consider normalising to "
                           f"UNK")


def _check_placeholder_ids(sb, o):
    for a in sb.animals:
        for col, attr in (("LocalID", "local_id"), ("HouseName", "house_name")):
            v = (getattr(a, attr, "") or "").strip()
            if v.lower() in _PLACEHOLDER_IDS:
                yield _iss(W, "indeterminate_id", a, col,
                           f"{col} is a placeholder ('{v}') — the institution "
                           f"may hold a real reference/ring number or name")


def _check_duplicate_alt_ids(sb, o):
    """Duplicate GAN/local-ID groups. GAN is a global identifier so
    duplicates are always suspect; LocalID is per-institution, so the
    same value at two different zoos is not a collision."""
    for col, attr in (("GAN", "gan"), ("LocalID", "local_id")):
        groups: dict[str, list] = defaultdict(list)
        for a in sb.animals:
            v = getattr(a, attr, "")
            if v and v.strip().lower() not in _PLACEHOLDER_IDS:
                groups[v].append(a)
        for v, members in groups.items():
            if len(members) < 2:
                continue
            if col == "LocalID":
                # LocalID is per-institution — group by holding
                # location; the same value at different zoos is
                # legitimate reuse, not a collision.
                by_loc: dict[str, list] = defaultdict(list)
                unknown = []
                for m in members:
                    if m.location \
                            and not is_placeholder_location(m.location):
                        by_loc[m.location].append(m)
                    else:
                        unknown.append(m)
                subgroups = [ms for ms in by_loc.values()
                             if len(ms) > 1]
                for ms in subgroups:
                    listing = "; ".join(
                        f"{m.id} ({m.location})" for m in ms)
                    extra = ""
                    if unknown:
                        extra = (f" (+{len(unknown)} record(s) with no "
                                 f"recorded location)")
                    yield _iss(W, f"duplicate_{col.lower()}", ms[0], col,
                               f"{col} '{v}' is shared by {len(ms)} "
                               f"records at {ms[0].location}: "
                               f"{listing}{extra}")
                if not subgroups and unknown and \
                        len(set(by_loc) | ({""} if len(unknown) > 1
                                           else set())) <= 1:
                    # no same-institution collision; all records lack
                    # a usable location — context unresolved
                    listing = "; ".join(
                        f"{m.id} (location not recorded)"
                        for m in members)
                    yield _iss(I, f"duplicate_{col.lower()}",
                               members[0], col,
                               f"{col} '{v}' is shared by "
                               f"{len(members)} records with unknown "
                               f"institutional context: {listing}")
                continue
            listing = "; ".join(
                f"{m.id} ({m.location or 'no location'})"
                for m in members)
            yield _iss(W, f"duplicate_{col.lower()}", members[0], col,
                       f"{col} '{v}' is shared by {len(members)} "
                       f"records: {listing}")


def _check_duplicate_animals(sb, o):
    """Same birth date + same parents under different IDs — could be
    twins/littermates or the same individual entered twice."""
    groups: dict = defaultdict(list)
    for a in sb.animals:
        if a.birth and (classify_parent(a.sire) == "id"
                        or classify_parent(a.dam) == "id"):
            groups[(a.birth, a.sire, a.dam)].append(a)
    for members in groups.values():
        if len(members) < 2:
            continue
        ids = sorted(a.id for a in members)
        for a in members:
            others = ", ".join(i for i in ids if i != a.id)
            yield _iss(I, "duplicate_animal", a, "StudbookID",
                       f"Shares birth date and parents with record(s) "
                       f"{others} — littermates, or the same individual "
                       f"entered twice?")


def _check_related_parents(sb, o):
    """Recorded matings between close relatives — often mis-assigned
    parentage, sometimes real history; worth a look either way."""
    for a in sb.animals:
        s, d = sb.by_id.get(a.sire), sb.by_id.get(a.dam)
        if not s or not d:
            continue
        if classify_parent(a.sire) == "id" \
                and a.sire in (d.sire, d.dam):
            yield _iss(W, "parent_offspring_mating", a, "SireID",
                       f"Sire '{a.sire}' is also recorded as the dam's "
                       f"parent — a parent-offspring mating; verify the "
                       f"parentage")
        if classify_parent(a.dam) == "id" \
                and a.dam in (s.sire, s.dam):
            yield _iss(W, "parent_offspring_mating", a, "DamID",
                       f"Dam '{a.dam}' is also recorded as the sire's "
                       f"parent — a parent-offspring mating; verify the "
                       f"parentage")
        if classify_parent(s.sire) == "id" and s.sire == d.sire \
                and classify_parent(s.dam) == "id" and s.dam == d.dam:
            yield _iss(I, "full_sib_mating", a, "SireID/DamID",
                       f"Parents '{a.sire}' and '{a.dam}' are recorded "
                       f"as full siblings — both are offspring of sire "
                       f"'{s.sire}' and dam '{s.dam}'. Verify the "
                       f"recorded grandparents, or confirm an intended "
                       f"pairing")


def _check_near_duplicate_ids(sb, o):
    """IDs differing only by case or leading zeros — may collide or split
    in PMx and ZIMS lookups."""
    groups: dict = defaultdict(set)
    for a in sb.animals:
        key = a.id.strip().upper()
        key = key.lstrip("0") or "0" if key.isdigit() else key
        groups[key].add(a.id.strip())
    for variants in groups.values():
        if len(variants) > 1:
            shown = ", ".join(sorted(f"'{v}'" for v in variants))
            for a in sb.animals:
                if a.id.strip() in variants:
                    yield _iss(W, "id_collision", a, "StudbookID",
                               f"IDs {shown} differ only in case/leading "
                               f"zeros — likely the same animal or a "
                               f"collision")


def _check_moves_chronology(sb, o):
    """Move/transfer records dated before birth or after death."""
    from .models import parse_date
    for a in sb.animals:
        for mv in a.moves:
            mdate = next((parse_date(tok) for tok in mv
                          if parse_date(tok)), None)
            if not mdate:
                continue
            if a.birth and mdate < a.birth:
                yield _iss(E, "move_before_birth", a, "Move",
                           f"Move/transfer dated {mdate} is before the "
                           f"birth date {a.birth}")
            if a.death and mdate > a.death:
                yield _iss(W, "move_after_death", a, "Move",
                           f"Move/transfer dated {mdate} is after the "
                           f"death date {a.death}")


def _check_sterile_breeders(sb, o):
    """Sex codes 2/3 (sterile) and 6/7 (contracepted) appearing as parents
    — contraception can end, but the record is worth verifying."""
    sires, dams = _role_counts(sb)
    for a in sb.animals:
        code, _, desc = a.sex
        if code not in (2, 3, 6, 7):
            continue
        n = sires[a.id] + dams[a.id]
        if n:
            yield _iss(W, "sterile_breeder", a, "Sex",
                       f"Sex-coded {code} ({desc}) but listed as parent "
                       f"of {n} offspring — verify the code or the "
                       f"parentage")


def _check_inferred_sex(sb, o):
    """Unknown-sex animals that only ever breed in one role — the role
    tells us the sex."""
    sires, dams = _role_counts(sb)
    for a in sb.animals:
        code, _, _ = a.sex
        if code in KNOWN_SEX_CODES:
            continue
        ns, nd = sires[a.id], dams[a.id]
        if ns and not nd:
            yield _iss(I, "inferred_sex", a, "Sex",
                       f"Sex unknown but listed as sire of {ns} "
                       f"offspring — almost certainly male", fixable=True)
        elif nd and not ns:
            yield _iss(I, "inferred_sex", a, "Sex",
                       f"Sex unknown but listed as dam of {nd} "
                       f"offspring — almost certainly female", fixable=True)


# ZIMS demographic/genetic event-window export column names as stored
# in a.extras by parsers.merge_events.
def _check_event_windows(sb, o):
    """Cross-check the studbook against a merged ZIMS event-window
    export (birth type, entry/exit method, censoring, date-estimation
    flags)."""
    from .models import parse_date
    for a in sb.animals:
        ev = a.extras
        if not ev.get("BirthType") and not ev.get("ExitMethod"):
            continue

        zb = parse_date(ev.get("ZIMSBirth", ""))
        if zb and a.birth and zb != a.birth:
            yield _iss(W, "event_date_conflict", a, "BirthDate",
                       f"Birth date {a.birth} differs from ZIMS event "
                       f"date {zb} — one source is wrong")
        ze = parse_date(ev.get("ZIMSExit", ""))
        if ze and a.death and ze != a.death:
            yield _iss(W, "event_date_conflict", a, "DeathDate",
                       f"Death date {a.death} differs from ZIMS exit "
                       f"date {ze} — one source is wrong")

        zsex = (ev.get("ZIMSSex") or "").lower()
        code, _, _ = a.sex
        if zsex == "male" and code in FEMALE_CODES \
                or zsex == "female" and code in MALE_CODES:
            yield _iss(W, "event_sex_conflict", a, "Sex",
                       f"Sex code {a.sex_raw!r} conflicts with ZIMS "
                       f"sex '{ev.get('ZIMSSex')}'")

        em = (ev.get("ExitMethod") or "").lower()
        if "ltf" in em or "lost" in em:
            yield _iss(W, "lost_to_followup", a, "Location",
                       "ZIMS marks this animal 'lost to follow-up' — "
                       "its current status and holder are unconfirmed; "
                       "ask the last recorded institution")
        elif "died" in em and ze and not a.death:
            yield _iss(W, "missing_death", a, "DeathDate",
                       f"ZIMS records death on {ze} but the studbook "
                       f"has no death date — recoverable data",
                       fixable=True)
        elif "alive" in em and a.dead:
            yield _iss(W, "status_conflict", a, "Dead",
                       "Flagged dead in the studbook but ZIMS records "
                       "it alive at the end of the window — verify")

        bt = (ev.get("BirthType") or "").lower()
        if "wild" in bt:
            if classify_parent(a.sire) == "id" \
                    or classify_parent(a.dam) == "id":
                yield _iss(I, "origin_contradiction", a, "SireID/DamID",
                           "Birth type is 'Wild Hatch' but concrete "
                           "captive parents are recorded — verify "
                           "origin vs parentage")
        elif "captive" in bt:
            if classify_parent(a.sire) != "id" \
                    and classify_parent(a.dam) != "id":
                if classify_parent(a.sire) == "wild" \
                        or classify_parent(a.dam) == "wild":
                    yield _iss(I, "origin_contradiction", a,
                               "SireID/DamID",
                               "Birth type is 'Captive Hatch' but "
                               "parents are coded WILD — origin and "
                               "parentage disagree")
                else:
                    yield _iss(I, "parentage_gap", a, "SireID/DamID",
                               "Captive-hatched with no recorded "
                               "parents — parentage may be recoverable "
                               "from the hatching institution")

        for fld, est_col in (("BirthDate", "BirthEst"),
                             ("DeathDate", "ExitEst")):
            est = (ev.get(est_col) or "").strip()
            if est and est.lower() != "none":
                yield _iss(I, "estimated_date", a, fld,
                           f"{fld} is an estimate in ZIMS "
                           f"('{est}') — treat date-driven flags on "
                           f"this record with caution")


# ---------------------------------------------------------------------------
# PMx-style aggregate data-quality metrics
# ---------------------------------------------------------------------------
def _pedigree_completeness(sb: Studbook, gens: int = 3) -> list[float]:
    """% of ancestor positions filled in generations 1..gens, per PMx."""
    real = [a for a in sb.animals if not is_pseudo_id(a.id)]
    n = len(real)
    out = []
    for g in range(1, gens + 1):
        known = 0
        for a in real:
            frontier = [a]
            for lvl in range(g):
                nxt = []
                for anc in frontier:
                    for pid in (anc.sire, anc.dam):
                        if classify_parent(pid) == "id" \
                                and pid in sb.by_id:
                            nxt.append(sb.by_id[pid])
                if lvl == g - 1:
                    known += len(nxt)
                frontier = nxt
        out.append(100.0 * known / (n * (2 ** g)))
    return out


def quality_metrics(sb: Studbook) -> list[tuple[str, str]]:
    real = [a for a in sb.animals if not is_pseudo_id(a.id)]
    n_real = len(real)
    if n_real == 0:
        return [("Animals", "0")]
    n_pseudo = len(sb.animals) - n_real
    living = sum(1 for a in real if not a.dead)
    known_sex = sum(1 for a in real if a.sex[0] in KNOWN_SEX_CODES)
    wild = sum(1 for a in real
               if classify_parent(a.sire) == "wild"
               or classify_parent(a.dam) == "wild")
    missing_birth = sum(1 for a in real if not a.birth)
    missing_dd = sum(1 for a in real if a.dead and not a.death)
    no_local = sum(1 for a in real if not a.local_id)
    mults = sum(1 for a in real
                if classify_parent(a.sire) == "mult"
                or classify_parent(a.dam) == "mult")
    locs = {a.location for a in real if a.location}
    dates = [d for a in real for d in (a.birth, a.death) if d]
    pct = lambda x: f"{100.0 * x / n_real:.1f}%"

    g1, g2, g3 = _pedigree_completeness(sb, 3)
    pseudo = [a for a in real
              if not (classify_parent(a.sire) == "id"
                      and classify_parent(a.dam) == "id")
              and not (classify_parent(a.sire) == "wild"
                       and classify_parent(a.dam) == "wild")]
    pf_none = [a for a in pseudo
               if classify_parent(a.sire) != "id"
               and classify_parent(a.dam) != "id"]
    pf_wildunk = sum(1 for a in pf_none
                     if classify_parent(a.sire) == "wild"
                     or classify_parent(a.dam) == "wild")
    pf_one = len(pseudo) - len(pf_none)
    pf_locs = Counter(
        "No location" if is_placeholder_location(a.location)
        else (a.location or "No location") for a in pseudo)
    pf_top = ", ".join(f"{loc} ({c})" for loc, c in pf_locs.most_common(3))
    est_dates = sum(
        1 for a in real
        if a.birth_est or a.death_est
        or (a.extras.get("BirthEst") or "").strip().lower()
        not in ("", "none")
        or (a.extras.get("ExitEst") or "").strip().lower()
        not in ("", "none"))
    return [
        ("Animals (total / recorded alive incl. LTF)",
         f"{n_real} / {living}"),
        ("Pseudo-records (MULT/GROUP rows, not animals)",
         str(n_pseudo) if n_pseudo else "0"),
        ("Known-sex records", pct(known_sex)),
        ("Pedigree complete 1/2/3 gen", f"{g1:.0f}% / {g2:.0f}% / {g3:.0f}%"),
        ("Pseudo-founders — both parents unknown",
         f"{len(pf_none)} (incl. {pf_wildunk} with a WILD-coded "
         f"parent side){' — ' + pf_top if pf_top else ''}"),
        ("Pseudo-founders — one parent known, other unknown",
         str(pf_one)),
        ("Animals with at least one WILD-coded parent", pct(wild)),
        ("Estimated dates", pct(est_dates)),
        ("Missing/unparseable birth dates", pct(missing_birth)),
        ("Dead with no death date", pct(missing_dd)),
        ("Lost to follow-up (ZIMS events)",
         str(sum(1 for a in real if is_ltf(a)))),
        ("Missing Local ID", pct(no_local)),
        ("Records with MULT parents", str(mults)),
        ("Distinct locations", str(len(locs))),
        ("Date range", f"{min(dates)} - {max(dates)}" if dates else "-"),
    ]
