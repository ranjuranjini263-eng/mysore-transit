"""
MYSURU TRANSIT — Smart Local Bus Assistant & Information System
Modular Flask REST API Backend (Presentation <-> Application <-> MySQL 8 / SQLite)

Supported Mysuru City Bus Routes ONLY: 119, 116, 62, 303, 201
"""

from datetime import datetime, timedelta, timezone
from functools import wraps
import hmac
import json
import math
import os
import re
import secrets
import urllib.request

from flask import Flask, jsonify, redirect, render_template, request, session
from flask_cors import CORS
from mysql.connector import Error as MySQLError, errorcode
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from db import DuplicateRecordError, ForeignKeyError, execute_write, query_all, query_one
from services.assistant import process_assistant_query
from services.gps_upload import process_gps_upload
from services.tracking import (
    clear_simulation,
    get_active_gps_provider,
    get_historical_playback,
    get_latest_simulation,
    get_live_tracking_snapshot,
    get_phone_demo_tracking_snapshot,
    get_simulated_bus_position,
    haversine_km,
    now_ist,
    record_gps_update,
    record_phone_demo_gps,
    record_simulation_point,
    stop_phone_demo_gps,
)

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["SECRET_KEY"] = Config.SECRET_KEY
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = Config.SESSION_COOKIE_SECURE
app.config["MAX_CONTENT_LENGTH"] = Config.MAX_UPLOAD_SIZE_BYTES

if Config.CORS_ALLOWED_ORIGINS:
    CORS(app, supports_credentials=True, origins=Config.CORS_ALLOWED_ORIGINS)
else:
    CORS(app, supports_credentials=True)

TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$")
VALID_VERIFICATION = ("verified", "partially_verified", "needs_verification", "unverified")
VALID_ROLES = ("superadmin", "admin", "operator")


# ---------------------------------------------------------------------------
# Helpers & Validation
# ---------------------------------------------------------------------------

def _to_seconds(value):
    if isinstance(value, timedelta):
        return int(value.total_seconds()) % 86400
    if isinstance(value, str) and ":" in value:
        parts = value.split(":")
        h, m = int(parts[0]), int(parts[1])
        s = int(parts[2]) if len(parts) > 2 else 0
        return h * 3600 + m * 60 + s
    return 0


def _format_time(value, include_seconds=False):
    total = _to_seconds(value)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if include_seconds else f"{h:02d}:{m:02d}"


def _serialize_stop(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "name_kn": row.get("name_kn") or "",
        "latitude": float(row["latitude"]) if row.get("latitude") is not None else None,
        "longitude": float(row["longitude"]) if row.get("longitude") is not None else None,
        "facilities": row.get("facilities") or "Data not yet verified",
        "verification_status": row.get("verification_status") or "needs_verification",
        "source_note": row.get("source_note") or "",
    }


def _serialize_route(row):
    rn = str(row["route_number"])
    route_name = "Chamundi Betta / Chamundi Hill" if rn == "201" else f"{row['start_point']} – {row['destination']}"
    return {
        "id": row["id"],
        "route_number": rn,
        "route_name": route_name,
        "city": "Mysuru",
        "start_point": row["start_point"],
        "destination": row["destination"],
        "direction": row["direction"],
        "platform_info": row.get("platform_info") or "Data not yet verified",
        "operating_hours": row.get("operating_hours") or "Data not yet verified",
        "frequency_info": row.get("frequency_info") or "Data not yet verified",
        "fare_info": row.get("fare_info") or "Data not yet verified",
        "verification_status": row.get("verification_status") or "needs_verification",
        "source_note": row.get("source_note") or "",
        "verified_at": row.get("verified_at") or "",
        "verified_by": row.get("verified_by") or "",
        "is_active": bool(row.get("is_active", 1)),
    }


def _parse_float(value, field_name, min_val=None, max_val=None, allow_none=False):
    if allow_none and (value is None or str(value).strip() == ""):
        return None, None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None, f"'{field_name}' must be a valid number."
    if math.isnan(num) or math.isinf(num):
        return None, f"'{field_name}' must be a finite number."
    if min_val is not None and num < min_val:
        return None, f"'{field_name}' must be >= {min_val}."
    if max_val is not None and num > max_val:
        return None, f"'{field_name}' must be <= {max_val}."
    return num, None


def _parse_int(value, field_name, min_val=None, allow_none=False):
    if allow_none and (value is None or str(value).strip() == ""):
        return None, None
    try:
        num = int(value)
    except (TypeError, ValueError):
        return None, f"'{field_name}' must be an integer."
    if min_val is not None and num < min_val:
        return None, f"'{field_name}' must be >= {min_val}."
    return num, None


def _parse_time_str(value, field_name):
    if not isinstance(value, str) or not TIME_PATTERN.match(value.strip()):
        return None, f"'{field_name}' must be in HH:MM or HH:MM:SS (24-hour) format."
    cleaned = value.strip()
    if len(cleaned) == 5:
        cleaned += ":00"
    return cleaned, None


def _get_json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, jsonify({"error": "Request body must be valid JSON."}), 400
    return data, None, None


def admin_required(roles=None):
    """Protect admin routes with session authentication and optional role checks."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("admin_id"):
                return jsonify({"error": "Admin authentication required."}), 401
            if roles:
                user_role = session.get("admin_role", "admin")
                if user_role not in roles:
                    return jsonify({"error": "Insufficient permissions for this action."}), 403
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def _verify_device_token(bus_row, raw_token):
    if not bus_row or not raw_token or not bus_row.get("device_token_hash"):
        return False
    return check_password_hash(bus_row["device_token_hash"], raw_token)


def gps_auth_required(fn):
    """
    Protect GPS ingestion endpoints.
    Allows:
      1. Header `X-GPS-API-Key` matching Config.GPS_INGEST_API_KEY (fleet gateways/providers)
      2. Header `X-Device-Token` matching the target bus's hashed device token
      3. Authenticated admin session or authenticated driver session
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        supplied_key = (request.headers.get("X-GPS-API-Key") or "").strip()
        expected_key = (Config.GPS_INGEST_API_KEY or "").strip()
        if expected_key and supplied_key and hmac.compare_digest(supplied_key, expected_key):
            return fn(*args, **kwargs)

        device_token = (request.headers.get("X-Device-Token") or "").strip()
        if device_token:
            data = request.get_json(silent=True) or {}
            bus = None
            if data.get("bus_id"):
                try:
                    bus = query_one("SELECT * FROM buses WHERE id = %s", (int(data["bus_id"]),))
                except (TypeError, ValueError):
                    bus = None
            elif data.get("gps_device_id"):
                bus = query_one("SELECT * FROM buses WHERE gps_device_id = %s", (str(data["gps_device_id"]).strip(),))
            elif data.get("bus_number"):
                bus = query_one("SELECT * FROM buses WHERE bus_number = %s", (str(data["bus_number"]).strip(),))
            if _verify_device_token(bus, device_token):
                return fn(*args, **kwargs)

        if session.get("admin_id") or session.get("driver_bus_id"):
            return fn(*args, **kwargs)

        return jsonify({
            "error": "Authorised GPS API key (X-GPS-API-Key), device token (X-Device-Token), or authenticated session required."
        }), 401
    return wrapper


@app.errorhandler(413)
def handle_file_too_large(_err):
    return jsonify({"error": f"Uploaded file exceeds maximum allowed size ({Config.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB)."}), 413


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------

@app.errorhandler(DuplicateRecordError)
def handle_duplicate_error(_err):
    return jsonify({"error": "Duplicate record already exists."}), 409


@app.errorhandler(ForeignKeyError)
def handle_fk_error(_err):
    return jsonify({"error": "Operation violates a database relationship constraint."}), 400


@app.errorhandler(MySQLError)
def handle_mysql_error(err):
    app.logger.error("MySQL error (%s): %s", getattr(err, "errno", None), err)
    errno = getattr(err, "errno", None)
    if errno == errorcode.ER_DUP_ENTRY:
        return jsonify({"error": "Duplicate record already exists."}), 409
    if errno == errorcode.ER_ACCESS_DENIED_ERROR:
        return jsonify({"error": "MySQL login failed: verify DB credentials in environment/config.py."}), 500
    if errno == errorcode.ER_BAD_DB_ERROR:
        return jsonify({"error": "Database 'mysuru_transit' does not exist. Run pythonanywhere_setup.sql first."}), 500
    if errno == errorcode.ER_NO_SUCH_TABLE:
        return jsonify({"error": "Database tables are missing. Run pythonanywhere_setup.sql or migrate_legacy_mysql.sql."}), 500
    if errno in (2002, 2003, 2005):
        return jsonify({"error": "Cannot connect to MySQL server. Ensure MySQL 8 is running."}), 500
    return jsonify({"error": "Database error occurred. Check server logs."}), 500


@app.errorhandler(404)
def handle_not_found(_err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "API endpoint not found."}), 404
    return render_template("index.html"), 404


# ---------------------------------------------------------------------------
# Presentation Entry Point
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template(
        "index.html",
        google_maps_browser_key=Config.GOOGLE_MAPS_BROWSER_KEY,
        google_maps_map_id=Config.GOOGLE_MAPS_MAP_ID,
        initial_view="home",
        initial_auth_tab="login",
    )


@app.route("/login")
def user_login_page():
    """Dedicated Passenger Login & Registration page."""
    return render_template(
        "index.html",
        google_maps_browser_key=Config.GOOGLE_MAPS_BROWSER_KEY,
        google_maps_map_id=Config.GOOGLE_MAPS_MAP_ID,
        initial_view="login",
        initial_auth_tab="login",
    )


@app.route("/register")
def user_register_page():
    """Dedicated Passenger Registration page."""
    return render_template(
        "index.html",
        google_maps_browser_key=Config.GOOGLE_MAPS_BROWSER_KEY,
        google_maps_map_id=Config.GOOGLE_MAPS_MAP_ID,
        initial_view="login",
        initial_auth_tab="register",
    )


@app.route("/admin")
def admin_login_page():
    """Dedicated Bus Admin login / dashboard entry URL."""
    return render_template(
        "index.html",
        google_maps_browser_key=Config.GOOGLE_MAPS_BROWSER_KEY,
        google_maps_map_id=Config.GOOGLE_MAPS_MAP_ID,
        initial_view="admin",
        initial_auth_tab="login",
    )


