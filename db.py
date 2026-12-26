"""
Database connection and parameterised query helpers for MYSURU TRANSIT.
Supports MySQL 8 (production/local) and SQLite (zero-config local/cloud fallback).
All SQL operations use parameterised placeholders (? / %s) to prevent SQL injection.
"""

import os
import re
import sqlite3
import mysql.connector
from mysql.connector import Error as MySQLError, errorcode
from config import Config


class DuplicateRecordError(Exception):
    """Raised when a UNIQUE constraint fails on either MySQL or SQLite."""


class ForeignKeyError(Exception):
    """Raised when a foreign-key constraint fails."""


def _is_sqlite():
    return getattr(Config, "DB_ENGINE", "mysql") == "sqlite"


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT UNIQUE,
  password_hash TEXT,
  preferred_language TEXT NOT NULL DEFAULT 'en' CHECK (preferred_language IN ('en', 'kn')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS admin_users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'admin' CHECK (role IN ('superadmin', 'admin', 'operator')),
  full_name TEXT NOT NULL DEFAULT 'Transit Administrator',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS bus_stops (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  name_kn TEXT,
  latitude REAL,
  longitude REAL,
  facilities TEXT NOT NULL DEFAULT '',
  verification_status TEXT NOT NULL DEFAULT 'needs_verification'
    CHECK (verification_status IN ('verified', 'needs_verification', 'unverified')),
  source_note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS bus_routes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_number TEXT NOT NULL,
  start_point TEXT NOT NULL,
  destination TEXT NOT NULL,
  direction TEXT NOT NULL DEFAULT 'Outbound',
  platform_info TEXT NOT NULL DEFAULT '',
  operating_hours TEXT NOT NULL DEFAULT '',
  frequency_info TEXT NOT NULL DEFAULT '',
  first_service_time TEXT NOT NULL DEFAULT '07:00:00',
  last_service_time TEXT NOT NULL DEFAULT '21:00:00',
  service_interval_min INTEGER NOT NULL DEFAULT 60,
  operating_days TEXT NOT NULL DEFAULT 'Daily',
  is_sample_schedule INTEGER NOT NULL DEFAULT 1,
  fare_info TEXT NOT NULL DEFAULT '',
  verification_status TEXT NOT NULL DEFAULT 'needs_verification'
    CHECK (verification_status IN ('verified', 'partially_verified', 'needs_verification', 'unverified')),
  source_note TEXT NOT NULL DEFAULT '',
  verified_at TEXT,
  verified_by TEXT,
  is_active INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (route_number, direction)
);

CREATE TABLE IF NOT EXISTS route_stop_sequence (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_id INTEGER NOT NULL REFERENCES bus_routes(id) ON DELETE CASCADE,
  stop_id INTEGER NOT NULL REFERENCES bus_stops(id) ON DELETE CASCADE,
  sequence_no INTEGER NOT NULL,
  distance_from_prev_km REAL,
  UNIQUE (route_id, sequence_no),
  UNIQUE (route_id, stop_id)
);

CREATE TABLE IF NOT EXISTS bus_schedules (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_id INTEGER NOT NULL REFERENCES bus_routes(id) ON DELETE CASCADE,
  stop_id INTEGER NOT NULL REFERENCES bus_stops(id) ON DELETE CASCADE,
  bus_id INTEGER REFERENCES buses(id) ON DELETE SET NULL,
  arrival_time TEXT NOT NULL,
  departure_time TEXT NOT NULL,
  trip_label TEXT NOT NULL DEFAULT '',
  operating_days TEXT NOT NULL DEFAULT 'Daily',
  is_active INTEGER NOT NULL DEFAULT 1,
  verification_status TEXT NOT NULL DEFAULT 'needs_verification'
    CHECK (verification_status IN ('verified', 'needs_verification', 'unverified'))
);

CREATE TABLE IF NOT EXISTS buses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bus_number TEXT NOT NULL UNIQUE,
  route_id INTEGER REFERENCES bus_routes(id) ON DELETE SET NULL,
  vehicle_type TEXT NOT NULL DEFAULT 'City Ordinary',
  gps_device_id TEXT UNIQUE,
  device_token_hash TEXT,
  gps_enabled INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1,
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS gps_locations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bus_id INTEGER NOT NULL REFERENCES buses(id) ON DELETE CASCADE,
  route_id INTEGER REFERENCES bus_routes(id) ON DELETE SET NULL,
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  accuracy_m REAL,
  speed_kmh REAL,
  heading_deg REAL,
  tracking_mode TEXT NOT NULL DEFAULT 'REAL'
    CHECK (tracking_mode IN ('REAL', 'SIMULATED')),
  source_type TEXT NOT NULL DEFAULT 'real_gps'
    CHECK (source_type IN ('real_gps', 'historical', 'simulated')),
  is_historical INTEGER NOT NULL DEFAULT 0,
  provider_name TEXT NOT NULL DEFAULT 'Authorised GPS API',
  uploaded_by TEXT,
  recorded_at TEXT NOT NULL,
  received_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tracking_status (
  bus_id INTEGER PRIMARY KEY REFERENCES buses(id) ON DELETE CASCADE,
  route_id INTEGER REFERENCES bus_routes(id) ON DELETE SET NULL,
  last_latitude REAL,
  last_longitude REAL,
  last_accuracy_m REAL,
  last_speed_kmh REAL,
  last_heading_deg REAL,
  last_updated_at TEXT,
  tracking_mode TEXT NOT NULL DEFAULT 'REAL',
  source_type TEXT NOT NULL DEFAULT 'none' CHECK (source_type IN ('real_gps', 'simulated', 'none')),
  signal_status TEXT NOT NULL DEFAULT 'unavailable'
    CHECK (signal_status IN ('active', 'stale', 'unavailable', 'simulated')),
  status_message TEXT NOT NULL DEFAULT 'Live GPS unavailable'
);

CREATE TABLE IF NOT EXISTS simulated_gps_locations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bus_id INTEGER REFERENCES buses(id) ON DELETE SET NULL,
  bus_label TEXT NOT NULL,
  route_id INTEGER NOT NULL REFERENCES bus_routes(id) ON DELETE CASCADE,
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  accuracy_m REAL,
  speed_kmh REAL,
  tracking_mode TEXT NOT NULL DEFAULT 'SIMULATED' CHECK (tracking_mode = 'SIMULATED'),
  is_active INTEGER NOT NULL DEFAULT 1,
  recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS route_coordinates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_id INTEGER NOT NULL REFERENCES bus_routes(id) ON DELETE CASCADE,
  point_seq INTEGER NOT NULL,
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  UNIQUE (route_id, point_seq)
);

