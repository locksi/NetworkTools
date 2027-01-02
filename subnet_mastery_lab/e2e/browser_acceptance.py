"""Browser acceptance for Milestone 6: the 32-step workflow at one viewport size.

    python e2e/browser_acceptance.py desktop|tablet|mobile [--out DIR]

It starts its own server on a free port with its own new database, so your db.sqlite3 is not
touched, and restarts that server partway through to check persistence. Screenshots, the server
log and the database go to DIR (default: a new temporary folder). The exit code is 0 only if
every step passes with no script, request or server errors and no sideways page scroll.

Needs `pip install -r requirements-dev.txt` and `playwright install chromium`. Set
CHROMIUM_PATH to use a particular browser binary.

Steps 3, 28-31 read the expected answers and lab solutions from the application itself, and the
troubleshooting repair is applied as a whole document: this checks that the pages work, not
that a person could work the answers out.
"""
import argparse
import atexit
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

SIZES = {"desktop": (1440, 900), "tablet": (820, 1180), "mobile": (390, 844)}
parser = argparse.ArgumentParser(description="Run the browser acceptance workflow.")
parser.add_argument("size", choices=SIZES)
parser.add_argument("--out", help="folder for screenshots, server log and database")
args = parser.parse_args()

APP = str(Path(__file__).resolve().parent.parent)
size = args.size
VIEW = SIZES[size]
PHONE = VIEW[0] <= 900
OUT = Path(args.out or tempfile.mkdtemp(prefix="acceptance-")).resolve()
(OUT / "shots").mkdir(parents=True, exist_ok=True)
with socket.socket() as probe:      # a free port, so an old server is never tested by mistake
    probe.bind(("127.0.0.1", 0))
    PORT = probe.getsockname()[1]
DB = OUT / f"accept-{size}.sqlite3"
LOG = OUT / f"server-{size}.log"
BASE = f"http://127.0.0.1:{PORT}"
os.environ.update(SUBNET_LAB_DB=str(DB), DJANGO_SETTINGS_MODULE="config.settings", DJANGO_DEBUG="1",
                  DJANGO_ALLOWED_HOSTS="127.0.0.1", DJANGO_ALLOW_ASYNC_UNSAFE="1")
sys.path.insert(0, APP)
import django
django.setup()
from django.core.management import call_command
from playwright.sync_api import sync_playwright

DB.unlink(missing_ok=True)
call_command("migrate", verbosity=0)
sys.path.insert(0, str(Path(APP) / "e2e"))
import signin  # noqa: E402
signin.create(APP)
log = open(LOG, "w")


def serve():
    proc = subprocess.Popen([sys.executable, "manage.py", "runserver", f"127.0.0.1:{PORT}", "--noreload"],
                            cwd=APP, stdout=log, stderr=log)
    for _ in range(80):
        if proc.poll() is not None:
            break
        try:
            urllib.request.urlopen(BASE + "/", timeout=2)
            return proc
        except Exception:
            time.sleep(0.25)
    proc.terminate()
    raise RuntimeError(f"server did not start; see {LOG}")


from learning.models import QuestionAttempt
from learning.services import kinds
from simulator.services import fault_runs, lab_runs
from simulator.models import TroubleshootingAttempt, NetworkLabAttempt

errors, done, layout = [], [], []
server = serve()
atexit.register(lambda: server.poll() is None and server.terminate())
signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))     # so that atexit still runs


def step(n, text):
    done.append(n)
    print(f"[{size}] step {n}: {text}", flush=True)


def watch(pg):
    pg.on("pageerror", lambda e: errors.append(f"js: {e}"))
    pg.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text} {pg.url}"))
    pg.on("response", lambda r: r.status >= 400 and errors.append(f"http {r.status} {r.url}"))
    pg.on("requestfailed", lambda r: errors.append(f"failed {r.url} {r.failure}"))
    pg.on("dialog", lambda d: d.accept())


def shot(pg, name, full=False):
    over = pg.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    if over > 1:
        layout.append(f"{name}: page scrolls sideways by {over}px")
    pg.screenshot(path=OUT / "shots" / f"{size}-{name}.png", full_page=full)