@app.route("/bus-admin")
def bus_admin_redirect():
    if session.get("admin_id"):
        return redirect("/admin/dashboard")
    return redirect("/admin")


@app.route("/admin/dashboard")
def admin_dashboard_page():
    """Protected Bus Admin Dashboard route — redirects non-admins to /admin."""
    if not session.get("admin_id"):
        return redirect("/admin")
    return render_template(
        "index.html",
        google_maps_browser_key=Config.GOOGLE_MAPS_BROWSER_KEY,
        google_maps_map_id=Config.GOOGLE_MAPS_MAP_ID,
        initial_view="admin",
        initial_auth_tab="login",
    )


@app.route("/driver-gps")
def driver_gps_page():
    """Mobile-friendly BUS DRIVER GPS TRACKER page."""
    buses = query_all(
        """
        SELECT b.id, b.bus_number, b.vehicle_type, b.route_id,
               r.route_number, r.start_point, r.destination, r.direction
        FROM buses b
        LEFT JOIN bus_routes r ON r.id = b.route_id
        WHERE b.is_active = 1
        ORDER BY r.route_number ASC, b.bus_number ASC
        """
    )
    return render_template(
        "driver_gps.html",
        routes=sorted(Config.SUPPORTED_ROUTE_NUMBERS, key=lambda x: int(x)),
        buses=buses,
    )


@app.route("/api/driver/login", methods=["POST"])
def driver_login():
    """
    Authenticate a bus driver smartphone using:
      - registered `bus_number` + `device_token` (per-bus token generated by Admin), OR
      - existing authenticated Admin session (allows admin to pick any registered bus).
    Never exposes GPS_INGEST_API_KEY to browser code.
    """
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    bus_number = (data.get("bus_number") or "").strip()
    device_token = (data.get("device_token") or "").strip()
    if not bus_number:
        return jsonify({"error": "Registered bus number is required."}), 400

    bus = query_one(
        """
        SELECT b.*, r.route_number, r.start_point, r.destination, r.direction
        FROM buses b
        LEFT JOIN bus_routes r ON r.id = b.route_id
        WHERE b.bus_number = %s AND b.is_active = 1
        """,
        (bus_number,),
    )
    if not bus:
        return jsonify({"error": "Registered bus not found."}), 404

    authed_by_admin = bool(session.get("admin_id"))
    authed_by_token = bool(device_token and _verify_device_token(bus, device_token))
    if not authed_by_admin and not authed_by_token:
        return jsonify({"error": "Invalid device token for this bus. Ask Admin to generate a device token."}), 401

    session["driver_bus_id"] = bus["id"]
    session["driver_bus_number"] = bus["bus_number"]
    session["driver_route_id"] = bus.get("route_id")

    rn = str(bus.get("route_number") or "")
    return jsonify({
        "message": "Driver device authenticated.",
        "bus": {
            "id": bus["id"],
            "bus_number": bus["bus_number"],
            "route_id": bus.get("route_id"),
            "route_number": rn,
            "route_name": "Chamundi Betta / Chamundi Hill" if rn == "201" else f"{bus.get('start_point') or ''} – {bus.get('destination') or ''}".strip(" –"),
            "direction": bus.get("direction") or "",
        },
        "auth_mode": "admin_session" if authed_by_admin else "device_token",
    })


@app.route("/api/driver/logout", methods=["POST"])
def driver_logout():
    for k in ("driver_bus_id", "driver_bus_number", "driver_route_id"):
        session.pop(k, None)
    return jsonify({"message": "Driver session cleared."})


@app.route("/api/driver/me", methods=["GET"])
def driver_me():
    bid = session.get("driver_bus_id")
    if not bid:
        return jsonify({"authenticated": False, "admin_logged_in": bool(session.get("admin_id"))})
    bus = query_one(
        """
        SELECT b.id, b.bus_number, b.route_id, r.route_number, r.start_point, r.destination, r.direction
        FROM buses b
        LEFT JOIN bus_routes r ON r.id = b.route_id
        WHERE b.id = %s
        """,
        (bid,),
    )
    if not bus:
        return jsonify({"authenticated": False, "admin_logged_in": bool(session.get("admin_id"))})
    rn = str(bus.get("route_number") or "")
    return jsonify({
        "authenticated": True,
        "admin_logged_in": bool(session.get("admin_id")),
        "bus": {
            "id": bus["id"],
            "bus_number": bus["bus_number"],
            "route_id": bus.get("route_id"),
            "route_number": rn,
            "route_name": "Chamundi Betta / Chamundi Hill" if rn == "201" else f"{bus.get('start_point') or ''} – {bus.get('destination') or ''}".strip(" –"),
            "direction": bus.get("direction") or "",
        },
    })


@app.route("/api/driver/gps/push", methods=["POST"])
def driver_gps_push():
    """
    Receive authenticated smartphone GPS fix locked strictly to the logged-in
    driver's bus_id. Stored as real_gps in gps_locations + tracking_status.
    """
    bid = session.get("driver_bus_id")
    if not bid:
        return jsonify({"error": "Driver device authentication required."}), 401
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    payload = {
        **data,
        "bus_id": bid,
        "provider_name": data.get("provider_name") or "Bus Driver GPS Tracker",
    }
    result, err = record_gps_update(
        payload,
        force_source_type="real_gps",
        uploaded_by=session.get("driver_bus_number") or f"driver:{bid}",
    )
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"message": "Live GPS fix recorded.", "record": result}), 201


# ---------------------------------------------------------------------------
# System Info & Public Metadata
# ---------------------------------------------------------------------------

@app.route("/api/system/info", methods=["GET"])
def get_system_info():
    """Return city scope, verification summary, and GPS integration status."""
    route_count = query_one(
        "SELECT COUNT(DISTINCT route_number) AS cnt FROM bus_routes WHERE is_active = 1"
    )
    stop_count = query_one("SELECT COUNT(*) AS cnt FROM bus_stops")
    verified_stops = query_one(
        "SELECT COUNT(*) AS cnt FROM bus_stops WHERE verification_status = 'verified'"
    )
    verified_routes = query_one(
        "SELECT COUNT(DISTINCT route_number) AS cnt FROM bus_routes WHERE verification_status = 'verified' AND is_active = 1"
    )
    bus_count = query_one("SELECT COUNT(*) AS cnt FROM buses WHERE is_active = 1")
    provider = get_active_gps_provider()
    live_snap = get_live_tracking_snapshot()

    return jsonify({
        "app_name": "MYSURU TRANSIT",
        "subtitle": "Smart Local Bus Assistant & Information System",
        "city": "Mysuru, Karnataka, India",
        "supported_routes": list(Config.SUPPORTED_ROUTE_NUMBERS),
        "db_engine": Config.DB_ENGINE,
        "counts": {
            "route_numbers": route_count["cnt"] if route_count else 0,
            "verified_route_numbers": verified_routes["cnt"] if verified_routes else 0,
            "stops": stop_count["cnt"] if stop_count else 0,
            "verified_stops": verified_stops["cnt"] if verified_stops else 0,
            "registered_buses": bus_count["cnt"] if bus_count else 0,
        },
        "gps": {
            "overall_status": live_snap.get("overall_status", "UNCONFIGURED"),
            "provider_configured": provider.is_configured(),
            "provider_name": provider.name,
            "ingest_key_configured": live_snap.get("ingest_key_configured", False),
            "configured_devices_count": live_snap.get("configured_devices_count", 0),
            "missing_config": live_snap.get("missing_config", []),
            "live_gps_available": live_snap["live_gps_available"],
            "active_buses": live_snap["active_buses"],
            "stale_buses": live_snap["stale_buses"],
        },
        "maps": {
            "engine": "google_maps" if Config.GOOGLE_MAPS_BROWSER_KEY else "leaflet_osm_fallback",
            "google_maps_browser_configured": bool(Config.GOOGLE_MAPS_BROWSER_KEY),
            "google_maps_server_configured": bool(Config.GOOGLE_MAPS_SERVER_KEY),
        },
        "assistant": {
            "engine": "ai_api" if Config.AI_ASSISTANT_ENABLED else "rule_based",
            "languages": ["en", "kn"],
        },
    })


@app.route("/api/maps/status", methods=["GET"])
def get_maps_status():
    """Return Google Maps Platform configuration status without leaking any keys."""
    return jsonify({
        "engine": "google_maps" if Config.GOOGLE_MAPS_BROWSER_KEY else "leaflet_osm_fallback",
        "google_maps_browser_configured": bool(Config.GOOGLE_MAPS_BROWSER_KEY),
        "google_maps_server_configured": bool(Config.GOOGLE_MAPS_SERVER_KEY),
        "map_id_configured": bool(Config.GOOGLE_MAPS_MAP_ID),
        "required_apis": [
            "Maps JavaScript API",
            "Routes API",
            "Places API (optional place search)",
        ],
        "message": (
            "Google Maps Platform browser key configured."
            if Config.GOOGLE_MAPS_BROWSER_KEY
            else "GOOGLE_MAPS_BROWSER_KEY is not set. Showing OpenStreetMap/Leaflet fallback until configured."
        ),
    })


# ---------------------------------------------------------------------------
# Public Stops & Nearby Endpoints
# ---------------------------------------------------------------------------

@app.route("/api/stops", methods=["GET"])
def get_stops():
    rows = query_all(
        "SELECT id, name, name_kn, latitude, longitude, facilities, verification_status, source_note "
        "FROM bus_stops ORDER BY name ASC"
    )
    return jsonify({"stops": [_serialize_stop(r) for r in rows]})


