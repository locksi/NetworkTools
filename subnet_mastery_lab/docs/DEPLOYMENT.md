# Docker deployment at networking.locksidon.online

The lab runs in one container that listens on `127.0.0.1:8010` only. Your existing HTTPS proxy forwards
the hostname to it. Nothing here touches Bitwarden or Postfix, and nothing needs port 25, 80 or 443.

## 0. Look before changing anything (read-only)

```bash
sudo ss -tlnp
```

```bash
sudo docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}\t{{.Networks}}'
```

```bash
sudo systemctl list-units --type=service --state=running | grep -Ei 'nginx|caddy|apache|traefik|haproxy|postfix|docker'
```

```bash
free -h && df -h / && docker compose version
```

Check: what owns ports 80 and 443; that 8010 is free (otherwise set `LAB_PORT`); that there is memory
for about 250 MB more. Take your usual Bitwarden backup first.

## 1. DNS

At the provider that hosts `locksidon.online`, add an **A** record: name `networking`, value the
Droplet's public IPv4 address. Add AAAA only if the proxy also serves IPv6. Leave MX and other records
alone. Check with:

```bash
dig +short networking.locksidon.online
```

## 2. Code and secret

```bash
git clone -b claude/keen-hypatia-1ojsxn https://github.com/locksi/NetworkTools.git && cd NetworkTools/subnet_mastery_lab
```

```bash
sudo install -d -m 700 /etc/networklab && sudo install -m 600 deploy/lab.env.example /etc/networklab/lab.env
```

```bash
sudo sed -i "s/^DJANGO_SECRET_KEY=.*/DJANGO_SECRET_KEY=$(openssl rand -hex 48)/" /etc/networklab/lab.env
```

## 3. Start and create the administrator

Migrations run each time the container starts.

```bash
sudo docker compose up -d --build
```

```bash
sudo docker compose exec lab python manage.py createsuperuser
```

```bash
curl -I -H 'Host: networking.locksidon.online' -H 'X-Forwarded-Proto: https' http://127.0.0.1:8010/accounts/login/
```

The last command should answer `200`. User administration is in [ACCOUNTS.md](ACCOUNTS.md).

## 4. HTTPS routing — depends on your server

Do not change the proxy until you know which one holds 80/443. Send the output of step 0 (it contains
no secrets; remove anything you consider private) and say how Bitwarden was installed (official
`bitwarden.sh` installer, or Vaultwarden) and who hosts DNS. The route differs:

| What holds 80/443 | Where the route goes |
|---|---|
| nginx, Apache or Caddy on the host | A new site for this hostname proxying to `127.0.0.1:8010` |
| A proxy container (Nginx Proxy Manager, Traefik, Caddy) | Add the lab to that proxy's Docker network; `127.0.0.1` on the host is not reachable from it |
| Bitwarden's own `bitwarden-nginx` | Decide first: its files are managed by the installer, so a hand edit may not survive updates |

Whatever the proxy, it must: serve a certificate for the hostname; pass `Host`; **set**
`X-Forwarded-Proto: https` itself (overwriting any value from the visitor); redirect HTTP to HTTPS;
and ideally rate-limit `POST /accounts/login/`.

The app already sends secure cookies and a one-hour HSTS header (`DJANGO_HSTS_SECONDS` to raise it).
Signing in over plain HTTP does not work by design.
`manage.py check --deploy` warns about HSTS subdomains, HSTS preload and HTTP redirect: the first two
would affect the rest of `locksidon.online`, and the redirect is the proxy's job.

## Moving your existing progress to the server

Stop the local server and copy its `db.sqlite3` to the server as `~/import.sqlite3`. This **replaces**
the server's database, so do it before creating accounts there, or back up first.

```bash
sudo docker compose stop && sudo docker compose run --rm --user root -v "$HOME/import.sqlite3:/in.sqlite3:ro" lab sh -c 'cp /in.sqlite3 /data/db.sqlite3 && chown app /data/db.sqlite3' && sudo docker compose up -d
```

```bash
sudo docker compose exec lab python manage.py createsuperuser
```

```bash
sudo docker compose exec lab python manage.py assign_learner YOUR_USERNAME
```

## Backup and restore

A consistent copy while the lab is running:

```bash
sudo docker compose exec lab python -c "import sqlite3; s=sqlite3.connect('/data/db.sqlite3'); d=sqlite3.connect('/data/backup.sqlite3'); s.backup(d); d.close()" && sudo docker compose cp lab:/data/backup.sqlite3 "./backup-$(date +%F).sqlite3"
```

Keep copies off the Droplet; they contain password hashes and everyone's work. To restore one:

```bash
sudo docker compose stop && sudo docker compose run --rm --user root -v "$PWD/backup-DATE.sqlite3:/in.sqlite3:ro" lab sh -c 'cp /in.sqlite3 /data/db.sqlite3 && chown app /data/db.sqlite3' && sudo docker compose up -d
```

Also keep a copy of `/etc/networklab/lab.env`.

## Upgrade

Back up, then:

```bash
git pull && sudo docker compose up -d --build
```

To go back, check out the previous commit, restore the backup taken before the upgrade, and build again.

## Logs, restart, troubleshooting

```bash
sudo docker compose logs -f --tail 100
```

```bash
sudo docker compose restart
```

| Symptom | Likely cause |
|---|---|
| `Bad Request (400)` | Hostname missing from `DJANGO_ALLOWED_HOSTS` |
| `CSRF verification failed` on sign-in | Wrong `DJANGO_CSRF_TRUSTED_ORIGINS`, or the proxy is not sending `X-Forwarded-Proto` |
| Sign-in returns to the sign-in page | Site opened over HTTP while `DJANGO_HTTPS=1` |
| `502` from the proxy | Container not running, or the proxy cannot reach `127.0.0.1:8010` |
| Container keeps restarting | `logs` shows why; usually an empty secret key |

Never use `docker compose down -v` or `docker system prune --volumes`: they delete the database.
