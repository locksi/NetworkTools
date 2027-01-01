"""Complete enterprise networks that work: starting points for practice, labs, faults and challenges.

A builder makes one network from a seed. The seed chooses addresses, VLAN numbers, names and where
hosts are plugged in. The structure, which is what a layout teaches, is always the same.
"""

import random
from dataclasses import dataclass

from . import configuration
from .labs import cabled
from .scenes import access, document, host, router, sub, svi, switch, trunk
from .switch_labs import root_is, root_port, stp_on, subif, trunked

TENS = tuple(range(10, 100, 10))    # VLAN numbers; each is also the third octet of its network
MANAGEMENT = 99
UNUSED = 999                        # a native VLAN that nothing else uses


@dataclass(frozen=True)
class Layout:
    slug: str
    title: str
    summary: str
    make: object

    def build(self, seed):
        """The network for one seed.

        ``document`` is the network; ``story`` and ``notes`` explain it; ``plan`` is its addressing;
        ``goals`` are objectives for ``grading``; ``failures`` lists what may fail and what is lost then.
        """
        return {"slug": self.slug, "title": self.title, **self.make(random.Random(f"{self.slug}/{seed}"))}


@dataclass(frozen=True)
class Lan:
    """One network: its VLAN, its purpose and the device that routes it ("" when it is isolated)."""
    vlan: int
    purpose: str
    base: str               # "10.20.30."
    router: str = ""

    @property
    def gateway(self):
        return f"{self.base}1" if self.router else ""

    def at(self, last):
        return f"{self.base}{last}/24"

    def row(self):
        return {"vlan": self.vlan, "purpose": self.purpose, "network": f"{self.base}0/24", "gateway": self.gateway,
                "router": self.router}


def _lans(base, *rows):
    return [Lan(number, purpose, f"{base}{number}.", at) for number, purpose, at in rows]


# --- objectives ---------------------------------------------------------------------

def reach(a, b, text, network=""):
    """``b`` itself answers ``a``: on its address in ``network`` when it has several."""
    return {"type": "reach", "a": a, "b": b, "network": network, "text": text}


def apart(a, b, text, network=""):
    """``a`` gets no answer from ``b``."""
    return {"type": "apart", "a": a, "b": b, "network": network, "text": text}


def keeps(a, b, pairs, text, network=""):
    """``a`` still reaches ``b`` with any one cable between these pairs of devices removed."""
    return {"type": "survives", "a": a, "b": b, "cut": [list(p) for p in pairs], "network": network, "text": text}


def recovers(a, b, cut, seconds, text, network=""):
    """``b`` answers ``a`` again within so many seconds after a cable between two devices fails."""
    return {"type": "recovers", "a": a, "b": b, "cut": list(cut), "seconds": seconds, "network": network,
            "text": text}


def every(goals, text):
    """Several objectives of one kind shown as one. A failure names each that is not met."""
    return {"type": "every", "goals": goals, "text": text}


def persists(goals):
    """What works now still works after every network device has restarted."""
    return {"type": "persists", "goals": goals, "text": "Everything still works after every device restarts"}


# --- putting a network together -------------------------------------------------------

