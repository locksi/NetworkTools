"""Browser checks of the simulator workspace itself: arranging, panels, tabs, zoom and full screen.

    python e2e/workspace_checks.py [--out DIR]
"""

import argparse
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
    page.get_by_label("Name").fill("Workspace checks")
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="workspace-checks")
    args = parser.parse_args()
    server = Server(args.out)
    browser = Browser(server)
    failed = 0
    for name, passed in checks(browser.page, browser):
        print("PASS" if passed else "FAIL", name)
        failed += not passed
    problems = browser.problems + server.errors()
    print("problems:", problems)
    browser.close()
    server.stop()
    sys.exit(1 if failed or problems else 0)


if __name__ == "__main__":
    main()
