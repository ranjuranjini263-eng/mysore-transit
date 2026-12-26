"""
Intelligent Bus Assistant for MYSURU TRANSIT.

Database-backed rule-based NLP engine supporting English and Kannada.
Designed with a clean provider interface (`AIAssistantAdapter`) so an external
AI API can be plugged in later without changing Flask routes or the UI.
"""

from datetime import timedelta
import re

from config import Config
from db import query_all, query_one
from services.tracking import get_live_tracking_snapshot, haversine_km, now_ist


class AIAssistantAdapter:
    """Future-ready extension point for external LLM / AI API integration."""

    def is_enabled(self):
        return bool(Config.AI_ASSISTANT_ENABLED and Config.AI_ASSISTANT_PROVIDER != "rule_based")

    def answer(self, query, language="en", context=None):
        return None


# Common passenger aliases for Mysuru stops (English + Kannada)
STOP_ALIASES = {
    "cbs": "Mysuru City Bus Stand (CBS)",
    "city bus stand": "Mysuru City Bus Stand (CBS)",
    "city bus station": "Mysuru City Bus Stand (CBS)",
    "bus stand": "Mysuru City Bus Stand (CBS)",
    "ಸಿಬಿಎಸ್": "Mysuru City Bus Stand (CBS)",
    "ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣ": "Mysuru City Bus Stand (CBS)",
    "ಬಸ್ ನಿಲ್ದಾಣ": "Mysuru City Bus Stand (CBS)",
    "infosys": "Infosys Campus Gate (Hebbal)",
    "ಇನ್ಫೋಸಿಸ್": "Infosys Campus Gate (Hebbal)",
    "l&t": "L&T Campus (Hebbal)",
    "lnt": "L&T Campus (Hebbal)",
    "l and t": "L&T Campus (Hebbal)",
    "ಎಲ್ & ಟಿ": "L&T Campus (Hebbal)",
    "krs": "KRS Dam (Brindavan Gardens)",
    "krs dam": "KRS Dam (Brindavan Gardens)",
    "brindavan": "KRS Dam (Brindavan Gardens)",
    "brindavan gardens": "KRS Dam (Brindavan Gardens)",
    "ಕೆಆರ್‌ಎಸ್": "KRS Dam (Brindavan Gardens)",
    "ಕೆ.ಆರ್.ಎಸ್": "KRS Dam (Brindavan Gardens)",
    "ಬೃಂದಾವನ": "KRS Dam (Brindavan Gardens)",
    "railway": "Mysuru Railway Station",
    "railway station": "Mysuru Railway Station",
    "train station": "Mysuru Railway Station",
    "ರೈಲು ನಿಲ್ದಾಣ": "Mysuru Railway Station",
    "kr hospital": "K.R. Hospital",
    "k r hospital": "K.R. Hospital",
    "ಕೆಆರ್ ಆಸ್ಪತ್ರೆ": "K.R. Hospital",
    "palace": "Mysore Palace",
    "mysore palace": "Mysore Palace",
    "ಅರಮನೆ": "Mysore Palace",
    "rto": "R.T.O. Circle",
    "ಆರ್‌ಟಿಒ": "R.T.O. Circle",
    "esi": "E.S.I. Hospital",
    "esi hospital": "E.S.I. Hospital",
    "kuvempunagar": "Kuvempunagar Complex",
    "kuvempu nagar": "Kuvempunagar Complex",
    "ಕುವೆಂಪುನಗರ": "Kuvempunagar Complex",
    "ramakrishna nagar": "Ramakrishna Nagar (H Block)",
    "ramakrishnanagar": "Ramakrishna Nagar (H Block)",
    "ರಾಮಕೃಷ್ಣ ನಗರ": "Ramakrishna Nagar (H Block)",
    "gokulam": "Gokulam 2nd Stage",
    "ಗೋಕುಲಂ": "Gokulam 2nd Stage",
    "metagalli": "Metagalli Cross",
    "ಮೇಟಗಳ್ಳಿ": "Metagalli Cross",
    "vijayanagara": "Vijayanagara Water Tank",
    "ವಿಜಯನಗರ": "Vijayanagara Water Tank",
    "hebbal": "Hebbal Industrial Area",
    "ಹೆಬ್ಬಾಳ": "Hebbal Industrial Area",
    "akashvani": "Akashvani (All India Radio)",
    "ಆಕಾಶವಾಣಿ": "Akashvani (All India Radio)",
    "vontikoppal": "Vontikoppal (Lakshmi Temple)",
    "ಒಂಟಿಕೊಪ್ಪಲು": "Vontikoppal (Lakshmi Temple)",
    "dodda gadiyara": "Dodda Gadiyara",
    "clock tower": "Dodda Gadiyara",
    "ದೊಡ್ಡ ಗಡಿಯಾರ": "Dodda Gadiyara",
    "hardinge circle": "Hardinge Circle",
    "ಹಾರ್ಡಿಂಜ್ ವೃತ್ತ": "Hardinge Circle",
    "chamundi hill": "Chamundi Betta (Chamundi Hill)",
    "chamundi betta": "Chamundi Betta (Chamundi Hill)",
    "chamundi hills": "Chamundi Betta (Chamundi Hill)",
    "chamundeshwari": "Chamundi Betta (Chamundi Hill)",
    "chamundeshwari temple": "Chamundi Betta (Chamundi Hill)",
    "chamundi": "Chamundi Betta (Chamundi Hill)",
    "ಚಾಮುಂಡಿ ಬೆಟ್ಟ": "Chamundi Betta (Chamundi Hill)",
    "ಚಾಮುಂಡಿ ಹಿಲ್": "Chamundi Betta (Chamundi Hill)",
    "ಚಾಮುಂಡೇಶ್ವರಿ": "Chamundi Betta (Chamundi Hill)",
    "ಚಾಮುಂಡಿ": "Chamundi Betta (Chamundi Hill)",
    "mysore zoo": "Mysore Zoo",
    "mysuru zoo": "Mysore Zoo",
    "zoo": "Mysore Zoo",
    "ಮೃಗಾಲಯ": "Mysore Zoo",
    "race course": "Race Course",
    "ರೇಸ್ ಕೋರ್ಸ್": "Race Course",
    "ati": "ATI / Police Bhavan",
    "police bhavan": "ATI / Police Bhavan",
    "ಎಟಿಐ": "ATI / Police Bhavan",
    "kurubarahalli": "Kurubarahalli Circle",
    "kurubarahalli circle": "Kurubarahalli Circle",
    "ಕುರುಬರಹಳ್ಳಿ": "Kurubarahalli Circle",
}