class Draft:
    """Collects devices and cables. The settings of a port follow from what is plugged into it."""

    def __init__(self, native=1, rstp=False):
        self.native, self.rstp = native, rstp
        self.devices, self.cables, self.ports, self.names = [], [], {}, {}

    def _port(self, socket, **settings):
        device_id, _, port = socket.partition(":")
        if port.startswith("Port"):
            self.ports.setdefault(device_id, {})[port] = settings

    def _add(self, device):
        self.devices.append(device)
        self.names[device["id"]] = device["name"]

    def host(self, device_id, name, x, y, lan, last, socket, kind="pc"):
        self._add(host(device_id, x, y, lan.at(last), lan.gateway, kind, name))
        self.cables.append((device_id, socket))
        self._port(socket, edge=True, **access(lan.vlan))

    def switch(self, device_id, name, x, y, lans, kind="switch", priority=32768, manage=None, **extra):
        """``manage`` is (network, last octet): the address a layer 2 switch is managed on."""
        if manage:
            lan, last = manage
            extra.update(svis=[svi(lan.vlan, lan.at(last))], gateway=lan.gateway)
        self._add(switch(device_id, x, y, [{"id": lan.vlan, "name": lan.purpose} for lan in lans], priority=priority,
                         name=name, kind=kind, **extra))

    def router(self, device_id, name, x, y, **extra):
        self._add(router(device_id, x, y, name=name, **extra))

    def trunk(self, a, b, lans):
        """A tagged link between two switches, or a switch and a router. Returns its ends."""
        allowed = ",".join(str(lan.vlan) for lan in lans)
        for end in (a, b):
            self._port(end, **trunk(self.native, allowed))
        return self._cable(a, b)

    def patch(self, a, b, lan=None):
        """A link that carries one network untagged: an access port at any end that is a switch."""
        for end in (a, b):
            self._port(end, **(access(lan.vlan) if lan else {}))
        return self._cable(a, b)

    def _cable(self, a, b):
        self.cables.append((a, b))
        return [a.split(":"), b.split(":")]

    def document(self):
        for device in self.devices:
            if "stp" in device:
                device["interfaces"] = [{"name": n, **s} for n, s in self.ports.get(device["id"], {}).items()]
                if self.rstp:
                    device["stp"]["mode"] = "rstp"
        return configuration.saved_everywhere(document(self.devices, *self.cables))

    # Objectives, worded with the names on the canvas.
    def can(self, a, b, network=""):
        return reach(a, b, f"{self.names[a]} can reach {self.names[b]}", network)

    def cannot(self, a, b, network=""):
        return apart(a, b, f"{self.names[a]} cannot reach {self.names[b]}", network)

    def manages(self, a, *switches):
        goals = [reach(a, s, self.names[s]) for s in switches]
        return every(goals, f"{self.names[a]} can reach the management address of every switch")


def _result(draft, story, lans, goals, notes, failures=(), links=()):
    """``links`` are plan rows for networks that are not VLANs, such as those between routers."""
    return {"story": story, "document": draft.document(), "plan": [lan.row() for lan in lans] + list(links),
            "goals": goals + [persists(goals)], "notes": notes, "failures": list(failures)}


def _failure(text, cut=(), off=(), lost=()):
    """Any one of the cables in ``cut``, or the devices ``off``. Only goals about ``lost`` devices may then fail."""
    return {"text": text, "cut": list(cut), "off": list(off), "lost": list(lost)}


def _sockets(rng, count, top=20):
    """Distinct switch port names, lowest first."""
    return iter([f"Port{n}" for n in sorted(rng.sample(range(1, top + 1), count))])


def _numbers(rng, count):
    return sorted(rng.sample(TENS, count))


def _private(rng):
    """The first two octets of a site's addressing."""
    return rng.choice((f"10.{rng.randrange(1, 250)}.", f"172.{rng.randrange(16, 32)}."))


# --- small business: one router, one switch ---------------------------------------------

