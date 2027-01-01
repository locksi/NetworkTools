# Milestone 6.5: quality assurance and UI/UX modernisation

Started from commit `158410c` with 379 passing tests.

## Stage 1: quality assurance — complete

| Check | Result |
|---|---|
| `manage.py test` | 379 passed |
| `manage.py check`, `makemigrations --check` | clean |
| Clean environment: `pip install -r requirements-dev.txt` | succeeded (Django 5.2.20, Playwright 1.66.1) |
| Clean environment: `playwright install chromium` | **not verified**: this container's network policy refuses `cdn.playwright.dev` (HTTP 403) |
| Default `chromium.launch()` | verified with the same browser build fetched from `storage.googleapis.com` (Chrome for Testing 161.0.8219.4) into a temporary browsers directory |
| 32-step `browser_acceptance.py` (desktop, tablet, mobile), clean checkout, default launch | all exit 0 |
| Independent suite: 28 labs | 28 passed ([report](e2e/independent/reports/lab_report.md)) |
| Independent suite: 18 modules, 198 questions, locks, persistence | 59 of 59 checks ([report](e2e/independent/reports/academy_report.md)) |
| Independent suite: 14 fault types | 14 of 14 repaired ([report](e2e/independent/reports/fault_report.md)) |

Defects found:

1. *Configure allowed VLANs* rejects a trunk restricted at one end only, which its steps call for but its
   requirement text did not say (and independent mode hides the steps). Fixed: the requirement now says
   "at both ends".

The preinstalled browser in this container is an older build than Playwright 1.66 expects, so a default
launch against `/opt/pw-browsers` fails here; set `CHROMIUM_PATH` or `PLAYWRIGHT_BROWSERS_PATH`.

## Stages 2 and 3: design system and navigation — complete

- Design tokens for colour (light and dark), type, spacing, radius and elevation in `app.css`; primary,
  secondary, ghost and danger buttons; cards, tables, forms, dialogs, tooltips, notices, progress, empty and
  loading states. Reduced-motion preference is honoured.
- Icons: 97 Lucide icons (ISC licence, `icons-LICENSE.txt`) in one local SVG sprite; nothing is fetched.
- Sidebar with the seven groups, expanded, compact and mobile-drawer forms, breadcrumbs, search, theme
  switch, keyboard shortcuts, remembered preferences. All previous URLs are unchanged.
- New pages behind menu entries, each working: Search, Available Assessments, Performance, Settings, Help.
- Decision: the menu is described once in `learning/navigation.py`.
- One test updated: the menu entry "Progress and Analytics" is now "Analytics > Progress".
- Results: 385 tests pass; 32-step browser workflow (desktop) passes; 28 of 28 independent labs pass.
- Still to do in Stage 5: the simulator toolbar still uses solid buttons throughout.

Commits: stage 1 `cd5c465`, stages 2-3 `b9d00b5`.

## Stage 4: dashboard — complete (`af846a7`)

- First screen: Continue learning, Recommended today, mastery, reviews due, labs passed, modules, streak.
- Charts drawn on the server from stored records: study activity (28 days), share of answers correct per
  day, mastery by domain, lab completion, retention. Each has a table or direct values. A line needs two
  study days; a single day is said in words.
- Detailed tables moved to Performance. New learners get a welcome card with three starting actions.
- Weekly study-day goal (migration `learning/0008`), set on Settings.
- The acceptance script's last step now opens Performance for the module table.
- Results: 389 tests; 32-step workflow (desktop) passes.

## Stage 5: simulator workspace — complete

- Top bar with name, save status and grouped tools (File, Edit, Connection, View, Simulation, Panels);
  device library or lab instructions on the left, canvas, tabbed inspector (Properties, Status,
  Shortcuts) on the right, events dock below. The three panel sizes are draggable, keyboard-adjustable
  and remembered.
- Align, distribute, optional auto-arrange (asks first, undoable), minimap, full screen, pinch and wheel
  zoom about the pointer, redrawn device icons, port names inset from devices.
- The engine is unchanged.
- Decision: there is no separate "Analysis" toolbar group; the overlay checkboxes under the canvas and
  the Status tab hold those functions.
- Fixed: the lab panel printed the word "null" when a lab had no difficulty.
- Results: 389 tests; 32-step workflow passes on desktop, tablet and mobile; independent labs 28/28,
  academy 59/59, faults 14/14; `e2e/workspace_checks.py` 19/19.
- Limitation: labels can still meet when devices are placed very close together.

Stage 5 commit: `a899a6c`.

## Stage 6: packet inspector — complete

