"""
Real GPS-Based Bus Tracking Service for MYSURU TRANSIT.

Strict Integrity Policy:
- NEVER fabricates live GPS coordinates or moves markers randomly as "live".
- Only records with source_type = 'real_gps' received via authorised hardware
  or API feed appear as live tracking data.
- Signal freshness:
    * active      : real GPS fix updated within GPS_ACTIVE_THRESHOLD_SEC (default 120s)
    * stale       : real GPS fix older than active threshold but <= GPS_STALE_THRESHOLD_SEC (default 600s)
    * unavailable : no real GPS fix yet, or older than stale threshold
- Demonstration mode is isolated in get_simulated_bus_position() and always
  explicitly labelled "Simulated GPS – Demonstration Only".
"""

from datetime import datetime, timedelta, timezone
import math
import re

from config import Config
from db import execute_write, query_all, query_one

IST = timezone(timedelta(hours=5, minutes=30))


class GPSProviderAdapter:
    """
    Future-ready integration hook for an authorised external GPS / telematics feed
    (e.g., KSRTC Mysuru AVL API, GTFS-Realtime, or commercial fleet tracker).

    Subclass this adapter and implement `fetch_latest_fixes()` to plug in a live
    provider without redesigning Flask routes or the frontend.
    """

    def __init__(self, name="No authorised GPS feed connected", endpoint=""):
        self.name = name
        self.endpoint = endpoint

    def is_configured(self):
        return bool(Config.GPS_PROVIDER_ENABLED and self.endpoint)

    def fetch_latest_fixes(self):
        """
        Return a list of dicts:
          [{ "bus_number": "...", "gps_device_id": "...", "latitude": 12.3,
             "longitude": 76.6, "speed_kmh": 24.5, "heading_deg": 180.0,
             "recorded_at": "2026-12-25T13:00:00+05:30" }]
        """
        return []


def get_active_gps_provider():
    return GPSProviderAdapter(
        name=Config.GPS_PROVIDER_NAME,
        endpoint=Config.GPS_PROVIDER_ENDPOINT,
    )


def now_utc_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def now_ist():
    return datetime.now(IST)


