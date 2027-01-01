"""Timings for simulated networks of 10, 25, 50 and 100 devices.

    python e2e/benchmark.py [--out DIR] [--sizes 10,25,50,100] [--runs 5]

The application allows 40 devices and 80 cables. To measure beyond that, this script raises the limits
in its own processes only; the application is not changed. Each figure is the median of several runs.
"""

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
sys.path.insert(0, str(HERE / "independent"))
sys.path.insert(0, str(APP))
from harness import Browser, Server  # noqa: E402

LIFT = ("from simulator.services import topology; "
        "topology.MAX_DEVICES = 400; topology.MAX_LINKS = 800; ")


class BenchServer(Server):
    """The ordinary development server, started with the size limits raised."""

    def start(self):
        code = (f"import sys; sys.path.insert(0, '.'); {LIFT}"
                "from django.core.management import execute_from_command_line as run; "
                "import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); "
                f"run(['manage.py', 'runserver', '127.0.0.1:{self.port}', '--noreload'])")
        with open(self.log, "a") as log:
            self.process = subprocess.Popen([sys.executable, "-c", code], cwd=APP, env=self.env,
                                            stdout=log, stderr=log)
        import urllib.request
        for _ in range(120):
            try:
                urllib.request.urlopen(self.base + "/", timeout=2)
                return
            except OSError:
                time.sleep(0.25)
        raise RuntimeError(f"server did not start; see {self.log}")