def _to_sec(val):
    if isinstance(val, timedelta):
        return int(val.total_seconds()) % 86400
    if isinstance(val, str) and ":" in val:
        p = val.split(":")
        return int(p[0]) * 3600 + int(p[1]) * 60 + (int(p[2]) if len(p) > 2 else 0)
    return 0


def _fmt_time(val):
    s = _to_sec(val)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"


def _detect_language(text, explicit_lang=None):
    if explicit_lang in ("en", "kn"):
        return explicit_lang
    # Detect Kannada Unicode range U+0C80–U+0CFF
    if any("\u0c80" <= ch <= "\u0cff" for ch in text):
        return "kn"
    return "en"


def _normalize(text):
    return re.sub(r"\s+", " ", (text or "").lower().strip())


def _find_route_numbers_in_query(text):
    supported = set(Config.SUPPORTED_ROUTE_NUMBERS)
    found = re.findall(r"\b(\d{1,4})\b", text)
    return [num for num in found if num in supported]


def _all_stops():
    return query_all(
        "SELECT id, name, name_kn, latitude, longitude, facilities, verification_status "
        "FROM bus_stops ORDER BY id ASC"
    )


def _match_stops_with_positions(raw_text, stops):
    """
    Find all mentioned stops in the query along with character positions so we can
    distinguish origin vs destination naturally.
    """
    low = _normalize(raw_text)
    hits = []  # (start_pos, length, stop_dict)
    by_name = {s["name"].lower(): s for s in stops}

    # 1. Exact alias matches (use word boundaries for short ASCII aliases so 'ati' doesn't match 'location')
    for alias, canonical_name in sorted(STOP_ALIASES.items(), key=lambda kv: -len(kv[0])):
        stop = by_name.get(canonical_name.lower())
        if not stop:
            continue
        is_ascii_short = alias.isascii() and len(alias) <= 5
        pattern = r"\b" + re.escape(alias.lower()) + r"\b" if is_ascii_short else re.escape(alias.lower())
        for m in re.finditer(pattern, low):
            hits.append((m.start(), m.end() - m.start(), stop))

    # 2. Direct DB stop name / Kannada name matches
    for stop in stops:
        candidates = [stop["name"].lower()]
        # Also match base name before parenthesis e.g. "Vontikoppal"
        base = re.sub(r"\s*\(.*?\)", "", stop["name"]).strip().lower()
        if len(base) >= 4 and base != stop["name"].lower():
            candidates.append(base)
        if stop.get("name_kn"):
            candidates.append(stop["name_kn"].lower())
            base_kn = re.sub(r"\s*\(.*?\)", "", stop["name_kn"]).strip().lower()
            if len(base_kn) >= 3:
                candidates.append(base_kn)

        for cand in candidates:
            if len(cand) < 3:
                continue
            pos = low.find(cand)
            if pos != -1:
                hits.append((pos, len(cand), stop))

    # Deduplicate overlapping hits, preferring longest match at each region
    hits.sort(key=lambda item: (item[0], -item[1]))
    chosen = []
    seen_ids = set()
    used_ranges = []
    for start, length, stop in hits:
        end = start + length
        overlaps = any(not (end <= s or start >= e) for s, e in used_ranges)
        if overlaps:
            continue
        if stop["id"] not in seen_ids:
            chosen.append((start, stop))
            seen_ids.add(stop["id"])
            used_ranges.append((start, end))

    chosen.sort(key=lambda item: item[0])
    return [item[1] for item in chosen]


def _get_route_with_stops(route_id):
    route = query_one("SELECT * FROM bus_routes WHERE id = %s", (route_id,))
    if not route:
        return None, [], None
    stops = query_all(
        """
        SELECT rss.sequence_no, rss.distance_from_prev_km,
               s.id AS stop_id, s.name, s.name_kn, s.latitude, s.longitude,
               s.facilities, s.verification_status
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s
        ORDER BY rss.sequence_no ASC
        """,
        (route_id,),
    )
    has_all_dist = all(s["distance_from_prev_km"] is not None for s in stops) and len(stops) > 1
    total_km = round(sum(float(s["distance_from_prev_km"] or 0) for s in stops), 2) if has_all_dist else None
    serialized = [
        {
            "stop_id": s["stop_id"],
            "name": s["name"],
            "name_kn": s.get("name_kn") or "",
            "sequence_no": s["sequence_no"],
            "latitude": float(s["latitude"]) if s["latitude"] is not None else None,
            "longitude": float(s["longitude"]) if s["longitude"] is not None else None,
            "facilities": s.get("facilities") or "",
            "distance_from_prev_km": float(s["distance_from_prev_km"]) if s["distance_from_prev_km"] is not None else None,
            "verification_status": s.get("verification_status") or "needs_verification",
        }
        for s in stops
    ]
    return route, serialized, total_km


def _upcoming_departures_for_stop(route_id, stop_id, limit=4):
    rows = query_all(
        "SELECT arrival_time, departure_time FROM bus_schedules "
        "WHERE route_id = %s AND stop_id = %s ORDER BY departure_time ASC",
        (route_id, stop_id),
    )
    if not rows:
        return [], False
    now = now_ist()
    now_sec = now.hour * 3600 + now.minute * 60 + now.second
    upcoming = [_fmt_time(r["departure_time"]) for r in rows if _to_sec(r["departure_time"]) >= now_sec]
    if upcoming:
        return upcoming[:limit], True
    return [_fmt_time(r["departure_time"]) for r in rows[:limit]], False