@app.route("/api/stops/nearby", methods=["GET"])
def get_nearby_stops():
    lat, err = _parse_float(request.args.get("lat"), "lat", -90.0, 90.0)
    if err:
        return jsonify({"error": err}), 400
    lon, err = _parse_float(request.args.get("lon"), "lon", -180.0, 180.0)
    if err:
        return jsonify({"error": err}), 400
    limit, _ = _parse_int(request.args.get("limit", 5), "limit", 1)
    limit = min(limit or 5, 15)

    rows = query_all(
        "SELECT id, name, name_kn, latitude, longitude, facilities, verification_status, source_note "
        "FROM bus_stops WHERE latitude IS NOT NULL AND longitude IS NOT NULL"
    )
    enriched = []
    for row in rows:
        stop_data = _serialize_stop(row)
        stop_data["distance_km"] = round(
            haversine_km(lat, lon, stop_data["latitude"], stop_data["longitude"]), 2
        )
        enriched.append(stop_data)

    enriched.sort(key=lambda item: item["distance_km"])
    top_stops = enriched[:limit]
    now = now_ist()
    now_sec = now.hour * 3600 + now.minute * 60 + now.second

    for stop_item in top_stops:
        sid = stop_item["id"]
        stop_item["routes"] = query_all(
            """
            SELECT r.id AS route_id, r.route_number, r.direction, r.destination
            FROM route_stop_sequence rss
            JOIN bus_routes r ON r.id = rss.route_id
            WHERE rss.stop_id = %s AND r.is_active = 1
            ORDER BY r.route_number ASC, r.id ASC
            """,
            (sid,),
        )
        timing_rows = query_all(
            """
            SELECT t.route_id, t.arrival_time, t.departure_time,
                   r.route_number, r.direction, r.destination
            FROM bus_schedules t
            JOIN bus_routes r ON r.id = t.route_id
            WHERE t.stop_id = %s AND r.is_active = 1
            ORDER BY t.departure_time ASC, t.arrival_time ASC
            """,
            (sid,),
        )
        upcoming, earlier = [], []
        for tr in timing_rows:
            is_up = _to_seconds(tr["departure_time"]) >= now_sec
            entry = {
                "route_id": tr["route_id"],
                "route_number": tr["route_number"],
                "direction": tr["direction"],
                "destination": tr["destination"],
                "arrival_time": _format_time(tr["arrival_time"]),
                "departure_time": _format_time(tr["departure_time"]),
                "is_upcoming": is_up,
            }
            (upcoming if is_up else earlier).append(entry)
        stop_item["next_timings"] = (upcoming + earlier)[:5]

    return jsonify({
        "user_location": {"latitude": lat, "longitude": lon},
        "current_time": now.strftime("%H:%M"),
        "stops": top_stops,
    })


# ---------------------------------------------------------------------------
# Public Route Explorer Endpoints (Strictly Mysuru 119, 116, 62, 303, 201)
# ---------------------------------------------------------------------------

@app.route("/api/routes", methods=["GET"])
def get_routes():
    include_inactive = request.args.get("include_inactive") == "1" and bool(session.get("admin_id"))
    sql = (
        "SELECT id, route_number, start_point, destination, direction, platform_info, "
        "operating_hours, frequency_info, fare_info, verification_status, source_note, is_active "
        "FROM bus_routes "
    )
    if not include_inactive:
        sql += "WHERE is_active = 1 "
    sql += "ORDER BY route_number ASC, id ASC"
    rows = query_all(sql)
    return jsonify({"routes": [_serialize_route(r) for r in rows]})


@app.route("/api/routes/<int:route_id>", methods=["GET"])
def get_route_detail(route_id):
    route = query_one("SELECT * FROM bus_routes WHERE id = %s", (route_id,))
    if not route:
        return jsonify({"error": "Route not found."}), 404

    stop_rows = query_all(
        """
        SELECT rss.id AS route_stop_id, rss.sequence_no, rss.distance_from_prev_km,
               s.id AS stop_id, s.name, s.name_kn, s.latitude, s.longitude,
               s.facilities, s.verification_status, s.source_note
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s
        ORDER BY rss.sequence_no ASC
        """,
        (route_id,),
    )

    cumulative = 0.0
    all_dist_verified = len(stop_rows) > 1
    ordered_stops = []
    for r in stop_rows:
        seg = float(r["distance_from_prev_km"]) if r["distance_from_prev_km"] is not None else None
        if seg is None:
            all_dist_verified = False
        else:
            cumulative = round(cumulative + seg, 2)
        ordered_stops.append({
            "route_stop_id": r["route_stop_id"],
            "stop_id": r["stop_id"],
            "name": r["name"],
            "name_kn": r.get("name_kn") or "",
            "latitude": float(r["latitude"]) if r["latitude"] is not None else None,
            "longitude": float(r["longitude"]) if r["longitude"] is not None else None,
            "facilities": r.get("facilities") or "Data not yet verified",
            "verification_status": r.get("verification_status") or "needs_verification",
            "sequence_no": r["sequence_no"],
            "distance_from_prev_km": seg,
            "cumulative_distance_km": cumulative if all_dist_verified else None,
        })

    total_distance_km = cumulative if all_dist_verified else None
    est_duration_min = None
    if total_distance_km is not None:
        est_duration_min = max(
            1,
            round((total_distance_km / Config.AVG_BUS_SPEED_KMH) * 60.0 + max(0, len(ordered_stops) - 2) * Config.HALT_TIME_MIN),
        )

    sched_count_row = query_one(
        "SELECT COUNT(*) AS cnt FROM bus_schedules WHERE route_id = %s", (route_id,)
    )
    has_schedules = (sched_count_row["cnt"] if sched_count_row else 0) > 0

    return jsonify({
        "route": _serialize_route(route),
        "stops": ordered_stops,
        "total_distance_km": total_distance_km,
        "estimated_duration_minutes": est_duration_min,
        "has_verified_schedules": has_schedules,
        "distance_verified": all_dist_verified,
    })


_ROUTE_GEOMETRY_CACHE = {}


def _load_cached_route_geometry(route_number, direction):
    rn = str(route_number).strip()
    if rn not in ("201", "116", "119", "62"):
        return None
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "data", f"route_{rn}_road.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        key = "inbound" if (direction or "").lower() == "inbound" else "outbound"
        pts = data.get(key)
        return pts if isinstance(pts, list) and len(pts) >= 2 else None
    except Exception:
        return None


def _fetch_osrm_road_geometry(stops):
    valid = [s for s in stops if s.get("latitude") is not None and s.get("longitude") is not None]
    if len(valid) < 2:
        return [[s["latitude"], s["longitude"]] for s in valid], "stops"
    cache_key = tuple((round(float(s["latitude"]), 5), round(float(s["longitude"]), 5)) for s in valid)
    if cache_key in _ROUTE_GEOMETRY_CACHE:
        return _ROUTE_GEOMETRY_CACHE[cache_key], "osrm_cached"
    coord_str = ";".join(f"{float(s['longitude'])},{float(s['latitude'])}" for s in valid)
    url = f"https://router.project-osrm.org/route/v1/driving/{coord_str}?overview=full&geometries=geojson"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MysuruTransit/2.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("code") == "Ok" and payload.get("routes"):
            coords = [[round(p[1], 6), round(p[0], 6)] for p in payload["routes"][0]["geometry"]["coordinates"]]
            if len(coords) >= 2:
                _ROUTE_GEOMETRY_CACHE[cache_key] = coords
                return coords, "osrm_live"
    except Exception:
        pass
    return [[float(s["latitude"]), float(s["longitude"])] for s in valid], "stops_fallback"


def _decode_google_polyline(encoded):
    """Decode a Google Encoded Polyline string into [[lat, lng], ...]."""
    points = []
    index = lat = lng = 0
    length = len(encoded or "")
    while index < length:
        for is_lng in (False, True):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if is_lng:
                lng += delta
            else:
                lat += delta
        points.append([round(lat / 1e5, 6), round(lng / 1e5, 6)])
    return points