- Events are a table: sequence, protocol, source, destination, device, interface, VLAN, result,
  explanation, with search and protocol, layer, device, interface and result filters. Up and Down move
  through events; Restart, Back and Step replay them.
- Layer sections fold and stay folded; before/after columns with changed fields highlighted; the list and
  the inspector are split by a draggable, keyboard-adjustable edge.
- Choosing an event marks its device and, where the event used a port, its cable. Events without a port
  (an address decision, learning) mark the device only.
- Addresses no longer wrap in any table: two `overflow-wrap: anywhere` rules were the cause.
- A ping run while ports are listening or learning says the condition is temporary and offers to let 30
  simulated seconds pass; a failure on a settled tree says waiting will not help. An SVI that is down for
  that reason says so (one message in `services/network.py`; forwarding behaviour is unchanged).
- Results: 390 tests; 32-step workflow desktop, tablet, mobile pass; independent labs 28/28, faults
  14/14; workspace checks 28/28. The academy suite was last run at stage 5 (59/59).

Stage 6 commit: `d498ba9`.

## Stage 7: lesson experience — complete

- Module pages follow ten sections: objectives, concept, explore the network, worked example, predict,
  guided practice, independent exercise, knowledge check, explain, summary and scheduled review.
- A side panel shows progress from stored evidence, an estimated study time (reading speed, question set and
  labs; an estimate, not a measurement), prerequisites, labs, assessment and the next recommended module.
- Notes, own explanations, page bookmarks, difficult concepts and revision marks (migration
  `learning/0009`), listed under Study > Notes and Bookmarks. Subnet lessons have the same notes section.
  None of it feeds mastery, and it is locked while an assessment is open.
- Decision: the app does not judge free text; after saving an explanation it offers the key points to
  compare against.
- Decision: previous headings are kept as subheadings. The independent academy suite's heading list was
  updated for the new layout.
- Found and fixed during testing: the concept dropdown made the page scroll sideways on a phone.
- Results: 397 tests; academy suite 59/59; 32-step workflow desktop, tablet and mobile pass.

Stage 7 commit: `e0d09ae`.

## Stage 8: knowledge map — complete

- An SVG dependency graph with pan, wheel and pinch zoom, fit, search, per-domain hiding, branch folding,
  prerequisite highlighting, a marked recommended path, arrow-key movement, and a details panel with
  description, prerequisites, evidence, exercises, labs and next action.
- Eight states derived from stored records (Not started, In progress, Practised at 5 answers, Proficient,
  Mastered, Review required, Locked, Future). Future topics carry no credit.
- A list view with every topic works without scripts and is the default on narrow screens.
- Decision: the map opens zoomed on the recommended topic, because the whole chain fitted to the screen is
  too small to read; **Fit** shows it all.
- Results: 401 tests; workspace and map checks 42/42; 32-step workflow desktop and mobile pass.

Stage 8 commit: `b33272e`.

## Stage 9: lab experience — complete

- The lab panel shows an estimated duration, the devices provided and existing cables, addressing, a
  requirement checklist marked from the latest check, hints, verification and reset, and after a pass a
  completion summary (requirements, incorrect attempts, hints, elapsed time, concepts, what took more than
  one try, revision, next lab).
- Decision: a live checklist is opt-in, only for guided labs, shows no reasons and leaves out questions;
  using it makes the pass count as assisted (migration `simulator/0004`). Independent labs do not have it.
- Elapsed time is wall-clock time from starting the lab to passing it, not time actively working.
- Troubleshooting exercises keep their existing panel.
- Found and fixed before commit: the new panel broke troubleshooting exercises (no device list); the
  acceptance and fault suites caught it.
- Results: 405 tests; independent labs 28/28 and faults 14/14; 32-step workflow desktop, tablet and mobile
  pass.

Stage 9 commit: `3200852`.

## Stage 10: responsive design and accessibility — complete, with limits

- `e2e/accessibility.py`: 30 pages, eight sizes from 360x800 to 2560x1440, light and dark (480 loads). axe-core
  4.14.1 (WCAG 2.0 to 2.2 A and AA rules) at 390x844 and 1440x900; sideways scrolling, off-screen controls
  and wrapped addresses at every size. Result: 0 findings, 1 accepted (below).
- `e2e/keyboard_checks.py`: 17 of 17. Visible focus on six pages; skip link, search, building, cabling,
  addressing and pinging a network, event navigation and the phone menu with the keyboard only.
- Found and fixed: unlabelled difficulty menus, dashboard bars without a role, small lesson-navigation
  targets, two low-contrast colours, scroll areas unreachable by keyboard, splitters without values, button
  names not containing their visible text, and one page 24 px too wide at 360 px.

