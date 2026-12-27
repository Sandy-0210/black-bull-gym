# BLACK BULL — Gym Management

React + Vite + TypeScript frontend, FastAPI backend, PostgreSQL (Supabase) with row level security.

## Run locally

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m app.cli demo        # sample data; password is saved in backend/.demo-credentials
.venv/bin/uvicorn app.main:app --port 8020
```

```bash
cd backend && .venv/bin/python -m app.worker     # sends reminders and queued messages
```

```bash
cd frontend && npm install && npm run dev        # http://localhost:5180
```

On a new database, open the app and it asks you to create your gym and owner account (development only,
from the same computer). `python -m app.cli create-gym --email you@example.com` does the same from a terminal.

## Tests

`cd backend && .venv/bin/python -m pytest`

To also test row level security, apply `supabase/migrations/*.sql` to an empty, disposable PostgreSQL
database, give `blackbull_app` a password, and set `TEST_DATABASE_URL` (as `blackbull_app`) and
`TEST_ADMIN_URL` (as the database owner). The tests erase all data in that database.

## Going live

1. **Supabase:** run `supabase/migrations/001_schema.sql` then `002_rls.sql`. Run
   `alter role blackbull_app with login password '...'` and use that role in `DATABASE_URL`.
   Never run the API as `postgres`: that role bypasses row level security.
2. Create a private Storage bucket `member-photos`. Disable public sign-ups in Supabase Auth.
3. Create your user in Supabase Auth, then
   `python -m app.cli create-gym --email you@example.com --supabase-user-id <uuid>`.
4. Fill `backend/.env` (see `.env.example`) with `APP_ENV=production`, `AUTH_MODE=supabase`.
5. **API and worker:** `docker compose up -d` on an always-on host, behind HTTPS.
6. **Frontend:** deploy `frontend/` to Vercel with `VITE_API_URL`, `VITE_SUPABASE_URL`,
   `VITE_SUPABASE_ANON_KEY`. Add the Vercel address to `CORS_ORIGINS`.

## WhatsApp

**Without any Meta setup:** the **WhatsApp** button on a member or on Renewals opens WhatsApp with the
message filled in; you press send. History shows it as "Opened in WhatsApp".

**Automatic sending (Meta Cloud API):**

1. In Meta Business Manager set up the WhatsApp Cloud API and create a permanent access token.
2. Submit each template shown under **WhatsApp Reminders → Templates** for approval, with the same
   name, language and `{{n}}` order.
3. Enter the IDs, token and app secret under **Connection**, and point Meta's webhook to the URL shown
   (subscribe to `messages`).
4. Set `WHATSAPP_DRY_RUN=false` in `backend/.env`, restart, and send a test message.

Reminders go only to members who opted in; offers need a separate consent. Replying STOP opts out. A send
whose outcome is unknown (for example a timeout) is not retried, to avoid messaging someone twice.

## AI assistant

Add `ANTHROPIC_API_KEY` to `backend/.env` and restart. It is read-only and sends member names, IDs, plans,
dates and balances to Anthropic when needed to answer.

## Status

| Area | State |
|---|---|
| Members, plans, subscriptions, plan change, payments, receipts | Built |
| Attendance, QR check-in, visit insights | Built; camera scanning not yet tried with a real camera |
| Trainers, sessions, workout plans, member portal | Built |
| Reports (CSV, Excel, PDF), dashboard, super admin | Built |
| WhatsApp automatic sending, webhooks, offers | Built; not yet tried against Meta |
| AI assistant | Built; not yet tried against the live Claude API |
| Supabase Auth, Storage | Coded; not yet tried against a Supabase project |
| SaaS billing, online payment gateway, biometric hardware | Later phases in the specification |

Other limits: PDFs render Latin characters only; a QR code is static, so a member could share a screenshot;
login rate limiting is per API process.
