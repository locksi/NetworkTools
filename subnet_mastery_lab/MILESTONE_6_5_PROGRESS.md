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
