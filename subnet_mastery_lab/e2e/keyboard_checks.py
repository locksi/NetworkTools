"""Tasks done with the keyboard alone, and a visible-focus check at every Tab stop.

    python e2e/keyboard_checks.py [--out DIR]

Scripted key presses, not a person: it shows the controls can be reached and operated, not that doing so
is comfortable.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "independent"))
from harness import Browser, Server  # noqa: E402

# A focused control must differ from itself unfocused by an outline, a shadow or a thicker stroke.
FOCUSED = """() => {
  const e = document.activeElement;
  if (!e || e === document.body) return null;
  const shown = (n) => n && (getComputedStyle(n).outlineStyle !== 'none' && parseFloat(getComputedStyle(n).outlineWidth) > 0
    || getComputedStyle(n).boxShadow !== 'none');
  const shape = e.querySelector?.('rect, .halo, .wire');
  const ok = shown(e) || (e.closest('svg') && shape && parseFloat(getComputedStyle(shape).strokeWidth) >= 3)
    || shown(e.closest('label')) || shown(e.parentElement);   // a wrapper may carry the ring
  return { ok: Boolean(ok), what: `${e.tagName.toLowerCase()} ${e.id || e.getAttribute('class') || ''} "${(e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 30)}"` };
}"""


def tab_to(page, predicate, limit=200):
    """Press Tab until the focused element satisfies the script predicate."""
    for _ in range(limit):
        page.keyboard.press("Tab")
        if page.evaluate(f"() => {{ const e = document.activeElement; return Boolean({predicate}); }}"):
            return True
    return False


def focus_visibility(browser, path, stops=60):
    page = browser.page
    browser.goto(path)
    hidden = []
    for _ in range(stops):
        page.keyboard.press("Tab")
        found = page.evaluate(FOCUSED)
        if found and not found["ok"]:
            hidden.append(found["what"])
    return sorted(set(hidden))


def checks(browser):
    page = browser.page
    press = page.keyboard.press

    for path in ("/", "/academy/net06/", "/map/", "/simulator/labs/", "/settings/", "/notes/"):
        hidden = focus_visibility(browser, path)
        yield f"visible focus on {path}", not hidden, "; ".join(hidden[:4])

    browser.goto("/")
    press("Tab")
    yield "first Tab reaches a skip link", page.evaluate("document.activeElement.classList.contains('skip')"), ""
    press("/")
    yield "slash moves to search", page.evaluate("document.activeElement.type") == "search", ""
    page.keyboard.type("trunk")
    press("Enter")
    page.wait_for_load_state("networkidle")
    yield "search by keyboard", "/search/" in page.url, page.url

    browser.goto("/simulator/")
    form = "e.tagName === 'INPUT' && e.closest('form')?.querySelector('button')?.textContent.trim() === 'Create'"
    tab_to(page, form)
    page.keyboard.type("Keyboard only")
    press("Enter")
    page.wait_for_load_state("networkidle")
    for n in (1, 2):
        browser.goto("/" + page.url.split("/", 3)[3])
        tab_to(page, "e.dataset.type === 'pc'")
        press("Enter")
        page.wait_for_timeout(500)
        tab_to(page, "e.dataset?.cmd === 'save'") or press("Control+s")
        press("Control+s")
        page.wait_for_timeout(500)
    yield "two computers added from the library", page.locator("#nodes .node").count() == 2, ""

    first, second = page.locator("#nodes .node").all()
    first.focus()
    press("c")
    page.wait_for_timeout(300)
    second.focus()
    press("Enter")
    page.wait_for_timeout(600)
    yield "cabled with C and Enter", page.locator("#links .link").count() == 1, ""

    for n, node in enumerate(page.locator("#nodes .node").all(), start=1):
        node.focus()
        press("Enter")
        page.wait_for_timeout(300)
        tab_to(page, "e.name === 'ip:Eth0'")
        page.keyboard.type(f"10.0.0.{n}")
        tab_to(page, "e.name === 'prefix:Eth0'")
        page.keyboard.type("24")
        press("Enter")
        page.wait_for_timeout(600)
    yield "addresses entered", "10.0.0.2/24" in page.locator("#nodes").text_content(), ""

    tab_to(page, "e.id === 'ping-destination'", 300)
    page.keyboard.type("10.0.0.2")
    press("Enter")
    page.locator("#results strong").wait_for(timeout=20000)
    yield "ping run", "succeeded" in page.locator("#results strong").inner_text(), ""
    yield "an event reached and opened", bool(tab_to(page, "e.classList.contains('event')", 300)), ""
    press("ArrowDown")
    press("Enter")
    yield "arrow keys move through events", page.locator("#log tr.chosen").count() == 1, ""

    page.set_viewport_size({"width": 390, "height": 844})
    browser.goto("/")
    tab_to(page, "e.dataset.nav === 'open'")
    press("Enter")
    yield "menu opens on a phone", page.locator(".sidebar").is_visible() and page.evaluate(
        "Boolean(document.activeElement.closest('.sidebar'))"), ""
    press("Escape")
    yield "escape closes it and returns focus", page.evaluate("document.activeElement.dataset.nav") == "open", ""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="keyboard-checks")
    args = parser.parse_args()
    server = Server(args.out)
    browser = Browser(server)
    failed = 0
    for name, passed, detail in checks(browser):
        print("PASS" if passed else "FAIL", name, "" if passed else detail, flush=True)
        failed += not passed
    problems = browser.problems + server.errors()
    print("problems:", problems)
    browser.close()
    server.stop()
    sys.exit(1 if failed or problems else 0)


if __name__ == "__main__":
    main()
