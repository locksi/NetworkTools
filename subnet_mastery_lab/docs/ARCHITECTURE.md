# Architecture of the simulator

This is the reference for anyone changing the simulator. It states the contracts between its parts.

```
browser (SVG editor, terminal)          simulator/static, templates
        │ JSON over the endpoints below
simulator/views.py                      locking, revision checks, restrictions
        │
simulator/cli/                          command lines: syntax, modes, sessions, output
        │ changes the document, reads the network
simulator/services/                     what a network is and does; no syntax, no HTTP
        │
simulator/models.py                     storage
```

Nothing here opens a socket, starts a process or evaluates user input. Every command is a registered
handler that reads or changes the topology document.

## 1. The topology document: one configuration model

The editor, the command line, the store, the engine and the graders all use one document. It is validated by
`topology.normalise(document)`, or by `topology.revise(document, device)` when a single device changed.
There is no second copy of any setting, so a change made in one place is seen everywhere.

**Rule for new settings:** optional, and left out of the normalised document when unset. Old networks must
read exactly as before, and `topology.fingerprint` of an unchanged network must not change.

| Where | Field | Meaning | Left out when |
|---|---|---|---|
| any interface, SVI, subinterface, port-channel | `description` | up to 80 printable characters | empty |
| switch port | `channel: {group, mode}` | EtherChannel membership; mode `on`, `active`, `passive` | not a member |
| switch port | `edge: true` | PortFast / RSTP edge port | false |
| switch | `port_channels: [{id, enabled, mode, vlan, native, allowed, cost, description?}]` | the logical interfaces; one is created for any group that has members | none |
| switch | `stp.mode: "rstp"` | 802.1w; absent means classic 802.1D | classic |
| layer 2 switch | `svis`, `gateway` | management addresses | none |
| router | `ip_routing: false` | `no ip routing` | routing on |
| host | `routes` | static routes besides the gateway | none |
| server | `subinterfaces` | 802.1Q tagged interfaces such as eth0.10 | none |
| host | `os` | `windows` or `linux` when not the type's own (`DeviceType.shell`) | the default |
| network device | `startup` | the startup configuration, the same shape as `topology.snapshot(device)` | never saved |

`stp` absent or `enabled: false` means Spanning Tree is off, which is how networks made before Milestone 6
behave. Interfaces keep their stored names (`Port1`, `Gi0/0`, `Eth0`); each command line has its own names
for them (`FastEthernet0/1`, `GigabitEthernet0/0`, `eth0`), converted in `simulator/cli/names.py`.

Three things are kept apart (see `services/configuration.py`):

- **running configuration**: the device as it stands in the working document;
- **startup configuration**: `device["startup"]`, read at a reload;
- **saved topology**: what the database holds, updated when the learner saves. It contains both of the above.

## 2. The engine

`Network(document)` in `services/network.py` is a read-only view. Names of switch interfaces may be physical
(`Port1`) or logical (`Po1`); every method accepts both.

```python
net.channels            # {(device, "Po1"): channel}
channel = {
    "group": 1, "name": "Po1", "protocol": "static" | "lacp" | "",      # "" when the group has no members
    "enabled": True, "up": True,
    "members": [{"port": "Port1", "mode": "active", "state": STATE, "why": ""}],   # port order
    "active": ["Port1", "Port2"],        # the bundled members, in port order
    "peer": ["sw2", "Po1"] or None,      # the channel at the other end
    "bandwidth": 200,                    # nominal Mb/s: active members x PORT_SPEED (100)
    "cost": 12,                          # the STP cost used
}
# STATE: "bundled"       carries traffic as part of the channel
#        "standalone"    LACP heard no partner; the port works on its own
#        "suspended"     settings differ from the channel, or the partner is a different one
#        "err-disabled"  a static channel whose far end is not one matching channel (EtherChannel guard)
#        "down"          no cable, shut down, or the other end is down
net.logical(device, port)     # "Po1" for a bundled member, otherwise the port itself
net.ports(device, name)       # the bundled ports behind "Po1"; [name] for a physical port
net.switch_interfaces(device) # the names a frame can be forwarded on: unbundled ports and port-channels
net.settings(device, name)    # switchport settings (mode, vlan, native, allowed, cost) of either
net.pick(device, "Po1", src_mac, dst_mac)   # the member one flow always uses
net.stp                       # {"roles": {(device, name): role}, "costs", "bridges", "bpdus"}
```