def settle(pg, ms=450):
    pg.wait_for_load_state("networkidle")
    pg.evaluate("() => window.Sim ? Sim.flush() : null")
    pg.wait_for_timeout(ms)


def panel(pg, name, on=True):
    """On small screens the panels are sheets; open or close them by their toolbar button."""
    b = pg.locator(f'[data-panel="{name}"]')
    if b.count() and (b.get_attribute("aria-pressed") == "true") != on:
        b.click()
        pg.wait_for_timeout(150)


def ids(pg):
    return pg.evaluate("() => Object.fromEntries(Sim.s.doc.devices.map(d => [d.name, d.id]))")


def node(pg, name):
    return pg.locator(f'#nodes .node[data-id="{ids(pg)[name]}"]')


def canvas_clear(pg):
    if PHONE:
        for n in ("devices", "props", "lab"):
            panel(pg, n, False)


def select(pg, name):
    canvas_clear(pg)
    node(pg, name).click()
    panel(pg, "props", True)
    settle(pg, 150)


def add(pg, kind, fx, fy):
    panel(pg, "devices", True)
    pg.locator(f'.palette[data-type="{kind}"]').click()
    if PHONE:
        panel(pg, "devices", False)
    box = pg.locator("#canvas").bounding_box()
    pg.locator("#canvas").click(position={"x": box["width"] * fx, "y": box["height"] * fy})
    settle(pg, 250)


def port_dialog(pg, port):
    dialog = pg.locator("#port-dialog")
    if dialog.is_visible():
        pg.locator("#port-select").select_option(port)
        pg.get_by_role("button", name="Use this interface").click()
        pg.wait_for_timeout(120)


def cable(pg, a, pa, b, pb):
    canvas_clear(pg)
    before = pg.evaluate("() => Sim.s.doc.links.length")
    pg.locator('[data-cmd="connect"]').click()
    node(pg, a).click()
    port_dialog(pg, pa)
    node(pg, b).click()
    port_dialog(pg, pb)
    settle(pg, 300)
    assert pg.evaluate("() => Sim.s.doc.links.length") == before + 1, f"cable {a}-{b} not made"


def host_ip(pg, name, ip, gateway=""):
    select(pg, name)
    form = pg.locator('[data-area="props"] form.device-form').first
    form.locator('input[name="ip:Eth0"]').fill(ip)
    form.locator('input[name="prefix:Eth0"]').fill("/24")
    if gateway:
        form.locator('input[name="gateway"]').fill(gateway)
    form.get_by_role("button", name="Apply changes").click()
    settle(pg, 300)


def tab(pg, name):
    pg.get_by_role("tab", name=name, exact=True).click()
    pg.wait_for_timeout(150)


def vlan(pg, switch, number, name):
    select(pg, switch)
    tab(pg, "VLANs")
    pg.locator('input[name="id"]').fill(str(number))
    pg.locator('input[name="name"]').fill(name)
    pg.get_by_role("button", name="Create VLAN").click()
    settle(pg, 250)


def access_ports(pg, switch, ports, number):
    select(pg, switch)
    tab(pg, "Interfaces")
    pg.get_by_role("button", name="Clear", exact=True).click()
    for p in ports:
        pg.get_by_label(f"Select {p}", exact=True).check()
    form = pg.locator("form.bulk")
    form.locator('select[name="mode"]').select_option("access")
    form.locator('input[name="vlan"]').fill(str(number))
    form.get_by_role("button", name="Apply to").click()
    settle(pg, 250)


def trunk(pg, switch, port):
    select(pg, switch)
    tab(pg, "Trunks")
    pg.get_by_label("Port to make a trunk").select_option(port)
    pg.get_by_role("button", name="Set as trunk").click()
    settle(pg, 250)


