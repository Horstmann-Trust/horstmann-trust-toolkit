"""Task-first walkthroughs — rendered by the desktop help centre (F1 →
"Walkthroughs" section).

Each guide is (id, title, steps); each step is (html, target, spot)
where `target` is a symbolic location key — mapped to a main tab /
Programme sub-tab by MainWindow._goto. `spot` is a symbolic element
key — each front-end maps
it to a real control to spotlight during a guided tour (None = dim
everything but the pane, popover centred). Steps may omit `spot`.

Keep steps short and imperative: one action per step, plain English,
no jargon the reader has to decode first.
"""

GUIDES = [
    ("open-studbook", "Open a studbook (and merge extra exports)", [
        ("Click <b>Open studbook / file…</b> (desktop: File → Open "
         "studbook, Ctrl+O) and pick a .zims, .ped, .zip or "
         ".sqcproj file.", None, "open"),
        ("Optionally open a <b>moves</b> or <b>census</b> export "
         "afterwards — it merges into the records you already have "
         "rather than replacing them.", None),
        ("Wait for the kinship matrix to compute (status line shows "
         "\"Done\"). The population-genetics box shows the headline "
         "numbers.", "animals"),
        ("Nothing written here touches ZIMS or your original file — "
         "these tools only read exports.", None),
    ]),
    ("read-matrix", "Read the mate matrix", [
        ("Open the <b>Mate matrix</b> tab — males across, females "
         "down; each cell is that pair's kinship.", "mx", "mx-grid"),
        ("Cell colour = risk band: <b>green</b> recommended "
         "(&lt;0.0625), <b>amber</b> acceptable (0.0625–0.125), "
         "<b>red</b> avoid, empty/blank = withheld or unavailable.",
         None),
        ("A small <b>navy dot</b> in a cell's corner = the draft "
         "engine surfaced that pair for review — a suggestion to "
         "look at, not a decision.", None),
        ("Hover a cell for its reading; <b>click it</b> to open the "
         "full pair report.", None),
        ("Use the location filter, breeding-age and "
         "include-ineligible toggles, and −/+ zoom to fit your "
         "screen. <b>Colourblind palette</b> switches to an "
         "Okabe-Ito ramp.", None, "mx-toolbar"),
        ("<b>Export PNG / CSV</b> save the grid image and every "
         "kinship value for committee papers.", None, "mx-export"),
    ]),
    ("all-mates", "Evaluate every mate for one animal (all-mates "
                  "report)", [
        ("On the <b>Mate matrix</b> tab pick the animal in the "
         "\"All mates for\" dropdown and click <b>All mates "
         "report</b>.", "mx", "mx-any"),
        ("The one-line <b>field map</b> at the top colours every "
         "candidate by tier at a glance.", None),
        ("Read the tiered tables — Recommended, Acceptable, Avoid — "
         "each row lists the reasons <i>for</i> and <i>against</i> "
         "that pairing.", None),
        ("The <b>Withheld</b> table explains candidates removed by "
         "coordinator decisions (paired, hold, do-not-breed…) and "
         "the <b>Unavailable</b> table the non-breedable ones.", None),
        ("The closing <b>summary</b> counts usable mates, names the "
         "best same-location and transfer options, and flags when "
         "there is nothing usable.", None),
        ("Export it: HTML / PDF / markdown buttons, <b>Copy "
         "formatted</b> for Word/email, or the AI-briefing buttons.",
         None),
    ]),
    ("pair-report", "Get a full report on one pair", [
        ("Click any matrix cell (or a row in Breeding suggestions) "
         "to open the pair report.", "mx", "mx-grid"),
        ("Check the verdict line: pair kinship, expected offspring "
         "inbreeding, and the tier the pairing falls in.", None),
        ("Read the reasons and the alternatives — the report lists "
         "better mates for each animal when they exist.", None),
        ("Use the actions at the end: <b>Record pairing</b>, "
         "<b>Transfer email</b>, exports, or AI briefing.", None, "mx-record"),
    ]),
    ("record-pairing", "Record a pairing (paired / planned pair)", [
        ("Easiest: open the pair report and click <b>Record "
         "pairing</b> — it writes a 'planned pair' status naming "
         "both animals.", "mx", "mx-record"),
        ("Or by hand: Programme → Plan → <b>Managed list</b> — enter "
         "the animal, pick 'paired' or 'planned pair', give the "
         "partner ID and a reason, Set.", "prog-managed", "mgmt-form"),
        ("Or in bulk: run the optimised breeding plan and click "
         "<b>Mark as planned pairs</b> to record the whole set at "
         "once.", "suggest", "plan"),
        ("Effect is immediate: <b>both</b> animals are withheld from "
         "every suggestion engine and appear under stored pairings "
         "in the Breeding pairs report.", None),
        ("When the pairing ends, hit <b>clear</b> on its managed-"
         "list row — the animals rejoin suggestion pools and the "
         "audit log keeps the history.", "prog-managed"),
    ]),
    ("existing-pairs", "List existing and historical breeding pairs", [
        ("On the <b>Mate matrix</b> tab click <b>Breeding "
         "pairs</b>.", "mx", "mx-pairs"),
        ("The report opens with the coordinator's <b>stored "
         "pairings</b> (paired / planned pair records) and any "
         "conflicts flagged in red.", None),
        ("Below: every recorded sire × dam pair that produced "
         "offspring — offspring count, latest offspring, each "
         "parent's location and living status, whether they still "
         "live together, and the pair's kinship.", None),
        ("Pairs where a member died or left the population are "
         "listed under <b>Historical</b>.", None),
    ]),
    ("mate-survey", "Survey every animal's mate field (no-mate "
                    "watchlist)", [
        ("On the <b>Mate matrix</b> tab click <b>All-animals "
         "survey</b>.", "mx", "mx-survey"),
        ("The <b>watchlist</b> at the top names animals whose every "
         "candidate is avoid-tier, withheld or unavailable — the "
         "ones the programme currently can't pair.", None),
        ("The table then gives each living animal's verdict counts "
         "and its best usable mate with location.", None),
    ]),
    ("transfer-email", "Draft a transfer-request email", [
        ("Open the pair report for the pairing you want to move "
         "ahead with.", "mx"),
        ("Click <b>Transfer email</b> — it drafts a ready-to-send "
         "message naming the animal to move, the route, the pair "
         "kinship and the assessment.", None, "mx-email"),
        ("Edit the To address / wording and send it yourself — the "
         "app never sends email for you.", None),
    ]),
    ("export-reports", "Export, copy or print a report", [
        ("Every report offers <b>Download HTML</b>, <b>Download "
         "PDF</b> and <b>Download markdown</b>.", None),
        ("<b>Copy formatted</b> puts rich text on the clipboard so "
         "headings and tables paste intact into Word or email.", None),
        ("Reports carry a print stylesheet — printing the HTML "
         "version gives collapsed tables and tidy page breaks.", None),
    ]),
    ("ai-briefing", "Send a report to AI (and get real names back)", [
        ("In any report click <b>AI briefing → clipboard</b> — the "
         "pack is anonymised: locations, names and GANs become "
         "placeholders.", None, "mx-ai"),
        ("Prefer no masking? <b>AI briefing (real names)</b> copies "
         "the same pack unmasked — pick whichever suits where the "
         "reply is going.", None),
        ("Paste the briefing into your AI tool, then copy its whole "
         "reply.", None),
        ("Back in the report, paste the reply into <b>AI reply — "
         "restore names</b> and click Restore — placeholders swap "
         "back even if the AI rewrote them ([INSTITUTION_001], "
         "LOCATION-2, house_1…).", "ai", "mx-restore"),
        ("The reply renders formatted below the box — <b>Copy "
         "formatted</b> or <b>Download restored (.md)</b> takes it "
         "out.", None),
        ("The AI report tab's step 2 does the same restore and also "
         "extracts an action table from the reply.", "ai"),
    ]),
    ("managed-list", "Use the managed list (holds &amp; exclusions)", [
        ("Open Programme → Plan → <b>Managed list</b>.", "prog-managed"),
        ("Choose a status per animal: <b>paired</b> / <b>planned "
         "pair</b> (locks both members out of suggestions), "
         "<b>hold</b>, <b>do not breed</b>, <b>pending transfer</b> "
         "(needs a destination), <b>do not move</b>, <b>excluded</b>.",
         None, "mgmt-form"),
        ("Give partner / institution / reason — every row keeps who "
         "set it and when; 'until' dates expire automatically.", None),
        ("Managed animals show as <b>withheld</b> in mate reports "
         "and leave every suggestion engine; contradictions (paired "
         "but also do-not-breed, partner promised twice) are flagged "
         "as conflicts.", None),
    ]),
    ("annual-cycle", "Run the annual programme cycle", [
        ("Open the <b>Programme</b> tab — the Today pane's "
         "\"This year's loop\" checklist shows where you are.", "prog", "prog-nav"),
        ("Work the loop in order: Setup → refresh studbook → "
         "recommendations → packs to collections → reconcile "
         "returns → record outcomes → export the review pack.", None),
        ("Each loop row shows its state from recorded data and an "
         "<b>Open ›</b> button that jumps to the screen that does "
         "it.", "prog", "prog-nav"),
        ("Recommendations live under Plan, collection sheets and "
         "packs under Collections, outcomes under Record, the cycle "
         "calendar and review pack under Year.", "prog-recs"),
    ]),
    ("breeding-plan", "Optimise a breeding plan", [
        ("Open <b>Breeding suggestions</b> → Optimize.", "suggest", "plan"),
        ("Set the target number of pairs, max matings per animal, "
         "fertile-only and the transfer penalty (how strongly to "
         "prefer same-location pairs).", None),
        ("Review the proposed table — kinship, offspring MK, "
         "locations, transfer flags.", None),
        ("Then either <b>Mark as planned pairs</b> (records them on "
         "the managed list) or <b>Create draft recommendations</b> "
         "(starts the committee workflow).", "prog-recs", "plan-mark"),
    ]),
    ("project", "Save and reopen a session (.sqcproj)", [
        ("File → <b>Save project</b> (Ctrl+S).", None),
        ("A .sqcproj bundles the studbook, every merged auxiliary "
         "file and the project settings into one file.", None),
        ("Reopen it later (Open studbook / file…) — your edited "
         "records are restored exactly; analyses recompute from "
         "them.", None),
    ]),
    ("population-tabs", "Understand founders, projection and "
                        "what-if", [
        ("<b>Founders</b> — each founder's contribution and how much "
         "of it survives in the living pool.", "founders"),
        ("<b>GD projection</b> — a stochastic forecast of population "
         "size and gene diversity; threshold crossings also surface "
         "as Programme alarms.", "proj"),
        ("<b>What-if</b> — try hypothetical pairings/scenarios "
         "before committing them.", "whatif"),
        ("<b>Demographics</b>, <b>Charts</b> and <b>3D map</b> give "
         "the census and family-structure views.", "demo"),
    ]),
    ("fix-data", "Fix data problems before trusting the genetics", [
        ("Check the <b>Anomaly flags</b> tab — record-level errors "
         "(impossible dates, parent conflicts) are listed there.", "flags"),
        ("Blocking errors (duplicate IDs, pedigree cycles) stop "
         "actionable recommendations entirely — inspection views "
         "still work.", None),
        ("Fix in StudbookQC or ZIMS, re-export, reload — the kinship "
         "matrix is only as good as the recorded pedigree.", None),
    ]),
]