def _fetch_google_routes_geometry(stops):
    """Call Google Routes API v2 using server-side GOOGLE_MAPS_SERVER_KEY."""
    if not Config.GOOGLE_MAPS_SERVER_KEY or len(stops) < 2:
        return None, None
    cache_key = ("groutes", tuple((round(float(s["latitude"]), 5), round(float(s["longitude"]), 5)) for s in stops))
    if cache_key in _ROUTE_GEOMETRY_CACHE:
        return _ROUTE_GEOMETRY_CACHE[cache_key], "google_routes_cached"

    def _wp(s):
        return {"location": {"latLng": {"latitude": float(s["latitude"]), "longitude": float(s["longitude"])}}}

    body = {
        "origin": _wp(stops[0]),
        "destination": _wp(stops[-1]),
        "intermediates": [_wp(s) for s in stops[1:-1][:23]],
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_UNAWARE",
    }
    req = urllib.request.Request(
        "https://routes.googleapis.com/directions/v2:computeRoutes",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": Config.GOOGLE_MAPS_SERVER_KEY,
            "X-Goog-FieldMask": "routes.polyline.encodedPolyline,routes.distanceMeters,routes.duration",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        routes = payload.get("routes") or []
        if routes and routes[0].get("polyline", {}).get("encodedPolyline"):
            coords = _decode_google_polyline(routes[0]["polyline"]["encodedPolyline"])
            if len(coords) >= 2:
                _ROUTE_GEOMETRY_CACHE[cache_key] = coords
                return coords, "google_routes_live"
    except Exception as exc:
        app.logger.warning("Google Routes API fallback triggered: %s", exc)
    return None, None


@app.route("/api/routes/<int:route_id>/geometry", methods=["GET"])
def get_route_geometry(route_id):
    """
    Return road-following polyline coordinates [[lat, lng], ...] for a route.
    Priority:
      1. Google Routes API (when GOOGLE_MAPS_SERVER_KEY is configured)
      2. Cached Route 201 Chamundi Hill road geometry
      3. OpenStreetMap OSRM driving geometry
      4. Stop-to-stop fallback
    """
    route = query_one("SELECT id, route_number, direction FROM bus_routes WHERE id = %s", (route_id,))
    if not route:
        return jsonify({"error": "Route not found."}), 404

    stop_rows = query_all(
        """
        SELECT s.latitude, s.longitude, rss.sequence_no
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s AND s.latitude IS NOT NULL AND s.longitude IS NOT NULL
        ORDER BY rss.sequence_no ASC
        """,
        (route_id,),
    )

    # Prefer stored `route_coordinates` table when populated
    rc_rows = query_all(
        "SELECT latitude, longitude FROM route_coordinates WHERE route_id = %s ORDER BY point_seq ASC",
        (route_id,),
    )
    if len(rc_rows) >= 2:
        return jsonify({
            "route_id": route_id,
            "route_number": route["route_number"],
            "direction": route["direction"],
            "source": "db_route_coordinates",
            "coordinates": [[float(r["latitude"]), float(r["longitude"])] for r in rc_rows],
        })

    if Config.GOOGLE_MAPS_SERVER_KEY and len(stop_rows) >= 2:
        g_coords, g_src = _fetch_google_routes_geometry(stop_rows)
        if g_coords:
            return jsonify({
                "route_id": route_id,
                "route_number": route["route_number"],
                "direction": route["direction"],
                "source": g_src,
                "coordinates": g_coords,
            })

    if str(route["route_number"]) in ("201", "116", "119", "62") and len(stop_rows) >= 2:
        cached = _load_cached_route_geometry(route["route_number"], route["direction"])
        if cached:
            src_name = "osrm_cached_route_201" if str(route["route_number"]) == "201" else f"osrm_cached_route_{route['route_number']}"
            return jsonify({
                "route_id": route_id,
                "route_number": route["route_number"],
                "direction": route["direction"],
                "source": src_name,
                "coordinates": cached,
            })

    coords, source = _fetch_osrm_road_geometry(stop_rows)
    return jsonify({
        "route_id": route_id,
        "route_number": route["route_number"],
        "direction": route["direction"],
        "source": source,
        "coordinates": coords,
    })


@app.route("/api/timings", methods=["GET"])
def get_timings():
    stop_id_raw = request.args.get("stop_id")
    route_id_raw = request.args.get("route_id")

    if not stop_id_raw and not route_id_raw:
        return jsonify({"error": "Query parameter 'stop_id' or 'route_id' is required."}), 400

    where_clauses, params = [], []
    stop = None
    if stop_id_raw:
        stop_id, err = _parse_int(stop_id_raw, "stop_id", 1)
        if err:
            return jsonify({"error": err}), 400
        stop = query_one("SELECT id, name, name_kn FROM bus_stops WHERE id = %s", (stop_id,))
        if not stop:
            return jsonify({"error": "Stop not found."}), 404
        where_clauses.append("t.stop_id = %s")
        params.append(stop_id)

    if route_id_raw:
        route_id, err = _parse_int(route_id_raw, "route_id", 1)
        if err:
            return jsonify({"error": err}), 400
        where_clauses.append("t.route_id = %s")
        params.append(route_id)

    rows = query_all(
        f"""
        SELECT t.id, t.route_id, t.stop_id, t.arrival_time, t.departure_time,
               t.trip_label, t.verification_status,
               r.route_number, r.start_point, r.destination, r.direction,
               s.name AS stop_name
        FROM bus_schedules t
        JOIN bus_routes r ON r.id = t.route_id
        JOIN bus_stops s ON s.id = t.stop_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY t.departure_time ASC, t.arrival_time ASC
        """,
        tuple(params),
    )

    now = now_ist()
    now_sec = now.hour * 3600 + now.minute * 60 + now.second
    upcoming, earlier = [], []
    for row in rows:
        is_up = _to_seconds(row["departure_time"]) >= now_sec
        item = {
            "id": row["id"],
            "route_id": row["route_id"],
            "stop_id": row["stop_id"],
            "stop_name": row["stop_name"],
            "route_number": row["route_number"],
            "start_point": row["start_point"],
            "destination": row["destination"],
            "direction": row["direction"],
            "trip_label": row.get("trip_label") or "",
            "arrival_time": _format_time(row["arrival_time"]),
            "departure_time": _format_time(row["departure_time"]),
            "verification_status": row.get("verification_status") or "needs_verification",
            "is_upcoming": is_up,
        }
        (upcoming if is_up else earlier).append(item)

    return jsonify({
        "stop": stop,
        "current_time": now.strftime("%H:%M"),
        "timings": upcoming + earlier,
    })


# ---------------------------------------------------------------------------
# Public Journey Planner
# ---------------------------------------------------------------------------

@app.route("/api/suggest", methods=["GET"])
def suggest_route():
    from_raw = request.args.get("from")
    to_raw = request.args.get("to")
    if not from_raw or not to_raw:
        return jsonify({"error": "Both 'from' and 'to' stop IDs are required."}), 400

    from_id, err = _parse_int(from_raw, "from", 1)
    if err:
        return jsonify({"error": err}), 400
    to_id, err = _parse_int(to_raw, "to", 1)
    if err:
        return jsonify({"error": err}), 400
    if from_id == to_id:
        return jsonify({"error": "Boarding stop and destination cannot be the same."}), 400

    from_stop = query_one("SELECT * FROM bus_stops WHERE id = %s", (from_id,))
    to_stop = query_one("SELECT * FROM bus_stops WHERE id = %s", (to_id,))
    if not from_stop or not to_stop:
        return jsonify({"error": "One or both selected stops do not exist."}), 404

    matching_routes = query_all(
        """
        SELECT r.*, rs_from.sequence_no AS from_seq, rs_to.sequence_no AS to_seq
        FROM bus_routes r
        JOIN route_stop_sequence rs_from ON rs_from.route_id = r.id AND rs_from.stop_id = %s
        JOIN route_stop_sequence rs_to   ON rs_to.route_id = r.id   AND rs_to.stop_id = %s
        WHERE rs_from.sequence_no < rs_to.sequence_no AND r.is_active = 1
        ORDER BY (rs_to.sequence_no - rs_from.sequence_no) ASC
        """,
        (from_id, to_id),
    )

    if not matching_routes:
        reverse_route = query_one(
            """
            SELECT r.route_number, r.direction
            FROM bus_routes r
            JOIN route_stop_sequence rs_from ON rs_from.route_id = r.id AND rs_from.stop_id = %s
            JOIN route_stop_sequence rs_to   ON rs_to.route_id = r.id   AND rs_to.stop_id = %s
            WHERE rs_from.sequence_no > rs_to.sequence_no AND r.is_active = 1
            LIMIT 1
            """,
            (from_id, to_id),
        )
        return jsonify({
            "found": False,
            "opposite_direction": bool(reverse_route),
            "message": "No direct route available among supported Mysuru routes",
            "detail": (
                f"Destination '{to_stop['name']}' appears before '{from_stop['name']}' on Route {reverse_route['route_number']} ({reverse_route['direction']}). Try swapping stops."
                if reverse_route
                else f"No direct bus connects '{from_stop['name']}' to '{to_stop['name']}' among supported routes (119, 116, 62, 303, 201)."
            ),
            "from_stop": _serialize_stop(from_stop),
            "to_stop": _serialize_stop(to_stop),
        })

    def _build_option(route_row):
        rid = route_row["id"]
        seg_rows = query_all(
            """
            SELECT rss.sequence_no, rss.distance_from_prev_km,
                   s.id AS stop_id, s.name, s.name_kn, s.latitude, s.longitude, s.facilities
            FROM route_stop_sequence rss
            JOIN bus_stops s ON s.id = rss.stop_id
            WHERE rss.route_id = %s AND rss.sequence_no BETWEEN %s AND %s
            ORDER BY rss.sequence_no ASC
            """,
            (rid, route_row["from_seq"], route_row["to_seq"]),
        )
        has_all_dist = all(r["distance_from_prev_km"] is not None for r in seg_rows[1:]) and len(seg_rows) > 1
        dist_km = round(sum(float(r["distance_from_prev_km"]) for r in seg_rows[1:]), 2) if has_all_dist else None
        seg_stops = [
            {
                "stop_id": r["stop_id"],
                "name": r["name"],
                "name_kn": r.get("name_kn") or "",
                "latitude": float(r["latitude"]) if r["latitude"] is not None else None,
                "longitude": float(r["longitude"]) if r["longitude"] is not None else None,
                "facilities": r.get("facilities") or "Data not yet verified",
                "sequence_no": r["sequence_no"],
                "distance_from_prev_km": float(r["distance_from_prev_km"]) if r["distance_from_prev_km"] is not None else None,
            }
            for r in seg_rows
        ]
        intermediates = seg_stops[1:-1]

        from_t = query_all(
            "SELECT arrival_time, departure_time FROM bus_schedules WHERE route_id = %s AND stop_id = %s ORDER BY departure_time ASC",
            (rid, from_id),
        )
        to_t = query_all(
            "SELECT arrival_time, departure_time FROM bus_schedules WHERE route_id = %s AND stop_id = %s ORDER BY departure_time ASC",
            (rid, to_id),
        )
        now = now_ist()
        now_sec = now.hour * 3600 + now.minute * 60 + now.second

        travel_time_min = None
        travel_time_source = "unverified"
        if from_t and len(from_t) == len(to_t):
            durs = [
                (_to_seconds(ft["departure_time"]), round((_to_seconds(tt["arrival_time"]) - _to_seconds(ft["departure_time"])) / 60))
                for ft, tt in zip(from_t, to_t)
                if _to_seconds(tt["arrival_time"]) > _to_seconds(ft["departure_time"])
            ]
            if durs:
                up = [d for ds, d in durs if ds >= now_sec]
                travel_time_min = up[0] if up else durs[0][1]
                travel_time_source = "recorded"

        if travel_time_min is None and dist_km is not None:
            travel_time_min = max(1, round((dist_km / Config.AVG_BUS_SPEED_KMH) * 60.0 + len(intermediates) * Config.HALT_TIME_MIN))
            travel_time_source = "estimated"

        up_deps, earl_deps, up_trips, earl_trips = [], [], [], []
        for idx, ft in enumerate(from_t):
            dep_sec = _to_seconds(ft["departure_time"])
            is_up = dep_sec >= now_sec
            (up_deps if is_up else earl_deps).append({
                "departure_time": _format_time(ft["departure_time"]),
                "is_upcoming": is_up,
            })
            if idx < len(to_t) and _to_seconds(to_t[idx]["arrival_time"]) > dep_sec:
                tt = to_t[idx]
                dur_m = round((_to_seconds(tt["arrival_time"]) - dep_sec) / 60)
                to_arr_str = _format_time(tt["arrival_time"])
                to_dep_str = _format_time(tt["departure_time"])
            elif travel_time_min is not None:
                est_sec = (dep_sec + travel_time_min * 60) % 86400
                to_arr_str = f"{est_sec // 3600:02d}:{(est_sec % 3600) // 60:02d}"
                to_dep_str = to_arr_str
                dur_m = travel_time_min
            else:
                to_arr_str = to_dep_str = "Data not yet verified"
                dur_m = None
            (up_trips if is_up else earl_trips).append({
                "from_arrival": _format_time(ft["arrival_time"]),
                "from_departure": _format_time(ft["departure_time"]),
                "to_arrival": to_arr_str,
                "to_departure": to_dep_str,
                "duration_minutes": dur_m,
                "is_upcoming": is_up,
            })

        return {
            "route": _serialize_route(route_row),
            "intermediate_stops": intermediates,
            "stops": seg_stops,
            "distance_km": dist_km,
            "travel_time_minutes": travel_time_min,
            "travel_time_source": travel_time_source,
            "next_departures": up_deps[:5],
            "all_departures": up_deps + earl_deps,
            "trips": up_trips + earl_trips,
        }

    primary = _build_option(matching_routes[0])
    alternatives = [
        {"id": r["id"], "route_number": r["route_number"], "direction": r["direction"], "stops_count": r["to_seq"] - r["from_seq"] + 1}
        for r in matching_routes[1:]
    ]

    return jsonify({
        "found": True,
        "opposite_direction": False,
        "current_time": now_ist().strftime("%H:%M"),
        "from_stop": _serialize_stop(from_stop),
        "to_stop": _serialize_stop(to_stop),
        "alternatives": alternatives,
        **primary,
    })


# ---------------------------------------------------------------------------
# Intelligent Bus Assistant Endpoint (Rule-based NLP + DB, AI-ready)
# ---------------------------------------------------------------------------

@app.route("/api/assistant/query", methods=["POST"])
def assistant_query():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    message = (data.get("message") or "").strip()
    language = data.get("language")
    user_lat = data.get("lat")
    user_lon = data.get("lon")

    if user_lat is not None and user_lon is not None:
        user_lat, e1 = _parse_float(user_lat, "lat", -90.0, 90.0)
        user_lon, e2 = _parse_float(user_lon, "lon", -180.0, 180.0)
        if e1 or e2:
            user_lat = user_lon = None

    result = process_assistant_query(message, language=language, user_lat=user_lat, user_lon=user_lon)
    return jsonify(result)


# ---------------------------------------------------------------------------
# Genuine Live GPS Tracking & Isolated Simulated Demonstration Endpoints
# ---------------------------------------------------------------------------

@app.route("/api/tracking/live", methods=["GET"])
def tracking_live():
    route_number = (request.args.get("route_number") or "").strip() or None
    snapshot = get_live_tracking_snapshot(route_number=route_number)
    return jsonify(snapshot)


@app.route("/api/tracking/phone-demo", methods=["GET", "POST"])
def tracking_phone_demo():
    """
    GET: Return latest active Demo GPS (Phone Feed) positions per route (isolated from real_gps).
    POST: Accept phone GPS coordinates and save into `live_gps` (route_id, lat, lng, speed, updated_at)
          and `driver_demo_gps` in mysuru_transit.db.
    """
    if request.method == "POST":
        data, err_resp, code = _get_json_body()
        if err_resp:
            return err_resp, code
        result, err = record_phone_demo_gps(data)
        if err:
            return jsonify({"error": err}), 400
        return jsonify({
            "message": "Demo GPS (Phone Feed) fix saved.",
            "source_label": "Demo GPS (Phone Feed)",
            "record": result,
        }), 201

    route_number = (request.args.get("route_number") or request.args.get("route_id") or "").strip() or None
    snapshot = get_phone_demo_tracking_snapshot(route_number=route_number)
    return jsonify(snapshot)


@app.route("/api/driver-gps/update", methods=["POST"])
def driver_gps_update():
    """Receive a phone GPS coordinate fix for Demo GPS (Phone Feed) stored in driver_demo_gps."""
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    result, err = record_phone_demo_gps(data)
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"message": "Demo GPS (Phone Feed) fix saved.", "record": result}), 201


