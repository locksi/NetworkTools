"""Judge a topology against a lab's objectives, using fresh simulation state."""

import copy
import ipaddress

from . import simulation
from .devices import DEVICE_TYPES
from .network import Network


def _addresses(net, device_id):
    return [i for name, i in net.l3(device_id).items() if i["ip"] and net.l3_up(device_id, name)]


def _target_ip(net, device_id):
    items = _addresses(net, device_id)
    return items[0]["ip"] if items else None


def _address(net, goal):
    name = net.name(goal["device"])
    wanted = ipaddress.IPv4Network(goal["network"])
    items = [i for i in net.devices[goal["device"]]["interfaces"]
             if i.get("ip") and ipaddress.IPv4Address(i["ip"]) in wanted]
    if not items:
        return False, f"{name} has no address in {wanted}."
    for item in items:
        if item["prefix"] != wanted.prefixlen:
            return False, f"{name} {item['name']}: the address is in range but the mask is /{item['prefix']}."
        if len(net.owners(item["ip"])) > 1:
            return False, f"{item['ip']} is configured on more than one interface."
        if not net.up(goal["device"], item["name"]):
            return False, f"{name} {item['name']} is addressed but not up."
    return True, ""


def _ping(net, document, goal):
    source, target = goal["a"], goal["b"]
    ip = _target_ip(net, target)
    if not ip and goal["type"] == "isolated" and net.interfaces.get((target, "Eth0"), {}).get("ip"):
        ip = net.interfaces[(target, "Eth0")]["ip"]     # a host that is cut off is still unreachable
    if not ip:
        return None, f"{net.name(target)} has no working address to ping."
    result, _ = simulation.ping(document, None, source, ip)
    if result["warning"]:
        return None, result["warning"]
    return result["success"], result["results"][0]["explanation"]


def _facing(net, device_id, other):
    """Ports of ``device_id`` cabled to ``other``."""
    return [port for (d, port), peer in net.peers.items() if d == device_id and peer[0] == other]


def _switching(net, document, goal):
    """(passed, why) for the switching objectives, or None for other kinds."""
    kind = goal["type"]
    name = net.name(goal["device"]) if "device" in goal else ""
    if kind == "vlan":
        problem = net.vlan_problem(goal["device"], goal["vlan"])
        return not problem, problem and f"{problem}."
    if kind in ("member", "shut"):
        key = next((net.peers[k] for k in net.peers if k[0] == goal["device"]), None)
        if not key or not net.is_switch(key[0]):
            return False, f"{name} is not cabled to a switch."
        item, where = net.interfaces[key], f"{net.name(key[0])} {key[1]}"
        if kind == "shut":
            return not item["enabled"], "" if not item["enabled"] else f"{where} is still enabled."
        if item["mode"] != "access" or item["vlan"] != goal["vlan"]:
            now = f"an access port in VLAN {item['vlan']}" if item["mode"] == "access" else "a trunk"
            return False, f"{name} is cabled to {where}, which is {now}."
        problem = net.vlan_problem(key[0], goal["vlan"])
        return not problem, problem and f"{problem}."
    if kind == "trunk":
        a, b = goal["a"], goal["b"]
        for port in _facing(net, a, b):
            ends = [end for end in ((a, port), net.peers[(a, port)]) if net.is_switch(end[0])]
            if not all(net.up(*end) and net.interfaces[end]["mode"] == "trunk" for end in ends):
                return False, f"The link between {net.name(a)} and {net.name(b)} is not a working trunk at both ends."
            for end in ends:
                where = f"{net.name(end[0])} {end[1]}"
                if goal["native"] and net.interfaces[end]["native"] != goal["native"]:
                    return False, f"{where} has native VLAN {net.interfaces[end]['native']}."
                for number in goal["carries"]:
                    ok, why = net.egress(*end, number)
                    if not ok:
                        return False, f"VLAN {number} does not cross: {why}."
                for number in goal["excludes"]:
                    if net.egress(*end, number)[0]:
                        return False, f"{where} still carries VLAN {number}."
            return True, ""
        return False, f"No cable joins {net.name(a)} and {net.name(b)}."
    if kind == "subif":
        for iface, item in net.l3(goal["device"]).items():
            if item["kind"] == "sub" and item["vlan"] == goal["vlan"] and item["ip"]:
                problem = net.l3_problem(goal["device"], iface)
                return not problem, problem and f"{iface}: {problem}."
        return False, f"{name} has no addressed subinterface for VLAN {goal['vlan']}."
    if kind == "svi":
        iface = f"Vlan{goal['vlan']}"
        item = net.l3(goal["device"]).get(iface)
        if not item or not item["ip"]:
            return False, f"{name} has no {iface} with an address."
        problem = net.l3_problem(goal["device"], iface)
        return not problem, problem and f"{iface} is down: {problem}."
    if kind == "iprouting":
        ok = net.routes_ip(goal["device"])
        return ok, "" if ok else f"IP routing is disabled on {name}."
    if kind == "stp":
        off = [d["name"] for d in document["devices"]
               if net.is_switch(d["id"]) and not d["stp"]["enabled"]]
        return not off, f"Spanning Tree is off on {', '.join(off)}." if off else ""
    if kind == "root":
        view = net
        if goal["without"]:
            changed = copy.deepcopy(document)
            next(d for d in changed["devices"] if d["id"] == goal["without"])["power"] = False
            view = Network(changed)
        info = view.stp["bridges"].get(goal["device"])
        ok = bool(info and info["is_root"])
        return ok, "" if ok else f"{name} is not the root bridge" + (" then." if goal["without"] else ".")
    if kind == "rootport":
        a, b = goal["a"], goal["b"]
        info = net.stp["bridges"].get(a)
        ok = bool(info) and info["root_port"] in _facing(net, a, b)
        return ok, "" if ok else (f"{net.name(a)}'s root port is {info['root_port'] or 'none'}."
                                  if info else f"{net.name(a)} is not running Spanning Tree.")
    if kind == "survives":
        for pair in goal["cut"]:
            cuts = [i for i, link in enumerate(document["links"])
                    if {link["a"][0], link["b"][0]} == set(pair)]
            if not cuts:
                return False, f"No cable joins {net.name(pair[0])} and {net.name(pair[1])}."
            for index in cuts:
                changed = copy.deepcopy(document)
                del changed["links"][index]
                ok, why = _ping(Network(changed), changed, goal)
                if not ok:
                    return False, (f"With a {net.name(pair[0])}–{net.name(pair[1])} cable removed it fails: "
                                   f"{why}")
        return True, ""
    return None


