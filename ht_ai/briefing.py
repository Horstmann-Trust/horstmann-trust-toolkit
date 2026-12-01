"""Build a self-contained 'AI briefing' markdown pack from app data.

The pack has three parts:
1. Instructions for the AI (what it may and may not do)
2. Fact tables — every number is computed, never estimated by the model
3. Suggested questions the report should answer
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
from collections import Counter, defaultdict

from ht_qc.checks import (CHECKER_VERSION,
                           DEFAULTS as CHECK_DEFAULTS,
                           quality_metrics)
from ht_qc.models import (classify_parent, is_pseudo_id,
                           is_placeholder_location)

INSTRUCTIONS = """\
# Instructions for the AI

You are helping a zoo studbook keeper prepare pedigreed population data
for analysis in **PMx** (the standard demographic/genetic tool behind zoo
breeding programmes such as EAZA EEPs and AZA SSPs).

Everything under "COMPUTED FACTS" was calculated directly from the
studbook file by deterministic software under the stated assumptions
— it is reproducible arithmetic, not the AI's estimate. Assumptions
still apply (unknown parents treated as founders, MULT candidates
probability-weighted, living = recorded-alive minus lost-to-follow-
up); say so when a conclusion depends on one. Your job is
*interpretation only*:

- Explain the findings in plain English for a non-technical keeper.
- Prioritise: which problems most distort PMx's results, and in what
  order should they be fixed?
- Give concrete, actionable recommendations (what to fix in the data,
  what to ask holding institutions about).
- State your confidence per recommendation: HIGH = directly implied by
  the facts shown; MEDIUM = reasonable inference; LOW = needs outside
  information. Say which fact supports each claim.
- Do NOT invent animals, dates, institutions or species biology that
  are not in this document. If the data is insufficient for a
  conclusion, say so.

Write the report in this structure:

1. **Executive summary** — overall data health and whether the file is
   ready for PMx (3-5 sentences).
