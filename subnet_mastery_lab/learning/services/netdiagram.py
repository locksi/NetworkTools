"""A server-drawn picture of a topology, labelled in words so colour is never needed."""

from simulator.services import simulation
from simulator.services.network import Network

SHORT = {"pc": "PC", "laptop": "laptop", "server": "server", "switch": "switch", "l3switch": "L3 switch",
         "router": "router"}


def draw(document, caption=""):
    analysis = simulation.analyse(document)
    net = Network(document)
    nodes, where = [], {}
    for device in document["devices"]:
        where[device["id"]] = (device["x"], device["y"])
        addresses = [f"{name} {item['ip']}/{item['prefix']}" if net.kind(device["id"]).routes else
                     f"{item['ip']}/{item['prefix']}"
                     for name, item in net.l3(device["id"]).items() if item["ip"]]
        nodes.append({"x": device["x"], "y": device["y"], "name": device["name"], "kind": device["type"],
                      "kind_label": SHORT[device["type"]],
                      "lines": [{"y": 36 + 14 * n, "text": text} for n, text in enumerate(addresses[:3])]})
    links = []
    for link, info in zip(document["links"], analysis["links"]):
        (x1, y1), (x2, y2) = where[link["a"][0]], where[link["b"][0]]
        label = ""
        if analysis["uses_vlans"]:
            label = f"VLAN {info['vlans'][0]}" if info["kind"] == "access" else info["kind"]
        if info["blocked"]:
            label = "blocked"
        links.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2, "mx": (x1 + x2) // 2, "my": (y1 + y2) // 2 - 4,
                      "label": label, "kind": info["kind"], "status": info["status"]})
    xs, ys = [n["x"] for n in nodes] or [0], [n["y"] for n in nodes] or [0]
    viewbox = f"{min(xs) - 90} {min(ys) - 40} {max(xs) - min(xs) + 180} {max(ys) - min(ys) + 120}"
    names = {d["id"]: d["name"] for d in document["devices"]}
    description = "Network diagram. " + "; ".join(
        f"{names[l['a'][0]]} {l['a'][1]} to {names[l['b'][0]]} {l['b'][1]}" for l in document["links"])
    return {"nodes": nodes, "links": links, "viewbox": viewbox, "description": description, "caption": caption}


def devices(document):
    """What each device in a picture is configured with, in words, for exploring a lesson's example."""
    net = Network(document)
    names = {d["id"]: d["name"] for d in document["devices"]}
    cables = {}
    for link in document["links"]:
        for (here, port), (there, far) in ((link["a"], link["b"]), (link["b"], link["a"])):
            cables.setdefault(here, {})[port] = f"{names[there]} {far}"
    out = []
    for device in document["devices"]:
        facts = []
        for port, peer in sorted(cables.get(device["id"], {}).items()):
            text = f"{port} is cabled to {peer}"
            item = net.switchport(device["id"], port) and net.interfaces[(device["id"], port)]
            if item and item["mode"] == "trunk":
                text += f"; trunk, native VLAN {item['native']}, allowed {item['allowed']}"
            elif item and net.uses_vlans():
                text += f"; access port in VLAN {item['vlan']}"
            facts.append(text)
        for name, item in net.l3(device["id"]).items():
            if item["ip"]:
                facts.append(f"{name} has {item['ip']}/{item['prefix']}")
        if device.get("gateway"):
            facts.append(f"default gateway {device['gateway']}")
        out.append({"name": device["name"], "kind": SHORT[device["type"]], "facts": facts})
    return out
