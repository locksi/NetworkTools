"""Browser checks of the simulator workspace itself: arranging, panels, tabs, zoom and full screen.

    python e2e/workspace_checks.py [--out DIR]
"""

import argparse
import itertools
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "independent"))
from harness import Browser, Server  # noqa: E402


def positions(page):
    return {label.split(",")[0]: tuple(map(float, re.findall(r"-?[\d.]+", transform)[:2])) for label, transform in
            page.eval_on_selector_all("#nodes .node", "ns => ns.map(n => [n.getAttribute('aria-label'), n.getAttribute('transform')])")}


def view(page):
    return [float(v) for v in re.findall(r"-?[\d.]+", page.get_attribute("#view", "transform"))]


def checks(page, browser):
    browser.goto("/simulator/")
    page.locator("form", has=page.get_by_role("button", name="Create")).get_by_label("Name").fill("Workspace checks")
    page.get_by_role("button", name="Create").click()
    page.wait_for_load_state("networkidle")
    for label, point in (("Desktop computer", (80, 80)), ("Laptop", (260, 180)), ("Layer 2 switch", (420, 120))):
        page.locator(".palette", has_text=label).click()
        page.locator("#canvas").click(position={"x": point[0], "y": point[1]})
        page.wait_for_timeout(300)
    start = positions(page)
    yield "three devices placed from the library", len(start) == 3

    page.locator('[data-cmd="multi"]').click()
    for node in page.locator("#nodes .node").all():
        if "selected" not in node.get_attribute("class"):
            node.click()
    page.locator("details.menu summary").click()
    page.get_by_role("button", name="Align top").click()
    page.wait_for_timeout(400)
    yield "align top", len({y for _, y in positions(page).values()}) == 1
    page.locator("details.menu summary").click()
    page.get_by_role("button", name="Space evenly across").click()
    page.wait_for_timeout(400)
    xs = sorted(x for x, _ in positions(page).values())
    yield "space evenly across", abs((xs[1] - xs[0]) - (xs[2] - xs[1])) <= 1

    before = positions(page)
    page.evaluate("window.confirm = () => false")
    page.locator("details.menu summary").click()
    page.get_by_role("button", name="Auto-arrange all").click()
    page.wait_for_timeout(300)
    yield "auto-arrange cancelled leaves the layout alone", positions(page) == before
    page.evaluate("window.confirm = () => true")
    page.locator("details.menu summary").click()
    page.get_by_role("button", name="Auto-arrange all").click()
    page.wait_for_timeout(500)
    arranged = positions(page)
    yield "auto-arrange puts the switch above the hosts", arranged["SW1"][1] < min(y for name, (_, y) in arranged.items() if name != "SW1")
    page.locator('[data-cmd="undo"]').click()
    page.wait_for_timeout(500)
    yield "undo restores the manual layout", positions(page) == before

    box = page.locator("#canvas").bounding_box()
    at = (box["x"] + 100, box["y"] + 60)
    x, y, k = view(page)
    world = ((100 - x) / k, (60 - y) / k)
    page.mouse.move(*at)
    page.mouse.wheel(0, -100)
    page.wait_for_timeout(200)
    x2, y2, k2 = view(page)
    yield "wheel zoom keeps the point under the cursor", k2 > k and abs(world[0] * k2 + x2 - 100) < 1 and abs(world[1] * k2 + y2 - 60) < 1

    page.locator('[data-cmd="minimap"]').click()
    yield "minimap shows every device", page.locator("#minimap circle").count() == 3

    page.get_by_role("tab", name="Status").click()
    yield "status tab lists the network", "3 devices" in page.locator("#side-status").inner_text()
    page.get_by_role("tab", name="Status").press("ArrowRight")
    yield "tabs move with the arrow keys", page.locator("#side-help").is_visible()

    widths = {}
    for name, key in (("Resize the left panel", "ArrowRight"), ("Resize the properties panel", "ArrowLeft"),
                      ("Resize the events panel", "ArrowUp")):
        bar = page.get_by_role("separator", name=name)
        bar.press(key)
        before_value = int(bar.get_attribute("aria-valuenow"))
        bar.press(key)
        widths[name] = int(bar.get_attribute("aria-valuenow"))
        yield f"{name.lower()} with the keyboard", widths[name] > before_value
    page.locator('[data-cmd="save"]').click()
    page.wait_for_timeout(500)
    page.reload()
    page.wait_for_load_state("networkidle")
    kept = {name: int(page.get_by_role("separator", name=name).get_attribute("aria-valuenow")) for name in widths}
    yield "panel sizes survive a reload", kept == widths

    for panel, selector in (("devices", ".devices"), ("props", ".side.right"), ("events", ".events")):
        toggle = page.locator(f'[data-panel="{panel}"]')
        toggle.click()
        hidden = not page.locator(selector).is_visible()
        toggle.click()
        yield f"{panel} panel hides and returns", hidden and page.locator(selector).is_visible()

    page.locator('[data-cmd="fullscreen"]').click()
    page.wait_for_timeout(400)
    yield "full screen opens", page.evaluate("document.fullscreenElement?.id") == "sim"
    page.locator('[data-cmd="fullscreen"]').click()
    page.wait_for_timeout(400)
    yield "full screen closes", page.evaluate("document.fullscreenElement") is None


