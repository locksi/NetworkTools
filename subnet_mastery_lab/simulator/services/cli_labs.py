"""Switching labs done from the command line only. Same networks and grading as the originals."""

from dataclasses import dataclass

from .switch_labs import SWITCH_LABS


@dataclass(frozen=True)
class CliLab:
    base: str
    steps: tuple
    hints: tuple
    cabling: bool = False       # the task includes connecting cables
    cli_only: bool = True

    @property
    def slug(self):
        return f"cli-{self.base}"

    @property
    def title(self):
        return f"CLI: {SWITCH_LABS[self.base].title}"

    @property
    def summary(self):
        return f"{SWITCH_LABS[self.base].summary} Configure it by typing commands."

    objectives = property(lambda self: SWITCH_LABS[self.base].objectives)
    topics = property(lambda self: SWITCH_LABS[self.base].topics)
    difficulty = property(lambda self: SWITCH_LABS[self.base].difficulty)

    def build(self, seed):
        return {**SWITCH_LABS[self.base].build(seed), "steps": list(self.steps), "hints": list(self.hints)}


OPEN = "Open a terminal on the switch and type enable, then configure terminal."

CLI_LABS = {lab.slug: lab for lab in (
    CliLab("sw-vlan", (OPEN, "Create each VLAN with vlan <number> and give it a name.", "Check with show vlan brief."),
           ("name <word> is typed inside the VLAN.", "Creating a VLAN does not move any port.")),
    CliLab("sw-access", (OPEN, "Select each port with interface, then set it as an access port in its VLAN.",
                         "Check with show vlan brief."),
           ("switchport mode access, then switchport access vlan <number>.", "Type ? to see what can follow.")),
    CliLab("sw-departments", (OPEN, "Create both VLANs and assign the four ports.", "Check with show vlan brief."),
           ("The IP addresses tell you who belongs together.", "switchport access vlan <number> assigns a port.")),
    CliLab("sw-trunk", ("Cable Port24 of SW1 to Port24 of SW2.", "Make both ends a trunk from each terminal.",
                        "Check with show interfaces trunk."),
           ("switchport mode trunk is typed on the interface.", "Configure both switches."), cabling=True),
    CliLab("sw-allowed", ("Open a terminal on each switch.", "Limit the allowed list on Port24 at both ends.",
                          "Check with show interfaces trunk."),
           ("switchport trunk allowed vlan <list>", "Write the list with commas and no spaces.")),
    CliLab("sw-native", ("Compare the two ends with show interfaces trunk.",
                         "Set native VLAN 99 on Port24 at both ends."),
           ("switchport trunk native vlan <number>", "VLAN 99 already exists.")),
    CliLab("sw-multilayer", (OPEN, "Create a VLAN interface with an address for each VLAN.", "Enable routing."),
           ("interface vlan <number>, ip address <address> <mask>, no shutdown.", "ip routing is a global command.")),
)}
