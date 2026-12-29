"""Lesson content. Text only: every worked number comes from the subnet engine.

Each lesson runs Attempt → Explain → Visualise → Guided example → Reconstruct →
Practice → Knowledge check.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Lesson:
    slug: str
    module: int
    title: str
    objectives: tuple
    intro: str                 # question type posed before any explanation
    explanation: tuple         # short paragraphs
    demo: str                  # "octet", "address", "explorer", "plan" or "summary"
    example: dict              # fixed question whose worked solution is the guided example
    practice: tuple            # question types, at least three
    check: tuple               # question types for the independent check
    prerequisites: tuple = field(default=())
    demo_address: tuple = ("192.168.10.70", 26)


MODULES = {
    1: "IPv4 Foundations",
    2: "Subnet Masks and CIDR",
    3: "Core Subnet Calculations",
    4: "Fast Mental Subnetting",
    5: "Practical Subnetting",
    6: "Advanced Subnetting",
}

def _q(qtype, ip="192.168.10.70", prefix=26, params=None, hosts_needed=None):
    return {"qtype": qtype, "ip": ip, "prefix": prefix, "params": params or {}, "hosts_needed": hosts_needed}


_DEPTS = [["Administration", 60], ["Finance", 30], ["IT", 14], ["Guest Wi-Fi", 6]]
_PLAN = {"parent": "192.168.50.0/24", "departments": _DEPTS}


def _v(qtype, params, hosts_needed=None):
    return _q(qtype, "192.168.50.0", 24, params, hosts_needed)


def _vlsm(slug, title, objectives, intro, explanation, example, practice, check, prerequisites):
    return Lesson(slug, 6, title, objectives, intro, explanation, "plan", example, practice, check, prerequisites)


ADVANCED_LESSONS = (
    _vlsm(
        "vlsm-introduction", "Why variable-length masks",
        ("Explain what VLSM saves over one fixed subnet size", "Judge whether a set of segments can fit"),
        "vlsm_fit",
        ("With one fixed mask, every segment is as big as the largest one needs. VLSM lets each segment take "
         "its own prefix, so a 6-host network does not consume 62 addresses.",
         "What must fit is the sum of the block sizes, each a power of two, not the sum of the host counts."),
        _v("vlsm_fit", _PLAN),
        ("vlsm_fit", "vlsm_prefix", "vlsm_fit"), ("vlsm_prefix", "vlsm_fit", "vlsm_prefix", "vlsm_fit"),
        ("host-ranges", "subnet-masks"),
    ),
    _vlsm(
        "vlsm-host-requirements", "From host counts to prefixes",
        ("Turn a host requirement into the smallest workable prefix",),
        "vlsm_prefix",
        ("A conventional LAN subnet loses two addresses: network and broadcast. So size for hosts + 2, "
         "rounded up to a power of two. 30 hosts fit a /27; 31 hosts need a /26.",
         "Count the gateway among the hosts if the requirement does not already include it. /31 and /32 are "
         "not ordinary LAN sizes."),
        _v("vlsm_prefix", {}, 31),
        ("vlsm_prefix", "vlsm_prefix", "vlsm_prefix"),
        ("vlsm_prefix", "vlsm_prefix", "vlsm_prefix", "vlsm_prefix"),
        ("vlsm-introduction",),
    ),
    _vlsm(
        "vlsm-allocation", "Allocating variable subnets",
        ("Lay out several segments of different sizes in one parent network",),
        "vlsm_plan",
        ("Size every segment, sort from largest to smallest, then place each at the next free address. "
         "Largest first keeps every block on its own boundary with no gaps.",
         "It is one reliable method, not the only right answer: any aligned, non-overlapping layout is valid."),
        _v("vlsm_plan", _PLAN),
        ("vlsm_plan", "vlsm_next", "vlsm_plan"), ("vlsm_plan", "vlsm_next", "vlsm_plan"),
        ("vlsm-host-requirements",),
    ),
    _vlsm(
        "vlsm-alignment", "Alignment and valid boundaries",
        ("Tell whether an address can start a block of a given size",),
        "vlsm_next",
        ("A block of 2^n addresses can only start on a multiple of 2^n. 192.168.50.32/26 is not a subnet: "
         "/26 blocks start at .0, .64, .128 and .192.",
         "After a small block, a larger one may have to skip forward, leaving a gap."),
        _v("vlsm_next", {"parent": "192.168.50.0/24", "used": "192.168.50.0/28", "wanted": 26}),
        ("vlsm_next", "vlsm_repair", "vlsm_next"), ("vlsm_next", "vlsm_next", "vlsm_repair", "vlsm_next"),
        ("vlsm-allocation",),
    ),
    _vlsm(
        "vlsm-overlaps", "Detecting and preventing overlaps",
        ("Find two subnets that share addresses", "Repair one without disturbing the rest"),
        "vlsm_overlap",
        ("Two subnets overlap when their address ranges share any address. With CIDR blocks that always means "
         "one contains the other.",
         "Check by writing each block's first and last address and sorting them."),
        _v("vlsm_overlap", {"parent": "192.168.50.0/24", "rows": [
            ["Sales", "192.168.50.0/26"], ["HR", "192.168.50.32/27"], ["IT", "192.168.50.64/28"]]}),
        ("vlsm_overlap", "vlsm_repair", "vlsm_overlap"),
        ("vlsm_overlap", "vlsm_repair", "vlsm_overlap", "vlsm_repair"),
        ("vlsm-alignment",),
    ),
    _vlsm(
        "vlsm-waste", "Minimising wasted space",
        ("Choose the smallest block for every segment", "Say what space remains free"),
        "vlsm_min",
        ("Waste is the space inside blocks beyond what was required, plus gaps too small to use. Give each "
         "segment its smallest block and place largest first.",
         "In real designs, leave room to grow on purpose and write it down. Here the task says when to be tight."),
        _v("vlsm_min", _PLAN),
        ("vlsm_min", "vlsm_prefix", "vlsm_min"), ("vlsm_min", "vlsm_fit", "vlsm_min"),
        ("vlsm-overlaps",),
    ),
    _vlsm(
        "vlsm-departments", "Planning a department network",
        ("Produce a complete plan suitable for VLAN interfaces", "Diagnose a plan that cannot work"),
        "vlsm_repair",
        ("Each department usually gets its own VLAN, and each VLAN its own subnet with a gateway address on the "
         "router or layer-3 switch.",
         "A subnet plan does not create VLANs or routes by itself: those are configured separately."),
        _v("vlsm_plan", _PLAN),
        ("vlsm_plan", "vlsm_repair", "vlsm_min"), ("vlsm_plan", "vlsm_repair", "vlsm_fit"),
        ("vlsm-waste",),
    ),
    Lesson(
        "route-summarisation", 6, "Route summarisation and supernetting",
        ("Combine contiguous networks into one exact prefix", "Recognise an overbroad covering route"),
        "sum_possible",
        ("Summarising advertises one shorter prefix in place of several longer ones. It is the reverse of "
         "subnetting: keep only the leading bits that every network shares.",
         "The summary is exact only if the networks fill its whole range, which needs both contiguity and "
         "alignment. 192.168.8.0/24 and 192.168.9.0/24 make 192.168.8.0/23; .9.0/24 and .10.0/24 do not.",
         "A covering route that includes unlisted addresses can pull traffic for networks you do not have."),
        "summary",
        _q("sum_exact", "192.168.8.0", 24, {"networks": ["192.168.8.0/24", "192.168.9.0/24"]}),
        ("sum_exact", "sum_bits", "sum_cover"), ("sum_exact", "sum_possible", "sum_cover", "sum_exact"),
        ("cidr-prefixes", "binary-to-decimal"),
    ),
)

LESSONS = (
    Lesson(
        "ipv4-addresses", 1, "IPv4 addresses and octets",
        ("Recognise a valid IPv4 address", "Explain why each octet runs from 0 to 255"),
        intro="valid_ip",
        explanation=(
            "An IPv4 address is a single 32-bit number. To make it readable it is cut into four groups "
            "of 8 bits, called octets, and each octet is written in decimal with a dot between them.",
            "Eight bits can make 2^8 = 256 different patterns, so an octet holds 0 to 255. "
            "That is the only reason 256 can never appear in an address.",
        ),
        demo="address",
        example=_q("valid_ip", params={"options": ["10.0.0.1", "192.168.1.256", "172.16.5.9", "8.8.8.8"]}),
        practice=("valid_ip", "place_value", "valid_ip"),
        check=("valid_ip", "place_value", "valid_ip", "place_value"),
    ),
    Lesson(
        "binary-to-decimal", 1, "Reading binary: binary to decimal",
        ("Name the eight place values from memory", "Convert any octet from binary to decimal"),
        intro="bin2dec",
        explanation=(
            "Each bit in an octet has a fixed worth. From left to right: 128, 64, 32, 16, 8, 4, 2, 1. "
            "Each place is half of the one before it.",
            "To read an octet, add the places that hold a 1. Places holding a 0 add nothing.",
        ),
        demo="octet",
        example=_q("bin2dec", params={"value": 202, "places": True}),
        practice=("place_value", "bin2dec", "bin2dec"),
        check=("bin2dec", "place_value", "bin2dec", "bin2dec"),
        prerequisites=("ipv4-addresses",),
    ),
    Lesson(
        "decimal-to-binary", 1, "Writing binary: decimal to binary",
        ("Build an octet's bits from a decimal number", "Write a whole IPv4 address in binary"),
        intro="dec2bin",
        explanation=(
            "Work from the biggest place to the smallest. If the place value fits into what is left of "
            "your number, set that bit to 1 and subtract it. If it does not fit, set 0 and move on.",
            "When you finish, nothing should be left over. Adding your 1-places back up is a free check.",
        ),
        demo="octet",
        example=_q("dec2bin", params={"value": 173, "places": True}),
        practice=("dec2bin", "dec2bin", "ip2bin"),
        check=("dec2bin", "bin2dec", "dec2bin", "ip2bin"),
        prerequisites=("binary-to-decimal",),
    ),
    Lesson(
        "network-host-bits", 1, "Network bits and host bits",
        ("Split an address into its network and host parts",),
        intro="split",
        explanation=(
            "An address has two parts. The leftmost bits name the network; the remaining bits name one "
            "host inside it. Devices with the same network bits are on the same network.",
            "The prefix length written after the slash, such as /26, says how many bits are network bits. "
            "The other 32 − 26 = 6 are host bits.",
        ),
        demo="address",
        example=_q("split"),
        practice=("split", "host_bits", "split"),
        check=("split", "host_bits", "split", "host_bits"),
        prerequisites=("decimal-to-binary",),
    ),
    Lesson(
        "cidr-prefixes", 2, "CIDR prefixes and block sizes",
        ("Turn a prefix into host bits and a total address count",),
        intro="total",
        explanation=(
            "CIDR notation writes a network as an address plus a prefix length. The longer the prefix, "
            "the fewer host bits remain and the smaller the network.",
            "With h host bits there are 2^h addresses. Each extra prefix bit halves the block.",
        ),
        demo="explorer",
        example=_q("total", prefix=27),
        practice=("host_bits", "total", "total"),
        check=("total", "host_bits", "total", "split"),
        prerequisites=("network-host-bits",),
    ),
    Lesson(
        "subnet-masks", 2, "Subnet masks",
        ("Convert between /prefix and dotted-decimal masks in both directions",),
        intro="mask",
        explanation=(
            "A subnet mask is the prefix written as 32 bits: that many 1s followed by 0s, shown as four "
            "octets. The 1s always stay together on the left.",
            "So only nine values can appear in a mask octet: 0, 128, 192, 224, 240, 248, 252, 254, 255. "
            "Learning that ladder makes conversion almost instant.",
        ),
        demo="explorer",
        example=_q("mask", prefix=27),
        practice=("mask", "prefix", "mask"),
        check=("mask", "prefix", "mask", "prefix"),
        prerequisites=("cidr-prefixes",),
    ),
    Lesson(
        "borrowed-bits", 2, "Borrowing host bits",
        ("Work out how many subnets a longer prefix creates",),
        intro="borrowed",
        explanation=(
            "Subnetting means lengthening the prefix: some host bits are borrowed and become part of the "
            "network number.",
            "Borrow n bits and you get 2^n subnets, each with fewer host addresses than before. "
            "You trade hosts per network for number of networks.",
        ),
        demo="explorer",
        example=_q("borrowed", prefix=27, params={"parent": 24}),
        practice=("borrowed", "borrowed", "total"),
        check=("borrowed", "borrowed", "mask", "borrowed"),
        prerequisites=("subnet-masks",),
    ),
    Lesson(
        "network-address", 3, "Finding the network address",
        ("Find the network address for any prefix",),
        intro="network",
        explanation=(
            "The network address is the first address of a block: every host bit is 0.",
            "Shortcut: find the octet where the mask is neither 255 nor 0. The block size is "
            "256 − that value, and blocks start at multiples of it. Take the largest multiple that does "
            "not exceed your octet, and zero everything to the right.",
        ),
        demo="explorer",
        example=_q("network", ip="192.168.10.70", prefix=26),
        practice=("network", "network", "range_pick"),
        check=("network", "network", "range_pick", "network"),
        prerequisites=("subnet-masks",),
    ),
    Lesson(
        "broadcast-address", 3, "Finding the broadcast address",
        ("Find the broadcast address for any ordinary subnet",),
        intro="broadcast",
        explanation=(
            "The broadcast address is the last address of a block: every host bit is 1.",
            "You never need to count through the block. The next block starts one block size later, "
            "so the broadcast address is the address just before that.",
        ),
        demo="explorer",
        example=_q("broadcast", ip="192.168.10.70", prefix=26),
        practice=("broadcast", "broadcast", "next_subnet"),
        check=("broadcast", "next_subnet", "broadcast", "broadcast"),
        prerequisites=("network-address",),
    ),
    Lesson(
        "host-ranges", 3, "Usable hosts and host ranges",
        ("State the first and last usable host", "Count usable hosts"),
        intro="host_range",
        explanation=(
            "In an ordinary subnet the network and broadcast addresses cannot be given to a device. "
            "Everything between them can.",
            "First host = network + 1. Last host = broadcast − 1. Usable hosts = 2^h − 2. "
            "This rule applies to prefixes up to /30; /31 and /32 are covered next.",
        ),
        demo="explorer",
        example=_q("host_range", ip="192.168.10.70", prefix=26),
        practice=("host_range", "hosts", "host_range"),
        check=("host_range", "hosts", "host_range", "hosts"),
        prerequisites=("broadcast-address",),
    ),
    Lesson(
        "special-prefixes", 3, "The special cases: /31 and /32",
        ("Explain why /31 and /32 do not follow the 2^h − 2 rule",),
        intro="special",
        explanation=(
            "A /31 has only two addresses. On a point-to-point link there is nobody to broadcast to, so "
            "RFC 3021 lets both addresses be used by the two ends. There is no network or broadcast address "
            "to reserve.",
            "A /32 is a single address: a host route that points at exactly one interface, often a router "
            "loopback. Applying 2^h − 2 to either prefix gives nonsense (0 or −1).",
        ),
        demo="explorer",
        demo_address=("10.1.2.3", 31),
        example=_q("special", ip="10.1.2.3", prefix=31, params={"variant": "partner"}),
        practice=("special", "special", "special"),
        check=("special", "special", "hosts", "special"),
        prerequisites=("host-ranges",),
    ),
    Lesson(
        "interesting-octet", 4, "The interesting octet",
        ("Identify the interesting octet and block size at a glance",),
        intro="interesting",
        explanation=(
            "Only one octet ever needs arithmetic. Octets left of it are copied from the address; octets "
            "right of it are all 0 (network) or all 255 (broadcast).",
            "/1–/8 → 1st octet, /9–/16 → 2nd, /17–/24 → 3rd, /25–/32 → 4th. "
            "In that octet the block size is 2 raised to the host bits it contains.",
        ),
        demo="explorer",
        demo_address=("172.16.100.200", 20),
        example=_q("interesting", ip="172.16.100.200", prefix=20),
        practice=("interesting", "block_size", "interesting"),
        check=("interesting", "block_size", "interesting", "network"),
        prerequisites=("network-address",),
    ),
    Lesson(
        "quick-boundaries", 4, "Recognising boundaries quickly",
        ("Spot valid subnet boundaries without calculating every one",),
        intro="range_pick",
        explanation=(
            "Boundaries are just the multiples of the block size: for 32 they are 0, 32, 64, 96, 128, "
            "160, 192, 224. Know the list for 2 to 128 and most questions become pattern matching.",
            "To check a proposed boundary, ask whether it divides evenly by the block size. To jump to the "
            "next subnet, add one block size and carry into the octet to the left when you pass 255.",
        ),
        demo="explorer",
        demo_address=("192.168.10.77", 27),
        example=_q("next_subnet", ip="10.4.31.250", prefix=28),
        practice=("range_pick", "next_subnet", "arrange"),
        check=("range_pick", "next_subnet", "range_pick", "next_subnet"),
        prerequisites=("interesting-octet",),
    ),
    Lesson(
        "same-network", 5, "Same network or not?",
        ("Decide whether two hosts can talk without a router", "Choose a mask that joins two addresses"),
        intro="same_network",
        explanation=(
            "Two addresses are on the same network when their network addresses are identical under the "
            "same prefix. Looking similar is not enough: .63 and .64 are neighbours but differ at /26.",
            "If two hosts are on different networks, traffic between them must go through a router.",
        ),
        demo="explorer",
        example=_q("same_network", ip="192.168.10.60", prefix=26, params={"other": "192.168.10.70"}),
        practice=("same_network", "same_network", "common_prefix"),
        check=("same_network", "common_prefix", "same_network", "same_network"),
        prerequisites=("broadcast-address",),
    ),
    Lesson(
        "validating-hosts", 5, "Validating host addresses",
        ("Catch network and broadcast addresses configured as hosts", "Find errors in subnet plans"),
        intro="valid_host",
        explanation=(
            "A frequent configuration fault is giving a device the network or broadcast address of its "
            "subnet. Whether .64 is usable depends entirely on the prefix: it is a network address at /26 "
            "but an ordinary host at /24.",
            "Always work out the block first, then judge the address.",
        ),
        demo="explorer",
        demo_address=("192.168.10.64", 26),
        example=_q("valid_host", ip="192.168.10.127", prefix=26),
        practice=("valid_host", "valid_host", "spot"),
        check=("valid_host", "spot", "valid_host", "valid_host"),
        prerequisites=("host-ranges",),
    ),
    Lesson(
        "planning-hosts", 5, "Planning for host requirements",
        ("Choose the smallest subnet that fits a number of hosts", "Place blocks without overlap"),
        intro="fit_hosts",
        explanation=(
            "Start from the number of hosts you need, add 2 for the network and broadcast addresses, and "
            "round up to the next power of two. Its exponent is the number of host bits.",
            "Remember the router's own interface is a host too. When placing blocks, each must start on a "
            "multiple of its own size, which is also what stops blocks overlapping by accident.",
        ),
        demo="explorer",
        example=_q("fit_hosts", prefix=26, hosts_needed=50),
        practice=("fit_hosts", "fit_hosts", "arrange"),
        check=("fit_hosts", "fit_hosts", "arrange", "fit_hosts"),
        prerequisites=("host-ranges",),
    ),
    Lesson(
        "fast-method", 4, "Putting it together at speed",
        ("Complete every value of a subnet from a host address and prefix",),
        intro="table",
        explanation=(
            "One routine answers everything: mask → block size → the boundary at or below the address "
            "(network) → next boundary − 1 (broadcast) → step one inward for the host range.",
            "Accuracy first. Speed comes from doing the steps in the same order every time, not from "
            "skipping them.",
        ),
        demo="explorer",
        demo_address=("172.20.45.200", 27),
        example=_q("host_range", ip="172.20.45.200", prefix=27),
        practice=("table", "host_range", "spot"),
        check=("table", "network", "broadcast", "host_range"),
        prerequisites=("quick-boundaries", "host-ranges"),
    ),
)

# Module order first, then the order lessons are written within a module.
LESSONS = tuple(sorted(LESSONS + ADVANCED_LESSONS, key=lambda lesson: lesson.module))
BY_SLUG = {lesson.slug: lesson for lesson in LESSONS}
