"""Help & support centre shared by StudbookQC and PedigreeGen.

A searchable topic browser: left pane lists sections and topics,
right pane renders friendly plain-English HTML. Content is written
task-first ("how do I…") rather than as a reference manual.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QTextBrowser,
                               QVBoxLayout, QSplitter)

# Each topic: (section, title, html). Sections group the list.
COMMON_TOPICS = [
    ("Getting started", "Opening a studbook", """
<h2>Opening a studbook</h2>
<p>Both apps read the same exports:</p>
<ul>
<li><b>.zims</b> — ZIMS for Studbooks export (the usual one)</li>
<li><b>.ped</b> — PM2000 / PopLink pedigree file</li>
<li><b>.zip</b> — a bundle of ZIMS exports (studbook + moves +
census); the app unpacks and merges them</li>
<li><b>.csv / .txt</b> — legacy or hand-made tables with the
standard columns</li>
</ul>
<p>Use <b>File → Open studbook…</b> (Ctrl+O) or the big button on the
toolbar. After loading a studbook you can also open a
<b>moves</b> or <b>census</b> export and it will be merged into the
records you already have.</p>
<p><b>Tip:</b> nothing you do here changes ZIMS itself — these apps
only ever read your export files. Fixes and analyses are for you;
corrections still get entered in ZIMS or PMx by a keeper.</p>
"""),
    ("Getting started", "The AI report tab", """
<h2>The AI report tab</h2>
<p>Both apps include an AI tab that turns your results into a
plain-language briefing for keepers and collection managers.</p>
<ul>
<li><b>Generate briefing</b> writes a readable summary of the
population — metrics, risks, and recommended actions.</li>
<li><b>Paste an existing report</b> into the report box to have it
parsed into an <b>action table</b>: who needs contacting, about
what, which animals and institutions are involved.</li>
<li>Each action row gets a <b>Draft email</b> button that builds a
mail draft to the right institution — preview first, the To
address stays editable, and you can include GANs.</li>
</ul>
<h3>Privacy</h3>
<p>If you point the app at an external AI service instead of a local
Ollama, turn on <b>anonymisation</b>: institution names, GANs, local
IDs and species names are replaced with pseudonyms before anything
leaves the machine.</p>
<h3>No AI installed?</h3>
<p>Everything else works without it — the AI tab is a convenience,
not a requirement.</p>
"""),
    ("FAQ", "Common questions", """
<h2>Frequently asked questions</h2>
<h3>Will this change my studbook data?</h3>
<p>No. The apps read your export and produce analysis, fixes and
emails — they never write back to ZIMS or PMx. StudbookQC can save
a cleaned <i>copy</i> of your file; the original is untouched.</p>
<h3>Why do my numbers differ slightly from PMx?</h3>
<p>Usually one of: candidate (MULT) parents handled probabilistically,
unknown-parent records treated as founders, or dead animals included
in a population PMx filtered differently. The math is the same
method; the inputs are where small differences creep in.</p>
<h3>Is it free? Does it need internet?</h3>
<p>Free, and everything except the optional AI report runs fully
offline — useful when you're on zoo wifi or none at all.</p>
<h3>Can I trust it for the official EEP plan?</h3>
<p>Use it to find problems, understand the genetics and draft your
recommendations — but the authoritative numbers for a published
breeding plan should still come from PMx itself.</p>
"""),
    ("Support", "Getting help & reporting bugs", """
