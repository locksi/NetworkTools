# Milestone 7 progress: device command lines, RSTP, EtherChannel and practical competency

Working record for Milestone 7. It is written to be enough to resume from on its own.

- Branch: `claude/keen-hypatia-1ojsxn` (push here only; no pull request unless asked).
- Baseline: `092456f`, 405 unit tests passing (71 s), 28 labs, 18 modules, 198 questions, 14 fault types.
- App directory: `subnet_mastery_lab/`. There is no CLAUDE.md.

## Resume instructions

1. `git log --oneline | head` and compare with "Commits" below; read "Agents" and "Status".
2. Agent work lives in git worktrees (`git worktree list`). Commits there are not on the branch until merged.
3. Run the unit suite: `python manage.py test --parallel 4`.
4. Continue with the first unchecked item under "Status".

Not in scope: DHCP, DNS, NAT, OSPF, IPv6, ACLs, wireless (Milestone 8 or later).

## Architecture decisions

Contracts are in `docs/ARCHITECTURE.md`. Summary:
- One topology document for editor, command line, store, engine and graders. Startup configuration is `device["startup"]`.
- Command registry in `simulator/cli/`; IOS-style, Windows-style and Linux-style profiles are data over one engine.
- Command-line-only exercises are enforced in `services/restrictions.py` on every endpoint.

## Agents

Shared rules: scratchpad `agents/COMMON.md`. All were stopped once by a usage limit (2027-01-01, about 23:45 UTC)
and resumed at about 23:52 UTC.

| Workstream | Owns | State |
|---|---|---|
| C engine: channels, RSTP, traceroute, convergence | `services/` engine files | running |
| B1 terminal and dock | `terminal.*`, `workspace.html`, `play.js`, `inspector.js` | running |
| B2 workspace and GUI for new settings | other JS and CSS | running |
| F1 enterprise layouts and faults | `layouts.py`, `faults*.py`, `fault_runs.py`, `grading.py` | running |
| A1 IOS switching, EtherChannel, spanning tree | `cli/ios/{interfaces,switching,aggregation,spanning}.py` | running |
| A2 IOS routing and diagnostics, Windows, Linux | `cli/ios/{routing,diagnostics}.py`, `windows.py`, `linux.py` | running |
| E CLI Academy (cli01 to cli22), F2 CLI labs (25), G assessments and analytics, H browser acceptance | to be assigned | not started |

Lead owns: `views.py`, `urls.py`, `models.py`, migrations, `restrictions.py`, `cli/consoles.py`, `lab_runs.py`.

## Status

- [x] Schema, store, migration 0005, startup configurations (`788e365`)
- [x] CLI core, endpoints, restrictions, command reference page (`06453d8`)
- [ ] Engine: EtherChannel, RSTP, traceroute, convergence comparison; then `lacp/` and `converge/` endpoints
- [ ] CLI command families
- [ ] Terminal, GUI settings and configuration tab
- [ ] Layouts and faults
- [ ] CLI labs, academy modules, command reference search, question templates, analytics, timed challenges
- [ ] Browser acceptance, accessibility, benchmarks, upgrade check, README, screenshots, final report

## Test results

- `06453d8`: 474 passing (parallel 4, about 25 s).

## Outstanding

- `outcomes.explain.command` is empty for mode and device mistakes.
- `?` with a single partial match prints a help column, unlike IOS.

## Commits

- `788e365` configuration model
- `06453d8` CLI core and endpoints (pushed)