2. **Action plan** — for EVERY check listed in the issue summary, write
   a section in this exact form:

   ### <check name> — <count and units as shown in the issue list>
   Use the counting units given in the issue list — a count may be
   flagged fields, affected animals, or groups (e.g. "206 flags across
   103 animals"), not interchangeable "records".
   - **What it means** and why it matters for PMx's results
   - **Affected records**: the animal IDs from the issue list (list
     them all, or the first ~20 with "and N more" if very many)
   - **Most likely explanation** given the record details
   - **What to do**: concrete step-by-step fix instructions, and WHO
     can fix each part — the keeper directly (in ZIMS or the Clean
     tab), or the holding institution (needs an email — note which
     location)
   - **Confidence**: HIGH / MEDIUM / LOW with the supporting fact

   Order these by how much they distort PMx's analysis.
3. **Who to contact** — per institution, summarise what needs asking.
4. **Suggested order of work** — a numbered sequence from first fix to
   re-validation.
"""

# What each check means and how it's usually resolved — injected so the
# model expands on real knowledge instead of guessing.
CHECK_GUIDE = {
    "missing_id":
        "Record has no StudbookID. PMx cannot reference it. Fix: assign "
        "the official studbook number in ZIMS.",
    "duplicate_id":
        "Two records share one StudbookID — usually a re-export "
        "artefact or an accidental double entry. Fix: keep the correct "
        "record (Clean tab has a dedupe fixer); confirm with the "
        "institution if both look real.",
    "bad_date":
        "Date string PMx cannot parse. Fix: re-enter as yyyymmdd; "
        "check for typos (13th month, transposed digits).",
    "death_before_birth":
        "Death date precedes birth date — one of the two dates is "
        "wrong. Fix: check source records; often a year typo.",
    "future_birth":
        "Birth date is in the future — date typo (wrong year or "
        "day/month swap).",
    "future_death":
        "Death date is in the future — date typo.",
    "conception_after_birth":
        "Conception date after birth — usually a data-entry slip.",
    "dead_no_date":
        "Marked dead with no death date — PMx still counts it "
        "correctly as dead, but the missing date limits demographic "
        "analysis. Ask the last holding institution for the date.",
    "living_with_death":
        "Marked living but has a death date — flag is wrong or the "
        "date is wrong. Clean tab can sync the Dead flag; verify with "
        "the institution first if unsure.",
    "parent_not_found":
        "A sire/dam ID doesn't exist in the file — PMx silently "
        "creates a 'pseudo-founder', which inflates founder counts and "
        "distorts mean kinship and gene diversity. Fix: find the "
        "correct ID (fuzzy suggestion shown) or confirm the parent is "
        "genuinely unknown (set UNK). Usually needs the source zoo.",
    "candidate_not_found":
        "A MULT-candidate parent ID isn't in the file — same "
        "pseudo-founder consequence.",
    "sire_is_female":
        "An animal sex-coded female is recorded as a sire. Either the "
        "Sex code is wrong (hint tells you when the animal only ever "
        "sires offspring) or the parent assignment is wrong. Ask the "
        "institution to confirm the animal's sex or the true sire.",
    "dam_is_male":
        "Mirror of sire_is_female — same resolution.",
    "born_before_parent":
        "Offspring born before its parent's own birth — impossible; a "
        "date or the parentage is wrong.",
    "parent_too_young":
        "Parent would have been implausibly young at this birth — the "
        "classic symptom of a day/month-transposed date.",
    "born_after_parent_death":
        "Offspring born after a parent's recorded death. For a dam, "
        "the first question is whether an egg or pregnancy already "
        "underway at her death could explain the later hatch/birth. "
        "For a sire, posthumous AI from stored semen is possible. "
        "Gaps beyond the plausible window are flagged as errors — "
        "a date or the parentage is likely wrong.",
    "wild_x_unk":
        "One parent WILD, other UNK — PMx can't tell if the animal is "
        "wild-caught or captive-born, which changes founder status and "
        "gene-diversity math. Fix: use WILD for both parents when the "
        "animal was wild-caught (auto-fixable).",
    "single_wild_parent":
        "Only one parent coded WILD — PMx inserts a MateOf "
        "pseudo-founder. Confirm the other parent's status.",
    "mult_undefined":
        "A MULT parent code with no candidate list — PMx treats it as "
        "fully unknown, losing real information. Supply the candidate "
        "parents with probabilities if known.",
    "mult_single_candidate":
        "A MULT list holding only one candidate — just use the plain "
        "ID, or add the missing candidates.",
    "mult_probs":
        "Candidate probabilities don't sum to 1.0 — PMx rescales "
        "silently. Fix the probabilities.",
    "mult_duplicate":
        "The same candidate parent listed twice in a MULT group.",
    "bad_sex_code":
        "Sex value isn't a recognised SPARKS code (0-7). Fix: recode "
        "(0/3/7 female, 1/2/6 male, 4/5 unknown).",
    "pedigree_cycle":
        "An animal is its own ancestor — a broken parent link "
        "somewhere upstream. Serious: kinship computation loops. Trace "
        "the ancestry to find the wrong link.",
    "very_old_living":
        "Listed alive beyond the checker's longevity threshold (the "
        "flat limit, tightened adaptively to 1.5× this population's "
        "observed 95th-percentile lifespan). A threshold breach is a "
        "prompt to verify, not a finding — the animal may have died "
        "unrecorded, or the birth date/status may be wrong. Ask the "
        "last known institution to confirm status; do not infer "
        "death from age alone.",
    "implausible_lifespan":
        "Recorded lifespan exceeds the checker's longevity threshold. "
        "A date error is plausible but not established — verify "
        "birth/death dates and status with the holding institution.",
    "location_variant":
        "Same institution spelled differently (ZOO1 vs ZOO 1) — splits "
        "institution groupings in PMx breeding recommendations. "
        "Standardise spellings (Clean tab).",
    "wild_birth_captive_parents":
        "BirthType 'Wild' but parents are captive IDs — contradictory; "
        "fix the birth type or the parentage.",
    "captive_birth_wild_parents":
        "BirthType 'Captive' but both parents are WILD — contradictory "
        "in the other direction.",
    "illegal_char":
        "Semicolons, colons or tabs inside field values — these are "
        "PMx's delimiters and will corrupt the file on import. "
        "Auto-fixable.",
    "slash_date":
        "mm/dd/yyyy-style dates work but are ambiguous across locales "
        "— PMx prefers yyyymmdd. Auto-fixable.",
    "duplicate_gan":
        "Same GAN on multiple records — either a shared-ID data error "
        "or genuinely related individuals miscoded. Verify.",
    "duplicate_localid":
        "The same local ID appears on multiple records — placeholders "
        "like INDETERMINATE are excluded, so these are real values. "
        "The records may sit at different institutions; check the "
        "group before assuming a collision.",
    "indeterminate_id":
        "LocalID/name is a placeholder (INDETERMINATE, ?, etc.) — the "
        "holding institution likely has a real ring number or name. "
        "Prime email material.",
    "nonstandard_parent_code":
        "Parent coded UND/UKN — a RECOGNISED alias for 'unknown "
        "parent', not an error and not evidence of missing records. "
        "The flag only suggests normalising the spelling to canonical "
        "UNK for a clean PMx import.",
    "duplicate_animal":
        "Two records share birth date and both parents — either "
        "siblings/littermates or the same individual entered twice. "
        "If they are the same individual, the extra record inflates "
        "animal counts and distorts pedigree weighting; if they are "
        "littermates, both must remain. Verify with the institution "
        "before merging.",
    "parent_offspring_mating":
        "A parent is also recorded as the other parent's parent — "
        "often a mis-assigned parent link rather than a real "
        "parent-offspring mating. Verify parentage.",
    "full_sib_mating":
        "Both parents have the same recorded sire AND dam as concrete "
        "IDs — shared unknown-parent codes (UND/UNK) do not qualify. "
        "May be real historical inbreeding, but worth confirming the "
        "recorded parentage isn't an error.",
    "id_collision":
        "IDs differing only by case or leading zeros — collision risk "
        "between systems.",
    "move_before_birth":
        "A move/transfer record is dated before the animal's birth — "
        "a date is wrong.",
    "move_after_death":
        "A move/transfer is dated after the death date — either the "
        "transfer or the death date is wrong.",
    "sterile_breeder":
        "Sex-coded sterile/contracepted but recorded as a parent — "
        "contraception can be reversed, but verify the code or the "
        "parentage.",
    "inferred_sex":
        "Sex unknown but the animal only ever appears in one breeding "
        "role — the sex can be inferred (auto-fixable) but confirm "
        "with the institution if convenient.",
    "event_date_conflict":
        "Birth or death date in the studbook differs from the ZIMS "
        "event-window export — one source is wrong; check the source "
        "institution's records.",
    "event_sex_conflict":
        "The studbook sex code conflicts with the sex recorded in the "
        "ZIMS event export — verify which source is authoritative.",
    "lost_to_followup":
        "ZIMS records the animal as 'lost to follow-up' — its current "
        "status and holder are unconfirmed. Email the last recorded "
        "institution for an update before treating it as living or "
        "available.",
    "missing_death":
        "ZIMS records a death (exit method 'died' with a date) but the "
        "studbook has no death date — recoverable data; the animal may "
        "be wrongly counted as living.",
    "status_conflict":
        "Flagged dead in the studbook but ZIMS records it alive at the "
        "end of the export window — verify which is right.",
    "origin_contradiction":
        "Birth type says 'Wild Hatch' but concrete captive parents are "
        "recorded — origin and parentage disagree; verify with the "
        "source institution.",
    "parentage_gap":
        "Captive-hatched with no recorded parents — the parentage "
        "may be recoverable from hatching-institution records, though "
        "captive hatch does not guarantee the parents were "
        "individually known. Worth requesting.",
    "estimated_date":
        "ZIMS marks this date as estimated (e.g. year-only or "
        "approximate) — treat date-driven flags on this record with "
        "caution; the precise date may be unknowable.",
}

INSTRUCTIONS_GEN = """\
# Instructions for the AI

You are helping a zoo studbook keeper interpret the **genetic state of a
pedigreed population**, computed from a studbook file for use alongside
**PMx** (the standard tool behind zoo breeding programmes such as EAZA
EEPs and AZA SSPs).

Everything under "COMPUTED FACTS" was calculated directly from the
pedigree by deterministic software under the stated assumptions — it
is reproducible arithmetic, not the AI's estimate. Assumptions still
apply (unknown parents treated as founders, MULT candidates
probability-weighted, the analysis pool = living + GenSelected minus
lost-to-follow-up, GD/FGE derived from population mean kinship); say
so when a conclusion depends on one. Your job is *interpretation
only*:

- Explain the findings in plain English for a non-technical keeper.
- A data-quality issue list IS included below (issue summary, check
  glossary, issues grouped by check, flagged records) — for every check
  in the summary, produce an action-plan section in this form:

  ### <check name> — <count and units as shown in the issue list>
  Use the counting units given in the issue list — a count may be
  flagged fields, affected animals, or groups.
  - **What it means** and why it matters for PMx's results
  - **Affected records**: the animal IDs from the issue list
  - **Most likely explanation** given the record details
  - **What to do**: step-by-step fix instructions, and WHO fixes each
    part — the keeper (in ZIMS or the Clean tab) or the holding
    institution (needs an email — note which location)
  - **Confidence**: HIGH / MEDIUM / LOW with the supporting fact

- State your confidence per recommendation: HIGH = directly implied by
  the facts shown; MEDIUM = reasonable inference; LOW = needs outside
  information. Say which fact supports each claim.
- Do NOT invent animals, dates, institutions or species biology that
  are not in this document. If information you would need is absent,
  say so explicitly.

How to read the numbers (use these anchors — do not improvise them):
- **F (inbreeding)**: 0 = no inbreeding detected in the recorded
  pedigree under the stated assumptions. It does NOT prove the
  parents are biologically unrelated — missing ancestry and
  assumed-unrelated founders can mask real relatedness, so say
  "no inbreeding detected", never "parents unrelated". 0.125 ≈
  offspring of half-sibs; 0.25 = offspring of full-sibs or
  parent-offspring; ≥0.5 = extreme, often a data error.
- **Mean kinship (MK)**: the value shown is the population average.
  Animals BELOW the mean are from under-represented lineages (priority
  breeders); ABOVE the mean are over-represented. A mean MK is not
  "high" or "low" on its own — it is the baseline.
- **Gene diversity (GD%)**: share of founder heterozygosity retained
  under the stated assumptions and pool membership. Do not equate a
  GD level with "healthy" — any threshold is a management target that
  is only meaningful when its reference population, time horizon and
  programme policy are stated. Say "GD is X% under these
  assumptions"; flag levels as targets to discuss, not verdicts.
- **Founder genome equivalents (NGE)**: 1/(2·meanMK) — the number of
  equally-contributing, non-inbred founders that would produce the
  observed pool mean kinship. It reflects BOTH founder contribution
  balance AND relatedness among pool members — a pool of close
  relatives can show balanced founder proportions yet still have a
  low NGE. Do not explain NGE from founder proportions alone.
- **Ne (sex-ratio)**: an *idealized* estimate computed only from the
  count of fertile male and female breeders in the pool
  (4·Nm·Nf/(Nm+Nf)). It does NOT measure how many animals actually
  bred, nor reproductive skew — say "idealized sex-ratio Ne", never
  "observed breeding participation".
- **Projection**: drift-only decay in YEARS, assuming constant Ne and
  no new founders — a warning trajectory, not a forecast.
- **Candidate pairs**: ranked by expected offspring F then parental MK,
  with each animal limited so one animal cannot dominate the list.
  Identical scores are ties — equal rank, not an ordering.

Write the report as: **Executive summary (covering both data quality
and genetic state) → Data-quality action plan (per check, as above) →
Genetic health assessment → Founder representation and its risks →
Reading of the breeding suggestions → Recommended actions in order of
work → Who to contact (per institution) → What you'd tell a breeding-
programme committee in three sentences.**
"""

QUESTIONS_QC = """\
# Questions your report should answer

1. Overall, how clean is this dataset, and is it ready for PMx?
2. Which issue types matter most for PMx's genetic results (mean
   kinship, gene diversity, breeding recommendations) versus which are
   cosmetic?
