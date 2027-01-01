"""A Windows-style command prompt for simulated desktops, laptops and servers.

Only the commands registered here exist. They read and change simulated interfaces.
"""

from functools import partial
from types import MappingProxyType

from . import executor, registry

SHELL = "shell"
PROFILE = registry.add_profile(registry.Profile(
    code="windows", title="Windows-style command prompt", vendor="Windows style", start=SHELL, abbreviates="none",
    modes=MappingProxyType({SHELL: registry.Mode(SHELL, "command prompt", "C:\\>", "this is where a session starts")})))
win = partial(registry.command, profile="windows", modes=(SHELL,))


class Windows(executor.Shell):
    def banner(self, device):
        return ["Simulated command prompt. Type help for the commands it has.", ""]

    def reject(self, session, device, line, problem):
        first = line.split()[0]
        if problem.at == 0 or not problem.token:
            return [f"'{first}' is not recognized as an internal or external command,",
                    "operable program or batch file."] if problem.kind == "invalid" else [
                        "The syntax of the command is incorrect."]
        return [f"Bad option or parameter {problem.token}."]


executor.SHELLS["windows"] = Windows(PROFILE)


@win("hostname", "hostname", group="Host tools", kind="show", summary="Show the name of this computer",
     objective="Know which computer you are on", examples=[("hostname", "Prints PC1")], topics=("cli01",))
def hostname(ctx, a):
    ctx.print(ctx.device["name"])


@win("cls", "cls", group="Host tools", kind="session", summary="Clear the screen",
     examples=[("cls", "An empty screen")], topics=("cli01",))
def cls(ctx, a):
    ctx.clear = True