def network(size):
    """A tree of switches with hosts, plus spare links between neighbouring switches for STP to block."""
    switches = max(2, size // 10)
    devices, links, free = [], [], {}
    for n in range(switches):
        devices.append({"id": f"s{n}", "type": "switch", "name": f"SW{n}", "x": 160 + (n % 6) * 260,
                        "y": 80 + (n // 6) * 140, "stp": {"enabled": True}})
        free[f"s{n}"] = iter(f"Port{p}" for p in range(1, 25))

    def cable(a, b):
        links.append({"a": [a, next(free[a])], "b": [b, next(free[b])]})

    for n in range(1, switches):
        cable(f"s{(n - 1) // 3}", f"s{n}")
    for n in range(1, switches - 1, 2):
        cable(f"s{n}", f"s{n + 1}")
    top = 80 + ((switches - 1) // 6 + 1) * 140
    for n in range(size - switches):
        host = f"h{n}"
        devices.append({"id": host, "type": "pc", "name": f"PC{n}", "x": 80 + (n % 12) * 130,
                        "y": top + (n // 12) * 120, "gateway": "",
                        "interfaces": [{"name": "Eth0", "ip": f"10.0.{n // 250}.{n % 250 + 1}", "prefix": 16}]})
        free[host] = iter(["Eth0"])
        cable(host, f"s{n % switches}")
    return {"devices": devices, "links": links}


def median_ms(runs, work):
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        work()
        times.append((time.perf_counter() - start) * 1000)
    return round(statistics.median(times), 1)


def engine(size, runs):
    """The simulation on its own, without HTTP or a browser."""
    from simulator.services import simulation, topology

    document = topology.normalise(network(size))
    hosts = [d for d in document["devices"] if d["type"] == "pc"]
    destination = hosts[-1]["interfaces"][0]["ip"]
    result, _ = simulation.ping(document, None, hosts[0]["id"], destination)
    return document, {
        "devices": len(document["devices"]), "cables": len(document["links"]),
        "analyse_ms": median_ms(runs, lambda: simulation.analyse(document)),
        "ping_ms": median_ms(runs, lambda: simulation.ping(document, None, hosts[0]["id"], destination)),
        "stp_ms": median_ms(runs, lambda: simulation.bpdus(document)),
        "ping_events": len(result["events"]), "ping_ok": result["success"], "warning": result["warning"],
    }


def in_browser(browser, path, destination, runs):
    page = browser.page
    loads = []
    for _ in range(runs):
        start = time.perf_counter()
        browser.goto(path)
        page.locator("#nodes .node").first.wait_for()
        loads.append((time.perf_counter() - start) * 1000)
    session = page.context.new_cdp_session(page)
    session.send("Performance.enable")

    def heap():
        metrics = {m["name"]: m["value"] for m in session.send("Performance.getMetrics")["metrics"]}
        return round(metrics["JSHeapUsedSize"] / 1e6, 1)

    # Redraw of the whole canvas and panels, measured inside the page.
    render = page.evaluate("""(n) => { const t = []; for (let i = 0; i < n; i++) {
        const a = performance.now(); Sim.select([Sim.s.doc.devices[i % Sim.s.doc.devices.length].id]);
        document.body.offsetHeight; t.push(performance.now() - a); } t.sort((x, y) => x - y);
        return Math.round(t[Math.floor(n / 2)] * 10) / 10; }""", max(runs, 9))
    change = page.evaluate("""async (n) => { const t = []; for (let i = 0; i < n; i++) {
        const a = performance.now(); await Sim.apply((doc) => { doc.devices[0].name = `CORE${i}`; });
        t.push(performance.now() - a); } t.sort((x, y) => x - y);
        return Math.round(t[Math.floor(n / 2)] * 10) / 10; }""", runs)
    page.locator("#ping-destination").fill(destination)
    page.locator("#speed").fill("5")
    start = time.perf_counter()
    page.get_by_role("button", name="Step through ping").click()
    page.locator("#log tr").first.wait_for(timeout=60000)
    first_event = (time.perf_counter() - start) * 1000
    step = page.evaluate("""(n) => { const t = []; const b = document.querySelector('.playback [data-cmd="step"]');
        for (let i = 0; i < n; i++) { const a = performance.now(); b.click(); document.body.offsetHeight;
        t.push(performance.now() - a); } t.sort((x, y) => x - y); return Math.round(t[Math.floor(n / 2)] * 10) / 10; }""", 12)
    start = time.perf_counter()
    page.locator('[data-cmd="converge"]').click()
    page.get_by_text("simulated seconds have passed").wait_for(timeout=60000)
    converge = (time.perf_counter() - start) * 1000
    return {"load_ms": round(statistics.median(loads), 1), "select_ms": render, "change_ms": change,
            "ping_to_first_event_ms": round(first_event, 1), "playback_step_ms": step,
            "converge_ms": round(converge, 1), "js_heap_mb": heap()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="benchmark")
    parser.add_argument("--sizes", default="10,25,50,100")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    sizes = [int(s) for s in args.sizes.split(",")]

    server = BenchServer(args.out)
    os.environ["SUBNET_LAB_DB"] = server.env["SUBNET_LAB_DB"]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from learning.models import LearnerProfile
    from simulator.services import store, topology

    topology.MAX_DEVICES, topology.MAX_LINKS = 400, 800
    results = []
    for size in sizes:
        document, row = engine(size, args.runs)
        saved = store.create(LearnerProfile.local(), f"Benchmark {size}", document)
        browser = Browser(server)
        destination = [d for d in document["devices"] if d["type"] == "pc"][-1]["interfaces"][0]["ip"]
        try:
            row.update(in_browser(browser, f"/simulator/{saved.pk}/", destination, args.runs))
        except Exception as error:  # a size that does not work is a result, not a crash
            row["browser_error"] = str(error).splitlines()[0]
        row["problems"] = browser.problems[:3]
        browser.close()
        results.append(row)
        print(json.dumps(row), flush=True)
    report = {"python": platform.python_version(), "machine": f"{os.cpu_count()} CPUs, {platform.system()}",
              "runs": args.runs, "results": results, "server_errors": server.errors()[:5]}
    (server.out / "benchmark.json").write_text(json.dumps(report, indent=1))
    server.stop()


if __name__ == "__main__":
    main()