def small_business(rng):
    trade = rng.choice(("An architects' studio", "A dental practice", "A travel agency", "An accountants' office"))
    a, b, c = _numbers(rng, 3)
    staff, servers, cameras = lans = _lans("192.168.", (a, "Staff", "R1"), (b, "Servers", "R1"), (c, "Cameras", ""))
    draft = Draft()
    draft.router("r1", "R1", 660, 80, subinterfaces=[sub("Gi0/0", lan.vlan, lan.at(1)) for lan in (staff, servers)])
    draft.switch("sw1", "SW1", 660, 260, lans, manage=(servers, 2))
    draft.trunk("r1:Gi0/0", "sw1:Port24", (staff, servers))
    port, last = _sockets(rng, 8), rng.sample(range(20, 250), 4)
    desks = rng.sample(("Reception", "Manager", "Accounts", "Design", "Bookings", "Support", "Stock"), 4)
    for n, name in enumerate(desks):
        draft.host(f"s{n + 1}", name, 100 + 160 * n, 460, staff, last[n], f"sw1:{next(port)}",
                   "laptop" if n == 3 else "pc")
    for n, (device_id, name, lan, kind) in enumerate((
            ("files", "Files", servers, "server"), ("orders", "Orders", servers, "server"),
            ("rec", "Recorder", cameras, "server"), ("view", "Viewer", cameras, "pc"))):
        draft.host(device_id, name, 740 + 160 * n, 460, lan, 10 + n, f"sw1:{next(port)}", kind)
    goals = [
        draft.can("s1", "files"), draft.can("s2", "files"), draft.can("s3", "orders"), draft.can("s4", "orders"),
        draft.can("s1", "s2"), draft.can("s3", "s4"), draft.can("view", "rec"),
        draft.cannot("s1", "rec"), draft.cannot("view", "files"),
        *[subif("r1", lan.vlan, f"R1 is the gateway of {lan.purpose}") for lan in (staff, servers)],
        trunked("sw1", "r1", "The link to R1 is a trunk for Staff and Servers only", (staff.vlan, servers.vlan),
                (cameras.vlan,), native=1),
        draft.manages("s1", "sw1")]
    return _result(
        draft,
        f"{trade} with four desks has one router and one switch. Staff use two office servers. The door "
        "cameras record to their own machine, which nobody outside that network may reach.", lans, goals,
        ["One router interface serves two VLANs through tagged subinterfaces (router-on-a-stick): enough for a small "
         "office, but every packet between VLANs crosses the one cable to R1 twice.",
         "Cameras has no gateway and is not allowed on the trunk to R1, so it is isolated without any filter.",
         "SW1 is managed on an address in Servers.",
         "There is no spare link or device: if R1, SW1 or the cable between them fails, work stops. That is a "
         "fair trade for an office of this size."])


# --- multi-floor office: two cores, two uplinks per floor ------------------------------------