def packet_checks(page, browser):
    """The event list and packet inspector, on the routed VLAN example of a fresh ping between two hosts."""
    browser.goto("/simulator/")
    page.locator("form", has=page.get_by_role("button", name="Create")).get_by_label("Name").fill("Inspector checks")
    page.get_by_role("button", name="Create").click()
    page.wait_for_load_state("networkidle")
    for label, x in (("Desktop computer", 80), ("Desktop computer", 420)):
        page.locator(".palette", has_text=label).click()
        page.locator("#canvas").click(position={"x": x, "y": 100})
        page.wait_for_timeout(300)
    page.locator('[data-cmd="connect"]').click()
    for node in page.locator("#nodes .node").all():
        node.click()
        page.wait_for_timeout(300)
    for n, node in enumerate(page.locator("#nodes .node").all(), start=1):
        node.click()
        form = page.locator('[data-area="props"] form.device-form')
        form.locator('[name="ip:Eth0"]').fill(f"192.168.5.{n}")
        form.locator('[name="prefix:Eth0"]').fill("24")
        page.get_by_role("button", name="Apply changes").click()
        page.wait_for_timeout(500)
    page.locator("#ping-source").select_option(index=0)
    page.locator("#ping-destination").fill("192.168.5.2")
    page.locator("#speed").fill("5")
    page.get_by_role("button", name="Run ping").click()
    page.locator("#results strong").wait_for()
    rows = page.locator("#log tr")
    total = rows.count()
    yield "events are listed in a table", total > 3
    yield "addresses stay on one line", page.eval_on_selector_all(
        "#log td.mono", "cells => cells.every(c => c.getClientRects().length === 1 && getComputedStyle(c).whiteSpace === 'nowrap')")
    page.locator("#f-protocol").select_option("ARP")
    kinds = set(page.locator("#log tr td:nth-child(2)").all_inner_texts())
    page.locator("#f-protocol").select_option("ICMP")
    yield "protocol filter keeps only the chosen protocol", kinds == {"ARP"} and set(
        page.locator("#log tr td:nth-child(2)").all_inner_texts()) == {"ICMP"}
    page.locator("#f-protocol").select_option("")
    page.locator("#f-result").select_option("drop")
    yield "dropped filter is empty for a working ping", rows.count() == 0
    page.locator("#f-result").select_option("")
    page.locator("#event-search").fill("192.168.5.2")
    yield "search narrows the list", 0 < rows.count() <= total
    page.locator("#event-search").fill("")
    page.locator("#log tr", has=page.locator("td:nth-child(6)", has_text="Eth0")).first.click()
    yield "a chosen event is marked in the list and on the canvas", (
        page.locator("#log tr.chosen").count() == 1 and page.locator("#nodes .node.traced").count() == 1
        and page.locator("#links .link.traced").count() == 1)
    rows.first.locator("button").press("ArrowDown")
    yield "arrow keys move through events", page.locator("#log tr.chosen").get_attribute("data-n") == "2"
    layer = page.locator("#detail details.layer", has_text="Ethernet")
    layer.locator("summary").click()
    rows.nth(2).click()
    yield "a folded layer stays folded", page.locator("#detail details.layer", has_text="Ethernet").get_attribute("open") is None
    width = page.locator("#detail").bounding_box()["width"]
    page.get_by_role("separator", name="Resize the packet inspector").press("ArrowLeft")
    yield "the inspector can be widened", page.locator("#detail").bounding_box()["width"] > width
    page.screenshot(path=browser.server.out / "inspector.png")


