"""Testing reachability, and the tables that devices learn from traffic."""

from .. import args, names, outcomes, traffic
from ..executor import Refused
from . import SHOW, ios

GROUP = "Diagnostics"
SYMBOLS = {traffic.REPLY: "!", traffic.NET: "U", traffic.HOST: "U", traffic.EXPIRED: "&"}
ADDRESS = args.destination("Ping destination address")
SOURCE = {"interface": args.interface("Interface whose address is used as the source"),
          "own": args.address("An address of this device", "own")}


def _source(ctx, a):
    """(interface, its address) for the source option, or (None, "")."""
    if not a.has("source"):
        return None, ""
    interfaces = ctx.net.l3(ctx.device["id"])
    name = a.get("interface") or next((n for n, i in interfaces.items() if i["ip"] == a["own"]), None)
    if name is None:
        raise Refused("% Invalid source address- IP address not on any of our up interfaces", outcome=outcomes.VALUE,
                      reason=f"{a['own']} is not an address of this device. Name one of its interfaces or addresses.")
    if name not in interfaces or not interfaces[name]["ip"] or not ctx.net.l3_up(ctx.device["id"], name):
        raise Refused("% Invalid source interface- IP not enabled or interface is down", outcome=outcomes.VALUE,
                      reason=f"{names.long(name)} needs an IP address and must be up to be a source.")
    route = ctx.net.lookup(ctx.device["id"], a["address"])
    if route and route["iface"] != name:
        raise Refused(f"% The simulator cannot send from {names.long(name)} out of another interface.",
                      reason=f"{a['address']} is reached through {names.long(route['iface'])}. To test the way back to the "
                             "network of the source interface, ping from a host there.", outcome=outcomes.UNMODELLED)
    return name, interfaces[name]["ip"]


@ios("ping", ["ping <address> [repeat <count>] [source {<interface>|<own>}]",
              "ping <address> source {<interface>|<own>} repeat <count>"], modes=SHOW, group=GROUP, kind="exec",
     checks=True, args={"address": ADDRESS, "count": args.number(1, traffic.MAX_REPEAT, "Repeat count", "count"), **SOURCE},
     words={"ping": "Send echo messages", "repeat": "specify repeat count", "source": "specify source address or name"},
     summary="Test whether an address answers",
     details="! is a reply, . no answer in time, U a message that the destination is unreachable, and & one that the "
             "packet's TTL ran out. source sends from another address of this device, which also tests the way back to "
             "that network. At most 20 requests are sent. Real devices often lose the first request while they look up "
             "a MAC address; the simulator keeps it until that is done. Times are not measured, so none are shown.",
     objective="Test a path in both directions",
     examples=[("ping 10.2.0.10", "Five requests"), ("ping 10.2.0.10 repeat 10", "Ten requests"),
               ("ping 10.2.0.10 source gi0/0", "Sent from the address of GigabitEthernet0/0")],
     mistakes=[("Taking a successful ping from the router as proof for the hosts", "The router uses the address nearest "
                                                                                  "the destination; add source to test "
                                                                                  "from the hosts' network"),
               ("Reading ..... as “the destination is down”", "The reply may have no route back")],
     verify=["show ip route", "show arp"], topics=("cli05", "cli21"), lab="cli-ping", explain=traffic.explain_ping)
def ping(ctx, a):
    iface, source = _source(ctx, a)
    count = a.get("count", 5)
    result = traffic.ping(ctx, a["address"], count, iface)
    ctx.print("Type escape sequence to abort.",
              f"Sending {count}, 100-byte ICMP Echos to {a['address']}, timeout is 2 seconds:")
    if source:
        ctx.print(f"Packet sent with a source address of {source} ")
    if result["results"]:
        ctx.print("".join(SYMBOLS.get(traffic.verdict(r)[0], ".") for r in result["results"]),
                  f"Success rate is {100 * result['received'] // result['sent']} percent "
                  f"({result['received']}/{result['sent']})")
