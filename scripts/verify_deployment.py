#!/usr/bin/env python3
"""
MYSURU TRANSIT — Deployment, SQL & External Integration Verification Script

Runs honest, non-destructive checks for:
  1. SQL migration & setup scripts for MySQL 8.0 compatibility (flags MariaDB-only syntax).
  2. Environment configuration (SECRET_KEY, DB_ENGINE, GPS_*, GOOGLE_MAPS_*).
  3. Live MySQL 8 connectivity & schema parity (when DB_ENGINE=mysql).
  4. Optional Google Routes API v2 reachability (when --probe-google is passed and key is set).

Usage:
  py -3 scripts/verify_deployment.py
  py -3 scripts/verify_deployment.py --probe-google
"""

import argparse
import glob
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import Config  # noqa: E402

REQUIRED_TABLES = [
    "users",
    "admin_users",
    "bus_stops",
    "bus_routes",
    "route_stop_sequence",
    "bus_schedules",
    "buses",
    "gps_locations",
    "tracking_status",
    "simulated_gps_locations",
    "route_coordinates",
    "driver_demo_gps",
    "live_gps",
    "route_submissions",
]

REQUIRED_COLUMNS = {
    "users": ["password_hash", "last_login_at"],
    "buses": ["device_token_hash", "gps_device_id"],
    "bus_routes": ["verification_status", "verified_at", "verified_by"],
    "gps_locations": ["accuracy_m", "tracking_mode", "is_historical", "uploaded_by"],
    "tracking_status": ["last_accuracy_m", "tracking_mode"],
}


def report(level, area, detail):
    print(f"[{level:<4}] {area:<28} {detail}")


