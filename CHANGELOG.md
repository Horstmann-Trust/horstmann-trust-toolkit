# Changelog

## 1.7.4 — Studbook IDs anonymized + smoother upgrades

*Studbook IDs are now masked in AI briefings.* Animal IDs and
sire/dam references to real records get stable [SBID_nnn]
placeholders — the AI keeps a consistent per-animal token and the
pedigree structure stays intact, but real numbers never leave your
machine. Parentage codes (WILD, UNK, MULT, GROUP) and IDs under 3
characters stay readable.

*Installer: launch-at-end no longer fails.* Upgrading while a copy
of the toolkit was running could leave the new exe locked, and the
final "Launch Horstmann Trust Toolkit" step then failed with
"Access is denied" — the install itself was fine. Setup now closes
running copies before overwriting, reopens them afterwards, and
launches through the shell.


## 1.7.3 — AI report restore fix

*Fix: imported AI reports kept their anonymized placeholders.*
A briefing copied from a report window (or from the other app)
after the AI tab had loaded wrote new entries to the shared
placeholder map — but the tab still held its start-up snapshot,
so "Import AI report" restored nothing ("found placeholders but
none are in the saved map"). Import now always restores against
the persisted map, and anonymize() merges the shared map before
masking, so two open windows can no longer clobber each other's
entries.


## 1.7.2 — Pairing-recorded confirmation

*Confirmation popup when recording a pairing.* "Record pairing"
in the pair report (and "Mark as planned pairs" in the web
optimiser) previously only wrote a status-line note — easy to
miss. Both apps now show a clear popup naming the two animals,
what it means (both withheld from suggestions until cleared)
and where to undo it (Programme → Managed list).


## 1.7.1 — Tour panel text fix

*Fix: tour step text clipped on desktop.* The tour step panel was
moved into place but never resized, so multi-line step text was
cut off after the first line — the panel now sizes to its content
before positioning.


## 1.7.0 — Guided tours on the real screens

*Guided tours.* Every walkthrough now offers "▶ Guided tour" —
an on-screen walkthrough that dims the app, spotlights the actual
control each step is about, and narrates step by step with
Back/Next/End (Esc to quit). The spotlight hole stays clickable,
so you can do the step while it's pointed out. Desktop: a
"tour:" link atop each F1 walkthrough opens the overlay tour
(`ht_gen/tour.py` — mask-punched hole + floating step panel,
steps jump the real tabs via `_goto`). Web: the "▶ Guided tour"
button beside each guide in the Guides pane runs the same tour —
a box-shadow spotlight over the element the step targets, with
pane-level fallback for steps that narrate rather than click.
Element targeting comes from shared `spot` keys in
`ht_qc/guides.py` resolved per-platform (SPOT / SPOT_WEB maps);
unresolvable spots keep the whole pane visible.


## 1.6.1 — Walkthroughs + planned-pairs fix

*Walkthroughs for every workflow.* Sixteen task-first guides
(shared from `ht_qc/guides.py`) cover the full workflow set:
opening/merging exports, reading the mate matrix, the all-mates
and pair reports, recording pairings, the breeding-pairs list,
the mate survey and no-mate watchlist, transfer emails, report
exports, AI briefings with name restore, the managed list, the
annual programme cycle, the plan optimiser, project files,
population tabs, and fixing data problems. Desktop: the Help &
support centre (F1) gains a "Walkthroughs" section whose steps
carry "Go →" links that jump straight to the screen they talk
about — the dialog is now non-modal so it stays open beside the
app while you work. Web: a new "Guides" nav pane renders the
same content with Go buttons that switch panes (and Programme
sub-panes). Only targets the current host can actually reach
get a link — e.g. the desktop skips the web-only Project pane.

*Fix: "Mark as planned pairs" crashed on desktop.* The breeding-
plan optimiser's batch button called a `status.set()` that
doesn't exist — corrected to `set_status` with the right
arguments; it now writes both partners' planned-pair records.

*Web parity: "Mark as planned pairs".* The web optimiser output
gains the same batch button, recording every proposed pair on
the managed list in one click.


## 1.6.0 — Breeding pairs, mate survey, pairings workflow

*Breeding pairs report.* A new "Breeding pairs" report (mate-matrix
tab, desktop and web) lists every recorded sire × dam combination
with offspring — pair kinship and band, offspring count, latest
offspring, each parent's location and living status, and whether
the pair is still housed together — split into current and
historical pairs. The coordinator's stored pairings (paired /
planned pair from the managed list) head the report, with
pairing conflicts flagged.

*All-animals mate survey.* "All-animals survey" assesses every
living sexed animal's mate field in one report — verdict counts,
best usable mate and location per animal — and leads with the
"no usable mate" watchlist: the animals whose every candidate is
avoid-tier, withheld or unavailable, so the programme knows who
it can currently do nothing with.

*Store and action pairings.* The pair report gains "Record
pairing" (writes a 'planned pair' managed status — both animals
withheld from further suggestions) and "Transfer email draft"
(a ready-to-send email naming the mover, route, kinship and
assessment, built from the same computed facts as the report).

*Matrix exports + accessibility.* The mate matrix exports as PNG
(the coloured grid, web and desktop) and CSV (all kinship
values), and gains a colourblind-safe Okabe-Ito palette toggle —
green → sky blue → orange → vermillion — on both apps.

*Formatted report copy.* "Copy formatted" puts the report's HTML
on the clipboard so headings and tables paste intact into
Word/email, and every report now carries a print stylesheet
(collapsed tables, no orphaned headings) for cleaner printed
output.


## 1.5.5 — Formatted AI report restore

*Restored reports keep their formatting.* After 'Restore names'
the reply now renders with real headings, bold, lists and tables
instead of raw markdown — a new Qt-free renderer covers the web
bundle, and the desktop dialog uses Qt's own markdown view. A
"Copy formatted" button puts a rich HTML copy on the clipboard so
the report pastes into Word/email with its formatting intact.


## 1.5.4 — Real-names briefing + tolerant restore

*Skip anonymization if you want it.* Both report windows (desktop
and web) gain a "AI briefing (real names)" option beside the
anonymized one — the briefing goes to the AI with real institution
and animal names, so the reply comes back already named and no
restore step is needed at all. The anonymized briefing stays the
default for data protection.

*More forgiving restore.* The de-anonymizer now recognises the
rewrites external AIs commonly make to placeholders —
[INSTITUTION_001], LOCATION-2, LOCAL ID 003, house_1 — mapping
them back to the right entities instead of leaving them
unresolved.