def ping(pg, source, destination, shot_name=None):
    canvas_clear(pg)
    panel(pg, "events", True)
    pg.locator("#ping-source").select_option(ids(pg)[source])
    pg.locator("#ping-destination").fill(destination)
    pg.locator("#speed").fill("5")
    pg.locator("#ping-form button[type=submit]").click()
    settle(pg, 500)
    try:
        pg.locator("#results strong").first.wait_for(timeout=90000)
    except Exception:
        shot(pg, "debug")
        print("RESULTS", pg.locator("#results").inner_text(), "MSG", pg.locator("#sim-message").inner_text(), "SRC", pg.locator("#ping-source").input_value(), pg.locator("#ping-destination").input_value(), errors)
        raise
    text = pg.locator("#results strong").first.inner_text()
    if shot_name:
        shot(pg, shot_name)
    return text.startswith("Ping succeeded")


def converge(pg):
    canvas_clear(pg)
    pg.locator('[data-cmd="converge"]').click()
    settle(pg, 700)
    pg.locator('[data-cmd="converge"]').click()
    settle(pg, 700)


def add_sub(pg, router, number, ip):
    select(pg, router)
    form = pg.locator(".subinterfaces form")
    form.locator('input[name="number"]').fill(str(number))
    form.locator('input[name="vlan"]').fill(str(number))
    form.locator('input[name="ip"]').fill(ip)
    form.locator('input[name="prefix"]').fill("/24")
    form.get_by_role("button", name="Add subinterface").click()
    settle(pg, 300)