def format_ist_iso(dt):
    if dt is None:
        return None
    if isinstance(dt, str):
        parsed = parse_timestamp(dt)
        if not parsed:
            return dt
        dt = parsed
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def parse_timestamp(value):
    """Parse ISO-8601 or MySQL/SQLite datetime strings into naive UTC datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.fromisoformat(text) if fmt is None else datetime.strptime(text, fmt)
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt
        except ValueError:
            continue
    return None


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def classify_signal(last_updated_dt, source_type):
    """Determine signal health strictly from timestamp freshness and source."""
    if source_type == "simulated":
        return "simulated", "Simulated GPS – Demonstration Only"
    if source_type != "real_gps" or last_updated_dt is None:
        return "unavailable", "Live GPS unavailable"

    parsed = parse_timestamp(last_updated_dt)
    if parsed is None:
        return "unavailable", "Live GPS unavailable (invalid timestamp)"

    age_sec = max(0, (now_utc_naive() - parsed).total_seconds())
    if age_sec <= Config.GPS_ACTIVE_THRESHOLD_SEC:
        return "active", f"Active GPS signal ({int(age_sec)}s ago)"
    if age_sec <= Config.GPS_STALE_THRESHOLD_SEC:
        mins = max(1, round(age_sec / 60))
        return "stale", f"GPS signal stale (last update {mins} min ago)"
    mins = round(age_sec / 60)
    return "unavailable", f"Live GPS unavailable (signal lost {mins} min ago)"


def find_nearest_stop_and_eta(route_id, lat, lon, speed_kmh, signal_status):
    """
    Calculate nearest route stop and ETA ONLY when signal is active, route stops
    have coordinates, and usable speed information exists.
    """
    if not route_id or lat is None or lon is None:
        return None

    stops = query_all(
        """
        SELECT rss.sequence_no, s.id AS stop_id, s.name, s.latitude, s.longitude
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s AND s.latitude IS NOT NULL AND s.longitude IS NOT NULL
        ORDER BY rss.sequence_no ASC
        """,
        (route_id,),
    )
    if not stops:
        return None

    nearest_idx = 0
    nearest_dist = float("inf")
    for idx, st in enumerate(stops):
        d = haversine_km(lat, lon, float(st["latitude"]), float(st["longitude"]))
        if d < nearest_dist:
            nearest_dist = d
            nearest_idx = idx

    current_stop = stops[nearest_idx]
    next_stop = stops[nearest_idx + 1] if nearest_idx + 1 < len(stops) else None

    eta_minutes = None
    eta_note = "ETA unavailable — requires active GPS signal and speed data"
    if signal_status == "active" and next_stop:
        dist_next = haversine_km(lat, lon, float(next_stop["latitude"]), float(next_stop["longitude"]))
        usable_speed = float(speed_kmh) if speed_kmh is not None and float(speed_kmh) >= 5.0 else None
        if usable_speed is not None:
            eta_minutes = max(1, round((dist_next / usable_speed) * 60.0))
            eta_note = f"Calculated from live GPS speed ({usable_speed:.1f} km/h)"
        else:
            eta_note = "ETA unavailable — GPS speed not supplied or bus stationary"
    elif signal_status == "active" and not next_stop:
        eta_note = "Bus is near route terminus"

    return {
        "nearest_stop_id": current_stop["stop_id"],
        "nearest_stop_name": current_stop["name"],
        "distance_to_nearest_km": round(nearest_dist, 2),
        "next_stop_name": next_stop["name"] if next_stop else None,
        "eta_to_next_stop_min": eta_minutes,
        "eta_note": eta_note,
    }


def record_gps_update(payload, force_source_type=None, uploaded_by=None):
    """
    Persist a GPS location update from an authorised GPS device, driver session, or feed.
    Fixes & guarantees:
    - Safe integer validation (no HTTP 500 on malformed IDs).
    - Rejects unacquired (0, 0) fixes and out-of-range coordinates.
    - Rejects timestamps > GPS_MAX_FUTURE_SKEW_SEC in the future.
    - Archives delayed out-of-order fixes in `gps_locations` WITHOUT overwriting
      a newer `tracking_status` position.
    - Strictly prevents `historical` or `simulated` fixes from overwriting a live
      `real_gps` position in `tracking_status`.
    """
    bus_id_raw = payload.get("bus_id")
    bus_number = str(payload.get("bus_number") or "").strip()
    device_id = str(payload.get("gps_device_id") or "").strip()

    bus = None
    if bus_id_raw is not None and str(bus_id_raw).strip() != "":
        try:
            bus_id_int = int(bus_id_raw)
        except (TypeError, ValueError):
            return None, "'bus_id' must be a valid integer."
        bus = query_one("SELECT * FROM buses WHERE id = %s", (bus_id_int,))
    elif device_id:
        bus = query_one("SELECT * FROM buses WHERE gps_device_id = %s", (device_id,))
    elif bus_number:
        bus = query_one("SELECT * FROM buses WHERE bus_number = %s", (bus_number,))

    if not bus:
        return None, "Registered bus not found for supplied bus_id, bus_number, or gps_device_id."

    # Validate coordinates strictly (accept lat/lng aliases too)
    raw_lat = payload.get("latitude") if payload.get("latitude") is not None else payload.get("lat")
    raw_lon = (
        payload.get("longitude")
        if payload.get("longitude") is not None
        else (payload.get("lon") if payload.get("lon") is not None else payload.get("lng"))
    )
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        return None, "'latitude' and 'longitude' must be valid numeric coordinates."
    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        return None, "'latitude' and 'longitude' must be finite numbers."
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None, "Coordinates out of valid range (lat -90..90, lon -180..180)."
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return None, "Unacquired GPS fix (0, 0) rejected."

    # Optional speed & heading (accept speed alias)
    speed_kmh = None
    raw_speed = payload.get("speed_kmh") if payload.get("speed_kmh") is not None else payload.get("speed")
    if raw_speed is not None and str(raw_speed).strip() != "":
        try:
            speed_kmh = round(float(raw_speed), 2)
        except (TypeError, ValueError):
            return None, "'speed_kmh' must be a valid number."
        if speed_kmh < 0 or speed_kmh > 140:
            return None, "'speed_kmh' must be between 0 and 140."

    heading_deg = None
    raw_heading = payload.get("heading_deg") if payload.get("heading_deg") is not None else payload.get("heading")
    if raw_heading is not None and str(raw_heading).strip() != "":
        try:
            heading_deg = round(float(raw_heading), 2) % 360.0
        except (TypeError, ValueError):
            return None, "'heading_deg' must be a valid number."

    accuracy_m = None
    raw_acc = payload.get("accuracy_m") if payload.get("accuracy_m") is not None else payload.get("accuracy")
    if raw_acc is not None and str(raw_acc).strip() != "":
        try:
            accuracy_m = round(float(raw_acc), 1)
            if accuracy_m < 0 or accuracy_m > 50000:
                accuracy_m = None
        except (TypeError, ValueError):
            return None, "'accuracy_m' must be a valid number."

    # Route override if supplied and valid
    route_id = bus.get("route_id")
    route_id_raw = payload.get("route_id")
    if route_id_raw is not None and str(route_id_raw).strip() != "":
        try:
            route_id_int = int(route_id_raw)
        except (TypeError, ValueError):
            return None, "'route_id' must be a valid integer."
        route_row = query_one("SELECT id FROM bus_routes WHERE id = %s", (route_id_int,))
        if not route_row:
            return None, "Referenced route_id does not exist."
        route_id = route_row["id"]
    elif payload.get("route_number"):
        rn = str(payload["route_number"]).strip()
        direction = (payload.get("direction") or "Outbound").strip()
        route_row = query_one(
            "SELECT id FROM bus_routes WHERE route_number = %s AND direction = %s",
            (rn, direction),
        )
        if not route_row:
            route_row = query_one("SELECT id FROM bus_routes WHERE route_number = %s LIMIT 1", (rn,))
        if route_row:
            route_id = route_row["id"]

    # Strict timestamp parsing & future-skew rejection
    raw_ts = payload.get("timestamp") or payload.get("recorded_at")
    if raw_ts is not None and str(raw_ts).strip() != "":
        recorded_dt = parse_timestamp(raw_ts)
        if recorded_dt is None:
            return None, "'timestamp' must be a valid ISO-8601 or YYYY-MM-DD HH:MM:SS datetime."
        if (recorded_dt - now_utc_naive()).total_seconds() > Config.GPS_MAX_FUTURE_SKEW_SEC:
            return None, "'timestamp' cannot be significantly in the future."
    else:
        recorded_dt = now_utc_naive()

    recorded_str = recorded_dt.strftime("%Y-%m-%d %H:%M:%S")

    # Strict source_type validation (never silently fall back to real_gps!)
    if force_source_type:
        source_type = force_source_type
    else:
        raw_src = str(payload.get("source_type") or "real_gps").strip().lower()
        if raw_src not in ("real_gps", "historical", "simulated"):
            return None, "'source_type' must be 'real_gps', 'historical', or 'simulated'."
        source_type = raw_src

    is_historical = 1 if source_type == "historical" else 0
    tracking_mode = "SIMULATED" if source_type == "simulated" else "REAL"
    provider_name = str(payload.get("provider_name") or Config.GPS_PROVIDER_NAME or "Authorised GPS API")[:100]

    # Insert historical record (always archived for audit & playback)
    loc_id, _ = execute_write(
        """
        INSERT INTO gps_locations
          (bus_id, route_id, latitude, longitude, accuracy_m, speed_kmh, heading_deg,
           tracking_mode, source_type, is_historical, provider_name, uploaded_by, recorded_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            bus["id"], route_id, round(lat, 6), round(lon, 6),
            accuracy_m, speed_kmh, heading_deg, tracking_mode, source_type, is_historical,
            provider_name, uploaded_by, recorded_str,
        ),
    )

    sig_status, sig_msg = classify_signal(recorded_dt, source_type)
    status_updated = False
    out_of_order = False

    # ONLY update live `tracking_status` for real_gps fixes that are NOT older than existing fix
    if source_type == "real_gps":
        existing_ts = query_one(
            "SELECT bus_id, source_type, last_updated_at FROM tracking_status WHERE bus_id = %s",
            (bus["id"],),
        )
        if existing_ts:
            prev_dt = parse_timestamp(existing_ts.get("last_updated_at"))
            if existing_ts.get("source_type") == "real_gps" and prev_dt and recorded_dt < prev_dt:
                # Out-of-order delayed fix: preserved in history, NOT allowed to overwrite newer live position!
                out_of_order = True
            else:
                execute_write(
                    """
                    UPDATE tracking_status
                    SET route_id = %s, last_latitude = %s, last_longitude = %s,
                        last_accuracy_m = %s, last_speed_kmh = %s, last_heading_deg = %s,
                        last_updated_at = %s, tracking_mode = 'REAL',
                        source_type = 'real_gps', signal_status = %s, status_message = %s
                    WHERE bus_id = %s
                    """,
                    (route_id, round(lat, 6), round(lon, 6), accuracy_m, speed_kmh, heading_deg,
                     recorded_str, sig_status, sig_msg, bus["id"]),
                )
                status_updated = True
        else:
            execute_write(
                """
                INSERT INTO tracking_status
                  (bus_id, route_id, last_latitude, last_longitude, last_accuracy_m,
                   last_speed_kmh, last_heading_deg, last_updated_at, tracking_mode,
                   source_type, signal_status, status_message)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'REAL', 'real_gps', %s, %s)
                """,
                (bus["id"], route_id, round(lat, 6), round(lon, 6), accuracy_m, speed_kmh,
                 heading_deg, recorded_str, sig_status, sig_msg),
            )
            status_updated = True

        if not bus.get("gps_enabled"):
            execute_write("UPDATE buses SET gps_enabled = 1 WHERE id = %s", (bus["id"],))

    return {
        "location_id": loc_id,
        "bus_id": bus["id"],
        "bus_number": bus["bus_number"],
        "route_id": route_id,
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "accuracy_m": accuracy_m,
        "speed_kmh": speed_kmh,
        "heading_deg": heading_deg,
        "tracking_mode": tracking_mode,
        "source_type": source_type,
        "is_historical": bool(is_historical),
        "signal_status": "historical" if is_historical else sig_status,
        "status_label": "HISTORICAL" if is_historical else ("LIVE" if sig_status == "active" else ("STALE" if sig_status == "stale" else "OFFLINE")),
        "status_updated": status_updated,
        "out_of_order": out_of_order,
        "status_message": "Archived as out-of-order delayed fix (newer live position kept)." if out_of_order else sig_msg,
        "recorded_at": format_ist_iso(recorded_dt),
    }, None