def _handle_route_lookup(route_num, lang):
    routes = query_all(
        "SELECT * FROM bus_routes WHERE route_number = %s AND is_active = 1 ORDER BY id ASC",
        (route_num,),
    )
    if not routes:
        msg = (
            f"Route {route_num} is not available in the database."
            if lang == "en"
            else f"ಮಾರ್ಗ {route_num} ಡೇಟಾಬೇಸ್‌ನಲ್ಲಿ ಲಭ್ಯವಿಲ್ಲ."
        )
        return {"intent": "route_info", "reply": msg, "language": lang, "cards": []}

    primary, stops, total_km = _get_route_with_stops(routes[0]["id"])
    snap = get_live_tracking_snapshot(route_number=route_num)
    stop_names = [s["name_kn"] or s["name"] if lang == "kn" else s["name"] for s in stops]
    dist_txt = f"{total_km:.2f} km" if total_km is not None else ("Data not yet verified" if lang == "en" else "ಡೇಟಾ ಇನ್ನೂ ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ")

    sample_deps, is_up = _upcoming_departures_for_stop(primary["id"], stops[0]["stop_id"], limit=4) if stops else ([], False)
    if sample_deps:
        timing_txt = (
            f"{'Next departures' if is_up else 'First departures'}: {', '.join(sample_deps)}"
            if lang == "en"
            else f"{'ಮುಂದಿನ ಹೊರಡುವ ಸಮಯ' if is_up else 'ಮೊದಲ ಹೊರಡುವ ಸಮಯ'}: {', '.join(sample_deps)}"
        )
    else:
        timing_txt = (
            "Detailed stop timings: Data not yet verified."
            if lang == "en"
            else "ವಿವರವಾದ ನಿಲ್ದಾಣದ ಸಮಯ: ಡೇಟಾ ಇನ್ನೂ ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ."
        )

    gps_txt = (
        f"Live GPS: {snap['summary_message']}"
        if lang == "en"
        else ("ಲೈವ್ GPS ಲಭ್ಯವಿಲ್ಲ — ಅಧಿಕೃತ GPS ಫೀಡ್ ಸಂಪರ್ಕವಾಗಿಲ್ಲ." if not snap["live_gps_available"] else f"ಲೈವ್ GPS: {snap['active_buses']} ಬಸ್ ಸಕ್ರಿಯವಾಗಿದೆ.")
    )

    if lang == "en":
        reply = (
            f"Route {primary['route_number']} ({primary['direction']}): "
            f"{primary['start_point']} → {primary['destination']}.\n"
            f"Stops ({len(stops)}): {' → '.join(stop_names)}.\n"
            f"Distance: {dist_txt}. Platform: {primary.get('platform_info') or 'Data not yet verified'}.\n"
            f"{timing_txt}\n{gps_txt}"
        )
    else:
        reply = (
            f"ಮಾರ್ಗ {primary['route_number']} ({primary['direction']}): "
            f"{primary['start_point']} → {primary['destination']}.\n"
            f"ನಿಲ್ದಾಣಗಳು ({len(stops)}): {' → '.join(stop_names)}.\n"
            f"ದೂರ: {dist_txt}.\n{timing_txt}\n{gps_txt}"
        )

    return {
        "intent": "route_info",
        "language": lang,
        "reply": reply,
        "route": {
            "id": primary["id"],
            "route_number": primary["route_number"],
            "direction": primary["direction"],
            "start_point": primary["start_point"],
            "destination": primary["destination"],
            "platform_info": primary.get("platform_info") or "Data not yet verified",
            "operating_hours": primary.get("operating_hours") or "Data not yet verified",
            "fare_info": primary.get("fare_info") or "Data not yet verified",
            "verification_status": primary.get("verification_status"),
            "source_note": primary.get("source_note") or "",
            "total_distance_km": total_km,
            "stops": stops,
        },
        "map_stops": [s for s in stops if s["latitude"] is not None and s["longitude"] is not None],
        "tracking_status": snap,
        "suggested_view": "routes",
    }