def multi_floor(rng):
    teams = rng.sample(("Sales", "Finance", "Design", "Legal", "Support", "Marketing", "Research"), 3)
    *numbers, doors_number = _numbers(rng, 5)
    lans = _lans(_private(rng), *zip(numbers, (*teams, "Servers"), ["CORE1"] * 4), (doors_number, "Doors", ""),
                 (MANAGEMENT, "Management", "CORE1"))
    *offices, servers, doors, manage = lans
    draft = Draft(native=UNUSED, rstp=True)
    draft.switch("core1", "CORE1", 540, 240, lans, "l3switch", 4096, ip_routing=True,
                 svis=[svi(lan.vlan, lan.at(1)) for lan in lans if lan.router])
    draft.switch("core2", "CORE2", 980, 240, lans, "l3switch", 8192, ip_routing=True,
                 svis=[svi(manage.vlan, manage.at(2))], routes=[{"prefix": "0.0.0.0/0", "next_hop": manage.gateway}])
    between = draft.trunk("core1:Port24", "core2:Port24", lans)
    draft.host("it", "IT", 380, 80, servers, 20, "core1:Port1")
    draft.host("files", "Files", 540, 80, servers, 10, "core1:Port2", "server")
    draft.host("intranet", "Intranet", 980, 80, servers, 11, "core2:Port1", "server")
    draft.host("doors", "DoorControl", 1140, 80, doors, 10, "core2:Port2", "server")
    uplinks, last, count = [], iter(rng.sample(range(20, 250), 9)), {lan: 0 for lan in lans}
    first, second, third = rng.sample(offices, 3)
    for n, residents in enumerate(((first, second, doors), (second, third, first), (third, first, doors)), 1):
        floor, x = f"floor{n}", 500 * n - 240
        draft.switch(floor, f"FLOOR{n}", x, 440, lans, manage=(manage, 10 + n))
        uplinks += [draft.trunk(f"core1:Port{20 + n}", f"{floor}:Port23", lans),
                    draft.trunk(f"core2:Port{20 + n}", f"{floor}:Port24", lans)]
        port = _sockets(rng, 3)
        for at, lan in enumerate(residents):
            count[lan] += 1
            draft.host(f"f{n}{'abc'[at]}", f"{lan.purpose}{count[lan]}", x - 170 + 170 * at, 640, lan, next(last),
                       f"{floor}:{next(port)}")
    floors = ("floor1", "floor2", "floor3")
    goals = [
        *[draft.can(h, "files") for h in ("f1a", "f1b", "f2a", "f2b", "f2c", "f3a", "f3b")],
        draft.can("f1a", "f2c"), draft.can("f2b", "f1b"), draft.can("f3a", "intranet"),
        draft.can("f1c", "doors"), draft.can("f3c", "doors"),
        draft.cannot("f1a", "doors"), draft.cannot("f3c", "files"),
        draft.manages("it", "core2", *floors),
        stp_on("Spanning Tree is on everywhere"), root_is("core1", "CORE1 is the root bridge"),
        root_is("core2", "CORE2 becomes the root bridge if CORE1 is off", without="core1"),
        every([root_port(f, "core1", draft.names[f]) for f in floors], "Every floor uses its direct uplink to CORE1"),
        *[keeps(h, "files", [("core1", f), ("core2", f)], f"{draft.names[f]} keeps working when either uplink fails")
          for f, h in zip(floors, ("f1a", "f2b", "f3a"))]]
    return _result(
        draft,
        f"A company fills three floors. {teams[0]}, {teams[1]} and {teams[2]} each have people on more than one floor, "
        "so their VLANs run through the whole building. The door controllers share the cabling but must never be "
        "reachable from an office.", lans, goals,
        ["Every floor switch has an uplink to both cores. Spanning Tree keeps one of them in reserve, so either can "
         "fail without cutting off the floor.",
         "CORE1 has the lowest bridge priority and CORE2 the next: traffic takes the short path to the gateways, and "
         "the tree stays predictable if CORE1 is off.",
         "CORE1 routes between the VLANs. CORE2 has one address, for management, and sends everything else to CORE1.",
         "If CORE1 itself fails, people in one VLAN still reach each other across floors, but the gateways are gone. "
         "Real networks share the gateway address between the cores (HSRP or VRRP), which is not simulated here.",
         "Doors has no VLAN interface, so nothing can be routed into it.",
         f"Trunks list the VLANs they carry and use the unused VLAN {UNUSED} as native VLAN."],
        [_failure("Any uplink of a floor switch", uplinks), _failure("The link between the cores", [between]),
         _failure("CORE2", off=["core2"], lost=["core2", "intranet", "doors"])])


# --- school: a ring of buildings ----------------------------------------------------------