@app.route("/api/driver-gps/stop", methods=["POST"])
def driver_gps_stop():
    """Mark a route's active Phone GPS demo session as stopped."""
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    ok, info = stop_phone_demo_gps(data.get("route_number"))
    if not ok:
        return jsonify({"error": info}), 400
    return jsonify({"message": "Demo GPS (Phone Feed) stopped.", "deactivated_rows": info})


@app.route("/api/tracking/simulated", methods=["GET"])
def tracking_simulated():
    route_id_raw = request.args.get("route_id")
    if not route_id_raw:
        # Default to first active route that has schedule data
        row = query_one("SELECT DISTINCT route_id FROM bus_schedules ORDER BY route_id ASC LIMIT 1")
        if not row:
            return jsonify({
                "active": False,
                "is_simulated": True,
                "source_type": "simulated",
                "mode_label": "Simulated GPS – Demonstration Only",
                "message": "No timetable data available for simulation.",
            })
        route_id = row["route_id"]
    else:
        route_id, err = _parse_int(route_id_raw, "route_id", 1)
        if err:
            return jsonify({"error": err}), 400

    time_param = request.args.get("time")
    parsed_time = None
    if time_param:
        parsed_time, err = _parse_time_str(time_param, "time")
        if err:
            return jsonify({"error": err}), 400

    stop_id = None
    if request.args.get("stop_id"):
        stop_id, _ = _parse_int(request.args.get("stop_id"), "stop_id", 1)

    res, err = get_simulated_bus_position(route_id, time_param=parsed_time, stop_id=stop_id)
    if err:
        return jsonify({"error": err}), 404
    return jsonify(res)


@app.route("/api/simulation/record", methods=["POST"])
def simulation_record():
    """Save a simulated bus step strictly in `simulated_gps_locations` (tracking_mode='SIMULATED')."""
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    res, err = record_simulation_point(data)
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"message": "Simulated GPS point saved.", "record": res}), 201


@app.route("/api/simulation/latest", methods=["GET"])
def simulation_latest():
    route_id, _ = _parse_int(request.args.get("route_id"), "route_id", 1, allow_none=True)
    return jsonify(get_latest_simulation(route_id=route_id))


@app.route("/api/simulation/clear", methods=["POST"])
def simulation_clear():
    data = request.get_json(silent=True) or {}
    route_id, _ = _parse_int(data.get("route_id"), "route_id", 1, allow_none=True)
    cleared = clear_simulation(route_id=route_id)
    return jsonify({"message": "Simulated GPS session cleared.", "cleared_rows": cleared})


@app.route("/api/routes/<int:route_id>/bus-position", methods=["GET"])
def legacy_bus_position(route_id):
    """
    Backward-compatible endpoint. Explicitly labelled as simulated demonstration
    data — never presented as live GPS.
    """
    time_param = request.args.get("time")
    parsed_time = None
    if time_param:
        parsed_time, err = _parse_time_str(time_param, "time")
        if err:
            return jsonify({"error": err}), 400
    stop_id, _ = _parse_int(request.args.get("stop_id"), "stop_id", 1, allow_none=True)
    res, err = get_simulated_bus_position(route_id, time_param=parsed_time, stop_id=stop_id)
    if err:
        return jsonify({"error": err}), 404
    return jsonify(res)


@app.route("/api/gps/update", methods=["POST"])
@gps_auth_required
def ingest_gps_update():
    """
    Receive a real GPS update from an authorised GPS device or telematics API.
    Protected by X-GPS-API-Key header or authenticated admin session.
    """
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    result, err = record_gps_update(data)
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"message": "GPS update recorded.", "record": result}), 201


@app.route("/api/gps/bulk", methods=["POST"])
@gps_auth_required
def ingest_gps_bulk():
    """Batch GPS ingestion endpoint for authorised fleet providers."""
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    updates = data.get("updates")
    if not isinstance(updates, list) or not updates:
        return jsonify({"error": "'updates' must be a non-empty list of GPS fixes."}), 400

    recorded, errors = [], []
    for idx, item in enumerate(updates):
        if not isinstance(item, dict):
            errors.append({"index": idx, "error": "Entry must be a JSON object."})
            continue
        res, err = record_gps_update(item)
        if err:
            errors.append({"index": idx, "error": err})
        else:
            recorded.append(res)

    return jsonify({
        "recorded_count": len(recorded),
        "error_count": len(errors),
        "recorded": recorded,
        "errors": errors,
    }), 201 if recorded else 400


# ---------------------------------------------------------------------------
# Passenger User Authentication (strictly separate from Admin RBAC)
# ---------------------------------------------------------------------------

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.route("/api/auth/register", methods=["POST"])
def user_register():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    name = (data.get("name") or "").strip()[:120]
    email = (data.get("email") or "").strip().lower()[:160]
    password = data.get("password") or ""
    preferred_language = (data.get("preferred_language") or "en").strip().lower()
    if preferred_language not in ("en", "kn"):
        preferred_language = "en"

    if len(name) < 2:
        return jsonify({"error": "Please enter your full name (at least 2 characters)."}), 400
    if not email or not EMAIL_PATTERN.match(email):
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400

    existing = query_one("SELECT id FROM users WHERE email = %s", (email,))
    if existing:
        return jsonify({"error": "An account with this email already exists. Please sign in instead."}), 409

    pw_hash = generate_password_hash(password, method="pbkdf2:sha256")
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    try:
        new_id, _ = execute_write(
            "INSERT INTO users (name, email, password_hash, preferred_language, last_login_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            (name, email, pw_hash, preferred_language, now_str),
        )
    except DuplicateRecordError:
        return jsonify({"error": "An account with this email already exists."}), 409

    # Note: NEVER sets session["admin_id"] — passengers strictly stay role="passenger"
    session["user_id"] = new_id
    session["user_name"] = name
    session["user_email"] = email
    session["user_role"] = "passenger"
    session["user_lang"] = preferred_language

    return jsonify({
        "message": "Account created successfully.",
        "redirect_url": "/",
        "role": "passenger",
        "user": {
            "id": new_id,
            "name": name,
            "email": email,
            "preferred_language": preferred_language,
            "role": "passenger",
        },
    }), 201


@app.route("/api/auth/login", methods=["POST"])
def user_login():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    email = (data.get("email") or "").strip().lower()[:160]
    password = data.get("password") or ""
    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    user = query_one(
        "SELECT id, name, email, password_hash, preferred_language FROM users WHERE email = %s",
        (email,),
    )
    if not user or not user.get("password_hash") or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    execute_write("UPDATE users SET last_login_at = %s WHERE id = %s", (now_str, user["id"]))

    # Passenger session only — never grants admin privileges
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    session["user_email"] = user["email"]
    session["user_role"] = "passenger"
    session["user_lang"] = user.get("preferred_language") or "en"

    return jsonify({
        "message": "Sign in successful.",
        "redirect_url": "/",
        "role": "passenger",
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "preferred_language": session["user_lang"],
            "role": "passenger",
        },
    })