def map_checks(page, browser):
    """The knowledge map: pan and zoom, search, folding, domains, keyboard and the list view."""
    page.set_viewport_size({"width": 1440, "height": 900})
    browser.goto("/map/")
    topics = page.locator("#map-svg .topic")
    total = topics.count()
    yield "map draws every topic", total == page.locator("#map-list li").count() > 30
    inside = """() => { const b = document.getElementById('map-svg').getBoundingClientRect();
        return [...document.querySelectorAll('.topic')].every(t => { const r = t.getBoundingClientRect();
          return r.left >= b.left - 1 && r.right <= b.right + 1 && r.top >= b.top - 1 && r.bottom <= b.bottom + 1; }); }"""
    readable = page.locator(".topic.current").bounding_box()
    yield "map opens at a readable size on the recommended topic", readable["height"] > 35
    page.locator('[data-map="fit"]').click()
    yield "fit shows every topic", page.evaluate(inside)
    scale = lambda: float(re.findall(r"scale\(([\d.]+)", page.get_attribute("#map-view", "transform"))[0])
    before = scale()
    page.locator('[data-map="zoomin"]').click()
    yield "zoom in", scale() > before
    page.locator('[data-map="fit"]').click()
    yield "fit again", page.evaluate(inside)
    page.locator("#map-search").fill("Trunk ports")
    yield "search selects the topic", page.locator("#map-details h2").inner_text() == "Trunk ports"
    yield "its prerequisites are highlighted", page.locator(".topic.chain").count() > 2
    page.locator("#map-search").fill("")
    page.locator('input[data-area="Later milestone"]').uncheck()
    yield "a domain can be hidden", topics.count() < total
    page.locator('input[data-area="Later milestone"]').check()
    page.locator('[data-map="next"]').click()
    yield "the recommended topic is marked", page.locator(".topic.current.selected").count() == 1
    page.locator("#map-details").get_by_role("button", name="Hide what builds on this").click()
    yield "a branch folds", topics.count() < total
    page.locator("#map-details").get_by_role("button", name="Show what builds on this").click()
    yield "and unfolds", topics.count() == total
    first = page.locator('.topic[data-id="binary"]')
    first.focus()
    page.keyboard.press("ArrowRight")
    yield "arrow keys follow dependencies", page.evaluate("document.activeElement.dataset.id") != "binary"
    page.keyboard.press("Enter")
    yield "enter opens the details", page.locator(".topic.selected:focus").count() == 1
    page.locator('[data-map="view"]').click()
    yield "list view", page.locator("#map-list").is_visible() and not page.locator("#kmap").is_visible()
    page.screenshot(path=browser.server.out / "map-list.png")
    page.locator('[data-map="view"]').click()
    page.screenshot(path=browser.server.out / "map.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="workspace-checks")
    args = parser.parse_args()
    server = Server(args.out)
    browser = Browser(server)
    failed = 0
    for name, passed in itertools.chain(checks(browser.page, browser), packet_checks(browser.page, browser), map_checks(browser.page, browser)):
        print("PASS" if passed else "FAIL", name)
        failed += not passed
    problems = browser.problems + server.errors()
    print("problems:", problems)
    browser.close()
    server.stop()
    sys.exit(1 if failed or problems else 0)


if __name__ == "__main__":
    main()