def _handle_journey_search(from_stop, to_stop, lang):
    matches = query_all(
        """
        SELECT r.id, r.route_number, r.start_point, r.destination, r.direction,
               r.verification_status, r.platform_info, r.operating_hours, r.fare_info,
               rs_f.sequence_no AS from_seq, rs_t.sequence_no AS to_seq
        FROM bus_routes r
        JOIN route_stop_sequence rs_f ON rs_f.route_id = r.id AND rs_f.stop_id = %s
        JOIN route_stop_sequence rs_t ON rs_t.route_id = r.id AND rs_t.stop_id = %s
        WHERE rs_f.sequence_no < rs_t.sequence_no AND r.is_active = 1
        ORDER BY (rs_t.sequence_no - rs_f.sequence_no) ASC
        """,
        (from_stop["id"], to_stop["id"]),
    )

    if not matches:
        reply = (
            f"No direct bus route found from {from_stop['name']} to {to_stop['name']} among the 5 supported Mysuru routes (119, 116, 62, 303, 201)."
            if lang == "en"
            else f"{from_stop.get('name_kn') or from_stop['name']} ಇಂದ {to_stop.get('name_kn') or to_stop['name']} ಗೆ ಬೆಂಬಲಿತ 5 ಮೈಸೂರು ಮಾರ್ಗಗಳಲ್ಲಿ (119, 116, 62, 303, 201) ನೇರ ಬಸ್ ಮಾರ್ಗ ಕಂಡುಬಂದಿಲ್ಲ."
        )
        return {
            "intent": "journey",
            "found": False,
            "language": lang,
            "reply": reply,
            "from_stop": from_stop,
            "to_stop": to_stop,
        }

    chosen = matches[0]
    seg_rows = query_all(
        """
        SELECT rss.sequence_no, rss.distance_from_prev_km,
               s.id AS stop_id, s.name, s.name_kn, s.latitude, s.longitude, s.facilities
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s AND rss.sequence_no BETWEEN %s AND %s
        ORDER BY rss.sequence_no ASC
        """,
        (chosen["id"], chosen["from_seq"], chosen["to_seq"]),
    )

    seg_stops = [
        {
            "stop_id": r["stop_id"],
            "name": r["name"],
            "name_kn": r.get("name_kn") or "",
            "sequence_no": r["sequence_no"],
            "latitude": float(r["latitude"]) if r["latitude"] is not None else None,
            "longitude": float(r["longitude"]) if r["longitude"] is not None else None,
            "facilities": r.get("facilities") or "",
        }
        for r in seg_rows
    ]
    intermediates = seg_stops[1:-1]

    all_dist_ok = all(r["distance_from_prev_km"] is not None for r in seg_rows[1:]) and len(seg_rows) > 1
    distance_km = round(sum(float(r["distance_from_prev_km"]) for r in seg_rows[1:]), 2) if all_dist_ok else None
    est_min = None
    if distance_km is not None:
        est_min = max(1, round((distance_km / Config.AVG_BUS_SPEED_KMH) * 60.0 + len(intermediates) * Config.HALT_TIME_MIN))

    deps, is_up = _upcoming_departures_for_stop(chosen["id"], from_stop["id"], limit=4)
    alt_numbers = sorted({m["route_number"] for m in matches[1:] if m["route_number"] != chosen["route_number"]})
    snap = get_live_tracking_snapshot(route_number=chosen["route_number"])

    dist_label = f"{distance_km:.2f} km" if distance_km is not None else "Data not yet verified"
    time_label = f"~{est_min} min (estimated)" if est_min is not None else "Data not yet verified"
    dep_label = (
        f"{'Upcoming' if is_up else 'Earliest'} departures: {', '.join(deps)}"
        if deps
        else "Scheduled stop timings: Data not yet verified"
    )
    alt_label = f" Alternative route(s): {', '.join(alt_numbers)}." if alt_numbers else ""

    if lang == "en":
        reply = (
            f"Best direct bus from {from_stop['name']} to {to_stop['name']}: "
            f"Route {chosen['route_number']} ({chosen['direction']}).{alt_label}\n"
            f"Board at: {from_stop['name']} → Alight at: {to_stop['name']} "
            f"({len(intermediates)} intermediate stop(s)).\n"
            f"Distance: {dist_label} | Travel time: {time_label}.\n"
            f"{dep_label}.\n"
            f"Real-time tracking: {snap['summary_message']}"
        )
    else:
        reply = (
            f"{from_stop.get('name_kn') or from_stop['name']} ಇಂದ {to_stop.get('name_kn') or to_stop['name']} ಗೆ ಉತ್ತಮ ನೇರ ಬಸ್: "
            f"ಮಾರ್ಗ {chosen['route_number']} ({chosen['direction']}).\n"
            f"ಮಧ್ಯಂತರ ನಿಲ್ದಾಣಗಳು: {len(intermediates)}.\n"
            f"ದೂರ: {dist_label} | ಅಂದಾಜು ಸಮಯ: {time_label}.\n"
            f"{dep_label}.\n"
            f"ಲೈವ್ GPS: {'ಲಭ್ಯವಿದೆ' if snap['live_gps_available'] else 'ಲೈವ್ GPS ಲಭ್ಯವಿಲ್ಲ'}."
        )

    return {
        "intent": "journey",
        "found": True,
        "language": lang,
        "reply": reply,
        "route": {
            "id": chosen["id"],
            "route_number": chosen["route_number"],
            "direction": chosen["direction"],
            "start_point": chosen["start_point"],
            "destination": chosen["destination"],
            "verification_status": chosen["verification_status"],
            "fare_info": chosen.get("fare_info") or "Data not yet verified",
        },
        "alternative_routes": alt_numbers,
        "from_stop": from_stop,
        "to_stop": to_stop,
        "intermediate_stops": intermediates,
        "distance_km": distance_km,
        "estimated_minutes": est_min,
        "departures": deps,
        "map_stops": [s for s in seg_stops if s["latitude"] is not None and s["longitude"] is not None],
        "tracking_status": snap,
        "suggested_view": "suggest",
    }


def _handle_stop_lookup(stop, lang):
    routes = query_all(
        """
        SELECT r.id, r.route_number, r.direction, r.start_point, r.destination
        FROM route_stop_sequence rss
        JOIN bus_routes r ON r.id = rss.route_id
        WHERE rss.stop_id = %s AND r.is_active = 1
        ORDER BY r.route_number ASC, r.id ASC
        """,
        (stop["id"],),
    )
    route_nums = sorted({r["route_number"] for r in routes})
    if not route_nums:
        msg = (
            f"{stop['name']} is in the database, but no supported route is currently assigned."
            if lang == "en"
            else f"{stop.get('name_kn') or stop['name']} ಡೇಟಾಬೇಸ್‌ನಲ್ಲಿದೆ, ಆದರೆ ಯಾವುದೇ ಮಾರ್ಗವನ್ನು ನಿಗದಿಪಡಿಸಲಾಗಿಲ್ಲ."
        )
        return {"intent": "stop_info", "language": lang, "reply": msg, "stop": stop, "routes": []}

    fac = stop.get("facilities") or "Data not yet verified"
    if lang == "en":
        reply = (
            f"{stop['name']} is served by Mysuru bus route(s): {', '.join(route_nums)}.\n"
            f"Facilities: {fac}."
        )
    else:
        reply = (
            f"{stop.get('name_kn') or stop['name']} ನಿಲ್ದಾಣದಲ್ಲಿ ಸೇವೆ ನೀಡುವ ಮಾರ್ಗಗಳು: {', '.join(route_nums)}.\n"
            f"ಸೌಲಭ್ಯಗಳು: {fac}."
        )

    return {
        "intent": "stop_info",
        "language": lang,
        "reply": reply,
        "stop": {
            "id": stop["id"],
            "name": stop["name"],
            "name_kn": stop.get("name_kn") or "",
            "latitude": float(stop["latitude"]) if stop["latitude"] is not None else None,
            "longitude": float(stop["longitude"]) if stop["longitude"] is not None else None,
            "facilities": fac,
        },
        "routes": routes,
        "map_stops": (
            [{
                "stop_id": stop["id"],
                "name": stop["name"],
                "latitude": float(stop["latitude"]),
                "longitude": float(stop["longitude"]),
                "facilities": fac,
            }]
            if stop["latitude"] is not None and stop["longitude"] is not None
            else []
        ),
    }