3. For the most important issues, what is the likely explanation and
   the fastest way to resolve each one?
4. Which institutions should be contacted first, and about what?
"""


def _record_line(sb, a):
    bits = [f"{a.id} (sex {a.sex_raw or '?'}", ]
    if a.house_name:
        bits.append(f'"{a.house_name}"')
    if a.birth_raw:
        bits.append(f"born {a.birth_raw}")
    if a.death_raw:
        bits.append(f"died {a.death_raw}")
    if a.location and not is_placeholder_location(a.location):
        bits.append(f"at {a.location}")
    elif is_placeholder_location(a.location):
        bits.append(f"location not recorded "
                    f"(placeholder '{a.location}')")
    if a.local_id:
        bits.append(f"localID {a.local_id}")
    par = []
    if classify_parent(a.sire) == "id":
        par.append(f"sire {a.sire}")
    if classify_parent(a.dam) == "id":
        par.append(f"dam {a.dam}")
    if par:
        bits.append("/".join(par))
    return ", ".join(bits) + ")"


METHODOLOGY = f"""\
# METHODOLOGY — how these facts were computed (checker rules & mappings)

All results come from a deterministic rule engine following PMx
conventions. A flag means "verify this record", not "proven error".

## Sex codes (PMx)
0 female fertile · 1 male fertile · 2 male sterile · 3 female sterile ·
4 unknown sterile/abnormal · 5 unknown fertile · 6 male contracepted ·
7 female contracepted

## Parent-code classification
- `WILD`/`WLD` = wild-born parent — treated as a founder, not an error
- `UNK`/`UND`/`UKN`/`NONE`/`UNKNOWN` = unknown parent — missing data
  by convention; never reported as a missing concrete ID
- `MULT`/`MLT` = multiple candidate parents — needs a candidate list
- `GROUP` = group parentage; `SELF`/`CLONE`/`MERGE`/`SPLIT` etc. =
  asexual or special-record codes
- `MATEOF<id>` = pseudo-founder "mate of" record
- Anything else = a concrete studbook ID expected to exist as a record

## Dates
Multiple formats are parsed (e.g. ISO, day/month/year, month/year →
mid-month, year → mid-year). Dates whose day/month order cannot be
determined are flagged as ambiguous rather than guessed.

## Reference dates (ZIMS exports)
- 'Exported On' — when the studbook file was generated
- 'Current Through' — the studbook's stated data-currency date;
  records after it may be provisional, but they DO appear in the
  data and in event records
- Event-window end — the latest censored-exit date in the ZIMS
  event export (normally the export date); 'alive at end of window'
  refers to THIS date, not to 'Current Through'

## Check rules and parameters
- required_id / duplicate_id — every record needs a unique StudbookID
- death_before_birth; birth or death date in the future
- parent_not_found — concrete parent ID has no record (UNK-family codes
  are deliberately excluded)
- parent_too_young — parent under
  {CHECK_DEFAULTS['min_parent_age_days']} days old at offspring birth
- born_after_parent_death — birth after a parent's recorded death;
  gaps over {CHECK_DEFAULTS['posthumous_max_days']} days are treated as
  implausible (Error), smaller gaps as Warning
- parent_sex_conflict — recorded sire has a female-class sex code, or
  the dam a male-class code
- nonstandard_parent_code — parent value is a recognised ALIAS for
  unknown (UND, UKN) rather than the canonical UNK; an INFO
  normalisation note, not a data error and not a missing ID
- mult_undefined — MULT/MLT parent with no defined candidate parents
- sex_code_invalid — code outside 0–7
- pedigree_cycle — animal is its own ancestor
- longevity — lifespan over {CHECK_DEFAULTS['max_living_age_years']}y,
  or adaptively over 1.5× the 95th percentile of observed lifespans
- location_variant — locations differing only in case/spacing/punct.
- flags_vs_dates — Dead flag with no death date, or death date while
  flagged living
- birth_type vs dates — hatch/birth coding inconsistent with dates
- illegal_char — control or stray characters in fields
- ambiguous_date — day/month order undeterminable
- duplicate_alt_id — the same LocalID/GAN/OtherID on multiple records
- placeholder_id — LocalID or house name that is a placeholder value
  ("UNKNOWN", "-", "N/A", etc.)
- duplicate_animal — same birth date AND same concrete parents under
  different IDs (littermates vs double entry — undecidable from data)
- parent_offspring_mating (Warning) / full_sib_mating (Info) — the
  *recorded* parents are related in the *recorded* pedigree. Caveat:
  these flag the data as recorded, not a confirmed biological fact;
  UNK/WILD parents cannot trigger them, so a flag requires both
  parents' lineages to be recorded
- id_collision — IDs differing only by case or leading zeros
- move_before_birth (Error) / move_after_death (Warning) — move dates
  vs recorded life dates
- sterile_breeder — sex code 2/3/6/7 appearing as a parent
- inferred_sex — sex code conflicts with the animal's breeding role

## ZIMS event-window checks (when an event export is merged)
A ZIMS demographic/genetic export adds per-animal Birth Type,
entry/exit methods, censoring and date-estimation flags.
- event_date_conflict / event_sex_conflict — studbook dates or sex
  disagree with the ZIMS event record
- lost_to_followup — ZIMS marks the animal lost to follow-up; status
  and holder unconfirmed
- missing_death — ZIMS exit method is 'died' but the studbook has no
  death date (recoverable data; auto-fixable)
- status_conflict — studbook says dead, ZIMS says alive at window end
- origin_contradiction — 'Wild Hatch' with concrete captive parents
- parentage_gap — captive-hatched with no recorded parents (parentage
  may be recoverable from the hatching institution; captive hatch
  does not guarantee the parents were individually known)
- estimated_date — ZIMS marks a date as estimated; date-driven flags
  on that record are less reliable

## Genetics method (PedigreeGen figures, when present)
Additive relationship matrix via the tabular method; founders are
animals with no recorded concrete parents (so UNK- and WILD-parent
animals enter the founder pool — treat founder counts accordingly).
An animal with ONE recorded parent is NOT counted as a founder
itself: its unknown side contributes no recorded ancestry (it is
treated as unrelated to everything). Consequently the reported
founder contributions can sum to less than 100% — the remainder is
ancestry unallocated to any listed founder, not missing ancestry.
F = inbreeding coefficient; MK = mean kinship; GD = gene diversity
retained; Ne (sex-ratio estimate) = 4·Nm·Nf/(Nm+Nf). The projection is
a drift-only model with the stated year steps — an assumption-bound
scenario, not a forecast. Candidate pairs use living, fertile-coded
animals only, each animal repeated at most 3 times.

## Pseudo-records
Rows whose ID is a parentage construct (MULT2, GROUP1, …) are NOT
individual animals. They are excluded from animal counts, checks and
genetic matrices — so totals may differ from the raw row count.

## Metric definitions
- All animal-level percentages use actual animals as BOTH numerator
  and denominator — pseudo-records are excluded everywhere
  (e.g. "estimated dates 46.6%" = 137 of 294 animals).
- 'Animals with at least one WILD-coded parent' counts records where
  a parent field is coded WILD — under the studbook convention that a
  WILD code records an unidentified wild parent. It is a
  parent-coding measure, not a hatch-origin field, so it need not
  equal the ZIMS 'Wild Hatch' count; neither count alone confirms an
  individual's origin.
- 'Pseudo-founders — both parents unknown' counts animals with no
  concrete recorded parent ID, excluding WILD×WILD (true founders).
  A mixed WILD/UNK record lands here too: the WILD side is an
  unidentified wild founder and the other side unknown — both sides
  are founder-equivalent. These enter the genetics founder pool as
  unknown-parent founders (note: unknown PARENTS — some still have a
  recorded captive or wild hatch origin). 'One parent known, other
  unknown' counts animals where only one side has a concrete ID —
  a different, less severe category.
- Location groupings treat placeholder values (UNDETERMINED — often
  truncated to UNDETERMI — UNKNOWN, etc.) as "no location", not as
  institutions.

