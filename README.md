# Nepal ePassport Appointment Watcher (Render Deployment)

This repository contains a Dockerized Python watcher that monitors the Nepal ePassport appointment portal for available dates and notifies you on Telegram. It supports multi-location checks, multi-month scanning, and auto-restart on failures.

## Files
- `watch_nepal_epassport.py` — the watcher (cloud-ready, reads config from environment variables)
- `requirements.txt` — Python dependencies
- `Dockerfile` — container image using Playwright’s official base (Chromium + deps preinstalled)

## Deploy to Render (Background Worker)

1. Create a new GitHub repo and upload these three files.
2. In **Render**, click **New** → **Background Worker**, connect your repo.
3. Render will detect the **Dockerfile** automatically.
4. Set **Environment Variables** (important):
   - `TELEGRAM_BOT_TOKEN` — your bot token from @BotFather
   - `TELEGRAM_CHAT_ID` — your numeric chat id (send /start to your bot first; use getUpdates to see id)
   - `LOCATIONS` — e.g. `NE, Canberra|NE, Ottawa`
   - Optional:
     - `CHECK_SECONDS=60` (be gentle)
     - `APPOINTMENT_COUNTRY=Other`
     - `MAX_MONTHS_AHEAD=6`
     - `RESTART_DELAY_SECONDS=10`
     - `HEADLESS=true`
     - `SLOW_MO_MS=0`
5. Deploy. Check **Logs**; you should get a Telegram "startup" message and see it cycle through locations.

To stop billing after your check period, delete the worker in Render.

## Local test (optional)
```bash
python -m venv .venv
. .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install
export TELEGRAM_BOT_TOKEN=xxx
export TELEGRAM_CHAT_ID=123456789
export LOCATIONS="NE, Canberra|NE, Ottawa"
python -u watch_nepal_epassport.py
```
