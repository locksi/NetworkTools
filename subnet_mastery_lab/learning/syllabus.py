"""The Networking Syllabus: what to study, in what order, and what the application really offers for it.

Status is a statement about content, not about a learner:
``available`` has lessons that teach the topic, ``partial`` has practice or part of it only,
``planned`` has nothing yet and never counts towards progress.
"""

from dataclasses import dataclass

AVAILABLE, PARTIAL, PLANNED = "available", "partial", "planned"
STATUS_LABELS = {AVAILABLE: "Available", PARTIAL: "Partially available", PLANNED: "Planned"}


@dataclass(frozen=True)
class Topic:
    key: str
    title: str
    understand: str
    status: str
    needs: tuple = ()       # topic keys
    modules: tuple = ()     # Learning Academy module codes
    lessons: tuple = ()     # subnetting lesson slugs
    labs: tuple = ()        # practical lab slugs
    links: tuple = ()       # (label, url name) of other practice
    note: str = ""


def T(key, title, understand, status=PLANNED, needs="", modules="", lessons="", labs="", links=(), note=""):
    return Topic(key, title, understand, status, tuple(needs.split()), tuple(modules.split()),
                 tuple(lessons.split()), tuple(labs.split()), tuple(links), note)


SIM, PRACTICE, COMMANDS = ("Network Simulator", "simulator"), ("Subnetting practice", "practice"), (
    "Command reference", "cli_reference")

