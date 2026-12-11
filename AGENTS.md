# Horstmann Trust Toolkit — project notes

Studbook QC + pedigree-genetics tools for zoo breeding programmes
(PMx / EEP / SSP style). Two desktop apps, one engine.

## Layout

- `ht_qc/` — StudbookQC app: parsers (.zims/.ped), checks, fixes,
  models (`Studbook`, `Animal`), project files (.sqcproj)
- `ht_gen/` — PedigreeGen app (PySide6) + the genetics engine:
  - `genetics.py` — kinship/inbreeding/MK/GD (`g.compute(sb)`)
  - `planning.py` — everything breeding-planning: mate matrix data,
    pair report, mate-prospects report, breeding-pairs report,
    all-animals mate survey (+ 'no usable mate' watchlist),
    transfer-email draft, recommendations, scenario stats.
    Kinship bands: `K_OK = 0.0625`, `K_MARGINAL = 0.125`
  - `docexport.py` — docx/pdf export (needs PySide6)
  - `app.py`, `matematrix.py`, `map3d.py` — Qt UI
- `ht_ai/` — shared AI tooling (Qt-free core):
  - `briefing.py` — markdown "AI briefing packs": INSTRUCTIONS +
    COMPUTED FACTS + METHODOLOGY + questions. `qc_briefing`,
    `gen_briefing`, `collection_briefing`, `pair_briefing`,
    `mate_briefing`
  - `anonymize.py` — `Anonymizer` masks locations/house names/GANs/
    local IDs/other IDs AND studbook IDs ([SBID_nnn] — covers a.id
    plus sire/dam refs via classify_parent; pseudo-codes WILD/UNK/
    MULT/GROUP and IDs <3 chars stay readable) before text goes to an
    external AI;
    `restore()` de-anonymizes the reply. The map persists in
    QSettings ("HorstmannTrust/ai-shared") and is SHARED by both apps
    and every report window — `anonymize()` merges the persisted map
    before masking (save() is last-writer-wins; without the merge a
    concurrent instance clobbers entries), and any import/restore path
    must call `Anonymizer.load()` fresh, never a startup snapshot
    (was the 'placeholders not restored' bug — ReportTab cached the
    map at construction while report windows wrote new entries)
  - `report_tab.py` — the desktop "…-AI" tab widget
    (copy briefing → paste into AI → import reply → restore names)
  - `ollama.py` — optional local-model generation
- `ht_prog/` — coordinator programme records (managed list,
  recommendations, transfers); `status.notes(prog)` feeds
  `status_notes=` into reports

## Release procedure (IMPORTANT ordering)

1. `python set_version.py X.Y.Z` — stamps VERSION, ht_version.txt
   (auto-creates the template if absent), installer.iss and
   regenerates `ht_qc/build_info.py` (version + content-hash build
   ids) — build_info is what the exes freeze at build time, so stamp
   BEFORE building
2. Add a `CHANGELOG.md` entry (plain-prose paragraphs, matching
   existing style)
3. `build_installer.bat` — three PyInstaller builds + Inno Setup →
   `installer_output/HTToolkit-X.Y.Z-setup.exe` + `dist_merged/`
   - macOS: `./build_mac.sh` on a Mac → `installer_output/
     HTToolkit-X.Y.Z.pkg` (installs to `/Applications/Horstmann Trust
     Toolkit/`) + `.dmg` (bundled `Install.command` = no-admin
     `~/Applications` install that strips the quarantine flag). Three
     independent `.app` bundles — no `_internal` merge (bundles can't
     share payloads cleanly). CI: `.github/workflows/build-mac.yml`
     builds intel + silicon on tag `v*` → GitHub Release, or manually
     → artifacts; signs + notarises when the `APPLE_*` secrets listed
     in the workflow header are set. Locally: `SIGN_APP`/`SIGN_PKG`
     env vars. Unsigned builds need System Settings → Privacy &
     Security → "Open Anyway". Launcher resolves siblings per-platform
     (`ht_launch/app.py`): `.exe` next to it on Windows,
     `Foo.app/Contents/MacOS/Foo` three levels up on macOS.
