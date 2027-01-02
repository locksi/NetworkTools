"""Command lines for the simulated devices.

``registry`` holds every command of every vendor profile. ``grammar`` matches a typed
line against it, ``executor`` runs the handler, and the handlers change or read the
one topology document through ``simulator.services``. Nothing here reaches the host:
a command is a lookup in the registry, never a program, a shell or evaluated text.
"""

from . import registry

# Importing a profile registers its commands.
from . import ios, hosts, linux, trace, windows  # noqa: E402,F401  isort:skip

registry.check()
