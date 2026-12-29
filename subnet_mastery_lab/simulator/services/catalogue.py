"""Every lab: the eight introductory ones and the twenty switching labs."""

from .labs import LABS
from .switch_labs import SWITCH_LABS

ALL_LABS = {**LABS, **SWITCH_LABS}
