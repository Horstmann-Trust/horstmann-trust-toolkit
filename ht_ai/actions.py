"""Extract a structured action plan from an AI-generated report and
draft follow-up emails to holding institutions.

The AI is instructed (see briefing.INSTRUCTIONS / INSTRUCTIONS_GEN) to
write its action plan as '### <check> — <count>' sections with labelled
bullets (Affected records / What to do / Confidence) plus a 'Who to
contact' section. This module parses that structure, enriches it with
the real issue data when a studbook is loaded, and drafts the emails.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from ht_qc.models import is_placeholder_location
from .briefing import CHECK_GUIDE

# Checks whose resolution usually involves the holding institution —
# derived from the check glossary rather than hard-coded.
_CONTACT_RULES = {r for r, g in CHECK_GUIDE.items()
                  if re.search(r"institution|email|ask the", g, re.I)}
_KNOWN_RULES = set(CHECK_GUIDE)


@dataclass
class Action:
    title: str = ""                        # check name / short label
    detail: str = ""                       # count / severity from the heading
    rule: str = ""                         # matched checker rule, if any
    affected: list = field(default_factory=list)      # animal IDs
    recommendation: str = ""               # "what to do" text
    explanation: str = ""                  # what it means / likely cause
    confidence: str = ""                   # HIGH / MEDIUM / LOW
    needs_contact: bool = False
    institutions: list = field(default_factory=list)  # location names
    issues: list = field(default_factory=list)        # (id, field, msg)
    contact_text: str = ""                 # 'who to contact' entry

    @property
    def owner(self) -> str:
        if not self.needs_contact:
            return "Keeper"
        if self.institutions:
            return "Institution: " + ", ".join(self.institutions)
        return "Institution (see report)"


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
_HEAD_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
# A whole-line **bold** string is how most chat AIs write
# sub-headings — treat it as a pseudo-heading when it looks like
# a title, not a labelled bullet ("**What to do**:" stays a label).
_BOLD_HEAD_RE = re.compile(r"^\s*\*\*([^*]{3,120})\*\*\s*:?\s*$")

# Major report sections that are NOT per-check action blocks.
_SKIP_TITLE = re.compile(
    r"summary|assessment|representation|suggestion|order of work|"
    r"committee|glossary|instruction|computed facts|methodolog|"
    r"appendix|fingerprint|question|action plan|recommended", re.I)

_BOLD_LABEL_RE = re.compile(
    r"^\s*(?:[-*•]\s*|\d+[.)]\s*)?\*\*([^*]{2,50})\*\*\s*:?\s*(.*)$")
_PLAIN_LABEL_RE = re.compile(
    r"^\s*(?:[-*•]\s*)([A-Za-z][A-Za-z /&()'-]{2,50}?)\s*:\s+(.+)$")

_LABELS = {
    "affected records": "affected", "affected animals": "affected",
    "affected ids": "affected", "affected": "affected",
    "what to do": "rec", "recommended action": "rec",
    "recommended actions": "rec", "action": "rec", "actions": "rec",
    "fix": "rec", "next step": "rec", "next steps": "rec",
    "resolution": "rec", "recommendation": "rec",
    "confidence": "conf",
    "what it means": "expl", "most likely explanation": "expl",
    "explanation": "expl", "why it matters": "expl",
    "likely explanation": "expl",
}

_CONTACT_WORDS = re.compile(
    r"e-?mail|contact|ask (the |your |their )?(holding |source |"
    r"owning )?institution|institution (to|for|should)|"
    r"(verify|confirm|check) with (the |your |their )?"
    r"(institution|zoo|holder|source)|holding institution|"
    r"reach out|write to", re.I)

_ID_STOP = {"and", "or", "more", "record", "records", "animal", "animals",
            "id", "ids", "none", "all", "see", "list", "above", "the",
            "etc", "plus", "with", "flagged", "across", "fields"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _contains(haystack: str, needle: str) -> bool:
    return bool(re.search(r"(?<![\w])" + re.escape(needle) + r"(?![\w])",
                          haystack, re.I))


def _bold_title(line: str):
    """Inner text of a standalone **bold** line when it qualifies as
    a pseudo-heading — contains a ' — detail' separator, a leading
    number, or matches a known checker rule; and is NOT one of the
    recognised bullet labels."""
    m = _BOLD_HEAD_RE.match(line)
    if not m:
        return ""
    inner = m.group(1).strip().rstrip(":")
    core = re.sub(r"^\d+[.)]\s*", "", inner).strip()
    if not core or core.lower() in _LABELS:
        return ""
    if re.search(r"\s[—–]\s|\s-\s", inner) \
            or re.match(r"^\d+[.)]\s", inner) \
            or _norm(core) in _KNOWN_RULES:
        return inner
    return ""


def _sections(text: str) -> list:
    """[(level, title, body)] — each heading plus the text up to the
    next heading of any level. Standalone **bold** title lines count
    as level-7 pseudo-headings (many AIs use them instead of ###)."""
    lines = text.splitlines()
    heads = []                      # (line_idx, level, title)
    for i, l in enumerate(lines):
        m = _HEAD_RE.match(l)
        if m:
            heads.append((i, len(m.group(1)),
                          m.group(2).strip().rstrip("#").strip()))
            continue
        t = _bold_title(l)
        if t:
            heads.append((i, 7, t))
    out = []
    for k, (i, level, title) in enumerate(heads):
        end = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
        out.append((level, title,
                    "\n".join(lines[i + 1:end])))
    return out


def _label_map(body: str) -> dict:
    """Labelled bullets -> {canonical_key: text}. Continuation lines are
    folded into the current bullet (except after Confidence)."""
    out, cur = {}, None
    for line in body.splitlines():
        m = _BOLD_LABEL_RE.match(line) or _PLAIN_LABEL_RE.match(line)
        if m:
            label = m.group(1).strip().rstrip(":").lower()
            key = _LABELS.get(label)
            if key:
                cur = key
                out[key] = (out.get(key, "") + " " +
                            m.group(2).strip()).strip()
                continue
        if cur and cur != "conf" and line.strip():
            out[cur] += " " + line.strip().lstrip("-*• ")
    return out


def _id_list(text: str) -> list:
    ids = []
    for tok in re.split(r"[,\s;]+", text):
        tok = tok.strip().strip("().[]'*")
        if tok and re.fullmatch(r"[A-Za-z0-9_.\-]+", tok) \
                and tok.lower() not in _ID_STOP:
            ids.append(tok)
    return ids


def _action_from_block(name: str, detail: str, body: str,
                       locations: list) -> Action:
    act = Action(title=name.strip(" *"), detail=detail.strip())
    labels = _label_map(body)
    act.explanation = labels.get("expl", "")
    act.recommendation = labels.get("rec", "")
    raw_conf = labels.get("conf", "")
    m = re.search(r"\b(HIGH|MEDIUM|LOW)\b", raw_conf, re.I)
    act.confidence = m.group(1).upper() if m else raw_conf[:20]
    act.affected = _id_list(labels.get("affected", ""))
    hay = " ".join([act.title, act.detail, act.recommendation,
                    act.explanation, body[:400]])
    act.institutions = [l for l in locations if _contains(hay, l)]
    act.needs_contact = bool(_CONTACT_WORDS.search(hay)) \
        or bool(act.institutions)
    return act


def _parse_contacts(body: str, locations: list) -> dict:
    """'Who to contact' bullets -> {location-or-label: ask text}."""
    out = {}
    for line in body.splitlines():
        s = line.strip()
        s = re.sub(r"^[-*•]\s*|^\d+[.)]\s*", "", s).strip()
        if not s:
            continue
        m = re.match(r"\**(.+?)\**\s*[:—–-]\s*(.+)", s)
        label, rest = (m.group(1).strip(), m.group(2).strip()) if m \
            else ("", s)
        loc = next((l for l in locations
                    if _contains(label or s, l) or _contains(s, l)), None)
        key = loc or label or s[:60]
        out[key] = (out.get(key, "") + " " + rest).strip()
    return out


def _numbered_items(text: str) -> list:
    """List items of any flavour — '1.', '-', '*', '•', or bold-
    wrapped ('**1.' / '- **item**'). Returns de-marked text."""
    out = []
    for m in re.finditer(
            r"(?m)^\s*(?:\*\*)?(?:\d+[.)]|[-*•])(?:\*\*)?\s+(.+)$",
            text):
        item = re.sub(r"\*+", "", m.group(1)).strip()
        if len(item.split()) > 2:
            out.append(item)
    return out


def _table_items(text: str) -> list:
    """Markdown-table rows -> [cells...]. Skips the header row
    (the one followed by a --- separator) and separator rows."""
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not s.startswith("|") or re.fullmatch(r"[|\s\-:]+", s):
            continue
        if i + 1 < len(lines) and re.fullmatch(
                r"[|\s\-:]+", lines[i + 1].strip()):
            continue                            # header row
        cells = [re.sub(r"\*+", "", c).strip()
                 for c in s.strip("|").split("|")]
        cells = [c for c in cells if c]
        if len(cells) >= 2:
            out.append(cells)
    return out


def _short(item: str, words: int = 9) -> str:
    w = item.split()
    return " ".join(w[:words]) + ("…" if len(w) > words else "")


def parse_report(text: str, locations: list | None = None) -> list:
    """Report markdown -> [Action]. `locations` = real institution
    names from the loaded studbook, used to tag who to contact."""
    locations = locations or []
    actions, contact_map = [], {}
    for level, title, body in _sections(text):
        if "contact" in title.lower():
            contact_map.update(_parse_contacts(body, locations))
            continue
        if _SKIP_TITLE.search(title):
            continue
        parts = re.split(r"\s+[—–]\s+|\s+-\s+", title, maxsplit=1)
        name = re.sub(r"^\d+[.)]\s*", "", parts[0])
        detail = parts[1] if len(parts) > 1 else ""
        if level < 3 and "—" not in title and "–" not in title \
                and _norm(name) not in _KNOWN_RULES:
            continue
        actions.append(_action_from_block(name, detail, body,
                                          locations))

    # Merge the 'who to contact' section into matching actions, or
    # append contact entries that map to no check as their own rows.
    for label, ctxt in contact_map.items():
        tgt = next((a for a in actions
                    if label in a.institutions
                    or _contains(a.title + " " + a.detail + " " +
                                 a.recommendation, label)), None)
        if tgt:
            tgt.contact_text = (tgt.contact_text + " " + ctxt).strip()
            tgt.needs_contact = True
            if label in locations and label not in tgt.institutions:
                tgt.institutions.append(label)
        else:
            actions.append(Action(
                title=f"Contact {label}", contact_text=ctxt,
                recommendation=ctxt, needs_contact=True,
                institutions=[label] if label in locations else []))

    if not actions:
        # Fallback: the AI ignored the ### format — harvest whatever
        # list-ish structure it did produce (numbered items, bullets,
        # or a markdown table) from action-ish sections, or the whole
        # text if nothing is labelled.
        pool = "\n".join(b for _, t, b in _sections(text)
                         if re.search(
                             r"action|recommend|order|fix|next step|"
                             r"issue|priorit|follow.?up|to.?do",
                             t, re.I)) or text
        for item in _numbered_items(pool):
            act = Action(title=_short(item), recommendation=item)
            act.institutions = [l for l in locations
                                if _contains(item, l)]
            # prose words aren't IDs — keep digit-bearing tokens only;
            # attach_data refills the real list for matched checks
            act.affected = [t for t in _id_list(item)
                            if re.search(r"\d", t)]
            act.needs_contact = bool(_CONTACT_WORDS.search(item)) \
                or bool(act.institutions)
            m = re.search(r"\b(HIGH|MEDIUM|LOW)\b", item, re.I)
            act.confidence = m.group(1).upper() if m else ""
            actions.append(act)
    if not actions:
        # Last resort: a markdown table — first cell is the issue,
        # the rest join into the recommendation.
        for cells in _table_items(text):
            act = Action(title=_short(cells[0], 6),
                         recommendation="; ".join(cells[1:]))
            act.institutions = [l for l in locations
                                if _contains(" ".join(cells), l)]
            act.needs_contact = bool(
                _CONTACT_WORDS.search(" ".join(cells))) \
                or bool(act.institutions)
            actions.append(act)
    return actions


# ---------------------------------------------------------------------------
# Enrichment with real checker data
# ---------------------------------------------------------------------------
def attach_data(actions: list, sb, issues: list) -> None:
    """Match each parsed action to the deterministic check results:
    fills real affected IDs, per-record messages and institutions."""
    by_rule: dict[str, list] = {}
    for i in issues:
        by_rule.setdefault(i.rule, []).append(i)
    loc_of = {a.id: a.location for a in sb.animals
              if a.location and not is_placeholder_location(a.location)}
    for act in actions:
        key = _norm(act.title)
        rule = key if key in by_rule else None
        if rule is None:
            cands = [r for r in by_rule if r in key or key in r]
            rule = max(cands, key=len) if cands else ""
        if rule:
            act.rule = rule
            grp = by_rule[rule]
            if not act.affected:
                act.affected = sorted({i.animal_id for i in grp})
            act.issues = [(i.animal_id, i.field, i.message)
                          for i in grp]
            if rule in _CONTACT_RULES:
                act.needs_contact = True
        ids = act.affected or [aid for aid, _, _ in act.issues]
        locs = Counter(loc_of[i] for i in ids if i in loc_of)
        for loc, _ in locs.most_common():
            if loc not in act.institutions:
                act.institutions.append(loc)

    # Fold orphan 'Contact <inst>' rows into the action that covers
    # that institution — only knowable once real locations are attached.
    orphans = [a for a in actions
               if a.title.startswith("Contact ") and a.institutions]
    for orphan in orphans:
        loc = orphan.institutions[0]
        tgt = next((a for a in actions if a is not orphan
                    and loc in a.institutions), None)
        if tgt:
            tgt.contact_text = (
                tgt.contact_text + " " +
                (orphan.contact_text or orphan.recommendation)).strip()
            tgt.needs_contact = True
            actions.remove(orphan)


# ---------------------------------------------------------------------------
# Email drafting
# ---------------------------------------------------------------------------
def draft_email(action: Action, sb=None, include_gan=False) \
        -> tuple[str, str]:
    """(subject, body) for a records-verification email about `action`."""
    species = ""
    if sb is not None:
        species = (sb.meta.get("Common Name")
                   or sb.meta.get("Scientific Name") or "")
    inst = ", ".join(action.institutions)
    n = len(action.affected)

    def _gan(aid):
        if not include_gan or sb is None:
            return ""
        a = sb.by_id.get(aid)
        g = (a.gan or "").strip() if a else ""
        return f" (GAN {g})" if g else ""
    subj = (f"Studbook record check — "
            f"{action.title.replace('_', ' ')}"
            + (f" ({n} animal{'s' if n != 1 else ''})" if n else ""))

    lines = [f"Dear {inst or 'records'} team,", ""]
    lines.append(
        f"While preparing the {species + ' ' if species else ''}"
        f"studbook data for analysis in PMx, we found records "
        f"associated with {inst or 'your institution'} that need "
        f"verification.")
    lines += ["", f"Issue: {action.title.replace('_', ' ')}"
              + (f" — {action.detail}" if action.detail else "")]
    if action.issues:
        lines += ["", "Records:"]
        lines += [f"  - {aid}{_gan(aid)} {fld}: {msg}"
                  for aid, fld, msg in action.issues[:30]]
        if len(action.issues) > 30:
            lines.append(f"  … and {len(action.issues) - 30} more")
    elif action.affected:
        lines += ["", "Animal ID(s): " + ", ".join(
            f"{aid}{_gan(aid)}" for aid in action.affected)]
    if action.explanation:
        lines += ["", "Why this matters:", "  " + action.explanation]
    ask = action.contact_text or action.recommendation
    if ask:
        lines += ["", "What we are asking:", "  " + ask]
    lines += ["",
              "Could you please check your records for these animals "
              "and confirm the correct values? Any supporting "
              "documentation (record cards, transfer confirmations) "
              "would be appreciated.",
              "", "Many thanks,",
              f"{species + ' ' if species else ''}studbook keeper"]
    return subj, "\n".join(lines)
