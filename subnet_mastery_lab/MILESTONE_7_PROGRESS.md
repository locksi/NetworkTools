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

Stopped for good on 2027-01-02: the account reached its monthly spend limit. Do not resume or spawn them.
Their finished work is merged. One piece of unfinished work is not merged: branch
`worktree-agent-a8400a0a11b9735cc` (cable label placement and GUI settings, never checked by the lead).
The worktrees exist only on the machine that ran the session, not on the remote.

## Status

- [x] Schema, store, migration 0005, startup configurations
- [x] CLI core, endpoints, restrictions, command reference page
- [x] EtherChannel/LACP engine
- [x] IOS interface, routing, VLAN, trunk, EtherChannel and configuration file commands, ping
- [x] Device terminal in the bottom panel (tabs, history, Tab, ?, paste, text size, full screen)
- [x] Enterprise layouts (service only, no page)
- [x] show spanning-tree, show arp, show mac address-table, clear; Windows and Linux basics with ping
- [x] traceroute, tracert, spanning-tree and spanning-tree cost commands
- [ ] RSTP, convergence comparison, `lacp/` and `converge/` endpoints
- [ ] Terminal: split view, output search, pagination
- [ ] GUI editing of the new settings and configuration tab
- [x] Command-line labs: 7 of 25 (`services/cli_labs.py`), each passed by typed commands in `test_cli_labs`
- [ ] 18 more command-line labs
- [ ] New fault types (30 wanted, 14 exist), CLI Academy (22), question templates (220),
      analytics, timed challenges
- [ ] Benchmarks, upgrade check, README, screenshots for this milestone

## Test results

- `06453d8`: 474 passing.
- VLAN/EtherChannel commands: 561 passing.
- With the terminal: 561 unit tests, 28/28 labs, and the acceptance, academy, troubleshooting, workspace,
  keyboard and accessibility suites pass.
- Table and host commands: 565 passing.
- Traceroute and Spanning Tree commands: 567 passing.

## Accounts and syllabus (added after the above, 2027-01-02)

Decisions: Django authentication with default-deny middleware; one `LearnerProfile` per user, set as
`request.learner`; old records assigned only by `assign_learner`; syllabus is data in
`learning/syllabus.py` with progress derived from existing records (no new tables, no migration).

Done: sign-in, sign-out, password change, private records, syllabus, command-line labs, Docker files,
`docs/ACCOUNTS.md`, `docs/DEPLOYMENT.md`.

Verified: 592 unit tests; browser acceptance (desktop, tablet, mobile), 28/28 labs, academy 59/59,
troubleshooting 14/14, workspace, keyboard, accessibility (32 pages, 0 findings), two-account check
(`e2e/accounts_check.py`, desktop and phone); image built and run locally, with import, assignment,
backup and restore; three older databases upgraded with no rows changed. The acceptance, workspace,
keyboard and troubleshooting suites ran before the command-line labs were added.

Not verified: anything on the real server (proxy, DNS, certificate, Bitwarden and Postfix coexistence);
the command-line labs in a real browser. No sign-in rate limiting in the application.

## Outstanding

- `outcomes.explain.command` is empty for mode and device mistakes.
- `?` with a single partial match prints a help column, unlike IOS.

## Commits

- `788e365` configuration model
- `06453d8` CLI core and endpoints
- `git log` has the later ones
