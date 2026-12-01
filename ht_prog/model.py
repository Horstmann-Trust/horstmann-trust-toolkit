"""Programme-management domain model — EEP coordinator additions.

Entities follow spec section 11.1: every mutable record has an
immutable internal id, a revision/audit trail and explicit
confirmation state. Nothing here knows about Qt or the web — the same
objects serve the desktop apps, the regression suite and (later) the
browser bridge.

Value vocabulary used throughout:
- missing structured facts use "" / None, never invented
- confirmation_status distinguishes unconfirmed/confirmed/stale/
  disputed rather than overloading booleans
- outcome enums carry UNKNOWN / NOT_APPLICABLE explicitly so "not
  assessed" never collapses into a real answer
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
class Role(str, Enum):
    ADMIN = "administrator"
    COORDINATOR = "coordinator"
    APPROVER = "approver"
    RESPONDENT = "respondent"
    REVIEWER = "reviewer"


class Confirm(str, Enum):
    UNCONFIRMED = "unconfirmed"
    CONFIRMED = "confirmed"
    STALE = "stale"
    DISPUTED = "disputed"


class SuitOutcome(str, Enum):
    UNKNOWN = "unknown"
    SUITABLE = "confirmed suitable"
    UNSUITABLE = "unsuitable"
    CONDITIONAL = "conditional"
    SPECIALIST = "requires specialist review"
    NA = "not applicable"


class DecState(str, Enum):
    DRAFT = "draft"
    IN_REVIEW = "in review"
    CHANGES_REQUESTED = "changes requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"


class CommState(str, Enum):
    NOT_PREPARED = "not prepared"
    PREPARED = "prepared"
    SENT = "sent (recorded by user)"
    FAILED = "delivery failed"


class RespState(str, Enum):
    AWAITING = "awaiting response"
    ACCEPTED = "accepted"
    ACCEPTED_COND = "accepted with conditions"
    DECLINED = "declined"
    CLARIFY = "clarification requested"


class ImplState(str, Enum):
    NOT_STARTED = "not started"
    IN_PROGRESS = "in progress"
    ON_HOLD = "on hold"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class OutcomeState(str, Enum):
    PENDING = "pending"
    RECORDED = "recorded"
    NA = "not applicable"


class AttnQueue(str, Enum):
    DATA = "Data readiness"
    BREEDING = "Population & breeding"
    ADMIN = "Administration & implementation"


class AttnStatus(str, Enum):
    OPEN = "open"
    ACKED = "acknowledged"
    SNOOZED = "snoozed"
    RESOLVED = "resolved"


class RecKind(str, Enum):
    BREED = "breed"
    NO_BREED = "do not breed"
    MAINTAIN = "maintain current arrangement"
    TRANSFER = "transfer"
    RETAIN = "retain"
    OBTAIN_INFO = "obtain information"
    REVIEW = "review"
    CUSTOM = "programme action"


class SubjKind(str, Enum):
    ANIMAL = "animal"
    PAIR = "pair"
    INSTITUTION = "institution"


class MgmtStatus(str, Enum):
    """Coordinator-managed animal states — the 'list' behind
    suggestion eligibility. Each kind has a defined effect on the
    suggestion engines (see ht_prog.status):"""
    PAIRED = "paired"                  # currently paired (partner set)
    PLANNED_PAIR = "planned pair"      # committed pairing (partner set)
    HOLD = "hold"                      # out of play, usually `until`
    DO_NOT_BREED = "do not breed"      # no breeding suggestions
    PENDING_TRANSFER = "pending transfer"  # committed to `institution`
    DO_NOT_MOVE = "do not move"        # no transfer suggestions
    EXCLUDED = "excluded"              # generic all-scope exclusion


@dataclass
class ManagedStatus:
    """One coordinator status on one animal. Multiple kinds may
    coexist per animal (one record each). `history` keeps the set/
    clear audit trail inside the record; store.log mirrors it."""
    id: str = ""
    animal_id: str = ""
    kind: str = MgmtStatus.HOLD.value
    partner: str = ""                  # required for paired/planned_pair
    institution: str = ""              # destination for pending_transfer
    reason: str = ""
    set_by: str = ""
    set_on: str = ""
    until: str = ""                    # ISO date — empty = open-ended
    history: list = field(default_factory=list)


class EventStage(str, Enum):
    NO_OPPORTUNITY = "no breeding opportunity"
    OPPORTUNITY = "opportunity provided"
    INTRODUCED = "introduction attempted"
    ESTABLISHED = "pair established"
    NO_EGGS = "no eggs/young observed"
    EGGS = "eggs/young produced"
    FERTILITY = "fertility assessed"
    HATCHED = "hatched/born"
    REARING = "rearing"
    FLEDGED = "fledged/weaned"
    INDEPENDENT = "independence"
    RECRUITED = "recruited to managed population"


class Obs(str, Enum):
    OBSERVED = "observed"
    UNKNOWN = "unknown"
    NOT_OBSERVED = "not observed"
    NA = "not applicable"


# ---------------------------------------------------------------------------
# Programme, cycle, snapshots
# ---------------------------------------------------------------------------
@dataclass
class Objective:
    id: str = ""
    text: str = ""
    kind: str = "other"                # demographic|genetic|capacity|other
    unit: str = ""
    baseline: float | None = None
    target: float | None = None
    target_date: str = ""
    source: str = ""                   # LTMP section, TAG meeting, etc.


@dataclass
class SpeciesAssumptions:
    """Configurable species biology — nothing here may be silently
    defaulted from a species name; unset values stay visibly unset
    and block dependent calculations."""
    breeding_system: str = ""          # pair | group | mixed | unknown
    maturity_age: float | None = None  # years
    breeding_age_lo: float | None = None
    breeding_age_hi: float | None = None
    season: str = ""
    brood_size: float | None = None
    independence_age: float | None = None
    housing_categories: list = field(default_factory=list)

    def missing(self) -> list:
        out = []
        if not self.breeding_system:
            out.append("breeding system")
        if self.breeding_age_lo is None or self.breeding_age_hi is None:
            out.append("breeding age guidance")
        return out


@dataclass
class Institution:
    id: str = ""
    code: str = ""                     # ZIMS location code
    name: str = ""
    contact_name: str = ""
    contact_email: str = ""
    role: str = "holder"               # holder|coordinator|other


@dataclass
class Programme:
    id: str = ""
    name: str = ""
    taxon: str = ""
    coordinator: str = ""
    ltmp_ref: str = ""
    ltmp_version: str = ""
    approval_policy: str = ""          # who approves, committee refs
    actors: dict = field(default_factory=dict)   # name -> Role value
    institutions: list[Institution] = field(default_factory=list)
    objectives: list[Objective] = field(default_factory=list)
    assumptions: SpeciesAssumptions = field(default_factory=SpeciesAssumptions)
    created: str = ""
    updated: str = ""


@dataclass
class Cycle:
    id: str = ""
    name: str = ""                     # e.g. "2026 recommendations"
    census_date: str = ""              # ISO date — analyses anchor here
    period_start: str = ""
    period_end: str = ""
    review_dates: list = field(default_factory=list)
    approval_arrangement: str = ""
    status: str = "open"               # open | closed | archived
    created: str = ""


@dataclass
class DataSnapshot:
    """Immutable analysis input record — content hash of the working
    dataset at a point in time."""
    id: str = ""
    cycle_id: str = ""
    created: str = ""
    source_hash: str = ""
    record_count: int = 0
    label: str = ""
    engine_build: str = ""
    ui_build: str = ""


@dataclass
class AnalysisRun:
    id: str = ""
    snapshot_id: str = ""
    engine_build: str = ""
    settings: dict = field(default_factory=dict)
    calc_date: str = ""
    result_summary: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Module C — practical suitability
# ---------------------------------------------------------------------------
SUIT_FIELDS = [
    "existing bond", "compatibility", "introduction history",
    "breeding experience", "reproductive restriction",
    "management/health restriction", "available to transfer",
    "receiving capacity", "offspring accommodation",
    "anticipated timing", "transport/permits",
]


@dataclass
class SuitabilityAssessment:
    id: str = ""
    subject_kind: str = SubjKind.ANIMAL.value
    subject_ids: list = field(default_factory=list)  # animal ids / inst code
    field: str = ""
    outcome: str = SuitOutcome.UNKNOWN.value
    value_text: str = ""
    obs_period: str = ""
    source: str = ""                   # where the report came from
    reporter: str = ""
    confirmation: str = Confirm.UNCONFIRMED.value
    reviewer: str = ""
    review_date: str = ""
    hard_block: bool = False           # explicit prohibition
    exception_reason: str = ""         # policy-authorised exception
    exception_by: str = ""
    sensitive: bool = False            # restrict to roles in broad views
    created_by: str = ""
    created: str = ""
    updated: str = ""


# ---------------------------------------------------------------------------
# Module D — recommendations, revisions, actions, responses
# ---------------------------------------------------------------------------
@dataclass
class RecRevision:
    rev: int = 0
    decision_state: str = DecState.DRAFT.value
    decided_by: str = ""
    decided_at: str = ""
    note: str = ""
    snapshot_id: str = ""
    summary: str = ""                  # material fields at this revision


@dataclass
class InstitutionResponse:
    institution: str = ""
    state: str = RespState.AWAITING.value
    date: str = ""
    note: str = ""
    conditions: str = ""


@dataclass
class ActionItem:
    id: str = ""
    rec_id: str = ""
    text: str = ""
    owner: str = ""
    deadline: str = ""
    depends_on: list = field(default_factory=list)   # action ids
    status: str = ImplState.NOT_STARTED.value
    progress_note: str = ""
    completion_evidence: str = ""
    delay_reason: str = ""
    done_at: str = ""


@dataclass
class Recommendation:
    id: str = ""
    cycle_id: str = ""
    kind: str = RecKind.BREED.value
    custom_label: str = ""
    animal_ids: list = field(default_factory=list)
    institutions: list = field(default_factory=list)
    rationale: str = ""
    snapshot_id: str = ""              # evidence snapshot
    run_id: str = ""                   # analysis run
    revision: int = 0
    decision_state: str = DecState.DRAFT.value
    comm_state: str = CommState.NOT_PREPARED.value
    impl_state: str = ImplState.NOT_STARTED.value
    outcome_state: str = OutcomeState.PENDING.value
    responses: list[InstitutionResponse] = field(default_factory=list)
    actions: list[ActionItem] = field(default_factory=list)
    alternatives: list = field(default_factory=list) # pair "M×F" strings
    effective_from: str = ""
    effective_to: str = ""
    owner: str = ""
    history: list[RecRevision] = field(default_factory=list)
    requires_transfer: str = ""        # action id of prerequisite
    created_by: str = ""
    created: str = ""
    updated: str = ""


# ---------------------------------------------------------------------------
# Module A — attention items
# ---------------------------------------------------------------------------
@dataclass
class AttentionItem:
    id: str = ""
    key: str = ""                      # rule+subjects: dedupe identity
    queue: str = AttnQueue.DATA.value
    severity: str = "medium"           # critical|high|medium|low
    title: str = ""
    detail: str = ""
    rule: str = ""
    animal_ids: list = field(default_factory=list)
    institution: str = ""
    owner: str = ""
    due: str = ""
    status: str = AttnStatus.OPEN.value
    snooze_until: str = ""
    created: str = ""
    updated: str = ""
    resolved_reason: str = ""
    evidence_rev: int = 0              # data revision when generated
    history: list = field(default_factory=list)      # [str] audit lines


# ---------------------------------------------------------------------------
# Module F — accommodation & scenarios
# ---------------------------------------------------------------------------
@dataclass
class AccommodationUnit:
    id: str = ""
    institution: str = ""
    label: str = ""
    category: str = ""                 # housing category
    capacity: int | None = None        # None = unknown capacity
    sex: str = ""                      # M | F | mixed | ""
    age_min: float | None = None
    age_max: float | None = None
    group_ok: bool = False             # can hold a pair/group, not just
                                       # a lone animal
    quarantine: bool = False
    usable_from: str = ""
    usable_to: str = ""
    notes: str = ""


@dataclass
class Reservation:
    id: str = ""
    unit_id: str = ""
    animal_ids: list = field(default_factory=list)
    date_from: str = ""
    date_to: str = ""
    purpose: str = ""                  # holding | pairing | quarantine |
                                     # offspring
    state: str = "planned"             # planned | confirmed | cancelled


@dataclass
class ScenarioSpec:
    id: str = ""
    cycle_id: str = ""
    name: str = ""
    horizon_years: int = 5
    births_per_year: float = 0.0       # expected output assumption
    survival: float = 1.0              # 0..1 applied to new offspring
    output_level: str = "baseline"     # baseline | lower | higher
    moves: list = field(default_factory=list)  # {animal,to,when}
    assumptions: dict = field(default_factory=dict)
    notes: str = ""


@dataclass
class ScenarioRun:
    id: str = ""
    spec_id: str = ""
    run_at: str = ""
    engine_build: str = ""
    result: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Module G — breeding outcomes
# ---------------------------------------------------------------------------
@dataclass
class BreedingEvent:
    id: str = ""
    stage: str = EventStage.OPPORTUNITY.value
    obs: str = Obs.OBSERVED.value
    date: str = ""
    date_est: bool = False
    count: int | None = None           # eggs/young count where relevant
    method: str = ""                   # assessment method
    observer: str = ""
    rearing: str = ""                  # parent|hand|foster|mixed
    notes: str = ""
    animal_links: list = field(default_factory=list)


@dataclass
class BreedingAttempt:
    id: str = ""
    cycle_id: str = ""
    sire_id: str = ""
    dam_id: str = ""
    institution: str = ""
    season: str = ""
    period_from: str = ""
    period_to: str = ""
    events: list[BreedingEvent] = field(default_factory=list)
    notes: str = ""
    created: str = ""
    updated: str = ""


# ---------------------------------------------------------------------------
# Module E — institution updates & reconciliation
# ---------------------------------------------------------------------------
@dataclass
class UpdateRequest:
    id: str = ""
    cycle_id: str = ""
    institution: str = ""
    issued_at: str = ""
    issued_by: str = ""
    period: str = ""
    base_rev: int = 0                  # data revision the form was built on
    package_path: str = ""
    question_count: int = 0            # non-holdings questions asked
    sent_at: str = ""                  # when coordinator actually sent it
    state: str = "issued"              # issued | submitted | closed


@dataclass
class UpdateSubmission:
    id: str = ""
    request_id: str = ""
    received_at: str = ""
    checksum_ok: bool = False
    base_rev: int = 0
    source: str = ""                   # file path
    state: str = "pending"             # pending | applied | rejected
    rows: list = field(default_factory=list)
    answers: list = field(default_factory=list)   # question responses


@dataclass
class ReconDecision:
    id: str = ""
    submission_id: str = ""
    field_key: str = ""                # e.g. "animal:1234:Location"
    old: str = ""
    proposed: str = ""
    decision: str = "pending"          # accept|reject|clarify|pending
    reviewer: str = ""
    date: str = ""
    note: str = ""


# ---------------------------------------------------------------------------
# Module H — published review packs; audit
# ---------------------------------------------------------------------------
@dataclass
class ReportPack:
    id: str = ""
    cycle_id: str = ""
    created: str = ""
    audience: str = "internal"         # internal | reduced
    path: str = ""
    manifest_hash: str = ""
    revision: int = 0
    supersedes: str = ""               # pack id
    note: str = ""


@dataclass
class AuditEvent:
    id: str = ""
    ts: str = ""
    actor: str = ""
    action: str = ""
    entity: str = ""
    ref: str = ""
    detail: str = ""
