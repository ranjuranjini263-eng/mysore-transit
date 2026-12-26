# MYSURU TRANSIT — Smart Local Bus Assistant & Information System

Full-stack local public transportation system strictly covering **Mysuru City, Karnataka, India** and the five supported Mysuru bus routes: **119, 116, 62, 303, and 201 (Chamundi Betta / Chamundi Hill)**.

> **Important Design Decision:** Live GPS tracking and simulated bus locations have been **removed**. All arrival times, waiting times, and journey durations are calculated transparently from **actual stored database timetables** (`bus_schedules`). Stop coordinates (`bus_stops.latitude`, `bus_stops.longitude`) and road polylines (`route_coordinates`) are retained solely for displaying interactive route maps and nearby bus stops.

---

## 1. Key Features

- **Bus Stop Timetables (`Timetable & ETA`):**
  - Displays scheduled arrival and departure times for every stop on each route, grouped by trip and bus number.
  - Supports multiple buses and multiple trips per route, operating days (`Daily`, `Mon-Fri`, `Mon-Sat`, `Sat-Sun`, or custom days), and service availability toggles.
- **Scheduled Journey Time / ETA Calculator:**
  - Select route, boarding stop, destination stop, and optional reference time (`HH:MM` IST).
  - Calculates **scheduled arrival/departure at boarding stop**, **waiting time**, **scheduled arrival at destination stop**, and **journey duration** strictly from database schedules.
  - Clearly labels all times as **Scheduled Timetable — NOT Live GPS**. Never fabricates timings when a route has no published schedule.
- **Intelligent Bus Assistant (English & Kannada):**
  - Database-backed rule-based NLP (`services/assistant.py`) answering:
    - *"When will the next bus arrive on route 303?"*
    - *"What time does the bus reach Akashvani?"*
    - *"How long from CBS to KRS Dam?"*
    - *"Which buses operate on route 303?"*
- **Route Explorer, Journey Planner & Nearby Bus Stops:**
  - Interactive Leaflet / OpenStreetMap (or optional Google Maps JS API) route maps, stop sequences, and browser-location nearby stop search.
- **Passenger Login & Registration (`/login`, `/register`):**
  - Uses `users` table with hashed passwords (`pbkdf2:sha256`), strictly isolated from admin roles.
- **Private Bus Admin Dashboard (`/admin` → `/admin/dashboard`):**
  - Hidden from public passenger navigation; RBAC-protected (`superadmin`, `admin`, `operator`).
  - Manage routes, stops, stop sequences, registered buses, user-submitted route updates, and **bus timetables** (multi-bus assignment, operating days, active/suspended status, single-row & bulk **Publish** workflow before schedules appear to passengers).

---

## 2. Database Setup

### Local Zero-Config SQLite (Default)
```powershell
py -3 -m pip install -r requirements.txt
py -3 app.py
```
`mysuru_transit.db` auto-migrates `bus_schedules` (`bus_id`, `operating_days`, `is_active`) and `users` (`password_hash`, `last_login_at`) on startup.

### MySQL 8 (Production)
- **Fresh install:** import [`pythonanywhere_setup.sql`](pythonanywhere_setup.sql).
- **Upgrade existing DB:** run [`migrate_timetable_mysql.sql`](migrate_timetable_mysql.sql), [`migrate_route_submissions_mysql.sql`](migrate_route_submissions_mysql.sql), and [`migrate_user_auth_mysql.sql`](migrate_user_auth_mysql.sql) (all idempotent and strictly MySQL 8.0 compatible).

---

## 3. Running Tests & Verification

```powershell
py -3 tests/test_app.py
py -3 scripts/verify_deployment.py
```

### Deployment (Render)
- `Procfile` runs: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4`
- Configure `SECRET_KEY`, `FLASK_DEBUG=false`, `SESSION_COOKIE_SECURE=true` (and optional `DB_ENGINE=mysql` + `DB_*` or `GOOGLE_MAPS_*` keys) in Render Environment settings.