CREATE TABLE IF NOT EXISTS driver_demo_gps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_number TEXT NOT NULL,
  direction TEXT NOT NULL DEFAULT 'Outbound',
  bus_label TEXT NOT NULL DEFAULT '',
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  speed_kmh REAL,
  heading_deg REAL,
  accuracy_m REAL,
  source_label TEXT NOT NULL DEFAULT 'Demo GPS (Phone Feed)',
  is_active INTEGER NOT NULL DEFAULT 1,
  recorded_at TEXT NOT NULL,
  received_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS live_gps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_id TEXT NOT NULL,
  lat REAL NOT NULL,
  lng REAL NOT NULL,
  speed REAL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS route_submissions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  route_number TEXT NOT NULL,
  submitter_name TEXT NOT NULL DEFAULT 'Anonymous Passenger',
  submitter_contact TEXT NOT NULL DEFAULT '',
  stop_name TEXT NOT NULL DEFAULT '',
  submission_type TEXT NOT NULL DEFAULT 'general'
    CHECK (submission_type IN ('new_stop', 'timing_update', 'route_correction', 'fare_update', 'general')),
  details TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'approved', 'rejected')),
  admin_note TEXT NOT NULL DEFAULT '',
  reviewed_by TEXT,
  reviewed_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_rss_route_id ON route_stop_sequence(route_id);