## Known limitations
Checks examine recorded data only; they cannot verify biological truth
or detect that two differently-IDed records are the same animal unless
the fields above match. Kinship alone cannot prove duplicate identity.
"""


def _fingerprint(sb) -> list:
    """Identify the exact file these facts came from, so two briefings
    can be verified as describing the same data version."""
    out = ["", "## Source fingerprint", ""]
    out.append(f"- Records: {len(sb.animals)}")
    out.append(f"- Source format: {sb.source_format or 'unknown'}")
    if sb.path and os.path.exists(sb.path):
        with open(sb.path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        st = os.stat(sb.path)
        out += [
            f"- File: {os.path.basename(sb.path)}",
            f"- SHA-256: `{digest}`",
            f"- File modified: "
            f"{dt.datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}",
        ]
    out.append(
        f"- Briefing generated: {dt.datetime.now():%Y-%m-%d %H:%M}")
    out.append(f"- Checker version: {CHECKER_VERSION}")
    for aux in sb.aux_files:
        line = f"- Auxiliary data merged: {os.path.basename(aux)}"
        if os.path.exists(aux):
            with open(aux, "rb") as fh:
                line += f" (SHA-256 `{hashlib.sha256(fh.read()).hexdigest()}`)"
        out.append(line)
    out.append(
        "- NOTE: compare the SHA-256s AND the checker version between "
        "briefings — the same source hash can produce different "
        "findings when the checking rules change")
    return out


def _descendant_counts(sb) -> dict:
    """ID -> number of descendants (all generations) in the recorded
    pedigree."""
    children = defaultdict(set)
    for a in sb.animals:
        for pid in (a.sire, a.dam):
            if classify_parent(pid) == "id":
                children[pid].add(a.id)

    def count(pid):
        seen, stack = set(), list(children.get(pid, ()))
        while stack:
            c = stack.pop()
            if c not in seen:
                seen.add(c)
                stack.extend(children.get(c, ()))
        return len(seen)

    return {pid: count(pid) for pid in children}


def _moves_appendix(sb, flagged_ids) -> list:
    """Movement records for flagged animals, where present."""
    rows = []
    for aid in sorted(flagged_ids):
        a = sb.by_id.get(aid)
        if a and a.moves:
            for mv in a.moves:
                rows.append(f"- {aid}: {'; '.join(mv)}")
    if not rows:
        return []
    return ["", "## Movement records for flagged animals", ""] + rows


def _pedigree_appendix(sb) -> list:
    out = ["",
           f"# APPENDIX — COMPLETE PEDIGREE ({len(sb.animals)} records)",
           "",
           "| ID | Sex | Sire | Dam | Born | Died | Status | Location |",
           "|---|---|---|---|---|---|---|---|"]
    for a in sb.animals:
        status = "dead" if a.dead or a.death else "living"
        out.append(
            f"| {a.id} | {a.sex_raw or '?'} | {a.sire or '-'} "
            f"| {a.dam or '-'} | {a.birth_raw or '-'} "
            f"| {a.death_raw or '-'} | {status} | {a.location or '-'} |")
    return out


def _provenance(sb) -> list:
    """Version/assumption block so a report can be traced to the exact
    engine that produced its numbers."""
    from ht_qc.build_info import (ENGINE_BUILD, UI_BUILD, BUILD_DATE)
    return [
        "",
        "## Provenance",
        "",
        f"- Checker rules version: {CHECKER_VERSION}",
        f"- Engine build: {ENGINE_BUILD}"
        f"  · expected UI build: {UI_BUILD}"
        + (f"  (built {BUILD_DATE})" if BUILD_DATE else ""),
        f"- Analysis date: {dt.date.today().isoformat()}",
        "- Pool policy: living = not dead, no death date, not "
        "lost-to-follow-up; analysis pool = living ∩ GenSelected",
        "- MULT parents: candidate lists probability-weighted; "
        "unassigned probability mass = unknown founder",
        "- Unknown/WILD parents: treated as founders (assumption, "
        "not evidence of true unrelatedness)",
    ]


def qc_briefing(sb, issues, full_pedigree=False) -> str:
    species = sb.meta.get("Common Name") or sb.meta.get("Scientific Name") \
        or "unknown species"
    out = [
        INSTRUCTIONS,
        "# COMPUTED FACTS\n",
        f"Source file: {sb.path or '(unsaved)'}  ({sb.source_format})",
        f"Species: {species}",
    ]
    out += _fingerprint(sb)
    out += _provenance(sb)
    out += [
        "",
        "## Data-quality metrics (PMx-style)",
        "",
    ]
    for k, v in quality_metrics(sb):
        out.append(f"- {k}: {v}")
    out += _issue_sections(sb, issues)
    out += _aux_sections(sb)
    out += ["", METHODOLOGY]
    if full_pedigree:
        out += _pedigree_appendix(sb)
    out += ["", QUESTIONS_QC]
    return "\n".join(out)


# Rules where one flag represents a whole GROUP of records sharing a
# value (the flag sits on a representative record).
_GROUP_ATTR = {"duplicate_localid": "local_id",
               "duplicate_gan": "gan",
               "duplicate_id": "id"}


def _group_member_counts(sb, issues) -> dict:
    """{rule: total member records} for group-type rules — counts every
    record sharing each flagged value, not just the flagged
    representative."""
    totals = {}
    for rule, attr in _GROUP_ATTR.items():
        vals = {getattr(a, attr) for aid in
                (i.animal_id for i in issues if i.rule == rule)
                if (a := sb.by_id.get(aid)) is not None}
        if not vals:
            continue
        totals[rule] = sum(
            1 for a in sb.animals if getattr(a, attr) in vals)
    return totals


def _issue_sections(sb, issues) -> list:
    """Issue summary → per-institution counts → glossary → grouped
    issues → flagged records. Shared by both briefings."""
    lvl = Counter(i.level.value for i in issues)
    rules = Counter((i.level.value, i.rule) for i in issues)
    locs = Counter()
    for i in issues:
        a = sb.by_id.get(i.animal_id)
        loc = (a.location or "") if a else ""
        if is_placeholder_location(loc):
            loc = ""
        locs[loc or "no location"] += 1
    gcounts = _group_member_counts(sb, issues)
    out = [
        "",
        f"## Issue summary — {len(issues)} total "
        f"({lvl.get('Error', 0)} errors, {lvl.get('Warning', 0)} warnings, "
        f"{lvl.get('Info', 0)} info)",
        "",
        "| Severity | Check | Count |",
        "|---|---|---|",
    ]
    sev_order = {"Error": 0, "Warning": 1, "Info": 2}
    for (lv, rule), n in sorted(rules.items(),
                                key=lambda kv: (sev_order[kv[0][0]],
                                                -kv[1])):
        n_animals = len({i.animal_id for i in issues if i.rule == rule})
        if rule in gcounts:
            unit = f"{n} group(s), {gcounts[rule]} records"
        elif n_animals == n:
            unit = f"{n} record(s)"
        else:
            unit = f"{n} flag(s) on {n_animals} animal(s)"
        out.append(f"| {lv} | {rule} | {unit} |")
    out += [
        "",
        "## Issues per institution (recorded location)",
        "",
    ]
    for loc, n in locs.most_common(15):
        out.append(f"- {loc}: {n}")
    if len(locs) > 15:
        out.append(f"- …and {len(locs) - 15} more locations")

    present = {i.rule for i in issues}
    out += [
        "",
        "## Check glossary (what each found check means and its "
        "typical resolution)",
        "",
    ]
    for rule in sorted(present,
                       key=lambda r: min(sev_order.get(i.level.value, 9)
                                         for i in issues
                                         if i.rule == r)):
        if rule in CHECK_GUIDE:
            out.append(f"- **{rule}**: {CHECK_GUIDE[rule]}")
    out += [
        "",
        "## Issues grouped by check",
        "",
    ]
    by_rule: dict = {}
    for i in issues:
        by_rule.setdefault((i.level.value, i.rule), []).append(i)
    for (lv, rule), group in sorted(
            by_rule.items(), key=lambda kv: (sev_order[kv[0][0]],
                                             -len(kv[1]))):
        n_animals = len({i.animal_id for i in group})
        if rule in gcounts:
            unit = f"{len(group)} group(s), " \
                   f"{gcounts[rule]} member records"
        elif n_animals == len(group):
            unit = f"{len(group)} record(s)"
        else:
            unit = f"{len(group)} flag(s) across " \
                   f"{n_animals} animal(s)"
        out.append(f"### {rule} — {lv} — {unit}")
        for i in group:
            out.append(f"- {i.animal_id} {i.field}: {i.message}")
        out.append("")
    flagged = sorted({i.animal_id for i in issues})
    out += [
        "",
        f"## Flagged records ({len(flagged)} animals, key fields)",
        "",
    ]
    for aid in flagged:
        a = sb.by_id.get(aid)
        if a:
            out.append(f"- {_record_line(sb, a)}")

    desc = _descendant_counts(sb)
    ranked = sorted(((desc.get(aid, 0), aid) for aid in flagged),
                    reverse=True)
    ranked = [(n, aid) for n, aid in ranked if n]
    if ranked:
        out += [
            "",
            "## Impact — descendant footprint of flagged animals",
            "",
            "How many descendants each flagged animal has in the "
            "recorded pedigree — the wider an error propagates, the "
            "more it distorts the analysis.",
            "",
            "| Animal | Recorded descendants |",
            "|---|---|",
        ]
        for n, aid in ranked[:30]:
            out.append(f"| {aid} | {n} |")
        if len(ranked) > 30:
            out.append(f"| … | {len(ranked) - 30} more flagged animals "
                       f"have descendants |")

    out += _moves_appendix(sb, flagged)
    return out


def _aux_sections(sb) -> list:
    """Summaries of merged auxiliary data: ZIMS event windows and the
    annual census. Empty if neither was loaded."""
    out = []
    has_events = any(a.extras.get("BirthType") or a.extras.get("ExitMethod")
                     for a in sb.animals)
    if has_events:
        def count_of(key):
            c = Counter((a.extras.get(key) or "").strip()
                        for a in sb.animals if a.extras.get(key))
            return c
        out += ["", "## ZIMS event-window data (auxiliary export)", ""]
        for key, label in (("BirthType", "Birth types"),
                           ("EntryMethod", "Entry methods"),
                           ("ExitMethod", "Exit methods"),
                           ("Censor", "Censor status")):
            c = count_of(key)
            if c:
                out.append(f"- {label}: " + ", ".join(
                    f"{k or '?'}={n}" for k, n in c.most_common()))
        ltf = [a.id for a in sb.animals
               if "ltf" in (a.extras.get("ExitMethod") or "").lower()
               or "lost" in (a.extras.get("ExitMethod") or "").lower()]
        if ltf:
            out.append(f"- Lost-to-follow-up animals: "
                       f"{', '.join(sorted(ltf))}")
        est = sum(1 for a in sb.animals
                  if (a.extras.get("BirthEst") or "").lower()
                  not in ("", "none")
                  or (a.extras.get("ExitEst") or "").lower()
                  not in ("", "none"))
        if est:
            out.append(f"- Animals with estimated dates in ZIMS: {est}")
        living = sum(1 for a in sb.animals
                     if not a.dead and not is_pseudo_id(a.id))
        alive = sum(1 for a in sb.animals
                    if "alive" in (a.extras.get("ExitMethod")
                                   or "").lower())
        if alive or ltf:
            # The true event-window end is the censored-exit date in
            # the event export (== export date), NOT the studbook's
            # 'Current Through' data-currency field.
            from ht_qc.models import parse_date
            ce_dates = Counter()
            for a in sb.animals:
                if "alive" in (a.extras.get("ExitMethod")
                               or "").lower():
                    d = parse_date(a.extras.get("ZIMSExit") or "")
                    if d:
                        ce_dates[d] += 1
            win_end, win_n = (ce_dates.most_common(1)[0]
                              if ce_dates else (None, 0))
            wnote = (f"{win_end} — all {win_n} records classified "
                     f"as alive at window end share this "
                     f"censored-exit date, confirming it as the "
                     f"window end"
                     if len(ce_dates) == 1 else
                     f"{win_end} (inferred — {len(ce_dates)} distinct "
                     f"censored-exit dates present: "
                     f"{', '.join(f'{d}×{n}' for d, n in ce_dates.most_common(5))})")
            out.append(
                f"- Living reconciliation: the studbook flags "
                f"{living} living, while ZIMS records {alive} alive "
                f"at event-window end ({wnote}) plus {len(ltf)} "
                f"lost-to-follow-up.")
            cur = parse_date(sb.meta.get("Current Through") or "")
            if cur:
                post_ids = sorted(a.id for a in sb.animals
                                  if not is_pseudo_id(a.id)
                                  and a.birth and a.birth > cur)
                out.append(
                    f"- Reference dates: the export header's "
                    f"'Current Through' ({sb.meta['Current Through']}) "
                    f"is the studbook's stated data-currency date, "
                    f"NOT the event-window end — {len(post_ids)} "
                    f"animals in the data were hatched after it "
                    f"({', '.join(post_ids)}; events are still "
                    f"recorded for them). Both counts above refer "
                    f"to the export date; reconcile before deciding "
                    f"the analysis population.")

        # Origin cross-check — every BirthType × parent-coding combo,
        # so definitional differences and real contradictions are
        # separated animal by animal.
        combos: dict = defaultdict(list)
        for a in sb.animals:
            if is_pseudo_id(a.id):
                continue
            bt = (a.extras.get("BirthType") or "").strip()
            if not bt:
                continue
            s, d = classify_parent(a.sire), classify_parent(a.dam)
            if s == "id" or d == "id":
                pc = "concrete parent(s)"
            elif s == "wild" or d == "wild":
                pc = "WILD parent code(s)"
            else:
                pc = "no concrete parents"
            combos[(bt, pc)].append(a.id)
        meaning = {
            ("wild", "concrete"):
                "CONTRADICTION — Wild Hatch recorded but concrete "
                "captive parents; verify",
            ("wild", "wild"):
                "Wild Hatch + WILD parent codes — consistent",
            ("wild", "unk"):
                "Wild Hatch recorded; no concrete parent IDs — no "
                "contradiction shown",
            ("captive", "concrete"):
                "Captive Hatch + concrete parents — consistent",
            ("captive", "wild"):
                "CONTRADICTION — Captive Hatch recorded but WILD "
                "parent codes; verify",
            ("captive", "unk"):
                "Captive Hatch; no concrete parents — a parentage "
                "gap worth investigating, not a contradiction",
            ("unknown", "concrete"):
                "BirthType unknown; captive parents recorded — "
                "verify birth type",
            ("unknown", "wild"):
                "BirthType unknown; WILD parent coding recorded — "
                "verify origin evidence",
            ("unknown", "unk"):
                "origin and parents both unrecorded — no "
                "contradiction shown",
        }
        if combos:
            out += [
                "",
                "### Origin cross-check — ZIMS birth type vs studbook "
                "parent coding",
                "",
                "| Birth type | Parent coding | Animals | "
                "Interpretation |",
                "|---|---|---|---|",
            ]
            pckeys = {"concrete parent(s)": "concrete",
                      "WILD parent code(s)": "wild",
                      "no concrete parents": "unk"}
            for (bt, pc), ids in sorted(combos.items()):
                btkey = "wild" if "wild" in bt.lower() else \
                    "captive" if "captive" in bt.lower() else bt.lower()
                m = meaning.get((btkey, pckeys[pc]), "—")
                shown = f"{len(ids)}: {', '.join(sorted(ids))}" \
                    if len(ids) <= 12 else f"{len(ids)}"
                out.append(f"| {bt} | {pc} | {shown} | {m} |")
    if sb.census:
        c = sb.census
        first, last = c[0], c[-1]
        out += [
            "", "## Annual census trend (PMx exchange census)", "",
            f"- {first['year']}: {first['total']} animals "
            f"({first['wildborn']} wild-born, {first['captive']} "
            f"captive-born)",
            f"- {last['year']}: {last['total']} animals "
            f"({last['wildborn']} wild-born, {last['captive']} "
            f"captive-born)",
            "",
            "Recent years:",
            "",
            "| Year | Total | M | F | ?sex | Wild-born | Captive-born |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in c[-12:]:
            out.append(f"| {r['year']} | {r['total']} | {r['male']} "
                       f"| {r['female']} | {r['unk_sex']} "
                       f"| {r['wildborn']} | {r['captive']} |")
    return out


def gen_briefing(res, pairs, projection, flags, sb=None,
                 issues=None, full_pedigree=False) -> str:
    from ht_gen.genetics import population_metrics
    out = [
        INSTRUCTIONS_GEN,
        "# COMPUTED FACTS\n",
    ]
    if sb is not None:
        species = sb.meta.get("Common Name") \
            or sb.meta.get("Scientific Name") or "unknown species"
        out += [
            f"Source file: {sb.path or '(unsaved)'}  "
            f"({sb.source_format})",
            f"Species: {species}",
        ]
        out += _fingerprint(sb)
        out += _provenance(sb)
    if getattr(res, "blocked", None):
        out += [
            "",
            "## ANALYSIS BLOCKED — invalid pedigree",
            "",
            "The pedigree failed identity/acyclicity checks:",
        ]
        out += [f"- {b}" for b in res.blocked]
        out += [
            "Do NOT treat the figures below as usable breeding "
            "guidance — pairing suggestions, scenario figures and "
            "exports were withheld in the app for the same reason.",
        ]
    out += [
        "",
        "## Population genetics metrics",
        "",
    ]
    for k, v in population_metrics(res):
        out.append(f"- {k}: {v}")
    order = sorted(range(len(res.animals)), key=lambda i: -res.F[i])
    out += ["", "## Highest-inbreeding animals (top 15)", "",
            "| ID | F | Mean kinship |", "|---|---|---|"]
    for i in order[:15]:
        a = res.animals[i]
        out.append(f"| {a.id} | {res.F[i]:.4f} | {res.MK[i]:.4f} |")
    out += ["", "## Top candidate breeding pairs (lowest offspring "
            "inbreeding)", "",
            "Note: living, fertile-coded animals only; each animal "
            "appears at most 3 times so recommendations spread across "
            "the population. Identical scores are ties — equal rank, "
            "not a preferred ordering.", "",
            "| Sire | Dam | Offspring F | Parental MK |",
            "|---|---|---|---|"]
    for k, mk, m, f in pairs[:15]:
        out.append(f"| {res.animals[m].id} | {res.animals[f].id} "
                   f"| {k:.4f} | {mk:.4f} |")
    fout = sorted(range(len(res.founders)),
                  key=lambda k: -res.contrib[k])
    out += ["", "## Top founder contributions to the living gene pool",
            "", "| Founder | % contribution |", "|---|---|"]
    for k in fout[:10]:
        a = res.animals[res.founders[k]]
        wild = classify_parent(a.sire) == "wild" \
            and classify_parent(a.dam) == "wild"
        tag = "wild" if wild else "unknown-parent"
        out.append(f"| {a.id} ({tag}) | {100 * res.contrib[k]:.1f}% |")
    out += ["", "## Gene-diversity projection (drift only)", "",
            "| Years | GD% |", "|---|---|"]
    for t, gd in projection:
        out.append(f"| {t} | {gd:.1f}% |")
    if flags:
        out += ["", "## Anomaly flags", ""]
        for sev, ids, msg in flags:
            out.append(f"- [{sev}] {', '.join(ids)}: {msg}")
    if issues is not None and sb is not None:
        out += ["", "# DATA-QUALITY VALIDATION RESULTS", ""]
        out += _issue_sections(sb, issues)
        out += _aux_sections(sb)
    out += ["", METHODOLOGY]
    if full_pedigree and sb is not None:
        out += _pedigree_appendix(sb)
    out += [
        "",
        "# Questions your report should answer",
        "",
        "1. How healthy is this population genetically — GD retained, "
        "inbreeding, founder representation?",
        "2. Which lineages dominate the gene pool, and which are "
        "under-represented?",
        "3. What do the top breeding recommendations imply, and are any "
        "of the flagged records distorting the analysis?",
        "4. What would you tell a zoo breeding-programme committee in "
        "three sentences?",
    ]
    return "\n".join(out)


INSTRUCTIONS_COLL = """\
# Instructions for the AI