PHASES = (
    ("Networking foundations", "The words and models everything else uses.", (
        T("network", "What a network is", "Why devices are connected and what they exchange."),
        T("roles", "Clients, servers, endpoints and network devices", "Who asks, who answers and what forwards.",
          PARTIAL, "network", links=(SIM,), note="The simulator has these devices; no lesson yet."),
        T("scope", "LAN, WAN, internet and intranet", "How networks differ by reach and ownership.", needs="network"),
        T("media", "Topologies and physical media", "Star, mesh and tree layouts; copper, fibre and radio.",
          needs="network"),
        T("performance", "Bandwidth, throughput, latency and packet loss", "What makes a link fast or slow.",
          needs="network"),
        T("models", "OSI and TCP/IP models", "Which layer does which job.", needs="network"),
        T("encapsulation", "Encapsulation and the journey of data", "How data is wrapped, carried and unwrapped.",
          PARTIAL, "models", modules="net03", links=(SIM,),
          note="Frames and packet events can be studied; the layer models have no lesson yet."),
    )),
    ("Ethernet and switching", "How devices on one local network reach each other.", (
        T("frames", "Ethernet frames", "The fields of a frame and what each is for.", AVAILABLE,
          modules="net01 net03"),
        T("mac", "MAC addresses and address learning", "How a switch learns where a device is.", AVAILABLE,
          "frames", modules="net02", labs="sw-mac"),
        T("casts", "Unicast, broadcast and multicast", "One, all or a group of receivers.", AVAILABLE, "mac",
          modules="net02", labs="sw-flood", note="Multicast addresses are taught; multicast delivery is not simulated."),
        T("forwarding", "Switch forwarding and flooding", "When a switch forwards, floods or filters.", AVAILABLE,
          "mac", modules="net04", labs="switching"),
        T("domains", "Collision and broadcast domains", "Where a collision or a broadcast can reach.", AVAILABLE,
          "forwarding", modules="net05"),
        T("arp", "ARP and communication within a subnet", "Turning an IP address into a MAC address.", PARTIAL,
          "mac", labs="direct arp", note="Labs only; there is no separate ARP lesson."),
    )),
    ("IPv4 and subnetting", "Addressing, and dividing a network on purpose.", (
        T("binary", "Binary and decimal conversion", "Read an octet in both forms.", AVAILABLE,
          lessons="binary-to-decimal decimal-to-binary", links=(("Binary training", "binary"),)),
        T("ipv4", "IPv4 addresses", "Four octets, and the network and host parts.", AVAILABLE, "binary",
          lessons="ipv4-addresses network-host-bits"),
        T("classes", "Address classes (history)", "Why classes existed and why CIDR replaced them.", needs="ipv4"),
        T("special", "Private, public and special-purpose addresses", "Which addresses are reserved, and for what.",
          PARTIAL, "ipv4", lessons="special-prefixes", note="/31 and /32 are covered; private ranges are not yet."),
        T("masks", "Subnet masks and CIDR", "Write and convert masks and prefixes.", AVAILABLE, "ipv4",
          lessons="cidr-prefixes subnet-masks borrowed-bits"),
        T("bounds", "Network and broadcast addresses", "Find the edges of a subnet.", AVAILABLE, "masks",
          lessons="network-address broadcast-address interesting-octet quick-boundaries fast-method"),
        T("ranges", "Usable address ranges", "First and last host.", AVAILABLE, "bounds",
          lessons="host-ranges same-network validating-hosts"),
        T("counts", "Calculating subnets and host counts", "How many of each a prefix gives.", AVAILABLE, "ranges",
          lessons="planning-hosts", links=(PRACTICE,)),
        T("vlsm", "VLSM and address planning", "Fit subnets of different sizes into one block.", AVAILABLE,
          "counts", lessons="vlsm-introduction vlsm-host-requirements vlsm-allocation vlsm-alignment "
          "vlsm-overlaps vlsm-waste vlsm-departments route-summarisation", links=(("Design Lab", "design"),)),
        T("gateway", "Default gateways", "Where a host sends what is not local.", PARTIAL, "ranges",
          labs="subnets gateway mask", note="Labs only; there is no separate lesson."),
        T("exercises", "Practical subnetting exercises", "Apply it without help.", AVAILABLE, "counts",
          links=(PRACTICE, ("Puzzles", "puzzles"), ("Challenge Mode", "challenge")),
          note="Practice is recorded in Progress rather than as completion here."),
    )),
    ("VLANs and trunks", "Several separate networks on the same switches.", (
        T("vlans", "Purpose of VLANs", "Why one switch holds several networks.", AVAILABLE, "domains",
          modules="net06", labs="sw-vlan"),
        T("access", "Access ports", "Putting a host in one VLAN.", AVAILABLE, "vlans", modules="net07",
          labs="sw-access sw-departments", links=(COMMANDS,)),
        T("trunks", "Trunk ports and 802.1Q", "Carrying several VLANs on one link.", AVAILABLE, "access",
          modules="net08 net09", labs="sw-trunk sw-tagging sw-multivlan"),
        T("native", "Native VLANs and allowed lists", "What is untagged and what is permitted.", AVAILABLE,
          "trunks", modules="net10 net11", labs="sw-native sw-allowed"),
        T("vlanfaults", "VLAN isolation and common errors", "Find why a VLAN cannot communicate.", AVAILABLE,
          "native", modules="net18", labs="sw-trouble"),
        T("stick", "Router-on-a-stick", "One router link serving several VLANs.", AVAILABLE, "trunks gateway",
          modules="net13", labs="sw-stick sw-three"),
        T("l3switch", "Layer 3 switches and SVIs", "Routing inside a switch.", AVAILABLE, "stick",
          modules="net14", labs="sw-multilayer sw-svi"),
        T("intervlan", "Inter-VLAN routing", "Choose and check a way to route between VLANs.", AVAILABLE,
          "l3switch", modules="net12", labs="sw-enterprise"),
    )),
    ("Routing", "Getting packets between networks.", (
        T("delivery", "Local or remote delivery", "How a host decides where to send.", PARTIAL, "gateway",
          labs="subnets"),
        T("tables", "Routing tables and connected routes", "What a router already knows.", PARTIAL, "delivery",
          labs="routing", links=(COMMANDS,), note="Labs and commands; no lesson yet."),
        T("static", "Static and default routes", "Tell a router about other networks.", PARTIAL, "tables",
          labs="static", links=(SIM,)),
        T("longest", "Longest-prefix matching", "Which route wins.", PARTIAL, "static",
          lessons="route-summarisation", note="Covered within route summarisation."),
        T("nexthop", "Next hops and forwarding", "What changes at each hop.", PARTIAL, "static", links=(SIM,),
          note="Visible in packet events and traceroute; no lesson."),
        T("routefaults", "Diagnosing routing failures", "Work out which direction fails.", PARTIAL, "static",
          links=(("Troubleshooting", "troubleshoot"),)),
        T("dynamic", "Introduction to dynamic routing", "Why routers exchange routes.", needs="static"),
    )),
    ("Redundancy and switching operations", "Spare links without loops.", (
        T("loops", "Switching loops", "Why a loop never ends at layer 2.", AVAILABLE, "forwarding",
          modules="net15"),
        T("stp", "Classic Spanning Tree", "How loops are blocked.", AVAILABLE, "loops", modules="net15",
          labs="sw-failover"),
        T("root", "Root bridge election and port roles", "Which switch leads and which port blocks.", AVAILABLE,
          "stp", modules="net16", labs="sw-root sw-election sw-costs"),
        T("converge", "Spanning Tree convergence", "What happens after a change.", AVAILABLE, "root",
          modules="net17"),
        T("rstp", "Rapid Spanning Tree", "Faster recovery with new port roles.", needs="converge"),
        T("etherchannel", "EtherChannel and LACP", "Several links used as one.", PARTIAL, "trunks stp",
          links=(SIM, COMMANDS), note="Can be configured and tested from device terminals; no lesson or lab yet."),
        T("failure", "Link failure and recovery", "Keep traffic moving when a link breaks.", PARTIAL, "converge",
          labs="sw-failover"),
    )),
    ("Network services", "What a network provides to its users.", (
        T("dhcp", "DHCP, leases and relay agents", "Automatic addressing.", needs="gateway"),
        T("dns", "DNS and record types", "Names into addresses.", needs="gateway"),
        T("nat", "NAT, PAT and port forwarding", "Sharing and translating addresses.", needs="static"),
        T("ntp", "NTP", "Agreeing on the time.", needs="gateway"),
        T("web", "HTTP, HTTPS and TLS", "How the web is requested and protected.", needs="models"),
    )),
    ("Network security", "Limiting who can reach and change what.", (
        T("segmentation", "Network segmentation", "Separating by VLAN and subnet.", PARTIAL, "vlanfaults",
          labs="sw-departments", note="VLAN separation only; no filtering."),
        T("acl", "Access control lists and firewalls", "Permitting and denying traffic.", needs="static"),
        T("management", "Device management security", "Protecting administrator access.", needs="vlans"),
        T("threats", "Common network threats", "What goes wrong on purpose.", needs="models"),
        T("remote", "Secure remote access", "VPNs and secure shells.", needs="web"),
        T("backups", "Configuration backups and change control", "Change safely and be able to go back.", PARTIAL,
          "tables", links=(COMMANDS,), note="Running and startup configuration commands; no lesson."),
    )),
    ("IPv6 and wireless", "The newer protocol and the cable-free network.", (
        T("ipv6", "IPv6 addressing and notation", "128-bit addresses.", needs="counts"),
        T("ipv6routing", "IPv6 subnets, gateways and routing", "Routing with IPv6.", needs="ipv6 static"),
        T("ndp", "Neighbour discovery", "What replaces ARP.", needs="ipv6 arp"),
        T("dual", "Dual-stack networking", "Running both protocols.", needs="ipv6routing"),
        T("wireless", "Wireless standards, channels and security", "Wi-Fi in practice.", needs="vlans"),
    )),
    ("Enterprise operations", "Running a network day to day.", (
        T("monitoring", "Monitoring, logging and SNMP", "Knowing something broke.", needs="failure"),
        T("troubleshooting", "Systematic troubleshooting", "Narrow a fault down step by step.", PARTIAL,
          "vlanfaults routefaults", modules="net18", links=(("Troubleshooting", "troubleshoot"),)),
        T("documentation", "Documentation and diagrams", "Record what exists.", needs="vlsm"),
        T("datacentre", "Data centre networking", "Server-facing designs.", needs="etherchannel"),
        T("virtual", "Virtualisation, virtual switches and Linux networking", "Networks inside hosts.",
          needs="trunks"),
        T("automation", "Automation with Python and Ansible", "Configure by program.", needs="backups"),
        T("certification", "Certification preparation and review", "Check and refresh what you know.", PARTIAL,
          "intervlan vlsm", links=(("Available assessments", "assessments"), ("Reviews due", "review")),
          note="Assessments of the available topics only; not a full CCNA preparation."),
    )),
)

TOPICS = {topic.key: topic for _, _, topics in PHASES for topic in topics}