@app.route("/api/auth/logout", methods=["POST"])
def user_logout():
    for key in ("user_id", "user_name", "user_email", "user_role", "user_lang"):
        session.pop(key, None)
    return jsonify({"message": "Signed out successfully."})


@app.route("/api/auth/me", methods=["GET"])
def user_me():
    uid = session.get("user_id")
    if not uid:
        return jsonify({"authenticated": False})
    user = query_one("SELECT id, name, email, preferred_language, created_at FROM users WHERE id = %s", (uid,))
    if not user:
        for key in ("user_id", "user_name", "user_email", "user_role", "user_lang"):
            session.pop(key, None)
        return jsonify({"authenticated": False})
    return jsonify({
        "authenticated": True,
        "role": "passenger",
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "preferred_language": user.get("preferred_language") or "en",
            "created_at": user.get("created_at"),
            "role": "passenger",
        },
    })


@app.route("/api/auth/preferences", methods=["PUT"])
def user_update_preferences():
    uid = session.get("user_id")
    if not uid:
        return jsonify({"error": "Passenger sign in required."}), 401
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    lang = (data.get("preferred_language") or "en").strip().lower()
    if lang not in ("en", "kn"):
        return jsonify({"error": "preferred_language must be 'en' or 'kn'."}), 400
    execute_write("UPDATE users SET preferred_language = %s WHERE id = %s", (lang, uid))
    session["user_lang"] = lang
    return jsonify({"message": "Preferences saved.", "preferred_language": lang})


# ---------------------------------------------------------------------------
# Admin Authentication & Role-Based Access Control (RBAC)
# ---------------------------------------------------------------------------

@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    user = query_one(
        "SELECT id, username, password_hash, role, full_name FROM admin_users WHERE username = %s",
        (username,),
    )
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid username or password."}), 401

    session["admin_id"] = user["id"]
    session["admin_username"] = user["username"]
    session["admin_role"] = user.get("role") or "admin"
    session["admin_full_name"] = user.get("full_name") or user["username"]

    execute_write(
        "UPDATE admin_users SET last_login_at = %s WHERE id = %s",
        (datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), user["id"]),
    )

    return jsonify({
        "message": "Login successful.",
        "username": user["username"],
        "role": session["admin_role"],
        "full_name": session["admin_full_name"],
        "redirect_url": "/admin/dashboard",
    })


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return jsonify({"message": "Logged out successfully."})


@app.route("/api/admin/me", methods=["GET"])
def admin_me():
    if session.get("admin_id"):
        return jsonify({
            "authenticated": True,
            "username": session.get("admin_username"),
            "role": session.get("admin_role", "admin"),
            "full_name": session.get("admin_full_name", session.get("admin_username")),
        })
    return jsonify({"authenticated": False})


@app.route("/api/admin/overview", methods=["GET"])
@admin_required(("superadmin", "admin", "operator"))
def admin_overview():
    """Live database statistics for the Bus Admin Dashboard Overview tab."""
    routes_rows = query_all(
        """
        SELECT r.id, r.route_number, r.direction, r.start_point, r.destination,
               r.verification_status, r.is_active, r.verified_at, r.verified_by,
               (SELECT COUNT(*) FROM route_stop_sequence rss WHERE rss.route_id = r.id) AS stop_count,
               (SELECT COUNT(*) FROM bus_schedules bs WHERE bs.route_id = r.id) AS schedule_count,
               (SELECT COUNT(*) FROM buses b WHERE b.route_id = r.id AND b.is_active = 1) AS bus_count
        FROM bus_routes r
        ORDER BY r.route_number ASC, r.direction ASC
        """
    )
    status_counts = {"verified": 0, "partially_verified": 0, "needs_verification": 0, "unverified": 0}
    active_routes = 0
    for r in routes_rows:
        if r.get("is_active"):
            active_routes += 1
        st = r.get("verification_status") or "needs_verification"
        status_counts[st] = status_counts.get(st, 0) + 1

    stops_tot = query_one("SELECT COUNT(*) AS cnt FROM bus_stops")
    stops_ver = query_one("SELECT COUNT(*) AS cnt FROM bus_stops WHERE verification_status = 'verified'")
    sched_tot = query_one("SELECT COUNT(*) AS cnt FROM bus_schedules")
    buses_tot = query_one("SELECT COUNT(*) AS cnt FROM buses")
    buses_act = query_one("SELECT COUNT(*) AS cnt FROM buses WHERE is_active = 1")
    users_tot = query_one("SELECT COUNT(*) AS cnt FROM users")
    gps_hist_tot = query_one("SELECT COUNT(*) AS cnt FROM gps_locations")
    sim_tot = query_one("SELECT COUNT(*) AS cnt FROM simulated_gps_locations")

    sub_rows = query_all("SELECT status, COUNT(*) AS cnt FROM route_submissions GROUP BY status")
    sub_counts = {"pending": 0, "approved": 0, "rejected": 0}
    for sr in sub_rows:
        if sr.get("status") in sub_counts:
            sub_counts[sr["status"]] = int(sr["cnt"])

    tracking = get_live_tracking_snapshot()

    return jsonify({
        "routes_total": len(routes_rows),
        "routes_active": active_routes,
        "routes_verified": status_counts["verified"],
        "routes_partially_verified": status_counts["partially_verified"],
        "routes_needs_verification": status_counts["needs_verification"],
        "routes_unverified": status_counts["unverified"],
        "stops_total": stops_tot["cnt"] if stops_tot else 0,
        "stops_verified": stops_ver["cnt"] if stops_ver else 0,
        "schedules_total": sched_tot["cnt"] if sched_tot else 0,
        "buses_total": buses_tot["cnt"] if buses_tot else 0,
        "buses_active": buses_act["cnt"] if buses_act else 0,
        "users_total": users_tot["cnt"] if users_tot else 0,
        "gps_overall_status": tracking["overall_status"],
        "gps_active_buses": tracking["active_buses"],
        "gps_stale_buses": tracking["stale_buses"],
        "gps_unavailable_buses": tracking["unavailable_buses"],
        "gps_history_total": gps_hist_tot["cnt"] if gps_hist_tot else 0,
        "simulated_rows_total": sim_tot["cnt"] if sim_tot else 0,
        "submissions_pending": sub_counts["pending"],
        "submissions_approved": sub_counts["approved"],
        "submissions_rejected": sub_counts["rejected"],
        "submissions_total": sum(sub_counts.values()),
        "route_breakdown": routes_rows,
    })


# --- Public & Admin: User-Submitted Route Information ---

ALLOWED_SUBMISSION_TYPES = ("new_stop", "timing_update", "route_correction", "fare_update", "general")
ALLOWED_SUBMISSION_STATUSES = ("pending", "approved", "rejected")


@app.route("/api/route-submissions", methods=["POST"])
def create_route_submission():
    """Allow passengers to submit route/stop/timing corrections for admin verification."""
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code

    route_number = (data.get("route_number") or "").strip()[:30]
    if not route_number:
        return jsonify({"error": "Please select or enter a route number."}), 400
    sub_type = (data.get("submission_type") or "general").strip().lower()
    if sub_type not in ALLOWED_SUBMISSION_TYPES:
        return jsonify({"error": "Invalid submission_type."}), 400
    details = (data.get("details") or "").strip()[:1000]
    if len(details) < 5:
        return jsonify({"error": "Please provide details (at least 5 characters)."}), 400

    default_name = session.get("user_name") or "Anonymous Passenger"
    default_contact = session.get("user_email") or ""
    submitter_name = (data.get("submitter_name") or default_name).strip()[:120] or default_name
    submitter_contact = (data.get("submitter_contact") or default_contact).strip()[:120]
    stop_name = (data.get("stop_name") or "").strip()[:150]

    new_id, _ = execute_write(
        """
        INSERT INTO route_submissions
          (route_number, submitter_name, submitter_contact, stop_name, submission_type, details, status)
        VALUES (%s, %s, %s, %s, %s, %s, 'pending')
        """,
        (route_number, submitter_name, submitter_contact, stop_name, sub_type, details),
    )
    return jsonify({
        "message": "Thank you! Your report has been submitted for Bus Admin review (not yet published).",
        "submission_id": new_id,
        "status": "pending",
    }), 201


@app.route("/api/admin/submissions", methods=["GET"])
@admin_required(("superadmin", "admin", "operator"))
def admin_list_submissions():
    status_filter = (request.args.get("status") or "").strip().lower()
    if status_filter and status_filter in ALLOWED_SUBMISSION_STATUSES:
        rows = query_all(
            "SELECT * FROM route_submissions WHERE status = %s ORDER BY created_at DESC, id DESC LIMIT 200",
            (status_filter,),
        )
    else:
        rows = query_all("SELECT * FROM route_submissions ORDER BY created_at DESC, id DESC LIMIT 200")
    return jsonify({"submissions": rows})


@app.route("/api/admin/submissions/<int:sub_id>", methods=["PUT"])
@admin_required(("superadmin", "admin"))
def admin_review_submission(sub_id):
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    if not query_one("SELECT id FROM route_submissions WHERE id = %s", (sub_id,)):
        return jsonify({"error": "Submission not found."}), 404

    new_status = (data.get("status") or "").strip().lower()
    if new_status not in ALLOWED_SUBMISSION_STATUSES:
        return jsonify({"error": "Status must be pending, approved, or rejected."}), 400
    admin_note = (data.get("admin_note") or "").strip()[:400]
    reviewed_by = session.get("admin_username") or "admin"
    reviewed_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    execute_write(
        """
        UPDATE route_submissions
        SET status = %s, admin_note = %s, reviewed_by = %s, reviewed_at = %s
        WHERE id = %s
        """,
        (new_status, admin_note, reviewed_by, reviewed_at, sub_id),
    )
    row = query_one("SELECT * FROM route_submissions WHERE id = %s", (sub_id,))
    return jsonify({"message": f"Submission marked as {new_status}.", "submission": row})


@app.route("/api/admin/submissions/<int:sub_id>", methods=["DELETE"])
@admin_required(("superadmin", "admin"))
def admin_delete_submission(sub_id):
    _, rowcount = execute_write("DELETE FROM route_submissions WHERE id = %s", (sub_id,))
    if rowcount == 0:
        return jsonify({"error": "Submission not found."}), 404
    return jsonify({"message": "Submission deleted."})


