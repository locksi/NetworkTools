"""A restricted Linux-style shell for simulated servers and desktops.

It is not a shell: there are no pipes, variables, files or programs, only the commands
registered here. They read and change simulated interfaces.
"""

from functools import partial
from types import MappingProxyType

from . import executor, names, registry

SHELL = "shell"
PROFILE = registry.add_profile(registry.Profile(
    code="linux", title="Linux-style shell", vendor="Linux style", start=SHELL, abbreviates="options",
    modes=MappingProxyType({SHELL: registry.Mode(SHELL, "shell", "root@{name}:~# ", "this is where a session starts")})))
sh = partial(registry.command, profile="linux", modes=(SHELL,))


class Linux(executor.Shell):
    def banner(self, device):
        return [f"Simulated shell on {names.hostname(device)}. Type help for the commands it has.", ""]

    def reject(self, session, device, line, problem):
        first = line.split()[0]
        if problem.at == 0:
            return [f"-bash: {first}: command not found"]
        if problem.kind == "incomplete":
            return [f"{first}: the command is incomplete"]
        return [f'{first}: "{problem.token}" is not understood here']


executor.SHELLS["linux"] = Linux(PROFILE)


@sh("hostname", "hostname", group="Host tools", kind="show", summary="Show the name of this computer",
    objective="Know which computer you are on", examples=[("hostname", "Prints server1")], topics=("cli01",))
def hostname(ctx, a):
    ctx.print(names.hostname(ctx.device))


@sh("clear", "clear", group="Host tools", kind="session", summary="Clear the screen",
    examples=[("clear", "An empty screen")], topics=("cli01",))
def clear(ctx, a):
    ctx.clear = True