<h2>Getting help</h2>
<ul>
<li><b>Tooltips</b> — hover over any column header, metric or button;
almost everything explains itself.</li>
<li><b>Reading columns</b> — most tables include a plain-English
column (MK reading, Recommendation, Reading) next to the numbers.</li>
<li><b>Chart guides</b> — the "What do these mean?" buttons explain
what healthy and warning patterns look like.</li>
</ul>
<h3>Found a bug?</h3>
<p>Report it with:</p>
<ul>
<li>what you clicked and what you expected,</li>
<li>the studbook file (or a cut-down copy that still shows the
problem — check you're comfortable sharing it),</li>
<li>any error text — run the app and copy the status-bar or console
message.</li>
</ul>
<p><b>Feature requests are welcome</b> — these tools were built
around real EEP workflows, so if something's missing that would
save you time, ask.</p>
<h3>Credits</h3>
<p>PMx is © Species Conservation Toolkit Initiative. These are
independent companion tools — they read the same exports and use
the same published methods, but are not affiliated with or endorsed
by the PMx team.</p>
"""),
]

QC_TOPICS = [
    ("Getting started", "What StudbookQC does", """
<h2>Welcome to Studbook QC</h2>
<p>This app answers one question: <b>"is this studbook clean enough
to analyse — and if not, what's wrong and who do I tell?"</b></p>
<p>The usual workflow, left to right across the tabs:</p>
<ol>
<li><b>Validate</b> — run the checks, see every problem grouped by
type and by institution.</li>
<li><b>Clean</b> — apply safe automatic fixes (or preview them
first).</li>
<li><b>Zoo queries</b> — turn the remaining problems into ready-made
emails to each holding institution.</li>
<li><b>Diff exports / Convert</b> — compare two exports or convert
between formats.</li>
</ol>
<p>Every check follows PMx's own import rules, so "clean" here means
"PMx won't complain".</p>
"""),
    ("Tab guide", "Validate — the checks", """
<h2>Validate tab</h2>
<p><b>Run checks</b> scans every record against PMx's data rules:
dates, sexes, parent references, IDs, locations and more.</p>
<h3>The two tables</h3>
<ul>
<li><b>Issues</b> — one row per problem found, colour-coded by
severity (red = error, amber = warning, blue = info). Click an issue
to jump to that animal's record.</li>
<li><b>Records</b> — the studbook itself, filtered to show whatever
cohort you asked about.</li>
</ul>
<h3>Data quality metrics are clickable</h3>
<p>Every metric in the Data quality box is a live filter — click
<i>Missing Local ID</i> and the Records table shows exactly those
birds. Completeness metrics (known-sex, pedigree depth) show the
<b>gap cohort</b> — the birds that DON'T meet the standard, since
those are the ones needing work. Click <i>show all</i> to reset.</p>
<h3>Age filters</h3>
<p>The Min parent age / Max living age spinners each have a
<b>Show</b> button — list every animal violating that threshold
(a parent younger than the stated age, or a living animal older
than the maximum).</p>
<h3>Handy tricks</h3>
<ul>
<li><b>Right-click a GAN</b> to copy it; right-click any other cell
for that column's value plus the row's GAN.</li>
<li><b>Graph: by check / by institution</b> — modal bar charts of
where the problems cluster.</li>
</ul>
"""),
    ("Tab guide", "Clean — safe fixes", """
<h2>Clean tab</h2>
<p>Applies automatic, reversible fixes to a <b>copy</b> of the
studbook — things like normalising date formats, filling derivable
fields, and flagging impossible dates. Preview what each fix would
change before applying it, then save the cleaned file for import
into PMx.</p>
<p>Nothing here edits your original export or your ZIMS records —
the output is a new file you choose where to save.</p>
"""),
    ("Tab guide", "Zoo queries — emailing holders", """
<h2>Zoo queries tab</h2>
<p>Groups every validation issue <b>by holding institution</b> and
drafts one readable email per zoo — plain-language explanations of
what's wrong with each record and what you're asking them to check.</p>
<ul>
<li><b>Preview</b> the draft before your mail program opens.</li>
<li>The <b>To</b> address is always editable.</li>
<li><b>Include GANs</b> — a checkbox adds each animal's GAN to the
email so holders can find the exact record in their system.</li>
<li><b>Copy email</b> puts the whole draft on the clipboard if you'd
rather paste it yourself.</li>
</ul>
"""),
    ("Tab guide", "Diff & Convert", """
<h2>Diff exports</h2>
<p>Load two exports of the same studbook and see exactly what
changed between them — added, removed and modified records. Useful
for "what did the last update actually change?"</p>
<h2>Convert</h2>
<p>Translate between studbook formats — e.g. write a .ped from a
.zims export for tools that only read PM2000 files.</p>
"""),
    ("Reference", "Check glossary", """
<h2>What the checks mean</h2>
<table border="0" cellpadding="4">
<tr><td><b>Missing / duplicate ID</b></td><td>a record with no
studbook ID, or an ID that appears twice</td></tr>
<tr><td><b>Bad date</b></td><td>a date that isn't real or is in the
future</td></tr>
<tr><td><b>Parent before birth</b></td><td>a parent recorded as
born after its offspring</td></tr>
<tr><td><b>Min parent age</b></td><td>a parent implausibly young
when the offspring was born</td></tr>
<tr><td><b>Max living age</b></td><td>a living animal older than
the credible maximum for the species</td></tr>
<tr><td><b>Unknown sex</b></td><td>sex not recorded — blocks
mate suggestions and skews the pyramid</td></tr>
<tr><td><b>Pseudo-record</b></td><td>a MULT/GROUP construct — not a
real animal; excluded from animal-level counts</td></tr>
</table>
<p>Severity: <b>error</b> = PMx will reject or mis-read it;
<b>warning</b> = probably wrong, verify; <b>info</b> = worth a look.</p>
"""),
]

GEN_TOPICS = [
    ("Getting started", "What PedigreeGen does", """
<h2>Welcome to Pedigree Genetics</h2>
<p>This app answers: <b>"what does this studbook's pedigree actually
mean for the population — and what should we do about it?"</b></p>
<p>It computes the same genetics PMx does — kinship, inbreeding (F),
mean kinship (MK), founder contributions, gene diversity — and then
goes further: breeding recommendations, a mate-selection matrix,
what-if scenarios, demographics, and plain-English explanations of
every number.</p>
<p>The tabs run roughly left-to-right from <i>understanding</i>
(animals, founders, charts, 3D map) to <i>deciding</i> (breeding
suggestions, mate matrix, what-if) to <i>reporting</i> (AI report).</p>
"""),
    ("Genetics primer", "The numbers, in plain English", """
<h2>Genetics primer</h2>
<h3>Inbreeding — F</h3>
<p>The probability that the two gene copies an animal carries came
from the same ancestor — i.e. how related its parents were.
<b>0</b> = unrelated parents · <b>0.125</b> = half-sib parents ·
<b>0.25</b> = full-sib or parent-offspring. Higher F raises the
chance of recessive problems; aim to keep the living mean low.</p>
<h3>Mean kinship — MK</h3>
<p>How related an animal is to the living population on average —
how common its ancestry already is. <b>Low MK</b> = under-represented
lineage = priority breeder; <b>high MK</b> = its genes are already
everywhere.</p>
<h3>Kinship of a pair</h3>
<p>How related two specific animals are — and it equals the expected
F of any offspring they'd produce. That's why the mate matrix
colours it red when it's high.</p>
<h3>Gene diversity — GD%</h3>
<p>How much of the founders' original diversity survives in the
living population. 100% is impossible (some is always lost); the
goal is to lose it as slowly as possible.</p>
<h3>Effective size — Ne</h3>
<p>The size of an "ideal" population that would lose diversity at
the same rate yours does. Always smaller than the census size —
skewed sexes and uneven breeding shrink it.</p>
<h3>Founder genome equivalents — FGE</h3>
<p>The number of equally-represented founders that would produce
the same diversity. FGE much smaller than the founder count means
a few founders dominate.</p>
"""),
    ("Tab guide", "Animals (F & MK)", """
<h2>Animals tab</h2>
<p>Every animal with its inbreeding coefficient and mean kinship.
Rows shaded <b>amber</b> at F ≥ 0.125 (half-sib parents) and
<b>red</b> at F ≥ 0.25. The <b>MK reading</b> column says in words
what each value means: under-represented, average, or
over-represented.</p>
<p>The "Living only" checkbox restricts the table to the current
population — the cohort breeding recommendations draw from.</p>
"""),
    ("Tab guide", "Breeding suggestions", """
<h2>Breeding suggestions tab</h2>
<p>The top-ranked male × female pairings, scored by pair kinship
(expected offspring F) then offspring's expected MK — with a bonus
for <b>proven pairs</b> that already have offspring on record, so
reproductive track record counts as well as pedigree math.</p>
<h3>Columns</h3>
<ul>
<li><b>Prior offspring</b> — green-tinted when the pair has bred
before; hover for the explanation.</li>
<li><b>Recommendation</b> — the full story: rating, relatedness
level, under/over-represented parents, inbred parents, proven-pair
notes, and whether a transfer is needed.</li>
</ul>
<h3>Filters</h3>
<ul>
<li><b>Breeding-age only</b> — both parents inside the empirical
breeding window (derived from this studbook's own history).</li>
<li><b>Same institution only</b> — no-transfer pairings.</li>
</ul>
"""),
    ("Tab guide", "Mate matrix", """
<h2>Mate matrix tab</h2>
<p>A colour map of <i>every</i> possible living male × female
pairing — PMx's MateRx view. Cell colour = pair kinship =
expected offspring inbreeding:</p>
<ul>
<li><b>Green</b> — recommended (&lt;0.0625)</li>
<li><b>Amber</b> — acceptable (&lt;0.125)</li>
<li><b>Orange/red</b> — avoid, inbred offspring (≥0.125)</li>
</ul>
<p><b>Hover</b> a cell for the pair's details; <b>click</b> it to
select — the whole row and column highlight so you can trace every
option for either bird. Ctrl+wheel or the buttons zoom; the
location dropdown and breeding-age filter narrow the field.</p>
"""),
    ("Tab guide", "Founders & GD projection", """
<h2>Founders tab</h2>
<p>Each founder's share of the living gene pool, with a reading
(dominant / major / moderate / minor). Watch for a few founders
carrying most of the pool — and pseudo-founders (unknown-parent
records) dominating, which can hide a data problem.</p>
<h2>GD projection tab</h2>
<p>How gene diversity will decay under drift at the current
effective size — and at double it, showing what recruiting more
breeders buys. The Reading column translates each year's value:
healthy → urgent.</p>
"""),
    ("Tab guide", "What-if scenarios", """
<h2>What-if tab</h2>
<p>Test decisions <i>before</i> you make them:</p>
<ul>
<li><b>Remove animals</b> — death, transfer out, or contraception;
see what the pool loses.</li>
<li><b>Add offspring</b> — pick a sire × dam and add hypothetical
chicks; they enter the pool weighted by the studbook's own
survival-to-breeding-age rate, so a maybe-dies chick moves the
numbers less.</li>
</ul>
<p>Run the scenario and compare pool size, GD%, founder genome
equivalents, mean F and mean MK — the Δ column shades green for
improvement, red for harm.</p>
"""),
    ("Tab guide", "Demographics & gene drop", """
<h2>Demographics tab</h2>
<p>Births, deaths and estimated living population per year, plus
generation time and recent growth rate λ (&gt;1 growing, &lt;1
declining). The census trend chart shows the whole history.</p>
<h3>Gene-drop simulation</h3>
<p>A Monte Carlo run of Mendelian segregation: each founder starts
with two unique alleles, descendants inherit one copy per parent at
random, and after ~200 runs you see which founder lineages still
reach the living pool — and which are at risk of disappearing even
though descendants survive.</p>
"""),
    ("Tab guide", "3D map & family tree", """
<h2>3D map tab</h2>
<p>The whole pedigree as a rotatable spider web — founders on the
top ring, each generation fanning out below.</p>
<ul>
<li><b>Drag</b> rotates, <b>wheel</b> zooms, <b>right-drag</b> pans.</li>
<li><b>Click a node</b> (or Find ID) — ancestors glow amber,
descendants cyan, the bird itself red; everything unrelated dims.</li>
<li><b>Relatives only</b> hides all but the family web.</li>
<li><b>Filters</b> — location, sex, living-only, all combinable.</li>
<li><b>Family tree</b> — opens the classic pedigree card for the
selected bird (ancestors + descendants, zoomable).</li>
<li>Clicking a <b>founder</b> expands the top ring so crowded
founders spread apart; any other selection collapses it.</li>
</ul>
<p>Colours: blue/pink/grey by sex · washed-out = dead · large =
founder · parent links tinted blue (sire) and pink (dam). The legend
lives in the bottom-left corner.</p>
"""),
    ("Tab guide", "Charts & anomaly flags", """
<h2>Charts tab</h2>
<p>Three distributions — F, MK, and the age–sex pyramid — each
opened modally by its button, plus a <b>"What do these mean?"</b>
guide explaining healthy vs warning shapes for all three.</p>
<h2>Anomaly flags tab</h2>
<p>Genetics-driven red flags: extreme inbreeding (likely pedigree
loops), high F, and founders contributing suspiciously large shares
(possible mislinked records). Each row shows the bird's location and
GAN so you can raise it with the holder.</p>
"""),
    ("FAQ", "PedigreeGen questions", """
<h2>PedigreeGen FAQ</h2>
<h3>Why does a proven pair rank above a genetically-identical one?</h3>
<p>Because a pair that has actually produced offspring is worth
more than a paper-perfect pairing between birds that may never
breed. Proven pairs get a small bonus — but it's capped, so an
inbred pair never outranks a clean one on history alone.</p>
<h3>Why is a parent shown as "not in book" in the family tree?</h3>
<p>Its ID is recorded on the offspring's record but there's no
animal record for it in this export — often a bird held elsewhere
or a historical animal. The pedigree still shows the link.</p>
<h3>Are the what-if offspring predictions certain?</h3>
<p>They're pedigree-expected values: the chick gets half of each
parent's founder contribution, weighted by the book's own
survival-to-breeding rate. It answers "what does this pairing do
to GD" correctly — it doesn't model litter size or timing.</p>
<h3>Why might my numbers differ a little from PMx?</h3>
<p>Candidate (MULT) parents are handled probabilistically, and
unknown-parent records count as founders — the same conventions
PMx publishes, but settings and record filters can differ. For
published plans, confirm headline figures in PMx itself.</p>
"""),
    ("Working with files", "Projects vs flat exports", """
<h2>Saving a project (.sqcproj)</h2>
<p>A project is the <b>complete preservation route</b>: it stores a
<b>working snapshot</b> of your edited records (what you see on
screen is what reopens), the <b>original source files archived
untouched</b> for provenance, and any merged auxiliary files
(census, moves/demographic events).</p>
<p>It does <b>not</b> store edit history, analysis results or AI
placeholder state — those are rebuilt when you reopen.</p>
<p>Projects saved by this version won't open correctly in older
releases of the app.</p>
<h2>Flat exports (.zims / .ped)</h2>
<p>A cleaned <b>.zims</b> carries every record-level field —
including merged per-animal context (LTF flags, date-estimate
fields, birth types) — but <b>not</b> dataset-level inputs like the
census series or the raw event files. A <b>.ped</b> is narrower
still: pedigree fields, candidate-parent definitions and the
analysis date only. For anything you need to reopen with full
context, save a project instead.</p>
"""),
]


def _walkthrough_topics(app_name: str, gokeys):
    """Render ht_qc.guides as ('Walkthroughs', title, html) topics —
    PedigreeGen workflows only. Steps carrying a location key get a
    'go:' link the dialog turns into a real tab jump — only emitted
    for keys the host says it can navigate to."""
    if not app_name.startswith("Pedigree"):
        return []
    try:
        from .guides import GUIDES
    except ImportError:
        return []
    out = []
    for gid, title, steps in GUIDES:
        lis = []
        for s in steps:
            text, target = s[0], s[1]
            go = (f' &nbsp;<a href="go:{target}">Go&nbsp;→</a>'
                  if target and (gokeys is None or target in gokeys)
                  else "")
            lis.append(f"<li>{text}{go}</li>")
        html = (f"<h2>{title}</h2>"
                f'<p><a href="tour:{gid}">▶ Guided tour — walk me '
                f'through it on screen</a></p>'
                f"<ol>{''.join(lis)}</ol>"
                "<p><i>'Go →' jumps straight to the screen the step "
                "talks about. 'Guided tour' dims the app and walks "
                "you through the actual controls step by step.</i></p>")
        out.append(("Walkthroughs", title, html))
    return out


class HelpDialog(QDialog):
    """Searchable topic browser — shared by both apps."""

    def __init__(self, app_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Help & support — {app_name}")
        self.resize(900, 640)
        lay = QVBoxLayout(self)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search help topics…")
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)

        split = QSplitter(Qt.Horizontal)
        self.listw = QListWidget()
        self.listw.setMaximumWidth(260)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.anchorClicked.connect(self._anchor)
        split.addWidget(self.listw)
        split.addWidget(self.browser)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        topics = (_walkthrough_topics(
                      app_name, getattr(parent, "_GO_KEYS", None))
                  + (QC_TOPICS if app_name.startswith("Studbook")
                     else GEN_TOPICS) + COMMON_TOPICS)
        self._topics = []
        last_sec = None
        for sec, title, html in topics:
            if sec != last_sec:
                hdr = QListWidgetItem(sec.upper())
                hdr.setFlags(Qt.NoItemFlags)
                f = hdr.font(); f.setBold(True)
                hdr.setFont(f)
                self.listw.addItem(hdr)
                last_sec = sec
            it = QListWidgetItem("  " + title)
            self.listw.addItem(it)
            self._topics.append((it, title, html))
        self.listw.currentItemChanged.connect(self._show)
        if self._topics:
            self.listw.setCurrentItem(self._topics[0][0])

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _show(self, cur, _prev):
        for it, _t, html in self._topics:
            if it is cur:
                self.browser.setHtml(html)
                return

    def _anchor(self, url):
        """'go:<key>' links in walkthroughs jump to the real screen —
        the parent window supplies _goto(key)."""
        key = url.toString()
        if key.startswith("go:"):
            goto = getattr(self.parent(), "_goto", None)
            if goto is not None:
                goto(key[3:])
            return
        if key.startswith("tour:"):
            start = getattr(self.parent(), "start_tour", None)
            if start is not None:
                start(key[5:])
            return
        self.browser.setSource(url)

    def _filter(self, text):
        t = text.strip().lower()
        for it, title, html in self._topics:
            hit = (not t) or t in title.lower() or t in html.lower()
            it.setHidden(not hit)


def show_help(app_name: str, parent=None):
    """Non-modal — a walkthrough stays open beside the app while you
    work through its steps. Reopening raises the same dialog."""
    dlg = getattr(parent, "_help_dlg", None)
    if dlg is None:
        dlg = HelpDialog(app_name, parent)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        if parent is not None:
            parent._help_dlg = dlg
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