# --- Admin: Stops CRUD ---

def _validate_stop_payload(data):
    name = (data.get("name") or "").strip()
    if not name or len(name) > 150:
        return None, "Stop 'name' is required (max 150 characters)."
    name_kn = (data.get("name_kn") or "").strip()[:180] or None
    lat, err = _parse_float(data.get("latitude"), "latitude", -90.0, 90.0, allow_none=True)
    if err:
        return None, err
    lon, err = _parse_float(data.get("longitude"), "longitude", -180.0, 180.0, allow_none=True)
    if err:
        return None, err
    facilities = (data.get("facilities") or "").strip()
    if len(facilities) > 500:
        return None, "'facilities' must be at most 500 characters."
    v_status = (data.get("verification_status") or "needs_verification").strip()
    if v_status not in VALID_VERIFICATION:
        v_status = "needs_verification"
    source_note = (data.get("source_note") or "").strip()[:300]
    return (
        name,
        name_kn,
        round(lat, 6) if lat is not None else None,
        round(lon, 6) if lon is not None else None,
        facilities,
        v_status,
        source_note,
    ), None


@app.route("/api/admin/stops", methods=["POST"])
@admin_required(("superadmin", "admin"))
def admin_create_stop():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_stop_payload(data)
    if err:
        return jsonify({"error": err}), 400
    new_id, _ = execute_write(
        "INSERT INTO bus_stops (name, name_kn, latitude, longitude, facilities, verification_status, source_note) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        parsed,
    )
    row = query_one("SELECT * FROM bus_stops WHERE id = %s", (new_id,))
    return jsonify({"message": "Stop created.", "stop": _serialize_stop(row)}), 201


@app.route("/api/admin/stops/<int:stop_id>", methods=["PUT"])
@admin_required(("superadmin", "admin"))
def admin_update_stop(stop_id):
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_stop_payload(data)
    if err:
        return jsonify({"error": err}), 400
    if not query_one("SELECT id FROM bus_stops WHERE id = %s", (stop_id,)):
        return jsonify({"error": "Stop not found."}), 404
    execute_write(
        "UPDATE bus_stops SET name=%s, name_kn=%s, latitude=%s, longitude=%s, "
        "facilities=%s, verification_status=%s, source_note=%s WHERE id=%s",
        (*parsed, stop_id),
    )
    row = query_one("SELECT * FROM bus_stops WHERE id = %s", (stop_id,))
    return jsonify({"message": "Stop updated.", "stop": _serialize_stop(row)})


@app.route("/api/admin/stops/<int:stop_id>", methods=["DELETE"])
@admin_required(("superadmin", "admin"))
def admin_delete_stop(stop_id):
    _, rowcount = execute_write("DELETE FROM bus_stops WHERE id = %s", (stop_id,))
    if rowcount == 0:
        return jsonify({"error": "Stop not found."}), 404
    return jsonify({"message": "Stop deleted."})


# --- Admin: Routes CRUD ---

def _validate_route_payload(data):
    route_number = (data.get("route_number") or "").strip()
    start_point = (data.get("start_point") or "").strip()
    destination = (data.get("destination") or "").strip()
    direction = (data.get("direction") or "Outbound").strip()
    if not route_number or len(route_number) > 30:
        return None, "'route_number' is required (max 30 characters)."
    if not start_point or len(start_point) > 150:
        return None, "'start_point' is required (max 150 characters)."
    if not destination or len(destination) > 150:
        return None, "'destination' is required (max 150 characters)."
    platform_info = (data.get("platform_info") or "").strip()[:100]
    operating_hours = (data.get("operating_hours") or "").strip()[:120]
    frequency_info = (data.get("frequency_info") or "").strip()[:120]
    fare_info = (data.get("fare_info") or "").strip()[:120]
    v_status = (data.get("verification_status") or "needs_verification").strip()
    if v_status not in VALID_VERIFICATION:
        v_status = "needs_verification"
    source_note = (data.get("source_note") or "").strip()[:400]
    is_active = 1 if data.get("is_active", True) else 0
    return (
        route_number, start_point, destination, direction,
        platform_info, operating_hours, frequency_info, fare_info,
        v_status, source_note, is_active,
    ), None


@app.route("/api/admin/routes", methods=["POST"])
@admin_required(("superadmin", "admin"))
def admin_create_route():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_route_payload(data)
    if err:
        return jsonify({"error": err}), 400
    new_id, _ = execute_write(
        "INSERT INTO bus_routes (route_number, start_point, destination, direction, "
        "platform_info, operating_hours, frequency_info, fare_info, verification_status, source_note, is_active) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        parsed,
    )
    row = query_one("SELECT * FROM bus_routes WHERE id = %s", (new_id,))
    return jsonify({"message": "Route created.", "route": _serialize_route(row)}), 201


@app.route("/api/admin/routes/<int:route_id>", methods=["PUT"])
@admin_required(("superadmin", "admin"))
def admin_update_route(route_id):
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_route_payload(data)
    if err:
        return jsonify({"error": err}), 400
    if not query_one("SELECT id FROM bus_routes WHERE id = %s", (route_id,)):
        return jsonify({"error": "Route not found."}), 404
    verified_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if parsed[8] in ("verified", "partially_verified") else None
    verified_by = session.get("admin_username") if verified_at else None
    execute_write(
        "UPDATE bus_routes SET route_number=%s, start_point=%s, destination=%s, direction=%s, "
        "platform_info=%s, operating_hours=%s, frequency_info=%s, fare_info=%s, "
        "verification_status=%s, source_note=%s, is_active=%s, verified_at=%s, verified_by=%s WHERE id=%s",
        (*parsed, verified_at, verified_by, route_id),
    )
    row = query_one("SELECT * FROM bus_routes WHERE id = %s", (route_id,))
    return jsonify({"message": "Route updated.", "route": _serialize_route(row)})


@app.route("/api/admin/routes/<int:route_id>", methods=["DELETE"])
@admin_required(("superadmin", "admin"))
def admin_delete_route(route_id):
    _, rowcount = execute_write("DELETE FROM bus_routes WHERE id = %s", (route_id,))
    if rowcount == 0:
        return jsonify({"error": "Route not found."}), 404
    return jsonify({"message": "Route deleted."})


# --- Admin: Route Stop Sequence CRUD ---

def _validate_route_stop_payload(data):
    route_id, err = _parse_int(data.get("route_id"), "route_id", 1)
    if err:
        return None, err
    stop_id, err = _parse_int(data.get("stop_id"), "stop_id", 1)
    if err:
        return None, err
    sequence_no, err = _parse_int(data.get("sequence_no"), "sequence_no", 1)
    if err:
        return None, err
    dist, err = _parse_float(data.get("distance_from_prev_km"), "distance_from_prev_km", 0.0, 500.0, allow_none=True)
    if err:
        return None, err
    if not query_one("SELECT id FROM bus_routes WHERE id = %s", (route_id,)):
        return None, "Referenced route does not exist."
    if not query_one("SELECT id FROM bus_stops WHERE id = %s", (stop_id,)):
        return None, "Referenced stop does not exist."
    return (route_id, stop_id, sequence_no, round(dist, 2) if dist is not None else None), None


@app.route("/api/admin/route-stops", methods=["POST"])
@admin_required(("superadmin", "admin"))
def admin_create_route_stop():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_route_stop_payload(data)
    if err:
        return jsonify({"error": err}), 400
    new_id, _ = execute_write(
        "INSERT INTO route_stop_sequence (route_id, stop_id, sequence_no, distance_from_prev_km) "
        "VALUES (%s, %s, %s, %s)",
        parsed,
    )
    return jsonify({"message": "Route stop sequence added.", "id": new_id}), 201


@app.route("/api/admin/route-stops/<int:rs_id>", methods=["PUT"])
@admin_required(("superadmin", "admin"))
def admin_update_route_stop(rs_id):
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_route_stop_payload(data)
    if err:
        return jsonify({"error": err}), 400
    if not query_one("SELECT id FROM route_stop_sequence WHERE id = %s", (rs_id,)):
        return jsonify({"error": "Route-stop entry not found."}), 404
    execute_write(
        "UPDATE route_stop_sequence SET route_id=%s, stop_id=%s, sequence_no=%s, distance_from_prev_km=%s WHERE id=%s",
        (*parsed, rs_id),
    )
    return jsonify({"message": "Route stop sequence updated."})


@app.route("/api/admin/route-stops/<int:rs_id>", methods=["DELETE"])
@admin_required(("superadmin", "admin"))
def admin_delete_route_stop(rs_id):
    _, rowcount = execute_write("DELETE FROM route_stop_sequence WHERE id = %s", (rs_id,))
    if rowcount == 0:
        return jsonify({"error": "Route-stop entry not found."}), 404
    return jsonify({"message": "Route stop removed."})


# --- Admin: Schedules / Timings CRUD ---

def _validate_timing_payload(data):
    route_id, err = _parse_int(data.get("route_id"), "route_id", 1)
    if err:
        return None, err
    stop_id, err = _parse_int(data.get("stop_id"), "stop_id", 1)
    if err:
        return None, err
    arr_str, err = _parse_time_str(data.get("arrival_time"), "arrival_time")
    if err:
        return None, err
    dep_str, err = _parse_time_str(data.get("departure_time"), "departure_time")
    if err:
        return None, err
    if _to_seconds(dep_str) < _to_seconds(arr_str):
        return None, "'departure_time' cannot be earlier than 'arrival_time'."
    if not query_one("SELECT id FROM bus_routes WHERE id = %s", (route_id,)):
        return None, "Referenced route does not exist."
    if not query_one("SELECT id FROM bus_stops WHERE id = %s", (stop_id,)):
        return None, "Referenced stop does not exist."
    trip_label = (data.get("trip_label") or "").strip()[:40]
    v_status = (data.get("verification_status") or "verified").strip()
    if v_status not in VALID_VERIFICATION:
        v_status = "needs_verification"
    return (route_id, stop_id, arr_str, dep_str, trip_label, v_status), None