def get_live_tracking_snapshot(route_number=None):
    """
    Return honest live tracking state for all registered Mysuru buses.
    NEVER substitutes simulated coordinates for missing real GPS feeds.
    """
    params = []
    where = "WHERE b.is_active = 1"
    if route_number:
        where += " AND r.route_number = %s"
        params.append(str(route_number).strip())

    rows = query_all(
        f"""
        SELECT b.id AS bus_id, b.bus_number, b.vehicle_type, b.gps_device_id,
               b.device_token_hash, b.gps_enabled, b.notes,
               COALESCE(ts.route_id, b.route_id) AS route_id,
               r.route_number, r.start_point, r.destination, r.direction,
               ts.last_latitude, ts.last_longitude, ts.last_accuracy_m, ts.last_speed_kmh,
               ts.last_heading_deg, ts.last_updated_at, ts.source_type
        FROM buses b
        LEFT JOIN tracking_status ts ON ts.bus_id = b.id
        LEFT JOIN bus_routes r ON r.id = COALESCE(ts.route_id, b.route_id)
        {where}
        ORDER BY r.route_number ASC, b.bus_number ASC
        """,
        tuple(params),
    )

    provider = get_active_gps_provider()
    vehicles = []
    active_count = 0
    stale_count = 0
    configured_devices_count = 0

    for row in rows:
        raw_source = row.get("source_type") or "none"
        # Live endpoint NEVER displays simulated coordinates as live!
        if raw_source == "real_gps":
            sig_status, sig_msg = classify_signal(row.get("last_updated_at"), "real_gps")
            lat = float(row["last_latitude"]) if row.get("last_latitude") is not None else None
            lon = float(row["last_longitude"]) if row.get("last_longitude") is not None else None
            acc = float(row["last_accuracy_m"]) if row.get("last_accuracy_m") is not None else None
            speed = float(row["last_speed_kmh"]) if row.get("last_speed_kmh") is not None else None
            heading = float(row["last_heading_deg"]) if row.get("last_heading_deg") is not None else None
            last_upd = format_ist_iso(row.get("last_updated_at"))
        else:
            sig_status = "unavailable"
            sig_msg = "Live GPS unavailable — no authorised GPS signal received"
            lat = lon = acc = speed = heading = last_upd = None

        has_device = bool(row.get("gps_device_id") or row.get("device_token_hash"))
        if has_device:
            configured_devices_count += 1

        if sig_status == "active":
            active_count += 1
        elif sig_status == "stale":
            stale_count += 1

        location_meta = None
        if lat is not None and lon is not None and sig_status in ("active", "stale"):
            location_meta = find_nearest_stop_and_eta(row.get("route_id"), lat, lon, speed, sig_status)

        if sig_status == "active":
            status_label = "LIVE"
        elif sig_status == "stale":
            status_label = "STALE"
        elif has_device or provider.is_configured():
            status_label = "OFFLINE"
        else:
            status_label = "UNCONFIGURED"
        route_name = "Chamundi Betta / Chamundi Hill" if str(row.get("route_number")) == "201" else f"{row.get('start_point') or ''} – {row.get('destination') or ''}".strip(" –")

        vehicles.append({
            "bus_id": row["bus_id"],
            "bus_number": row["bus_number"],
            "vehicle_type": row["vehicle_type"],
            "gps_enabled": bool(row["gps_enabled"]),
            "has_device_configured": has_device,
            "route_id": row["route_id"],
            "route_number": row["route_number"] or "Unassigned",
            "route_name": route_name,
            "direction": row["direction"] or "",
            "start_point": row["start_point"] or "",
            "destination": row["destination"] or "",
            "latitude": lat,
            "longitude": lon,
            "accuracy_m": acc,
            "speed_kmh": speed,
            "heading_deg": heading,
            "last_updated": last_upd,
            "tracking_mode": "REAL",
            "source_type": "real_gps" if raw_source == "real_gps" else "none",
            "signal_status": sig_status,
            "status_label": status_label,
            "status_message": sig_msg,
            "location_context": location_meta,
            "notes": row.get("notes") or "",
        })

    has_ingest_key = bool((Config.GPS_INGEST_API_KEY or "").strip())
    is_system_configured = provider.is_configured() or configured_devices_count > 0 or has_ingest_key

    missing_config = []
    if not provider.is_configured():
        missing_config.append("GPS_PROVIDER_ENABLED=true and GPS_PROVIDER_ENDPOINT not configured")
    if not has_ingest_key:
        missing_config.append("GPS_INGEST_API_KEY not set in environment")
    if configured_devices_count == 0:
        missing_config.append("No registered bus has a GPS device ID or driver device token yet (set in Admin -> Fleet & Buses)")

    if active_count > 0:
        overall_status = "LIVE"
        summary_msg = f"Receiving live authenticated GPS signals for {active_count} active bus(es)."
    elif stale_count > 0:
        overall_status = "STALE"
        summary_msg = f"{stale_count} bus(es) have stale GPS signals (no fix within {Config.GPS_ACTIVE_THRESHOLD_SEC}s)."
    elif is_system_configured:
        overall_status = "OFFLINE"
        summary_msg = "GPS devices/API are configured, but no bus is currently transmitting live coordinates."
    else:
        overall_status = "UNCONFIGURED"
        summary_msg = "No real GPS provider, API key, or bus device token is configured yet."

    live_available = active_count > 0 or stale_count > 0
    return {
        "mode": "real_gps",
        "overall_status": overall_status,
        "live_gps_available": live_available,
        "provider_configured": provider.is_configured(),
        "provider_name": provider.name,
        "ingest_key_configured": has_ingest_key,
        "configured_devices_count": configured_devices_count,
        "missing_config": missing_config,
        "active_buses": active_count,
        "stale_buses": stale_count,
        "unavailable_buses": len(vehicles) - active_count - stale_count,
        "total_registered_buses": len(vehicles),
        "checked_at": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "active_threshold_sec": Config.GPS_ACTIVE_THRESHOLD_SEC,
        "stale_threshold_sec": Config.GPS_STALE_THRESHOLD_SEC,
        "summary_message": summary_msg,
        "buses": vehicles,
    }


