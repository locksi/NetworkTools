"""Moving between modes, the hostname, and commands about the terminal itself."""

from .. import args, names
from ..executor import Refused
from . import CONFIG, CONFIG_MODES, EXEC, PRIV, SHOW, ios


@ios("enable", "enable", modes=SHOW, group="General", kind="session",
     summary="Enter privileged EXEC mode",
     details="User EXEC mode only looks at a few things. Privileged EXEC mode shows everything and is the way to "
             "configuration. The prompt changes from > to #. No password is set in this simulator.",
     objective="Know which mode you are in from the prompt", examples=[("enable", "The prompt becomes SW1#")],
     mistakes=[("Typing configuration commands at the > prompt", "Enter enable and then configure terminal first")],
     verify=["show running-config"], topics=("cli02",), lab="cli-modes")
def enable(ctx, a):
    ctx.session.enter(PRIV)


@ios("disable", "disable", modes=(PRIV,), group="General", kind="session",
     summary="Return to user EXEC mode", objective="Leave privileged mode when you have finished",
     examples=[("disable", "The prompt becomes SW1>")], topics=("cli02",), lab="cli-modes")
def disable(ctx, a):
    ctx.session.enter(EXEC)


@ios("configure.terminal", "configure terminal", modes=(PRIV,), group="General", kind="session",
     words={"configure": "Enter configuration mode", "terminal": "Configure from the terminal"},
     summary="Enter global configuration mode",
     details="Changes made in configuration mode take effect at once, in the running configuration. They are not "
             "kept across a reload until you save them.",
     objective="Move from looking at a device to configuring it",
     examples=[("configure terminal", "The prompt becomes SW1(config)#"), ("conf t", "The same, abbreviated")],
     mistakes=[("Entering it at the > prompt", "Privileged mode is needed first: enable")],
     verify=["show running-config"], topics=("cli02",), lab="cli-modes")
def configure_terminal(ctx, a):
    ctx.print("Enter configuration commands, one per line.  End with CNTL/Z.")
    ctx.session.enter(CONFIG)


@ios("exit", "exit", modes=SHOW + CONFIG_MODES, group="General", kind="session",
     summary="Leave the current mode", details="From an interface back to global configuration, from there to "
     "privileged EXEC mode, and from EXEC mode the session itself ends.",
     objective="Step back one mode at a time", examples=[("exit", "SW1(config-if)# becomes SW1(config)#")],
     mistakes=[("Using exit several times to leave configuration", "end returns to SW1# at once")],
     topics=("cli02",), lab="cli-modes")
def leave(ctx, a):
    mode = ctx.session.mode
    if mode in CONFIG_MODES:
        ctx.session.enter(PRIV if mode == CONFIG else CONFIG)
        return
    log_out(ctx)


@ios("logout", "logout", modes=SHOW, group="General", kind="session", summary="End the session", hidden=True)
def logout(ctx, a):
    log_out(ctx)


def log_out(ctx):
    ctx.session.enter(EXEC)
    ctx.clear = True
    ctx.print("", f"{names.hostname(ctx.device)} con0 is now available", "", "Press RETURN to get started.", "")


@ios("end", "end", modes=CONFIG_MODES, group="General", kind="session",
     summary="Return to privileged EXEC mode", details="Works from any configuration mode. Ctrl+Z does the same.",
     objective="Leave configuration in one step", examples=[("end", "SW1(config-if)# becomes SW1#")],
     topics=("cli02",), lab="cli-modes")
def end(ctx, a):
    ctx.session.enter(PRIV)


@ios("do", "do <line>", modes=CONFIG_MODES, group="General", kind="session",
     args={"line": args.line("An EXEC command, such as show running-config", 400)},
     summary="Run an EXEC command without leaving configuration mode",
     objective="Check your work while you configure", examples=[("do show ip interface brief",
                                                                 "Shows the interfaces; the mode does not change")],
     mistakes=[("Typing show in configuration mode", "Put do in front of it")], topics=("cli03",), lab="cli-help")
def do(ctx, a):
    raise Refused("% Incomplete command.")      # the shell reads the rest of the line itself


@ios("hostname", "hostname <name>", no="hostname [<name>]", modes=(CONFIG,), group="General",
     args={"name": args.word("WORD", "This system's network name", r"[A-Za-z][A-Za-z0-9_-]{0,23}", length=24,
                             reason="A hostname starts with a letter and has up to 24 letters, digits, - or _.",
                             name="name")},
     summary="Name the device", details="The name appears in the prompt, in the running configuration and on the "
     "canvas. In this simulator every device in a network has a different name.",
     objective="Give devices names that say where and what they are",
     examples=[("hostname SW-FLOOR1", "The prompt becomes SW-FLOOR1(config)#")],
     mistakes=[("A name with spaces", "Use - or _ instead")], verify=["show running-config | include hostname"],
     topics=("cli04",), lab="cli-hostnames")
def hostname(ctx, a):
    ctx.device["name"] = a.get("name") if not a.negated else factory_name(ctx)
    ctx.change()


def factory_name(ctx):
    """Switch or Router, with a number if the network already has one."""
    stem = "Router" if not ctx.kind.bridges else "Switch"
    taken = {d["name"].lower() for d in ctx.document["devices"] if d["id"] != ctx.device["id"]}
    return next(n for n in [stem] + [f"{stem}{i}" for i in range(2, 60)] if n.lower() not in taken)


@ios("show.version", "show version", modes=SHOW, group="General", kind="show", checks=True,
     words={"show": "Show running system information", "version": "System hardware and software status"},
     summary="Show what the device is and how long it has run",
     objective="Identify a device before working on it",
     examples=[("show version", "Model, ports and uptime in simulated time")], topics=("cli01",), lab="cli-modes")
def show_version(ctx, a):
    device, ports = ctx.device, ctx.device["interfaces"]
    started = (ctx.state.get("started") or {}).get(device["id"], 0)
    minutes, seconds = divmod(max(0, ctx.state["time"] - started), 60)
    kind = "FastEthernet" if ctx.kind.bridges else "GigabitEthernet"
    ctx.print("Network Mastery Lab, simulated device with an IOS-style command line",
              f"{names.hostname(device)} uptime is {minutes} minutes, {seconds} seconds (simulated time)", "",
              f"Device type: {ctx.kind.label}", f"{len(ports)} {kind} interfaces",
              f"Base ethernet MAC Address       : {min(i['mac'] for i in ports)}",
              "Configuration register is 0x2102")


@ios("show.history", "show history", modes=SHOW, group="General", kind="show",
     words={"history": "Display the session command history"}, summary="List the last commands of this session",
     objective="Recall and reuse earlier commands",
     examples=[("show history", "The last 20 lines; the arrow keys walk through the same list")],
     topics=("cli03",), lab="cli-help")
def show_history(ctx, a):
    ctx.print(*[f"  {line}" for line in ctx.session.history])


@ios("terminal.length", "terminal length <lines>", modes=SHOW, group="General", kind="session",
     args={"lines": args.number(0, 512, "Number of lines on screen (0 for no pausing)", name="lines")},
     words={"terminal": "Set terminal line parameters", "length": "Set number of lines on a screen"},
     summary="Set how many lines are shown before --More--",
     objective="Read long output at your own pace, or all at once",
     examples=[("terminal length 0", "Long output is no longer paused"), ("terminal length 24", "The usual setting")],
     topics=("cli03",), lab="cli-help")
def terminal_length(ctx, a):
    ctx.session.length = a["lines"]