def evaluate(document, objective, answers, history):
    """(passed, explanation of a failure). ``history`` is a set of (source, target) successful pings."""
    net = Network(document)
    kind = objective["type"]
    if kind == "question":
        given = answers.get(objective["id"], "")
        return given == objective["answer"], "" if given == objective["answer"] else (
            "Not answered." if not given else "That answer is not right; look at the events again.")
    if kind == "no_router":
        extra = [d["name"] for d in document["devices"] if DEVICE_TYPES[d["type"]].routes]
        return not extra, f"Remove {', '.join(extra)}." if extra else ""
    wanted = [objective[k] for k in ("a", "b", "device") if k in objective]
    missing = [w for w in wanted if w not in net.devices]
    if missing:
        return False, "A device this lab started with has been deleted. Reset the lab to restore it."
    switching = _switching(net, document, objective)
    if switching:
        return switching
    if kind == "cabled":
        a, b = objective["a"], objective["b"]
        ok = any(net.up(d, p) and peer[0] == b for (d, p), peer in net.peers.items() if d == a)
        return ok, "" if ok else f"No working cable joins {net.name(a)} and {net.name(b)}."
    if kind == "address":
        return _address(net, objective)
    if kind == "kept":
        item = net.interfaces[(objective["device"], objective["port"])]
        ok = (item["ip"], item["prefix"]) == (objective["ip"], objective["prefix"])
        return ok, "" if ok else (f"{net.name(objective['device'])} {objective['port']} should still be "
                                  f"{objective['ip']}/{objective['prefix']}.")
    if kind == "ran":
        ok = (objective["a"], objective["b"]) in history
        return ok, "" if ok else (f"Run a ping from {net.name(objective['a'])} to "
                                  f"{net.name(objective['b'])} yourself in the workspace.")
    success, why = _ping(net, document, objective)
    if kind == "ping":
        return success is True, "" if success else why
    # Isolation is only meaningful between hosts that could otherwise be tested.
    ok = success is False
    return ok, "" if ok else (why or f"{net.name(objective['a'])} can still reach {net.name(objective['b'])}.")


def grade(document, objectives, answers=None, history=frozenset()):
    results = []
    for objective in objectives:
        passed, why = evaluate(document, objective, answers or {}, history)
        results.append({"text": objective["text"], "passed": passed, "why": "" if passed else why})
    return {"passed": all(r["passed"] for r in results), "objectives": results}
