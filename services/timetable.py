"""
Bus Timetable & Scheduled Estimated Arrival Time (ETA) Service for MYSURU TRANSIT.

Strictly database-backed: calculates scheduled arrival/departure times, waiting
times, and journey durations ONLY from actual stored `bus_schedules` records.
Never fabricates timings or pretends schedules are live GPS.
"""

from datetime import datetime, timedelta, timezone
import math
import re

from db import query_all, query_one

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

TIMETABLE_LABEL = "Scheduled Timetable — NOT Live GPS"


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


def normalize_operating_days(raw):
    """Normalize user-entered operating days text cleanly."""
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
    """Return set of weekday ints (0=Mon..6=Sun) represented by operating_days."""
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
    # Handle hyphen ranges like Tue-Thu
    for m in re.finditer(r"\b([a-z]+)\s*-\s*([a-z]+)\b", text):
        a, b = DAY_MAP.get(m.group(1)), DAY_MAP.get(m.group(2))
        if a is not None and b is not None:
            if a <= b:
                matched.update(range(a, b + 1))
            else:
                matched.update(range(a, 7))
                matched.update(range(0, b + 1))
    # Handle comma/space-separated names
    for token in re.split(r"[,;/\s]+", text):
        if token in DAY_MAP:
            matched.add(DAY_MAP[token])
    return matched if matched else {0, 1, 2, 3, 4, 5, 6}


def operating_days_matches(operating_days, day_filter=None, ref_dt=None):
    """Check whether a schedule's operating_days satisfies the requested filter."""
    if not day_filter or str(day_filter).strip().lower() in ("all", ""):
        return True
    flt = str(day_filter).strip().lower()
    if flt == "today":
        dt = ref_dt or now_ist()
        return dt.weekday() in expand_operating_days(operating_days)
    target_set = expand_operating_days(flt)
    sched_set = expand_operating_days(operating_days)
    return bool(target_set & sched_set)


def get_buses_for_route(route_number=None, route_id=None):
    """Return active registered buses assigned to a route (no GPS fields)."""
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
    """
    Return the full ordered stop timetable grouped by trip for a bus route.
    Passengers see only active, verified schedules unless include_unpublished=True.
    """
    route = query_one(
        """
        SELECT id, route_number, start_point, destination, direction,
               platform_info, operating_hours, frequency_info, fare_info, is_active
        FROM bus_routes WHERE id = %s
        """,
        (int(route_id),),
    )
    if not route:
        return None, "Route not found."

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
            "departure_time": fmt_hhmm(r["departure_time"]),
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
            trip["end_time"] = last_s["arrival_time"]
            trip["start_sec"] = first_s["dep_sec"] or 0
            if first_s["dep_sec"] is not None and last_s["arr_sec"] is not None and last_s["arr_sec"] >= first_s["dep_sec"]:
                trip["duration_min"] = round((last_s["arr_sec"] - first_s["dep_sec"]) / 60)
            else:
                trip["duration_min"] = None
            trip["is_upcoming"] = any(s["is_upcoming"] for s in trip["stops"])
        else:
            trip["start_time"] = ""
            trip["end_time"] = ""
            trip["start_sec"] = 0
            trip["duration_min"] = None
            trip["is_upcoming"] = False
        # Strip internal seconds fields from JSON payload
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
        "current_time": now.strftime("%H:%M"),
        "current_day": DAY_NAMES[now.weekday()],
        "day_filter": day_filter or "All",
        "route": route,
        "buses": get_buses_for_route(route_id=route_id),
        "stops": stops,
        "trip_count": len(trips),
        "has_timetable": len(trips) > 0,
        "trips": trips,
    }, None


