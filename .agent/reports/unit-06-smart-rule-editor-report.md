# Phase report — unit-06-smart-rule-editor

UNIT 06 (smart-rule-editor): COMPLETE (merged-pending: branch built, gates green, PR pending)

Run mode: attended pipeline continuation (user authorized the established
flow; session resumed post-reboot via the backlog resume playbook). Build
steps delegated to fresh-context subagents (serial, invariant 1);
orchestrator owned contracts, integration fixes, gate re-runs, and this
report. `workflow: tdd` honoured: steps 1–2 wrote their suites FIRST and
record red runs.

GO/NO-GO CHECK
  What it was: unit-06's 13 completion criteria (rule model, catalog
    cache, editor dialog, wiring, smart create/edit/membership journeys,
    catalog-as-source, smart read-only) observed via vitest + Playwright
    against the real stack, both Ingress shapes.
  Did you run it: YES — all seven gates re-run by the orchestrator (GATES);
    criteria mapped in OBSERVED.
  What you observed: see OBSERVED.

OBSERVED — actions and results (per step; orchestrator re-ran every gate)
  S1 rules.ts/catalog.ts (vitest, 76 tests, TDD red→green):
    serialize — nested root ALL → [group ANY → [leaf, leaf], leaf] deep-equals
    the D1 shape, key sets asserted, ids nowhere, limit/sort omitted when
    null, root-only; clientValidate table vs the fixture catalog — depth-6
    leaf / 21-child group / 51 leaves / limit 0 & 10001 & 10.5 /
    limit-without-sort / rating 101 & −1 & '90' & true / count −1 / bad op
    / unknown field / whitespace text / non-ISO date each name the offending
    node id (valid tree + exactly-depth-5 → []); 422 mapping — the captured
    `{"field":"title","op":"badop","value":"x"}` → true + right leaf in a
    multi-node tree, group-shaped input → its group, non-node inputs →
    false/null, first-match-wins; localDateTimeToUtcIso — midnight/noon/
    seconds/2 DST-adjacent cases match the ISO regex + getTime() roundtrip;
    catalog cache — two consumers ONE fetch (toBe same object), failure not
    cached + retry refetches, reset forces refetch; tree ops on deep-frozen
    inputs leave pre-captured snapshots deep-equal. Fixture mechanically
    diffed vs live `rule_fields_catalog()` → VERBATIM MATCH.
  S2 RuleEditorDialog (vitest, 19 tests, TDD red→green): field Select
    options === fixture's 11 fields; rating → exactly 6 numeric ops,
    provider → exactly `=`, date_added → exactly the 4 date ops (no
    global-list leakage); Add group disabled at depth 5 (parent still
    enabled), Add condition at 20 children (root's still enabled) / 50
    leaves; limit-without-sort inline issue + summary bar → sort set →
    gone; ALL→ANY→ALL preserves children (3-save body deep-equality, 422s
    keeping the modal open); 422 — captured entry whose `input` deep-equals
    a leaf → exactly one role=alert under that node, msg once, other node
    silent, modal open, ONE PATCH; non-node-only body → Snackbar only, zero
    node alerts; create 201 → PLAYLISTS_CHANGED_EVENT + onSaved(9) + body
    `{"name":…,"is_smart":true,"rules":{…no ids…}}`; edit PATCH body keys
    === ["rules"]; Cancel → onClose zero requests; edit preload renders
    stored rules (no blank leaf, group logic selected, limit/sort shown);
    catalog 502 → Alert + Retry refetches. deserializeRules roundtrip
    (serialize∘deserialize identity) pinned in rules.test.ts.
  S3 wiring + e2e (vitest 218 total; e2e 32 passed, fresh AND reused
    server):
    Criterion 9: seed A–D via ONE static POST → star clicks (PUT
    {"rating":90}/{"rating":40}) → Smart New → editor → Save → captured
    ONE POST `{"name":…,"is_smart":true,"rules":{"logic":"ALL",
    "conditions":[{"field":"rating","op":">=","value":60}],"limit":10,
    "sort":{"field":"rating","direction":"desc"}}}` → 201 → drawer Smart
    entry "1 track" → items view exactly ['Smart A'].
    Criterion 10: rate C 80 → navigate-away-and-back (real document reload)
    → ['Smart A','Smart C'] (sort desc observed); rate A 10 → re-open →
    ['Smart C'] — rating-driven membership observed at the UI level.
    Criterion 11: editor field Select options compared against the LIVE
    GET /playlists/rule-fields (11, last_skipped present, mb_track_id
    absent); limit input min/max = live bounds 1/10000.
    Criterion 12: Edit rules → ONE GET detail → editor preloaded (60/
    limit/sort visible) → value 20 → captured ONE PATCH `{"rules":…20…}`
    → 200 → items ['Smart C','Smart B'] (A=10 excluded, desc observed);
    smart rows: `item actions` count 0, right-click menu has BOTH D6
    actions. Drawer: no double-dispatch (exactly one extra list GET after
    an edit save).

NOT VERIFIED
  - Real MA (standalone mock in e2e — invariant 18); container checks
    (none in this unit; standing manual item).
  - Editor behaviour under exotic timezones beyond the environment tz
    (date conversion pinned via getTime() roundtrip, not fixed offsets).

DEVIATIONS
  - U5's review-round-1 `allowAddTo={!isSmart}` gate REVERSED (orchestrator
    decision recorded in S3 + invariant 29): U6 criterion 12 is normative —
    smart rows keep both context-menu actions; read-only governs the
    item-actions menu + readOnly stars only. Prop deleted; PlaylistView
    line dropped; the U5 pin test removed.
  - S3 (forced, disclosed): three gate-forcing assertion updates outside
    its owned list — `App.test.tsx` + `e2e/app-shell.spec.ts` ("new smart
    playlist" toBeDisabled→toBeEnabled) and `e2e/playlists.spec.ts`
    (disabled+tooltip "Rule editor lands in unit-06" block → enabled);
    each is the direct falsification of the mandated placeholder removal.
  - S3: smart-seed ids shape-INDEPENDENT (per-shape ids created two
    'Smart A' rows on the shared DB, breaking exact-title filters);
    `seedTracks` also zeros the two stable Rating Probe rows (library.
    spec's) — smart rules span the whole `tracks` table, foreign rated
    rows would otherwise leak into "Top Rated" (same re-seed-for-
    determinism convention library.spec documents; invariant 29 WHY).
  - S3: `openFromDrawer` uses goto + RELOAD — same-hash re-goto is a
    same-document navigation and the drawer never refetches on hashchange,
    so the server-truth observation needs a real reload.
  - S1: whole-root bound issues carry nodeId 'root' (RootRules has no id);
    findNodeByPayload never matches the root; date validation stricter than
    backend `_ISO_8601` (bare YYYY-MM-DD rejected client-side) — preflight
    strictness is allowed (D5: backend 422 stays the authority).
  - S2: clientValidate issues render as plain error Typography (not
    role=alert) to keep role=alert exclusive to 422 highlights; field/op
    leaf patches are in-component immutable (no step-1 op for them).
  - S1 disclosed: one self-corrected test expectation during the TDD cycle
    (removeCondition sibling expectation); S2: save-helper re-enable wait
    for MUI pointer-events:none. Both implementation-correct, test-wrong.

GATES (orchestrator's own final verbatim runs)
  cd backend && uv run pytest -q:             546 passed, 3 skipped (unchanged — backend untouched this unit; reviewer re-verifies)
  cd backend && uv run ruff check .:          All checks passed! (unchanged)
  cd backend && uv run ruff format --check .: 67 files already formatted (unchanged)
  cd frontend && npm run test:unit:           Test Files 18 passed; Tests 218 passed
  cd frontend && npm run lint:                eslint . — clean
  cd frontend && npm run build:               tsc -b && vite build ✓ (chunk-size advisory)
  cd frontend && npm run test:e2e:            32 passed (44.7s) then 32 passed (45.2s) — fresh + reused server, both shapes, workers:1

UNKNOWN
  - none (the criterion-11/12 cross-spec rating-pollution risk was found
    and handled by deterministic zeroing before first green).

ASSUMPTIONS (consolidated, key ones)
  - Depth counting mirrors backend `_parse_node` (root = depth 1); issues
    attributed to the node AT the offending depth, subtree not cascaded.
  - createLeaf seeds catalog.fields[0] + first operator (the criterion-9
    journey relies on catalog order — asserted live in criterion 11).
  - Dialog is the sole PLAYLISTS_CHANGED_EVENT publisher on rule save;
    drawer never double-dispatches (pinned).
  - Date leaves store canonical ISO; the local display string is dialog
    state keyed per node.
  - Sort direction before a field seeds sort_fields[0], default asc.

BLOCKERS
  - None touched (B1/B2 unrelated; not re-reported).

## Steps
  S1 rule model + catalog (delegated, TDD): 4046ee4 — criteria 1–6.
  S2 RuleEditorDialog (delegated, TDD): 78fe2aa — criteria 7–8.
  S3 wiring + smart e2e (delegated, incl. the criterion-12 reversal):
    743db5f — criteria 9–12 (+ three forced assertion updates, disclosed).
