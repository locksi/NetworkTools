"""Pings and traces as the command lines send them, and what their results say.

Every result comes from ``services.simulation``. This module only repeats, joins and
reads them; how they are printed is the business of each profile.
"""

import re

from ..services import ipv4, simulation
from .executor import Refused

MAX_REPEAT = 20             # requests one command may send
REPLY, NET, HOST, EXPIRED = "reply", "net", "host", "expired"
UNRESOLVED, NO_ROUTE, TIMEOUT = "unresolved", "no-route", "timeout"
NO_TIMES = "Round-trip times are left out: the simulator does not measure them."
NOT_RUN = "The simulator did not send this traffic, because in this network it would never come to rest."
UNFINISHED = "The simulator stopped early: this traffic produced too many packets."


def once(ctx, key, text):
    """A remark of the simulator, made the first time it matters in a session."""
    if key not in ctx.session.told:
        ctx.session.told = [*ctx.session.told, key]
        ctx.note(text)


def ping(ctx, destination, count, iface=None, **options):
    """Send ``count`` requests, a few at a time because the engine takes few at once. Returns one joined result."""
    joined, left = None, count
    while left:
        size = min(left, simulation.MAX_COUNT)
        part, ctx.state = simulation.ping(ctx.document, ctx.state, ctx.device["id"], destination, size, iface, **options)
        joined = _joined(joined, part) if joined else part
        left = 0 if part["warning"] else left - size
    ctx.play(f"ping {destination}", destination, joined)
    if joined["warning"]:
        ctx.note(UNFINISHED if joined["results"] else NOT_RUN)
    return joined


def _joined(first, second):
    """Two results as if they had been one run, numbered onwards."""
    requests, events = len(first["results"]), len(first["events"])
    for outcome in second["results"]:
        outcome["seq"] += requests
    for event in second["events"]:
        event["n"] += events
        event["request"] += requests
        for frame in (event["pdu"], event["before"]):
            if frame and "icmp" in frame:
                frame["icmp"]["seq"] += requests
    sent, received = first["sent"] + second["sent"], first["received"] + second["received"]
    return {**second, "results": first["results"] + second["results"], "events": first["events"] + second["events"],
            "sent": sent, "received": received, "success": sent == received, "before": first["before"]}


def verdict(outcome):
    """(what the sender saw, the address that reported it) for one request."""
    if outcome["ok"]:
        return REPLY, ""
    text = outcome["host_message"]
    report = re.match(r"Reply from (\S+): (destination net|destination host|TTL)", text)
    if report:
        return {"destination net": NET, "destination host": HOST, "TTL": EXPIRED}[report[2]], report[1]
    if text.startswith("Destination host unreachable"):
        return UNRESOLVED, ""
    return (NO_ROUTE if text.startswith("Transmit failed") else TIMEOUT), ""


def reply_ttl(ctx, result, seq):
    """The TTL left in the reply when it arrived. A device answering itself sends nothing over a cable."""
    return next((e["ttl"] for e in reversed(result["events"])
                 if e["request"] == seq and e["peer"] == ctx.device["id"] and e["protocol"] == "ICMP"
                 and e["pdu"]["icmp"]["name"] == "echo-reply"), ipv4.TTL)


def explain_ping(ctx, match):
    """What the result means, in the engine's own words."""
    result = ctx.runs[-1]["result"]
    failed = [r for r in result["results"] if not r["ok"]]
    if not result["results"]:
        return [result["warning"]]
    if not failed:
        return [f"{ctx.runs[-1]['destination']} answered every request, so the path works in both directions."]
    points = [failed[0]["explanation"]]
    reporter = verdict(failed[0])[1]
    if reporter:
        points.append(f"{_owner(ctx, reporter)} sent the error message, so packets do get that far.")
    if len(failed) < len(result["results"]):
        points.append(f"{len(failed)} of {len(result['results'])} requests failed and the others were answered, so "
                      "something changed while the command ran.")
    return points


def _owner(ctx, address):
    found = ctx.net.owners(address)
    return f"{ctx.net.name(found[0][0])} ({address})" if found else address


def not_simulated(line, why):
    """The handler of a command that is real but not offered here."""
    def handler(ctx, a):
        raise Refused(line, reason=why, outcome="unmodelled")
    return handler