def _to_seconds(value):
    if isinstance(value, timedelta):
        return int(value.total_seconds()) % 86400
    if isinstance(value, str) and ":" in value:
        parts = value.split(":")
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + (int(parts[2]) if len(parts) > 2 else 0)
    return 0


def _fmt_hhmm(value):
    sec = _to_seconds(value)
    h, rem = divmod(sec, 3600)
    return f"{h:02d}:{rem // 60:02d}"


def get_simulated_bus_position(route_id, time_param=None, stop_id=None):
    """
    ISOLATED DEMONSTRATION ONLY endpoint.
    Estimates a bus's schedule-interpolated position from stored timetable data.
    Always explicitly tagged source_type='simulated' and labelled:
      "Simulated GPS – Demonstration Only"
    """
    route = query_one(
        "SELECT id, route_number, start_point, destination, direction FROM bus_routes WHERE id = %s",
        (route_id,),
    )
    if not route:
        return None, "Route not found."

    if time_param:
        check_sec = _to_seconds(time_param)
        check_str = time_param[:5]
    else:
        now = now_ist()
        check_sec = now.hour * 3600 + now.minute * 60 + now.second
        check_str = now.strftime("%H:%M")

    rows = query_all(
        """
        SELECT t.stop_id, t.arrival_time, t.departure_time,
               rss.sequence_no, s.name, s.latitude, s.longitude
        FROM bus_schedules t
        JOIN route_stop_sequence rss ON rss.route_id = t.route_id AND rss.stop_id = t.stop_id
        JOIN bus_stops s ON s.id = t.stop_id
        WHERE t.route_id = %s AND s.latitude IS NOT NULL AND s.longitude IS NOT NULL
        ORDER BY t.arrival_time ASC, rss.sequence_no ASC
        """,
        (route_id,),
    )

    trips = []
    cur = []
    seen = set()
    last_seq = 0
    for r in rows:
        seq = r["sequence_no"]
        if cur and (seq <= last_seq or r["stop_id"] in seen):
            if len(cur) >= 2:
                trips.append(cur)
            cur = []
            seen = set()
        cur.append({
            "stop_id": r["stop_id"],
            "name": r["name"],
            "sequence_no": seq,
            "latitude": float(r["latitude"]),
            "longitude": float(r["longitude"]),
            "arr_sec": _to_seconds(r["arrival_time"]),
            "dep_sec": _to_seconds(r["departure_time"]),
            "arr_str": _fmt_hhmm(r["arrival_time"]),
            "dep_str": _fmt_hhmm(r["departure_time"]),
        })
        seen.add(r["stop_id"])
        last_seq = seq
    if len(cur) >= 2:
        trips.append(cur)

    if not trips:
        return {
            "active": False,
            "is_simulated": True,
            "source_type": "simulated",
            "mode_label": "Simulated GPS – Demonstration Only",
            "checked_time": check_str,
            "route": route,
            "sample_demo_time": None,
            "message": f"Data not yet verified — no scheduled timetable trips are stored for Route {route['route_number']} ({route['direction']}) yet.",
        }, None

    mid_sec = (trips[0][0]["dep_sec"] + trips[0][-1]["arr_sec"]) // 2
    sample_demo_time = f"{mid_sec // 3600:02d}:{(mid_sec % 3600) // 60:02d}"

    for trip in trips:
        start_sec = trip[0]["dep_sec"]
        end_sec = max(trip[-1]["arr_sec"], trip[-1]["dep_sec"])
        if start_sec <= check_sec <= end_sec:
            lat, lon = trip[0]["latitude"], trip[0]["longitude"]
            status, cur_stop, nxt_stop = "At Stop", trip[0]["name"], trip[1]["name"]
            for idx, sp in enumerate(trip):
                if sp["arr_sec"] <= check_sec <= sp["dep_sec"]:
                    lat, lon = sp["latitude"], sp["longitude"]
                    status, cur_stop = "At Stop", sp["name"]
                    nxt_stop = trip[idx + 1]["name"] if idx + 1 < len(trip) else None
                    break
                if idx + 1 < len(trip) and sp["dep_sec"] < check_sec < trip[idx + 1]["arr_sec"]:
                    nxt = trip[idx + 1]
                    frac = (check_sec - sp["dep_sec"]) / max(1, nxt["arr_sec"] - sp["dep_sec"])
                    lat = sp["latitude"] + (nxt["latitude"] - sp["latitude"]) * frac
                    lon = sp["longitude"] + (nxt["longitude"] - sp["longitude"]) * frac
                    status, cur_stop, nxt_stop = "In Transit", sp["name"], nxt["name"]
                    break

            progress_pct = round(((check_sec - start_sec) / max(1, end_sec - start_sec)) * 100)
            selected_info = None
            if stop_id:
                match = next((p for p in trip if p["stop_id"] == stop_id), None)
                if match:
                    eta_m = round((match["arr_sec"] - check_sec) / 60) if match["arr_sec"] >= check_sec else None
                    selected_info = {
                        "stop_id": match["stop_id"],
                        "stop_name": match["name"],
                        "arrival_time": match["arr_str"],
                        "departure_time": match["dep_str"],
                        "eta_minutes": eta_m,
                    }

            return {
                "active": True,
                "is_simulated": True,
                "source_type": "simulated",
                "mode_label": "Simulated GPS – Demonstration Only",
                "checked_time": check_str,
                "route": route,
                "status": status,
                "current_stop": cur_stop,
                "next_stop": nxt_stop,
                "latitude": round(lat, 6),
                "longitude": round(lon, 6),
                "progress_pct": progress_pct,
                "trip_start": trip[0]["dep_str"],
                "trip_end": trip[-1]["arr_str"],
                "selected_stop_timing": selected_info,
                "sample_demo_time": sample_demo_time,
                "note": "Simulated GPS – Demonstration Only. Estimated from timetable interpolation, NOT real GPS coordinates.",
            }, None

    upcoming = [t for t in trips if t[0]["dep_sec"] > check_sec]
    nxt_trip = upcoming[0] if upcoming else trips[0]
    return {
        "active": False,
        "is_simulated": True,
        "source_type": "simulated",
        "mode_label": "Simulated GPS – Demonstration Only",
        "checked_time": check_str,
        "route": route,
        "next_departure": nxt_trip[0]["dep_str"],
        "sample_demo_time": sample_demo_time,
        "message": f"No simulated trip scheduled at {check_str}. Next timetable departure: {nxt_trip[0]['dep_str']}.",
    }, None