def school(rng):
    names = rng.sample(("Science", "Library", "Sports", "Arts", "Music", "Workshop"), 3)
    pupils, staff, central, exams, manage = lans = _lans(
        _private(rng),
        *zip(_numbers(rng, 4), ("Students", "Teachers", "Servers", "Exams"), ("MAIN", "MAIN", "MAIN", "")),
        (MANAGEMENT, "Management", "MAIN"))
    draft = Draft(native=UNUSED, rstp=True)
    draft.switch("main", "MAIN", 760, 240, lans, "l3switch", 4096, ip_routing=True,
                 svis=[svi(lan.vlan, lan.at(1)) for lan in lans if lan.router])
    draft.host("learn", "Learning", 600, 80, central, 10, "main:Port1", "server")
    draft.host("examsrv", "ExamServer", 760, 80, exams, 10, "main:Port2", "server")
    draft.host("it", "IT", 920, 80, central, 20, "main:Port3")
    places = (("b1", 300, 420, 620, (pupils, staff, exams)), ("b2", 760, 600, 800, (pupils, pupils, staff)),
              ("b3", 1220, 420, 620, (pupils, staff, exams)))
    last = iter(rng.sample(range(20, 250), 9))
    label = {pupils: "Student", staff: "Teacher", exams: "Exam"}
    for n, ((building, x, y, below, seats), name) in enumerate(zip(places, names)):
        draft.switch(building, f"{name}-SW", x, y, lans, priority=(8192, 32768, 32768)[n], manage=(manage, 11 + n))
        port = _sockets(rng, 3)
        for at, lan in enumerate(seats):
            draft.host(f"{building}{'abc'[at]}", f"{name}-{label[lan]}{at + 1 if seats.count(lan) > 1 else ''}",
                       x - 160 + 160 * at, below, lan, next(last), f"{building}:{next(port)}")
    ring = [draft.trunk("main:Port23", "b1:Port24", lans), draft.trunk("b1:Port23", "b2:Port24", lans),
            draft.trunk("b2:Port23", "b3:Port24", lans), draft.trunk("b3:Port23", "main:Port24", lans)]
    pairs = [(a[0], b[0]) for a, b in ring]
    goals = [
        *[draft.can(h, "learn") for h in ("b1a", "b1b", "b2a", "b2b", "b2c", "b3a", "b3b")],
        draft.can("b2c", "b1b"), draft.can("b3a", "b1a"),
        draft.can("b1c", "examsrv"), draft.can("b3c", "examsrv"),
        draft.cannot("b1a", "examsrv"), draft.cannot("b3c", "learn"),
        draft.manages("it", "b1", "b2", "b3"),
        stp_on("Spanning Tree is on everywhere"), root_is("main", "MAIN is the root bridge"),
        every([root_port(b, "main", draft.names[b]) for b in ("b1", "b3")],
              f"{draft.names['b1']} and {draft.names['b3']} use their own link to MAIN"),
        keeps("b2a", "learn", pairs, f"{draft.names['b2']} keeps working when any link of the ring fails"),
        keeps("b1b", "learn", pairs, f"{draft.names['b1']} keeps working when any link of the ring fails"),
        keeps("b3b", "learn", pairs, f"{draft.names['b3']} keeps working when any link of the ring fails")]
    return _result(
        draft,
        f"The main building and three others ({', '.join(names[:2])} and {names[2]}) stand around a yard. A fibre ring "
        "joins them, so one dug-up cable cannot cut a building off. Exams run on a network of their own.", lans, goals,
        ["A ring needs only one cable more than a chain, yet survives the loss of any one link. Spanning Tree leaves "
         "one link unused until it is needed.",
         f"MAIN is the root, so the reserve link is the one farthest from it, next to {draft.names['b2']}.",
         "MAIN is the only router. If it fails, each building still works on its own VLANs, and nothing else does.",
         "Exams crosses the same cables as everything else, but has no gateway: it can be reached only from inside.",
         "The building switches are managed on addresses in VLAN 99, through MAIN as their default gateway.",
         f"Trunks list the VLANs they carry and use the unused VLAN {UNUSED} as native VLAN."],
        [_failure("Any one link of the ring", ring)])


# --- government department: one cable per network -------------------------------------------