def check_sql_files():
    issues = 0
    bad_patterns = [
        (re.compile(r"\bADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\b", re.IGNORECASE),
         "MariaDB-only 'ADD COLUMN IF NOT EXISTS' (ERROR 1064 on MySQL 8.0)"),
        (re.compile(r"\bCREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\b", re.IGNORECASE),
         "MariaDB-only 'CREATE INDEX IF NOT EXISTS' (ERROR 1064 on MySQL 8.0)"),
    ]
    sql_files = sorted(glob.glob(os.path.join(ROOT, "*.sql")))
    if not sql_files:
        report("FAIL", "SQL Audit", "No .sql files found in project root.")
        return 1

    for path in sql_files:
        name = os.path.basename(path)
        with open(path, "r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh, start=1):
                stripped = line.strip()
                if stripped.startswith("--"):
                    continue
                for rx, msg in bad_patterns:
                    if rx.search(line):
                        report("FAIL", f"SQL:{name}:{idx}", msg)
                        issues += 1

    # Confirm pythonanywhere_setup.sql drops all tables it creates
    setup_path = os.path.join(ROOT, "pythonanywhere_setup.sql")
    if os.path.isfile(setup_path):
        txt = open(setup_path, "r", encoding="utf-8").read()
        created = set(re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", txt, re.IGNORECASE))
        dropped = set(re.findall(r"DROP\s+TABLE\s+IF\s+EXISTS\s+(\w+)", txt, re.IGNORECASE))
        missing_drops = sorted(created - dropped)
        if missing_drops:
            report("WARN", "SQL:pythonanywhere_setup.sql", f"Created without DROP IF EXISTS: {', '.join(missing_drops)}")
        else:
            report("PASS", "SQL:pythonanywhere_setup.sql", f"All {len(created)} CREATE TABLE statements have DROP IF EXISTS.")

    if issues == 0:
        report("PASS", "SQL MySQL 8.0 Syntax", f"Checked {len(sql_files)} SQL files — no MariaDB-only clauses found.")
    return issues


def check_env_config():
    # Secret key
    if Config.SECRET_KEY == "mysuru-transit-dev-secret-key-2026":
        report("WARN", "SECRET_KEY", "Using default dev SECRET_KEY. Set a strong secret in production .env / WSGI.")
    else:
        report("PASS", "SECRET_KEY", "Custom SECRET_KEY configured.")

    # Cookie hardening
    if Config.SESSION_COOKIE_SECURE:
        report("PASS", "SESSION_COOKIE_SECURE", "Enabled (HTTPS-only session cookies).")
    else:
        report("WARN", "SESSION_COOKIE_SECURE", "False (OK for localhost; set true on PythonAnywhere HTTPS).")

    # GPS
    has_key = bool((Config.GPS_INGEST_API_KEY or "").strip())
    if has_key and Config.GPS_PROVIDER_ENABLED:
        report("PASS", "GPS Configuration", f"Enabled ({Config.GPS_PROVIDER_NAME}); GPS_INGEST_API_KEY is set.")
    elif has_key:
        report("WARN", "GPS Configuration", "GPS_INGEST_API_KEY is set, but GPS_PROVIDER_ENABLED=false.")
    else:
        report("SKIP", "GPS Configuration", "GPS_INGEST_API_KEY not set — real GPS honestly reports UNCONFIGURED.")

    # Google Maps
    if Config.GOOGLE_MAPS_BROWSER_KEY:
        report("PASS", "GOOGLE_MAPS_BROWSER_KEY", "Set (ensure HTTP referrer restriction + Maps JS API enabled).")
    else:
        report("SKIP", "GOOGLE_MAPS_BROWSER_KEY", "Not set — Leaflet/OpenStreetMap fallback is active.")

    if Config.GOOGLE_MAPS_SERVER_KEY:
        report("PASS", "GOOGLE_MAPS_SERVER_KEY", "Set (ensure server IP restriction + Routes API enabled).")
    else:
        report("SKIP", "GOOGLE_MAPS_SERVER_KEY", "Not set — backend uses DB cached route_coordinates / OSRM fallback.")


def check_database():
    if Config.DB_ENGINE == "sqlite":
        import sqlite3
        if not os.path.isfile(Config.SQLITE_PATH):
            report("FAIL", "SQLite DB", f"Missing file: {Config.SQLITE_PATH}")
            return 1
        conn = sqlite3.connect(Config.SQLITE_PATH)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        missing = [t for t in REQUIRED_TABLES if t not in tables]
        if missing:
            report("FAIL", "SQLite Schema", f"Missing tables: {', '.join(missing)}")
            conn.close()
            return 1
        rc = conn.execute("SELECT COUNT(*) FROM route_coordinates").fetchone()[0]
        br = conn.execute("SELECT COUNT(*) FROM bus_routes").fetchone()[0]
        bs = conn.execute("SELECT COUNT(*) FROM bus_stops").fetchone()[0]
        conn.close()
        report("PASS", "SQLite DB", f"All {len(REQUIRED_TABLES)} tables present (routes={br}, stops={bs}, route_coordinates={rc}).")
        report("SKIP", "MySQL 8 Live Test", "DB_ENGINE=sqlite. Set DB_ENGINE=mysql and DB_* vars to verify live MySQL 8.")
        return 0

    # MySQL 8 live verification
    try:
        import mysql.connector
        conn = mysql.connector.connect(**Config.DB_CONFIG, connection_timeout=8)
        cur = conn.cursor()
        cur.execute("SELECT VERSION()")
        ver = cur.fetchone()[0]
        report("PASS", "MySQL Connection", f"Connected to {Config.DB_CONFIG['host']} (version {ver}).")

        cur.execute(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE()"
        )
        existing_tables = {r[0] for r in cur.fetchall()}
        missing_tables = [t for t in REQUIRED_TABLES if t not in existing_tables]
        if missing_tables:
            report("FAIL", "MySQL Tables", f"Missing: {', '.join(missing_tables)} — run pythonanywhere_setup.sql or migrations.")
            conn.close()
            return 1
        report("PASS", "MySQL Tables", f"All {len(REQUIRED_TABLES)} required tables exist.")

        col_issues = 0
        for tbl, cols in REQUIRED_COLUMNS.items():
            cur.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
                (tbl,),
            )
            have = {r[0] for r in cur.fetchall()}
            miss = [c for c in cols if c not in have]
            if miss:
                report("FAIL", f"MySQL Columns ({tbl})", f"Missing: {', '.join(miss)}")
                col_issues += 1
        if col_issues == 0:
            report("PASS", "MySQL Columns", "All v2/dual-mode columns verified.")
        cur.execute("SELECT COUNT(*) FROM bus_routes")
        br = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM route_coordinates")
        rc = cur.fetchone()[0]
        report("PASS", "MySQL Data", f"bus_routes={br}, route_coordinates={rc}")
        conn.close()
        return col_issues
    except Exception as exc:
        report("FAIL", "MySQL Connection", str(exc))
        return 1


def probe_google_routes():
    if not Config.GOOGLE_MAPS_SERVER_KEY:
        report("SKIP", "Google Routes Probe", "GOOGLE_MAPS_SERVER_KEY not set.")
        return 0
    url = "https://routes.googleapis.com/directions/v2:computeRoutes"
    payload = {
        "origin": {"location": {"latLng": {"latitude": 12.3095, "longitude": 76.6524}}},
        "destination": {"location": {"latLng": {"latitude": 12.2749, "longitude": 76.6711}}},
        "travelMode": "DRIVE",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": Config.GOOGLE_MAPS_SERVER_KEY,
            "X-Goog-FieldMask": "routes.distanceMeters,routes.duration",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            dist_m = data["routes"][0]["distanceMeters"]
            report("PASS", "Google Routes Probe", f"CBS -> Chamundi Betta reachable ({dist_m / 1000:.2f} km).")
            return 0
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")[:200]
        report("FAIL", "Google Routes Probe", f"HTTP {exc.code}: {body}")
        return 1
    except Exception as exc:
        report("FAIL", "Google Routes Probe", str(exc))
        return 1


def main():
    parser = argparse.ArgumentParser(description="Verify Mysuru Transit deployment readiness.")
    parser.add_argument("--probe-google", action="store_true", help="Probe Google Routes API v2 if server key is set.")
    args = parser.parse_args()

    print("=== MYSURU TRANSIT Deployment Readiness Check ===")
    failures = 0
    failures += check_sql_files()
    check_env_config()
    failures += check_database()
    if args.probe_google:
        failures += probe_google_routes()
    print("=== Summary ===")
    if failures:
        print(f"Finished with {failures} failure(s). Fix items marked [FAIL] before production launch.")
        sys.exit(1)
    print("No blocking failures found. Items marked [SKIP] require external credentials / hosting environment.")


if __name__ == "__main__":
    main()