# ---------------------------------------------------------------------------
# Phone-as-GPS Demonstration Feed (isolated from official real_gps records)
# ---------------------------------------------------------------------------

PHONE_DEMO_LABEL = "Demo GPS (Phone Feed)"
PHONE_DEMO_ACTIVE_SEC = 30
PHONE_DEMO_STALE_SEC = 60


def _normalize_route_number(value):
    """Normalize route identifiers like '119', 'Route 119', 'route-119' -> '119'."""
    text = str(value or "").strip()
    if not text:
        return ""
    m = re.search(r"(\d+)", text)
    if m and m.group(1) in Config.SUPPORTED_ROUTE_NUMBERS:
        return m.group(1)
    return text


def record_phone_demo_gps(payload):
    """
    Save a phone GPS coordinate fix into both `live_gps` (route_id, lat, lng, speed, updated_at)
    and `driver_demo_gps` for live demo display.
    Strictly isolated from `gps_locations` / `tracking_status` so it never breaks
    the real KSRTC/hardware GPS integrity policy.
    """
    route_number = _normalize_route_number(payload.get("route_number") or payload.get("route_id"))
    if route_number not in Config.SUPPORTED_ROUTE_NUMBERS:
        allowed = ", ".join(Config.SUPPORTED_ROUTE_NUMBERS)
        return None, f"'route_id' / 'route_number' must be one of the supported Mysuru routes: {allowed}."

    direction = (payload.get("direction") or "Outbound").strip()
    if direction not in ("Outbound", "Inbound"):
        direction = "Outbound"

    bus_label = (payload.get("bus_label") or f"PHONE-DEMO-{route_number}").strip()[:60]

    raw_lat = payload.get("latitude") if payload.get("latitude") is not None else payload.get("lat")
    raw_lon = payload.get("longitude") if payload.get("longitude") is not None else payload.get("lng")
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        return None, "'lat'/'latitude' and 'lng'/'longitude' must be valid numeric coordinates."
    if math.isnan(lat) or math.isnan(lon) or not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None, "Coordinates out of valid range (lat -90..90, lng -180..180)."

    raw_speed = payload.get("speed_kmh") if payload.get("speed_kmh") is not None else payload.get("speed")
    speed_kmh = None
    if raw_speed is not None and raw_speed != "":
        try:
            speed_kmh = round(max(0.0, min(140.0, float(raw_speed))), 2)
        except (TypeError, ValueError):
            speed_kmh = None

    heading_deg = None
    if payload.get("heading_deg") is not None and payload.get("heading_deg") != "":
        try:
            heading_deg = round(float(payload["heading_deg"]) % 360.0, 2)
        except (TypeError, ValueError):
            heading_deg = None

    accuracy_m = None
    if payload.get("accuracy_m") is not None and payload.get("accuracy_m") != "":
        try:
            accuracy_m = round(max(0.0, float(payload["accuracy_m"])), 1)
        except (TypeError, ValueError):
            accuracy_m = None

    recorded_dt = now_utc_naive()
    recorded_str = recorded_dt.strftime("%Y-%m-%d %H:%M:%S")

    # Save in requested live_gps table (route_id, lat, lng, speed, updated_at)
    live_gps_id, _ = execute_write(
        """
        INSERT INTO live_gps (route_id, lat, lng, speed, updated_at)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (route_number, round(lat, 6), round(lon, 6), speed_kmh, recorded_str),
    )

    # Also keep metadata row in driver_demo_gps for active/stopped session tracking
    row_id, _ = execute_write(
        """
        INSERT INTO driver_demo_gps
          (route_number, direction, bus_label, latitude, longitude,
           speed_kmh, heading_deg, accuracy_m, source_label, is_active, recorded_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s)
        """,
        (
            route_number,
            direction,
            bus_label,
            round(lat, 6),
            round(lon, 6),
            speed_kmh,
            heading_deg,
            accuracy_m,
            PHONE_DEMO_LABEL,
            recorded_str,
        ),
    )

    return {
        "id": row_id,
        "live_gps_id": live_gps_id,
        "route_id": route_number,
        "route_number": route_number,
        "direction": direction,
        "bus_label": bus_label,
        "lat": round(lat, 6),
        "lng": round(lon, 6),
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "speed": speed_kmh,
        "speed_kmh": speed_kmh,
        "heading_deg": heading_deg,
        "accuracy_m": accuracy_m,
        "source_label": PHONE_DEMO_LABEL,
        "is_phone_demo": True,
        "updated_at": format_ist_iso(recorded_dt),
        "recorded_at": format_ist_iso(recorded_dt),
    }, None


def stop_phone_demo_gps(route_number):
    """Deactivate the latest active Phone GPS demo feed for a route."""
    rn = _normalize_route_number(route_number)
    if rn not in Config.SUPPORTED_ROUTE_NUMBERS:
        return False, "Invalid route number."
    _, count = execute_write(
        "UPDATE driver_demo_gps SET is_active = 0 WHERE route_number = %s AND is_active = 1",
        (rn,),
    )
    return True, count


def get_phone_demo_tracking_snapshot(route_number=None):
    """
    Return the latest active/stale Demo GPS (Phone Feed) position per route.
    Matches both '119' and 'Route 119' consistently and reads from both
    `driver_demo_gps` and `live_gps`. Never mixed into `real_gps` counts.
    """
    filter_rn = _normalize_route_number(route_number) if route_number else None
    rows = query_all(
        """
        SELECT id, route_number, direction, bus_label, latitude, longitude,
               speed_kmh, heading_deg, accuracy_m, source_label, recorded_at
        FROM driver_demo_gps
        WHERE is_active = 1
        ORDER BY id DESC
        """
    )

    latest_by_route = {}
    now_dt = now_utc_naive()

    def _consider(rn_raw, rec_id, direction, bus_label, lat_v, lon_v, speed_v, heading_v, acc_v, ts_raw):
        rn = _normalize_route_number(rn_raw)
        if not rn or (filter_rn and rn != filter_rn):
            return
        parsed = parse_timestamp(ts_raw)
        if not parsed:
            return
        age_sec = max(0, (now_dt - parsed).total_seconds())
        if age_sec > PHONE_DEMO_STALE_SEC:
            return
        prev = latest_by_route.get(rn)
        if prev and prev["_parsed_dt"] >= parsed:
            return
        sig_status = "active" if age_sec <= PHONE_DEMO_ACTIVE_SEC else "stale"
        route_row = query_one(
            "SELECT id, start_point, destination FROM bus_routes WHERE route_number = %s AND direction = %s LIMIT 1",
            (rn, direction or "Outbound"),
        )
        loc_meta = None
        if route_row:
            loc_meta = find_nearest_stop_and_eta(
                route_row["id"],
                float(lat_v),
                float(lon_v),
                speed_v,
                "active" if sig_status == "active" else "stale",
            )
        latest_by_route[rn] = {
            "_parsed_dt": parsed,
            "id": rec_id,
            "route_id": rn,
            "route_number": rn,
            "direction": direction or "Outbound",
            "bus_label": bus_label or f"PHONE-DEMO-{rn}",
            "lat": float(lat_v),
            "lng": float(lon_v),
            "latitude": float(lat_v),
            "longitude": float(lon_v),
            "speed": float(speed_v) if speed_v is not None else None,
            "speed_kmh": float(speed_v) if speed_v is not None else None,
            "heading_deg": float(heading_v) if heading_v is not None else None,
            "accuracy_m": float(acc_v) if acc_v is not None else None,
            "source_label": PHONE_DEMO_LABEL,
            "is_phone_demo": True,
            "signal_status": sig_status,
            "age_seconds": int(age_sec),
            "updated_at": format_ist_iso(parsed),
            "last_updated": format_ist_iso(parsed),
            "location_context": loc_meta,
        }

    for row in rows:
        _consider(
            row["route_number"], row["id"], row.get("direction"),
            row.get("bus_label"), row["latitude"], row["longitude"],
            row.get("speed_kmh"), row.get("heading_deg"),
            row.get("accuracy_m"), row.get("recorded_at"),
        )

    # Also inspect `live_gps` directly so rows written straight to `live_gps` show up
    # (skipping stopped routes if no newer row exists in live_gps)
    stopped_rows = query_all(
        "SELECT route_number, MAX(recorded_at) AS stopped_at FROM driver_demo_gps WHERE is_active = 0 GROUP BY route_number"
    )
    stopped_map = {
        _normalize_route_number(r["route_number"]): parse_timestamp(r["stopped_at"])
        for r in stopped_rows if r.get("stopped_at")
    }
    lg_rows = query_all(
        "SELECT id, route_id, lat, lng, speed, updated_at FROM live_gps ORDER BY id DESC LIMIT 100"
    )
    for row in lg_rows:
        rn = _normalize_route_number(row["route_id"])
        ts = parse_timestamp(row.get("updated_at"))
        if rn in stopped_map and stopped_map[rn] and ts and ts <= stopped_map[rn]:
            continue
        _consider(
            rn, row["id"], "Outbound", f"PHONE-DEMO-{rn}",
            row["lat"], row["lng"], row.get("speed"), None, None, row.get("updated_at"),
        )

    feeds = []
    for item in latest_by_route.values():
        item.pop("_parsed_dt", None)
        feeds.append(item)
    feeds.sort(key=lambda item: item["route_number"])
    return {
        "mode": "phone_demo",
        "source_label": PHONE_DEMO_LABEL,
        "is_phone_demo": True,
        "active_feeds": len([f for f in feeds if f["signal_status"] == "active"]),
        "total_feeds": len(feeds),
        "checked_at": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "feeds": feeds,
    }


def get_historical_playback(bus_id, date_str=None):
    """
    Return chronological historical GPS points for playback (NEVER treated as live GPS).
    Filters by YYYY-MM-DD when `date_str` is provided.
    """
    bus = query_one(
        """
        SELECT b.id, b.bus_number, b.route_id, r.route_number, r.start_point, r.destination, r.direction
        FROM buses b
        LEFT JOIN bus_routes r ON r.id = b.route_id
        WHERE b.id = %s
        """,
        (int(bus_id),),
    )
    if not bus:
        return None, "Bus not found."

    if date_str:
        # Match UTC date prefix cleanly on both MySQL & SQLite
        rows = query_all(
            """
            SELECT id, route_id, latitude, longitude, speed_kmh, heading_deg,
                   source_type, is_historical, provider_name, uploaded_by, recorded_at
            FROM gps_locations
            WHERE bus_id = %s AND recorded_at LIKE %s
            ORDER BY recorded_at ASC, id ASC
            """,
            (int(bus_id), f"{date_str.strip()}%"),
        )
    else:
        rows = query_all(
            """
            SELECT id, route_id, latitude, longitude, speed_kmh, heading_deg,
                   source_type, is_historical, provider_name, uploaded_by, recorded_at
            FROM gps_locations
            WHERE bus_id = %s
            ORDER BY recorded_at ASC, id ASC
            LIMIT 2000
            """,
            (int(bus_id),),
        )

    points = [
        {
            "id": r["id"],
            "latitude": float(r["latitude"]),
            "longitude": float(r["longitude"]),
            "speed_kmh": float(r["speed_kmh"]) if r.get("speed_kmh") is not None else None,
            "heading_deg": float(r["heading_deg"]) if r.get("heading_deg") is not None else None,
            "source_type": r["source_type"],
            "is_historical": bool(r.get("is_historical", 0)),
            "provider_name": r.get("provider_name") or "",
            "recorded_at": format_ist_iso(r["recorded_at"]),
            "recorded_at_raw": str(r["recorded_at"]),
        }
        for r in rows
    ]

    dates_rows = query_all(
        """
        SELECT DISTINCT substr(recorded_at, 1, 10) AS dt
        FROM gps_locations
        WHERE bus_id = %s
        ORDER BY dt DESC
        LIMIT 60
        """,
        (int(bus_id),),
    )
    available_dates = [r["dt"] for r in dates_rows if r.get("dt")]

    return {
        "classification": "Historical Tracking / Playback (NOT Live GPS)",
        "is_live": False,
        "bus": bus,
        "selected_date": date_str or "all",
        "available_dates": available_dates,
        "point_count": len(points),
        "points": points,
    }, None


# ---------------------------------------------------------------------------
# Simulated GPS Tracking Persistence (100% isolated in simulated_gps_locations)
# ---------------------------------------------------------------------------

def record_simulation_point(payload):
    """Save a simulated bus step into `simulated_gps_locations` (tracking_mode='SIMULATED')."""
    route_id_raw = payload.get("route_id")
    try:
        route_id = int(route_id_raw)
    except (TypeError, ValueError):
        return None, "'route_id' must be a valid integer."
    route = query_one("SELECT id, route_number, direction FROM bus_routes WHERE id = %s", (route_id,))
    if not route:
        return None, "Route not found."

    try:
        lat = float(payload.get("latitude") if payload.get("latitude") is not None else payload.get("lat"))
        lon = float(payload.get("longitude") if payload.get("longitude") is not None else payload.get("lng"))
    except (TypeError, ValueError):
        return None, "'latitude' and 'longitude' must be valid numbers."
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None, "Coordinates out of valid range."

    speed_kmh = None
    if payload.get("speed_kmh") is not None:
        try:
            speed_kmh = round(max(0.0, min(140.0, float(payload["speed_kmh"]))), 2)
        except (TypeError, ValueError):
            speed_kmh = None

    bus_id = None
    if payload.get("bus_id"):
        try:
            bus_id = int(payload["bus_id"])
        except (TypeError, ValueError):
            bus_id = None

    bus_label = str(payload.get("bus_label") or f"SIM-BUS-{route['route_number']}")[:60]
    recorded_dt = now_utc_naive()
    recorded_str = recorded_dt.strftime("%Y-%m-%d %H:%M:%S")

    sim_id, _ = execute_write(
        """
        INSERT INTO simulated_gps_locations
          (bus_id, bus_label, route_id, latitude, longitude, speed_kmh, tracking_mode, is_active, recorded_at)
        VALUES (%s, %s, %s, %s, %s, %s, 'SIMULATED', 1, %s)
        """,
        (bus_id, bus_label, route_id, round(lat, 6), round(lon, 6), speed_kmh, recorded_str),
    )
    return {
        "id": sim_id,
        "route_id": route_id,
        "route_number": route["route_number"],
        "bus_label": bus_label,
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "speed_kmh": speed_kmh,
        "tracking_mode": "SIMULATED",
        "mode_label": "SIMULATED GPS – Demonstration Only",
        "recorded_at": format_ist_iso(recorded_dt),
    }, None


def get_latest_simulation(route_id=None):
    if route_id:
        row = query_one(
            """
            SELECT s.*, r.route_number, r.start_point, r.destination, r.direction
            FROM simulated_gps_locations s
            JOIN bus_routes r ON r.id = s.route_id
            WHERE s.route_id = %s AND s.is_active = 1
            ORDER BY s.id DESC LIMIT 1
            """,
            (int(route_id),),
        )
    else:
        row = query_one(
            """
            SELECT s.*, r.route_number, r.start_point, r.destination, r.direction
            FROM simulated_gps_locations s
            JOIN bus_routes r ON r.id = s.route_id
            WHERE s.is_active = 1
            ORDER BY s.id DESC LIMIT 1
            """
        )
    if not row:
        return {"active": False, "tracking_mode": "SIMULATED", "mode_label": "SIMULATED GPS – Demonstration Only"}
    return {
        "active": True,
        "tracking_mode": "SIMULATED",
        "mode_label": "SIMULATED GPS – Demonstration Only",
        "id": row["id"],
        "bus_label": row["bus_label"],
        "route_id": row["route_id"],
        "route_number": row["route_number"],
        "direction": row["direction"],
        "latitude": float(row["latitude"]),
        "longitude": float(row["longitude"]),
        "speed_kmh": float(row["speed_kmh"]) if row.get("speed_kmh") is not None else None,
        "recorded_at": format_ist_iso(row["recorded_at"]),
    }


def clear_simulation(route_id=None):
    if route_id:
        _, cnt = execute_write("UPDATE simulated_gps_locations SET is_active = 0 WHERE route_id = %s AND is_active = 1", (int(route_id),))
    else:
        _, cnt = execute_write("UPDATE simulated_gps_locations SET is_active = 0 WHERE is_active = 1")
    return cnt
