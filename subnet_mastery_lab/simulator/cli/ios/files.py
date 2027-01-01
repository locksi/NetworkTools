"""Running and startup configuration: looking at them, saving, comparing, reloading."""

from ...services import configuration, runtime
from .. import args, executor, names
from ..executor import Refused
from . import EXEC, PRIV, ios, render

WORDS = {
    "show": "Show running system information", "copy": "Copy from one file to another",
    "running-config": "The configuration in use now", "startup-config": "The configuration read when the device starts",
    "write": "Write the running configuration", "memory": "Write it to the startup configuration",
    "erase": "Erase a file", "reload": "Restart the device", "configure": "Enter configuration mode",
    "replace": "Replace the running configuration", "nvram:startup-config": "With the startup configuration",
    "archive": "Configuration archive", "config": "Archived configurations",
    "differences": "Compare the startup configuration with the running one", "interface": "Of one interface only",
}
GROUP = "Configuration files"


def _configuration(config, kind, wanted=None):
    lines = render.text(config, kind)
    if wanted:
        found = next((rows for head, rows in render.sections(config, kind) if head == f"interface {wanted}"), None)
        if found is None:
            raise Refused("% Invalid input detected at '^' marker.", reason=f"{wanted} has not been created.")
        lines = ["!", f"interface {wanted}", *[f" {row}" for row in found], "end"]
    return lines


@ios("show.running", "show running-config [interface <interface>]", modes=(PRIV,), group=GROUP, kind="show", checks=True,
     args={"interface": args.interface("Interface to show", name="interface")}, words=WORDS,
     summary="Show the configuration in use now",
     details="Settings at their default are left out. The running configuration is in memory: a reload replaces it "
             "with the startup configuration.",
     objective="Read a configuration and find a setting in it",
     examples=[("show running-config", "The whole configuration"),
               ("show running-config interface fa0/1", "One interface"),
               ("show run | section interface", "Only the interface sections")],
     mistakes=[("Entering it at the > prompt", "It needs privileged EXEC mode: enable"),
               ("Entering it in configuration mode", "Use do show running-config")],
     topics=("cli20", "cli21"), lab="cli-restore")
def show_running(ctx, a):
    wanted = names.long(a["interface"]) if a.get("interface") else None
    lines = _configuration(ctx.device, ctx.kind, wanted)
    size = sum(len(line) + 1 for line in lines)
    ctx.print("Building configuration...", "", f"Current configuration : {size} bytes", *lines)


@ios("show.startup", "show startup-config", modes=(PRIV,), group=GROUP, kind="show", checks=True, words=WORDS,
     summary="Show the configuration the device will start with",
     details="It changes only when you save. If nothing was ever saved, the device starts with factory settings.",
     objective="Tell what would survive a reload", examples=[("show startup-config", "The saved configuration")],
     topics=("cli20",), lab="cli-restore")
def show_startup(ctx, a):
    saved = ctx.device.get("startup")
    if saved is None:
        ctx.print("startup-config is not present")
        return
    lines = _configuration(saved, ctx.kind)
    ctx.print(f"Using {sum(len(line) + 1 for line in lines)} out of 65536 bytes", *lines)


def _save(ctx):
    if configuration.status(ctx.device) == configuration.SAVED:
        return
    if ctx.device.get("startup") is not None:
        ctx.archive = "startup before saving"
    configuration.save(ctx.device)
    ctx.change()


@ios("copy.running.startup", "copy running-config startup-config", modes=(PRIV,), group=GROUP, words=WORDS, kind="exec",
     summary="Save the running configuration so that it survives a reload",
     details="The device asks for the file name; press Enter to accept startup-config.",
     objective="Save your work", examples=[("copy running-config startup-config", "Then Enter to confirm the name")],
     mistakes=[("Writing the two names the other way round", "Source comes first, then destination"),
               ("Forgetting to save", "Everything since the last save is lost at the next reload")],
     verify=["show startup-config", "show archive config differences"], topics=("cli20",), lab="cli-restore")
def copy_running(ctx, a):
    ctx.ask("Destination filename [startup-config]? ", "save", "startup-config")


@ios("write.memory", "write [memory]", modes=(PRIV,), group=GROUP, kind="exec", words=WORDS,
     summary="Save the running configuration, without being asked",
     details="The older and shorter form of copy running-config startup-config.", objective="Save your work",
     examples=[("write memory", "Saves at once"), ("wr", "The same")], verify=["show startup-config"],
     topics=("cli20",), lab="cli-restore")
def write_memory(ctx, a):
    ctx.print("Building configuration...", "[OK]")
    _save(ctx)


def answer_save(ctx, text):
    if text != "startup-config":
        raise Refused(f"%Error opening nvram:{text[:40]} (Invalid argument)",
                      reason="Only startup-config can be written here. Press Enter to accept it.")
    ctx.print("Building configuration...", "[OK]")
    _save(ctx)