def calculate_journey_eta(route_id, from_stop_id, to_stop_id, query_time=None, day_filter=None):
    """
    Calculate scheduled boarding arrival, destination arrival, waiting time,
    and journey duration purely from stored `bus_schedules` rows.
    """
    route_id = int(route_id)
    from_stop_id = int(from_stop_id)
    to_stop_id = int(to_stop_id)

    if from_stop_id == to_stop_id:
        return None, "Boarding stop and destination stop must be different."

    route = query_one(
        "SELECT id, route_number, start_point, destination, direction, platform_info, operating_hours FROM bus_routes WHERE id = %s",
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

    # Compute distance along route stop sequence (exact stored segment distances)
    seg_rows = query_all(
        """
        SELECT sequence_no, distance_from_prev_km
        FROM route_stop_sequence
        WHERE route_id = %s AND sequence_no > %s AND sequence_no <= %s
        ORDER BY sequence_no ASC
        """,
        (route_id, from_seq_row["sequence_no"], to_seq_row["sequence_no"]),
    )
    distance_km = None
    if seg_rows and all(r["distance_from_prev_km"] is not None for r in seg_rows):
        distance_km = round(sum(float(r["distance_from_prev_km"]) for r in seg_rows), 2)

    now = now_ist()
    if query_time:
        q_sec = to_seconds(query_time)
        if q_sec is None:
            return None, "Invalid 'time' format. Use HH:MM (24-hour)."
        q_str = fmt_hhmm(query_time)
    else:
        q_sec = now.hour * 3600 + now.minute * 60 + now.second
        q_str = now.strftime("%H:%M")

    # Fetch published/verified boarding & destination timetable rows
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
        if None in (b_arr_sec, b_dep_sec, d_arr_sec):
            continue
        if d_arr_sec < b_dep_sec:
            # Skip invalid reversed schedule entry rather than outputting negative time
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
            "boarding_departure": fmt_hhmm(b["departure_time"]),
            "destination_arrival": fmt_hhmm(d["arrival_time"]),
            "destination_departure": fmt_hhmm(d["departure_time"]),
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
    stops_count = to_seq_row["sequence_no"] - from_seq_row["sequence_no"]

    return {
        "schedule_type": TIMETABLE_LABEL,
        "is_live_gps": False,
        "query_time": q_str,
        "current_day": DAY_NAMES[now.weekday()],
        "day_filter": day_filter or "All",
        "route": route,
        "boarding_stop": {"id": from_stop_id, "name": from_seq_row["name"], "name_kn": from_seq_row.get("name_kn") or "", "sequence_no": from_seq_row["sequence_no"]},
        "destination_stop": {"id": to_stop_id, "name": to_seq_row["name"], "name_kn": to_seq_row.get("name_kn") or "", "sequence_no": to_seq_row["sequence_no"]},
        "intermediate_stops_count": max(0, stops_count - 1),
        "distance_km": distance_km,
        "has_schedule": len(matched_trips) > 0,
        "next_bus": next_bus,
        "service_status": (
            "upcoming_available" if next_bus
            else ("service_ended_for_today" if matched_trips else "no_schedule_recorded")
        ),
        "message": (
            f"Next scheduled bus departs {from_seq_row['name']} at {next_bus['boarding_departure']} "
            f"(in {next_bus['waiting_time_min']} min) and reaches {to_seq_row['name']} at {next_bus['destination_arrival']} "
            f"(scheduled journey: {next_bus['journey_duration_min']} min)."
            if next_bus
            else (
                f"No more scheduled departures remain after {q_str} for the selected day filter. First scheduled bus is at {matched_trips[0]['boarding_departure']}."
                if matched_trips
                else "No scheduled timetable entries have been published for this route yet. Administrators can add verified timings in Bus Admin Dashboard → Schedules."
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
               r.route_number, r.start_point, r.destination, r.direction,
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
            "arrival_time": fmt_hhmm(r["arrival_time"]),
            "departure_time": fmt_hhmm(r["departure_time"]),
            "waiting_time_min": round((dep_sec - q_sec) / 60) if is_up else None,
            "is_upcoming": is_up,
        }
        (upcoming if is_up else earlier).append(item)

    return {
        "schedule_type": TIMETABLE_LABEL,
        "is_live_gps": False,
        "stop": stop,
        "query_time": q_str,
        "current_day": DAY_NAMES[now.weekday()],
        "day_filter": day_filter or "All",
        "upcoming": upcoming[:limit],
        "earlier": earlier[:limit],
        "total_matching": len(upcoming) + len(earlier),
    }, None
