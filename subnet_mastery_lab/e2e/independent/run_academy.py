#!/usr/bin/env python3
"""The 18 modules, all 198 assessment questions, assessment locks and persistence, through the browser.

Answers come from answers.json, an answer key written from networking principles (not exported
from the application's marking data).

    python e2e/independent/run_academy.py [--out DIR]
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from harness import Browser, Server   # noqa: E402

KEY = {(a["module"], a["stem"], a["exhibit"].strip()): a["answer"]
       for a in json.loads((Path(__file__).parent / "answers.json").read_text())}
CODES = [f"net{n:02d}" for n in range(1, 19)]
# Who receives the first host's broadcast in each module's example network, worked out from its caption.
RECEIVERS = {"net01": "BC", "net02": "", "net03": "C", "net04": "BC", "net05": "C", "net06": "C", "net07": "C",
             "net08": "C", "net09": "C", "net10": "C", "net11": "", "net12": "", "net13": "", "net14": "",
             "net15": "BC", "net16": "BC", "net17": "BC", "net18": ""}
SECTIONS = ["Learning objectives", "Concept", "In plain words", "Technical detail", "In the real world",
            "Explore the network", "Worked examples", "Predict, then observe", "Guided practice", "Practical exercise",
            "Independent exercise", "Knowledge check", "Explain it in your own words", "Summary and review",
            "Common mistakes", "Review questions", "Scheduled review", "Notes and bookmarks"]
REFERENCE_PAGES = ["/academy/net04/", "/simulator/labs/", "/simulator/troubleshoot/", "/explorer/",
                   "/mistakes/"]
results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print(f"{'PASS' if condition else 'FAIL'} {name}" + ("" if condition else f"  {detail}"), flush=True)


def locked(browser, path):
    browser.goto(path)
    return browser.page.locator("h1").first.inner_text() == "Locked during your assessment"


def modules_pages(browser):
    page = browser.page
    browser.goto("/academy/")
    check("academy lists 18 modules", page.locator("ol.modules li").count() == 18)
    for code in CODES:
        browser.goto(f"/academy/{code}/")
        headings = " | ".join(page.locator("main h2, main h3").all_inner_texts())
        missing = [s for s in SECTIONS if s not in headings]
        boxes = page.locator('#observe input[name="receivers"]')
        labels = page.locator("#observe label.check")
        for index in range(boxes.count()):
            if labels.nth(index).inner_text().strip() in RECEIVERS[code]:
                boxes.nth(index).check()
        page.get_by_role("button", name="Check my prediction by simulating").click()
        browser.settle()
        verdict = page.locator('#observe [role="status"] p').first.inner_text()
        check(f"{code} page sections and prediction", not missing and verdict.startswith("✓"),
              f"missing {missing}; {verdict}")


def answer(page, code):
    stem = page.locator("h1.question").inner_text().strip()
    exhibit = page.locator("pre.exhibit").inner_text().strip() if page.locator("pre.exhibit").count() else ""
    right = KEY[(code, stem, exhibit)]
    form = page.locator("form.answer")
    text = form.locator('input[type="text"]')
    if text.count():
        text.fill(right)
    else:
        for item in right.split("|"):
            item = {"yes": "Yes, the ping succeeds", "no": "No, it fails"}.get(item, item)
            form.get_by_label(item, exact=True).check()
    form.get_by_role("button", name="Submit").click()
    return stem, exhibit


def assessment(browser, code, give_up=False):
    page = browser.page
    browser.goto(f"/academy/{code}/")
    page.get_by_role("button", name="Take the module assessment").click()
    browser.settle()
    seen = []
    while page.locator("form.answer").count():
        if give_up:
            page.get_by_role("button", name="I don't know").click()
        else:
            seen.append(answer(page, code))
        browser.settle()
    return seen, page.locator('main p[role="status"]').inner_text()


def all_questions(browser):
    # A failed assessment first: nothing is completed by it.
    _, verdict = assessment(browser, "net01", give_up=True)
    check("answering nothing scores 0% and does not complete", verdict.startswith("0 of 6") and
          "Module completed" not in verdict, verdict)
    total = 0
    for code in CODES:
        wanted = {(stem, exhibit) for c, stem, exhibit in KEY if c == code}
        seen, verdicts = set(), []
        for _ in range(4):
            if seen >= wanted:
                break
            shown, verdict = assessment(browser, code)
            seen |= set(shown)
            verdicts.append(verdict)
        total += len(seen)
        check(f"{code} all {len(wanted)} questions graded as the key says",
              seen == wanted and all(v.startswith("6 of 6") for v in verdicts),
              f"saw {len(seen)}; {verdicts}")
        if any(not v.startswith("6 of 6") for v in verdicts):
            browser.page.screenshot(path=browser.server.out / f"FAIL-{code}.png", full_page=True)
    check("198 distinct questions answered", total == 198, str(total))


def locks(browser):
    page, server = browser.page, browser.server
    # A simulator tab that is already open must stop working when an assessment starts elsewhere.
    browser.goto("/simulator/labs/")
    page.locator("#lab-direct").get_by_role("button", name=re.compile("guided|Resume", re.I)).click()
    browser.settle()
    workspace = page.url
    other = page.context.new_page()
    other.goto(server.base + "/academy/net05/")
    other.get_by_role("button", name="Take the module assessment").click()
    other.wait_for_load_state("load")
    url = other.url
    question = other.locator("h1.question").inner_text()
    before = len(browser.problems)
    page.get_by_role("button", name="Check my network").click()
    browser.settle()
    check("an already open lab cannot be checked during an assessment",
          "locked while an assessment" in page.locator("body").inner_text())
    del browser.problems[before:]          # the refusal (HTTP 423) is the expected response
    other.close()
    for path in REFERENCE_PAGES:
        check(f"{path} locked during an assessment", locked(browser, path))
    # The saved-network list stays open (names only); no network can be opened from it.
    browser.goto("/simulator/")
    page.locator('form:has(input[name="name"])').first.locator('button').click()
    browser.settle()
    check("a new network cannot be opened during an assessment",
          page.locator("h1").first.inner_text() == "Locked during your assessment")
    server.restart()
    check("the lock survives a server restart", locked(browser, "/academy/net05/"))
    browser.page.goto(url)
    check("the same question is waiting after restart", page.locator("h1.question").inner_text() == question)
    page.goto(workspace)
    check("the lab workspace stays locked after restart",
          page.locator("h1").first.inner_text() == "Locked during your assessment")
    page.goto(url)
    page.get_by_role("button", name="End the assessment").click()
    browser.settle()
    for path in REFERENCE_PAGES:
        check(f"{path} open again afterwards", not locked(browser, path))


def persistence(browser):
    page, server = browser.page, browser.server
    server.restart()
    browser.goto("/academy/")
    done = page.locator("ol.modules li.status-completed").count()
    check("all 18 modules stay completed after restart", done == 18, str(done))
    browser.goto("/academy/net07/")
    check("best assessment score persists", "Best assessment: 100%" in page.locator("main").inner_text())
    page.get_by_role("button", name="Open this network in the simulator").click()
    browser.settle()
    url = page.url
    page.locator('#nodes .node[aria-label^="A, "] circle.halo').click()
    page.locator('form.device-form input[name="name"]').fill("Reception")
    page.get_by_role("button", name="Apply changes").click()
    page.get_by_role("button", name="Save", exact=True).click()
    browser.settle()
    server.restart()
    browser.goto(url.removeprefix(server.base))
    check("a saved network survives a restart",
          page.locator('#nodes .node[aria-label^="Reception, "]').count() == 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out")
    args = parser.parse_args()
    server = Server(args.out)
    browser = Browser(server)
    started = time.time()
    for step in (modules_pages, all_questions, locks, persistence):
        try:
            step(browser)
        except Exception as error:   # noqa: BLE001
            check(step.__name__, False, str(error)[:800])
            browser.page.screenshot(path=server.out / f"FAIL-{step.__name__}.png")
    browser.close()
    check("no script, console or HTTP errors", not browser.problems, str(browser.problems[:5]))
    check("no server errors", not server.errors(), str(server.errors()[:5]))
    failed = [r for r in results if not r[1]]
    (server.out / "academy_report.md").write_text("\n".join(
        ["# Independent academy report", "", f"{len(results) - len(failed)} of {len(results)} checks passed in "
         f"{time.time() - started:.0f} s.", "", "| Check | Result |", "|---|---|"]
        + [f"| {name} | {'Pass' if ok else '**Fail**: ' + detail} |" for name, ok, detail in results]) + "\n")
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed in {time.time() - started:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