## 1.5.3 — Restore AI names inside the reports

*De-anonymize without leaving the report.* Both report windows now
carry a "Restore AI report…" button (desktop) and the web report
panel gains an "AI reply — restore names" box that appears after
copying a briefing: paste the AI's reply, click Restore names, and
every [INST_001]/[NAME_001] placeholder is swapped back to the real
institution and animal names — the restored text is copied to the
clipboard automatically and can be downloaded as .md. Previously
the only restore path was the separate AI report tab, which then
tried to extract a QC action table from a narrative report.


## 1.5.2 — Report exports: real PDF + AI briefing

*One-click PDF on the web.* The pair report and the mate-prospects
report now download a genuine .pdf file — a Qt-free writer inside
the engine produces it, so it works in the browser where no
printer driver exists. Desktop already saved PDF through Qt.

*AI briefing for both reports.* A new "AI briefing" button
(desktop: in each report window; web: beside the download buttons)
builds a self-contained markdown pack — instructions for the AI
plus every computed fact behind the report (subject details,
verdicts, kinship bands, population impact, the full candidate
table for mate reports, alternative mates for pair reports).
Identifiers are anonymized through the same pipeline as the AI
report tab, so 'Import AI report' restores real names from the
AI's reply. Desktop also offers the briefing as an .md save
format.


## 1.5.1 — Mate matrix paint fix + report upgrades

*Solid-blue mate matrix fixed.* When draft pairing suggestions
existed, the matrix opened as a solid navy block — the suggestion
dot brush was left set and the axes frame filled the whole grid
with it until the first click. The grid now renders correctly on
first show.

*Mate report: one-line field map + better summary.* The mate
prospects report now opens its candidate list with a graphical
single-row mate matrix — one cell per candidate, best first,
coloured by the same kinship scale as the full matrix (grey for
withheld/unavailable), with a symbol-map equivalent in the text
memo. The closing summary spells out the kinship bands behind the
counts, names the top three usable matches, and only ever offers
mates inside the acceptable bound — a co-located alternative is no
longer suggested when its kinship sits in the avoid tier, and a
field with no usable mate says so plainly.


## 1.5.0 — Mate prospects report

**Who could this bird breed with — and why (or why not).** A
single-animal counterpart to the pairing assessment: pick any one
bird, male or female, and the report assesses every recorded-living
bird of the opposite sex as a mate.

Mate matrix → **"All mates report…"** lists the whole field grouped
by verdict — Recommended, Acceptable, Avoid (inbred offspring),
Withheld (coordinator-managed) and Not currently available — with
each row carrying the pair kinship, expected offspring MK, prior
offspring together, the reasons FOR the match (unrelated, under-
represented ancestry, proven pair, proven breeder, same institution)
and the reasons AGAINST it (relatedness level, inbred candidate,
transfer needed, eligibility problems). Sterile, contracepted,
unselected and lost-to-follow-up records stay visible under "Not
currently available" with the reason stated — nothing is hidden.
The report closes with a summary naming the best genetic match, the
transfer it would need, and the best option requiring no transfer
at all. HTML dialog plus Save → HTML / Word / PDF / plain-text
memo, same as the pair report. Web parity: a "Mate report — animal"
row on the mate-matrix pane rendering in the report panel with the
same downloads. New engine functions `planning.mate_prospects`,
`mate_report` and `mate_report_text`; bridge `mate_report(id)` and
`prospect_ids` on `mate_matrix`. Invalid pedigrees still render the
report with every verdict reading "inspection only".


## 1.4.0 — Coordinator cycle tools

**The three things PMx doesn't do.** Three workflow features aimed
squarely at the recurring chores a coordinator does by hand.

*Reply ingestion.* Recommendations → **"Parse reply…"** — paste an
institution's email answer and the app proposes which approved
recommendation it's about and what the response was. Matching is
deterministic and shown with its evidence: institution name, rec
id, animal ids (ids that could pass for ordinary words don't
count), then accept / conditional / decline / clarification
phrasing. Conditional replies carry their conditions through into
the record. Ambiguous prose produces a proposal with an empty
state — the coordinator picks; nothing records until the tick and
the button. Only responses actually AWAITING can match: a pasted
reply can never re-open a recorded response or answer a question
nobody asked. After recording, an optional acknowledgement draft
("your reply is noted…") is offered per institution. Web parity:
a Parse reply box on the tracker pane with the same tick-state-
confirm flow.

*Follow-through.* `ht_prog/followthrough.py` finds approved
recommendations that went quiet — approved long ago, never
implemented, separated into "still waiting for a reply" (already
chased by the no-reply rule) and "replied, then silence" (the
true stall). They appear as ADMIN attention items, in the Today
plain-English conclusions, and in the chase list — an institution
that accepted and went quiet is now asked "has it happened?",
not just "please reply". **"Implementation…"** on the tracker
records where a plan actually got to (`set_impl` — the field
existed but nothing ever wrote it); "on hold" and "cancelled"
are recorded answers that clear the stall, an unexplained "not
started" is what gets flagged.

*Objective tracking.* `ht_prog/objectives.py` evaluates the
programme's own objectives against current data every refresh:
gene diversity, mean inbreeding, living population and holding
collections are measured from the loaded studbook/genetics;
direction is taken from the wording ("below 250" is a ceiling,
"at least 10" a floor), percent-styled targets are normalised to
the metric's scale, and anything unmeasurable says so instead of
guessing. Statuses (met / short / overdue / not measurable)
appear in the Today conclusions, the Setup → Objectives dialog,
the web objectives table, and every generated review pack.