CREATE INDEX IF NOT EXISTS idx_rss_stop_id ON route_stop_sequence(stop_id);
CREATE INDEX IF NOT EXISTS idx_sched_route_id ON bus_schedules(route_id);
CREATE INDEX IF NOT EXISTS idx_sched_stop_id ON bus_schedules(stop_id);
CREATE INDEX IF NOT EXISTS idx_sched_departure_time ON bus_schedules(departure_time);
CREATE INDEX IF NOT EXISTS idx_buses_route_id ON buses(route_id);
CREATE INDEX IF NOT EXISTS idx_gps_bus_recorded ON gps_locations(bus_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_gps_bus_hist_recorded ON gps_locations(bus_id, is_historical, recorded_at);
CREATE INDEX IF NOT EXISTS idx_demo_gps_route_time ON driver_demo_gps(route_number, recorded_at);
CREATE INDEX IF NOT EXISTS idx_live_gps_route_time ON live_gps(route_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_route_sub_status ON route_submissions(status, created_at);
"""


def _split_sql_statements(raw_sql):
    """Split SQL text on semicolons outside single-quoted literals and -- comments."""
    statements = []
    buf = []
    in_single = False
    in_line_comment = False
    i = 0
    n = len(raw_sql)
    while i < n:
        ch = raw_sql[i]
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                buf.append(ch)
            i += 1
            continue
        if not in_single and ch == "-" and i + 1 < n and raw_sql[i + 1] == "-":
            in_line_comment = True
            i += 2
            continue
        if ch == "'":
            if in_single and i + 1 < n and raw_sql[i + 1] == "'":
                buf.append("''")
                i += 2
                continue
            if i > 0 and raw_sql[i - 1] == "\\":
                buf.append(ch)
                i += 1
                continue
            in_single = not in_single
            buf.append(ch)
        elif ch == ";" and not in_single:
            statements.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if buf:
        statements.append("".join(buf))
    return statements


def _extract_seed_inserts(raw_sql):
    """Extract only INSERT statements from pythonanywhere_setup.sql for SQLite seeding."""
    statements = []
    for stmt in _split_sql_statements(raw_sql):
        lines = [
            ln for ln in stmt.splitlines()
            if ln.strip() and not ln.strip().startswith("--")
        ]
        cleaned = "\n".join(lines).strip()
        if cleaned.upper().startswith("INSERT "):
            statements.append(cleaned)
    return statements


def _ensure_sqlite_initialized(conn):
    """Create v2 tables and seed from pythonanywhere_setup.sql (preserving legacy data if present)."""
    cur = conn.cursor()
    cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='bus_routes'"
    )
    has_v2 = cur.fetchone() is not None

    if has_v2:
        # Ensure new additive tables exist on already-initialized DBs
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS driver_demo_gps (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              route_number TEXT NOT NULL,
              direction TEXT NOT NULL DEFAULT 'Outbound',
              bus_label TEXT NOT NULL DEFAULT '',
              latitude REAL NOT NULL,
              longitude REAL NOT NULL,
              speed_kmh REAL,
              heading_deg REAL,
              accuracy_m REAL,
              source_label TEXT NOT NULL DEFAULT 'Demo GPS (Phone Feed)',
              is_active INTEGER NOT NULL DEFAULT 1,
              recorded_at TEXT NOT NULL,
              received_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_demo_gps_route_time ON driver_demo_gps(route_number, recorded_at)"
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS live_gps (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              route_id TEXT NOT NULL,
              lat REAL NOT NULL,
              lng REAL NOT NULL,
              speed REAL,
              updated_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_live_gps_route_time ON live_gps(route_id, updated_at)"
        )
        # Safe additive migration: add device_token_hash to buses if missing
        cur.execute("PRAGMA table_info(buses)")
        bus_cols = {r[1] for r in cur.fetchall()}
        if "device_token_hash" not in bus_cols:
            cur.execute("ALTER TABLE buses ADD COLUMN device_token_hash TEXT")

        # Safe migration: ensure gps_locations supports 'historical' + is_historical + uploaded_by
        cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='gps_locations'")
        gps_sql_row = cur.fetchone()
        gps_sql = gps_sql_row[0] if gps_sql_row else ""
        if "historical" not in gps_sql:
            cur.executescript(
                """
                CREATE TABLE gps_locations_v2 (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  bus_id INTEGER NOT NULL REFERENCES buses(id) ON DELETE CASCADE,
                  route_id INTEGER REFERENCES bus_routes(id) ON DELETE SET NULL,
                  latitude REAL NOT NULL,
                  longitude REAL NOT NULL,
                  speed_kmh REAL,
                  heading_deg REAL,
                  source_type TEXT NOT NULL DEFAULT 'real_gps'
                    CHECK (source_type IN ('real_gps', 'historical', 'simulated')),
                  is_historical INTEGER NOT NULL DEFAULT 0,
                  provider_name TEXT NOT NULL DEFAULT 'Authorised GPS API',
                  uploaded_by TEXT,
                  recorded_at TEXT NOT NULL,
                  received_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                INSERT INTO gps_locations_v2
                  (id, bus_id, route_id, latitude, longitude, speed_kmh, heading_deg,
                   source_type, is_historical, provider_name, recorded_at, received_at)
                SELECT id, bus_id, route_id, latitude, longitude, speed_kmh, heading_deg,
                       source_type, 0, provider_name, recorded_at, received_at
                FROM gps_locations;
                DROP TABLE gps_locations;
                ALTER TABLE gps_locations_v2 RENAME TO gps_locations;
                CREATE INDEX IF NOT EXISTS idx_gps_bus_recorded ON gps_locations(bus_id, recorded_at);
                CREATE INDEX IF NOT EXISTS idx_gps_bus_hist_recorded ON gps_locations(bus_id, is_historical, recorded_at);
                """
            )

        # Safe migration: allow 'partially_verified' + verified_at + verified_by on bus_routes
        cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='bus_routes'")
        br_sql_row = cur.fetchone()
        br_sql = br_sql_row[0] if br_sql_row else ""
        if "partially_verified" not in br_sql:
            conn.execute("PRAGMA foreign_keys = OFF")
            cur.executescript(
                """
                CREATE TABLE bus_routes_v2 (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  route_number TEXT NOT NULL,
                  start_point TEXT NOT NULL,
                  destination TEXT NOT NULL,
                  direction TEXT NOT NULL DEFAULT 'Outbound',
                  platform_info TEXT NOT NULL DEFAULT '',
                  operating_hours TEXT NOT NULL DEFAULT '',
                  frequency_info TEXT NOT NULL DEFAULT '',
                  fare_info TEXT NOT NULL DEFAULT '',
                  verification_status TEXT NOT NULL DEFAULT 'needs_verification'
                    CHECK (verification_status IN ('verified', 'partially_verified', 'needs_verification', 'unverified')),
                  source_note TEXT NOT NULL DEFAULT '',
                  verified_at TEXT,
                  verified_by TEXT,
                  is_active INTEGER NOT NULL DEFAULT 1,
                  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                  UNIQUE (route_number, direction)
                );
                INSERT INTO bus_routes_v2
                  (id, route_number, start_point, destination, direction, platform_info,
                   operating_hours, frequency_info, fare_info, verification_status,
                   source_note, is_active, updated_at)
                SELECT id, route_number, start_point, destination, direction, platform_info,
                       operating_hours, frequency_info, fare_info, verification_status,
                       source_note, is_active, updated_at
                FROM bus_routes;
                DROP TABLE bus_routes;
                ALTER TABLE bus_routes_v2 RENAME TO bus_routes;
                """
            )
            conn.execute("PRAGMA foreign_keys = ON")

        # Safe additive migrations for users passenger authentication
        cur.execute("PRAGMA table_info(users)")
        u_cols = {r[1] for r in cur.fetchall()}
        if "password_hash" not in u_cols:
            cur.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
        if "last_login_at" not in u_cols:
            cur.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT")

        # Safe additive migrations for bus_routes service schedule metadata
        cur.execute("PRAGMA table_info(bus_routes)")
        br_cols = {r[1] for r in cur.fetchall()}
        if "first_service_time" not in br_cols:
            cur.execute("ALTER TABLE bus_routes ADD COLUMN first_service_time TEXT NOT NULL DEFAULT '07:00:00'")
        if "last_service_time" not in br_cols:
            cur.execute("ALTER TABLE bus_routes ADD COLUMN last_service_time TEXT NOT NULL DEFAULT '21:00:00'")
        if "service_interval_min" not in br_cols:
            cur.execute("ALTER TABLE bus_routes ADD COLUMN service_interval_min INTEGER NOT NULL DEFAULT 60")
        if "operating_days" not in br_cols:
            cur.execute("ALTER TABLE bus_routes ADD COLUMN operating_days TEXT NOT NULL DEFAULT 'Daily'")
        if "is_sample_schedule" not in br_cols:
            cur.execute("ALTER TABLE bus_routes ADD COLUMN is_sample_schedule INTEGER NOT NULL DEFAULT 1")

        # Safe additive migrations for bus_schedules timetable fields (bus_id, operating_days, is_active)
        cur.execute("PRAGMA table_info(bus_schedules)")
        bs_cols = {r[1] for r in cur.fetchall()}
        if "bus_id" not in bs_cols:
            cur.execute("ALTER TABLE bus_schedules ADD COLUMN bus_id INTEGER REFERENCES buses(id) ON DELETE SET NULL")
        if "operating_days" not in bs_cols:
            cur.execute("ALTER TABLE bus_schedules ADD COLUMN operating_days TEXT NOT NULL DEFAULT 'Daily'")
        if "is_active" not in bs_cols:
            cur.execute("ALTER TABLE bus_schedules ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")

        # Safe additive migrations for accuracy_m, tracking_mode, simulated_gps_locations, route_coordinates
        cur.execute("PRAGMA table_info(gps_locations)")
        gl_cols = {r[1] for r in cur.fetchall()}
        if "accuracy_m" not in gl_cols:
            cur.execute("ALTER TABLE gps_locations ADD COLUMN accuracy_m REAL")
        if "tracking_mode" not in gl_cols:
            cur.execute("ALTER TABLE gps_locations ADD COLUMN tracking_mode TEXT NOT NULL DEFAULT 'REAL'")

        cur.execute("PRAGMA table_info(tracking_status)")
        ts_cols = {r[1] for r in cur.fetchall()}
        if "last_accuracy_m" not in ts_cols:
            cur.execute("ALTER TABLE tracking_status ADD COLUMN last_accuracy_m REAL")
        if "tracking_mode" not in ts_cols:
            cur.execute("ALTER TABLE tracking_status ADD COLUMN tracking_mode TEXT NOT NULL DEFAULT 'REAL'")

        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS simulated_gps_locations (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              bus_id INTEGER REFERENCES buses(id) ON DELETE SET NULL,
              bus_label TEXT NOT NULL,
              route_id INTEGER NOT NULL REFERENCES bus_routes(id) ON DELETE CASCADE,
              latitude REAL NOT NULL,
              longitude REAL NOT NULL,
              accuracy_m REAL,
              speed_kmh REAL,
              tracking_mode TEXT NOT NULL DEFAULT 'SIMULATED' CHECK (tracking_mode = 'SIMULATED'),
              is_active INTEGER NOT NULL DEFAULT 1,
              recorded_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS route_coordinates (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              route_id INTEGER NOT NULL REFERENCES bus_routes(id) ON DELETE CASCADE,
              point_seq INTEGER NOT NULL,
              latitude REAL NOT NULL,
              longitude REAL NOT NULL,
              UNIQUE (route_id, point_seq)
            );
            CREATE TABLE IF NOT EXISTS route_submissions (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              route_number TEXT NOT NULL,
              submitter_name TEXT NOT NULL DEFAULT 'Anonymous Passenger',
              submitter_contact TEXT NOT NULL DEFAULT '',
              stop_name TEXT NOT NULL DEFAULT '',
              submission_type TEXT NOT NULL DEFAULT 'general'
                CHECK (submission_type IN ('new_stop', 'timing_update', 'route_correction', 'fare_update', 'general')),
              details TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected')),
              admin_note TEXT NOT NULL DEFAULT '',
              reviewed_by TEXT,
              reviewed_at TEXT,
              created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_sim_gps_route_time ON simulated_gps_locations(route_id, recorded_at);
            CREATE INDEX IF NOT EXISTS idx_route_coords_route_seq ON route_coordinates(route_id, point_seq);
            CREATE INDEX IF NOT EXISTS idx_route_sub_status ON route_submissions(status, created_at);
            """
        )
        conn.commit()
        cur.close()
        return

    cur.executescript(SQLITE_SCHEMA)

    # Check if legacy v1 tables exist in this SQLite file so we preserve existing data
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='stops'")
    has_legacy = cur.fetchone() is not None

    if has_legacy:
        cur.execute(
            """
            INSERT OR IGNORE INTO bus_stops (id, name, latitude, longitude, facilities, verification_status, source_note)
            SELECT id, name, latitude, longitude, facilities, 'needs_verification', 'Migrated from v1 stops'
            FROM stops
            """
        )
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='routes'")
        if cur.fetchone():
            cur.execute(
                """
                INSERT OR IGNORE INTO bus_routes (id, route_number, start_point, destination, direction, verification_status, source_note)
                SELECT id, route_number, start_point, destination, direction, 'needs_verification', 'Migrated from v1 routes'
                FROM routes
                """
            )
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='route_stops'")
        if cur.fetchone():
            cur.execute(
                """
                INSERT OR IGNORE INTO route_stop_sequence (id, route_id, stop_id, sequence_no, distance_from_prev_km)
                SELECT id, route_id, stop_id, sequence_no, distance_from_prev_km
                FROM route_stops
                """
            )
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='timings'")
        if cur.fetchone():
            cur.execute(
                """
                INSERT INTO bus_schedules (route_id, stop_id, arrival_time, departure_time, verification_status)
                SELECT route_id, stop_id, arrival_time, departure_time, 'needs_verification'
                FROM timings
                """
            )
        # Ensure legacy admin_users has new columns
        cur.execute("PRAGMA table_info(admin_users)")
        cols = {row[1] for row in cur.fetchall()}
        if "role" not in cols:
            cur.execute("ALTER TABLE admin_users ADD COLUMN role TEXT NOT NULL DEFAULT 'superadmin'")
        if "full_name" not in cols:
            cur.execute("ALTER TABLE admin_users ADD COLUMN full_name TEXT NOT NULL DEFAULT 'Transit Administrator'")
        if "last_login_at" not in cols:
            cur.execute("ALTER TABLE admin_users ADD COLUMN last_login_at TEXT")
        conn.commit()
        cur.close()
        return

    sql_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pythonanywhere_setup.sql")
    if os.path.exists(sql_path):
        with open(sql_path, "r", encoding="utf-8") as fh:
            raw = fh.read()
        for insert_stmt in _extract_seed_inserts(raw):
            # Replace MySQL escaped apostrophes if any, keep standard SQL compatible
            stmt = re.sub(r"\\'", "''", insert_stmt)
            cur.execute(stmt)

    conn.commit()
    cur.close()


def get_connection():
    """Open and return a database connection based on Config.DB_ENGINE."""
    if _is_sqlite():
        conn = sqlite3.connect(Config.SQLITE_PATH, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _ensure_sqlite_initialized(conn)
        return conn
    return mysql.connector.connect(**Config.DB_CONFIG)


def _adapt_sql(sql):
    return sql.replace("%s", "?") if _is_sqlite() else sql


def query_all(sql, params=()):
    """Execute a SELECT query and return all rows as dictionaries."""
    conn = get_connection()
    if _is_sqlite():
        try:
            rows = conn.execute(_adapt_sql(sql), params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(sql, params)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def query_one(sql, params=()):
    """Execute a SELECT query and return the first row as a dictionary (or None)."""
    conn = get_connection()
    if _is_sqlite():
        try:
            row = conn.execute(_adapt_sql(sql), params).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(sql, params)
        return cursor.fetchone()
    finally:
        cursor.close()
        conn.close()


def execute_write(sql, params=()):
    """
    Execute an INSERT, UPDATE, or DELETE statement inside a transaction.
    Returns (lastrowid, rowcount).
    """
    conn = get_connection()
    if _is_sqlite():
        try:
            cur = conn.execute(_adapt_sql(sql), params)
            conn.commit()
            return cur.lastrowid, cur.rowcount
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            msg = str(exc)
            if "FOREIGN KEY" in msg.upper():
                raise ForeignKeyError(msg) from exc
            raise DuplicateRecordError(msg) from exc
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.close()

    cursor = conn.cursor()
    try:
        cursor.execute(sql, params)
        conn.commit()
        return cursor.lastrowid, cursor.rowcount
    except MySQLError as exc:
        conn.rollback()
        if exc.errno == errorcode.ER_DUP_ENTRY:
            raise DuplicateRecordError(str(exc)) from exc
        if exc.errno in (errorcode.ER_NO_REFERENCED_ROW_2, errorcode.ER_ROW_IS_REFERENCED_2):
            raise ForeignKeyError(str(exc)) from exc
        raise
    finally:
        cursor.close()
        conn.close()
