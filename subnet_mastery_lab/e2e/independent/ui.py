"""What a learner can do in a lab workspace, as page interactions. Each action is logged."""
import re


class Workspace:
    def __init__(self, browser):
        self.b, self.pg, self.actions = browser, browser.page, []

    def log(self, text):
        self.actions.append(text)

    def settle(self):
        self.b.settle()

    # --- reading the page -----------------------------------------------------------
    @property
    def panel(self):
        return self.pg.locator('[data-area="lab"]')

    def brief(self):
        return self.panel.inner_text()

    def tasks(self):
        return self.panel.locator("h3:text-is('Required') + ul li").all_inner_texts()

    def task(self, pattern):
        """The first requirement matching a pattern; returns its groups."""
        for text in self.tasks():
            found = re.search(pattern, text)
            if found:
                return found.groups()
        raise AssertionError(f"no requirement matches {pattern!r}: {self.tasks()}")

    def devices(self):
        """Device names on the canvas, from their accessible labels."""
        labels = self.pg.locator("#nodes .node").evaluate_all("els => els.map(e => e.getAttribute('aria-label'))")
        return [label.split(",")[0] for label in labels]

    def node(self, name):
        return self.pg.locator(f'#nodes .node[aria-label^="{name}, "]')

    # --- selection and device forms ---------------------------------------------------
    def select(self, name):
        self.node(name).locator("circle.halo").click()
        self.settle()

    @property
    def form(self):
        return self.pg.locator('[data-area="props"] form.device-form').first

    def iface(self, name):
        """The form section for one interface of the selected host or router."""
        return self.form.locator("fieldset").filter(has=self.pg.locator(f'legend:text-is("{name}")'))

    def read_host(self, name, port="Eth0"):
        self.select(name)
        values = {"ip": self.form.locator(f'input[name="ip:{port}"]').input_value(),
                  "prefix": self.form.locator(f'input[name="prefix:{port}"]').input_value()}
        gateway = self.form.locator('input[name="gateway"]')
        values["gateway"] = gateway.input_value() if gateway.count() else ""
        return values

    def address(self, name, ip=None, prefix=None, gateway=None, port="Eth0"):
        self.select(name)
        if ip is not None:
            self.form.locator(f'input[name="ip:{port}"]').fill(ip)
        if prefix is not None:
            self.form.locator(f'input[name="prefix:{port}"]').fill(prefix)
        if gateway is not None:
            self.form.locator('input[name="gateway"]').fill(gateway)
        self.form.get_by_role("button", name="Apply changes").click()
        self.settle()
        changes = [f"{k} {v}" for k, v in (("IP", ip), ("mask", prefix), ("gateway", gateway)) if v is not None]
        self.log(f"{name} {port}: set {', '.join(changes)}")

    def peer_of(self, name, port):
        """(device, port) cabled to an interface of the selected host or router, or None."""
        self.select(name)
        text = self.iface(port).locator("p", has_text="Cabled to")
        if not text.count():
            return None
        return tuple(text.inner_text().removeprefix("Cabled to ").rsplit(" ", 1))

    def routes(self, name):
        self.select(name)
        return self.pg.locator('[data-area="props"] form.device-form p.route span').all_inner_texts()

    def add_route(self, router, destination, next_hop):
        self.select(router)
        self.form.locator('input[name="route-prefix"]').fill(destination)
        self.form.locator('input[name="route-hop"]').fill(next_hop)
        self.form.get_by_role("button", name="Apply changes").click()
        self.settle()
        self.log(f"{router}: add route {destination} via {next_hop}")

    def remove_routes(self, router):
        self.select(router)
        buttons = self.form.locator("p.route button")
        while buttons.count():
            buttons.first.click()
            self.settle()
            self.log(f"{router}: remove a static route")

    # --- cables ---------------------------------------------------------------------
    def _choose_port(self, port):
        self.pg.wait_for_timeout(100)
        dialog = self.pg.locator("#port-dialog")
        if dialog.is_visible():
            self.pg.locator("#port-select").select_option(port)
            self.pg.get_by_role("button", name="Use this interface").click()
            self.pg.wait_for_timeout(100)

    def cable(self, a, port_a, b, port_b):
        links = self.pg.locator("#links .link").count()
        self.pg.get_by_role("button", name="Connect", exact=True).click()
        self.node(a).locator("circle.halo").click()
        self._choose_port(port_a)
        self.node(b).locator("circle.halo").click()
        self._choose_port(port_b)
        self.settle()
        assert self.pg.locator("#links .link").count() == links + 1, f"no cable was made {a}-{b}"
        self.log(f"cable {a} {port_a} to {b} {port_b}")

    def unplug(self, host, port="Eth0"):
        self.select(host)
        self.iface(port).get_by_role("button", name="Disconnect").click()
        self.settle()
        self.log(f"unplug {host} {port}")

    # --- switches -----------------------------------------------------------------
    def tab(self, switch, name):
        self.select(switch)
        self.pg.get_by_role("tab", name=name, exact=True).click()
        self.pg.wait_for_timeout(80)

    def _rows(self, table):
        return [row.locator("td").all_inner_texts() for row in table.locator("tbody tr").all()]

    def ports(self, switch):
        """{port: {mode, detail, peer}} from the Interfaces tab."""
        self.tab(switch, "Interfaces")
        table = self.pg.locator('[data-area="props"] table').first
        return {r[1]: {"state": r[2], "mode": r[3], "detail": r[4], "peer": None if r[5] == "—" else r[5]}
                for r in self._rows(table)}

    def port_to(self, switch, device):
        """The port of ``switch`` that is cabled to ``device``."""
        for port, row in self.ports(switch).items():
            if row["peer"] and row["peer"].rsplit(" ", 1)[0] == device:
                return port
        raise AssertionError(f"{switch} has no cable to {device}")

    def configure(self, switch, ports, mode="", admin="", vlan="", native="", allowed="", cost=""):
        self.tab(switch, "Interfaces")
        self.pg.get_by_role("button", name="Clear", exact=True).click()
        for port in ports:
            self.pg.get_by_label(f"Select {port}", exact=True).check()
        form = self.pg.locator("form.bulk")
        if mode:
            form.locator('select[name="mode"]').select_option(mode)
        if admin:
            form.locator('select[name="admin"]').select_option(admin)
        for name, value in (("vlan", vlan), ("native", native), ("allowed", allowed), ("cost", cost)):
            if value != "":
                form.locator(f'input[name="{name}"]').fill(str(value))
        form.get_by_role("button", name="Apply to").click()
        self.settle()
        settings = {"mode": mode, "state": admin, "VLAN": vlan, "native": native, "allowed": allowed, "cost": cost}
        self.log(f"{switch} {'+'.join(ports)}: " + ", ".join(f"{k} {v}" for k, v in settings.items() if v != ""))

    def vlans(self, switch):
        """VLAN ids listed on the VLANs tab."""
        self.tab(switch, "VLANs")
        return [int(r.locator("td").first.inner_text()) for r in
                self.pg.locator('[data-area="props"] table').first.locator("tbody tr").all()]

    def add_vlan(self, switch, number, name=""):
        self.tab(switch, "VLANs")
        self.pg.locator('input[name="id"]').fill(str(number))
        self.pg.locator('input[name="name"]').fill(name or f"V{number}")
        self.pg.get_by_role("button", name="Create VLAN").click()
        self.settle()
        self.log(f"{switch}: create VLAN {number}")

    def stp(self, switch, enabled=None, priority=None):
        self.tab(switch, "Spanning Tree")
        if enabled is not None:
            self.pg.locator('p.check:has-text("Spanning Tree enabled") input').set_checked(enabled)
            self.settle()
            self.log(f"{switch}: Spanning Tree {'on' if enabled else 'off'}")
        if priority is not None:
            self.pg.locator('[data-area="props"] label.field:has-text("Bridge priority") select').select_option(str(priority))
            self.settle()
            self.log(f"{switch}: bridge priority {priority}")

    def spanning_tree(self, switch):
        """What the Spanning Tree tab reports: {'root': bool, 'roles': {port: role}}."""
        self.tab(switch, "Spanning Tree")
        tables = self.pg.locator('[data-area="props"] table')
        facts = {r[0]: r[1] for r in self._rows(tables.nth(0))}
        roles = {r[0]: r[1] for r in self._rows(tables.nth(1))}
        return {"root": "this switch" in facts["Root ID"], "roles": roles}

    # --- routing -----------------------------------------------------------------
    def ip_routing(self, switch, on=True):
        self.tab(switch, "Routing")
        self.pg.locator('p.check:has-text("IP routing enabled") input').set_checked(on)
        self.settle()
        self.log(f"{switch}: IP routing {'on' if on else 'off'}")

    def add_svi(self, switch, vlan, ip, prefix="/24"):
        self.tab(switch, "Routing")
        form = self.pg.locator('form:has(h3:text("Add a VLAN interface"))')
        for name, value in (("vlan", str(vlan)), ("ip", ip), ("prefix", prefix)):
            form.locator(f'input[name="{name}"]').fill(value)
        form.get_by_role("button", name="Add interface").click()
        self.settle()
        self.log(f"{switch}: add interface Vlan{vlan} {ip}{prefix}")

    def _fieldset(self, legend):
        return self.pg.locator('[data-area="props"] fieldset').filter(has=self.pg.locator(f'legend:text-is("{legend}")'))

    def svis(self, switch):
        self.tab(switch, "Routing")
        legends = self.pg.locator('[data-area="props"] fieldset legend').all_inner_texts()
        return [int(t[4:]) for t in legends if t.startswith("Vlan")]

    def enable_svi(self, switch, vlan):
        self.tab(switch, "Routing")
        self._fieldset(f"Vlan{vlan}").locator('p.check:has-text("Enabled") input').set_checked(True)
        self.settle()
        self.log(f"{switch}: enable Vlan{vlan}")

    def subinterfaces(self, router):
        self.select(router)
        return self.pg.locator(".subinterfaces fieldset legend").all_inner_texts()

    def remove_subinterfaces(self, router):
        self.select(router)
        buttons = self.pg.locator(".subinterfaces fieldset button", has_text="Remove")
        while buttons.count():
            buttons.first.click()
            self.settle()
        self.log(f"{router}: remove subinterfaces")

    def add_sub(self, router, number, vlan, ip, prefix="/24", parent="Gi0/0"):
        self.select(router)
        form = self.pg.locator(".subinterfaces form")
        form.locator('select[name="parent"]').select_option(parent)
        for name, value in (("number", str(number)), ("vlan", str(vlan)), ("ip", ip), ("prefix", prefix)):
            form.locator(f'input[name="{name}"]').fill(value)
        form.get_by_role("button", name="Add subinterface").click()
        self.settle()
        self.log(f"{router}: add {parent}.{number} for VLAN {vlan}, {ip}{prefix}")

    # --- running and grading -------------------------------------------------------
    def converge(self, times=2):
        for _ in range(times):
            self.pg.get_by_role("button", name="Converge STP").click()
            self.settle()
        self.log("let Spanning Tree converge")

    def ping(self, source, destination):
        self.pg.locator("#ping-source").select_option(label=source)
        self.pg.locator("#ping-destination").fill(destination)
        self.pg.locator("#speed").fill("5")
        self.pg.get_by_role("button", name="Run ping").click()
        result = self.pg.locator("#results strong").first
        self.settle()
        result.wait_for(timeout=60000)
        ok = result.inner_text().startswith("Ping succeeded")
        self.log(f"ping {destination} from {source}: {'succeeded' if ok else 'failed'}")
        return ok

    def answer(self, question, choice):
        box = self.panel.locator("fieldset").filter(has=self.pg.locator("legend", has_text=question))
        box.locator("label").filter(has_text=re.compile(rf"^\s*{re.escape(choice)}\s*$")).locator("input").check()
        self.log(f"answer “{question}”: {choice}")

    def check(self):
        """Press Check my network; returns (all passed, [(passed, text)])."""
        self.pg.get_by_role("button", name="Check my network").click()
        self.settle()
        box = self.panel.locator(".results")
        box.wait_for()
        rows = box.locator("ul.checks li").evaluate_all("els => els.map(e => [e.className, e.innerText])")
        results = [(cls == "ok", re.sub(r"^[✓✗]\s*", "", text)) for cls, text in rows]
        passed = box.locator("p strong").inner_text() == "All requirements met"
        self.log(f"check my network: {'all met' if passed else str(sum(not ok for ok, _ in results)) + ' not met'}")
        return passed, results
