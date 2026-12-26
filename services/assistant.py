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
from services.timetable import (
    calculate_journey_eta,
    fmt_ampm,
    get_buses_for_route,
    get_next_buses_for_stop,
    get_route_timetable,
    haversine_km,
    now_ist,
)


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
    buses = get_buses_for_route(route_number=route_num)
    tt, _ = get_route_timetable(primary["id"], day_filter="Today")
    stop_names = [s["name_kn"] or s["name"] if lang == "kn" else s["name"] for s in stops]
    dist_txt = f"{total_km:.2f} km" if total_km is not None else ("Not listed" if lang == "en" else "ಲಭ್ಯವಿಲ್ಲ")

    sample_deps, is_up = _upcoming_departures_for_stop(primary["id"], stops[0]["stop_id"], limit=4) if stops else ([], False)
    if sample_deps:
        timing_txt = (
            f"Scheduled {'upcoming' if is_up else 'earliest'} departures: {', '.join(sample_deps)} ({tt['trip_count'] if tt else 0} trip(s) today — Scheduled Timetable, NOT live GPS)."
            if lang == "en"
            else f"ನಿಗದಿತ {'ಮುಂದಿನ' if is_up else 'ಮೊದಲ'} ಹೊರಡುವ ಸಮಯ: {', '.join(sample_deps)} (ಇದು ನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ, ಲೈವ್ GPS ಅಲ್ಲ)."
        )
    else:
        timing_txt = (
            "No published timetable entries recorded for this route yet."
            if lang == "en"
            else "ಈ ಮಾರ್ಗಕ್ಕೆ ಇನ್ನೂ ನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ ದಾಖಲಾಗಿಲ್ಲ."
        )

    bus_txt = (
        f"Assigned buses: {', '.join(b['bus_number'] for b in buses)}."
        if buses
        else ("Assigned buses: None listed yet." if lang == "en" else "ನಿಯೋಜಿತ ಬಸ್‌ಗಳು: ಇನ್ನೂ ದಾಖಲಾಗಿಲ್ಲ.")
    )

    if lang == "en":
        reply = (
            f"Route {primary['route_number']} ({primary['direction']}): "
            f"{primary['start_point']} → {primary['destination']}.\n"
            f"Stops ({len(stops)}): {' → '.join(stop_names)}.\n"
            f"Distance: {dist_txt}. Platform: {primary.get('platform_info') or 'Check at CBS'}.\n"
            f"{bus_txt}\n{timing_txt}"
        )
    else:
        reply = (
            f"ಮಾರ್ಗ {primary['route_number']} ({primary['direction']}): "
            f"{primary['start_point']} → {primary['destination']}.\n"
            f"ನಿಲ್ದಾಣಗಳು ({len(stops)}): {' → '.join(stop_names)}.\n"
            f"ದೂರ: {dist_txt}.\n{timing_txt}"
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
            "platform_info": primary.get("platform_info") or "Check at CBS",
            "operating_hours": primary.get("operating_hours") or "Not listed",
            "fare_info": primary.get("fare_info") or "Not listed",
            "total_distance_km": total_km,
            "stops": stops,
        },
        "buses": buses,
        "map_stops": [s for s in stops if s["latitude"] is not None and s["longitude"] is not None],
        "suggested_view": "timetable" if sample_deps else "routes",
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
    eta_data, _ = calculate_journey_eta(chosen["id"], from_stop["id"], to_stop["id"], day_filter="Today")
    next_bus = eta_data.get("next_bus") if eta_data else None

    dist_label = f"{distance_km:.2f} km" if distance_km is not None else "Not listed"
    if next_bus:
        time_label = f"{next_bus['journey_duration_min']} min (scheduled timetable)"
        eta_line_en = (
            f"SCHEDULED next bus: departs {from_stop['name']} at {next_bus['boarding_departure_ampm']} "
            f"(wait: {next_bus['waiting_time_min']} min), arrives {to_stop['name']} at {next_bus['destination_arrival_ampm']} "
            f"[Bus: {next_bus['bus_number']} | {next_bus['operating_days']} — NOT Live GPS]."
        )
        eta_line_kn = (
            f"ಮುಂದಿನ ನಿಗದಿತ ಬಸ್: {next_bus['boarding_departure_ampm']} ಕ್ಕೆ ಹೊರಟು {next_bus['destination_arrival_ampm']} ಕ್ಕೆ ತಲುಪುತ್ತದೆ "
            f"(ಕಾಯುವ ಸಮಯ: {next_bus['waiting_time_min']} ನಿಮಿಷ, ಪ್ರಯಾಣ: {next_bus['journey_duration_min']} ನಿಮಿಷ — ಲೈವ್ GPS ಅಲ್ಲ)."
        )
    else:
        time_label = f"~{est_min} min (distance estimate)" if est_min is not None else "Not listed"
        eta_line_en = (
            f"Scheduled departures: {', '.join(deps)} (no more departures later today — Scheduled Timetable)."
            if deps
            else "No published timetable entries recorded for this route yet."
        )
        eta_line_kn = (
            f"ನಿಗದಿತ ಸಮಯ: {', '.join(deps)} (ಇಂದು ಮುಂದಿನ ಬಸ್‌ಗಳು ಮುಗಿದಿವೆ)."
            if deps
            else "ಈ ಮಾರ್ಗಕ್ಕೆ ಇನ್ನೂ ನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ ದಾಖಲಾಗಿಲ್ಲ."
        )
    alt_label = f" Alternative route(s): {', '.join(alt_numbers)}." if alt_numbers else ""

    inter_names = [s["name_kn"] or s["name"] if lang == "kn" else s["name"] for s in intermediates]
    inter_line_en = f"Intermediate stops ({len(intermediates)}): {' → '.join(inter_names)}.\n" if intermediates else "Intermediate stops: None (direct next stop).\n"
    if lang == "en":
        reply = (
            f"Best direct bus from {from_stop['name']} to {to_stop['name']}: "
            f"Route {chosen['route_number']} ({chosen['direction']}).{alt_label}\n"
            f"Board at: {from_stop['name']} → Alight at: {to_stop['name']}.\n"
            f"{inter_line_en}"
            f"Distance: {dist_label} | Duration: {time_label}.\n"
            f"{eta_line_en}"
        )
    else:
        reply = (
            f"{from_stop.get('name_kn') or from_stop['name']} ಇಂದ {to_stop.get('name_kn') or to_stop['name']} ಗೆ ಉತ್ತಮ ನೇರ ಬಸ್: "
            f"ಮಾರ್ಗ {chosen['route_number']} ({chosen['direction']}).\n"
            f"ಮಧ್ಯಂತರ ನಿಲ್ದಾಣಗಳು: {len(intermediates)}.\n"
            f"ದೂರ: {dist_label} | ಸಮಯ: {time_label}.\n"
            f"{eta_line_kn}"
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
            "fare_info": chosen.get("fare_info") or "Not listed",
        },
        "alternative_routes": alt_numbers,
        "from_stop": from_stop,
        "to_stop": to_stop,
        "intermediate_stops": intermediates,
        "distance_km": distance_km,
        "estimated_minutes": next_bus["journey_duration_min"] if next_bus else est_min,
        "departures": deps,
        "eta_card": eta_data if eta_data and eta_data.get("has_schedule") else None,
        "map_stops": [s for s in seg_stops if s["latitude"] is not None and s["longitude"] is not None],
        "suggested_view": "timetable" if (eta_data and eta_data.get("has_schedule")) else "suggest",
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

    fac = stop.get("facilities") or "Not listed"
    stop_sched, _ = get_next_buses_for_stop(stop["id"], day_filter="Today", limit=5)
    upcoming_items = stop_sched.get("upcoming", []) if stop_sched else []
    if upcoming_items:
        up_lines = [f"Route {u['route_number']} ({u['direction']}) → {u['departure_time']} (wait {u['waiting_time_min']} min)" for u in upcoming_items[:4]]
        sched_txt_en = "\nNext scheduled arrivals (NOT live GPS):\n• " + "\n• ".join(up_lines)
        sched_txt_kn = "\nಮುಂದಿನ ನಿಗದಿತ ಸಮಯ (ಲೈವ್ GPS ಅಲ್ಲ):\n• " + "\n• ".join(up_lines)
    else:
        sched_txt_en = "\nScheduled timetable: No upcoming departures recorded for today."
        sched_txt_kn = "\nನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ: ಇಂದು ಮುಂದಿನ ಸಮಯಗಳು ದಾಖಲಾಗಿಲ್ಲ."

    if lang == "en":
        reply = (
            f"{stop['name']} is served by Mysuru bus route(s): {', '.join(route_nums)}.\n"
            f"Facilities: {fac}.{sched_txt_en}"
        )
    else:
        reply = (
            f"{stop.get('name_kn') or stop['name']} ನಿಲ್ದಾಣದಲ್ಲಿ ಸೇವೆ ನೀಡುವ ಮಾರ್ಗಗಳು: {', '.join(route_nums)}.\n"
            f"ಸೌಲಭ್ಯಗಳು: {fac}.{sched_txt_kn}"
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


def _handle_buses_on_route(route_num, lang):
    if not route_num:
        buses = get_buses_for_route()
        if not buses:
            msg = "No buses are registered yet." if lang == "en" else "ಇನ್ನೂ ಯಾವುದೇ ಬಸ್ ನೋಂದಾಯಿಸಲಾಗಿಲ್ಲ."
            return {"intent": "fleet", "language": lang, "reply": msg, "buses": [], "suggested_view": "timetable"}
        lines = [f"• {b['bus_number']} — Route {b.get('route_number') or 'Unassigned'} ({b.get('vehicle_type') or 'City Bus'})" for b in buses]
        header = "Registered Mysuru Transit buses across supported routes:\n" if lang == "en" else "ಬೆಂಬಲಿತ ಮೈಸೂರು ಮಾರ್ಗಗಳಲ್ಲಿರುವ ಬಸ್‌ಗಳು:\n"
        return {"intent": "fleet", "language": lang, "reply": header + "\n".join(lines), "buses": buses, "suggested_view": "timetable"}

    buses = get_buses_for_route(route_number=route_num)
    r_row = query_one(
        "SELECT id, route_number, direction, start_point, destination FROM bus_routes WHERE route_number = %s AND direction = 'Outbound' AND is_active = 1 LIMIT 1",
        (str(route_num),),
    )
    tt, _ = get_route_timetable(r_row["id"], day_filter="All") if r_row else (None, None)
    trip_info = f" ({tt['trip_count']} scheduled trip(s))" if tt and tt["trip_count"] else ""
    if not buses:
        reply = (
            f"No active bus unit is currently assigned to Route {route_num}."
            if lang == "en"
            else f"ಮಾರ್ಗ {route_num} ಗೆ ಪ್ರಸ್ತುತ ಯಾವುದೇ ಸಕ್ರಿಯ ಬಸ್ ನಿಯೋಜಿಸಲಾಗಿಲ್ಲ."
        )
    else:
        lines = [f"• {b['bus_number']} ({b.get('vehicle_type') or 'City Bus'} — {b.get('direction') or ''})" for b in buses]
        reply = (
            f"Buses operating on Route {route_num}{trip_info}:\n" + "\n".join(lines) + "\n(Note: Based on fleet & scheduled timetable, NOT live GPS.)"
            if lang == "en"
            else f"ಮಾರ್ಗ {route_num} ನಲ್ಲಿ ಓಡುವ ಬಸ್‌ಗಳು:\n" + "\n".join(lines)
        )
    return {
        "intent": "fleet",
        "language": lang,
        "reply": reply,
        "buses": buses,
        "route": r_row,
        "suggested_view": "timetable",
    }


def _handle_timetable_query(route_num, stop_obj, lang):
    """Answer next-bus / arrival-time / ETA queries strictly from stored bus_schedules."""
    now = now_ist()
    now_str = now.strftime("%H:%M")

    # Stop-specific scheduled arrival query ("What time does the bus reach Akashvani?")
    if stop_obj:
        route_id = None
        if route_num:
            r_match = query_one(
                "SELECT id FROM bus_routes WHERE route_number = %s AND is_active = 1 ORDER BY id ASC LIMIT 1",
                (str(route_num),),
            )
            route_id = r_match["id"] if r_match else None
        data, err = get_next_buses_for_stop(stop_obj["id"], route_id=route_id, day_filter="Today", limit=6)
        if err or not data:
            return {
                "intent": "timetable",
                "language": lang,
                "reply": err or "Could not load timetable for this stop.",
                "suggested_view": "timetable",
            }
        upcoming = data["upcoming"]
        earlier = data["earlier"]
        if upcoming:
            lines = [
                f"• Route {u['route_number']} ({u['direction']}) — Arr {u['arrival_time_ampm']} / Dep {u['departure_time_ampm']} (wait {u['waiting_time_min']} min | {u['bus_number']} | {u['operating_days']})"
                for u in upcoming
            ]
            reply = (
                f"SCHEDULED upcoming arrivals at {stop_obj['name']} (as of {fmt_ampm(now_str)} IST — NOT Live GPS):\n"
                + "\n".join(lines)
                if lang == "en"
                else f"{stop_obj.get('name_kn') or stop_obj['name']} ನಿಲ್ದಾಣದ ಮುಂದಿನ ನಿಗದಿತ ಬಸ್ ಸಮಯ ({fmt_ampm(now_str)} IST — ಲೈವ್ GPS ಅಲ್ಲ):\n"
                + "\n".join(lines)
            )
        elif earlier:
            lines = [
                f"• Route {e['route_number']} ({e['direction']}) — {e['departure_time_ampm']} ({e['operating_days']})"
                for e in earlier[:4]
            ]
            reply = (
                f"No more SCHEDULED departures remain today after {fmt_ampm(now_str)} IST at {stop_obj['name']}. Earlier scheduled trips:\n"
                + "\n".join(lines)
                if lang == "en"
                else f"ಇಂದು {fmt_ampm(now_str)} IST ನಂತರ {stop_obj.get('name_kn') or stop_obj['name']} ನಲ್ಲಿ ಮುಂದಿನ ನಿಗದಿತ ಬಸ್‌ಗಳಿಲ್ಲ. ಹಿಂದಿನ ಸಮಯಗಳು:\n"
                + "\n".join(lines)
            )
        else:
            reply = (
                f"No published timetable timings are recorded for {stop_obj['name']} yet. "
                "Administrators can add verified schedules in the Bus Admin Dashboard."
                if lang == "en"
                else f"{stop_obj.get('name_kn') or stop_obj['name']} ನಿಲ್ದಾಣಕ್ಕೆ ಇನ್ನೂ ನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ ದಾಖಲಾಗಿಲ್ಲ."
            )
        return {
            "intent": "timetable",
            "language": lang,
            "reply": reply,
            "timetable_card": {
                "title": f"Scheduled Arrivals — {stop_obj['name']}",
                "schedule_type": "Scheduled Timetable — NOT Live GPS",
                "query_time": now_str,
                "upcoming": upcoming,
                "earlier": earlier[:4],
                "route_number": route_num,
            },
            "map_stops": (
                [{"stop_id": stop_obj["id"], "name": stop_obj["name"], "latitude": float(stop_obj["latitude"]), "longitude": float(stop_obj["longitude"])}]
                if stop_obj.get("latitude") is not None and stop_obj.get("longitude") is not None
                else []
            ),
            "suggested_view": "timetable",
        }

    # Route-level next-bus query ("When will the next bus arrive on route 303?")
    if route_num:
        routes = query_all(
            "SELECT id, route_number, direction, start_point, destination FROM bus_routes WHERE route_number = %s AND is_active = 1 ORDER BY id ASC",
            (str(route_num),),
        )
        if not routes:
            return {
                "intent": "timetable",
                "language": lang,
                "reply": f"Route {route_num} is not supported.",
                "suggested_view": "timetable",
            }
        primary = routes[0]
        tt, _ = get_route_timetable(primary["id"], day_filter="Today")
        trips = tt["trips"] if tt else []
        upcoming_trips = [t for t in trips if t.get("is_upcoming")]
        svc_meta = (
            f"First bus: {tt['first_service_ampm']} | Last bus: {tt['last_service_ampm']} | Interval: every {tt['service_interval_min']} min ({tt['operating_days']})"
            + (" [Sample Schedule]" if tt.get("is_sample_schedule") else "")
            if tt else ""
        )
        if upcoming_trips:
            lines = [
                f"• {t['trip_label']} ({t['bus_number']}): {t['start_time_ampm']} → {t['end_time_ampm']} ({t['duration_min']} min | {t['operating_days']})"
                for t in upcoming_trips[:5]
            ]
            reply = (
                f"SCHEDULED next buses on Route {primary['route_number']} ({primary['start_point']} → {primary['destination']}, as of {fmt_ampm(now_str)} IST — NOT Live GPS):\n"
                f"{svc_meta}\n"
                + "\n".join(lines)
                if lang == "en"
                else f"ಮಾರ್ಗ {primary['route_number']} ಮುಂದಿನ ನಿಗದಿತ ಬಸ್‌ಗಳು ({fmt_ampm(now_str)} IST — ಲೈವ್ GPS ಅಲ್ಲ):\n"
                f"{svc_meta}\n"
                + "\n".join(lines)
            )
        elif trips:
            lines = [f"• {t['trip_label']}: {t['start_time_ampm']} → {t['end_time_ampm']} ({t['operating_days']})" for t in trips[:4]]
            reply = (
                f"No more SCHEDULED departures remain today after {fmt_ampm(now_str)} IST on Route {primary['route_number']}.\n"
                f"{svc_meta}\nFirst trips:\n"
                + "\n".join(lines)
                if lang == "en"
                else f"ಇಂದು {fmt_ampm(now_str)} IST ನಂತರ ಮಾರ್ಗ {primary['route_number']} ನಲ್ಲಿ ಬಸ್‌ಗಳಿಲ್ಲ.\n{svc_meta}\nಮೊದಲ ಸಮಯಗಳು:\n"
                + "\n".join(lines)
            )
        else:
            reply = (
                f"No published timetable entries are recorded for Route {route_num} yet. "
                "Open Timetable & ETA or add schedules in Bus Admin Dashboard. (Note: Live GPS tracking has been removed; all times come from stored timetables only.)"
                if lang == "en"
                else f"ಮಾರ್ಗ {route_num} ಗೆ ಇನ್ನೂ ನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ ದಾಖಲಾಗಿಲ್ಲ. (ಗಮನಿಸಿ: ಲೈವ್ GPS ಟ್ರ್ಯಾಕಿಂಗ್ ಇಲ್ಲ — ಎಲ್ಲಾ ಸಮಯಗಳು ವೇಳಾಪಟ್ಟಿಯಿಂದ ಮಾತ್ರ.)"
            )
        return {
            "intent": "timetable",
            "language": lang,
            "reply": reply,
            "route": primary,
            "timetable_card": {
                "title": f"Route {primary['route_number']} ({primary['direction']}) Timetable",
                "schedule_type": "Scheduled Timetable — NOT Live GPS",
                "query_time": now_str,
                "route_id": primary["id"],
                "route_number": primary["route_number"],
                "trip_count": len(trips),
                "upcoming": [
                    {
                        "route_number": primary["route_number"],
                        "direction": primary["direction"],
                        "bus_number": t["bus_number"],
                        "arrival_time": t["start_time"],
                        "departure_time": t["start_time"],
                        "operating_days": t["operating_days"],
                        "trip_label": t["trip_label"],
                    }
                    for t in (upcoming_trips[:5] if upcoming_trips else trips[:4])
                ],
                "earlier": [],
            },
            "suggested_view": "timetable",
        }

    # General "when will the next bus arrive?" / "no live GPS" answer
    sched_routes = query_all(
        """
        SELECT DISTINCT r.route_number, r.start_point, r.destination
        FROM bus_schedules t
        JOIN bus_routes r ON r.id = t.route_id
        WHERE t.is_active = 1 AND t.verification_status = 'verified'
        ORDER BY r.route_number ASC
        """
    )
    if sched_routes:
        r_list = ", ".join(f"Route {r['route_number']}" for r in sched_routes)
        extra = f" Published timetables are currently available for: {r_list}."
    else:
        extra = " No timetable entries have been published yet."
    reply = (
        "MYSURU TRANSIT uses a Scheduled Bus Timetable & ETA system (live GPS tracking is disabled)."
        f"{extra} Please ask with a route number or stop name — e.g., 'Next bus on route 303' or 'What time does the bus reach Akashvani?'."
        if lang == "en"
        else "MYSURU TRANSIT ನಿಗದಿತ ಬಸ್ ವೇಳಾಪಟ್ಟಿ ಮತ್ತು ETA ವ್ಯವಸ್ಥೆಯನ್ನು ಬಳಸುತ್ತದೆ (ಲೈವ್ GPS ಟ್ರ್ಯಾಕಿಂಗ್ ಇಲ್ಲ). ದಯವಿಟ್ಟು ಮಾರ್ಗ ಸಂಖ್ಯೆ ಅಥವಾ ನಿಲ್ದಾಣದ ಹೆಸರಿನೊಂದಿಗೆ ಕೇಳಿ — ಉದಾ: 'ಮಾರ್ಗ 303 ಮುಂದಿನ ಬಸ್ ಯಾವಾಗ?'."
    )
    return {
        "intent": "timetable",
        "language": lang,
        "reply": reply,
        "suggested_view": "timetable",
    }


def process_assistant_query(message, language=None, user_lat=None, user_lon=None):
    """
    Main entry point for the database-backed Intelligent Bus Assistant.
    Answers strictly from Mysuru route, stop, fleet, and timetable database tables.
    """
    text = (message or "").strip()
    lang = _detect_language(text, language)

    if not text:
        return {
            "intent": "help",
            "language": lang,
            "reply": (
                "Ask me about Mysuru bus routes 119, 116, 62, 303, or 201 — e.g., 'Next bus on route 303', 'How long from CBS to KRS Dam?', or 'What time does the bus reach Akashvani?'"
                if lang == "en"
                else "ಮೈಸೂರು ಬಸ್ ಮಾರ್ಗಗಳಾದ 119, 116, 62, 303, ಅಥವಾ 201 ಬಗ್ಗೆ ಕೇಳಿ — ಉದಾ: 'ಮಾರ್ಗ 303 ಮುಂದಿನ ಬಸ್ ಯಾವಾಗ?' ಅಥವಾ 'ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣದಿಂದ ಇನ್ಫೋಸಿಸ್‌ಗೆ ಹೇಗೆ ಹೋಗುವುದು?'"
            ),
            "engine": "rule_based",
        }

    adapter = AIAssistantAdapter()
    if adapter.is_enabled():
        ai_resp = adapter.answer(text, language=lang)
        if ai_resp:
            return ai_resp

    low = _normalize(text)
    stops = _all_stops()
    matched_routes = _find_route_numbers_in_query(low)
    matched_stops = _match_stops_with_positions(text, stops)

    asks_nearby = any(k in low for k in ("nearest", "nearby", "closest", "near me", "ಹತ್ತಿರ", "ಸಮೀಪ"))
    asks_timetable = any(k in low for k in (
        "next bus", "when will", "when is", "what time", "time does", "reach", "arrival", "arrive",
        "departure", "timetable", "schedule", "timing", "timings", "eta", "estimated arrival",
        "last bus", "first bus", "interval", "frequency",
        "waiting", "wait time", "how long", "duration", "live", "track", "tracking", "gps",
        "where is", "ಯಾವಾಗ", "ಸಮಯ", "ವೇಳಾಪಟ್ಟಿ", "ತಲುಪುತ್ತದೆ", "ಎಷ್ಟು ಹೊತ್ತು", "ಕೊನೆಯ ಬಸ್", "ಮೊದಲ ಬಸ್", "ಲೈವ್", "ಎಲ್ಲಿದೆ",
    ))
    asks_fleet = any(k in low for k in (
        "which buses", "what buses", "buses operate", "bus numbers", "fleet", "operating buses",
        "ಯಾವ ಬಸ್‌ಗಳು", "ಬಸ್ ಸಂಖ್ಯೆಗಳು",
    ))
    asks_all_routes = any(k in low for k in ("all routes", "which routes", "supported routes", "list routes", "ಎಲ್ಲಾ ಮಾರ್ಗ"))

    if asks_nearby and len(matched_stops) == 0:
        res = _handle_nearby(user_lat, user_lon, lang)
        res["engine"] = "rule_based"
        return res

    # If user gave >= 2 stops ("How long from CBS to KRS Dam?" / "CBS to Infosys")
    if len(matched_stops) >= 2:
        res = _handle_journey_search(matched_stops[0], matched_stops[1], lang)
        res["engine"] = "rule_based"
        return res

    # Fleet / "which buses operate on route X?"
    if asks_fleet:
        res = _handle_buses_on_route(matched_routes[0] if matched_routes else None, lang)
        res["engine"] = "rule_based"
        return res

    # Timetable / next bus / ETA / arrival time (and graceful answer if someone asks about live GPS)
    if asks_timetable:
        rn = matched_routes[0] if matched_routes else None
        st = matched_stops[0] if len(matched_stops) == 1 else None
        res = _handle_timetable_query(rn, st, lang)
        res["engine"] = "rule_based"
        return res

    if matched_routes:
        res = _handle_route_lookup(matched_routes[0], lang)
        if len(matched_stops) == 1:
            stop = matched_stops[0]
            route_ids = [r["id"] for r in query_all("SELECT id FROM bus_routes WHERE route_number = %s", (matched_routes[0],))]
            serves = any(
                query_one("SELECT id FROM route_stop_sequence WHERE route_id = %s AND stop_id = %s", (rid, stop["id"]))
                for rid in route_ids
            )
            extra = (
                f"\nStop check: Route {matched_routes[0]} {'serves' if serves else 'does not directly stop at'} {stop['name']}."
                if lang == "en"
                else f"\nನಿಲ್ದಾಣ ಪರಿಶೀಲನೆ: ಮಾರ್ಗ {matched_routes[0]} {stop.get('name_kn') or stop['name']} ನಿಲ್ದಾಣದಲ್ಲಿ {'ನಿಲುಗಡೆ ಇದೆ' if serves else 'ನೇರ ನಿಲುಗಡೆ ಇಲ್ಲ'}."
            )
            res["reply"] += extra
        res["engine"] = "rule_based"
        return res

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

    if len(matched_stops) == 1:
        res = _handle_stop_lookup(matched_stops[0], lang)
        res["engine"] = "rule_based"
        return res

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

    reply = (
        "I couldn't match a specific stop or route in your question. MYSURU TRANSIT supports Mysuru routes 119, 116, 62, 303, and 201. "
        "Try asking:\n• When will the next bus arrive on route 303?\n• What time does the bus reach Akashvani?\n• How long will it take from CBS to KRS Dam?\n• Which buses operate on route 303?"
        if lang == "en"
        else "ನಿಮ್ಮ ಪ್ರಶ್ನೆಯಲ್ಲಿ ನಿರ್ದಿಷ್ಟ ನಿಲ್ದಾಣ ಅಥವಾ ಮಾರ್ಗವನ್ನು ಗುರುತಿಸಲಾಗಲಿಲ್ಲ. MYSURU TRANSIT ಮೈಸೂರು ಮಾರ್ಗಗಳಾದ 119, 116, 62, 303 ಮತ್ತು 201 ಅನ್ನು ಬೆಂಬಲಿಸುತ್ತದೆ. ಉದಾಹರಣೆಗೆ:\n• ಮಾರ್ಗ 303 ಮುಂದಿನ ಬಸ್ ಯಾವಾಗ?\n• ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣದಿಂದ ಇನ್ಫೋಸಿಸ್‌ಗೆ ಹೇಗೆ ಹೋಗುವುದು?\n• ಮಾರ್ಗ 119 ತೋರಿಸಿ."
    )
    return {"intent": "fallback", "language": lang, "reply": reply, "engine": "rule_based"}
