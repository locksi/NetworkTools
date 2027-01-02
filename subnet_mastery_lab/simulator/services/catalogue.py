"""Every lab: the eight introductory ones, the twenty switching labs and their command-line versions."""

from .cli_labs import CLI_LABS
from .labs import LABS
from .switch_labs import SWITCH_LABS

ALL_LABS = {**LABS, **SWITCH_LABS, **CLI_LABS}