You are helping an EEP coordinator brief ONE holding collection in a
zoo breeding programme. Everything under "COMPUTED FACTS" was
calculated by deterministic software from the studbook and the
programme's own records — it is reproducible arithmetic, not your
estimate. The "YOUR INSTRUCTIONS" section is the programme's decided
plan for this collection (approved recommendations only) — treat it
as fixed programme business, not a suggestion to re-litigate.

Your job is interpretation only, written for a busy keeper who did not
ask for jargon:

- Explain what this collection's animals mean for the shared
  population — who matters most and why.
- Flag anything at this collection that needs attention BEFORE it can
  act on its instructions (data problems, missing replies, genetic
  concerns), plainly and in priority order.
- Where the within-collection pairing options conflict with the
  instruction sheet, say so explicitly rather than silently preferring
  either.
- Say when the data is too thin to conclude — never invent.
"""


def collection_briefing(prog, sb, res, inst, cycle_id="",
                        issues=None, full_pedigree=False) -> str:
    """AI briefing scoped to one collection — its holdings, its
    instruction sheet, its problems, its local pairing options.

    ``prog`` may be None (no programme state) — the sheet/pending
    sections are then omitted rather than invented.
    """
    inst = (inst or "").strip()
    out = [INSTRUCTIONS_COLL, "# COMPUTED FACTS\n"]
    if sb is not None:
        species = sb.meta.get("Common Name") \
            or sb.meta.get("Scientific Name") or "unknown species"
        out += [
            f"Source file: {sb.path or '(unsaved)'}  "
            f"({sb.source_format})",
            f"Species: {species}",
            f"Collection: {inst}",
        ]

    # ---- holdings ----------------------------------------------------
    here = []                      # (animal, res_idx or None)
    if sb is not None:
        res_idx = {}
        if res is not None:
            res_idx = {a.id: i for i, a in enumerate(res.animals)}
        for a in sb.animals:
            if (a.location or "").upper() == inst.upper() \
                    and not a.dead and not a.death:
                here.append((a, res_idx.get(a.id)))
    notes = {}
    if prog is not None:
        from ht_prog import status as mst
        notes = mst.notes(prog, [a.id for a, _ in here])
    out += ["", f"## Holdings at {inst} — {len(here)} living animal(s)",
            "",
            "| ID | Sex | Born | Sire | Dam | F | MK | Status |",
            "|---|---|---|---|---|---|---|---|"]
    for a, i in sorted(here, key=lambda t: t[0].id):
        f = f"{res.F[i]:.3f}" if i is not None else "—"
        mk = f"{res.MK[i]:.4f}" if i is not None else "—"
        sex = a.sex[1] if len(a.sex) > 1 else (a.sex_raw or "?")
        out.append(
            f"| {a.id} | {sex} | {a.birth_raw or '?'} "
            f"| {a.sire or '?'} | {a.dam or '?'} | {f} | {mk} "
            f"| {notes.get(a.id, '—')} |")
    if res is None:
        out += ["", "No genetics analysis has been run — F and MK "
                "columns are unavailable, and nothing below should be "
                "read as a genetic recommendation."]

    # ---- the instruction sheet ----------------------------------------
    if prog is not None and sb is not None:
        try:
            from ht_prog import masterplan as mp
            sheet = mp.build_sheet(prog, sb, res, inst,
                                   cycle_id=cycle_id)
            rendered = mp.render_text(sheet)
        except Exception as ex:                    # never block a report
            rendered = f"(instruction sheet unavailable: {ex})"
        out += ["", "## YOUR INSTRUCTIONS (decided programme plan — "
                "approved recommendations only)", "",
                "```", rendered.rstrip(), "```"]

    # ---- within-collection pairing options -----------------------------
    if res is not None:
        from ht_gen import planning
        males, females, Km, em, ef = planning.mate_matrix(
            res, location=inst,
            exclude=(mst.excluded_ids(prog, "breed")
                     if prog is not None else None))
        cells = [(float(Km[r, c]), males[c], females[r])
                 for r in range(len(females)) if ef[r]
                 for c in range(len(males)) if em[c]]
        cells.sort()
        out += ["", "## Within-collection pairing options "
                "(lowest kinship first — transfers excluded)", "",
                "| Sire | Dam | Pair kinship (= offspring F) |",
                "|---|---|---|"]
        for k, m, f in cells[:10]:
            out.append(f"| {res.animals[m].id} | {res.animals[f].id} "
                       f"| {k:.4f} |")
        if not cells:
            out.append("| — | — | no eligible within-collection "
                       "pair |")

        # ---- genetic concerns at this collection ----------------------
        from ht_gen import genetics as gg
        concerns = [i for _, i in here
                    if i is not None and res.F[i] >= 0.125]
        flagged = [(sev, ids, msg)
                   for sev, ids, msg in gg.anomaly_flags(res)
                   if any(a in {x.id for x, _ in here} for a in ids)]
        if concerns or flagged:
            out += ["", "## Genetic concerns at this collection", ""]
            for i in sorted(concerns, key=lambda i: -res.F[i]):
                out.append(
                    f"- {res.animals[i].id}: inbreeding "
                    f"F = {res.F[i]:.3f} (≥0.125)")
            for sev, ids, msg in flagged:
                out.append(f"- [{sev}] {', '.join(ids)}: {msg}")

    # ---- outstanding programme items ----------------------------------
    if prog is not None:
        from ht_prog import tracker as trk
        from ht_prog import updates as upd
        pending_recs = [(r, resp)
                        for r, resp in trk.outstanding_responses(prog)
                        if resp.institution.upper() == inst.upper()]
        open_returns = [rq for rq in prog.update_requests
                        if rq.institution.upper() == inst.upper()
                        and rq.sent_at and rq.state == "sent"]
        if pending_recs or open_returns:
            out += ["", "## Programme items awaiting THIS collection", ""]
            for r, resp in pending_recs:
                out.append(
                    f"- Recommendation {r.id} ({r.kind}) — approved, "
                    "no response recorded yet")
            for rq_ in open_returns:
                out.append(
                    f"- Data-return {rq_.id} for {rq_.period} — sent "
                    f"{(rq_.sent_at or '')[:10]}, not yet submitted")

    # ---- data-quality issues at this collection -----------------------
    if issues is not None and sb is not None:
        keep = {a.id for a, _ in here}
        mine = [i for i in issues
                if (sb.by_id.get(i.animal_id)
                    and (sb.by_id[i.animal_id].location or "")
                    .upper() == inst.upper())
                or i.animal_id in keep]
        if mine:
            out += ["", "# DATA-QUALITY ISSUES AT THIS COLLECTION", ""]
            out += _issue_sections(sb, mine)

    out += ["", METHODOLOGY]
    if full_pedigree and here:
        out += ["", "## Pedigree rows (this collection only)", ""]
        out += [_record_line(sb, a) for a, _ in sorted(
            here, key=lambda t: t[0].id)]
    out += [
        "",
        "# Questions your report should answer",
        "",
        "1. What should this collection actually DO this year, in "
        "order — and what is blocking it?",
        "2. Which of its animals matter most to the shared gene "
        "pool, and is any of them being under-used?",
        "3. Do the within-collection pairing options support or "
        "conflict with the instruction sheet?",
        "4. Which data problems must the collection fix in its next "
        "return for the plan to stay sound?",
        "5. One-paragraph summary the keeper can read to a manager.",
    ]
    return "\n".join(out)


INSTRUCTIONS_PAIR = """\
# Instructions for the AI

