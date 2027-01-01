#!/usr/bin/env python3
"""Repair troubleshooting scenarios through the browser until all 14 fault types have been met.

The repairer knows only what the exercise page shows: the addressing table, the design notes and
the requirements. It brings every device into line with that design using the ordinary controls.
The fault types are read from the "what was wrong" list the page shows after solving.

    python e2e/independent/run_faults.py [--out DIR]
"""
import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from harness import Browser, Server   # noqa: E402
from ui import Workspace             # noqa: E402

TYPES = {"access_vlan": r"wrong access VLAN", "missing_vlan": r"had been deleted",
         "native_mismatch": r"used native VLAN", "not_allowed": r"only allowed VLAN",
         "trunk_mode": r"access port instead of a trunk", "subnet_mask": r"/29 mask",
         "wrong_gateway": r"wrong default gateway", "missing_subinterface": r"no subinterface",
         "encapsulation": r"encapsulation VLAN", "routing_disabled": r"IP routing was disabled",
         "svi_down": r"Vlan\d+ on the core was shut down", "unexpected_root": r"priority 0",
         "port_cost": r"STP cost", "disconnected": r"was administratively shut down"}
USERS = "ABCD"


def repair(ws):
    text = ws.brief()
    campus = "campus network" in text
    vlans = [int(n) for n in re.findall(r"VLAN (\d+): 192\.168", text)]
    odd, even = map(int, re.search(r"A, C in VLAN (\d+); B, D in VLAN (\d+)", text).groups())
    department = {"A": odd, "C": odd, "B": even, "D": even}
    switches = ["CORE", "SW1", "SW2"] if campus else ["SW1", "SW2"]
    for switch in switches:
        for vlan in sorted(set(vlans) - set(ws.vlans(switch))):
            ws.add_vlan(switch, vlan)
        ports = ws.ports(switch)
        uplinks = []
        for port, row in ports.items():
            peer = row["peer"].rsplit(" ", 1)[0] if row["peer"] else None
            if peer in department:
                ws.configure(switch, [port], mode="access", vlan=department[peer], admin="up")
            elif peer == "Server":
                ws.configure(switch, [port], mode="access", vlan=vlans[2], admin="up")
            elif peer:
                uplinks.append(port)
        ws.configure(switch, uplinks, mode="trunk", admin="up", native=1, allowed="all", cost=19)
    if campus:
        for switch, priority in (("CORE", 4096), ("SW1", 8192), ("SW2", 32768)):
            ws.stp(switch, priority=priority)
        ws.ip_routing("CORE")
        for vlan in ws.svis("CORE"):
            ws.enable_svi("CORE", vlan)
    else:
        ws.remove_subinterfaces("R1")
        for vlan in vlans:
            ws.add_sub("R1", vlan, vlan, f"192.168.{vlan}.1")
    for user in USERS:
        ws.address(user, prefix="/24", gateway=f"192.168.{department[user]}.1")
    ws.converge()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out")
    args = parser.parse_args()
    server = Server(args.out)
    browser = Browser(server)
    page = browser.page
    found, rows, failures = set(), [], []
    levels = ["beginner", "intermediate"] + ["advanced"] * 30
    for number, level in enumerate(levels, 1):
        if found == set(TYPES) and number > 3:
            break
        ws, started = Workspace(browser), time.time()
        try:
            browser.goto("/simulator/troubleshoot/")
            page.locator(f'form:has(input[name="level"][value="{level}"]) button').click()
            browser.settle()
            passed, results = ws.check()
            assert not passed, "the broken network was graded as working"
            unmet = sum(not ok for ok, _ in results)
            assert not page.locator("h3", has_text="Worked explanation").count(), "faults shown while open"
            repair(ws)
            passed, results = ws.check()
            assert passed, "repair rejected: " + "; ".join(t for ok, t in results if not ok)
            revealed = ws.panel.locator("h3:text-is('Worked explanation') ~ p").all_inner_texts()
            kinds = []
            for sentence in revealed:
                match = [name for name, pattern in TYPES.items() if re.search(pattern, sentence)]
                assert len(match) == 1, f"unrecognised fault description {sentence!r}"
                kinds.append(match[0])
            low, high = {"beginner": (1, 1), "intermediate": (2, 3), "advanced": (4, 6)}[level]
            assert low <= len(kinds) <= high, f"{level} scenario had {len(kinds)} faults"
            found |= set(kinds)
            rows.append((level, unmet, kinds, round(time.time() - started, 1), "Pass"))
        except Exception as error:   # noqa: BLE001
            failures.append(f"scenario {number} ({level}): {str(error).splitlines()[0][:600]}")
            page.screenshot(path=server.out / f"FAIL-fault-{number}.png")
            rows.append((level, "?", [], round(time.time() - started, 1), "Fail"))
        print(rows[-1], f"{len(found)}/14", failures[-1] if rows[-1][4] == "Fail" else "", flush=True)
        if len(failures) >= 3:
            break
    browser.close()
    missing = sorted(set(TYPES) - found)
    problems = failures + browser.problems[:5] + server.errors()[:5]
    if missing:
        problems.append(f"fault types never met: {missing}")
    (server.out / "fault_report.md").write_text("\n".join(
        ["# Independent troubleshooting report", "", f"{len(found)} of 14 fault types repaired through the browser "
         f"across {len(rows)} scenarios.", "", "| Level | Requirements unmet at start | Faults revealed after "
         "solving | Duration (s) | Result |", "|---|---|---|---|---|"]
        + [f"| {a} | {b} | {', '.join(c)} | {d} | {e} |" for a, b, c, d, e in rows]
        + ["", "Problems: " + ("; ".join(problems) or "none")]) + "\n")
    print(f"\n{len(found)}/14 fault types; {len(rows)} scenarios; problems: {problems or 'none'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