Outstanding limitations:

- Not tested with a screen reader, and the keyboard testing was scripted, not done by a person.
- The audit covers pages as first loaded, plus the simulator with one lab open; dialogs, open menus and
  mid-simulation states were not all audited.
- Accepted: a cable's accessible name does not repeat the port and VLAN labels drawn beside it.
- The simulator canvas and knowledge-map graph are visual; the status tab, event table and map list view are
  the text alternatives, but building a topology without sight has not been evaluated.
- Colour contrast inside SVG graphics is not checked by axe.
- On phones the simulator shows one side panel at a time.

Stage 10 commit: `c7f2662`.

## Stage 11: performance — complete

`e2e/benchmark.py`: medians of 5 runs in milliseconds, 4 CPUs, Linux, Python 3.13.18, development
server, headless Chromium, no network delay.

| Measure | 10 | 25 | 50 | 100 |
|---|---|---|---|---|
| Open the workspace | 267.6 | 237.6 | 286.9 | 309.6 |
| Select a device | 6.5 | 8.8 | 15.9 | 47.5 |
| Apply a change (save and re-analyse) | 63.1 | 72 | 64.1 | 131 |
| Analysis alone | 1.2 | 3.5 | 13.5 | 48.3 |
| Ping simulation alone | 1.1 | 1.5 | 3.2 | 6.4 |
| Ping to first event in the browser | 119.5 | 164.5 | 136.4 | 300.4 |
| Playback step | 10.9 | 14 | 19.3 | 32.4 |
| Spanning-tree computation alone | 0.1 | 0.2 | 0.5 | 1.2 |
| Watch STP converge (button to result) | 89.3 | 125.3 | 186.3 | 200.3 |
| JavaScript heap, MB | 10.4 | 9.2 | 8.1 | 10.4 |
| Events in the ping | 34 | 60 | 122 | 226 |

- The 10 to 100 device networks are a tree of switches with hosts and a few redundant cables for STP.
- Bottleneck found: analysing the network, which works out a broadcast domain from every addressed interface
  and so grows with the square of the size. Each interface list and link state is now computed once per
  analysis. Analysis alone before the change: 1.6, 5.5, 19.2, 185.3 ms at 10, 25, 50 and 100.
- Database queries per page were counted: at most 54 (dashboard), no per-row growth seen; left unchanged.
- **Supported size: up to 40 devices and 80 cables** (the enforced limits, unchanged). 50 and 100 devices were
  measured with the limits lifted in the benchmark process only; they worked, but that is not a supported size.
- Not measured: slower or mobile hardware, networks with many routers or VLANs, server memory.

Stage 11 commit: `1309625`.

## Stage 12: final validation — complete

Run on the final code (a one-line CSS badge fix came afterwards; the desktop workflow, workspace checks and
unit tests were rerun after it).

| Check | Result |
|---|---|
| `manage.py test` | 405 tests, OK (379 at the start of the milestone) |
| `manage.py check` | no issues |
| `makemigrations --check` | no changes |
| 32-step browser workflow | desktop, tablet, mobile: 32 steps each, no script, server or layout errors |
| Independent laboratories | 28 of 28 |
| Independent academy checks | 59 of 59 |
| Independent troubleshooting | 14 of 14 fault types, 9 scenarios |
| Workspace, packet and map checks | 42 of 42 |
| Keyboard checks | 17 of 17 |
| Accessibility and layout audit | 480 loads, 0 findings, 1 accepted |
| Benchmarks | stage 11 |
| Database upgrade on copies (`e2e/upgrade_check.py`) | two databases, 31 tables each, 287 and 395 rows unchanged, all pages and saved networks open |

One upgrade database was made by running the pre-milestone code (commit `158410c`); the other is a seeded
study database.

Screenshots: `docs/screenshots/milestone-6.5/before/` and `after/` (dashboard with sidebar, academy, lesson,
knowledge map, analytics, lab list, practical lab in the simulator, device configuration, packet inspector,
troubleshooting, dark mode, mobile).

Remaining limitations, beyond those listed under stage 10:

- At 1440x900 the event dock's controls take much of its height; drag the splitter or close the dock.
- The sidebar scrolls at 900 px height, so the last entries start out of view.
- The topology's initial fit can put the outermost devices right at the edge of the canvas.
- Port and VLAN labels can meet when devices are placed very close together.
- The knowledge map opens centred on the recommended topic, leaving empty space above it.
- `playwright install chromium` could not be run in the build environment (download host blocked); browser
  checks used a Chromium build fetched another way.
