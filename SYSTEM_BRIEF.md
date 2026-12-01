        mm# Horstmann Trust Toolkit — System Brief

A companion application for studbook keepers and population managers
working with **ZIMS/Species360 exports** and **PMx** (Species
Conservation Toolkit Initiative). It checks studbook data quality,
computes pedigree genetics, supports breeding planning, and drafts
communications to holding institutions — without modifying the source
data in ZIMS.

The toolkit is an independent companion: PMx itself remains the
authoritative analysis environment.

---

## 1. Ways to run it

| Option | How | Best for |
|---|---|---|
| **Windows installer** | `HTToolkit-setup.exe` — installs Studbook QC, Pedigree Genetics, and a launcher with Start-menu shortcuts | Regular use |
| **Portable (zero install)** | Zip file — extract anywhere and run, no admin rights, nothing written to the system | Locked-down machines, quick trials |
Both apps run the **same analysis engine** — identical results
whichever you use.

---

## 2. Studbook QC (data quality)

**Loading** — accepts `.zims`, `.ped`, CSV and zipped ZIMS exports;
auto-detects the format. Auxiliary moves/census exports can be merged
into a loaded studbook; unrecognised IDs are reported, not silently
dropped.

**Records & cleaning**
- Full editable record grid — double-click to edit any cell, with a
  change log of every edit
- **Sex codes shown as plain descriptions** — `1` displays as
  "Male (Fertile)", `5` as "Unknown (Fertile)", covering all eight
  ZIMS codes including sterile and contracepted statuses. Editing
  accepts numbers, words or phrases (`3`, `female`, `male sterile`);
  exports always write the canonical numeric codes PMx expects
- One-click **fixes** for common problems (date formats, dead/alive
  flags, pseudo-IDs, and more) — each fix reports exactly which
  records it changed
- **Export cleaned data** back to `.zims` or `.ped`