@app.route("/api/admin/timings", methods=["POST"])
@admin_required(("superadmin", "admin"))
def admin_create_timing():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_timing_payload(data)
    if err:
        return jsonify({"error": err}), 400
    new_id, _ = execute_write(
        "INSERT INTO bus_schedules (route_id, stop_id, arrival_time, departure_time, trip_label, verification_status) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        parsed,
    )
    return jsonify({"message": "Schedule timing created.", "id": new_id}), 201


@app.route("/api/admin/timings/<int:timing_id>", methods=["PUT"])
@admin_required(("superadmin", "admin"))
def admin_update_timing(timing_id):
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    parsed, err = _validate_timing_payload(data)
    if err:
        return jsonify({"error": err}), 400
    if not query_one("SELECT id FROM bus_schedules WHERE id = %s", (timing_id,)):
        return jsonify({"error": "Schedule timing not found."}), 404
    execute_write(
        "UPDATE bus_schedules SET route_id=%s, stop_id=%s, arrival_time=%s, departure_time=%s, "
        "trip_label=%s, verification_status=%s WHERE id=%s",
        (*parsed, timing_id),
    )
    return jsonify({"message": "Schedule timing updated."})


@app.route("/api/admin/timings/<int:timing_id>", methods=["DELETE"])
@admin_required(("superadmin", "admin"))
def admin_delete_timing(timing_id):
    _, rowcount = execute_write("DELETE FROM bus_schedules WHERE id = %s", (timing_id,))
    if rowcount == 0:
        return jsonify({"error": "Schedule timing not found."}), 404
    return jsonify({"message": "Schedule timing deleted."})


# --- Admin: Fleet (Buses) & GPS Tracking Inspection ---

@app.route("/api/admin/buses", methods=["GET"])
@admin_required(("superadmin", "admin", "operator"))
def admin_list_buses():
    rows = query_all(
        """
        SELECT b.id, b.bus_number, b.route_id, b.vehicle_type, b.gps_device_id,
               b.device_token_hash, b.gps_enabled, b.is_active, b.notes, b.created_at,
               r.route_number, r.direction,
               ts.last_latitude, ts.last_longitude, ts.last_speed_kmh,
               ts.last_updated_at, ts.source_type, ts.signal_status, ts.status_message
        FROM buses b
        LEFT JOIN bus_routes r ON r.id = b.route_id
        LEFT JOIN tracking_status ts ON ts.bus_id = b.id
        ORDER BY b.bus_number ASC
        """
    )
    safe_rows = []
    for r in rows:
        item = {k: v for k, v in r.items() if k != "device_token_hash"}
        item["has_device_token"] = bool(r.get("device_token_hash"))
        safe_rows.append(item)
    return jsonify({"buses": safe_rows})


@app.route("/api/admin/buses/<int:bus_id>/device-token", methods=["POST"])
@admin_required(("superadmin", "admin"))
def admin_generate_device_token(bus_id):
    """Generate/rotate a secure per-bus device token (shown ONCE; stored hashed)."""
    bus = query_one("SELECT id, bus_number FROM buses WHERE id = %s", (bus_id,))
    if not bus:
        return jsonify({"error": "Bus not found."}), 404
    raw_token = secrets.token_urlsafe(18)
    token_hash = generate_password_hash(raw_token)
    execute_write("UPDATE buses SET device_token_hash = %s WHERE id = %s", (token_hash, bus_id))
    return jsonify({
        "message": "Device token generated. Copy and save it now — it will not be shown again.",
        "bus_id": bus_id,
        "bus_number": bus["bus_number"],
        "device_token": raw_token,
    })


@app.route("/api/admin/gps/upload", methods=["POST"])
@admin_required(("superadmin", "admin"))
def admin_upload_gps_file():
    """
    Upload CSV, JSON, or GPX historical GPS tracking files.
    Always classified as Historical Tracking / Playback (never Live GPS).
    """
    if "file" not in request.files:
        return jsonify({"error": "No file attached (expected form field 'file')."}), 400
    f = request.files["file"]
    filename = (f.filename or "").strip()
    if not filename:
        return jsonify({"error": "Filename is required."}), 400

    bus_id, err = _parse_int(request.form.get("bus_id"), "bus_id", 1, allow_none=True)
    if err:
        return jsonify({"error": err}), 400
    route_id, err = _parse_int(request.form.get("route_id"), "route_id", 1, allow_none=True)
    if err:
        return jsonify({"error": err}), 400

    raw_bytes = f.read()
    if not raw_bytes:
        return jsonify({"error": "Uploaded file is empty."}), 400

    summary, err = process_gps_upload(
        raw_bytes,
        filename,
        bus_id=bus_id,
        route_id=route_id,
        uploaded_by=session.get("admin_username", "admin"),
    )
    if err:
        return jsonify({"error": err}), 400

    return jsonify({"message": "Historical GPS upload processed.", **summary}), 201


@app.route("/api/admin/gps-playback", methods=["GET"])
@admin_required(("superadmin", "admin", "operator"))
def admin_gps_playback():
    """Return historical GPS coordinates chronologically for map playback."""
    bus_id, err = _parse_int(request.args.get("bus_id"), "bus_id", 1)
    if err:
        return jsonify({"error": err}), 400
    date_str = (request.args.get("date") or "").strip() or None
    if date_str and not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        return jsonify({"error": "'date' must be in YYYY-MM-DD format."}), 400

    res, err = get_historical_playback(bus_id, date_str=date_str)
    if err:
        return jsonify({"error": err}), 404
    return jsonify(res)


@app.route("/api/admin/buses", methods=["POST"])
@admin_required(("superadmin", "admin"))
def admin_create_bus():
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    bus_number = (data.get("bus_number") or "").strip()[:40]
    if not bus_number:
        return jsonify({"error": "'bus_number' is required."}), 400
    route_id, err = _parse_int(data.get("route_id"), "route_id", 1, allow_none=True)
    if err:
        return jsonify({"error": err}), 400
    if route_id and not query_one("SELECT id FROM bus_routes WHERE id = %s", (route_id,)):
        return jsonify({"error": "Referenced route does not exist."}), 400
    vehicle_type = (data.get("vehicle_type") or "City Ordinary").strip()[:60]
    gps_device_id = (data.get("gps_device_id") or "").strip()[:80] or None
    gps_enabled = 1 if data.get("gps_enabled") else 0
    is_active = 1 if data.get("is_active", True) else 0
    notes = (data.get("notes") or "").strip()[:255]

    new_id, _ = execute_write(
        "INSERT INTO buses (bus_number, route_id, vehicle_type, gps_device_id, gps_enabled, is_active, notes) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (bus_number, route_id, vehicle_type, gps_device_id, gps_enabled, is_active, notes),
    )
    execute_write(
        "INSERT INTO tracking_status (bus_id, route_id, source_type, signal_status, status_message) "
        "VALUES (%s, %s, 'none', 'unavailable', 'Live GPS unavailable — no authorised GPS signal received')",
        (new_id, route_id),
    )
    row = query_one("SELECT * FROM buses WHERE id = %s", (new_id,))
    return jsonify({"message": "Bus registered.", "bus": row}), 201


@app.route("/api/admin/buses/<int:bus_id>", methods=["PUT"])
@admin_required(("superadmin", "admin"))
def admin_update_bus(bus_id):
    data, err_resp, code = _get_json_body()
    if err_resp:
        return err_resp, code
    if not query_one("SELECT id FROM buses WHERE id = %s", (bus_id,)):
        return jsonify({"error": "Bus not found."}), 404
    bus_number = (data.get("bus_number") or "").strip()[:40]
    if not bus_number:
        return jsonify({"error": "'bus_number' is required."}), 400
    route_id, err = _parse_int(data.get("route_id"), "route_id", 1, allow_none=True)
    if err:
        return jsonify({"error": err}), 400
    if route_id and not query_one("SELECT id FROM bus_routes WHERE id = %s", (route_id,)):
        return jsonify({"error": "Referenced route does not exist."}), 400
    vehicle_type = (data.get("vehicle_type") or "City Ordinary").strip()[:60]
    gps_device_id = (data.get("gps_device_id") or "").strip()[:80] or None
    gps_enabled = 1 if data.get("gps_enabled") else 0
    is_active = 1 if data.get("is_active", True) else 0
    notes = (data.get("notes") or "").strip()[:255]

    execute_write(
        "UPDATE buses SET bus_number=%s, route_id=%s, vehicle_type=%s, gps_device_id=%s, "
        "gps_enabled=%s, is_active=%s, notes=%s WHERE id=%s",
        (bus_number, route_id, vehicle_type, gps_device_id, gps_enabled, is_active, notes, bus_id),
    )
    execute_write("UPDATE tracking_status SET route_id=%s WHERE bus_id=%s", (route_id, bus_id))
    return jsonify({"message": "Bus updated."})


@app.route("/api/admin/buses/<int:bus_id>", methods=["DELETE"])
@admin_required(("superadmin", "admin"))
def admin_delete_bus(bus_id):
    _, rowcount = execute_write("DELETE FROM buses WHERE id = %s", (bus_id,))
    if rowcount == 0:
        return jsonify({"error": "Bus not found."}), 404
    return jsonify({"message": "Bus deleted."})


@app.route("/api/admin/gps-history", methods=["GET"])
@admin_required(("superadmin", "admin", "operator"))
def admin_gps_history():
    bus_id, _ = _parse_int(request.args.get("bus_id"), "bus_id", 1, allow_none=True)
    limit = min(_parse_int(request.args.get("limit", 30), "limit", 1)[0] or 30, 100)
    if bus_id:
        rows = query_all(
            """
            SELECT g.*, b.bus_number, r.route_number
            FROM gps_locations g
            JOIN buses b ON b.id = g.bus_id
            LEFT JOIN bus_routes r ON r.id = g.route_id
            WHERE g.bus_id = %s
            ORDER BY g.recorded_at DESC
            LIMIT %s
            """,
            (bus_id, limit),
        )
    else:
        rows = query_all(
            """
            SELECT g.*, b.bus_number, r.route_number
            FROM gps_locations g
            JOIN buses b ON b.id = g.bus_id
            LEFT JOIN bus_routes r ON r.id = g.route_id
            ORDER BY g.recorded_at DESC
            LIMIT %s
            """,
            (limit,),
        )
    return jsonify({"history": rows})


if __name__ == "__main__":
    app.run(host=Config.HOST, port=Config.PORT, debug=Config.DEBUG)