def government(rng):
    first, second = rng.sample(("Permits", "Casework", "Planning", "Licensing", "Grants", "Appeals"), 2)
    a, b, c, d = _numbers(rng, 4)
    base = _private(rng)
    lan1, lan2, records, restricted, manage = lans = _lans(
        base, (a, first, "R1"), (b, second, "R1"), (c, "Records", "R1"), (d, "Restricted", ""),
        (MANAGEMENT, "Management", ""))
    draft = Draft()
    draft.router("r1", "R1", 700, 80, ports={"Gi0/0": lan1.at(1), "Gi0/1": lan2.at(1), "Gi0/2": records.at(1)})
    draft.switch("mgmt", "MGMT-SW", 700, 680, (manage,), manage=(manage, 2))
    draft.host("admin", "Admin", 880, 680, manage, 20, "mgmt:Port1")
    rows = (("sw1", lan1, 260, (60, 215, 370)), ("sw2", lan2, 700, (570, 830)), ("sw3", records, 1140, (1030, 1190)))
    last = iter(rng.sample(range(20, 250), 7))
    for n, (sw, lan, x, seats) in enumerate(rows):
        draft.switch(sw, f"{lan.purpose}-SW", x, 260, (lan, manage), manage=(manage, 11 + n))
        draft.patch(f"r1:Gi0/{n}", f"{sw}:Port24", lan)
        draft.patch(f"mgmt:Port{22 + n}", f"{sw}:Port23", manage)
        port = _sockets(rng, 3)
        for at, seat in enumerate(seats):
            name, number, kind = ((("Registry", "Archive")[at], 10 + at, "server") if lan is records
                                  else (f"{lan.purpose}{at + 1}", next(last), "pc"))
            draft.host(f"{sw}{'abc'[at]}", name, seat, 460, lan, number, f"{sw}:{next(port)}", kind)
    draft.switch("sec", "SEC-SW", 1560, 260, (restricted,))
    port = _sockets(rng, 3)
    draft.host("vault", "Vault", 1560, 80, restricted, 10, f"sec:{next(port)}", "server")
    for n, x in enumerate((1480, 1640)):
        draft.host(f"sec{'ab'[n]}", f"Cleared{n + 1}", x, 460, restricted, next(last), f"sec:{next(port)}")
    goals = [
        *[draft.can(h, "sw3a") for h in ("sw1a", "sw1b", "sw2a")], *[draft.can(h, "sw3b") for h in ("sw1c", "sw2b")],
        draft.can("sw1a", "sw2a"), draft.can("sw1b", "sw1c"), draft.can("sw3a", "sw2b"),
        draft.can("seca", "vault"), draft.can("secb", "vault"),
        draft.cannot("sw1a", "vault"), draft.cannot("sw2a", "sw2"), draft.cannot("sw1a", "admin"),
        every([cabled("r1", sw, draft.names[sw]) for sw in ("sw1", "sw2", "sw3")],
              "R1 has a working link of its own to each network"),
        draft.manages("admin", "mgmt", "sw1", "sw2", "sw3"), stp_on("Spanning Tree is on everywhere")]
    return _result(
        draft,
        f"The rules of this department allow one network per cable. {first}, {second} and Records each have their own "
        "switch and their own interface on R1. The restricted network is not connected to anything at all.",
        lans, goals,
        ["No link is a trunk. A router with one interface per network is simple to audit, but each new network costs "
         "an interface, a cable and a switch.",
         "The restricted network is separated by air, not by configuration: no mistake on R1 can open it.",
         "Every switch has a second cable to MGMT-SW for management only. R1 has no interface there and the switches "
         "have no default gateway, so they can be managed from Admin and from nowhere else.",
         "The management cables form a tree with MGMT-SW in the middle, so they add no loop.",
         "Nothing is duplicated: R1 and each switch are single points of failure."])


# --- head office and branches: routed sites ---------------------------------------------------