4. Optional MSI: `python tools/make_msi.py` — walks
   `dist_merged/HTToolkit`, emits `installer_output/ht_toolkit.wxs`,
   runs `wix build` → `HTToolkit-X.Y.Z.msi`. Needs WiX
   (`dotnet tool install --global wix`; `wix eula accept wix7` once).
   Per-user install into LocalAppData, Start-menu shortcuts for all
   three apps, stable UpgradeCode for MajorUpgrade.

## Tests

`cd open && PYTHONIOENCODING=utf-8 python tests/test_regressions.py`
— ~186 ok() assertions, no pytest needed. On Windows, always set
PYTHONIOENCODING=utf-8 or Unicode output (→ ≥ ·) crashes on cp1252.

## Gotchas learned the hard way

- **Locked dist dirs**: running PedigreeGen.exe / HTToolkit.exe /
  StudbookQC.exe instances lock `dist_onedir`/`dist_merged` — the
  build fails with `PermissionError` mid-PyInstaller. Close app
  windows before rebuilding.
- **Multi-line f-string expressions**: don't split a string literal
  inside an f-string `{...}` across lines — SyntaxError even on 3.14.
- **Long heredocs get truncated** in this environment — append big
  code blocks in smaller `cat >>` chunks or use the write/edit tools.
- **Custom painters**: `MateMatrix.paintEvent` must reset the brush
  after drawing suggestion dots — a leftover navy brush made the axes
  frame fill the whole grid until first click (v1.5.1 fix).
- Qt app offscreen repro: `QT_QPA_PLATFORM=offscreen` env + `QPixmap.
  grabWidget`-style grab of `MainWindow` renders the real UI headless.

## Current state (v1.7.0)

- Guided tours on the real screens: `ht_gen/tour.py` —
  `TourOverlay` (mask-punched hole over the spot widget, floating
  step panel, `_goto` tab jumps, Esc/End to quit; hole stays
  clickable). Steps carry an optional third `spot` key in guides.py;
  resolved via `SPOT` (tour.py — attr names on MainWindow or
  callables). Launch points: `tour:` links atop F1 walkthroughs;
  `start(app, gid)`.

## Earlier (v1.6.1)

- Walkthroughs: `ht_qc/guides.py` is the task list —
  (id, title, steps), steps = (html, symbolic-target, [spot]).
  `ht_qc/helpbrowser._walkthrough_topics()` renders them into the
  F1 help centre's "Walkthroughs" section with `go:<key>` links;
  the dialog is non-modal (`show_help` reuses `parent._help_dlg`)
  and `MainWindow._goto(key)` maps keys to tabs via `_GO_TABS` /
  `_GO_PROG` (eep host `.go(top, leaf)` for Programme screens).
  Keys the host can't reach are suppressed, so only working Go
  links render. New workflow → add a guide + target in guides.py,
  map the key in `_GO_TABS`/`_GO_PROG`.
- Desktop optimiser "Mark as planned pairs" calls
  `mst.set_status(store, id, kind, actor, partner=, reason=)` —
  there is no `mst.set` (was a latent AttributeError crash).

- Mate matrix: fixed initial solid-blue paint bug; navy dots only.

- Mate matrix: fixed initial solid-blue paint bug; navy dots only.
  Exports PNG + CSV; `MX.cb`/`set_cb` Okabe-Ito colourblind palette.
- Mate prospects report (mate report): every living opposite-sex
  animal scored with pros/cons + verdict bands + field-map strip +
  summary; withheld managed animals shown, not dropped.
- Breeding pairs report: `breeding_pairs()` lists every recorded
  sire×dam pair (kinship, offspring, locations, living status,
  still-together flag); report heads with `ht_prog`'s stored
  `paired`/`planned pair` records + `conflicts()` flags.
- Mate survey (`mate_survey`/`survey_report`): one line per living
  sexed animal + "NO USABLE MATE" watchlist — lean `_prospect_counts`
  loop, not full mate_prospects per animal.
- Pair actions: `pair_transfer_email(res, m, f)` → (subject, body);
  "Record pairing" → `mst.set_status(prog, id, "planned pair",
  partner=…)` locks both animals via `excluded_ids`.
- Reports export: HTML/.doc/.txt/.pdf (Qt) + anonymized or
  real-names AI briefing pack; `_RPT_STYLE` print CSS is embedded
  in every report's HTML; "Copy formatted" puts rich HTML on the
  clipboard.