**Validation** — the full rule set checks pedigree integrity (parents
that don't exist, date impossibilities, sex conflicts, cycles),
completeness, and record consistency. Findings are graded
Error / Warning / Info with per-rule counts, quality metrics, and the
affected animal, field and explanation for every issue.

**Diff exports** — compare the loaded studbook against a second
export: Added / Removed / Changed records across all checked fields.
Useful for reviewing what changed between quarterly exports.

**Zoo queries** — issues grouped by holding institution; generates a
ready-to-send email per institution listing only their records, with
optional GAN numbers. Opens in your mail program or copies to the
clipboard.

---

## 3. Pedigree genetics

Computes the full kinship matrix and derives:

- **Population metrics** — gene diversity, founder genome
  equivalents, mean kinship, mean inbreeding, effective population
  size, generation time
- **Gene-diversity projection** — expected GD decay over the next 50
  years under no new breeding
- **Founder analysis** — contribution of every founder to the living
  gene pool (sorted table + chart), distinguishing wild-caught from
  unknown-parentage founders
- **Distributions** — F and mean-kinship histograms, age–sex pyramid
  of the living population
- **Genetic anomaly flags** — animals that are unusually inbred or
  over-represented, with location and GAN for follow-up
- **Per-animal table** — F and MK for every living animal

## 4. Breeding planning

**Mate matrix** — the PMx MateRx-style grid: living males × females,
each cell coloured by kinship (green = recommended through red =
severely inbred offspring). Click any cell for a plain-English pair
assessment covering:

- Relatedness level and offspring inbreeding risk
- Whether each parent is inside the empirical breeding-age window
  (derived from when parents in *this* studbook actually bred)
- Prior offspring together — "proven pairs" get credit for their
  reproductive track record, capped so an inbred proven pair never
  outranks a clean recommended one
- Under- or over-represented lineages (low/high MK parents)
- Whether a transfer between institutions would be needed

**Recommendations** — ranked candidate pairs with the same
explanations, exportable as a **`RecFile.txt`** in PMx's own format
(drops straight into a PMx project) or a **Lineage-format** table.

## 5. Visualisation

**3D pedigree map** — the entire studbook laid out as generation
rings in a rotatable, zoomable view:

- Nodes coloured by sex, sized for founders, dimmed for the dead
- Sire/dam links distinguished by colour
- Filters: location, sex, living-only, relatives-only
- Click an animal to highlight its ancestors (amber) and descendants
  (cyan) while dimming everything unrelated
- Per-animal detail panel (IDs, GAN, location, F, MK)

**Family trees** — ancestors or descendants for any animal, laid out
as a zoomable box diagram with ghost nodes for parents named but not
present in the book.

**Demographics** — census trend (births, deaths, living estimate by
year), mean population growth rate λ, generation time.

## 6. What-if scenarios

Test management decisions before committing:

- Remove hypothetical culls/transfers and see the effect on GD,
  founder genome equivalents, mean F and mean MK
- Add hypothetical offspring from chosen pairs, weighted by juvenile
  survival probability (estimated from the studbook's own mortality
  records)
- **Gene-drop simulation** — Monte Carlo tracking of founder alleles
  through the pedigree: what fraction of each founder's alleles still
  exist in the living pool

## 7. AI-assisted reporting

The desktop toolkit generates structured QC/genetics reports via a
local AI model (Ollama — runs on the keeper's machine, no data leaves
it). The toolkit can then:

- **Parse a pasted report** into a structured action table — check
  name, affected animal IDs, recommendation, confidence level
- **Match actions to real issues** — the parser reconciles AI output
  against the deterministic check results, so actions carry real
  affected-ID lists and the responsible institutions
- **Draft verification emails** per action — institution-addressed,
  listing the specific records in question, with the animal's GAN if
  wanted; send via your own mail program

## 8. Projects

Optional — the toolkit never forces project creation (unlike PMx):

- **`.sqcproj`** bundles your *current edited records* (the working
  snapshot that is restored on reopen), the untouched original source
  file for provenance, every merged auxiliary file, and settings into
  one portable file
- Open, work, and close without ever saving a project
- On exit, a gentle prompt offers to
  save only if there's unsaved work — Save / Discard / Cancel

## 9. PMx interoperability

Designed to work *with* PMx, not replace it:

- **Exports in PMx-native formats** — `RecFile.txt` breeding
  recommendations, Lineage-format per-animal tables, and cleaned
  `.zims`/`.ped` files PMx can load directly
- **Kinship files** — the toolkit can produce PMx's fixed-kinship
  format (the `GenUsingFixedKinships` mechanism), which is the
  intended injection point for genomic relatedness estimates when
  that work proceeds
- **`.pmxproj` reading** — PMx projects are zip containers; the
  manifest and embedded CSVs are readable. Native `.pmxproj` write
  support is a deliberate later step pending round-trip testing
  against real PMx — the toolkit does not fabricate PMx's binary
  members
- Sex-code conventions differ between formats (ZIMS `0` = female vs
  Lineage `1` = female); the toolkit keeps them explicitly separate
  to avoid silent corruption

---

## 10. Security & privacy

### Data stays local

The desktop apps read studbook files from disk and write cleaned
exports/projects back to disk — there is no network upload path for
studbook data at all. Optional AI features are opt-in:

- **Local model** — briefings can be generated with a local Ollama
  model (localhost only; nothing leaves the machine)
- **External AI** — before any report text leaves the app for an
  external AI tool, the anonymizer masks locations, house names,
  GANs and local IDs; the saved map de-anonymizes the reply locally

### Input hardening

- **File-size and archive limits** — `.zip`/`.sqcproj` inputs are
  validated and uncompressed size checked before extraction,
  preventing zip-bomb crashes
- Malformed input fails into an error message, never into execution

### Desktop executables

- Built **without UPX packing** (a common antivirus false-positive
  trigger) and carry embedded version metadata
- They remain **unsigned** — some antivirus tools may still flag them
  on reputation; an OV/EV code-signing certificate is the permanent fix


---

*PMx and Species360 ZIMS are products of their respective owners;
this toolkit is an independent companion and does not modify source
data held in ZIMS.*