def answer_question(pg):
    attempt_id = int(pg.locator('form.answer input[name="attempt"]').get_attribute("value"))
    attempt = QuestionAttempt.objects.get(pk=attempt_id)
    value = kinds.get(attempt.qtype).expected(attempt)["answer"]
    boxes = pg.locator('form.answer input[name="answer"]')
    kind = boxes.first.get_attribute("type")
    if kind == "checkbox":
        for v in value.split(","):
            pg.locator(f'form.answer input[name="answer"][value="{v}"]').check()
        pg.locator('form.answer button[type="submit"]:not([name])').click()
    elif kind == "radio":
        pg.locator(f'form.answer input[name="answer"][value="{value}"]').check()
        pg.locator('form.answer button[type="submit"]:not([name])').click()
    else:
        button = pg.locator(f'form.answer button[name="answer"][value="{value}"]')
        if button.count():
            button.click()
        else:
            boxes.first.fill(value)
            boxes.first.press("Enter")
    pg.wait_for_load_state("networkidle")


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
    context = browser.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, device_scale_factor=1,
                                  has_touch=False)
    pg = context.new_page()
    signin.sign_in(pg, BASE)
    watch(pg)

    pg.goto(BASE + "/"); shot(pg, "01-dashboard", True); step(1, "launched")
    pg.goto(BASE + "/academy/"); shot(pg, "02-academy", True); step(2, "academy")

    # 3: a complete VLAN lesson: read, predict, pass the assessment
    pg.goto(BASE + "/academy/net06/"); shot(pg, "03-lesson", True)
    pg.locator('input[name="receivers"][value="c"]').check()
    pg.locator('form:has(input[name="receivers"]) button').click(); pg.wait_for_load_state("networkidle")
    assert "Correct" in pg.content()
    pg.locator('form[action$="/academy/net06/assess/"] button').first.click(); pg.wait_for_load_state("networkidle")
    shot(pg, "03-assessment-question", True)
    for _ in range(12):
        if pg.locator("form.answer").count():
            answer_question(pg)
        else:
            break
    assert "Module completed" in pg.content(), pg.locator("main").inner_text()[:600]
    shot(pg, "03-assessment-result", True); step(3, "VLAN lesson completed")

    pg.goto(BASE + "/simulator/")
    form = pg.locator("form").filter(has=pg.locator("input[name=name]")).first
    form.locator("input[name=name]").fill("Acceptance campus")
    form.locator("button[type=submit], button:not([type])").first.click()
    pg.wait_for_load_state("networkidle"); settle(pg)
    workspace = pg.url; step(4, "simulator workspace open")

    for i, (fx, fy) in enumerate(((0.12, 0.8), (0.34, 0.8), (0.64, 0.8), (0.88, 0.8))):
        add(pg, "pc", fx, fy)
    step(5, "four PCs added")
    add(pg, "switch", 0.25, 0.48); add(pg, "switch", 0.75, 0.48); step(6, "two switches")
    add(pg, "router", 0.25, 0.14); step(7, "router")
    assert sorted(ids(pg)) == ["PC1", "PC2", "PC3", "PC4", "R1", "SW1", "SW2"], ids(pg)
    cable(pg, "PC1", "Eth0", "SW1", "Port1"); cable(pg, "PC2", "Eth0", "SW1", "Port2")
    cable(pg, "PC3", "Eth0", "SW2", "Port1"); cable(pg, "PC4", "Eth0", "SW2", "Port2")
    cable(pg, "SW1", "Port24", "SW2", "Port24"); cable(pg, "R1", "Gi0/0", "SW1", "Port23")
    for n, ip, gw in (("PC1", "192.168.10.11", "192.168.10.1"), ("PC2", "192.168.20.12", "192.168.20.1"),
                      ("PC3", "192.168.10.13", "192.168.10.1"), ("PC4", "192.168.20.14", "192.168.20.1")):
        host_ip(pg, n, ip, gw)
    step(8, "cabled and addressed")
    for sw in ("SW1", "SW2"):
        vlan(pg, sw, 10, "Sales"); vlan(pg, sw, 20, "Engineering")
    shot(pg, "09-vlans"); step(9, "VLANs 10 and 20")
    for sw in ("SW1", "SW2"):
        access_ports(pg, sw, ["Port1"], 10); access_ports(pg, sw, ["Port2"], 20)
    shot(pg, "10-interfaces"); step(10, "access ports")
    trunk(pg, "SW1", "Port24"); trunk(pg, "SW2", "Port24"); shot(pg, "11-trunks"); step(11, "trunk")
    converge(pg)
    assert ping(pg, "PC1", "192.168.10.13", "12-same-vlan"), "same VLAN ping failed"
    step(12, "same-VLAN connectivity")
    assert not ping(pg, "PC1", "192.168.20.14", "13-isolation"), "VLANs not isolated"
    step(13, "isolation")
    assert ping(pg, "PC1", "192.168.10.13")
    n = pg.evaluate("() => +document.getElementById('jump').max")
    tagged = False
    for i in range(1, n + 1):
        pg.locator("#jump").fill(str(i)); pg.locator("#jump").dispatch_event("change")
        pg.wait_for_timeout(60)
        if "0x8100" in pg.locator("#detail").inner_text():
            tagged = True
            break
    assert tagged, "no tagged frame found"
    pg.get_by_role("button", name="TPID").first.click()
    pg.locator("#detail").scroll_into_view_if_needed()
    shot(pg, "14-tagged-frame"); step(14, "tagged frame inspected")

    trunk(pg, "SW1", "Port23")
    add_sub(pg, "R1", 10, "192.168.10.1"); add_sub(pg, "R1", 20, "192.168.20.1")
    shot(pg, "15-router-on-a-stick"); step(15, "router-on-a-stick")
    converge(pg)
    assert ping(pg, "PC1", "192.168.20.14", "16-inter-vlan"), "inter-VLAN ping failed"
    step(16, "inter-VLAN connectivity")

    select(pg, "R1")
    pg.locator('[data-area="props"]').get_by_role("button", name="Delete", exact=True).first.click(); settle(pg)
    add(pg, "l3switch", 0.5, 0.14)
    core = next(n for n in ids(pg) if n not in ("PC1", "PC2", "PC3", "PC4", "SW1", "SW2"))
    cable(pg, core, "Port1", "SW1", "Port23")
    vlan(pg, core, 10, "Sales"); vlan(pg, core, 20, "Engineering"); trunk(pg, core, "Port1")
    step(17, "multilayer switch in place of the router")
    select(pg, core); tab(pg, "Routing")
    for v in (10, 20):
        form = pg.locator('form:has(h3:text("Add a VLAN interface"))')
        form.locator('input[name="vlan"]').fill(str(v))
        form.locator('input[name="ip"]').fill(f"192.168.{v}.1")
        form.locator('input[name="prefix"]').fill("/24")
        form.get_by_role("button", name="Add interface").click(); settle(pg, 350)
    pg.get_by_label("IP routing enabled").check(); settle(pg, 350)
    shot(pg, "18-svis"); step(18, "SVIs and IP routing")
    converge(pg)
    assert ping(pg, "PC1", "192.168.20.14", "19-l3-routing"), "L3 switch routing failed"
    assert ping(pg, "PC4", "192.168.10.11")
    step(19, "routing verified")

    cable(pg, core, "Port2", "SW2", "Port23")
    trunk(pg, core, "Port2"); trunk(pg, "SW2", "Port23")
    step(20, "redundant link")
    converge(pg)
    blocked = pg.evaluate("""() => Object.entries(Sim.s.state.stp).flatMap(([d, i]) =>
        Object.entries(i.ports).filter(([, p]) => p.role === 'blocked').map(([port]) => [d, port]))""")
    assert len(blocked) == 1, blocked
    names = {v: k for k, v in ids(pg).items()}
    owner = names[blocked[0][0]]
    select(pg, owner); tab(pg, "Spanning Tree"); shot(pg, "21-blocking")
    step(21, f"blocking port on {owner} {blocked[0][1]}")

    root_port = pg.evaluate("id => Sim.s.state.stp[id].root_port", blocked[0][0])
    index = pg.evaluate("""([d, p]) => Sim.s.doc.links.findIndex(l => (l.a[0]===d && l.a[1]===p) || (l.b[0]===d && l.b[1]===p))""",
                        [blocked[0][0], root_port])
    canvas_clear(pg)
    before = pg.evaluate("() => Sim.s.doc.links.length")
    pg.locator(f'#links .link[data-link="{index}"]').focus()
    pg.keyboard.press("Enter")
    panel(pg, "props", True)
    pg.get_by_role("button", name="Remove cable").click(); settle(pg)
    assert pg.evaluate("() => Sim.s.doc.links.length") == before - 1
    shot(pg, "22-link-removed"); step(22, "forwarding link disconnected")
    converge(pg)
    now = pg.evaluate("id => Sim.s.state.stp[id].ports", blocked[0][0])[blocked[0][1]]
    assert now["state"] == "forwarding", now
    assert ping(pg, "PC1", "192.168.20.14", "23-reconverged"), "did not recover"
    step(23, "reconverged and reachable")

    canvas_clear(pg)
    pg.locator('[data-cmd="save"]').click(); settle(pg, 700)
    assert pg.locator("#save-state").inner_text() == "Saved"
    saved = pg.evaluate("() => Sim.s.doc"); step(24, "saved")
    server.terminate(); server.wait(10)
    server = serve(); step(25, "Django restarted")
    pg.goto(workspace); pg.wait_for_load_state("networkidle"); settle(pg, 900); step(26, "reopened")
    assert pg.evaluate("() => Sim.s.doc") == saved, "document changed across restart"
    assert ping(pg, "PC1", "192.168.20.14")
    canvas_clear(pg); panel(pg, "events", False); pg.locator('[data-cmd="fit"]').click(); pg.wait_for_timeout(300)
    shot(pg, "27-persisted"); step(27, "persistence verified")

    # 28: guided lab through the real controls
    pg.goto(BASE + "/simulator/labs/"); shot(pg, "28-labs")
    pg.locator('#lab-sw-access button[value="guided"]').click(); pg.wait_for_load_state("networkidle"); settle(pg)
    attempt = NetworkLabAttempt.objects.get(slug="sw-access")
    content = lab_runs.built(attempt)
    wanted = {o["device"]: o["vlan"] for o in content["objectives"] if o["type"] == "member"}
    for number in sorted(set(wanted.values())):
        ports = [f"Port{'abcd'.index(h) + 1}" for h, v in wanted.items() if v == number]
        access_ports(pg, "SW1", ports, number)
    canvas_clear(pg); panel(pg, "lab", True)
    pg.get_by_role("button", name="Check my network").click(); settle(pg, 900)
    assert "All requirements met" in pg.locator('[data-area="lab"]').inner_text(), pg.locator('[data-area="lab"]').inner_text()
    shot(pg, "28-guided-lab"); step(28, "guided lab passed")

    pg.goto(BASE + "/simulator/labs/")
    pg.locator('#lab-sw-vlan button[value="independent"]').click(); pg.wait_for_load_state("networkidle"); settle(pg)
    attempt = NetworkLabAttempt.objects.get(slug="sw-vlan")
    content = lab_runs.built(attempt)
    for o in content["objectives"]:
        if o["type"] == "vlan":
            vlan(pg, "SW1", o["vlan"], f"Group{o['vlan']}")
    canvas_clear(pg); panel(pg, "lab", True)
    for o in content["objectives"]:
        if o["type"] == "question":
            pg.locator(f'input[name="q-{o["id"]}"][value="{o["answer"]}"]').first.check()
    pg.get_by_role("button", name="Check my network").click(); settle(pg, 900)
    assert "Completed independently" in pg.locator('[data-area="lab"]').inner_text(), pg.locator('[data-area="lab"]').inner_text()
    shot(pg, "29-independent-lab"); step(29, "independent lab passed")

    # 30: troubleshooting; the repair is applied as a whole document
    pg.goto(BASE + "/simulator/troubleshoot/"); shot(pg, "30-troubleshooting-menu", True)
    pg.locator('form:has(input[value="intermediate"]) button').click(); pg.wait_for_load_state("networkidle"); settle(pg)
    fault = TroubleshootingAttempt.objects.get()
    scenario = fault_runs.built(fault)
    canvas_clear(pg); panel(pg, "lab", True)
    pg.get_by_role("button", name="Show a hint").click(); settle(pg)
    pg.get_by_role("button", name="Check my network").click(); settle(pg, 900)
    assert "Not yet" in pg.locator('[data-area="lab"]').inner_text()
    shot(pg, "30-troubleshooting-faulty")
    pg.evaluate("doc => Sim.apply(d => { d.devices = doc.devices; d.links = doc.links; })", scenario["solution"]); settle(pg, 900)
    canvas_clear(pg); panel(pg, "lab", True)
    pg.get_by_role("button", name="Check my network").click(); settle(pg, 900)
    assert "All requirements met" in pg.locator('[data-area="lab"]').inner_text(), pg.locator('[data-area="lab"]').inner_text()
    shot(pg, "30-troubleshooting-solved"); step(30, f"troubleshooting solved ({len(scenario['faults'])} faults)")

    pg.goto(BASE + "/academy/net07/")
    pg.locator('form[action$="/academy/net07/assess/"] button').first.click(); pg.wait_for_load_state("networkidle")
    for _ in range(12):
        if pg.locator("form.answer").count():
            answer_question(pg)
        else:
            break
    assert "Module completed" in pg.content(); step(31, "assessment passed")

    pg.goto(BASE + "/"); body = pg.locator("main").inner_text()
    assert "Create a VLAN" in body and "Intermediate troubleshooting" in body
    shot(pg, "32-dashboard", True)
    pg.goto(BASE + "/performance/"); shot(pg, "32-module-progress", True)
    pg.goto(BASE + "/map/"); pg.wait_for_timeout(500); shot(pg, "32-knowledge-map", True)
    pg.goto(BASE + "/review/"); shot(pg, "32-reviews", True)
    pg.goto(BASE + "/progress/"); shot(pg, "32-progress", True)
    step(32, "dashboard and review updated")
    pg.locator("#theme-toggle").click(); pg.goto(BASE + "/"); shot(pg, "33-dark-dashboard")
    pg.goto(workspace); settle(pg, 900); shot(pg, "33-dark-workspace")
    browser.close()

server.terminate()
server.wait(10)
server_errors = [line for line in LOG.read_text(errors="replace").splitlines()
                 if "Traceback" in line or '" 500 ' in line]
print("steps", len(done), "errors", errors, "server", server_errors, "layout", layout)
print("output in", OUT)
sys.exit(1 if errors or server_errors or layout or set(done) != set(range(1, 33)) else 0)