def _handle_nearby(lat, lon, lang):
    if lat is None or lon is None:
        msg = (
            "Please allow location access in Nearby Bus Stops (or click 'Share My Location' here) so I can find the nearest verified Mysuru bus stop."
            if lang == "en"
            else "ನಿಮ್ಮ ಹತ್ತಿರದ ಬಸ್ ನಿಲ್ದಾಣವನ್ನು ಹುಡುಕಲು ದಯವಿಟ್ಟು ಸ್ಥಳ ಅನುಮತಿಯನ್ನು ನೀಡಿ ಅಥವಾ 'ಹತ್ತಿರದ ನಿಲ್ದಾಣಗಳು' ವಿಭಾಗವನ್ನು ಬಳಸಿ."
        )
        return {"intent": "nearby", "language": lang, "reply": msg, "needs_location": True, "suggested_view": "nearby"}

    stops = _all_stops()
    scored = []
    for s in stops:
        if s["latitude"] is None or s["longitude"] is None:
            continue
        d = haversine_km(lat, lon, float(s["latitude"]), float(s["longitude"]))
        scored.append((d, s))
    scored.sort(key=lambda x: x[0])
    top = scored[:3]
    if not top:
        return {"intent": "nearby", "language": lang, "reply": "No bus stop coordinates found.", "map_stops": []}

    lines = [
        f"{idx+1}. {s['name_kn'] or s['name'] if lang == 'kn' else s['name']} ({d:.2f} km)"
        for idx, (d, s) in enumerate(top)
    ]
    header = "Nearest verified Mysuru bus stops to your location:\n" if lang == "en" else "ನಿಮ್ಮ ಸ್ಥಳಕ್ಕೆ ಹತ್ತಿರದ ಪರಿಶೀಲಿಸಿದ ಮೈಸೂರು ಬಸ್ ನಿಲ್ದಾಣಗಳು:\n"
    return {
        "intent": "nearby",
        "language": lang,
        "reply": header + "\n".join(lines),
        "map_stops": [
            {
                "stop_id": s["id"],
                "name": s["name"],
                "latitude": float(s["latitude"]),
                "longitude": float(s["longitude"]),
                "distance_km": round(d, 2),
            }
            for d, s in top
        ],
        "suggested_view": "nearby",
    }