You are helping a zoo studbook keeper write a fuller, curator-facing
breeding recommendation for ONE proposed pairing in a managed
population (PMx / EEP / SSP style). Everything under "COMPUTED FACTS"
was calculated by deterministic software from the studbook —
reproducible arithmetic, not your estimate.

Your job is interpretation only:

- Turn the facts into a clear recommendation a registrar or
  collection manager can act on — genetics, timing, logistics,
  caveats.
- Keep the computed verdict's sense: do not soften an "avoid" into a
  "maybe", and do not promote a pairing the data flags.
- Confidence per claim: HIGH = directly implied by the facts;
  MEDIUM = reasonable inference; LOW = needs outside information.
  Say which fact supports each claim.
- Do NOT invent animals, dates, institutions or species biology that
  are not in this document. Unknown parents were treated as
  founders; a zero kinship means "no shared ancestry found in the
  recorded pedigree", not proof of true unrelatedness — say so where
  it matters.
- Remind the reader that health, behaviour, current holdings and
  compatibility are not in the data and need curator confirmation.

Suggested structure:
1. **Recommendation** — the verdict plus the single next action,
   one paragraph.
2. **The animals** — who they are, lineage value, breeding history.
3. **The genetics** — relatedness, expected offspring inbreeding and
   mean kinship, founder/diversity impact.