**Cover emails and matrix suggestion markers.** Two more
grunt-work cuts. **Collections → "Cover email…"** drafts the
message that goes with a collection's instruction sheet —
subject and body pre-summarised from the approved sheet itself
("3 approved breeding instruction(s), 1 animal to send, 2 items
awaiting your reply"), To: filled from the institution contact,
editable in place and copied to the clipboard; the draft is
noted in the audit log. Same button on the web Collections pane.
**Suggestion dots on the breeding matrix**: pairs the draft
engine would suggest now carry a small navy dot on both the
main Breeding Matrix and the per-collection matrix — the
tooltip still says plainly "suggested by the draft engine
(review, not decided)", so a suggestion can never be mistaken
for an approved pairing.

**Fixed: imported AI reports now extract their action plan.**
`ht_ai/actions.py` only understood the canonical `### check —
count` layout plus a numbered-list fallback, so a report written
the way chat AIs actually write came back with an empty action
table. The parser now also reads **standalone bold sub-headings**
("**Duplicate GANs — 4 animals affected**"), **bulleted**
recommendation lists (not just numbered), and **markdown tables**
(issue | count | action). Labelled bullets inside a block are
unaffected, prose words are no longer mistaken for animal IDs in
the fallback path, and the "no actions found" state is now a true
last resort.

**The grunt work, automated.** Three new pieces do the reading so
the holder only has to decide. **Engine suggestions**
(`ht_prog/suggest.py`): *Plan → Recommendations → "Suggest
drafts…"* walks through what the engine found — lowest-kinship
pairs already housed together (no transfer needed), transfers
that open a better pairing than anything local, rotation
advisories to review, and irreplaceable animals nobody found a
clean pairing for — each with the evidence in plain English.
Tick what to create; everything lands as **draft** — the
committee still approves or rejects each one. Managed-out
animals are never proposed and anything already on the table is
skipped. **In plain English** (`ht_prog/conclude.py`): the Today
tab now states the conclusions the record actually supports —
what's late, what's undecided, which irreplaceable animals have
no plan, projection crossings — colour-coded by severity, each
traceable to the tab it names. **Chase emails**: *Collections →
Scorecards → "Draft chase emails…"* collects everything each
collection still owes (unanswered approved recommendations,
sent-but-unsubmitted returns, open clarification questions) and
drafts one polite email per collection, contact address filled
from the institution record — read it, send it yourself; a note
goes in the audit log. Web parity throughout: `suggest_list` /
`suggest_apply` / `chase_emails` endpoints, the conclusions block
on the web Today pane, and matching buttons.

**Workflow-first Programme navigation.** The eleven flat Programme
tabs are regrouped around the holder's actual year — **Today /
Plan / Collections / Record / Year / Setup** — with nested tabs
inside each group (`ht_gen/eep/host.py`). Plan holds
Recommendations + Managed list + Suitability; Collections holds
the collection sheets + packs & returns; Record holds Outcomes +
Space; Year holds the annual cycle + review pack. The Today tab
opens with **"This year's loop"** — a seven-step checklist
(`ht_prog/loop.py`, shared desktop/web) whose status is derived
from recorded state and whose "Open ›" buttons jump straight to
the right screen. The web Programme pane mirrors the same
grouped subnav and checklist; every loop row clicks through to
its pane. No domain behaviour changed — same data, same gates,
less to take in at once.

**Per-collection breeding matrix** (Collections → Breeding
matrix): the same pair-kinship heatmap as the main Breeding
Matrix, filtered to just the selected collection's animals —
males across, females down, click a cell for the pair's reading
(kinship, expected offspring F, managed-status notes). Managed-
out birds are already excluded; breeding-age and include-
ineligible filters plus −/+ zoom match the main matrix. The
Collections tab is now nested into Instructions / Breeding
matrix / Scorecards so each job has its own pane.

**Problems + AI briefing panes** (Collections): two more nested
panes per collection — **Problems** lists everything outstanding
at that institution in one table (data-quality issues on their
records, high-inbreeding/anomaly-flagged animals, approved recs
awaiting their reply, data returns sent but not submitted),
severity-sorted. **AI briefing** embeds the shared AI-report
widget scoped to the collection (`collection_briefing` in
`ht_ai/briefing.py`): holdings table with F/MK/managed status,
the instruction sheet embedded as decided plan, within-
collection pairing options, genetic concerns, programme items
awaiting them, and their data issues — then run it on a local
Ollama model or copy the anonymized text into any external AI
and import the reply (names restored from the mask map). Web
parity: `ai_brief` accepts `kind="coll"` + institution, with a
"Copy AI briefing" button on the Collections pane feeding the
same anonymize/restore flow.

**Meeting-pack attendance** (`ht_prog/meeting.py`): the agenda
now opens with a proper attendance block — chair (defaulting to
the programme coordinator), minutes-taker line, the committee
member list pulled from the programme's actors & roles, an
"Others present" line, and a blank for walk-ins. The meeting
wizard gains a first **Attendance** page: chair combo, tickable
committee list, and a free-text "others" field — untick no-shows,
type guests. Web parity: `meet_agenda` accepts chair/others/
attendees, with chair + others inputs on the Cycle pane.

Guided wizards now cover every consequential Programme flow — nine
more added on top of the original five (`ht_gen/eep/wizards.py`),
all sharing the explain → preview → confirm pattern with gated
Next/Finish:

- **Setup wizard** (Setup tab): facts → species assumptions → alarm
  thresholds → optional first cycle, prefilled with current values.
- **Assessment wizard** (Suitability): subject → evidence/restrictions.
- **Status wizard** (Managed list): animal+status → details, with
  partner/institution fields enabled only for the kinds that need
  them and per-kind help text.
- **Recommendation wizard** (Recommendations): kind → subjects →
  rationale/effective dates → evidence snapshot + optional
  submit-for-review, gated by the domain rules.
- **Attempt wizard** (Outcomes): the pairing → optional first event.
- **Unit + reservation wizards** (Space): capacity/constraint details
  staged; reservation refuses to start with no units defined.
- **Import wizard** (Updates): pick file → verified "what arrived"
  summary (checksum, pending proposals, kept answers) → next steps.
- **Review-pack wizard** (Review pack): cycle/audience → live preview
  → optional export of the immutable package.

Simple edits (edit status, record event, run scenario) keep their
plain dialogs; cancelled wizards mutate nothing, and every finish
path still logs to the audit trail and marks the project dirty.

Word/PDF document output (`ht_gen/docexport.py` — python-docx for
.docx, Qt print pipeline for real .pdf):

- **Review pack** gains a "full holdings listing" option — every
  living animal grouped by collection, each described (id, sex,
  born, sire×dam, house name, local id, GAN, MK, inbreeding, managed
  status) — plus .docx and .pdf export alongside the .md + immutable
  .pkg.zip. The manifest records whether the listing was included.
- **Masterplan wizard** gains .docx/.pdf formats per collection
  sheet.
- Every Programme tab now carries a round **?** button opening a
  plain-English "what this tab is for" explainer
  (`ht_gen/eep/helpbtn.py`).

Eight features completing the annual EEP coordination loop, exposed

Eight features completing the annual EEP coordination loop, exposed
through two new Programme sub-tabs — **Institutions** and **Cycle** —
with web parity:

- **Masterplan sheets** (`ht_prog/masterplan.py`): the per-collection
  "your 2026 instructions" brief — hold these, breed these pairs,
  send these, expect these arrivals, do-not-breed list, holds, their
  irreplaceable animals, and items still waiting on their reply. Only
  APPROVED recommendations appear; every line names its response
  state. Text and print-ready HTML per collection or all at once.
- **Annual refresh** (`ht_prog/refresh.py` + Cycle-tab wizard /
  `refresh_diff`/`refresh_apply` endpoints): load the new export, see
  every difference classified (new record / fills blank / conflicting
  value / missing from export), decide each row explicitly — nothing
  auto-applies and missing animals are never deleted — then a
  snapshot+audit-recorded batch apply bumps the data revision once.
- **Projection threshold alarms** (`ht_prog/alarms.py`): dated
  red-lines from the stochastic bands — "median N crosses 50 around
  2052", "GD below 90% around …" — thresholds editable in Programme
  setup (GD≥90%, N≥50 defaults), cached per data revision, persistent
  attention items while the crossing stands, always disclosed as
  model-based.
- **Irreplaceability scan** (`ht_gen/insurance.py`): per pool animal,
  sole-carrier founders plus gene-diversity loss on removal —
  "if this bird is lost, that lineage goes with it". Feeds attention
  items (high for sole carriers) and the masterplan sheets.
- **Pair-rotation advisories** (`ht_prog/rotation.py`): pairs at the
  offspring threshold (default 5, configurable) or holding too large
  a mean-kinship share get an advisory-only attention item — no
  automatic prohibition.
- **Collection scorecards** (`ht_prog/scorecards.py`): per
  institution — packs sent/submitted, avg days to reply, consecutive
  unanswered, rec responses, reconciliation cleanliness — all with
  denominators; institutions without history show "no returns yet".
  Three consecutive unanswered packs escalate as attention.
- **Meeting pack** (`ht_prog/meeting.py`): a species-committee
  agenda assembled from open attention, pending decisions, overdue
  administration and coming deadlines, with a decision-capture
  template whose outcomes write back through the tracker.
- **Coordinator calendar** (`ht_prog/timeline.py`): every dated
  programme fact — action deadlines, status expiries, return
  due-dates, cycle dates, reservations — sorted, overdue in red.

Also fixes the missing dropdown arrows: styling
`QComboBox::drop-down` had suppressed Qt's default arrow; an explicit
`::down-arrow` triangle restores it across all three apps.

Plus two follow-ups:

- **Institution auto-import** (`ProgrammeStore.sync_institutions`):
  the participating-institution list seeds itself from the studbook —
  every location holding living animals gets a record, matched
  case-insensitively against manual entries (contact details kept),
  placeholders skipped, nothing ever removed. Runs on every studbook
  load, project open, reconciliation apply and annual refresh, on
  desktop and web.
- **Guided wizards** (`ht_gen/eep/wizards.py`): step-by-step flows
  replace the dialog chains — request packs (scope → what-it-asks
  preview → save/send), masterplan sheets (scope → preview → export),
  annual refresh (pick file → what changed → review every row with
  Finish gated until undecided is zero → apply), meeting pack
  (preview → export), and the irreplaceability scan (explainer →
  ranked results). `masterplan.export_all` gained an `only=` filter
  and now covers living holders only.

## 1.3.0 — EEP request packs

The outbound half of the institution-update loop. A coordinator can
now issue each collection a single comprehensive request instead of
several ad-hoc emails:

- **Request packs** (`ht_prog/requests.py`, `issue_pack`/`issue_all`):
  per-institution packages bundling (1) a holdings confirmation list —
  every animal believed held there, with sex/born/GAN for
  identification; (2) outstanding approved recommendations awaiting
  their response (accept / conditions / decline / clarify); (3)
  transfer + managed-status confirmations; (4) breeding-outcome
  questions for co-located fertile pairs; (5) data-gap questions —
  unknown sex, WILD/UND parents (with candidate lists where known),
  missing hatch/death dates. Exports as the signed JSON package, a
  printable text form, and a fillable spreadsheet.
- **Closed loop**: returned packages import through the existing
  reconciliation pipeline — recommendation answers route straight to
  the tracker response, field-mapped answers (hatch dates etc.) join
  the recon queue as proposed changes, and free-text replies
  (parentage reports, comments) stay on the submission where they can
  be reviewed via "Answers…" — never auto-applied. Question answers
  raise an attention flag so none are silently dropped.
- **Sent tracking**: `mark_sent` records dispatch (a generated file
  proves nothing about delivery); the request table distinguishes
  "not sent", "awaiting reply", "submitted", "closed", and flags
  overdue (>30 d) as high-severity attention.
- Desktop Updates tab reorganised: request list on top (issue one /
  issue all, preview, export text/CSV, mark sent), inbound
  reconciliation below. Web parity: `req_issue_all`, `req_preview`,
  `req_export`, `req_mark_sent`, `sub_answers` endpoints plus the
  enriched Updates pane.

## 1.2.0 — PMx analytical additions

Three PMx-parity analyses on top of the EEP coordinator layer:

- **Founder assumptions** (`genetics.compute(founder_phi=,
  founder_inbreeding=)`): animals with unknown/wild/placeholder
  parents can be treated as pairwise-related founders (φ seeds every
  founder pair; a founders' offspring is inbred at φ) or as inbred
  founders (F). Assumptions propagate through the standard kinship
  recursion and are disclosed in `res.warnings` on every downstream
  figure. Stored per-project (`programme.json → settings`), so an
  assumption survives save/open; desktop controls sit under the
  metrics box, web parity via `set_founder` + `prog_state`.
- **Optimized breeding plan** (`planning.breeding_plan`): a
  coordinated population-level plan, not a ranked list — maximum
  b-matching (augmenting paths, per-animal cap) seeded cheapest-first,
  then 2-swap/replacement local search minimizing total offspring
  mean kinship + 3× pair kinship + transfer penalty, kinship ≥0.25
  barred. Managed-list exclusions honoured; projected pool impact
  from `scenario_stats` with the juvenile-survival caveat. Desktop:
  "Optimize plan…" dialog on the Pairings tab can mark the plan as
  planned pairs or create draft breed recommendations (with an
  evidence snapshot). Web: `breeding_plan` endpoint + Genetics pane.
- **Stochastic projection** (`ht_gen/projection.py`): seeded
  Monte-Carlo population forecast — empirical per-age mortality from
  the studbook's dated deaths, empirical juvenile survival and
  breeding window, offspring carry exact pedigree kinship
  (k(o,j) = ½·(K[s,j] + K[d,j]), F = K[s,d]). Per-year p10/p50/p90
  bands for population size, GD and mean F; same seed + inputs
  reproduce identically. Optionally projects the current optimized
  plan (pairs breed while both members live). Desktop: What-If tab
  group with table + chart; web: `projection` endpoint + chart.
- Attention: managed statuses on animals absent from the studbook
  flag even after the status lapses (a data problem, not just a
  live-status problem).

## 1.2.0 — EEP coordinator additions (unreleased, pending release gate)

Implements the eight-module EEP additions specification
(`PMx_Toolkit_EEP_Additions_AI_Build_Specification.md`) as a shared
pure-Python domain layer (`ht_prog`, Qt-free) plus a "Programme" tab
group in PedigreeGen (`ht_gen/eep/`). Regression suite:
`tests/test_eep.py` — 58 checks, all passing alongside the existing
149-check suite.

- **Shared controls** — programme/cycle setup (name, coordinator,
  institutions, roles, LTMP ref, objectives, census + review dates),
  configurable species assumptions that visibly block calculations
  while unset, deterministic snapshots with checksums, audit events
  (actor/timestamp/revision/reason), and role-based approval gates
  enforced in domain logic. `.sqcproj` gains a `programme.json`
  member; v1/v2 projects still open.
- **Module A — attention dashboard**: queue-labelled attention items
  (data / breeding / admin) generated from unset assumptions,
  pedigree blockers, conflicts, overdue actions, outstanding
  institution responses, disputed suitability and pending
  reconciliation; acknowledge/resolve with evidence-revision
  tracking so resolved items don't resurface until the data changes.
- **Module B — "why this recommendation"** (`ht_prog.explain`):
  structured explanation per pairing — scientific evidence
  (kinship/MK tiers with plain-language definitions), analysis-pool
  exclusions with named rules, practical suitability state,
  uncertainty disclosures (incl. "zero kinship does not prove
  unrelatedness"), and next actions. Blocked pedigrees are named as
  uncertainty, never analysed.
- **Module C — practical suitability**: per-animal/pair/institution
  assessments across health, behaviour, space, reproductive
  restriction, compatibility, transport and management factors;
  unknown/not-assessed/not-applicable preserved; hard restrictions
  block recommendation approval until an authorised exception with
  reason is recorded; contradicting a confirmed assessment enters
  dispute rather than silently overwriting.
- **Module D — recommendation & action tracker**: lifecycle
  draft → review → approved/declined/withdrawn with per-institution
  response tracking; material edits after approval fork a new
  revision requiring reapproval (history preserved); breed vs
  do-not-breed conflicts and duplicate divergent transfers detected;
  actions support deadlines, dependencies and completion.
- **Module E — institution update returns**: issue prefilled,
  checksum-sealed JSON returns per institution/period; import
  validates scope, checksum and animal ids; proposed changes enter a
  field-level review queue (old/proposed/source), accept/reject per
  field, atomic apply that bumps `data_rev`, refuses stale base
  revisions and duplicate re-imports. Temporary ids for new births.
  No claim to write back to ZIMS.
- **Module F — space & scenario planner**: accommodation units with
  capacity (unknown stays unknown), sex/age/pair restrictions and
  quarantine; reservations; deterministic scenario runs with births,
  survival and internal moves (programme totals conserved); a
  numeric capacity alone never satisfies a pairing — a unit must
  hold a pair/group; pressure report shows free space vs unmet need
  and raises attention items on shortage.
- **Module G — breeding outcomes**: linked stage events per attempt
  (opportunity → eggs/young → fertility → hatching → rearing →
  fledging → recruitment), each observable as observed / unknown /
  not-observed / not-applicable; fertility results require an
  assessment method; foster/social parentage recorded without
  touching genetic parentage; funnel + rate analysis reports known-
  outcome denominators instead of hiding missing data.
- **Module H — annual review & handover pack**: markdown review
  compiled from snapshot (approved vs proposed recommendations kept
  in separate sections, outcomes funnel, open attention, handover
  items); export produces a verifiable zip (manifest + review.md +
  programme.json + pedigree snapshot) so packs are reproducible and
  archived decisions survive later data changes.
- **Web parity**: `ht_web` gained a "Programme" tab covering all
  eight workflows through ~30 `web_bridge` endpoints over the same
  `ht_prog` layer; `.sqcproj` round-trips programme state between
  browser and desktop both ways.
- **Module M — managed list (coordinator statuses)**: per-animal
  statuses (paired, planned pair, hold, do-not-breed, pending
  transfer, do-not-move, excluded) with partner, destination,
  reason, owner and `until` dates. Active records drive exclusion
  scopes — breeding scope withholds animals from mate-matrix axes,
  breeding suggestions and pair-report candidate tables; move scope
  withholds them from transfer suggestions; paired/planned animals
  lock their partner too. Expired statuses stop filtering but stay
  on record and raise attention items; planned-pair contradictions,
  statuses on unknown animals and approved-breed-rec vs
  do-not-breed conflicts surface on the attention dashboard. Every
  exclusion is named — the pair report discloses managed statuses
  and withheld-candidate counts, `explain_pair` lists them as named
  rules, and the annual review pack carries a "Managed list"
  section. Persists inside `programme.json`; full web parity via a
  Managed sub-pane.
- **Hardening**: return packages capped at 50 MB; `new_births` rows
  enter the reconciliation queue (acceptance queues a registration
  task — never auto-creates an animal); scenario horizon bounded to
  100 years and negative births/event counts rejected; rejected
  submissions refuse apply; colon-safe reconciliation field keys.
- **PMx comparison harness**: `tools/compare_pmx.py` diffs engine
  K/F/MK/GD/FGE and candidate eligibility against PMx exports
  (kinship/inbreeding/meankinship/summary/eligible CSVs) plus
  self-checks that run without reference data.
- **UI dogfood**: `tests/dogfood_ui.py` clicks every button of all
  eight desktop tabs offscreen against the 824-animal sample —
  caught and fixed: an int-len crash in the tracker header, a
  bare-`list` hint that deserialized outcome events as dicts, and a
  scenario dialog that could pass a null spec.
- **What-if plain-English output**: `scenario_explain` appends a
  per-line reading of every scenario result (what each metric
  means, the change, and which direction is good) — shown under
  the desktop results table and the web scenario cards; the
  survival-weighting line names its source (studbook rate vs
  entered value).
- **Pair-report review pass**: transfer actions now read as options
  requiring comparison ("One option is moving F to ZOOB …
  candidates already at ZOOB (M2) could avoid a transfer
  entirely") instead of the preferred next step; eligibility cells
  say "no sterility or contraception recorded; fertility
  unconfirmed" rather than implying proven fertility; the juvenile
  survival figure states its numerator, denominator, age bound and
  exclusion rules; appendix change columns never print a
  misleading ±0.0000 (extra precision or "below displayed
  precision"), and "slightly dilutes diversity" now carries the
  estimated pp change; the alternative-mate tables rank in-range
  candidates first and retain out-of-range candidates under a
  separate "not recommended" heading.

## 1.1.0 — correction pass (unreleased, pending release gate)

Fixes in response to the external review
(`HTToolkit_AI_Correction_Report.md`, findings F01–F15 plus secondary
concerns). Regression suite: `tests/test_regressions.py` — 56 checks,
all passing. Desktop exes **not** redeployed — held until matched-set
PMx comparisons complete.

### Data integrity (P0)
- **F01** `.sqcproj` now serializes the *edited* working dataset
  (`studbook/state.ped`) alongside the archived original source
  (`studbook/source.*`). Project format bumped to v2; v1 archives still
  open. Records no longer revert to import state on save.
- **F02** `fix_dead_flags` no longer clears the dead flag when the
  death date is missing — it reports an unresolved record instead.
  Dead flag now also recovers a death date from ZIMS event exports
  (`ZIMSExit`/EventDate extras).
- **F03** ZIMS `ID:MULTn;` blocks are parsed as parent-definition
  records (`*SIRES:` + `*SIREPROB:`), attached as weighted
  `sire_candidates`/`dam_candidates`, and written back on export —
  for both `.zims` and `.ped`. Phantom MULT pseudo-animals no longer
  appear. `*SIREPROB` (singular, no colon list) also handled.
- **F05** Sterile (2,3), contracepted (6,7) and LTF animals can no
  longer produce breeding recommendations. `recommendations()` is
  fertile-codes-only; `sexes()`/mate matrix use the analysis pool.
  LTF records counted separately in `quality_metrics`.

### Calculations (P1)
- **F04** Topological order edges now include *candidate* parents
  (MULT members), not only stored sire/dam — kinship is independent
  of record order. Cycles are detected and reported (the old check
  could never fire — leftovers were silently appended).
- **F05b** `living_idx` = alive ∧ not-LTF; new `pool_idx` = living ∧
  GenSelected. MK, contributions, GD/FGE, candidates, scenarios use
  the pool; displays keep "living". All-dead → empty pool + warning
  (was: silently analysed the dead).
- **F06** GD = 1 − mean pool kinship; FGE = 1/(2·meanMK); founder
  representation balance (1/Σc²) reported as its own metric.
  `ne_inbreeding()` is now correctly labelled FGE (it always was).
- **F07** `project_gd` divides calendar years by `generation_time()`
  before applying the per-generation drift term — no more mixed units.
- **F08** `pool_stats`/`scenario_stats` recompute MK, F, contributions,
  GD and FGE on the post-scenario population (hypothetical offspring
  included via their founder-contribution vector). The proven-pair
  bonus is capped within its tier so it can't promote a riskier pair
  over a tier boundary.
- **F09** `gene_drop` samples candidate parents by their recorded
  probabilities (was: always took the max-probability candidate) and
  reports mean **retained founder-allele fraction** per founder (was:
  binary presence). One offspring of two founders → 0.5; two full-sib
  survivors → ≈0.75.
- **F10** `census_trend` counts a dead animal as living during its
  actual alive-years (was: excluded entirely once dead). Years are
  emitted for every year in the span, including years with no events;
  `growth_lambda` uses the last 5 *calendar* years.
- **F11** `BirthDateEst`/`DeathDateEst` now survive write→read round
  trips via `display()`/`set_field()`.
- **F12** `write_lineage` uses `csv.writer` quoting (commas/quotes in
  Location no longer corrupt columns) and leaves the sex field blank
  for unknown sex instead of silently writing male — **spec check
  pending**: confirm the lineage consumer tolerates a blank sex field.

### Presentation / auditability (P2)
- **F13** Numeric-looking anonymization entities (e.g. localID `001`)
  no longer match inside decimals (`0.001-0.05` survives).
- **F14** `Undetermined`/`Undeterm`/`Indeterminate` added to the
  placeholder-ID set; duplicate-LocalID check is scoped per holding
  institution (cross-zoo reuse is legitimate; unknown-location records
  surface as info with unresolved context).
- **F15** Briefing "COMPUTED FACTS" wording softened to computed-from-
  source plus a provenance section (source file/hash, record counts,
  assumptions). Anomaly flag renamed "Living founders still breeding"
  → "living founders in pool" semantics documented.

### Secondary concerns fixed
- Zip-slip + decompression-bomb guards on `load_zip`/`extract_project`
  (member path containment, 500 MB expanded cap) — now applied to
  `.sqcproj` too.
- `MAX_ANIMALS` overflow now raises with a clear message instead of
  silently truncating the analysis to the first 5000 records.
- `pair_explanation` `min()` bug: full-sib kinship (0.25) no longer
  labelled "first-cousin level" — uses the *largest* threshold met.
- `juvenile_survival` counts recorded offspring via
  `classify_parent` codes — WILD/UND-coded parents no longer counted
  as "no parents" offspring.
- Mixed specified/unspecified candidate probabilities now normalized
  instead of producing weight sums ≠ 1.
- `web_bridge.set_cell`/`apply_fix` invalidate cached analysis results
  so QC/genetics can't go stale after edits.

### Unresolved methodological choices
- **Pool policy**: `pool_idx` = living ∧ selected. PMx lets users
  pick analysis-population filters; ours is fixed pending comparison.
- **LTF**: excluded from living and pool (conservative). Alternative:
  counted living with a flag — chosen conservatively, revisit after
  PMx comparison.
- **Ne for projection**: sex-ratio estimate `4·Nm·Nf/(Nm+Nf)` is used;
  PMx offers several Ne estimators — matched-setting comparison needed.
- **Lineage unknown-sex token**: `-` emitted pending spec verification.
- **Gene-drop tolerance**: Monte Carlo ±6% band on the 0.75 fixture.

## 1.1.0 (cont.) — retest follow-ups R01–R05

Responding to `HTToolkit_Retest_Report_2026-10-18.md`.
Regression suite now 71 checks.

- **R01** Breeding eligibility is centralized: `sexes()`/`mate_matrix()`
  axes default to fertile sex codes (1/0) — sterile (2,3) and
  contracepted (6,7) animals can no longer appear as "recommended"
  pairs in the matrix. `include_ineligible=True` adds them as greyed
  informational rows/columns (web checkbox + desktop checkbox + grey
  legend), flagged `eligible=false` so renders never color them green;
  pair detail/tooltips say "not eligible to breed". The genetics pool
  is unchanged — ineligible animals still contribute to F/MK/GD.
- **R02** Dataset revision counter in the web bridge bumps on every
  load, edit and fix; all derived panes (genetics, matrix, map,
  demographics, QC, queries, diff, AI) are cleared on a new dataset.
  Edits/fixes after an analysis mark the genetics pane `.stale`
  (dimmed + red note) until re-run. Exports always recompute from
  current records, so they were never stale; the desktop apps
  recompute synchronously on load and were not affected.
- **R03** Web edit log resets on a new dataset (not on an aux-file
  merge — the bridge now reports `merged`). Entries name the animal
  ID, not the row position.
- **R04** Briefing anchors rewritten: "F=0" is explained as *no
  inbreeding detected in the recorded pedigree* — never proof of
  unrelated parents; GD is described as a management target requiring
  an explicit reference population/horizon/policy, not a health
  verdict.
- **R05** Project help (web pane) now documents the working snapshot
  as what is restored, the archived original as provenance, and the
  backward-compat caveat for older desktop releases.
- Metrics labels disambiguated: validation shows "recorded alive
  incl. LTF"; genetics shows "living excl. LTF / analysis pool".

## 1.1.0 (cont.) — comprehensive-retest follow-ups

Responding to `HTToolkit_Comprehensive_Retest_AI_Report.md` and
`HTToolkit_Retest_2_AI_Update.md`. Regression suite now 83 checks.

**Root cause of "R02/R03/R05 still failing on the site":** the deployed
`htcore.zip` had been updated (engine-side fixes visible — matrix
counts, briefing wording) but `app.html`/`app.js`/`style.css` had not
— every still-failing item lives in the frontend. Added build
provenance so this is detectable instead of silent:

- `ht_web/build_web.py` now content-hashes the engine modules →
  `eng-xxxxxxxx` and the static UI files → `ui-xxxxxxxx`, regenerates
  `ht_qc/build_info.py`, and stamps `<meta name="build">` into the
  served HTML on every build.
- Every web-bridge response carries `engine_build`/`ui_build`; the
  header shows both IDs; the page warns "Version mismatch —
  hard-refresh / site files only partly uploaded" when the served
  frontend isn't the one the engine was built with.
- Briefing provenance and `.sqcproj` manifests now record engine/UI
  build IDs. `CHECKER_VERSION` bumped to `2026-10-19r1` (rules changed:
  local-ID scoping, LTF metric).

Other retest items:

- **R04 residual** — Ne anchor rewritten as an *idealized* sex-ratio
  estimate (4·Nm·Nf/(Nm+Nf)) that "does NOT measure how many animals
  actually bred"; FGE/NGE anchor now explains it reflects both
  contribution balance AND pool relatedness, not founder proportions
  alone.
- **R05 residual** — project help now also states what is NOT stored
  (edit history, analysis results, AI placeholder state) and records
  build IDs in the manifest description.
- **Coverage additions** — new tests: unequal-weight gene-drop
  sampling (90/10 sire → 0.45/0.05/0.5 retention), duplicate
  StudbookID error, combined cleaned-.zims round trip (MULT defs +
  Birth/DeathDateEst in one file), briefing Ne wording, bridge build
  IDs, matrix ineligible flags for contracepted vs fertile.

Outstanding unchanged: PMx matched-setting comparison is still the
release gate; desktop exes still pending rebuild.

## 1.1.0 (cont.) — complete-retest follow-ups R06–R09

Responding to `HTToolkit_Complete_Retest_Findings_2026-10-18.md`
(which confirms R01/R02/R03/R05 as passing in the tested cases and
R04 as partial — Ne/FGE wording fixed in the previous round).
Regression suite now 111 checks. Build `eng-4fab0e93` /
`ui-14fc6156`.

- **R06 — chart geometry fixed.** `draw_lines`/`draw_bars` had the
  Y-map anchored at `H - pad + (1 - v/max)·span`, which put the zero
  baseline at y = 2H − 2·pad − 8 — far below the SVG viewport (the
  retest's "baseline at y=364 in a 242px chart"). Both now map
  v∈[0,max] into [top, H−pad]. Explicit x/y axis lines added, x-axis
  year tick labels added to line charts (census now shows years),
  labels/legend kept inside the declared height. Source-level
  regression guard in the test suite.
- **R07 — invalid pedigree blocks actionable genetics.** `compute()`
  now records `blocked` reasons: duplicate StudbookIDs (the identity
  index can't resolve parents uniquely) and pedigree cycles.
  `candidate_pairs`/`recommendations` return empty, `project_gd`
  returns empty, `gene_drop` returns ([], None), `scenario_stats`
  raises ValueError, `export_recfile`/`whatif`/`recommendations`
  bridge calls return an explicit error, the genetics pane shows a
  red "Analysis blocked" banner while pool metrics stay visible for
  inspection, briefings carry an ANALYSIS BLOCKED section, and the
  desktop shows a blocking warning dialog. Combined dup+cycle
  fixtures report both faults.
- **R08 — survival is now a real probability.** `scenario_stats`
  declares an expected-value model: hypothetical offspring are
  weighted by `survival` in the head-count, founder contribution AND
  pool mean F/MK. survival=0 adds nothing (n=0 — was previously
  treated as a full member), 1.0 counts fully (singleton offspring:
  F=0.25, MK=0.625, GD=0.375, FGE=0.8), 0.5 counts as half an animal.
  Out-of-range values raise. The web field is relabelled "Offspring
  survival probability" with the model documented in the tooltip;
  the desktop's empirical juvenile-survival weight now has matching
  semantics.
- **R09 — RecFile is now a committed pairing plan.** One row per
  animal (greedy best-ranked pairing, `max_per_animal=1`) instead of
  the ranked candidate list with repeating IDs. Every column derives
  from a single action: same-location pairs get "Breed at current
  institution" with empty destination (was always "Transfer to
  mate"); transfer rows name the mover, destination = sire's
  institution, and the note direction matches the disposition
  (pair_explanation now says "move F: ZOOB → ZOOA" — the arrow
  previously pointed backwards relative to the action). `#offspring`
  carries the real prior-offspring count instead of a hardcoded 1.
  Notes are ASCII-sanitized (→ → ->) for PMx import.

Minor items also fixed:

- `prompt("Save as which format?")` replaced by an accessible
  `<select>` — the native prompt stalled browser automation and
  screen readers.
- "the the species" email bug (queries.py default species).
- Queries pane labels its counts as location-scoped issues only.
- Diff table headers now name the direction ("Old (picked file)" /
  "New (loaded)") plus a caption naming the compared file.
- AI pane now documents the extractor's expected format
  (`### Title — detail` sections + optional contact section).
- Export buttons surface bridge errors instead of failing silently.

## 1.1.0 (cont.) — build-4fab0e93 retest follow-ups

Responding to `HTToolkit_Build_4fab0e93_Retest_2026-10-19.md`
(R06/R08/R09 confirmed fixed online; R07 partial; new R10–R12).
Regression suite now 122 checks. Build `eng-97ebbb4c` /
`ui-32c655dc`.

- **R07 residual — mate matrix bypass closed.** The validity gate is
  now engine-level in `planning.mate_matrix`: on a blocked pedigree
  every `elig` flag is False, so the matrix renders all-grey in both
  default and informational modes on both web and desktop — no cell
  can read as recommended. `pair_explanation` itself leads with
  "INVALID PEDIGREE — inspection only, not a breeding
  recommendation", covering the web pair detail, the desktop
  tooltip/pair view, and any future caller. The matrix pane shows a
  red invalid-pedigree notice naming the faults, and the
  anomaly-flags subsection now says checks are *withheld* rather
  than contradicting the banner with "No genetic anomalies flagged".
- **R10 — flat export keeps merged context.** `write_zims` now
  unions every non-internal `a.extras` key into the export columns,
  so merged event-window fields (ExitMethod→LTF, BirthEst/ExitEst
  date estimates, BirthType, ZIMS birth/exit dates, Censor) survive
  a standalone reimport. Verified on the real archive: reopened
  cleaned .zims shows the identical 447 issues / 46.6% estimated
  dates / 7 LTF as the merged original (was 299 / 0% / 0). Census
  and raw aux-file provenance remain project-only — disclosed in
  the export toolbar, the export status message, the desktop
  save-as status bar, and the format-selector tooltip; .sqcproj is
  presented as the complete-preservation route.
- **R11 — PED analysis date is a policy, not a placeholder.** The
  hardcoded `20000101` is gone: explicit argument > recorded
  `AnalysisDate` from the source header > today's date (the same
  date the live briefing shows). convert_tab no longer force-stamps
  today, so PED→PED round-trips preserve the original date.
- **R12 — empty scenario shows "unavailable".** The bridge maps
  zero-count pools to null metrics for both current and scenario
  cards; the UI renders "no surviving population — metrics
  unavailable" instead of GD 0% / mean MK 0.
- **Minors** — census/projection x-ticks are now integer-spaced
  (no more "2003.7") and the rightmost label is end-anchored so it
  can't clip; export buttons' status text discloses per-format
  scope.

## Desktop parity — eng-1ab320c3 / ui-ff04e75a

Every engine-level fix already reached the desktop apps automatically
(they import the same `ht_gen`/`ht_qc`/`ht_ai` modules). This round
closes the remaining desktop-specific gaps:

- **R12 desktop what-if.** PedigreeGen's `run_whatif` now catches
  blocked-pedigree errors and renders "no surviving population —
  metrics unavailable" for empty scenarios instead of `GD 0`.
- **R09 desktop RecFile.** PedigreeGen gains a "Export RecFile
  (PMx pairing plan)" button using `planning.recfile_rows` — the same
  shared helper the web bridge now calls, so the two apps can never
  drift on transfer/disposition semantics. Blocked pedigrees raise
  instead of exporting a plausible-looking plan.
- **Blocked-pedigree crashes.** Desktop gene-drop now checks the
  `None` retention sentinel instead of formatting `None` as a
  percentage; the projection chart button is disabled when the
  projection is empty (blocked).
- **Provenance.** Both desktop About dialogs show engine/UI build
  IDs + date, matching the web header.
- **Disclosures.** Queries tab states the location-scoped email
  caveat (same as web); clean tab already disclosed flat-export vs
  `.sqcproj` auxiliary-file scope.
- **Build stamp fixed.** `build_web.py` normalises the
  `<meta name="build">` tag out of the UI hash — the UI build id is
  now a stable content hash instead of changing on every rebuild.

- **Metrics box overlap.** Both desktop metric panes had hardcoded
  `setMaximumHeight` caps (170px / 150px) below the grid's natural
  height, so Qt compressed rows and word-wrapped labels overlapped.
  Caps removed — the boxes now size to content; the splitter/tabs
  absorb the rest.
- **Build stamp fixed.** `build_web.py` normalises the
launches HTToolkit.exe, StudbookQC.exe and PedigreeGen.exe cleanly;
`installer_output/HTToolkit-1.0-setup.exe` and
`ht_web/downloads/` refreshed.

## Fixes — date normalisation visibility + dmy fallback

- **`fix_normalize_dates` skipped unambiguous d/m dates.** The fix
  relied on `a.birth`/`a.death` parsed at load; a slash date like
  `15/01/1990` fails under mdy so the parsed field was None and the
  fix silently skipped it while the check still flagged it fixable.
  Now retries mdy→dmy, so day-first dates normalise and the parsed
  date is stored too. Ambiguous `3/4/1990` keeps PMx's mdy convention.
- **Fixed values were invisible in the grids.** Both record grids
  render dates via `pretty_date` — a normalised `19900115` still shows
  "15 Jan 1990", so the fix looked like it did nothing. Date cells now
  carry a `stored: yyyymmdd` tooltip (Qt tooltip / HTML title), and
  cells touched by an auto-fix get the same green mark as manual
  edits (desktop `_mark_changed`, web `.fixmark`), in Records & Clean.

## Versioning — v1.1.0

Semantic version introduced, single-sourced from the root `VERSION`
file. `python set_version.py X.Y.Z` stamps `ht_version.txt`
(PyInstaller file/product version), `installer.iss` (AppVersion →
`HTToolkit-X.Y.Z-setup.exe`), and `VERSION`; `build_web.py` then
carries it into `build_info.py`, both About dialogs, the web header
(`v1.1.0 · eng-… · ui-…`), bridge responses, `.sqcproj` manifests and
the versioned download links in index.html. UI hash now normalises
stamped hrefs as well as the build meta tag, so ids stay stable
across rebuilds.

Release gate: do not call this PMx-equivalent or ship until
matched-setting comparisons against PMx (K, F, MK, GD, FGE, candidate
eligibility) are run and documented.
