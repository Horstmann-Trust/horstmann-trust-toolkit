"""ProgrammeStore — the persisted programme container.

One store = one programme (EEP) in this deployment. Serialises to a
versioned JSON document that lives inside the .sqcproj as
``programme.json``. Loading an older/newer format never silently
drops content: older schemas migrate additively, future schemas open
read-only with an explicit limitation message.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import os
import shutil
from dataclasses import dataclass, field

from . import model as M
from .ser import to_jsonable, from_jsonable

SCHEMA = 1
STORE_MEMBER = "programme.json"


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


@dataclass
class ProgrammeStore:
    format: int = SCHEMA
    programme: M.Programme = field(default_factory=M.Programme)
    cycles: list = field(default_factory=list)            # [Cycle]
    snapshots: list = field(default_factory=list)         # [DataSnapshot]
    runs: list = field(default_factory=list)              # [AnalysisRun]
    assessments: list = field(default_factory=list)       # [Suitability]
    recommendations: list = field(default_factory=list)   # [Recommendation]
    attention: list = field(default_factory=list)         # [AttentionItem]
    units: list = field(default_factory=list)             # [AccommodationUnit]
    reservations: list = field(default_factory=list)      # [Reservation]
    scenarios: list = field(default_factory=list)         # [ScenarioSpec]
    scenario_runs: list = field(default_factory=list)     # [ScenarioRun]
    attempts: list = field(default_factory=list)          # [BreedingAttempt]
    update_requests: list = field(default_factory=list)   # [UpdateRequest]
    submissions: list = field(default_factory=list)       # [UpdateSubmission]
    recon: list = field(default_factory=list)             # [ReconDecision]
    packs: list = field(default_factory=list)             # [ReportPack]
    statuses: list = field(default_factory=list)          # [ManagedStatus]
    audit: list = field(default_factory=list)             # [AuditEvent]
    settings: dict = field(default_factory=dict)          # analysis prefs
    seq: int = 0                                          # id counter
    data_rev: int = 0          # bumps on every studbook-affecting change
    unsupported: str = ""      # set when a future schema was opened

    # ------------------------------------------------------------------
    def new_id(self, prefix: str) -> str:
        self.seq += 1
        return f"{prefix}-{self.seq:05d}"

    def log(self, actor: str, action: str, entity: str, ref: str,
            detail: str = "") -> None:
        self.audit.append(M.AuditEvent(
            id=self.new_id("aud"), ts=now_iso(), actor=actor or "local",
            action=action, entity=entity, ref=ref, detail=detail))

    # ---- lookups -------------------------------------------------------
    def cycle(self, cid: str):
        return next((c for c in self.cycles if c.id == cid), None)

    def rec(self, rid: str):
        return next((r for r in self.recommendations if r.id == rid),
                    None)

    def attention_item(self, key: str):
        return next((a for a in self.attention if a.key == key), None)

    def unit(self, uid: str):
        return next((u for u in self.units if u.id == uid), None)

    def attempt(self, aid: str):
        return next((a for a in self.attempts if a.id == aid), None)

    def request(self, rid: str):
        return next((r for r in self.update_requests if r.id == rid),
                    None)

    def submission(self, sid: str):
        return next((s for s in self.submissions if s.id == sid), None)

    def snapshot(self, sid: str):
        return next((s for s in self.snapshots if s.id == sid), None)

    def status(self, sid: str):
        return next((s for s in self.statuses if s.id == sid), None)

    def statuses_for(self, animal_id: str) -> list:
        return [s for s in self.statuses
                if s.animal_id == str(animal_id)]

    def sync_institutions(self, sb) -> list:
        """Ensure every institution holding a living animal in the
        studbook has an Institution record — the participating list is
        never narrower than the import itself. Existing entries keep
        their contact details; matching is by code, case-insensitive.
        Placeholder locations (UNKNOWN, UNDETERMINED…) and codes that
        only appear on dead records are skipped. Returns the codes
        that were added."""
        from ht_qc.models import is_placeholder_location
        known = {i.code.strip().upper()
                 for i in self.programme.institutions}
        added = []
        for loc in sorted({(a.location or "").strip()
                           for a in sb.animals if not a.dead}):
            if not loc or is_placeholder_location(loc) \
                    or loc.upper() in known:
                continue
            known.add(loc.upper())
            self.programme.institutions.append(
                M.Institution(id=self.new_id("inst"), code=loc))
            added.append(loc)
        if added:
            self.log("local", "institutions:sync", "Programme",
                     self.programme.id,
                     f"{len(added)} location(s) imported from "
                     "studbook holdings")
        return added

    def actor_role(self, name: str) -> str:
        """The configured role; absent actors are read-only reviewers
        of local data — they can look, they cannot approve."""
        return self.programme.actors.get(name, "")

    def can_approve(self, name: str) -> bool:
        return self.actor_role(name) in (M.Role.APPROVER.value,
                                         M.Role.COORDINATOR.value,
                                         M.Role.ADMIN.value)

    # ---- snapshot ------------------------------------------------------
    @staticmethod
    def studbook_hash(sb) -> str:
        from ht_qc import project as proj
        payload = json.dumps(proj.dump_state(sb), sort_keys=True,
                             default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def make_snapshot(self, sb, cycle_id: str, label: str = "",
                      engine_build: str = "", ui_build: str = ""
                      ) -> M.DataSnapshot:
        snap = M.DataSnapshot(
            id=self.new_id("snap"), cycle_id=cycle_id,
            created=now_iso(),
            source_hash=self.studbook_hash(sb),
            record_count=len(sb.animals), label=label,
            engine_build=engine_build, ui_build=ui_build)
        self.snapshots.append(snap)
        self.log("local", "snapshot", "DataSnapshot", snap.id,
                 f"{snap.record_count} records")
        return snap

    # ---- serialisation ---------------------------------------------------
    def to_dict(self) -> dict:
        d = to_jsonable(self)
        d["marker"] = "ht_prog"
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ProgrammeStore":
        fmt = int(d.get("format", 0) or 0)
        st = cls(format=fmt)
        if fmt > SCHEMA:
            st.unsupported = (
                f"programme data was written by schema v{fmt}; this "
                f"version reads v≤{SCHEMA}. Fields it does not know are "
                f"preserved in the file but not shown here.")
        for key, cls_t, coll in _COLL_FIELDS:
            if key in d:
                st.__dict__[key] = [from_jsonable(cls_t, x)
                                    for x in d.get(key) or []]
        if "programme" in d:
            st.programme = from_jsonable(M.Programme, d["programme"])
        st.settings = dict(d.get("settings") or {})
        st.seq = int(d.get("seq", 0) or 0)
        st.data_rev = int(d.get("data_rev", 0) or 0)
        return st

    def dumps(self) -> str:
        return json.dumps(self.to_dict(), indent=1, sort_keys=False)

    @classmethod
    def loads(cls, text: str) -> "ProgrammeStore":
        d = json.loads(text)
        if not isinstance(d, dict) or d.get("marker") != "ht_prog":
            raise ValueError("not a ht_prog document")
        return cls.from_dict(d)


_COLL_FIELDS = [
    ("cycles", M.Cycle, True),
    ("snapshots", M.DataSnapshot, True),
    ("runs", M.AnalysisRun, True),
    ("assessments", M.SuitabilityAssessment, True),
    ("recommendations", M.Recommendation, True),
    ("attention", M.AttentionItem, True),
    ("units", M.AccommodationUnit, True),
    ("reservations", M.Reservation, True),
    ("scenarios", M.ScenarioSpec, True),
    ("scenario_runs", M.ScenarioRun, True),
    ("attempts", M.BreedingAttempt, True),
    ("update_requests", M.UpdateRequest, True),
    ("submissions", M.UpdateSubmission, True),
    ("recon", M.ReconDecision, True),
    ("packs", M.ReportPack, True),
    ("statuses", M.ManagedStatus, True),
    ("audit", M.AuditEvent, True),
]


def load_or_new(path: str) -> ProgrammeStore:
    """Load a standalone programme.json, or an empty store."""
    if path and os.path.isfile(path):
        try:
            return ProgrammeStore.loads(
                open(path, encoding="utf-8").read())
        except (OSError, ValueError):
            pass
    return ProgrammeStore()


def save_atomic(store: ProgrammeStore, path: str) -> None:
    """Write with backup: the previous file becomes .bak first so a
    schema bump never strands the only copy."""
    if os.path.isfile(path):
        shutil.copy2(path, path + ".bak")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(store.dumps())
    os.replace(tmp, path)
