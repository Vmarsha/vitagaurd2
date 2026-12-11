# VitaGuard

IoT patient monitoring (ESP32 + sensors) with a FastAPI backend, a Random
Forest risk model, NEWS2 early-warning scores, email alerts and a React
dashboard. Research prototype — not a certified medical device.

## Start (one command)

```bash
cd ~/Desktop/vitagaurd-main
bash start.sh
```

The first run creates the Python environment and installs everything (a few
minutes). It starts the backend and the dashboard, opens the browser, and
prints the URL the ESP32 must post to. Press **Ctrl+C** to stop both.
It uses the project's own Python environment, so conda `(base)` doesn't matter.

### Or with Docker

```bash
docker compose up --build
```

Dashboard at http://localhost:3000, backend at http://localhost:8000.
Data is kept in `./data` — to keep your existing records, copy
`backend/vitaguard.db` into `data/` before the first start.

### Or manually

```bash
cd backend && source venv/bin/activate && pip install -r requirements.txt && python main.py
cd frontend && npm install && npm run dev          # in a second terminal
```

## Logins and roles

The first time the dashboard opens it asks you to create the **admin** account.
The admin then adds staff under **Users & Audit Log** in the sidebar.

| Role | Can |
|---|---|
| Nurse | view everything, admit patients, enter vitals, acknowledge alerts |
| Doctor | nurse permissions + hospital transfer requests, resend alerts |
| Admin | everything + manage users, delete patients, view the audit log |

The logged-in user is recorded on every vitals entry and acknowledgement, and
the audit log shows who did what and when. Passwords are stored hashed; five
wrong passwords lock that username for 5 minutes. The ESP32 doesn't log in —
it uses `DEVICE_API_KEY`. Set `AUTH_ENABLED=false` in `backend/.env` to turn
logins off during development.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

30 tests cover logins and roles, ESP32 ingest (missing sensors, °C/°F, device
key, pairing, ECG), alert cooldown and falls, vitals entry, acknowledgement,
NEWS2 and IST times. GitHub Actions (`.github/workflows/ci.yml`) runs them and
builds the dashboard on every push.

## Version control (first time)

```bash
cd ~/Desktop/vitagaurd-main
bash cleanup_legacy.sh        # moves old unused files into _legacy/
mkdir -p .github/workflows && mv ci-workflow.yml .github/workflows/ci.yml
git init
git add .
git commit -m "VitaGuard v2"
```

`.gitignore` keeps out secrets (`.env`, `.secret_key`), the database, `venv`
and `node_modules`. Then create an empty repository on GitHub and follow its
"push an existing repository" instructions.

## Important routes

- REST frontend compatibility API: `/api/v1/...`
- Existing hardware ingest: `POST /api/hardware/ingest`
- WebSocket telemetry: `/api/v1/ws/patients/{patient_id}`

The ESP32 posts readings to the existing hardware endpoint. Each patient-specific reading is then broadcast to connected Live Monitoring WebSocket clients.

## Configuration (backend/.env)

Copy `backend/.env.example` to `backend/.env`. Besides the Gmail SMTP settings:

| Variable | Purpose |
|---|---|
| `ALERT_COOLDOWN_SECONDS` | Minimum gap between repeat alert emails for one patient (default 300). A worse risk level or a fall always alerts immediately. |
| `DEVICE_API_KEY` | Shared secret; the ESP32 must send it in `X-Device-Key`. Set the same value in the firmware. |
| `AUTH_ENABLED` | Dashboard logins on/off (default on). |
| `TOKEN_HOURS` | How long a login lasts (default 12). |
| `TIMEZONE` | Time zone for displayed times (default Asia/Kolkata = IST). |
| `ALLOWED_ORIGINS` | Lock CORS to specific dashboard URLs. Default: localhost and LAN addresses only. |
| `DEFAULT_PATIENT_ID` | Patient used when the ESP32 doesn't send one. |

## Firmware

Open `firmware/vitaguard_esp32/vitaguard_esp32.ino` in the Arduino IDE (the old
`firmware/vitaguard_esp32.ino` is v1 and can be deleted). Set the WiFi password
and, if used, `DEVICE_API_KEY` at the top. Pin map for the LEDs, buzzer and
button is in the file header.

## What the dashboard shows (and doesn't)

Everything on screen comes from the backend database or the ESP32. Nothing is
invented: a vital that wasn't measured shows "--" / "not measured".

- **ECG** is the real AD8232 signal (250 Hz, firmware v2.1+), shown as a raw
  single-lead strip. Rhythm is not interpreted.
- **Feature importance** on the AI page is the model's global importance, not a
  per-patient explanation (it is not SHAP).
- **Partner hospitals** come from `backend/data/nearby_hospitals.json`, a static
  directory. ICU bed counts and coordinators there are illustrative.
- **Demo data** (header toggle) shows simulated patients with a yellow banner.
- The printed report contains recorded values only and blank sign-off lines.

## How missing sensors are handled

The ESP32 sends `null` for a sensor that isn't reading (no finger on the
MAX30102, leads off, sensor unplugged). The backend stores NULL — never a fake
value — and records in `imputed_features` which model inputs were filled with
defaults. BP and respiratory rate are not measured by the hardware: the most
recent manual entry (< 6 h old) is reused, otherwise defaults are used and the
reading is flagged. NEWS2 is only scored on measured values and marked
"partial" otherwise.

## NEWS2 benchmark (for the paper)

```bash
cd backend
python evaluate_news2_vs_ml.py
```

Compares the Random Forest with NEWS2 on the same held-out test split
(results in `backend/results/news2_benchmark/`). Read the limitation note at
the top of the script before quoting the numbers.

## Development note

The frontend mock data remains as a fallback. With both environment variables configured, REST pages use the real FastAPI backend and Live Monitoring can receive WebSocket telemetry.

This is an educational/research prototype, not a certified medical device.
