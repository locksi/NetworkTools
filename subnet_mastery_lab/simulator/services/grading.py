"""Judge a topology against a lab's objectives, using fresh simulation state."""

import ipaddress

from . import simulation
from .devices import DEVICE_TYPES
from .network import Network


def _addresses(net, device_id):
    return [i for i in net.devices[device_id]["interfaces"] if i.get("ip") and net.up(device_id, i["name"])]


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
    if not ip:
        return None, f"{net.name(target)} has no working address to ping."
    result, _ = simulation.ping(document, None, source, ip)
    if result["warning"]:
        return None, result["warning"]
    return result["success"], result["results"][0]["explanation"]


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