def _handle_tracking_status(route_num, lang):
    snap = get_live_tracking_snapshot(route_number=route_num)
    target = f"Route {route_num}" if route_num else "supported Mysuru routes (119, 116, 62, 303, 201)"
    overall = snap.get("overall_status", "UNCONFIGURED")

    # Fetch verified route details from database when a specific route is requested
    route_row = None
    route_stops = []
    total_km = None
    if route_num:
        r_info = query_one(
            "SELECT id FROM bus_routes WHERE route_number = %s AND direction = 'Outbound' AND is_active = 1 LIMIT 1",
            (str(route_num),),
        )
        if not r_info:
            r_info = query_one(
                "SELECT id FROM bus_routes WHERE route_number = %s AND is_active = 1 LIMIT 1",
                (str(route_num),),
            )
        if r_info:
            route_row, route_stops, total_km = _get_route_with_stops(r_info["id"])

    active_buses = [b for b in snap.get("buses", []) if b["status_label"] == "LIVE" and b["latitude"] is not None]
    stale_buses = [b for b in snap.get("buses", []) if b["status_label"] == "STALE" and b["latitude"] is not None]
    first_bus = active_buses[0] if active_buses else (stale_buses[0] if stale_buses else (snap["buses"][0] if snap.get("buses") else None))

    # Do NOT return UNCONFIGURED if valid recent GPS data is actually present
    if active_buses:
        overall = "LIVE"
    elif stale_buses:
        overall = "STALE"

    # Build clean route title & provisional platform note (especially Route 201 vs V-201L)
    if str(route_num) == "201":
        route_title = "Route 201 – Chamundi Betta / Chamundi Hill"
        distinction_note = (
            "Standard Route 201 (CBS ↔ Chamundi Betta) — distinct from AC Volvo V-201L (Infosys/L&T)."
            if lang == "en"
            else "ಸಾಮಾನ್ಯ ಮಾರ್ಗ 201 (CBS ↔ ಚಾಮುಂಡಿ ಬೆಟ್ಟ) — AC ವೋಲ್ವೋ V-201L (ಇನ್ಫೋಸಿಸ್/L&T) ಗಿಂತ ಭಿನ್ನವಾಗಿದೆ."
        )
    elif route_row:
        route_title = f"Route {route_row['route_number']} – {route_row['start_point']} ↔ {route_row['destination']}"
        distinction_note = ""
    else:
        route_title = "Mysuru Transit Supported Routes (119, 116, 62, 303, 201)"
        distinction_note = ""

    raw_platform = (route_row.get("platform_info") if route_row else "") or ""
    platform_provisional = bool(raw_platform and ("23" in raw_platform or "subject to" in raw_platform.lower() or "varies" in raw_platform.lower()))
    if str(route_num) == "201":
        platform_display = (
            "Platform 23 (Provisional — subject to KSRTC confirmation)"
            if lang == "en"
            else "ಪ್ಲಾಟ್‌ಫಾರ್ಮ್ 23 (ತಾತ್ಕಾಲಿಕ — KSRTC ದೃಢೀಕರಣಕ್ಕೆ ಒಳಪಟ್ಟಿದೆ)"
        )
        platform_provisional = True
    else:
        platform_display = raw_platform or ("Data not yet verified" if lang == "en" else "ಡೇಟಾ ಇನ್ನೂ ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ")

    setup_steps = []
    if overall == "UNCONFIGURED":
        setup_steps = (
            [
                "Configure GPS_INGEST_API_KEY in server environment.",
                "Register the bus and generate a GPS device token in Admin → Fleet & Buses.",
                "Connect a GPS-enabled smartphone (/driver-gps) or authorised bus GPS device.",
                "Start transmitting actual GPS coordinates through the secure GPS API.",
            ]
            if lang == "en"
            else [
                "ಸರ್ವರ್ ಪರಿಸರದಲ್ಲಿ GPS_INGEST_API_KEY ಕಾನ್ಫಿಗರ್ ಮಾಡಿ.",
                "Admin → Fleet & Buses ನಲ್ಲಿ ಬಸ್ ಮತ್ತು GPS device token ನೋಂದಾಯಿಸಿ.",
                "GPS ಸಕ್ರಿಯ ಸ್ಮಾರ್ಟ್‌ಫೋನ್ (/driver-gps) ಅಥವಾ ಅಧಿಕೃತ GPS ಸಾಧನ ಸಂಪರ್ಕಿಸಿ.",
                "ಸುರಕ್ಷಿತ GPS API ಮೂಲಕ ನೈಜ GPS ಸ್ಥಳಗಳನ್ನು ಕಳುಹಿಸಲು ಪ್ರಾರಂಭಿಸಿ.",
            ]
        )

    # Map payload: show live bus pin + route stops when active/stale; verified route stops when offline/unconfigured
    route_map_stops = [s for s in route_stops if s["latitude"] is not None and s["longitude"] is not None]
    live_bus_point = None
    map_url = None
    bus_payload = None

    if active_buses:
        b = active_buses[0]
        loc = b.get("location_context") or {}
        near = f" near {loc['nearest_stop_name']}" if loc.get("nearest_stop_name") else ""
        spd = f", speed {b['speed_kmh']:.1f} km/h" if b.get("speed_kmh") is not None else ""
        map_url = f"https://www.google.com/maps?q={b['latitude']:.6f},{b['longitude']:.6f}"
        reply = (
            f"[LIVE] {b['bus_number']} ({route_title}) is currently at ({b['latitude']:.5f}, {b['longitude']:.5f}){near}{spd}. "
            f"Last updated: {b['last_updated']}."
            if lang == "en"
            else f"[LIVE] {b['bus_number']} ({route_title}) ಪ್ರಸ್ತುತ ({b['latitude']:.5f}, {b['longitude']:.5f}) ಸ್ಥಳದಲ್ಲಿದೆ{spd}. ಕೊನೆಯ ಅಪ್‌ಡೇಟ್: {b['last_updated']}."
        )
        live_bus_point = {
            "bus_id": b["bus_id"],
            "bus_number": b["bus_number"],
            "route_number": b["route_number"],
            "latitude": b["latitude"],
            "longitude": b["longitude"],
            "speed_kmh": b.get("speed_kmh"),
            "last_updated": b.get("last_updated"),
            "status_label": "LIVE",
        }
        bus_payload = {**live_bus_point, "nearest_stop_name": loc.get("nearest_stop_name")}
    elif stale_buses:
        b = stale_buses[0]
        loc = b.get("location_context") or {}
        map_url = f"https://www.google.com/maps?q={b['latitude']:.6f},{b['longitude']:.6f}"
        reply = (
            f"[STALE] {b['bus_number']} ({route_title}) has stopped sending fresh updates. "
            f"Last known coordinates: ({b['latitude']:.5f}, {b['longitude']:.5f}) at {b['last_updated']}."
            if lang == "en"
            else f"[STALE] {b['bus_number']} ({route_title}) ಇತ್ತೀಚಿನ ಸಿಗ್ನಲ್ ಕಳುಹಿಸಿಲ್ಲ. ಕೊನೆಯ ಸ್ಥಳ: ({b['latitude']:.5f}, {b['longitude']:.5f}) ಸಮಯ {b['last_updated']}."
        )
        live_bus_point = {
            "bus_id": b["bus_id"],
            "bus_number": b["bus_number"],
            "route_number": b["route_number"],
            "latitude": b["latitude"],
            "longitude": b["longitude"],
            "speed_kmh": b.get("speed_kmh"),
            "last_updated": b.get("last_updated"),
            "status_label": "STALE",
        }
        bus_payload = {**live_bus_point, "nearest_stop_name": loc.get("nearest_stop_name")}
    elif overall == "OFFLINE":
        reply = (
            f"[OFFLINE] GPS device/API is configured for {target}, but no bus is currently transmitting live coordinates. "
            "No bus position or operating claim is invented."
            if lang == "en"
            else f"[OFFLINE] {target} ಗೆ GPS ಸಾಧನ ಸಿದ್ಧವಾಗಿದೆ, ಆದರೆ ಪ್ರಸ್ತುತ ಯಾವುದೇ ಬಸ್ ಲೈವ್ ಸಿಗ್ನಲ್ ಕಳುಹಿಸುತ್ತಿಲ್ಲ."
        )
        if first_bus:
            bus_payload = {"bus_number": first_bus["bus_number"], "status_label": "OFFLINE", "latitude": None, "longitude": None}
    else:
        reply = (
            f"[UNCONFIGURED] Live GPS is not yet configured for {target}. "
            "Historical uploads remain separate and are never displayed as live locations."
            if lang == "en"
            else f"[UNCONFIGURED] {target} ಗೆ ಲೈವ್ GPS ಇನ್ನೂ ಕಾನ್ಫಿಗರ್ ಮಾಡಲಾಗಿಲ್ಲ. ಐತಿಹಾಸಿಕ ಅಪ್‌ಲೋಡ್‌ಗಳನ್ನು ಲೈವ್ ಸ್ಥಳವೆಂದು ತೋರಿಸಲಾಗುವುದಿಲ್ಲ."
        )
        if first_bus:
            bus_payload = {"bus_number": first_bus["bus_number"], "status_label": "UNCONFIGURED", "latitude": None, "longitude": None}

    tracking_card = {
        "route_id": route_row["id"] if route_row else None,
        "route_number": str(route_num) if route_num else None,
        "route_title": route_title,
        "direction": route_row["direction"] if route_row else "",
        "boarding_location": route_row["start_point"] if route_row else "Mysuru City Bus Stand (CBS)",
        "destination": route_row["destination"] if route_row else "",
        "intermediate_stops": [s["name_kn"] or s["name"] if lang == "kn" else s["name"] for s in route_stops[1:-1]],
        "platform_info": platform_display,
        "platform_provisional": platform_provisional,
        "verification_status": route_row.get("verification_status") if route_row else None,
        "distinction_note": distinction_note,
        "overall_status": overall,
        "stops_count": len(route_stops),
        "total_distance_km": total_km,
        "bus": bus_payload,
        "map_url": map_url,
        "setup_steps": setup_steps,
        "historical_note": (
            "Historical uploads remain separate and are never displayed as live locations."
            if lang == "en"
            else "ಐತಿಹಾಸಿಕ ಅಪ್‌ಲೋಡ್‌ಗಳು ಪ್ರತ್ಯೇಕವಾಗಿರುತ್ತವೆ ಮತ್ತು ಲೈವ್ ಸ್ಥಳವೆಂದು ತೋರಿಸಲಾಗುವುದಿಲ್ಲ."
        ),
    }

    return {
        "intent": "tracking",
        "language": lang,
        "overall_status": overall,
        "reply": reply,
        "tracking_card": tracking_card,
        "live_bus_point": live_bus_point,
        "route": {
            "id": route_row["id"],
            "route_number": route_row["route_number"],
            "direction": route_row["direction"],
        } if route_row else None,
        "map_stops": route_map_stops,
        "tracking_status": snap,
        "suggested_view": "tracking",
    }