Spanning tree, MAC learning, flooding and filtering all work on logical interfaces. `net.stp["roles"]` and MAC
table entries therefore name `Po1`, never its members. Roles are `root`, `designated`, `blocked` (classic),
`alternate`, `backup` (RSTP) and `edge`. Port states are `blocking`, `listening`, `learning`, `forwarding` on
classic switches and `discarding`, `learning`, `forwarding` on RSTP switches. A bridge record has
`mode: "stp" | "rstp"`.

`services/simulation.py` is the only door to the engine for views, commands and graders:

```python
analyse(document, state) -> dict                      # everything the workspace shows
ping(document, state, source, destination, count=1, iface=None, ttl=64) -> (result, state)
traceroute(document, state, source, destination, iface=None, max_hops=30, probes=3) -> (result, state)
# result: {"hops": [{"ttl": 1, "replies": [{"from": "10.0.0.1", "kind": KIND}, ...]}], "events": [...],
#          "reached": bool, "stopped": "reached" | "unreachable" | "silent" | "max" | "no-route" | "loop",
#          "warning": "", "before": tables, "after": tables}
# KIND: "time-exceeded" | "echo-reply" | "unreachable" | "none" (no answer) | "unresolved" | "no-route"
bpdus(document), lacpdus(document) -> [event]         # playable control traffic
runtime.restart(state, net, device) -> state          # a reload: its tables are empty and its ports start again
convergence.compare(document, cut) -> dict            # the same failure under classic STP and RSTP
```

Traceroute sends real packets with TTL 1, 2, 3 ... through the engine and reports who answered. All results,
counts and events come from delivering frames; nothing is assumed to succeed.

Events are the same dictionaries as before (`engine.Simulation.emit`), so the packet inspector, filters and
animation work for every kind. An event crossing a port-channel names the physical cable it used in `egress`
and `ingress`.

## 3. Endpoints

All are `POST` with a JSON body, under `/simulator/<pk>/`. A request carries the working `document`, and
`revision`, the stored revision this window knows. Common answers: `400` invalid, `403` not allowed in this
exercise (`code: "cli_only"` or `"ended"`), `409` the topology was saved elsewhere since, `413` too large,
`423` an assessment is open.

### `cli/`

```jsonc
// request
{"action": "open", "device": "sw1", "document": {…}, "revision": 4}
{"action": "run", "session": "…", "lines": ["configure terminal", "vlan 10"], "document": {…}, "revision": 4}
{"action": "help", "session": "…", "line": "show ip ", …}       // the ? key; text up to the cursor
{"action": "complete", "session": "…", "line": "sh", …}         // the Tab key
{"action": "close", "session": "…"}

// answer to open
{"session": "…", "device": "sw1", "title": "SW1", "profile": "ios", "prompt": "SW1>", "mode": "exec",
 "banner": ["…"], "history": ["…"], "length": 24}

// answer to run
{"entries": [{"prompt": "SW1#", "line": "show vlan brief", "output": ["…"], "log": ["%LINK-…"],
              "outcome": "ok", "clear": false, "note": "", "explain": null}],
 "prompt": "SW1#", "mode": "priv", "length": 24, "closed": false,
 "changed": true, "document": {…}, "state": {…}, "revision": 5,
 "runs": [{"title": "ping 10.0.0.2", "source": "pc1", "result": {…}}]}

// answers to help and complete
{"output": ["  brief  …"]}        {"line": "show", "options": []}
```

- `output` is exactly what the device prints; `log` is its asynchronous messages; `note` is the simulator
  speaking, for instance about something it does not model. All are plain text and must be inserted as text.
- `explain` is `{"title", "points": [], "command", "url"}` where explanations are allowed, otherwise `null`.
- `document` is present when `changed`; `state` when anything in it may have changed; `revision` when the
  server stored the change itself (see restrictions).
- `runs` holds packet results in the form the `ping/` endpoint returns, ready for the event list and animation.
- A session that no longer exists answers `410` with `code: "session"`; the browser opens a new one.

### `config/`

```jsonc
{"action": "show" | "save" | "erase" | "restore" | "reload" | "rollback", "device": "sw1", "archive": 7, …}
// answer
{"device": "sw1", "status": "saved" | "modified" | "never" | "default",
 "running": ["hostname SW1", …], "startup": ["…"] or null,
 "diff": [{"op": "same" | "added" | "removed" | "changed", "text": "…", "was": "…", "section": "interface …"}],
 "archives": [{"id": 7, "reason": "before reload", "when": "…"}], "changed": true, "document": {…}, "state": {…}}
```

