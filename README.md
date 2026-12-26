# MYSURU TRANSIT — Smart Local Bus Assistant & Information System

Full-stack local public transportation system strictly covering **Mysuru City, Karnataka, India** and the five supported Mysuru bus routes: **119, 116, 62, 303, and 201 (Chamundi Betta / Chamundi Hill)**.

---

## 1. Supported Routes (Mysuru City Only)

| Route | Corridor | Stops (each dir.) | Verification Status |
|---|---|---:|---|
| **201** | CBS ↔ Chamundi Betta (Chamundi Hill) *(distinct from AC Volvo V-201L)* | 7 | `verified` (cached road geometry; platform 23 marked provisional) |
| **303** | CBS ↔ KRS Dam (Brindavan Gardens) | 9 | `verified` (preserved v1 schedules) |
| **119** | CBS ↔ L&T Campus (Hebbal) via Gokulam / Vijayanagara | 17 | `partially_verified` (17.39 km road; pending minor stops & timings) |
| **116** | CBS ↔ L&T Campus (Hebbal) via ESI / Metagalli | 18 | `partially_verified` (18.70 km road; pending minor stops & timings) |
| **62** | CBS ↔ Ramakrishna Nagar (H Block) | 10 | `partially_verified` (11.09 km road; pending minor stops & timings) |

---

## 2. Key Features

- **Dual-Mode Live Bus Tracking (`A. REAL GPS TRACKING` & `B. SIMULATED GPS TRACKING`)**:
  - Real GPS strictly stores `tracking_mode='REAL'` with `accuracy_m`, speed, heading, and timestamps in `gps_locations` / `tracking_status`. Shows honest status: `LIVE`, `STALE`, `OFFLINE`, or `UNCONFIGURED`.
  - Simulated GPS moves smoothly along stored road coordinates (`route_coordinates`) with **Start / Pause / Resume / Stop**, `0.5x–10x` speed, Google Maps navigation link, and persists separately in `simulated_gps_locations` (`tracking_mode='SIMULATED'`).
- **Bus Driver GPS Tracker (`/driver-gps`)**:
  - Authenticated smartphone tracker using `navigator.geolocation.watchPosition()`, **Screen Wake Lock API** (re-acquired on tab return), **offline retry queue** (`localStorage`, up to 50 fixes), HTTPS detection, and per-bus `device_token` login.
  - Background-tracking limitation note and native Android/hardware blueprint in [`docs/ANDROID_AND_HARDWARE_GPS.md`](docs/ANDROID_AND_HARDWARE_GPS.md).
- **Dual Map Engine (`static/js/maps.js`)**:
  - Uses **Google Maps JavaScript API** + server-side **Routes API v2** when `GOOGLE_MAPS_BROWSER_KEY` / `GOOGLE_MAPS_SERVER_KEY` are configured.
  - Automatically falls back to **Leaflet + OpenStreetMap** with a visible configuration notice when keys are unset or fail auth.
- **Database-Backed Bus Assistant (English & Kannada)**:
  - Rule-based NLP (`services/assistant.py`) returning structured live tracking cards, verified route maps, provisional platform notes, and `V-201L` distinction.
- **Admin Dashboard (`RBAC`: `superadmin`, `admin`, `operator`)**:
  - Route/stop/sequence/schedule CRUD, Fleet & per-bus Device Token management, **CSV/JSON/GPX Historical GPS Upload**, and **Historical Playback** (kept strictly separate from live GPS).

---

## 3. Configuration & Database Setup

Copy [`.env.example`](.env.example) to `.env` (never commit `.env`) or set the same variables in PythonAnywhere WSGI. `config.py` loads `.env` automatically using Python stdlib.

### Option A: Local Zero-Config SQLite (Default)
```powershell
py -3 -m pip install -r requirements.txt
py -3 app.py
```
Opens on `http://127.0.0.1:5000/`. Auto-migrates `mysuru_transit.db` on startup.

### Option B: Fresh MySQL 8 Database (PythonAnywhere or Local)
Import [`pythonanywhere_setup.sql`](pythonanywhere_setup.sql) (includes all 13 tables, `DROP TABLE IF EXISTS` cleanup, and verified seed data).

### Option C: Upgrade an Existing MySQL 8 Database (Idempotent, MySQL 8.0-safe)
All migration scripts use `INFORMATION_SCHEMA` guards (no MariaDB-only `ADD COLUMN IF NOT EXISTS`):
1. [`migrate_legacy_mysql.sql`](migrate_legacy_mysql.sql) *(only if upgrading from v1)*
2. [`migrate_gps_system_mysql.sql`](migrate_gps_system_mysql.sql)
3. [`migrate_verification_mysql.sql`](migrate_verification_mysql.sql)
4. [`migrate_simulation_and_accuracy_mysql.sql`](migrate_simulation_and_accuracy_mysql.sql)

---

## 4. Verification, Testing & Hardware GPS Client

```powershell
# 1. Run full automated unit test suite (SQLite temp DB)
py -3 tests/test_app.py

# 2. Check SQL MySQL 8 compatibility, env vars, DB schema (and optional Google Routes probe)
py -3 scripts/verify_deployment.py
py -3 scripts/verify_deployment.py --probe-google

# 3. Test POST /api/gps/update like an external hardware GPS / Android service
py -3 scripts/test_gps_device.py --url http://127.0.0.1:5000 `
  --bus-number KA-09-UNIT-201 --device-token <TOKEN> --replay-route 201 --steps 5 --interval 3
```

For Android Foreground Service (Kotlin), Traccar/Teltonika/ESP32 hardware trackers, and the PythonAnywhere HTTPS + MySQL 8 + Google Maps go-live checklist, see [`docs/ANDROID_AND_HARDWARE_GPS.md`](docs/ANDROID_AND_HARDWARE_GPS.md).
