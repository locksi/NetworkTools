"""Accessibility and layout audit of every page, in both themes and at eight screen sizes.

    python e2e/accessibility.py [--seed db.sqlite3] [--out DIR] [--quick]

Runs axe-core (vendored in e2e/vendor) for WCAG 2.0 to 2.2 A and AA rules, and checks for sideways
page scrolling, controls pushed off screen and wrapped addresses. It does not replace testing with a
screen reader or by hand.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "independent"))
from harness import Browser, Server  # noqa: E402

SIZES = ((360, 800), (390, 844), (768, 1024), (1024, 768), (1366, 768), (1440, 900), (1920, 1080), (2560, 1440))
AXE_SIZES = ((390, 844), (1440, 900))
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
PAGES = ["/", "/academy/", "/academy/net06/", "/subnet/", "/learn/", "/learn/ipv4-addresses/", "/explorer/", "/practice/",
         "/binary/", "/puzzles/", "/design/", "/explain/", "/recall/", "/map/", "/progress/", "/performance/",
         "/mistakes/", "/study/", "/intensive/", "/review/", "/challenge/", "/assessments/", "/notes/",
         "/settings/", "/help/", "/search/?q=vlan", "/simulator/", "/simulator/labs/", "/simulator/troubleshoot/",
         "/academy/syllabus/", "/accounts/password/"]

LAYOUT = """() => {
  const found = [];
  const wide = document.documentElement.scrollWidth - innerWidth;
  if (wide > 0) found.push(`page scrolls sideways by ${wide}px`);
  const scrolls = (e) => { for (let p = e.parentElement; p; p = p.parentElement) {
    const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll' || o === 'hidden') return true; } return false; };
  document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary').forEach((e) => {
    const r = e.getBoundingClientRect(), style = getComputedStyle(e);
    if (!r.width || style.visibility === 'hidden' || e.closest('[inert], .sidebar, .skip, .sr')) return;
    if ((r.right > innerWidth + 1 || r.left < -1) && !scrolls(e))
      found.push(`off screen: ${e.tagName.toLowerCase()} "${(e.textContent || e.name || '').trim().slice(0, 40)}"`);
  });
  document.querySelectorAll('td.mono').forEach((c) => {
    const text = c.textContent.trim(), range = document.createRange();
    range.selectNodeContents(c);
    if (/^([0-9a-f]{2}:){5}[0-9a-f]{2}$|^(\\d+\\.){3}\\d+(\\/\\d+)?$/i.test(text) && range.getClientRects().length > 1)
      found.push(`address wraps: ${text}`);
  });
  return [...new Set(found)].slice(0, 12);
}"""


# Findings that were examined and left, each with the reason. They are reported, not hidden.
ACCEPTED = (
    ("label-content-name-mismatch", "g[data-link", "A cable is named by its two ends and state; the port and "
     "VLAN text drawn beside it is annotation, not the control's label."),
)


def accepted(problem):
    return any(problem["detail"].startswith(rule) and target in problem["detail"] for rule, target, _ in ACCEPTED)


def workspaces(browser):
    """A free network with two addressed hosts, and one guided lab."""
    page = browser.page
    browser.goto("/simulator/labs/")
    page.locator("#lab-sw-access form button").first.click()
    page.wait_for_load_state("networkidle")
    return ["/" + page.url.split("/", 3)[3]]


def audit(browser, path, theme, size, run_axe, axe_source):
    page = browser.page
    page.set_viewport_size({"width": size[0], "height": size[1]})
    browser.goto(path)
    page.evaluate("(t) => { localStorage.setItem('theme', t); }", theme)
    browser.goto(path)
    page.wait_for_timeout(150)
    problems = [{"kind": "layout", "detail": d} for d in page.evaluate(LAYOUT)]
    if run_axe:
        page.add_script_tag(content=axe_source)
        result = page.evaluate("(tags) => axe.run(document, {runOnly: {type: 'tag', values: tags}})", TAGS)
        for violation in result["violations"]:
            problems.append({"kind": "axe", "detail": f"{violation['id']} ({violation['impact']}): "
                             + "; ".join(n["target"][0] for n in violation["nodes"][:3])})
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed")
    parser.add_argument("--out", default="accessibility-report")
    parser.add_argument("--quick", action="store_true", help="only the two axe screen sizes")
    args = parser.parse_args()
    axe_source = (HERE / "vendor" / "axe.min.js").read_text()
    server = Server(args.out, seed=args.seed)
    browser = Browser(server)
    paths = PAGES + workspaces(browser)
    records, loads = [], 0
    for theme in ("light", "dark"):
        for size in (AXE_SIZES if args.quick else SIZES):
            for path in paths:
                for problem in audit(browser, path, theme, size, size in AXE_SIZES, axe_source):
                    records.append({"path": path, "theme": theme, "size": f"{size[0]}x{size[1]}", **problem})
                loads += 1
    browser.page.context.clear_cookies()          # the sign-in page is only shown to visitors
    for theme in ("light", "dark"):
        for size in (AXE_SIZES if args.quick else SIZES):
            for problem in audit(browser, "/accounts/login/", theme, size, size in AXE_SIZES, axe_source):
                records.append({"path": "/accounts/login/", "theme": theme, "size": f"{size[0]}x{size[1]}", **problem})
            loads += 1
    scripts = browser.problems + server.errors()
    kept = [r for r in records if accepted(r)]
    records = [r for r in records if not accepted(r)]
    for rule, target, reason in ACCEPTED:
        print(f"accepted: {rule} on {target}: {reason} ({sum(accepted(r) for r in kept)} occurrences)")
    (server.out / "accessibility.json").write_text(json.dumps({"findings": records}, indent=1))
    grouped = {}
    for r in records:
        grouped.setdefault((r["kind"], r["detail"].split(":")[0], r["path"]), []).append(r)
    for (_, _, path), found in grouped.items():
        print(path, found[0]["theme"], found[0]["size"], f"(x{len(found)})", found[0]["detail"][:230])
    print(f"{loads} page loads, {len(paths)} pages, {len(records)} findings; script/server problems: {scripts}")
    browser.close()
    server.stop()
    sys.exit(1 if records or scripts else 0)


if __name__ == "__main__":
    main()
