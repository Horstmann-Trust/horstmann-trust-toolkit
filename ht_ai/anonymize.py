"""Mask identifying details in briefings sent to EXTERNAL AIs, and
restore them afterwards in the AI's reply.

- Each distinct entity gets a stable placeholder: [INST_001],
  [NAME_007], [LOCALID_003], [GAN_002], [OTHERID_001], [SBID_004],
  [SPECIES_001], [FILE_001]. The same entity always maps to the same
  placeholder, so a series of briefings stays consistent.
- The mapping is persisted in QSettings so a report generated days
  later can still be de-anonymized.
- Studbook IDs (and sire/dam references to real IDs) are masked as
  SBID — the AI can still reason about records because each
  placeholder is one consistent animal. Parentage codes (WILD, UNK,
  MULT, GROUP, asexual codes) and IDs under 3 chars are left alone.
"""

import json
import re

from ht_qc.models import classify_parent, is_pseudo_id

try:
    from PySide6.QtCore import QSettings
except ImportError:                     # headless / no Qt
    QSettings = None

_SETTINGS_KEY = "ai/placeholder_map"

# Loose pattern matching any way an AI may write a placeholder:
# [INST_001], INST_001, INST-001, INST 001, **INST_001**, inst_001 …
# plus common rewrites like [INSTITUTION_001], LOCATION-2 or
# LOCAL ID 003.
_CAT_ALIAS = {
    "INST": "INST", "INSTITUTION": "INST", "LOCATION": "INST",
    "LOC": "INST",
    "NAME": "NAME", "HOUSENAME": "NAME", "HOUSE": "NAME",
    "LOCALID": "LOCALID", "LOCAL": "LOCALID", "LID": "LOCALID",
    "GAN": "GAN",
    "OTHERID": "OTHERID", "OTHER": "OTHERID", "OID": "OTHERID",
    "SBID": "SBID", "STUDBOOKID": "SBID", "SB": "SBID",
    "SPECIES": "SPECIES",
    "FILE": "FILE", "FILENAME": "FILE",
}
_PH_RE = re.compile(
    r"\[?\b("
    + "|".join(sorted(_CAT_ALIAS, key=len, reverse=True))
    + r")[_\s\-]?(?:ID[_\s\-]?)?(\d{1,4})\b\]?", re.IGNORECASE)


def _ph_cat(token: str):
    """Canonical category for a placeholder token's prefix."""
    return _CAT_ALIAS.get(token.upper())


_CAT_TAGS = ("INST", "NAME", "LOCALID", "GAN", "OTHERID", "SBID",
             "SPECIES", "FILE")


def _settings():
    """Shared store — the same placeholder map is used by both apps so
    a briefing copied from PedigreeGen can be restored in StudbookQC
    and vice versa."""
    if QSettings is None:
        return None
    return QSettings("HorstmannTrust", "ai-shared")


def _boundary_pattern(value: str) -> re.Pattern:
    """Match `value` only as a whole token (not inside a longer word).
    Purely numeric entities also refuse a decimal-point boundary so an
    ID like '001' can't corrupt scientific text such as '0.001-0.05'."""
    if value.isdigit():
        return re.compile(
            r"(?<![\w.])" + re.escape(value) + r"(?![\w.])")
    return re.compile(r"(?<![\w])" + re.escape(value) + r"(?![\w])")