4. **Timing & logistics** — breeding-age windows, transfer needed.
5. **Alternatives** — how the other candidate mates compare.
6. **Caveats** — assumptions, and what must be confirmed before any
   animal moves.
"""


def _pair_brief_table(d) -> list:
    from ht_gen.planning import K_OK, K_MARGINAL
    return [
        "| | |",
        "|---|---|",
        f"| Sire | {d['sm'].id} |",
        f"| Dam | {d['dm'].id} |",
        f"| Pair kinship (expected offspring inbreeding F) "
        f"| {d['k']:.4f} |",
        f"| Reading | {d['rating']} — {d['rel']} |",
        f"| Expected offspring mean kinship | {d['off_mk']:.4f} "
        f"(pool mean {d['mean_mk']:.4f}) |",
        f"| Prior offspring together | {d['n_shared']} |",
        f"| Verdict | {d['verdict']} |",
        f"| Reason | {d['vreason']} |",
        f"| Recommended action | {d['action']} |",
        "",
        f"Kinship bands: < {K_OK} recommended · "
        f"{K_OK}–{K_MARGINAL} acceptable with justification · "
        f"≥ {K_MARGINAL} avoid · ≥ 0.25 severely inbred offspring.",
    ]


def _parent_table(label, stat) -> list:
    out = ["", f"## {label}", "", "| | |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in stat.items()]
    return out


def _alt_table(rows) -> list:
    out = ["", "| Mate | Pair kinship | Offspring MK | Location |"
           " Age / range | Status |",
           "|---|---|---|---|---|---|"]
    for r in rows:
        status = r["elig"] or "no caveats on record"
        chosen = " (this pair)" if r["chosen"] else ""
        out.append(
            f"| {r['id']}{chosen} | {r['k']:.4f} | {r['off_mk']:.4f}"
            f" | {r['loc']} | {r['age_pos']} | {status} |")
    return out


def pair_briefing(res, m, f, exclude=None, status_notes=None,
                  sb=None) -> str:
    """Self-contained AI briefing pack for the sire x dam pair —
    every computed fact behind pair_report as markdown the AI can
    expand into a fuller curator-facing report."""
    from ht_gen.planning import _pair_report_data
    d = _pair_report_data(res, int(m), int(f), exclude=exclude,
                          status_notes=status_notes)
    out = [INSTRUCTIONS_PAIR, "# COMPUTED FACTS\n"]
    if sb is not None:
        species = (sb.meta.get("Common Name")
                   or sb.meta.get("Scientific Name")
                   or "unknown species")
        out += [f"Source file: {sb.path or '(unsaved)'}  "
                f"({sb.source_format})",
                f"Species: {species}"]
        out += _fingerprint(sb)
        out += _provenance(sb)
    if d["blocked"]:
        out += [
            "", "## ANALYSIS BLOCKED — invalid pedigree", "",
            "The pedigree failed identity/acyclicity checks — every "
            "figure below is inspection data, NOT breeding guidance.",
        ]
    out += ["", "## Proposed pairing", ""]
    out += _pair_brief_table(d)
    out += _parent_table(f"Sire {d['sm'].id}", d["sstat"])
    out += _parent_table(f"Dam {d['dm'].id}", d["dstat"])
    for head, par in (("Summary", d["summary"]),
                      ("Genetics", d["gen_par"]),
                      ("Breeding timing", d["timing_par"]),
                      ("Population impact", d["impact_par"]),
                      ("Founder representation", d["founder_par"]),
                      ("Logistics", d["logistics_txt"]),
                      ("Analysis pool", d["pool_par"])):
        if par:
            out += ["", f"## {head}", "", par]
    if d["before"]:
        out += ["", "## Before acting", "", d["before"]]
    if d["caveats"]:
        out += ["", "## Caveats on record", ""]
        out += [f"- {c}" for c in d["caveats"]]
    if d["sc"]:
        out += ["", "## Pool metrics if one offspring joins", "",
                "| Metric | Current pool | With offspring |",
                "|---|---|---|",
                f"| Animals | {d['cur']['n']:.0f} "
                f"| {d['sc']['n']:.0f} |",
                f"| Gene diversity | {100 * d['cur']['gd']:.4f}% "
                f"| {100 * d['sc']['gd']:.4f}% |",
                f"| Founder genome equivalents "
                f"| {d['cur']['fge']:.2f} | {d['sc']['fge']:.2f} |",
                f"| Mean inbreeding F | {d['cur']['mean_f']:.4f} "
                f"| {d['sc']['mean_f']:.4f} |",
                f"| Mean kinship | {d['cur']['mean_mk']:.4f} "
                f"| {d['sc']['mean_mk']:.4f} |"]
    if d["fshifts"]:
        out += ["", "## Founder shares carried by an offspring", "",
                "| Founder | Offspring share | Pool share | Change |",
                "|---|---|---|---|"]
        for fid, sh, ps, dlt in d["fshifts"]:
            out.append(f"| {fid} | {100 * sh:.1f}% | {100 * ps:.1f}%"
                       f" | {100 * dlt:+.2f} pp |")
    out += ["", "## Alternative mates (lowest recorded kinship)", "",
            "Context for 'does a better-matched option exist?' — "
            "kinship only, not compatibility.",
            "", f"### For sire {d['sm'].id}"]
    out += _alt_table(d["alt_s"])
    out += ["", f"### For dam {d['dm'].id}"]
    out += _alt_table(d["alt_d"])
    out += ["", METHODOLOGY]
    out += [
        "",
        "# Questions your report should answer",
        "",
        "1. Should this pairing proceed, wait, or be dropped — and "
        "what is the one-line reason?",
        "2. What does an offspring contribute to the gene pool, "
        "and is there a better-matched alternative for either "
        "parent?",
        "3. What has to happen logistically — who moves, and is "
        "either animal's timing a real constraint?",
        "4. What must the curator confirm before any transfer is "
        "booked?",
    ]
    return "\n".join(out)


INSTRUCTIONS_MATE = """\
# Instructions for the AI