def process_assistant_query(message, language=None, user_lat=None, user_lon=None):
    """
    Main entry point for the database-backed Intelligent Bus Assistant.
    Uses rule-based NLP by default; delegates to AIAssistantAdapter when enabled.
    """
    text = (message or "").strip()
    lang = _detect_language(text, language)

    if not text:
        return {
            "intent": "help",
            "language": lang,
            "reply": (
                "Ask me about Mysuru bus routes 119, 116, 62, 303, or 201 — e.g., 'How can I travel from Mysuru City Bus Stand to Infosys?' or 'Show me route 119.'"
                if lang == "en"
                else "ಮೈಸೂರು ಬಸ್ ಮಾರ್ಗಗಳಾದ 119, 116, 62, 303, ಅಥವಾ 201 ಬಗ್ಗೆ ಕೇಳಿ — ಉದಾ: 'ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣದಿಂದ ಇನ್ಫೋಸಿಸ್‌ಗೆ ಹೇಗೆ ಹೋಗುವುದು?'"
            ),
            "engine": "rule_based",
        }

    # Future AI API hook
    adapter = AIAssistantAdapter()
    if adapter.is_enabled():
        ai_resp = adapter.answer(text, language=lang)
        if ai_resp:
            return ai_resp

    low = _normalize(text)
    stops = _all_stops()
    matched_routes = _find_route_numbers_in_query(low)
    matched_stops = _match_stops_with_positions(text, stops)

    # Intent flags (English + Kannada)
    asks_nearby = any(k in low for k in ("nearest", "nearby", "closest", "near me", "ಹತ್ತಿರ", "ಸಮೀಪ"))
    asks_tracking = any(k in low for k in (
        "live", "track", "tracking", "tracked", "gps", "eta", "estimated arrival",
        "where is", "now", "last updated", "currently", "location", "available", "running",
        "ಲೈವ್", "ಟ್ರ್ಯಾಕ್", "ಎಲ್ಲಿದೆ", "ಅಪ್‌ಡೇಟ್", "ಸ್ಥಳ", "ಲಭ್ಯ", "ಓಡುತ್ತಿದೆ",
    ))
    asks_all_routes = any(k in low for k in ("all routes", "which routes", "supported routes", "list routes", "ಯಾವ ಬಸ್", "ಎಲ್ಲಾ ಮಾರ್ಗ"))

    if asks_nearby and len(matched_stops) == 0:
        res = _handle_nearby(user_lat, user_lon, lang)
        res["engine"] = "rule_based"
        return res

    # If user asks live position / tracking status for a route or Chamundi Betta
    if asks_tracking:
        rn = matched_routes[0] if matched_routes else None
        if not rn and len(matched_stops) == 1 and matched_stops[0]["name"] == "Chamundi Betta (Chamundi Hill)":
            rn = "201"
        if rn or not matched_stops:
            res = _handle_tracking_status(rn, lang)
            res["engine"] = "rule_based"
            return res

    # If user gave >= 2 stops, treat as journey planning ("from A to B")
    if len(matched_stops) >= 2:
        res = _handle_journey_search(matched_stops[0], matched_stops[1], lang)
        res["engine"] = "rule_based"
        return res

    # If user asked for a specific supported route number (119, 116, 62, 303, 201)
    if matched_routes:
        res = _handle_route_lookup(matched_routes[0], lang)
        # If they also asked where to board or mentioned 1 stop, append stop detail
        if len(matched_stops) == 1:
            stop = matched_stops[0]
            route_ids = [r["id"] for r in query_all("SELECT id FROM bus_routes WHERE route_number = %s", (matched_routes[0],))]
            serves = False
            for rid in route_ids:
                if query_one("SELECT id FROM route_stop_sequence WHERE route_id = %s AND stop_id = %s", (rid, stop["id"])):
                    serves = True
                    break
            extra = (
                f"\nStop check: Route {matched_routes[0]} {'serves' if serves else 'does not directly stop at'} {stop['name']}."
                if lang == "en"
                else f"\nನಿಲ್ದಾಣ ಪರಿಶೀಲನೆ: ಮಾರ್ಗ {matched_routes[0]} {stop.get('name_kn') or stop['name']} ನಿಲ್ದಾಣದಲ್ಲಿ {'ನಿಲುಗಡೆ ಇದೆ' if serves else 'ನೇರ ನಿಲುಗಡೆ ಇಲ್ಲ'}."
            )
            res["reply"] += extra
        res["engine"] = "rule_based"
        return res

    # Check if user asked specifically where to board the Chamundi Hill bus or how to reach Chamundi Betta
    if len(matched_stops) == 1 and matched_stops[0]["name"] == "Chamundi Betta (Chamundi Hill)":
        asks_board_or_reach = any(k in low for k in ("board", "how can i reach", "how to reach", "how to go", "which bus", "goes to", "ಹೇಗೆ", "ಎಲ್ಲಿ", "ಯಾವ ಬಸ್"))
        if asks_board_or_reach:
            res = _handle_route_lookup("201", lang)
            extra = (
                "\nBoarding: Standard Route 201 (Chamundi Betta / Chamundi Hill) departs from Mysuru City Bus Stand (CBS) — typically Platform 23 (subject to KSRTC updates). Not to be confused with AC Volvo V-201L."
                if lang == "en"
                else "\nಹತ್ತುವ ನಿಲ್ದಾಣ: ಸಾಮಾನ್ಯ ಮಾರ್ಗ 201 (ಚಾಮುಂಡಿ ಬೆಟ್ಟ / ಚಾಮುಂಡಿ ಹಿಲ್) ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣ (CBS) ಪ್ಲಾಟ್‌ಫಾರ್ಮ್ 23 ರಿಂದ ಹೊರಡುತ್ತದೆ. ಇದನ್ನು V-201L ಜೊತೆ ಗೊಂದಲ ಮಾಡಿಕೊಳ್ಳಬೇಡಿ."
            )
            res["reply"] += extra
            res["engine"] = "rule_based"
            return res

    # If user mentioned 1 stop ("which bus serves Infosys?")
    if len(matched_stops) == 1:
        res = _handle_stop_lookup(matched_stops[0], lang)
        res["engine"] = "rule_based"
        return res

    # Check if user asked about an unsupported route number
    other_nums = re.findall(r"\b(\d{1,4})\b", low)
    if other_nums and not matched_routes:
        reply = (
            f"Route {other_nums[0]} is not currently supported. MYSURU TRANSIT currently covers ONLY Mysuru routes: 119, 116, 62, 303, and 201."
            if lang == "en"
            else f"ಮಾರ್ಗ {other_nums[0]} ಪ್ರಸ್ತುತ ಬೆಂಬಲಿತವಾಗಿಲ್ಲ. MYSURU TRANSIT ಕೇವಲ ಮೈಸೂರು ಮಾರ್ಗಗಳಾದ 119, 116, 62, 303 ಮತ್ತು 201 ಅನ್ನು ಮಾತ್ರ ಬೆಂಬಲಿಸುತ್ತದೆ."
        )
        return {"intent": "unsupported", "language": lang, "reply": reply, "engine": "rule_based"}

    if asks_all_routes:
        routes = query_all(
            "SELECT DISTINCT route_number, start_point, destination FROM bus_routes WHERE direction = 'Outbound' AND is_active = 1 ORDER BY route_number ASC"
        )
        lines = [f"• Route {r['route_number']}: {r['start_point']} → {r['destination']}" for r in routes]
        header = "Supported Mysuru Bus Routes:\n" if lang == "en" else "ಬೆಂಬಲಿತ ಮೈಸೂರು ಬಸ್ ಮಾರ್ಗಗಳು:\n"
        return {"intent": "list_routes", "language": lang, "reply": header + "\n".join(lines), "engine": "rule_based"}

    # Helpful fallback with supported scope
    reply = (
        "I couldn't match a specific stop or route in your question. MYSURU TRANSIT supports Mysuru routes 119, 116, 62, 303, and 201. "
        "Try asking:\n• How can I travel from Mysuru City Bus Stand to Infosys?\n• Show me route 119.\n• Which bus serves Kuvempunagar?\n• Is route 303 currently being tracked?"
        if lang == "en"
        else "ನಿಮ್ಮ ಪ್ರಶ್ನೆಯಲ್ಲಿ ನಿರ್ದಿಷ್ಟ ನಿಲ್ದಾಣ ಅಥವಾ ಮಾರ್ಗವನ್ನು ಗುರುತಿಸಲಾಗಲಿಲ್ಲ. MYSURU TRANSIT ಮೈಸೂರು ಮಾರ್ಗಗಳಾದ 119, 116, 62, 303 ಮತ್ತು 201 ಅನ್ನು ಬೆಂಬಲಿಸುತ್ತದೆ. ಉದಾಹರಣೆಗೆ:\n• ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣದಿಂದ ಇನ್ಫೋಸಿಸ್‌ಗೆ ಹೇಗೆ ಹೋಗುವುದು?\n• ಮಾರ್ಗ 119 ತೋರಿಸಿ.\n• ಕುವೆಂಪುನಗರಕ್ಕೆ ಯಾವ ಬಸ್ ಹೋಗುತ್ತದೆ?"
    )
    return {"intent": "fallback", "language": lang, "reply": reply, "engine": "rule_based"}