### `lacp/`, `converge/`

`lacp/` answers `{"events": [...]}` like `stp/`. `converge/` takes `{"cut": [[device, port], [device, port]]}`
and answers with `convergence.compare`.

## 4. Restrictions

`services/restrictions.py` decides what an exercise allows, and the views apply it to every endpoint. In a
command-line-only exercise the server works from the **stored** document: it accepts new positions from the
browser, and cabling where the exercise includes it, and refuses any other difference with `403`. Commands
change and store the document on the server, one revision at a time. Explanations are withheld in independent
and timed work.

## 5. Command lines: `simulator/cli/`

| Module | Does |
|---|---|
| `registry.py` | profiles, modes and the `Command` records; `@command(...)` registers a handler |
| `grammar.py` | matches a line against the registered patterns; `?` and Tab |
| `args.py` | argument types (`address`, `mask`, `vlan_id`, `interface`, `interface_range`, ...) that say why a value is wrong |
| `names.py` | interface names and hostnames per profile |
| `session.py` | what one terminal remembers |
| `executor.py` | runs lines; `Context` is all a handler can use; `Refused` is how it declines |
| `outcomes.py` | classifies mistakes: slips, recall, concepts |
| `consoles.py` | stored sessions, command records, configuration archive (the only part that uses the database) |
| `ios/`, `windows.py`, `linux.py` | the profiles: commands, wording, prompts |
| `ios/render.py` | the running configuration as text, and comparison of two configurations |

A command is declared with everything known about it, and the reference, the lessons and the questions use that:

```python
@ios("switchport.access.vlan", "switchport access vlan <vlan>", no="switchport access vlan", modes=(IF, RANGE),
     devices=SWITCHES, group="Switching", args={"vlan": args.vlan_id("VLAN ID of the VLAN when this port is in access mode")},
     words={"switchport": "Set switching mode characteristics", "access": "Set access mode characteristics"},
     summary="Put the port in a VLAN", details="…", objective="…",
     examples=[("switchport access vlan 10", "…")], mistakes=[("…", "…")],
     verify=["show vlan brief"], topics=("cli09",), lab="cli-access-ports", explain=describe_ports)
def access_vlan(ctx, a):
    for name in ctx.session.targets:
        ctx.port(name)["vlan"] = 1 if a.negated else a["vlan"]
    ctx.change(links=True)
```

- Patterns: words are keywords, `<name>` an argument, `[...]` optional, `{a|b}` a choice. `a["vlan"]`, `a.get("vlan")`,
  `a.has("brief")` (a keyword was typed) and `a.negated` (the `no` form) read the match. Two commands may not claim the
  same line in the same mode; the registry refuses to start if they do, or if a pattern has no argument type.
- A handler changes `ctx.device` (one device of the document) and calls `ctx.change()`, with `links=True` when an
  interface may go up or down. The executor validates the result with `topology.revise` and undoes the line completely
  when the handler raises `Refused` or the result is invalid. Handlers never touch another device.
- It reads the network through `ctx.net` (a `Network`) and `ctx.state` (learned tables), and prints with
  `ctx.print(...)`; `ctx.log(...)` is an asynchronous console message, `ctx.note(...)` the simulator speaking.
- Traffic: `result, ctx.state = simulation.ping(ctx.document, ctx.state, ctx.device["id"], destination, …)`, then
  `ctx.play(title, destination, result)` hands the packets to the event list and the animation.
- A `show` command prints what the engine says now. It never assumes, estimates or remembers a result.
- `kind` is `config`, `show`, `exec` or `session`; `checks=True` marks commands that verify work.
- `explain` is an optional `(ctx, match) -> [sentence]` about this device after the command ran.
- `topics` are learning module codes (`cli01`..`cli22`), `lab` is the slug of a practical laboratory.

**A new vendor** is a new module that calls `registry.add_profile`, registers commands with `profile="…"`, and puts an
`executor.Shell` subclass for its prompts, error messages and extras in `executor.SHELLS`. A device type says which
profile it has (`DeviceType.shell`). The engine, the document, sessions, reference and grading stay as they are.