@ios("erase.startup", ["erase startup-config", "write erase"], modes=(PRIV,), group=GROUP, kind="exec", words=WORDS,
     summary="Erase the startup configuration", details="The running configuration is not touched until a reload, "
     "after which the device has factory settings.", objective="Return a device to factory settings",
     examples=[("erase startup-config", "Followed by reload, the device is as new")],
     mistakes=[("Expecting the device to change at once", "It changes at the next reload")],
     verify=["show startup-config"], topics=("cli20",), lab="cli-restore")
def erase_startup(ctx, a):
    ctx.ask("Erasing the nvram filesystem will remove all configuration files! Continue? [confirm]", "erase", "y")


def answer_erase(ctx, text):
    if text.lower() not in ("y", "yes"):
        return
    if ctx.device.get("startup") is not None:
        ctx.archive = "startup before erasing"
        configuration.erase(ctx.device)
        ctx.change()
    ctx.print("[OK]", "Erase of nvram: complete")


@ios("reload", "reload", modes=(PRIV,), group=GROUP, kind="exec", words=WORDS,
     summary="Restart the device with its startup configuration",
     details="Unsaved changes are lost. MAC and ARP tables are empty afterwards, and spanning tree starts again on "
             "the device's ports.",
     objective="Predict what a restart keeps and what it loses",
     examples=[("reload", "Asks whether to save first if there are unsaved changes")],
     mistakes=[("Reloading before saving", "Answer yes to save first")],
     verify=["show running-config", "show version"], topics=("cli20",), lab="cli-restore")
def reload(ctx, a):
    if configuration.status(ctx.device) in (configuration.MODIFIED, configuration.NEVER):
        ctx.ask("System configuration has been modified. Save? [yes/no]: ", "reload_save")
    else:
        ctx.ask("Proceed with reload? [confirm]", "reload", "y")


def answer_reload_save(ctx, text):
    if text.lower() not in ("y", "yes", "n", "no"):
        ctx.print("% Please answer 'yes' or 'no'.")
        ctx.ask("System configuration has been modified. Save? [yes/no]: ", "reload_save")
        return
    if text.lower() in ("y", "yes"):
        ctx.print("Building configuration...", "[OK]")
        _save(ctx)
    ctx.ask("Proceed with reload? [confirm]", "reload", "y")


def answer_reload(ctx, text):
    if text.lower() not in ("y", "yes"):
        return
    if configuration.status(ctx.device) != configuration.SAVED:
        ctx.archive = "running before reload"
    restart(ctx)


def restart(ctx):
    """Run the startup configuration from scratch, with empty tables."""
    ctx.replace(configuration.reloaded(ctx.document, ctx.device))
    ctx.change(links=True)
    ctx.state = runtime.restart(ctx.state, ctx.net, ctx.session.device)
    ctx.session.enter(EXEC)
    ctx.clear = True
    ctx.print("System Bootstrap, simulated", f"{ctx.kind.label} with {len(ctx.device['interfaces'])} interfaces", "",
              "Loading the startup configuration... [OK]" if ctx.device.get("startup") is not None
              else "No startup configuration was found: using factory settings.", "",
              "Press RETURN to get started.", "")


@ios("configure.replace", "configure replace nvram:startup-config", modes=(PRIV,), group=GROUP, kind="exec", words=WORDS,
     summary="Go back to the startup configuration without a reload",
     details="Every difference is undone in one step. Tables and timers are not cleared, unlike a reload.",
     objective="Roll back changes that did not work",
     examples=[("configure replace nvram:startup-config", "The running configuration becomes the saved one")],
     verify=["show archive config differences"], topics=("cli20",), lab="cli-restore")
def configure_replace(ctx, a):
    if ctx.device.get("startup") is None:
        raise Refused("%Error opening nvram:startup-config (No such file or directory)",
                      reason="Nothing has been saved on this device yet.")
    ctx.archive = "running before replace"
    ctx.replace(configuration.reloaded(ctx.document, ctx.device))
    ctx.change(links=True)
    ctx.print("Total number of passes: 1", "Rollback Done")


@ios("show.differences", "show archive config differences", modes=(PRIV,), group=GROUP, kind="show", checks=True,
     words=WORDS, summary="Compare the startup configuration with the running one",
     details="Lines with + are only in the running configuration, lines with - only in the startup configuration.",
     objective="See exactly what has not been saved",
     examples=[("show archive config differences", "Nothing but the heading means nothing is unsaved")],
     topics=("cli20", "cli21"), lab="cli-restore")
def show_differences(ctx, a):
    saved = ctx.device.get("startup")
    if saved is None:
        raise Refused("%Error opening nvram:startup-config (No such file or directory)",
                      reason="Nothing has been saved on this device yet.")
    ctx.print("!Contextual Config Diffs:")
    shown = ""
    for row in render.difference(saved, ctx.device, ctx.kind):
        if row["op"] == "same":
            continue
        if row["section"] and row["section"] != shown and row["text"] != row["section"]:
            ctx.print(row["section"])
        shown = row["section"]
        if row["op"] in ("removed", "changed"):
            ctx.print(f"-{row['was'] or row['text']}")
        if row["op"] in ("added", "changed"):
            ctx.print(f"+{row['text']}")


executor.SHELLS["ios"].answers.update(save=answer_save, erase=answer_erase, reload=answer_reload,
                                      reload_save=answer_reload_save)