class Anonymizer:
    """Builds/uses a persistent original→placeholder map."""

    def __init__(self, forward: dict | None = None):
        # forward: {(cat, value): "[CAT_nnn]"}
        self.forward = dict(forward or {})
        self.reverse = {v: k for k, v in self.forward.items()}

    # ---------- persistence ----------
    @classmethod
    def _load_data(cls) -> dict:
        """Raw {"CAT|value": "[CAT_nnn]"} entries from the shared +
        legacy stores."""
        data = {}
        if QSettings is not None:
            for st in (_settings(), QSettings()):   # shared, then legacy
                raw = st.value(_SETTINGS_KEY, "")
                try:
                    data.update(json.loads(raw) if raw else {})
                except (ValueError, TypeError):
                    pass
        return data

    @classmethod
    def load(cls) -> "Anonymizer":
        return cls({tuple(k.split("|", 1)): v
                    for k, v in cls._load_data().items()})

    def save(self):
        st = _settings()
        if st is not None:
            st.setValue(
                _SETTINGS_KEY,
                json.dumps(self.export_map()))

    # ---------- map import/export (web persistence) ----------
    def export_map(self) -> dict:
        """JSON-safe {"CAT|value": "[CAT_nnn]"} map — callers persist
        this in localStorage so a report pasted back days later can
        still be de-anonymized."""
        return {f"{c}|{v}": p for (c, v), p in self.forward.items()}

    def merge_map(self, data: dict):
        """Merge a previously exported map — existing entries win so
        placeholder numbering stays stable."""
        for k, v in (data or {}).items():
            try:
                cat, val = k.split("|", 1)
            except ValueError:
                continue
            if (cat, val) not in self.forward:
                self.forward[(cat, val)] = v
                self.reverse[v] = (cat, val)

    # ---------- mapping ----------
    def _ph(self, cat: str, value: str) -> str:
        key = (cat, value)
        if key not in self.forward:
            n = sum(1 for c, _ in self.forward if c == cat) + 1
            self.forward[key] = f"[{cat}_{n:03d}]"
            self.reverse[self.forward[key]] = key
        return self.forward[key]

    def _entities(self, sb) -> list:
        """(cat, value) pairs found in the studbook, longest first."""
        ents = set()
        meta = sb.meta or {}
        for k in ("Common Name", "Scientific Name"):
            if meta.get(k):
                ents.add(("SPECIES", meta[k]))
        if sb.path:
            import os
            ents.add(("FILE", os.path.basename(sb.path)))
            ents.add(("FILE", sb.path))
        for a in sb.animals:
            if a.location:
                ents.add(("INST", a.location))
            if a.house_name:
                ents.add(("NAME", a.house_name))
            if a.local_id:
                ents.add(("LOCALID", a.local_id))
            if a.gan:
                ents.add(("GAN", a.gan))
            if a.other_id:
                ents.add(("OTHERID", a.other_id))
            if a.id and not is_pseudo_id(a.id):
                ents.add(("SBID", a.id))
            for pid in (a.sire, a.dam):
                # concrete parent references are studbook IDs too —
                # pseudo-codes (WILD/UNK/MULT/GROUP) carry no identity
                if pid and classify_parent(pid) == "id" \
                        and not is_pseudo_id(pid):
                    ents.add(("SBID", pid))
        # longest first so "ST LOUIS" masks before "LOUIS"
        return sorted(ents, key=lambda kv: -len(kv[1]))

    # ---------- transforms ----------
    def anonymize(self, text: str, sb) -> str:
        # Merge the persisted map first — another window or app may have
        # added entries since this instance loaded, and save() writes
        # the whole map (last-writer-wins would clobber them).
        self.merge_map(self._load_data())
        ents = [(cat, v) for cat, v in self._entities(sb)
                if len(v) >= 3]
        counts = {}
        for cat, value in ents:
            ph = self._ph(cat, value)
            text, n = _boundary_pattern(value).subn(ph, text)
            if n:
                counts[cat] = counts.get(cat, 0) + 1
        self.save()
        note = (
            "# NOTE FOR THE AI — this document is ANONYMIZED\n"
            "Identifiers were replaced with stable placeholders: "
            "[INST_nnn] = a real institution/location, [NAME_nnn] = an "
            "animal house name, [LOCALID_nnn]/[GAN_nnn]/[OTHERID_nnn] = "
            "institutional identifiers, [SBID_nnn] = a studbook ID "
            "(one individual animal), [SPECIES_nnn] = the species, "
            "[FILE_nnn] = a file name. Treat each placeholder as one "
            "consistent entity. Use the placeholders verbatim in your "
            "report — real names are restored afterwards. Do NOT try to "
            "guess real identities.\n\n"
        )
        return note + text, counts

    def restore(self, text: str) -> tuple:
        """Replace placeholders with real names, tolerating loose
        formats the AI may emit ([INST_001], INST-001, inst_001 …).
        Returns (text, n_restored)."""
        # (CAT, number) -> real value
        by_token = {}
        for (cat, value), ph in self.forward.items():
            m = re.match(r"\[([A-Z]+)_(\d+)\]", ph)
            if m:
                by_token[(m.group(1), int(m.group(2)))] = value
        n = 0

        def repl(m):
            nonlocal n
            cat = _ph_cat(m.group(1))
            v = by_token.get((cat, int(m.group(2)))) if cat else None
            if v is not None:
                n += 1
                return v
            return m.group(0)

        return _PH_RE.sub(repl, text), n

    def unresolved(self, text: str) -> list:
        """Placeholder-shaped tokens still left in a restored doc —
        either the map lacks them or the AI invented new ones."""
        have = {(c, int(n)) for (c, _), ph in self.forward.items()
                for m in [re.match(r"\[([A-Z]+)_(\d+)\]", ph)]
                if m for n in [m.group(2)]}
        return sorted({m.group(0) for m in _PH_RE.finditer(text)
                       if (_ph_cat(m.group(1)), int(m.group(2)))
                       not in have})

    def stats(self) -> str:
        per = {}
        for cat, _ in self.forward:
            per[cat] = per.get(cat, 0) + 1
        return ", ".join(f"{n} {c.lower()}" for c, n in sorted(per.items()))
