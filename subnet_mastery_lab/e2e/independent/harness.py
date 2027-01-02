"""Shared plumbing for the independent suite. Nothing here imports the application.

The suite starts its own server on a free port with a new database, and drives the pages only
through what a learner can see and use: links, buttons, form fields and page text.
"""
import atexit
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP / "e2e"))
import signin  # noqa: E402


class Server:
    def __init__(self, out, seed=None):
        self.out = Path(out or tempfile.mkdtemp(prefix="independent-")).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        database = self.out / "suite.sqlite3"
        database.unlink(missing_ok=True)
        if seed:
            shutil.copy(seed, database)
        self.env = dict(os.environ, SUBNET_LAB_DB=str(database), DJANGO_DEBUG="1",
                        DJANGO_ALLOWED_HOSTS="127.0.0.1")
        self.env.pop("DJANGO_SETTINGS_MODULE", None)
        subprocess.run([sys.executable, "manage.py", "migrate", "-v0"], cwd=APP, env=self.env, check=True)
        signin.create(APP, self.env)
        self.log = self.out / "server.log"
        self.process = None
        self.start()
        atexit.register(self.stop)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))

    def start(self):
        with open(self.log, "a") as log:
            self.process = subprocess.Popen(
                [sys.executable, "manage.py", "runserver", f"127.0.0.1:{self.port}", "--noreload"],
                cwd=APP, env=self.env, stdout=log, stderr=log)
        for _ in range(120):
            if self.process.poll() is not None:
                break
            try:
                urllib.request.urlopen(self.base + "/", timeout=2)
                return
            except OSError:
                time.sleep(0.25)
        raise RuntimeError(f"server did not start; see {self.log}")

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(10)

    def restart(self):
        self.stop()
        self.start()

    def errors(self):
        return [line for line in self.log.read_text(errors="replace").splitlines()
                if "Traceback" in line or '" 500 ' in line]


class Browser:
    """One page, with every script, console and request problem recorded."""

    def __init__(self, server, width=1440, height=900, scale=1):
        self.server, self.problems, self.pending = server, [], set()
        self._play = sync_playwright().start()
        self.browser = self._play.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        context = self.browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                                           device_scale_factor=scale)
        self.page = context.new_page()
        self.page.set_default_timeout(15000)
        page = self.page
        page.on("pageerror", lambda e: self.problems.append(f"script error: {e}"))
        page.on("console", lambda m: m.type == "error" and self.problems.append(f"console: {m.text} at {page.url}"))
        page.on("response", lambda r: r.status >= 400 and self.problems.append(f"HTTP {r.status} {r.url}"))
        page.on("dialog", lambda d: d.accept())
        signin.sign_in(page, server.base)
        page.on("request", lambda r: self.pending.add(r))
        page.on("requestfinished", lambda r: self.pending.discard(r))
        page.on("requestfailed", lambda r: self.pending.discard(r))

    def goto(self, path):
        self.pending.clear()
        self.page.goto(self.server.base + path)
        self.settle()

    def settle(self):
        """Wait until the page has loaded and has no request outstanding."""
        self.page.wait_for_load_state("load")
        quiet = 0
        for _ in range(600):
            self.page.wait_for_timeout(40)
            quiet = 0 if self.pending else quiet + 1
            if quiet >= 3:
                return
        raise TimeoutError(f"requests never finished on {self.page.url}")

    def close(self):
        self.browser.close()
        self._play.stop()
