"""
Bus Timetable & Scheduled Estimated Arrival Time (ETA) Service for MYSURU TRANSIT.

Strictly database-backed: calculates scheduled arrival/departure times, waiting
times, journey durations, and deterministic interval-based sample timetables
from actual stored `route_stop_sequence` distances and `bus_schedules` rows.
Never uses random times or pretends scheduled times are live GPS.
"""

from datetime import datetime, timedelta, timezone
import math
import re

from config import Config
from db import execute_write, query_all, query_one

IST_OFFSET = timedelta(hours=5, minutes=30)
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_MAP = {
    "mon": 0, "monday": 0,
    "tue": 1, "tues": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
    "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}

# Distinct configurable default intervals (minutes) for each of the 5 Mysuru routes
DEFAULT_ROUTE_INTERVALS = {
    "119": 60,  # CBS <-> L&T via Gokulam (17.40 km)
    "116": 60,  # CBS <-> L&T via ESI / Metagalli (18.67 km)
    "62": 30,   # CBS <-> Ramakrishna Nagar (11.10 km, shorter high-frequency city route)
    "303": 60,  # CBS <-> KRS Dam (16.00 km)
    "201": 45,  # CBS <-> Chamundi Betta (14.47 km)
}

TIMETABLE_LABEL = "SCHEDULED (Not Live GPS)"


def now_ist():
    """Return current datetime in Indian Standard Time (UTC+05:30)."""
    return datetime.now(timezone.utc) + IST_OFFSET


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two coordinates in kilometres."""
    r = 6371.0
    phi1, phi2 = math.radians(float(lat1)), math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlambda = math.radians(float(lon2) - float(lon1))
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def to_seconds(value):
    """Convert TIME / timedelta / 'HH:MM[:SS]' into seconds since midnight."""
    if value is None:
        return None
    if isinstance(value, timedelta):
        return int(value.total_seconds()) % 86400
    s = str(value).strip()
    if ":" not in s:
        return None
    parts = s.split(":")
    try:
        h = int(parts[0])
        m = int(parts[1])
        sec = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= sec <= 59):
        return None
    return h * 3600 + m * 60 + sec


def fmt_hhmm(value):
    sec = to_seconds(value)
    if sec is None:
        return ""
    h, rem = divmod(sec, 3600)
    return f"{h:02d}:{rem // 60:02d}"


def fmt_hhmmss_from_sec(total_sec):
    s = int(total_sec) % 86400
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


def fmt_ampm(value):
    """Format TIME / 'HH:MM[:SS]' into readable 12-hour AM/PM string (e.g., '7:00 AM')."""
    sec = to_seconds(value)
    if sec is None:
        return ""
    h24, rem = divmod(sec, 3600)
    m = rem // 60
    period = "AM" if h24 < 12 else "PM"
    h12 = h24 % 12
    if h12 == 0:
        h12 = 12
    return f"{h12}:{m:02d} {period}"


def normalize_operating_days(raw):
    val = (raw or "Daily").strip()
    if not val:
        return "Daily"
    low = val.lower()
    if low in ("daily", "all", "all days", "every day", "mon-sun"):
        return "Daily"
    if low in ("weekdays", "mon-fri", "mon - fri", "monday-friday"):
        return "Mon-Fri"
    if low in ("mon-sat", "mon - sat", "monday-saturday"):
        return "Mon-Sat"
    if low in ("weekends", "sat-sun", "sat - sun", "saturday-sunday"):
        return "Sat-Sun"
    return val[:80]


def expand_operating_days(operating_days):
    text = (operating_days or "Daily").strip().lower()
    if text in ("", "daily", "all", "all days", "every day", "mon-sun"):
        return {0, 1, 2, 3, 4, 5, 6}
    if text in ("weekdays", "mon-fri", "mon - fri", "monday-friday"):
        return {0, 1, 2, 3, 4}
    if text in ("mon-sat", "mon - sat", "monday-saturday"):
        return {0, 1, 2, 3, 4, 5}
    if text in ("weekends", "sat-sun", "sat - sun", "saturday-sunday"):
        return {5, 6}

    matched = set()
    for m in re.finditer(r"\b([a-z]+)\s*-\s*([a-z]+)\b", text):
        a, b = DAY_MAP.get(m.group(1)), DAY_MAP.get(m.group(2))
        if a is not None and b is not None:
            if a <= b:
                matched.update(range(a, b + 1))
            else:
                matched.update(range(a, 7))
                matched.update(range(0, b + 1))
    for token in re.split(r"[,;/\s]+", text):
        if token in DAY_MAP:
            matched.add(DAY_MAP[token])
    return matched if matched else {0, 1, 2, 3, 4, 5, 6}


def operating_days_matches(operating_days, day_filter=None, ref_dt=None):
    if not day_filter or str(day_filter).strip().lower() in ("all", ""):
        return True
    flt = str(day_filter).strip().lower()
    if flt == "today":
        dt = ref_dt or now_ist()
        return dt.weekday() in expand_operating_days(operating_days)
    target_set = expand_operating_days(flt)
    sched_set = expand_operating_days(operating_days)
    return bool(target_set & sched_set)


def build_departure_times(first_sec, last_sec, interval_min):
    """
    Generate deterministic departure seconds from first_sec to last_sec inclusive.
    Always starts at first_sec and ends strictly at last_sec (no random times).
    """
    step = int(interval_min) * 60
    times = []
    cur = first_sec
    while cur < last_sec:
        times.append(cur)
        cur += step
    if not times or times[-1] != last_sec:
        times.append(last_sec)
    return times


def _compute_stop_offsets_min(stops):
    """
    Deterministically compute cumulative (arrival_offset_min, departure_offset_min)
    for each ordered stop using stored `distance_from_prev_km` and Config constants.
    """
    speed_kmh = max(10.0, float(Config.AVG_BUS_SPEED_KMH or 18.0))
    halt_min = max(0, int(round(float(Config.HALT_TIME_MIN or 1.0))))
    offsets = []
    cum_min = 0
    for idx, s in enumerate(stops):
        if idx == 0:
            offsets.append((0, 0))
            continue
        dist_km = float(s["distance_from_prev_km"]) if s.get("distance_from_prev_km") is not None else 1.5
        seg_min = max(2, int(round((dist_km / speed_kmh) * 60.0)))
        arr_min = cum_min + seg_min
        dep_min = arr_min if idx == len(stops) - 1 else arr_min + halt_min
        offsets.append((arr_min, dep_min))
        cum_min = dep_min
    return offsets


def generate_route_schedule_trips(
    route_id,
    first_time="07:00",
    last_time="21:00",
    interval_min=None,
    operating_days="Daily",
    bus_id=None,
    is_sample=True,
    publish=True,
):
    """
    Deterministically generate complete stop-by-stop scheduled trips for a route
    using its ordered `route_stop_sequence` and configurable service interval.
    Replaces existing `bus_schedules` rows for that route atomically.
    """
    route_id = int(route_id)
    route = query_one(
        "SELECT id, route_number, direction, start_point, destination FROM bus_routes WHERE id = %s",
        (route_id,),
    )
    if not route:
        return None, "Route not found."

    stops = query_all(
        """
        SELECT rss.stop_id, rss.sequence_no, rss.distance_from_prev_km, s.name
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s
        ORDER BY rss.sequence_no ASC
        """,
        (route_id,),
    )
    if len(stops) < 2:
        return None, "Route must have at least 2 ordered stops before generating a timetable."

    first_sec = to_seconds(first_time)
    last_sec = to_seconds(last_time)
    if first_sec is None or last_sec is None:
        return None, "Invalid first_service_time or last_service_time. Use HH:MM (24-hour)."
    if first_sec >= last_sec:
        return None, "Last service time must be after first service time."

    if interval_min is None:
        interval_min = DEFAULT_ROUTE_INTERVALS.get(str(route["route_number"]), 60)
    try:
        interval_min = int(interval_min)
    except (TypeError, ValueError):
        return None, "Service interval must be an integer (minutes)."
    if not (10 <= interval_min <= 240):
        return None, "Service interval must be between 10 and 240 minutes."

    if bus_id is not None and bus_id != "":
        try:
            bus_id = int(bus_id)
        except (TypeError, ValueError):
            return None, "Invalid bus_id."
        if not query_one("SELECT id FROM buses WHERE id = %s", (bus_id,)):
            return None, "Referenced bus does not exist."
    else:
        assigned = query_one(
            "SELECT id FROM buses WHERE route_id = %s AND is_active = 1 ORDER BY id ASC LIMIT 1",
            (route_id,),
        )
        if not assigned:
            assigned = query_one(
                """
                SELECT b.id FROM buses b
                JOIN bus_routes r ON r.id = b.route_id
                WHERE r.route_number = %s AND b.is_active = 1
                ORDER BY b.id ASC LIMIT 1
                """,
                (str(route["route_number"]),),
            )
        bus_id = assigned["id"] if assigned else None

    op_days = normalize_operating_days(operating_days)
    v_status = "verified" if publish else "needs_verification"
    dir_code = "OB" if str(route["direction"]).lower().startswith("out") else "IB"

    departures = build_departure_times(first_sec, last_sec, interval_min)
    offsets = _compute_stop_offsets_min(stops)

    # Clear existing schedules for this route before inserting newly configured schedule
    execute_write("DELETE FROM bus_schedules WHERE route_id = %s", (route_id,))

    inserted_rows = 0
    for idx, base_sec in enumerate(departures, start=1):
        trip_label = f"{route['route_number']}-{dir_code}-{idx}"
        for stop, (arr_off, dep_off) in zip(stops, offsets):
            arr_sec = base_sec + arr_off * 60
            dep_sec = base_sec + dep_off * 60
            execute_write(
                """
                INSERT INTO bus_schedules
                  (route_id, stop_id, bus_id, arrival_time, departure_time, trip_label, operating_days, is_active, verification_status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s)
                """,
                (
                    route_id,
                    stop["stop_id"],
                    bus_id,
                    fmt_hhmmss_from_sec(arr_sec),
                    fmt_hhmmss_from_sec(dep_sec),
                    trip_label,
                    op_days,
                    v_status,
                ),
            )
            inserted_rows += 1

    first_ampm = fmt_ampm(fmt_hhmmss_from_sec(first_sec))
    last_ampm = fmt_ampm(fmt_hhmmss_from_sec(last_sec))
    sample_tag = " (Sample Schedule)" if is_sample else ""
    op_hours_txt = f"{first_ampm} – {last_ampm}{sample_tag}"
    freq_txt = f"Every {interval_min} min{sample_tag}"

    execute_write(
        """
        UPDATE bus_routes
        SET first_service_time = %s,
            last_service_time = %s,
            service_interval_min = %s,
            operating_days = %s,
            is_sample_schedule = %s,
            operating_hours = %s,
            frequency_info = %s
        WHERE id = %s
        """,
        (
            fmt_hhmmss_from_sec(first_sec),
            fmt_hhmmss_from_sec(last_sec),
            interval_min,
            op_days,
            1 if is_sample else 0,
            op_hours_txt,
            freq_txt,
            route_id,
        ),
    )

    return {
        "route_id": route_id,
        "route_number": route["route_number"],
        "direction": route["direction"],
        "first_service_time": fmt_hhmm(fmt_hhmmss_from_sec(first_sec)),
        "first_service_ampm": first_ampm,
        "last_service_time": fmt_hhmm(fmt_hhmmss_from_sec(last_sec)),
        "last_service_ampm": last_ampm,
        "service_interval_min": interval_min,
        "operating_days": op_days,
        "is_sample_schedule": bool(is_sample),
        "published": bool(publish),
        "trip_count": len(departures),
        "rows_created": inserted_rows,
        "stop_count": len(stops),
    }, None


def generate_all_five_routes_schedules(first_time="07:00", last_time="21:00", is_sample=True, publish=True):
    """Seed deterministic 7:00 AM – 9:00 PM schedules across all active Mysuru route directions."""
    routes = query_all("SELECT id, route_number, direction FROM bus_routes WHERE is_active = 1 ORDER BY CAST(route_number AS INT) ASC, direction ASC")
    results = []
    for r in routes:
        interval = DEFAULT_ROUTE_INTERVALS.get(str(r["route_number"]), 60)
        res, err = generate_route_schedule_trips(
            r["id"],
            first_time=first_time,
            last_time=last_time,
            interval_min=interval,
            operating_days="Daily",
            is_sample=is_sample,
            publish=publish,
        )
        if err:
            raise RuntimeError(f"Route {r['route_number']} ({r['direction']}): {err}")
        results.append(res)
    return results


def get_buses_for_route(route_number=None, route_id=None):
    """Return active registered buses assigned to a route."""
    if route_id:
        return query_all(
            """
            SELECT b.id, b.bus_number, b.route_id, b.vehicle_type, b.is_active, b.notes,
                   r.route_number, r.direction, r.start_point, r.destination
            FROM buses b
            LEFT JOIN bus_routes r ON r.id = b.route_id
            WHERE b.route_id = %s AND b.is_active = 1
            ORDER BY b.bus_number ASC
            """,
            (int(route_id),),
        )
    if route_number:
        return query_all(
            """
            SELECT b.id, b.bus_number, b.route_id, b.vehicle_type, b.is_active, b.notes,
                   r.route_number, r.direction, r.start_point, r.destination
            FROM buses b
            JOIN bus_routes r ON r.id = b.route_id
            WHERE r.route_number = %s AND b.is_active = 1
            ORDER BY r.direction ASC, b.bus_number ASC
            """,
            (str(route_number).strip(),),
        )
    return query_all(
        """
        SELECT b.id, b.bus_number, b.route_id, b.vehicle_type, b.is_active, b.notes,
               r.route_number, r.direction, r.start_point, r.destination
        FROM buses b
        LEFT JOIN bus_routes r ON r.id = b.route_id
        WHERE b.is_active = 1
        ORDER BY r.route_number ASC, b.bus_number ASC
        """
    )


def get_route_timetable(route_id, day_filter=None, include_unpublished=False):
    """Return ordered stop timetable grouped by trip for a bus route, with AM/PM times."""
    route = query_one(
        """
        SELECT id, route_number, start_point, destination, direction,
               platform_info, operating_hours, frequency_info, fare_info,
               first_service_time, last_service_time, service_interval_min,
               operating_days, is_sample_schedule, is_active
        FROM bus_routes WHERE id = %s
        """,
        (int(route_id),),
    )
    if not route:
        return None, "Route not found."

    route_out = {
        **route,
        "first_service_time": fmt_hhmm(route.get("first_service_time") or "07:00:00"),
        "first_service_ampm": fmt_ampm(route.get("first_service_time") or "07:00:00"),
        "last_service_time": fmt_hhmm(route.get("last_service_time") or "21:00:00"),
        "last_service_ampm": fmt_ampm(route.get("last_service_time") or "21:00:00"),
        "service_interval_min": int(route.get("service_interval_min") or DEFAULT_ROUTE_INTERVALS.get(str(route["route_number"]), 60)),
        "operating_days": route.get("operating_days") or "Daily",
        "is_sample_schedule": bool(route.get("is_sample_schedule", 1)),
    }

    stops = query_all(
        """
        SELECT rss.stop_id, rss.sequence_no, rss.distance_from_prev_km,
               s.name, s.name_kn, s.latitude, s.longitude
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s
        ORDER BY rss.sequence_no ASC
        """,
        (int(route_id),),
    )

    where_extra = "" if include_unpublished else "AND t.is_active = 1 AND t.verification_status = 'verified'"
    rows = query_all(
        f"""
        SELECT t.id, t.route_id, t.stop_id, t.bus_id, t.arrival_time, t.departure_time,
               t.trip_label, t.operating_days, t.is_active, t.verification_status,
               rss.sequence_no, s.name AS stop_name, s.name_kn,
               b.bus_number, b.vehicle_type
        FROM bus_schedules t
        LEFT JOIN route_stop_sequence rss ON rss.route_id = t.route_id AND rss.stop_id = t.stop_id
        JOIN bus_stops s ON s.id = t.stop_id
        LEFT JOIN buses b ON b.id = t.bus_id
        WHERE t.route_id = %s {where_extra}
        ORDER BY t.trip_label ASC, t.departure_time ASC, COALESCE(rss.sequence_no, 9999) ASC
        """,
        (int(route_id),),
    )

    now = now_ist()
    now_sec = now.hour * 3600 + now.minute * 60 + now.second

    trip_buckets = {}
    for r in rows:
        op_days = r.get("operating_days") or "Daily"
        if not operating_days_matches(op_days, day_filter, now):
            continue
        label = (r.get("trip_label") or "").strip() or f"Trip-{r['id']}"
        key = (label, r.get("bus_id"), op_days)
        if key not in trip_buckets:
            trip_buckets[key] = {
                "trip_label": label,
                "bus_id": r.get("bus_id"),
                "bus_number": r.get("bus_number") or "Assigned on Route",
                "vehicle_type": r.get("vehicle_type") or "",
                "operating_days": op_days,
                "is_active": bool(r.get("is_active", 1)),
                "verification_status": r.get("verification_status") or "needs_verification",
                "stops": [],
            }
        dep_sec = to_seconds(r["departure_time"])
        arr_sec = to_seconds(r["arrival_time"])
        trip_buckets[key]["stops"].append({
            "id": r["id"],
            "stop_id": r["stop_id"],
            "sequence_no": r.get("sequence_no"),
            "stop_name": r["stop_name"],
            "stop_name_kn": r.get("name_kn") or "",
            "arrival_time": fmt_hhmm(r["arrival_time"]),
            "arrival_time_ampm": fmt_ampm(r["arrival_time"]),
            "departure_time": fmt_hhmm(r["departure_time"]),
            "departure_time_ampm": fmt_ampm(r["departure_time"]),
            "arr_sec": arr_sec,
            "dep_sec": dep_sec,
            "is_upcoming": dep_sec is not None and dep_sec >= now_sec,
            "is_active": bool(r.get("is_active", 1)),
            "verification_status": r.get("verification_status") or "needs_verification",
        })

    trips = []
    for trip in trip_buckets.values():
        trip["stops"].sort(key=lambda s: (s["sequence_no"] if s["sequence_no"] is not None else 9999, s["dep_sec"] or 0))
        if trip["stops"]:
            first_s = trip["stops"][0]
            last_s = trip["stops"][-1]
            trip["start_time"] = first_s["departure_time"]
            trip["start_time_ampm"] = first_s["departure_time_ampm"]
            trip["end_time"] = last_s["arrival_time"]
            trip["end_time_ampm"] = last_s["arrival_time_ampm"]
            trip["start_sec"] = first_s["dep_sec"] or 0
            if first_s["dep_sec"] is not None and last_s["arr_sec"] is not None and last_s["arr_sec"] >= first_s["dep_sec"]:
                trip["duration_min"] = round((last_s["arr_sec"] - first_s["dep_sec"]) / 60)
            else:
                trip["duration_min"] = None
            trip["is_upcoming"] = any(s["is_upcoming"] for s in trip["stops"])
        else:
            trip["start_time"] = trip["start_time_ampm"] = ""
            trip["end_time"] = trip["end_time_ampm"] = ""
            trip["start_sec"] = 0
            trip["duration_min"] = None
            trip["is_upcoming"] = False
        for s in trip["stops"]:
            s.pop("arr_sec", None)
            s.pop("dep_sec", None)
        trips.append(trip)

    trips.sort(key=lambda t: (t["start_sec"], t["trip_label"]))
    for t in trips:
        t.pop("start_sec", None)

    return {
        "schedule_type": TIMETABLE_LABEL,
        "is_live_gps": False,
        "is_sample_schedule": route_out["is_sample_schedule"],
        "current_time": now.strftime("%H:%M"),
        "current_time_ampm": fmt_ampm(now.strftime("%H:%M")),
        "current_day": DAY_NAMES[now.weekday()],
        "day_filter": day_filter or "All",
        "route": route_out,
        "first_service_time": route_out["first_service_time"],
        "first_service_ampm": route_out["first_service_ampm"],
        "last_service_time": route_out["last_service_time"],
        "last_service_ampm": route_out["last_service_ampm"],
        "service_interval_min": route_out["service_interval_min"],
        "operating_days": route_out["operating_days"],
        "buses": get_buses_for_route(route_id=route_id),
        "stops": stops,
        "trip_count": len(trips),
        "has_timetable": len(trips) > 0,
        "trips": trips,
    }, None


def calculate_journey_eta(route_id, from_stop_id, to_stop_id, query_time=None, day_filter=None):
    """
    Calculate scheduled boarding arrival, destination arrival, waiting time,
    journey duration, and complete intermediate stop-by-stop timeline from stored
    `bus_schedules` rows.
    """
    route_id = int(route_id)
    from_stop_id = int(from_stop_id)
    to_stop_id = int(to_stop_id)

    if from_stop_id == to_stop_id:
        return None, "Boarding stop and destination stop must be different."

    route = query_one(
        """
        SELECT id, route_number, start_point, destination, direction, platform_info,
               operating_hours, first_service_time, last_service_time,
               service_interval_min, operating_days, is_sample_schedule
        FROM bus_routes WHERE id = %s
        """,
        (route_id,),
    )
    if not route:
        return None, "Route not found."

    from_seq_row = query_one(
        """
        SELECT rss.sequence_no, s.name, s.name_kn, s.latitude, s.longitude
        FROM route_stop_sequence rss JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s AND rss.stop_id = %s
        """,
        (route_id, from_stop_id),
    )
    to_seq_row = query_one(
        """
        SELECT rss.sequence_no, s.name, s.name_kn, s.latitude, s.longitude
        FROM route_stop_sequence rss JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s AND rss.stop_id = %s
        """,
        (route_id, to_stop_id),
    )
    if not from_seq_row:
        return None, "Selected boarding stop is not served by this route direction."
    if not to_seq_row:
        return None, "Selected destination stop is not served by this route direction."
    if from_seq_row["sequence_no"] >= to_seq_row["sequence_no"]:
        return None, "Destination stop must come AFTER boarding stop on this route direction. Try switching Outbound/Inbound."

    seg_rows = query_all(
        """
        SELECT rss.sequence_no, rss.stop_id, rss.distance_from_prev_km,
               s.name, s.name_kn, s.latitude, s.longitude
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s AND rss.sequence_no >= %s AND rss.sequence_no <= %s
        ORDER BY rss.sequence_no ASC
        """,
        (route_id, from_seq_row["sequence_no"], to_seq_row["sequence_no"]),
    )
    distance_km = None
    if len(seg_rows) > 1 and all(r["distance_from_prev_km"] is not None for r in seg_rows[1:]):
        distance_km = round(sum(float(r["distance_from_prev_km"]) for r in seg_rows[1:]), 2)

    now = now_ist()
    if query_time:
        q_sec = to_seconds(query_time)
        if q_sec is None:
            return None, "Invalid 'time' format. Use HH:MM (24-hour)."
        q_str = fmt_hhmm(query_time)
    else:
        q_sec = now.hour * 3600 + now.minute * 60 + now.second
        q_str = now.strftime("%H:%M")

    b_rows = query_all(
        """
        SELECT t.id, t.trip_label, t.bus_id, t.arrival_time, t.departure_time,
               t.operating_days, b.bus_number, b.vehicle_type
        FROM bus_schedules t
        LEFT JOIN buses b ON b.id = t.bus_id
        WHERE t.route_id = %s AND t.stop_id = %s
          AND t.is_active = 1 AND t.verification_status = 'verified'
        ORDER BY t.departure_time ASC
        """,
        (route_id, from_stop_id),
    )
    d_rows = query_all(
        """
        SELECT t.id, t.trip_label, t.bus_id, t.arrival_time, t.departure_time, t.operating_days
        FROM bus_schedules t
        WHERE t.route_id = %s AND t.stop_id = %s
          AND t.is_active = 1 AND t.verification_status = 'verified'
        ORDER BY t.arrival_time ASC
        """,
        (route_id, to_stop_id),
    )

    dest_by_trip = {}
    for d in d_rows:
        lbl = (d.get("trip_label") or "").strip()
        if lbl:
            dest_by_trip[lbl] = d

    matched_trips = []
    for b in b_rows:
        op_days = b.get("operating_days") or "Daily"
        if not operating_days_matches(op_days, day_filter, now):
            continue
        lbl = (b.get("trip_label") or "").strip()
        d = dest_by_trip.get(lbl) if lbl else None
        if not d:
            continue

        b_arr_sec = to_seconds(b["arrival_time"])
        b_dep_sec = to_seconds(b["departure_time"])
        d_arr_sec = to_seconds(d["arrival_time"])
        if None in (b_arr_sec, b_dep_sec, d_arr_sec) or d_arr_sec < b_dep_sec:
            continue

        duration_min = round((d_arr_sec - b_dep_sec) / 60)
        is_upcoming = b_dep_sec >= q_sec
        waiting_min = round((b_dep_sec - q_sec) / 60) if is_upcoming else None

        matched_trips.append({
            "trip_label": lbl,
            "bus_id": b.get("bus_id"),
            "bus_number": b.get("bus_number") or "Assigned on Route",
            "vehicle_type": b.get("vehicle_type") or "",
            "operating_days": op_days,
            "boarding_arrival": fmt_hhmm(b["arrival_time"]),
            "boarding_arrival_ampm": fmt_ampm(b["arrival_time"]),
            "boarding_departure": fmt_hhmm(b["departure_time"]),
            "boarding_departure_ampm": fmt_ampm(b["departure_time"]),
            "destination_arrival": fmt_hhmm(d["arrival_time"]),
            "destination_arrival_ampm": fmt_ampm(d["arrival_time"]),
            "destination_departure": fmt_hhmm(d["departure_time"]),
            "destination_departure_ampm": fmt_ampm(d["departure_time"]),
            "waiting_time_min": waiting_min,
            "journey_duration_min": duration_min,
            "is_upcoming": is_upcoming,
            "_dep_sec": b_dep_sec,
        })

    matched_trips.sort(key=lambda t: t["_dep_sec"])
    for t in matched_trips:
        t.pop("_dep_sec", None)

    upcoming = [t for t in matched_trips if t["is_upcoming"]]
    next_bus = upcoming[0] if upcoming else None
    focus_trip = next_bus or (matched_trips[0] if matched_trips else None)

    # Build complete ordered stop timeline (boarding -> every intermediate -> destination)
    stop_timeline = []
    if focus_trip:
        t_rows = query_all(
            """
            SELECT t.stop_id, t.arrival_time, t.departure_time, rss.sequence_no, s.name, s.name_kn
            FROM bus_schedules t
            JOIN route_stop_sequence rss ON rss.route_id = t.route_id AND rss.stop_id = t.stop_id
            JOIN bus_stops s ON s.id = t.stop_id
            WHERE t.route_id = %s AND t.trip_label = %s
              AND rss.sequence_no BETWEEN %s AND %s
            ORDER BY rss.sequence_no ASC
            """,
            (route_id, focus_trip["trip_label"], from_seq_row["sequence_no"], to_seq_row["sequence_no"]),
        )
        for tr in t_rows:
            role = (
                "boarding" if tr["stop_id"] == from_stop_id
                else ("destination" if tr["stop_id"] == to_stop_id else "intermediate")
            )
            stop_timeline.append({
                "stop_id": tr["stop_id"],
                "sequence_no": tr["sequence_no"],
                "name": tr["name"],
                "name_kn": tr.get("name_kn") or "",
                "role": role,
                "arrival_time": fmt_hhmm(tr["arrival_time"]),
                "arrival_time_ampm": fmt_ampm(tr["arrival_time"]),
                "departure_time": fmt_hhmm(tr["departure_time"]),
                "departure_time_ampm": fmt_ampm(tr["departure_time"]),
            })

    intermediate_stops = [s for s in stop_timeline if s["role"] == "intermediate"]
    is_sample = bool(route.get("is_sample_schedule", 1))
    sample_suffix = " (Sample Schedule Data)" if is_sample else ""

    return {
        "schedule_type": TIMETABLE_LABEL,
        "is_live_gps": False,
        "is_sample_schedule": is_sample,
        "query_time": q_str,
        "query_time_ampm": fmt_ampm(q_str),
        "current_day": DAY_NAMES[now.weekday()],
        "day_filter": day_filter or "All",
        "route": {
            **route,
            "first_service_ampm": fmt_ampm(route.get("first_service_time") or "07:00:00"),
            "last_service_ampm": fmt_ampm(route.get("last_service_time") or "21:00:00"),
            "is_sample_schedule": is_sample,
        },
        "boarding_stop": {"id": from_stop_id, "name": from_seq_row["name"], "name_kn": from_seq_row.get("name_kn") or "", "sequence_no": from_seq_row["sequence_no"]},
        "destination_stop": {"id": to_stop_id, "name": to_seq_row["name"], "name_kn": to_seq_row.get("name_kn") or "", "sequence_no": to_seq_row["sequence_no"]},
        "intermediate_stops_count": max(0, to_seq_row["sequence_no"] - from_seq_row["sequence_no"] - 1),
        "intermediate_stops": intermediate_stops,
        "stop_timeline": stop_timeline,
        "distance_km": distance_km,
        "has_schedule": len(matched_trips) > 0,
        "next_bus": next_bus,
        "service_status": (
            "upcoming_available" if next_bus
            else ("service_ended_for_today" if matched_trips else "no_schedule_recorded")
        ),
        "message": (
            f"Next scheduled bus departs {from_seq_row['name']} at {next_bus['boarding_departure_ampm']} "
            f"(wait: {next_bus['waiting_time_min']} min) and reaches {to_seq_row['name']} at {next_bus['destination_arrival_ampm']} "
            f"(scheduled journey: {next_bus['journey_duration_min']} min){sample_suffix}."
            if next_bus
            else (
                f"No more scheduled departures remain after {fmt_ampm(q_str)} today. First scheduled bus departs at {matched_trips[0]['boarding_departure_ampm']}{sample_suffix}."
                if matched_trips
                else "No scheduled timetable entries have been published for this route yet."
            )
        ),
        "trips": matched_trips,
    }, None


def get_next_buses_for_stop(stop_id, route_id=None, query_time=None, day_filter="Today", limit=8):
    """Return scheduled arrivals/departures at a given stop across routes (or one route)."""
    stop = query_one("SELECT id, name, name_kn FROM bus_stops WHERE id = %s", (int(stop_id),))
    if not stop:
        return None, "Stop not found."

    now = now_ist()
    if query_time:
        q_sec = to_seconds(query_time)
        q_str = fmt_hhmm(query_time) if q_sec is not None else now.strftime("%H:%M")
        if q_sec is None:
            q_sec = now.hour * 3600 + now.minute * 60 + now.second
    else:
        q_sec = now.hour * 3600 + now.minute * 60 + now.second
        q_str = now.strftime("%H:%M")

    where = "t.stop_id = %s AND t.is_active = 1 AND t.verification_status = 'verified'"
    params = [int(stop_id)]
    if route_id:
        where += " AND t.route_id = %s"
        params.append(int(route_id))

    rows = query_all(
        f"""
        SELECT t.id, t.route_id, t.stop_id, t.bus_id, t.arrival_time, t.departure_time,
               t.trip_label, t.operating_days,
               r.route_number, r.start_point, r.destination, r.direction, r.is_sample_schedule,
               b.bus_number, b.vehicle_type
        FROM bus_schedules t
        JOIN bus_routes r ON r.id = t.route_id
        LEFT JOIN buses b ON b.id = t.bus_id
        WHERE {where}
        ORDER BY t.departure_time ASC
        """,
        tuple(params),
    )

    upcoming, earlier = [], []
    for r in rows:
        op_days = r.get("operating_days") or "Daily"
        if not operating_days_matches(op_days, day_filter, now):
            continue
        dep_sec = to_seconds(r["departure_time"])
        if dep_sec is None:
            continue
        is_up = dep_sec >= q_sec
        item = {
            "id": r["id"],
            "route_id": r["route_id"],
            "route_number": r["route_number"],
            "direction": r["direction"],
            "start_point": r["start_point"],
            "destination": r["destination"],
            "bus_number": r.get("bus_number") or "Assigned on Route",
            "trip_label": r.get("trip_label") or "",
            "operating_days": op_days,
            "is_sample_schedule": bool(r.get("is_sample_schedule", 1)),
            "arrival_time": fmt_hhmm(r["arrival_time"]),
            "arrival_time_ampm": fmt_ampm(r["arrival_time"]),
            "departure_time": fmt_hhmm(r["departure_time"]),
            "departure_time_ampm": fmt_ampm(r["departure_time"]),
            "waiting_time_min": round((dep_sec - q_sec) / 60) if is_up else None,
            "is_upcoming": is_up,
        }
        (upcoming if is_up else earlier).append(item)

    return {
        "schedule_type": TIMETABLE_LABEL,
        "is_live_gps": False,
        "stop": stop,
        "query_time": q_str,
        "query_time_ampm": fmt_ampm(q_str),
        "current_day": DAY_NAMES[now.weekday()],
        "day_filter": day_filter or "All",
        "upcoming": upcoming[:limit],
        "earlier": earlier[:limit],
        "total_matching": len(upcoming) + len(earlier),
    }, None
