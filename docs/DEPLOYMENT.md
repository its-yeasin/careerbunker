# Deployment

CareerBunker ships as one image/codebase with three roles: **api**, **worker**, **scheduler**.

## Option A — Docker Compose (recommended)

```bash
git clone https://github.com/its-yeasin/careerbunker.git && cd careerbunker
cp .env.example .env
docker run --rm -v "$PWD/backend:/b" -w /b python:3.12-slim sh -c "pip -q install cryptography && python -m app.cli generate-keys"
# paste SECRET_KEY / ENCRYPTION_KEY into .env, then set:
#   DOMAIN=careerbunker.example.com  ACME_EMAIL=you@example.com  POSTGRES_PASSWORD=<strong>
#   PUBLIC_APP_URL=https://careerbunker.example.com  COOKIE_SECURE=true  SMTP_*  (optional) AI keys
docker compose up -d --build
docker compose logs -f api worker scheduler
```

Point the domain's DNS A/AAAA record at the server first; Caddy obtains TLS certificates automatically.
The first account registered becomes admin (or set `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD`).

Scale workers: `WORKER_REPLICAS=3 docker compose up -d`. Running more than one scheduler is safe
(leader election), but one is enough.

## Option B — VM with systemd + nginx

```bash
sudo useradd --system --home /opt/careerbunker careerbunker
sudo git clone https://github.com/its-yeasin/careerbunker.git /opt/careerbunker
cd /opt/careerbunker
sudo python3 -m venv venv && sudo venv/bin/pip install -r backend/requirements.txt
sudo cp .env.example .env && sudo editor .env        # DATABASE_URL, keys, SMTP…
sudo chown -R careerbunker:careerbunker /opt/careerbunker
sudo cp deploy/systemd/*.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now careerbunker-api careerbunker-worker
sudo cp deploy/nginx.conf /etc/nginx/sites-available/careerbunker && sudo ln -s ../sites-available/careerbunker /etc/nginx/sites-enabled/
sudo certbot --nginx -d careerbunker.example.com && sudo systemctl reload nginx
```

## Option C — Single process (small installs)

```bash
pip install -r backend/requirements.txt
EMBEDDED_WORKER=true ./scripts/run.sh      # SQLite, API + worker + scheduler in one process
```

Or with PM2: `pm2 start deploy/ecosystem.config.cjs && pm2 save && pm2 startup`.

## Configuration reference

All settings are environment variables — see [`.env.example`](../.env.example). Key ones:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | `postgresql://…` (production) or `sqlite:////data/careerbunker.db` |
| `SECRET_KEY`, `ENCRYPTION_KEY` | JWT signing and credential encryption (`python -m app.cli generate-keys`) |
| `PUBLIC_APP_URL` | Used in emails and links |
| `SMTP_*`, `MAIL_FROM` | Verification, password reset, notifications, digests |
| `AI_PROVIDER` + keys | Optional LLM for matching refinement, cover letters, answer drafts |
| `STORAGE_BACKEND=s3`, `S3_*` | Store uploads/exports in S3/R2/MinIO |
| `EMBEDDED_WORKER` | Run the worker inside the API process |
| `ALLOW_REGISTRATION` | Close public sign-up (also toggleable in Admin → Settings) |

## Operations

* Health: `GET /api/health` (DB check) — used by Docker and Caddy.
* Migrations: `python -m app.cli migrate` (Compose runs a one-shot `migrate` service before the app starts).
* Admin CLI: `python -m app.cli create-admin --email you@example.com --password '…'`.
* Backups: `./scripts/backup.sh /backups` (pg_dump or SQLite online backup + uploaded files). Schedule via cron.
* Logs: structured to stdout; set `SENTRY_DSN` for error reporting.
* Upgrades: `git pull && docker compose up -d --build` (migrations run automatically).
