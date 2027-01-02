# Network Mastery Lab

A local Django application for learning networking (towards CompTIA Network+ and Cisco CCNA
subject matter): a simulated network builder, a switching and VLAN academy with labs and
troubleshooting, plus **Subnet Mastery**
(IPv4 subnetting through problems, puzzles, design, spaced review and guided study).
**This is Milestone 6.5 with part of Milestone 7** (see `MILESTONE_7_PROGRESS.md`). The folder keeps its original name, `subnet_mastery_lab`.

It is not a certification course: many syllabus areas are not built (see the Learning
Academy page), and no completion percentage is claimed.

## Install and run

You need Python 3.10 or newer. Internet access is needed only to install Django.

macOS / Linux:

```bash
cd subnet_mastery_lab
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Windows (PowerShell):

```powershell
cd subnet_mastery_lab
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. Stop the server with Ctrl+C. Next time, activate the
environment and run `python manage.py runserver` again.

**Your progress** is stored in `db.sqlite3` in this folder. Copy that file to back it up;
delete it (then run `migrate`) to start over.

**From a phone on your own network** (plain HTTP, so do this only on a network you trust): replace `192.168.1.20` with your computer's address.

```bash
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.20 python manage.py runserver 0.0.0.0:8000
```

## Accounts

Everyone signs in, and each account has its own networks and progress. An administrator creates
accounts; there is no sign-up page. **Upgrading from the single-user version:** after `migrate` and
`createsuperuser`, run `python manage.py assign_learner USERNAME` to give your existing records to your
account. Nothing is claimed automatically. Details, session policy and admin tasks:
[docs/ACCOUNTS.md](docs/ACCOUNTS.md). Server install with Docker: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Networking Syllabus

**Learn → Networking Syllabus** orders ten phases from foundations to operations and marks each topic
Available, Partially available or Planned. Planned topics have no content and are never counted. The
data is in `learning/syllabus.py`.

## Upgrading from an earlier milestone

Stop the server, back up `db.sqlite3`, then from `subnet_mastery_lab/`:

```bash
git pull
python manage.py migrate
python manage.py runserver
```

Milestone 6 adds `learning/0007_modules_and_assessment` (module progress and an assessment
session type), `simulator/0002_switching_config` (a settings field on stored devices and
interfaces) and `simulator/0003_troubleshooting` (troubleshooting attempts). All three only
add. Topologies saved in Milestone 5 open with every switch port as an access port in VLAN 1
and Spanning Tree off, so they behave as before.