You are helping a zoo studbook keeper write a fuller mate-selection
report for ONE animal in a managed population (PMx / EEP / SSP
style). Everything under "COMPUTED FACTS" was calculated by
deterministic software from the studbook — every recorded-living
member of the opposite sex, available or not, scored and explained.

Your job is interpretation only:

- Turn the candidate table into a clear recommendation: the best
  few matches, why they lead, what each costs in transfers, and
  which animals to rule out and why.
- Respect the verdicts and bands: recommended (< 0.0625), acceptable
  (0.0625–0.125), avoid (>= 0.125), withheld (coordinator-managed),
  unavailable. Never promote an avoid-tier or withheld animal as a
  recommendation — explain them instead.
- Confidence per claim: HIGH = directly implied by the facts;
  MEDIUM = reasonable inference; LOW = needs outside information.
  Say which fact supports each claim.
- Do NOT invent animals, dates, institutions or species biology that
  are not in this document. Unknown parents were treated as
  founders; a zero kinship means "no shared ancestry found in the
  recorded pedigree", not proof of true unrelatedness — say so where
  it matters.
- Remind the reader that health, behaviour, current holdings and
  compatibility are not in the data and need curator confirmation.

Suggested structure:
1. **Recommendation** — the top matches and the headline action.
2. **The subject** — who the animal is and what it brings
   genetically.
3. **Recommended mates** — the leading candidates and why,
   including the no-transfer option if one exists.
4. **Acceptable / avoid** — who sits in the middle bands and why
   they were or were not ruled out.
5. **Withheld & unavailable** — the managed and currently
   unusable animals, and what would change if they were freed.
6. **Caveats** — assumptions, and what must be confirmed before
   any pairing is actioned.
"""


def mate_briefing(res, i, exclude=None, status_notes=None,
                  sb=None) -> str:
    """Self-contained AI briefing pack for the mate-prospects report
    — the subject plus every scored candidate, as markdown the AI
    can expand into a fuller report."""
    from ht_gen.planning import (K_OK, K_MARGINAL, age_years,
                                  _mate_summary, mate_prospects)
    d = mate_prospects(res, int(i), exclude=exclude,
                       status_notes=status_notes)
    a = d["subject"]
    n_off = sum(1 for x in res.animals
                if x.sire == a.id or x.dam == a.id)
    out = [INSTRUCTIONS_MATE, "# COMPUTED FACTS\n"]
    if sb is not None:
        species = (sb.meta.get("Common Name")
                   or sb.meta.get("Scientific Name")
                   or "unknown species")
        out += [f"Source file: {sb.path or '(unsaved)'}  "
                f"({sb.source_format})",
                f"Species: {species}"]
        out += _fingerprint(sb)
        out += _provenance(sb)
    if d["blocked"]:
        out += [
            "", "## ANALYSIS BLOCKED — invalid pedigree", "",
            "The pedigree failed identity/acyclicity checks — every "
            "figure below is inspection data, NOT breeding guidance.",
        ]
    age = age_years(a)
    out += [
        "", "## Subject animal", "",
        "| | |", "|---|---|",
        f"| Studbook ID | {a.id} |",
        f"| Sex | {a.sex[1]} |",
        f"| Born (age) | {a.birth_raw or '—'}"
        + (f" (~{age:.1f} yrs)" if age is not None else "") + " |",
        f"| Location | {a.location or '—'} |",
        f"| Sire × dam | {a.sire or '—'} × {a.dam or '—'} |",
        f"| Inbreeding F | {float(res.F[d['i']]):.4f} |",
        f"| Mean kinship | {float(res.MK[d['i']]):.4f} "
        f"(pool mean {d['mean_mk']:.4f}) |",
        f"| Offspring on record | {n_off} |",
        "| Eligibility | "
        + ("; ".join(d["subject_elig"]) or "no caveats on record")
        + " |",
    ]
    if d["subject_managed"]:
        out.append(f"| Coordinator status | {d['subject_managed']} |")
    out += [
        "",
        f"Kinship bands: < {K_OK} recommended · "
        f"{K_OK}–{K_MARGINAL} acceptable with justification · "
        f"≥ {K_MARGINAL} avoid · ≥ 0.25 severely inbred offspring.",
        "",
        "## Report summary (computed)", "",
        _mate_summary(res, d),
        "",
        "## Candidate field — every recorded-living "
        "opposite-sex animal", "",
        "Best first. 'Offspring MK' is the expected mean kinship of "
        "a hypothetical offspring against the analysis pool.",
        "",
        "| Mate | Location | Age / range | Pair kinship | "
        "Offspring MK | Prior offspring | Verdict | Reasons for |"
        " Reasons against |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in d["cands"]:
        verdict = c["verdict"] \
            + (f" ({c['managed']})" if c["managed"] else "")
        pros = "; ".join(c["pros"]) or "—"
        cons = "; ".join(c["cons"]) or "—"
        out.append(
            f"| {c['id']} | {c['loc']} | {c['age_pos']} "
            f"| {c['k']:.4f} | {c['off_mk']:.4f} | {c['n_off']} "
            f"| {verdict} | {pros} | {cons} |")
    out += ["", METHODOLOGY]
    out += [
        "",
        "# Questions your report should answer",
        "",
        "1. Who are the best mates for this animal right now, and "
        "what does each of the top choices cost in transfers?",
        "2. Is there a recommended or acceptable mate already at "
        "the same institution — and if not, what is the best "
        "transfer option?",
        "3. Which candidates are only unavailable because of the "
        "managed list or pool selection — would freeing any of "
        "them change the answer?",
        "4. Which close relatives look tempting on availability "
        "but should be ruled out on relatedness, and why?",
        "5. What must the curator confirm before a pairing is "
        "actioned?",
    ]
    return "\n".join(out)
