"""Upgrade a copy of a database and show that nothing in it was lost or changed.

    python e2e/upgrade_check.py path/to/db.sqlite3

The original file is only read. The copy is migrated, every row that existed before is compared column
by column, and the main pages and every saved network are then opened.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
BOOKKEEPING = {"django_migrations", "django_content_type", "auth_permission", "django_session", "sqlite_sequence"}


def snapshot(path, columns=None):
    db = sqlite3.connect(path)
    if columns is None:
        names = [r[0] for r in db.execute("select name from sqlite_master where type='table'")]
        columns = {t: [c[1] for c in db.execute(f'pragma table_info("{t}")')]
                   for t in names if t not in BOOKKEEPING}
    rows = {}
    for table, names in columns.items():
        chosen = ", ".join(f'"{c}"' for c in names)
        rows[table] = sorted(map(repr, db.execute(f'select {chosen} from "{table}"')))
    db.close()
    return columns, rows


PAGES = """
import django; django.setup()
from django.conf import settings; settings.ALLOWED_HOSTS = ["testserver"]
from django.test import Client
from simulator.models import NetworkTopology
client = Client()
from django.contrib.auth import get_user_model
from learning.models import LearnerProfile
user, _ = get_user_model().objects.get_or_create(username="upgrade-check")    # in the copy only
profile = LearnerProfile.local()
profile.user = profile.user or user
profile.save()
client.force_login(profile.user)
paths = ["/", "/academy/", "/map/", "/progress/", "/performance/", "/notes/", "/review/", "/simulator/",
         "/simulator/labs/", "/simulator/troubleshoot/"]
paths += [f"/simulator/{t.pk}/" for t in NetworkTopology.objects.all()]
bad = [(p, code) for p in paths for code in [client.get(p, follow=True).status_code] if code != 200]
print(f"{len(paths)} pages opened, {NetworkTopology.objects.count()} of them saved networks; failures: {bad}")
raise SystemExit(bool(bad))
"""


def main():
    source = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy.sqlite3"
        shutil.copy(source, copy)
        columns, before = snapshot(copy)
        env = dict(os.environ, SUBNET_LAB_DB=str(copy), DJANGO_SETTINGS_MODULE="config.settings")
        subprocess.run([sys.executable, "manage.py", "migrate", "-v0"], cwd=APP, env=env, check=True)
        _, after = snapshot(copy, columns)
        changed = [t for t in columns if before[t] != after[t]]
        print(f"{len(columns)} tables, {sum(map(len, before.values()))} rows compared; changed: {changed or 'none'}")
        pages = subprocess.run([sys.executable, "-c", PAGES], cwd=APP, env=env).returncode
        integrity = sqlite3.connect(copy).execute("pragma integrity_check").fetchone()[0]
        print("integrity check:", integrity)
    sys.exit(1 if changed or pages or integrity != "ok" else 0)


if __name__ == "__main__":
    main()
