# Milestone 6: Advanced Switching and VLAN Mastery

Base: Milestone 5, commit 6b7f031, branch `claude/keen-hypatia-1ojsxn`.

## Resume notes
* Run tests: `python manage.py test` from `subnet_mastery_lab/`.
* Stages are committed one by one; the checklist below says what is done.

## Architectural decisions
1. The topology document stays the single format. All new settings are optional; absent means
   Milestone 5 behaviour (access port, VLAN 1).
2. A switch with no `stp` setting has STP off, so saved Milestone 5 networks behave as before.
   Switches added in the editor, and lab switches, have STP on.
3. New settings persist in a `config` JSON column on devices and interfaces (additive migration).
4. Routing works on *logical* interfaces (physical, router subinterface, SVI, routed port), so one
   routing engine serves hosts, routers and multilayer switches.
5. STP is computed by iterating real BPDU comparisons to a fixed point. Listening and learning
   delays apply only to switch-to-switch ports after a change; ports to end devices and routers are
   treated as edge ports. A network with no earlier STP record is taken as already converged.
6. Switching topics are ordinary question types, so attempts, mistakes, spaced review and mastery
   reuse the existing learning engine. Subnet topics and networking topics are reported separately.
7. Milestone 5's eight labs keep their registry; the twenty switching labs are a second one.

## Checklist
- [x] 6.1 Inspection and baseline: 242 tests passing, `check` clean, no pending migrations
- [x] 6.2 VLAN and trunk engine
- [x] 6.3 Router-on-a-stick and layer 3 switching
- [x] 6.4 Spanning Tree Protocol
- [x] 6.5 Migrations and persistence
- [x] 6.6 Configuration interfaces
- [x] 6.7 Packet animation and inspector
- [x] 6.8 Academy content (18 modules)
- [x] 6.9 Twenty labs
- [x] 6.10 Troubleshooting engine
- [x] 6.11 Assessments (198 questions, adaptive review)
- [x] 6.12 Dashboard and knowledge map
- [x] 6.13 Automated and browser testing
- [x] 6.14 Documentation and delivery

## Test results
| Stage | Tests | Result |
|---|---|---|
| 6.1 | 242 | pass |
| 6.2–6.4 | 316 (74 new) | pass; the 242 earlier tests unchanged |
| 6.5 | 321 | pass; migration `simulator/0002_switching_config` (additive) |

The engine stages share one model (ports, VLAN rules, layer 3 interfaces), so 6.2–6.4 are one commit.
One existing test input changed: the oversized-request test now sends 800 kB because the limit rose.
| 6.6–6.7 | 321 | pass; Chromium smoke test of switch tabs, ping, inspector: no script or request errors |
| 6.8–6.9 | 358 | pass; 18 modules, 198 questions, 20 labs (every reference solution graded on 5–6 seeds); migration `learning/0007_modules_and_assessment` (additive) |

Resume notes: modules live in `learning/networking/part1-3.py`; question kinds in `learning/services/kinds/switching.py`;
labs in `simulator/services/switch_labs.py` (all labs: `catalogue.ALL_LABS`); example networks in `simulator/services/scenes.py`.
Still to do: troubleshooting mode (6.10), adaptive follow-ups for networking topics (6.11), dashboard and knowledge map (6.12),
browser acceptance (6.13), README and delivery (6.14).

6.10: troubleshooting mode (`simulator/services/faults.py`, `fault_runs.py`, `/simulator/troubleshoot/`): 14 fault types,
2 working templates, each fault checked to break a requirement on its own. Migration `simulator/0003_troubleshooting`
(additive). 372 tests pass.

6.11–6.12: assessments ask missed questions first; `learning/services/mastery_map.py` (module measures, domain
mastery, recommendations, knowledge map at `/map/`). Migration tests now restore all apps. 378 tests pass.
Next: browser acceptance (6.13), README and upgrade check (6.14).

6.13: Chromium acceptance, all 32 steps at 1440x900, 820x1180 and 390x844: no JS errors, failed requests,
server errors or sideways page scroll. All 20 switching labs solved and graded in the browser; all 18 module
pages load. Found and fixed: troubleshooting workspaces had no exercise panel; the inspector called a tagging
step "not delivered"; VLAN colour swatches were unreadably small.

6.14: README updated. Upgrade tested on copies of three earlier databases (Milestone 5, Milestone 4 and a
Milestone 2 era one): 312, 168 and 56 existing rows unchanged, pages load. Final run: 379 tests pass, `check`
clean, no missing migrations. Milestone 6 is complete; Milestone 7 has not been started.

The 32-step browser workflow is in `e2e/browser_acceptance.py`.
