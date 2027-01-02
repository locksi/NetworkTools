"""Two people use the application in a real browser; neither sees the other's work.

    python e2e/accounts_check.py [--out DIR]

Runs on a desktop and a phone-sized screen against its own server and database.
"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "independent"))
from harness import APP, Browser, Server  # noqa: E402

import signin  # noqa: E402

ADD_USERS = """
from django.contrib.auth import get_user_model
for name in ("usera", "userb"):
    get_user_model().objects.create_user(name, password="Check-Pass-42!")
"""
PASSWORD = "Check-Pass-42!"


def sign_out(page):
    page.locator(".account summary").click()
    page.get_by_role("button", name="Sign out").click()
    page.wait_for_url("**/accounts/login/")


def scenario(server, width, height, label, shots):
    browser = Browser(server, width, height)
    page = browser.page
    sign_out(page)                                          # the harness signs in as the suite account
    page.goto(server.base + "/")
    assert "/accounts/login/" in page.url, "anonymous visitor was not sent to sign in"
    page.screenshot(path=str(shots / f"{label}-login.png"), full_page=True)
    page.get_by_label("Username").fill("usera")
    page.get_by_label("Password").fill("wrong")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("alert").wait_for()                    # a message for a wrong password

    signin.sign_in(page, server.base, "usera", PASSWORD)
    browser.goto("/simulator/")
    name = f"A private network {label}"
    page.get_by_label("Name", exact=False).first.fill(name)
    page.get_by_role("button", name="Create").first.click()
    page.wait_for_selector("#canvas")
    network = page.url.replace(server.base, "")
    page.locator(".palette[data-type=switch]").first.dispatch_event("click")
    page.locator("#canvas").click(position={"x": 120, "y": 120})
    browser.settle()
    page.locator('[data-cmd="save"]').first.click()
    browser.settle()
    browser.goto("/academy/net01/")                          # a learning activity
    browser.goto("/academy/syllabus/")
    assert page.get_by_text("Continue where you left off").is_visible()
    assert "In progress" in page.content()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "syllabus scrolls sideways"
    page.screenshot(path=str(shots / f"{label}-syllabus.png"))
    page.keyboard.press("Tab")
    sign_out(page)

    signin.sign_in(page, server.base, "userb", PASSWORD)
    browser.goto("/simulator/")
    assert name not in page.content(), "B sees A's network"
    browser.goto("/academy/syllabus/")
    assert not page.get_by_text("Continue where you left off").is_visible(), "B sees A's progress"
    before = len(browser.problems)
    assert page.goto(server.base + network).status == 404, "B opened A's page"
    browser.goto("/simulator/")
    status = page.evaluate("""async (url) => (await fetch(url, {method: 'POST', headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value}, body: '{}'})).status""",
        network + "analyse/")
    assert status == 404, f"B reached A's API: {status}"
    del browser.problems[before:]                            # the two refusals were the point
    sign_out(page)

    signin.sign_in(page, server.base, "usera", PASSWORD)
    browser.goto("/simulator/")
    assert name in page.content(), "A's network is gone"
    browser.goto(network)
    assert page.locator(".node").count() == 1, "A's saved switch is gone"
    browser.goto("/academy/syllabus/")
    assert page.get_by_text("Continue where you left off").is_visible()
    problems = [p for p in browser.problems if "HTTP 404" not in p]
    browser.close()
    assert not problems, problems
    print(f"PASS {label} {width}x{height}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out")
    args = parser.parse_args()
    server = Server(args.out)
    subprocess.run([sys.executable, "manage.py", "shell", "-c", ADD_USERS], cwd=APP, env=server.env, check=True,
                   stdout=subprocess.DEVNULL)
    shots = server.out / "shots"
    shots.mkdir(exist_ok=True)
    scenario(server, 1440, 900, "desktop", shots)
    scenario(server, 390, 844, "phone", shots)
    assert not server.errors(), server.errors()


if __name__ == "__main__":
    main()
