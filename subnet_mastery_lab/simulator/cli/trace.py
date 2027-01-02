"""Traceroute: echo requests with a growing TTL, until the destination answers."""

from ..services import simulation
from . import args, traffic
from .ios import SHOW, ios
from .linux import sh
from .windows import win

MAX_HOPS = 16
SILENT_LIMIT = 3        # hops in a row without an answer before giving up
TOPICS = ("cli15",)
DESTINATION = args.destination("Address to trace the route to")


def run(ctx, destination):
    """[(hop number, address that answered or "")], with the packets handed to the animation."""
    hops, joined, silent, reached = [], None, 0, False
    for ttl in range(1, MAX_HOPS + 1):
        part, ctx.state = simulation.ping(ctx.document, ctx.state, ctx.device["id"], destination, 1, ttl=ttl)
        for outcome in part["results"]:
            outcome["seq"] = ttl
        for event in part["events"]:
            event["request"] = ttl
        joined = traffic._joined(joined, part) if joined else part
        if part["warning"] or not part["results"]:
            ctx.note(traffic.NOT_RUN)
            break
        outcome = part["results"][0]
        kind, reporter = traffic.verdict(outcome)
        reached = kind == traffic.REPLY
        hops.append((ttl, destination if reached else reporter))
        silent = 0 if reached or reporter else silent + 1
        if reached or silent >= SILENT_LIMIT or kind not in (traffic.EXPIRED, traffic.TIMEOUT, traffic.REPLY):
            break
    if joined:
        result = {**joined, "destination": destination, "reached": reached, "stopped": "" if reached else "silent",
                  "hops": [{"ttl": ttl, "replies": [{"from": who}]} for ttl, who in hops]}
        ctx.play(f"traceroute {destination}", destination, result, kind="trace")
    return hops


HOW = {"summary": "Show the routers on the way to an address", "kind": "exec", "checks": True,
       "args": {"address": DESTINATION}, "topics": TOPICS, "lab": "cli-ping"}


@ios("traceroute", "traceroute <address>", modes=SHOW, group="Diagnostics",
     words={"traceroute": "Trace route to destination"},
     examples=[("traceroute 10.2.0.10", "One line per router")], **HOW)
def ios_trace(ctx, a):
    ctx.print("Type escape sequence to abort.", f"Tracing the route to {a['address']}", "")
    for ttl, who in run(ctx, a["address"]):
        ctx.print(f"  {ttl} {who or '*'}")


@win("tracert", "tracert <address>", group="Host tools", examples=[("tracert 10.2.0.10", "One line per router")], **HOW)
def win_trace(ctx, a):
    ctx.print("", f"Tracing route to {a['address']} over a maximum of {MAX_HOPS} hops", "")
    for ttl, who in run(ctx, a["address"]):
        ctx.print(f"  {ttl:>2}    {who or 'Request timed out.'}")
    ctx.print("", "Trace complete.")


@sh("traceroute", "traceroute <address>", group="Host tools",
    examples=[("traceroute 10.2.0.10", "One line per router")], **HOW)
def linux_trace(ctx, a):
    ctx.print(f"traceroute to {a['address']} ({a['address']}), {MAX_HOPS} hops max")
    for ttl, who in run(ctx, a["address"]):
        ctx.print(f" {ttl}  {who or '*'}")