Milestone 5 adds `learning/0006_milestone5` (the learning-track setting, default "Combined
Learning") and `simulator/0001_initial` (new tables for topologies, runs and labs). Nothing
existing is altered or removed.

Migrations `0003_milestone2` and `0004_milestone3` only add fields and tables (and widen the
list of session types). `0005_milestone4` adds four tables (study sessions and their
stages, design attempts, written reflections) and one more session type. Existing records
are kept.

After upgrading to Milestone 3:

* Topics you have already studied appear under **Reviews Due** straight away. None of your
  old answers count as a passed review.
* Topics shown as "Mastered" before will now read **Proficient** or **Retention Pending**
  until you pass the delayed reviews.

## Network Simulator

Everything is simulated inside the app. It never runs your computer's `ping`, sends packets,
reads or changes real interfaces, or contacts another host.

**Build:** open *Network Simulator*, create a topology, then drag devices onto the canvas (or
choose one and click or tap). Use **Connect**, choose a device and interface, then the second
device and interface. Select a device to set its name, power, addresses, masks
(`/24` or `255.255.255.0`), gateway or static routes, then **Apply changes**. Switches have
tabs instead (below). Shift-drag or
**Multi-select** selects several devices. Save keeps positions, cables and settings.

**Keyboard:** Tab to a device or cable; Enter selects; arrows move; `C` starts a cable from the
focused device; Delete removes; Ctrl+Z / Ctrl+Y undo and redo; Ctrl+S saves; Ctrl+D
duplicates; Escape cancels. Enter on a palette item adds that device.

**Ping:** pick a source and destination address, then **Run ping** or **Step through ping**.
Each event shows the devices, interfaces, MAC and IPv4 addresses, TTL and the reason for the
decision, and MAC and ARP tables fill as you step. A failure shows what a host would see and,
separately, the simulator's diagnosis. **Reset simulation** clears MAC and ARP tables and
events but keeps your network. Changing the configuration discards results it invalidates.

**Link states** have a colour, a symbol and a line style: up, down (×), no cable, warning
(!, a switching loop) and blocked by Spanning Tree.

**Devices:** desktop and laptop (1 interface), server (2), layer 2 switch and layer 3 switch
(24 ports), IPv4 router (4). Limits: 40 devices, 80 cables, 64 VLANs per switch, 32 static
routes, 100 saved topologies, 1500 events per run, 5 echo requests per ping, 50 recorded runs
per topology.

### Switches, VLANs and routing

A switch has these tabs: **Overview**, **Interfaces** (select several ports to configure them
together), **VLANs**, **Trunks**, **MAC table** (per VLAN), **Spanning Tree**,
**Diagnostics**, and on a layer 3 switch **Routing** (VLAN interfaces, IP routing, static
routes). Routers have **subinterfaces** for router-on-a-stick. Each field has a `?` with what
it means.

**Overlays** toggle VLAN colours, link labels (access or trunk, native and allowed VLANs),
broadcast domains, Spanning Tree roles and routing boundaries. Labels do not rely on colour.

**Playback and inspector:** step, pause, go back, restart, change speed or jump to an event.
Selecting an event shows the frame by layer (interface, Ethernet, 802.1Q, ARP or IPv4, ICMP,
BPDU) before and after, with changed fields marked; choose a field to learn what it does.
**Converge STP** lets 30 simulated seconds pass and **BPDUs** plays the election.

### What is simulated

| Area | Behaviour |
|---|---|
| Switching | Per-VLAN MAC learning, forwarding, flooding and filtering, each decision with its reason |
| VLANs | IDs 1-4094, names, active or suspended, access and trunk ports, 802.1Q tags, native VLAN, allowed lists |
| Inter-VLAN | Router subinterfaces (802.1Q) and layer 3 switch VLAN interfaces and routed ports |
| Spanning Tree | Classic 802.1D election, costs, roles, listening and learning (15 s each), max age 20 s, one tree for all VLANs |
| ARP | Cache lookup, broadcast request, unicast reply, per VLAN; routers do not forward requests |
| IPv4 and ICMP | Local/remote decision, gateways, connected, static and default routes, longest prefix, TTL, echo and errors |
| Safety | Loops end by TTL or the event limit; a switching loop is flagged and stops safely |

### Deliberate simplifications

* One common Spanning Tree for all VLANs: no PVST+, RSTP or MSTP, and no topology change
  notification messages (MAC tables are flushed directly).
* New switches placed in the editor have Spanning Tree on; it can be turned off per switch.
* Timers use **simulated** seconds, which pass when you press **Converge STP**, **Advance
  15 s** or **Advance clock 5 min** (and very slightly per ping). MAC entries age after 300 s,
  ARP after 240 s. There is no latency, bandwidth, loss or duplex.
* PCP and DEI in the tag are shown as 0; there is no quality of service.
* No DTP (ports do not negotiate trunking), VTP or EtherChannel.
* A static route needs a next hop on a connected network.
* Hosts and routers answer ARP only for the address on the receiving interface; no proxy or
  gratuitous ARP, fragmentation, ICMP redirects or broadcast ping. DNS is stored but unused.

## Learning Academy

Eighteen modules, from Ethernet fundamentals to switching troubleshooting. Each has
objectives, prerequisites, plain and technical explanations, a real-world example, a diagram,
worked examples, common mistakes, knowledge checks, a predict-then-simulate step, a practical
exercise, summary and review questions. Locked modules can still be read, and if you already
know a topic you can go straight to its assessment.

An **assessment** is 6 different questions, one try, no help; 5 correct completes the module.
Questions you missed last time come first. There are 198 questions (multiple choice and
response, calculated, diagram and packet interpretation, configuration, prediction,
troubleshooting). Answers that depend on behaviour are computed by the simulator. Questions
are answered on the page; hands-on configuration is measured by the labs.

The **Dashboard** shows overall, subnetting, switching and routing mastery, module measures,
labs, troubleshooting, what needs revision and what to do today. The **Knowledge map** shows
prerequisites. Unbuilt topics are shown as future and never counted. A module is not shown as
mastered until one of its labs has been passed unaided.

## Practical Labs

Eight addressing and routing labs and twenty switching labs (Beginner to Advanced): MAC
learning, flooding, VLANs, access ports, trunks, allowed and native VLANs, tagging,
router-on-a-stick, layer 3 switching, SVIs, root election, path costs, link failure,
troubleshooting and an enterprise network.

* **Guided** shows steps and offers hints and, on request, the worked explanation.
  **Independent** hides them and the diagnostics; hints are available and recorded.
* **Check my network** grades behaviour and the stated configuration requirements, so
  alternative solutions pass. Checking an unchanged network again is not counted.
* A pass is *independent* only on the first check with no hint or solution. A first check
  schedules reviews of the related topics, with no credit given.
* **Try a similar problem** uses different addresses and VLAN numbers.

Seven switching labs also have a **CLI:** version, configured only by typing commands.

## Troubleshooting scenarios

*Troubleshooting* in the menu builds a working network and injects faults: Beginner 1,
Intermediate 2-3, Advanced 4-6, from fourteen kinds (access VLAN, missing VLAN, native VLAN,
allowed list, trunk mode, mask, gateway, subinterface, encapsulation, IP routing, SVI, root
bridge, port cost, shut-down port). Each fault is checked to break a requirement on its own.
Hints are optional and counted; diagnostics are hidden; any correct repair passes. Attempts,
accuracy and time are recorded. There are two base networks (a routed campus core and a
router-on-a-stick branch), so layouts repeat while the faults and VLAN numbers vary.

## If something goes wrong

| Problem | What to check |
|---|---|
| `no such table` or `no such column` | Run `python manage.py migrate` |
| Port 8000 already in use | `python manage.py runserver 8001` |
| The workspace says it is locked | Finish or end the open diagnostic, challenge or assessment |
| "This network changed somewhere else" | It was saved from another tab; reload |
| Editing does nothing / buttons are dead | The workspace needs JavaScript; reload the page |
| Ping times out although the cable looks fine | Read the diagnosis and the events; try **Reset simulation** to clear cached ARP entries |
| "Database is locked" | Make sure only one server is using `db.sqlite3` |

## Using Subnet Mastery and study modes

1. **Diagnostic**: 12 questions, no hints, "I don't know" allowed.
2. **Curriculum**: 25 lessons in Modules 1-6. Each runs Attempt, Explanation, Visualise, Guided
   example, Reconstruct, Practice (3 questions) and a Knowledge check (4 questions).
   Module 6 covers VLSM (seven lessons) and route summarisation.
3. **Binary Training**: place values, conversions both ways, whole addresses, network/host
   bits, and two bit playgrounds.
4. **Puzzles**: find the network, complete the subnet table, same or different network,
   arrange the subnets, spot the error, boundary challenge.
5. **Challenge Mode**: eight scored challenges with one try per question, including VLSM
   planning, route summarisation and troubleshooting.
6. **Smart Study** and **Reviews Due** (below).
7. **Practice**, **Visual Subnet Lab**, **Active Recall**, **Review My Mistakes** and the
   **Dashboard**.
8. **Intensive Study**, **Design Lab** and **Explain It** (below).

## Intensive Study

A guided session of about 180 minutes, including three 5-minute breaks: initial
assessment, foundations and guided practice, independent subnetting, applied subnet design,
practical networking and a final independent assessment. Minutes and question counts shift
with your level: beginners get more foundations, proficient learners more design and
practical work. The level is reassessed after the opening assessment.

Questions are chosen one at a time from your records (due reviews first in the foundation
stage), and the session page says why it is focusing where it does. Pause, resume after a
restart, skip a stage, keep practising, or end early; answers are kept and unanswered
questions are not scored. No timer fails anything. Active time and break time are recorded
separately. Time counts while the study page is visible; if it is hidden or closed, a gap of
more than 5 minutes counts as 5. A visible page left unattended keeps counting, so pause
when you step away.

**Same-day check:** a topic first studied in a session comes due for review about four
hours later, on the ordinary **Reviews Due** page. Nothing runs in the background and there
are no notifications. The summary also offers an immediate retest, which is labelled as
extra practice and does not move the schedule.

## Network design and summarisation

In the **Design Lab**, give each segment an address and prefix inside a parent network.
Type it, or pick a prefix and tap the to-scale strip, or step it with the arrow buttons.
The server checks alignment, capacity, parent boundaries and overlaps, and lists the
unallocated space. Any valid plan is accepted; it also says whether yours uses the fewest
addresses. A worked plan is offered only after you submit, and there is a separate
demonstration. Free design work is history, not mastery evidence; the targeted VLSM,
summarisation and troubleshooting questions are graded and counted under their own topics.

Planned LANs use /30 or shorter (network and broadcast are reserved). /31 point-to-point
links and /32 host routes are taught separately. A summary is **exact** only if it covers
precisely the listed networks; a covering prefix that includes more is reported with the
number of extra addresses. Troubleshooting questions state their assumptions: they test
addressing and reasoning, and do not simulate a network.

**Explain It** asks you to write your reasoning before showing a worked answer and a
checklist. The app does not read or grade your text, and self-assessment is not scored.

## How answers are counted

* **Independent**: correct on the first submission with no hint. Everything else that is
  correct is **assisted**. Opening the Visual Subnet Lab, a lesson explanation or a bit
  playground while a question is open makes that question assisted.
* Multi-part questions are graded entry by entry, and count as correct only when every
  entry is right.
* The first attempt and the reconstruct step of a lesson are not counted in statistics.
* Challenge scores are kept apart from practice accuracy and mastery.
* Reference pages are locked while a diagnostic, recall set, knowledge check or challenge
  is unfinished.
* **Lesson completed**: at least 3 of the 4 check questions independently correct.
  **Needs review**: a failed check, or under 60% on the lesson's question types in later
  answers (3 or more). Every lesson is open; prerequisites are advice.
* **Level**: from your diagnostic score (7+ Intermediate, 10+ Advanced) and topics mastered.
* Solving time runs from when a question is first shown; it is capped at 10 minutes.
* Mistake categories come from fixed rules that compare your answer with related values.
  No AI is involved.

## Smart Study

Choose Quick (about 5 minutes), Standard (15) or Focused (20). Nothing is cut off at the
time shown. With 10 or more timed answers, the number of questions comes from your recent
median pace; otherwise it is 5, 12 or 16.

A session is built in this order:

1. **Scheduled reviews** that are due (at most half the session, and never more than 6).
2. **Focus practice** on up to three weak concepts, at most 5 questions each, with
   **mixed practice** filling any time left.
3. **Something new**: the next topic you have not practised, or a harder question on a solid one.
4. **Recap**: 1-3 questions, one try, no help.

Practice and new questions allow a hint and a second try. **Pause** keeps your place.
**Stop** ends the session and discards only unanswered questions.

Topics are ranked: review due, repeated errors or uncertainty, diagnostic misses, studied
but not yet independent, next in the curriculum, then upkeep. Each comes with the reason,
taken from your records.

**Difficulty** is per topic. The last 5 answers at the current level are considered: 5
answers with 4 or more confident and independent moves you up; 4 answers with 40% or fewer
moves you down. Success on harder questions also counts upwards, and misses on easier ones
downwards. A topic answered perfectly in the diagnostic starts at Intermediate.

## Spaced review

Reviews are per topic and always use new questions, one try, no help. After a miss, the
next review uses the same prefix length where the question type allows.

| Review stage | Due |
|---|---|
| 1 | 4 hours after you first study the topic |
| 2 | 1 day after the previous successful review |
| 3 | 3 days after |
| 4 | 7 days after |
| 5, 6, 7+ | 14, 30, then every 60 days |

| Result | Effect |
|---|---|
| Correct, no help, not marked unsure | Next stage |
| Correct but helped or unsure | Stage unchanged, again in 1 day |
| Wrong or "I don't know" | Back one stage, again in 4 hours |
| Missed twice in a row | Back to the start, again in 2 hours, with the explanation shown |

Times between 22:00 and 07:00 move to 07:00 in your browser's time zone
(`America/Jamaica` if it reports none; set `SUBNET_LAB_TIME_ZONE` to change that default).
A missed review stays due. There are no notifications: the app works it out when you open it.

Only review questions move a schedule forward. Two or more misses in your last three
answers on a topic bring its review forward. The diagnostic and challenges are reported
separately and do not create schedules.

## Proficiency, mastery and retention

| State | Meaning |
|---|---|
| Not Started | No scored answers |
| Learning | Not yet consistently independent |
| Proficient | 5+ answers, 80%+ of the last 10 independently correct |
| Retention Pending | 10+ answers at 90%+, delayed evidence still missing |
| Mastered | The above, on 2+ days, 2+ passed reviews, one of them 3+ days after you began, and no miss since |
| Needs Review | Was proficient, now below 70% or missed two reviews in a row |

The dashboard shows three things separately: **initial understanding** (answered correctly,
help allowed), **independent proficiency**, and **retained proficiency** (a review passed a
day or more after you began). Retention labels (Not Yet Demonstrated, Developing,
Retaining, Strong Retention, Review Overdue) summarise the evidence; they are not a
probability of remembering.

All thresholds are in `learning/learning_config.py`.

## Device command lines (Milestone 7, partial)

In the simulator, select a device and press **Terminal** (or `T` with it focused). Switches and
routers take IOS-style commands, computers Windows-style ones (Linux-style if the device says so).
Type `help` or `?`, or open the command reference at `/simulator/commands/`. Commands only change
and read the simulated network; nothing runs on your computer. VLANs, trunks, addresses, static
routes, EtherChannel/LACP, basic Spanning Tree, `show` commands, ping and traceroute work.

Upgrading: back up `db.sqlite3`, then `python manage.py migrate` (adds `simulator/0005`).

## Not built yet

OSPF, RIP, DHCP, DNS, NAT/PAT, ACLs, IPv6, wireless, RSTP, command-line labs and lessons,
split terminals and output search, on-screen editing of EtherChannel settings, real network emulation, configuration export, certification-style exams, accounts and
hosting.

## Known limitations

* The thresholds and intervals are sensible study rules, not values tuned to you.
* A review covers a whole topic (11 subnetting topics, 18 modules) rather than one detail.
* Module question banks are fixed (10 or more each), so long study will meet repeats; mastery
  needs 8 different questions answered unaided, plus delayed reviews.
* IPv4 only. The simulator is a teaching model, not an emulator of real device software.
* On a phone the workspace panels open as sheets and the toolbar scrolls sideways.
* Undo history lasts until the page is reloaded.
* On a small screen the editor works, but large networks are easier on a tablet or computer.
* The design strip is a preview and needs JavaScript; typing blocks works without it.
* A Design Lab plan holds at most 12 segments, in a parent of /8 to /30.
* Study time is estimated from page visibility and activity; it cannot tell whether you are
  actually at the screen.
* A review is one question per topic, so a single slip or lucky guess moves the schedule.
* Question counts for short sessions are estimates.
* Single-user and local: no accounts, hosting or notifications.

## Layout

```
learning/curriculum.py                  lesson text and question lists
learning/presenters.py                  question pages and submissions
learning/views.py, views_learning.py    pages
learning/services/subnet_engine.py      pure Python calculations (no Django)
learning/services/kinds/                every question type: generate, grade, hint, explain
learning/services/lessons.py            lesson progress and recommendations
learning/services/challenges.py         challenge runs and results
learning/services/progress_tracker.py   recording and statistics
learning/services/spaced_repetition.py  review schedules
learning/services/adaptive_engine.py    difficulty and study priorities
learning/services/retention_tracker.py  proficiency, mastery and retention labels
learning/services/study_planner.py      review and Smart Study sessions
learning/services/intensive_study.py    guided session stages and timing
learning/services/vlsm_engine.py        block sizing, allocation and plan checking
learning/services/route_summarizer.py   exact and covering summaries
learning/services/demos.py              step-by-step demonstrations
learning/services/reflections.py        written-explanation prompts
learning/views_intensive.py, views_design.py
learning/learning_config.py             every threshold and interval
learning/views_platform.py, services/academy.py   tracks, hub and progress pages
simulator/services/topology.py          the topology document and its validation
simulator/services/network.py           links, interface states and routing tables
simulator/services/engine.py            event queue (with ethernet, arp, ipv4 modules)
simulator/services/simulation.py        ping, tables, analysis
simulator/services/vlan.py, stp.py, runtime.py   VLAN lists, Spanning Tree and simulated time
simulator/services/labs.py, switch_labs.py, catalogue.py, grading.py   labs and grading
simulator/services/faults.py, fault_runs.py      troubleshooting scenarios and attempts
learning/networking/                    the 18 modules and their question bank
learning/services/modules.py, mastery_map.py     assessments, dashboard measures, map
simulator/services/store.py, lab_runs.py   persistence and lab attempts
simulator/static/simulator/             editor, playback and lab panel (vanilla JS, SVG)
learning/static/learning/js/            diagrams, bit playgrounds, block placement
```

Correct answers are never stored or sent to the browser before you submit: each is
recalculated on the server from the question's parameters.

## Tests

Browser check that two accounts stay separate: `python e2e/accounts_check.py`.

```bash
python manage.py test
```

The browser acceptance workflow (32 steps, from a VLAN lesson to the dashboard) runs in a real
Chromium against its own temporary server and database. Run it once per screen size:

```bash
pip install -r requirements-dev.txt
playwright install chromium
python e2e/browser_acceptance.py desktop
```

Use `tablet` or `mobile` for the other sizes. A run takes a few minutes; the script's opening
comment describes its options and limits. If `playwright install` cannot reach its download host,
point `CHROMIUM_PATH` at a Chromium or Chrome binary instead.

A second, independent suite completes all 28 labs, the 198 module questions and all 14
troubleshooting fault types without importing the application: see
[e2e/independent/README.md](e2e/independent/README.md).

The simulator workspace (arranging, panels, zoom, full screen) has its own checks:
`python e2e/workspace_checks.py`.

Accessibility and layout (all pages, both themes, eight screen sizes): `python e2e/accessibility.py`.
Keyboard-only tasks and visible focus: `python e2e/keyboard_checks.py`.
Timings for 10 to 100 devices: `python e2e/benchmark.py`.
Upgrade a copy of an existing database and compare every row: `python e2e/upgrade_check.py db.sqlite3`.

After updating an existing installation, run `python manage.py migrate` (back up `db.sqlite3` first).

Before hosting this anywhere public, add authentication and set `DJANGO_SECRET_KEY`,
`DJANGO_DEBUG=0` and `DJANGO_ALLOWED_HOSTS`, with a proper static file server.
