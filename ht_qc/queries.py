"""Draft per-institution verification emails from validation issues.

Emails are written in the studbook-keeper style: a short intro, one
conversational paragraph per animal describing what we found and exactly
what we need from the zoo, then a polite close.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from .models import (Issue, IssueLevel, Studbook,
                     is_placeholder_location)

# Issues handled internally / fixed by the keeper — don't bother zoos with them
NO_EMAIL = {"location_variant", "slash_date", "illegal_char",
            "mult_single_candidate", "id_collision", "pedigree_cycle",
            "full_sib_mating", "estimated_date"}

_MONTHS = ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"]


def _longdate(d: dt.date | None) -> str:
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}" if d else "unknown date"


def _situation(sb, iss, term="born") -> str:
    """Conversational 'we have X / we show Y' description of what the
    record shows — written like a keeper, not a field dump."""
    a = sb.by_id.get(iss.animal_id)
    f = iss.field
    noun = _NOUN.get(term, "animal")
    if iss.rule == "indeterminate_id":
        if f == "LocalID":
            name = f' the name {a.house_name}' \
                if a and a.house_name else " no name"
            return f"we have{name} recorded, but no local reference " \
                   f"or ring number"
        return f"we don't have a name recorded for this {noun}"
    if iss.rule == "born_after_parent_death" and a:
        for role, p in sb.resolve_parent_ids(a):
            if p.death and a.birth and a.birth > p.death:
                return f"we show its {role} {p.id} as dying on " \
                       f"{_longdate(p.death)} — before this {_EVENT.get(term, "birth")} date"
        return "the recorded birth date falls after a parent's " \
               "recorded death"
    if iss.rule == "born_before_parent" and a:
        for role, p in sb.resolve_parent_ids(a):
            if p.birth and a.birth and a.birth < p.birth:
                return f"we show its {role} {p.id} as {term} on " \
                       f"{_longdate(p.birth)} — after this {noun}'s " \
                       f"own {_EVENT.get(term, "birth")} date"
        return "the recorded birth date falls before the parent's own " \
               "birth"
    if iss.rule == "parent_too_young":
        return "on the recorded dates the parent would have been only " \
               "days old — often a day/month transposition"
    if iss.rule == "sire_is_female":
        pid = a.sire if a else ""
        return f"the sire given, {pid}, is sex-coded female"
    if iss.rule == "dam_is_male":
        pid = a.dam if a else ""
        return f"the dam given, {pid}, is sex-coded male"
    if iss.rule == "parent_not_found":
        pid = a.sire if (a and f == "SireID") else (a.dam if a else "")
        return f"the {f[:-2].lower()} given, {pid}, doesn't appear " \
               f"anywhere in the studbook"
    if iss.rule == "candidate_not_found":
        return "one of the candidate parent IDs doesn't appear " \
               "anywhere in the studbook"
    if iss.rule == "nonstandard_parent_code":
        pid = getattr(a, "sire" if f == "SireID" else "dam", "") \
            if a else ""
        return f"the {f[:-2].lower()} is coded '{pid}', which we " \
               f"treat as 'unknown'"
    if iss.rule == "duplicate_id":
        return "this studbook number appears on more than one record"
    if iss.rule == "dead_no_date":
        return "we have it recorded as dead, but with no death date"
    if iss.rule == "living_with_death":
        dd = _longdate(a.death) if a and a.death else \
            (a.death_raw if a else "")
        return f"we show it as living, yet a death date ({dd}) is " \
               f"recorded"
    if iss.rule == "very_old_living":
        return "we show it still living, which would make it very old " \
               "for the species"
    if iss.rule in ("future_birth", "future_death"):
        return f"the {f.lower()} recorded is in the future"
    if iss.rule == "bad_date":
        return f"the {f.lower()} recorded doesn't read as a valid date"
    if iss.rule == "conception_after_birth":
        return f"the conception date falls after the {_EVENT.get(term, "birth")} date"
    if iss.rule == "mult_undefined":
        return "the record hints at several possible parents, but the " \
               "candidate list itself is missing"
    if iss.rule == "mult_probs":
        return "the candidate parents' likelihoods don't add up to 1"
    if iss.rule == "mult_duplicate":
        return "the same candidate parent is listed more than once"
    if iss.rule == "wild_x_unk":
        return "the record is ambiguous about whether it was " \
               "wild-caught or captive-bred"
    if iss.rule == "single_wild_parent":
        return "only one parent is recorded as wild-caught"
    if iss.rule == "pedigree_cycle":
        return "the pedigree loops back on itself — this animal is " \
               "recorded as its own ancestor"
    if iss.rule == "bad_sex_code":
        return f"the sex is recorded as '{a.sex_raw if a else ''}', " \
               f"which isn't a recognised code"
    if iss.rule == "duplicate_gan":
        return "the same GAN appears on more than one record"
    if iss.rule == "duplicate_localid":
        return "the same local ID appears on more than one record"
    if iss.rule == "wild_birth_captive_parents":
        return "the birth type says 'wild' but the parents recorded " \
               "are captive"
    if iss.rule == "captive_birth_wild_parents":
        return "the birth type says 'captive' but the parents " \
               "recorded are wild"
    if iss.rule == "missing_id":
        return "this record has no studbook ID"
    if iss.rule == "duplicate_animal":
        return "another record shares the same " \
               f"{_EVENT.get(term, "birth")} date and parents — siblings, or the " \
               "same individual entered twice?"
    if iss.rule == "parent_offspring_mating":
        return "one parent is also recorded as the other parent's " \
               "own parent"
    if iss.rule == "full_sib_mating":
        return "the two parents are recorded as full siblings"
    if iss.rule == "move_before_birth":
        return f"a transfer is dated before the {_EVENT.get(term, "birth")} date"
    if iss.rule == "move_after_death":
        return "a transfer is dated after the recorded death date"
    if iss.rule == "sterile_breeder":
        return "it's coded sterile or contracepted, yet appears as a " \
               "parent"
    if iss.rule == "inferred_sex":
        return "no sex is recorded, but it only ever appears as a " \
               "breeding parent"
    if iss.rule == "implausible_lifespan":
        return "the recorded lifespan is far beyond normal for the " \
               "species"
    if iss.rule == "lost_to_followup":
        return "ZIMS marks it 'lost to follow-up' — our last record " \
               "puts it with you"
    if iss.rule == "missing_death":
        ze = a.extras.get("ZIMSExit", "") if a else ""
        return f"ZIMS records a death on {ze or 'an unknown date'}, " \
               f"but the studbook has none"
    if iss.rule == "status_conflict":
        return "we show it as dead, but the latest ZIMS export " \
               "records it alive"
    if iss.rule == "event_date_conflict":
        fld = "birth" if f == "BirthDate" else "death"
        return f"our {fld} date differs from the ZIMS record"
    if iss.rule == "event_sex_conflict":
        return "the sex in the studbook conflicts with the ZIMS record"
    if iss.rule == "origin_contradiction":
        return "it's recorded as wild-hatched, yet captive parents " \
               "are given"
    if iss.rule == "parentage_gap":
        return "it's recorded as captive-hatched, but no parents " \
               "are given"
    return iss.message


def _question(iss) -> str:
    """Exactly what we need the zoo to do or tell us — phrased so a
    short answer resolves it."""
    if iss.rule == "indeterminate_id":
        if iss.field == "LocalID":
            return "Do you use either to identify this bird? A quick " \
                   "reply with the number, or confirmation that you " \
                   "use the name alone, would be very helpful."
        return "Do you use a name for it? A quick reply either way " \
               "would be very helpful."
    if iss.rule == "born_after_parent_death":
        if iss.field == "DamID":
            return "Could the egg have been laid before the dam died " \
                   "and hatched afterwards — or is one of the dates " \
                   "or the maternity recorded incorrectly?"
        return "Was this a posthumous conception (for example AI " \
               "from stored semen), or is one of the dates or the " \
               "parentage recorded incorrectly?"
    q = {
        "born_before_parent":
            "Could you confirm the birth dates or the correct parentage?",
        "parent_too_young":
            "Could you confirm the recorded dates?",
        "sire_is_female": "Could you confirm the parent's sex, or the "
                          "correct parentage?",
        "dam_is_male": "Could you confirm the parent's sex, or the "
                       "correct parentage?",
        "parent_not_found":
            "Could you advise the correct parent ID, or confirm that the "
            "parentage is unknown?",
        "candidate_not_found":
            "Could you advise the correct parent ID?",
        "nonstandard_parent_code":
            "Do you hold any parentage information for this animal, or "
            "should it stay recorded as unknown?",
        "duplicate_id":
            "Could you confirm the correct studbook number for your "
            "animal?",
        "dead_no_date":
            "Could you confirm the date of death, if known?",
        "living_with_death":
            "Is the animal still alive? If not, could you confirm the "
            "correct death date?",
        "very_old_living":
            "Is the animal still alive? If not, could you share the "
            "death date?",
        "future_birth": "Could you confirm the correct birth date?",
        "future_death": "Could you confirm the correct death date?",
        "bad_date": "Could you confirm the correct date (YYYYMMDD "
                    "preferred)?",
        "conception_after_birth":
            "Could you check the conception and birth dates?",
        "mult_undefined":
            "Could you tell us the possible parents for this animal, "
            "with any likelihood information you hold?",
        "mult_probs":
            "Could you confirm the candidate parents and their "
            "likelihoods?",
        "mult_duplicate":
            "Could you confirm the intended candidate parents?",
        "wild_x_unk":
            "Could you confirm whether the animal was wild-caught or "
            "captive-bred?",
        "single_wild_parent":
            "Could you confirm the identity or status of the other "
            "parent?",
        "pedigree_cycle":
            "Could you confirm the correct parentage?",
        "bad_sex_code": "Could you confirm the sex of this animal?",
        "duplicate_gan": "Could you confirm the correct GAN?",
        "duplicate_localid": "Could you confirm the correct local ID?",
        "wild_birth_captive_parents":
            "Could you confirm whether the birth was in the wild or in "
            "captivity?",
        "captive_birth_wild_parents":
            "Could you confirm whether the birth was in the wild or in "
            "captivity?",
        "missing_id": "Could you advise the correct studbook ID?",
        "duplicate_animal":
            "Could you confirm whether these are two different "
            "individuals (for example siblings), or whether one record "
            "is a duplicate?",
        "parent_offspring_mating":
            "Could you confirm the correct parentage?",
        "full_sib_mating":
            "Was this pairing between siblings intended, or is the "
            "parentage recorded incorrectly?",
        "move_before_birth":
            "Could you confirm the correct transfer date?",
        "move_after_death":
            "Could you confirm the correct transfer or death date?",
        "sterile_breeder":
            "Could you confirm whether this animal bred, or whether the "
            "sterile/contracepted code needs updating?",
        "inferred_sex":
            "Could you confirm this bird's sex?",
        "implausible_lifespan":
            "Could you confirm the birth and death dates?",
        "lost_to_followup":
            "Is it still with you — and if not, do you know where it "
            "went, and whether it's alive?",
        "missing_death":
            "Could you confirm the death date so we can update the "
            "record?",
        "status_conflict":
            "Is the animal still alive?",
        "event_date_conflict":
            "Which date is right in your records?",
        "event_sex_conflict":
            "Could you confirm its sex?",
        "origin_contradiction":
            "Was it wild-hatched or captive-bred — and if captive, "
            "are the recorded parents right?",
        "parentage_gap":
            "Do you hold any parentage records for it — even likely "
            "candidates would help?",
    }
    return q.get(iss.rule, "Could you verify and correct this record?")


def group_by_location(sb: Studbook, issues: list) -> dict:
    """{location: [Issue, ...]} — email-able issues only."""
    groups = defaultdict(list)
    for iss in issues:
        if iss.rule in NO_EMAIL:
            continue
        a = sb.by_id.get(iss.animal_id)
        loc = (a.location if a else "") or ""
        loc = loc.strip()
        if not loc or is_placeholder_location(loc):
            loc = "No location"
        groups[loc].append(iss)
    return dict(sorted(groups.items(),
                       key=lambda kv: (-len(kv[1]), kv[0])))


_NOUN = {"hatched": "bird", "born": "animal"}
_EVENT = {"hatched": "hatch", "born": "birth"}


def _animal_ref(sb, animal_id, term, include_gan=False) -> str:
    """Name-first reference: 'Stefke — studbook number 1228 (GAN X),
    hatched on 31 May 2011', or 'studbook bird 1228, hatched in 1900'
    if unnamed or the date is year-only."""
    a = sb.by_id.get(animal_id)
    noun = _NOUN.get(term, "animal")
    if a is not None and a.house_name:
        ref = f"{a.house_name} — studbook number {animal_id}"
    else:
        ref = f"studbook {noun} {animal_id}"
    if include_gan and a is not None and a.gan.strip():
        ref += f" (GAN {a.gan.strip()})"
    raw = (a.birth_raw or "").strip() if a is not None else ""
    est = (a.extras.get("BirthEst") or "") if a is not None else ""
    if est == "Year" and a is not None and a.birth:
        ref += f", {term} in {a.birth.year}"
    elif est == "Undetermined" and a is not None and a.birth:
        ref += f" ({_EVENT.get(term, "birth")} date estimated — recorded as " \
               f"{a.birth.year})"
    elif raw.isdigit() and len(raw) <= 4:
        ref += f", {term} in {raw}"
    elif a is not None and a.birth:
        ref += f", {term} on {_longdate(a.birth)}"
    elif raw:
        ref += f", {term} on {raw} (date unclear)"
    return ref


def _merge_situations(sb, issues, term) -> list:
    """Situation phrases with same-value parent codes merged
    ('the sire and dam are both coded UND')."""
    out = []
    codes = {}
    rest = []
    for i in issues:
        if i.rule == "nonstandard_parent_code":
            a = sb.by_id.get(i.animal_id)
            pid = getattr(a, "sire" if i.field == "SireID" else "dam",
                          "") if a else ""
            codes.setdefault(pid, []).append(i.field)
        else:
            rest.append(i)
    gap = [i for i in rest if i.rule == "parentage_gap"]
    merged_gap = False
    for pid, fields in codes.items():
        if len(fields) > 1:
            if gap and not merged_gap:
                # 'coded UND both sides' and 'captive-hatched, no
                # parents' say the same thing — write it once
                out.append(
                    f"no parents are recorded — the sire and dam are "
                    f"both coded '{pid}' (which we treat as 'unknown') "
                    f"and the record shows a captive "
                    f"{_EVENT.get(term, 'birth')}")
                merged_gap = True
            else:
                out.append(
                    f"the sire and dam are both coded '{pid}', which "
                    f"we treat as 'unknown'")
        else:
            role = fields[0][:-2].lower()
            out.append(f"the {role} is coded '{pid}', which we treat "
                       f"as 'unknown'")
    if merged_gap:
        rest = [i for i in rest if i.rule != "parentage_gap"]
    out.extend(_situation(sb, i, term) for i in rest)
    return out


# When a parentage_gap is present, the nonstandard-code question is a
# weaker version of the same ask — merge them into one.
_GAP_QUESTION = ("Do you hold any parentage information for it — even "
                 "likely candidates would help — or should the "
                 "parentage stay recorded as unknown?")


def _animal_parts(sb, animal_id, issues, term):
    """(situation_sentence, [questions]) — the raw material for one
    animal's paragraph, kept separate so identical cases can be
    grouped across animals."""
    sits = _merge_situations(sb, issues, term)
    s = "; ".join(sits[:-1]) + ("; and " if len(sits) > 1 else "") \
        + sits[-1]
    s = s[0].upper() + s[1:] + "."
    rules = {i.rule for i in issues}
    pairs = [(i.rule, _question(i)) for i in issues
             # LTF / status questions already cover "is it still alive?"
             if not ({"lost_to_followup", "status_conflict"} & rules
                     and i.rule in ("very_old_living",
                                    "living_with_death"))]
    if "parentage_gap" in rules and "nonstandard_parent_code" in rules:
        pairs = [(r, _GAP_QUESTION) if r == "parentage_gap" else (r, q)
                 for r, q in pairs]
        pairs = [(r, q) for r, q in pairs
                 if r != "nonstandard_parent_code"]
    return s, list(dict.fromkeys(q for _, q in pairs))


def _render_paragraph(s, questions) -> str:
    if len(questions) == 1:
        return f"{s} {questions[0]}"
    lines = [s, "Could you help with:"]
    lines += [f"- {q}" for q in questions]
    return "\n".join(lines)


# Singular -> plural for grouped questions (covers the fixed ask bank).
_PLURAL_PAIRS = [
    ("this animal", "these animals"),
    ("this bird's", "these birds'"),
    ("this bird", "these birds"),
    ("this record", "these records"),
    ("for it", "for them"),
    ("should it stay", "should they stay"),
    ("Is it still", "Are they still"),
    ("Is the animal", "Are the animals"),
    ("the animal's", "the animals'"),
    ("it went", "they went"),
    ("it's alive", "they're alive"),
    ("this individual", "these individuals"),
]


def _plural(q: str) -> str:
    for a, b in _PLURAL_PAIRS:
        q = q.replace(a, b)
    return q


def _animal_paragraph(sb, animal_id, issues, term) -> str:
    """'What we have / what's missing' then the ask, in plain keeper
    language."""
    s, questions = _animal_parts(sb, animal_id, issues, term)
    return _render_paragraph(s, questions)


def _pretty_location(loc: str) -> str:
    """'SIGEAN' -> 'Sigean', 'BURSA ZOO' -> 'Bursa Zoo', keeps 'NY ZOO',
    '428842889 (WALSRODE)' -> 'Walsrode (428842889)'."""
    m = re.match(r"^\s*(\d+)\s*\(([^)]+)\)\s*$", loc)
    if m:
        num, name = m.group(1), m.group(2).strip()
        pretty = " ".join(w if len(w) <= 3 else w.capitalize()
                          for w in name.split())
        return f"{pretty} ({num})"
    if not loc.isupper():
        return loc
    return " ".join(w if len(w) <= 3 else w.capitalize()
                    for w in loc.split())


def draft_email(sb: Studbook, location: str, issues: list,
                keepers_name: str = "", term: str = "hatched",
                include_gan: bool = False) -> tuple:
    """Return (subject, body) for one institution."""
    species = sb.meta.get("Common Name") or sb.meta.get("Scientific Name") \
        or "species"
    subject = f"{species} studbook — records to check at " \
              f"{_pretty_location(location)}"

    # one paragraph per animal — identical issue sets are grouped so
    # the explanation is written once with a list of birds
    by_animal = defaultdict(list)
    for iss in issues:
        by_animal[iss.animal_id].append(iss)
    noun = _NOUN.get(term, "animal")
    noun_pl = "birds" if term == "hatched" else "animals"

    greeting = (f"Dear {_pretty_location(location)} team,"
                if location != "No location" else "Dear colleague,")
    intro = (f"I'm updating the {species} studbook to support our "
             f"next breeding recommendations.")
    if len(by_animal) == 1:
        aid = next(iter(by_animal))
        n_iss = len(by_animal[aid])
        ask = "a detail" if n_iss == 1 else "a couple of details"
        intro += (f" Could you help me check {ask} for "
                  f"{_animal_ref(sb, aid, term, include_gan)}?")
    else:
        intro += (f" Could you help me check a few details on "
                  f"{len(by_animal)} {noun_pl} in your care?")
    body = [greeting, "", intro, ""]

    parts = {aid: _animal_parts(sb, aid, lst, term)
             for aid, lst in by_animal.items()}
    groups = defaultdict(list)
    for aid, (s, qs) in parts.items():
        groups[(s, tuple(qs))].append(aid)
    done = set()
    for aid in by_animal:
        if aid in done:
            continue
        s, questions = parts[aid]
        members = groups[(s, tuple(questions))]
        done.update(members)
        if len(members) == 1:
            if len(by_animal) > 1:
                body.append(
                    f"{_animal_ref(sb, aid, term, include_gan)}:")
            body.append(_render_paragraph(s, questions))
        else:
            body.append(
                f"These {noun_pl} share the same record issue:")
            body += [f"- {_animal_ref(sb, m, term, include_gan)}"
                     for m in members]
            body.append("")
            g_s = f"for each of them, {s[0].lower()}{s[1:]}"
            body.append(_render_paragraph(
                g_s[0].upper() + g_s[1:],
                [_plural(q) for q in questions]))
        body.append("")
    body += [
        "If these details don't match your records, please let me "
        "know." if len(by_animal) == 1 else
        "If any of these details don't match your records, please "
        "let me know.",
        "",
        f"Many thanks for your help and support for the {species} "
        f"programme.",
        "",
        keepers_name or "[Your name]",
        f"{species} studbook keeper",
    ]
    return subject, "\n".join(body)


def draft_all(sb: Studbook, issues: list, keepers_name: str = "",
              term: str = "hatched", include_gan: bool = False) -> dict:
    """{location: (subject, body)}"""
    return {loc: draft_email(sb, loc, iss, keepers_name, term,
                             include_gan)
            for loc, iss in group_by_location(sb, issues).items()}
