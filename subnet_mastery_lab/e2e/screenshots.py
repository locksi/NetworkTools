#!/usr/bin/env python3
"""Screenshots of the main screens, for before/after comparison and visual inspection.

    python e2e/screenshots.py OUT_DIR [--seed some.sqlite3]

``--seed`` copies an existing database first, so screens show real progress.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "independent"))
from harness import Browser, Server   # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out")
    parser.add_argument("--seed")
    args = parser.parse_args()
    server = Server(args.out, seed=args.seed)
    browser = Browser(server, scale=2)
    page = browser.page

    def shot(name, full=False):
        browser.settle()
        page.screenshot(path=server.out / f"{name}.jpg", type="jpeg", quality=72, full_page=full, scale="device")
        print(name)

    for name, path in (("dashboard", "/"), ("academy", "/academy/"), ("lesson", "/academy/net07/"),
                       ("knowledge-map", "/map/"), ("analytics", "/progress/"), ("labs", "/simulator/labs/")):
        browser.goto(path)
        shot(name)
    browser.goto("/simulator/labs/")
    page.locator("#lab-sw-stick button").first.click()
    shot("lab")
    page.locator('#nodes .node[aria-label^="R1, "] circle.halo').click()
    shot("device-configuration")
    page.locator('#nodes .node[aria-label^="SW1, "] circle.halo').click()
    page.locator("#ping-source").select_option(label="A")
    page.locator("#ping-destination").fill("192.168.255.1")
    page.locator("#speed").fill("5")
    page.get_by_role("button", name="Run ping").click()
    page.locator("#results strong").first.wait_for(timeout=60000)
    shot("packet-inspector")
    browser.goto("/simulator/troubleshoot/")
    page.locator('form:has(input[value="intermediate"]) button').click()
    shot("troubleshooting")
    page.emulate_media(color_scheme="dark", reduced_motion="reduce")
    browser.goto("/")
    shot("dark-dashboard")
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(color_scheme="light", reduced_motion="reduce")
    browser.goto("/")
    shot("mobile-dashboard")
    browser.close()


if __name__ == "__main__":
    main()