def branch_office(rng):
    towns = rng.sample(("Leeds", "Porto", "Graz", "Lyon", "Cork", "Turku", "Ghent", "Aarhus"), 2)
    base, numbers = _private(rng), _numbers(rng, 2)
    office, servers, manage = head = _lans(base, (numbers[0], "Office", "HQ-R"), (numbers[1], "Servers", "HQ-R"),
                                           (MANAGEMENT, "Management", "HQ-R"))
    thirds = sorted(rng.sample(range(100, 250), 2))
    sites = [Lan(1, town, f"{base}{third}.", f"{town}-R") for town, third in zip(towns, thirds)]
    wan = [f"{base}254.{4 * n}" for n in range(2)]      # /30 networks: .0 to .3 and .4 to .7
    near = [f"{base}254.{4 * n + 1}" for n in range(2)]
    far = [f"{base}254.{4 * n + 2}" for n in range(2)]
    draft = Draft()
    draft.router("hq", "HQ-R", 760, 80, subinterfaces=[sub("Gi0/0", lan.vlan, lan.at(1)) for lan in head],
                 ports={f"Gi0/{n + 1}": f"{near[n]}/30" for n in range(2)},
                 routes=[(site.row()["network"], far[n]) for n, site in enumerate(sites)])
    draft.switch("hqsw", "HQ-SW", 760, 280, head, manage=(manage, 2))
    draft.trunk("hq:Gi0/0", "hqsw:Port24", head)
    port, last = _sockets(rng, 5), iter(rng.sample(range(20, 250), 2))
    draft.host("files", "Files", 580, 280, servers, 10, f"hqsw:{next(port)}", "server")
    draft.host("mail", "Mail", 940, 280, servers, 11, f"hqsw:{next(port)}", "server")
    for n, name in enumerate(("Head1", "Head2", "IT")):
        draft.host(("h1", "h2", "it")[n], name, 600 + 160 * n, 480, office, 15 if name == "IT" else next(last),
                   f"hqsw:{next(port)}")
    for n, (site, x) in enumerate(zip(sites, (240, 1280))):
        draft.router(f"r{n + 1}", f"{site.purpose}-R", x, 80, ports={"Gi0/0": site.at(1), "Gi0/1": f"{far[n]}/30"},
                     routes=[("0.0.0.0/0", near[n])])
        draft.switch(f"sw{n + 1}", f"{site.purpose}-SW", x, 280, (), manage=(site, 2))
        draft.patch(f"r{n + 1}:Gi0/0", f"sw{n + 1}:Port24")
        draft.patch(f"hq:Gi0/{n + 1}", f"r{n + 1}:Gi0/1")
        port, low, high = _sockets(rng, 3), rng.randrange(20, 110), rng.randrange(140, 250)
        for at, (name, number, kind) in enumerate((("Desk", low, "pc"), ("Till", high, "pc"), ("Stock", 10, "server"))):
            draft.host(f"b{n + 1}{'abc'[at]}", f"{site.purpose}-{name}", x - 160 + 160 * at, 480, site, number,
                       f"sw{n + 1}:{next(port)}", kind)
    goals = [
        *[draft.can(h, "files") for h in ("h1", "b1a", "b1b", "b2a", "b2b")], draft.can("h2", "mail"),
        draft.can("h1", "b1c"), draft.can("h2", "b2c"), draft.can("b1a", "b2c"), draft.can("b2a", "b1c"),
        draft.can("b1b", "b1c"), draft.can("b2b", "b2c"),
        *[subif("hq", lan.vlan, f"HQ-R is the gateway of {lan.purpose}") for lan in head],
        every([cabled("hq", r, draft.names[r]) for r in ("r1", "r2")], "The link from HQ-R to each branch works"),
        draft.manages("it", "hqsw", "sw1", "sw2")]
    links = [{"vlan": None, "purpose": f"HQ-R to {site.purpose}-R", "network": f"{wan[n]}/30", "gateway": "",
              "router": f"HQ-R {near[n]}, {site.purpose}-R {far[n]}"} for n, site in enumerate(sites)]
    return _result(
        draft,
        f"A shop chain runs its head office and two branches, {towns[0]} and {towns[1]}, as separate routed networks. "
        "Each branch has its own router and a leased line to head office. The branches use the servers at head office, "
        "and each other's stock lists.", head + sites, goals,
        ["Each site is its own broadcast domain. Only the routers join them, over a /30 network per line: two usable "
         "addresses for two routers.",
         "A branch has one way out, so one default route is enough. HQ-R has one route for each branch network.",
         "Every route needs its counterpart: a packet that arrives but has no route back looks like a failure of the "
         "line.",
         "Traffic between branches passes through HQ-R (hub and spoke), which needs few routes and few lines.",
         "The branches are small enough for a single VLAN. Head office has router-on-a-stick for three.",
         "A line that fails cuts off that branch, and nothing else."], links=links)


LAYOUTS = {layout.slug: layout for layout in (
    Layout("small-business", "Small business", "One router and one switch: router-on-a-stick and an isolated network.",
           small_business),
    Layout("multi-floor", "Multi-floor office", "Two core switches, and two uplinks for every floor.", multi_floor),
    Layout("school", "School campus", "Buildings joined in a ring that survives a broken cable.", school),
    Layout("government", "Government department", "A switch and a router interface for each network, and one network "
           "connected to nothing.", government),
    Layout("branch", "Head office and branches", "Three routed sites joined by static routes.", branch_office),
)}
