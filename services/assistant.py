"""
Intelligent Bus Assistant for MYSURU TRANSIT.

Comprehensive database-backed rule-based NLP engine supporting English & Kannada.
Answers route, stop, timetable, ETA, 1-transfer connection, fare/pass, tourist
attraction, platform, and general Mysuru bus transportation questions directly
from stored database records. Designed with `AIAssistantAdapter` for future LLM use.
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
    "mysuru bus stand": "Mysuru City Bus Stand (CBS)",
    "mysore bus stand": "Mysuru City Bus Stand (CBS)",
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
    "krishnarajasagara": "KRS Dam (Brindavan Gardens)",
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
    "mysuru palace": "Mysore Palace",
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
    "kurubarahalli": "Kurubarahalli Circle",
    "kurubarahalli circle": "Kurubarahalli Circle",
    "ಕುರುಬರಹಳ್ಳಿ": "Kurubarahalli Circle",
    "ballal circle": "Ashoka Circle (Ballal Circle)",
    "ashoka circle": "Ashoka Circle (Ballal Circle)",
    "siddappa square": "Siddappa Square",
    "vani vilas market": "Vani Vilas Market",
    "vv market": "Vani Vilas Market",
    "vani vilas water works": "Vani Vilas Water Works",
    "vvww": "Vani Vilas Water Works",
    "kg koppal": "K.G. Koppal",
    "akshaya bhandar": "Akshaya Bhandar",
    "belagola": "Belagola",
    "mogarahalli": "Mogarahalli Gate",
    "dasappa circle": "Dasappa Circle",
    "nirmala convent": "Nirmala Convent",
    "trinethra": "Gokulam Trinethra Circle",
    "kaveri circle": "Kaveri Circle",
    "mayura circle": "Mayura Circle",
    "sankranthi circle": "Sankranthi Circle",
    "laxmikantha nagar": "Laxmikantha Nagar",
    "pk sanitorium": "P.K. Sanitorium",
    "sanitorium": "P.K. Sanitorium",
    "sanjeevini circle": "Sanjeevini Circle",
    "basavanagudi": "Basavanagudi (Hebbal)",
}

# Helpful route highlights (strictly grounded in the actual stops each route serves)
ROUTE_HIGHLIGHTS = {
    "201": "Popular tourist & temple route serving Hardinge Circle, Mysore Zoo, Race Course, ATI / Police Bhavan, Kurubarahalli Circle, and Chamundi Betta (Sri Chamundeshwari Temple). Note: Standard Route 201 is distinct from AC Volvo V-201L (which goes to Infosys/L&T).",
    "303": "Direct scenic corridor from Mysuru City Bus Stand via Railway Station, Akashvani, Metagalli, Belagola, and Mogarahalli Gate to KRS Dam (Brindavan Gardens).",
    "119": "Major IT & residential corridor via Dodda Gadiyara, K.R. Hospital, Railway Station, Gokulam, Vijayanagara Water Tank, and Infosys Campus Gate to L&T Campus (Hebbal).",
    "116": "Key Mysuru Palace & KRS Road industrial corridor via Mysore Palace, K.R. Hospital, Railway Station, E.S.I. Hospital, Metagalli Police Station, and Infosys Campus Gate to L&T Campus (Hebbal).",
    "62": "High-frequency city residential route connecting CBS via Hardinge Circle, Vani Vilas Market, Siddappa Square, R.T.O. Circle, Ballal Circle, Akshaya Bhandar, and Kuvempunagar Complex to Ramakrishna Nagar (H Block).",
}


def _to_sec(val):
    if isinstance(val, timedelta):
        return int(val.total_seconds()) % 86400
    if isinstance(val, str) and ":" in val:
        parts = val.split(":")
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + (int(parts[2]) if len(parts) > 2 else 0)
    return 0


def _detect_language(text, explicit_lang=None):
    if explicit_lang in ("en", "kn"):
        return explicit_lang
    if any("\u0c80" <= ch <= "\u0cff" for ch in (text or "")):
        return "kn"
    return "en"


def _normalize(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _find_route_numbers_in_query(text):
    supported = set(Config.SUPPORTED_ROUTE_NUMBERS)
    found = re.findall(r"\b(\d{2,3})\b", text or "")
    return [n for n in found if n in supported]


def _all_stops():
    return query_all(
        "SELECT id, name, name_kn, latitude, longitude, facilities, verification_status "
        "FROM bus_stops ORDER BY id ASC"
    )


def _alias_matches(alias, low):
    if alias.isascii() and len(alias) <= 5 and alias.replace("&", "").isalpha():
        return re.search(rf"\b{re.escape(alias)}\b", low)
    pos = low.find(alias)
    if pos == -1:
        return None
    return (pos, pos + len(alias))


def _match_stops_with_positions(raw_text, stops):
    low = _normalize(raw_text)
    by_name = {s["name"]: s for s in stops}
    hits = []

    for alias in sorted(STOP_ALIASES.keys(), key=len, reverse=True):
        target_name = STOP_ALIASES[alias]
        if target_name not in by_name:
            continue
        m = _alias_matches(alias, low)
        if m is not None:
            pos = m.start() if hasattr(m, "start") else m[0]
            end = m.end() if hasattr(m, "end") else m[1]
            hits.append((pos, end, by_name[target_name]))

    for s in stops:
        sname = s["name"].lower()
        clean_name = re.sub(r"\s*\(.*?\)", "", sname).strip()
        for candidate in (sname, clean_name):
            if len(candidate) >= 4:
                pos = low.find(candidate)
                if pos != -1:
                    hits.append((pos, pos + len(candidate), s))
        if s.get("name_kn"):
            kname = s["name_kn"].lower()
            pos = low.find(kname)
            if pos != -1:
                hits.append((pos, pos + len(kname), s))

    # Resolve overlapping spans keeping the longest match
    hits.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    selected = []
    seen_ids = set()
    used_spans = []
    for start, end, stop_obj in hits:
        if any(not (end <= us or start >= ue) for us, ue in used_spans):
            continue
        if stop_obj["id"] in seen_ids:
            continue
        seen_ids.add(stop_obj["id"])
        used_spans.append((start, end))
        selected.append((start, stop_obj))

    selected.sort(key=lambda x: x[0])
    return [s for _, s in selected]


def _get_route_with_stops(route_id):
    route = query_one("SELECT * FROM bus_routes WHERE id = %s", (route_id,))
    if not route:
        return None, [], None
    rows = query_all(
        """
        SELECT rss.sequence_no, rss.distance_from_prev_km,
               s.id AS stop_id, s.name, s.name_kn, s.latitude, s.longitude,
               s.facilities
        FROM route_stop_sequence rss
        JOIN bus_stops s ON s.id = rss.stop_id
        WHERE rss.route_id = %s
        ORDER BY rss.sequence_no ASC
        """,
        (route_id,),
    )
    stops = [
        {
            "stop_id": r["stop_id"],
            "name": r["name"],
            "name_kn": r.get("name_kn") or "",
            "sequence_no": r["sequence_no"],
            "latitude": float(r["latitude"]) if r["latitude"] is not None else None,
            "longitude": float(r["longitude"]) if r["longitude"] is not None else None,
            "distance_from_prev_km": float(r["distance_from_prev_km"]) if r["distance_from_prev_km"] is not None else None,
            "facilities": r.get("facilities") or "Passenger Boarding Stop",
        }
        for r in rows
    ]
    all_dist = all(s["distance_from_prev_km"] is not None for s in stops[1:]) and len(stops) > 1
    total_km = round(sum(s["distance_from_prev_km"] for s in stops[1:]), 2) if all_dist else None
    return route, stops, total_km


def _upcoming_departures_for_stop(route_id, stop_id, limit=4):
    now = now_ist()
    now_sec = now.hour * 3600 + now.minute * 60 + now.second
    rows = query_all(
        """
        SELECT departure_time FROM bus_schedules
        WHERE route_id = %s AND stop_id = %s AND is_active = 1 AND verification_status = 'verified'
        ORDER BY departure_time ASC
        """,
        (route_id, stop_id),
    )
    upcoming = [fmt_ampm(r["departure_time"]) for r in rows if _to_sec(r["departure_time"]) >= now_sec]
    if upcoming:
        return upcoming[:limit], True
    return [fmt_ampm(r["departure_time"]) for r in rows[:limit]], False


def _find_transfer_journey(from_stop, to_stop):
    """Find a valid 1-transfer journey between two stops across the 5 supported routes."""
    leg1_routes = query_all(
        """
        SELECT r.id AS route_id, r.route_number, r.direction, r.start_point, r.destination,
               rs_f.sequence_no AS from_seq
        FROM bus_routes r
        JOIN route_stop_sequence rs_f ON rs_f.route_id = r.id AND rs_f.stop_id = %s
        WHERE r.is_active = 1
        """,
        (from_stop["id"],),
    )
    leg2_routes = query_all(
        """
        SELECT r.id AS route_id, r.route_number, r.direction, r.start_point, r.destination,
               rs_t.sequence_no AS to_seq
        FROM bus_routes r
        JOIN route_stop_sequence rs_t ON rs_t.route_id = r.id AND rs_t.stop_id = %s
        WHERE r.is_active = 1
        """,
        (to_stop["id"],),
    )

    best = None
    for l1 in leg1_routes:
        l1_after = query_all(
            """
            SELECT rss.stop_id, rss.sequence_no, s.name, s.name_kn, s.latitude, s.longitude
            FROM route_stop_sequence rss
            JOIN bus_stops s ON s.id = rss.stop_id
            WHERE rss.route_id = %s AND rss.sequence_no > %s
            ORDER BY rss.sequence_no ASC
            """,
            (l1["route_id"], l1["from_seq"]),
        )
        l1_map = {r["stop_id"]: r for r in l1_after}
        for l2 in leg2_routes:
            if l1["route_number"] == l2["route_number"]:
                continue
            l2_before = query_all(
                """
                SELECT rss.stop_id, rss.sequence_no, s.name, s.name_kn
                FROM route_stop_sequence rss
                JOIN bus_stops s ON s.id = rss.stop_id
                WHERE rss.route_id = %s AND rss.sequence_no < %s
                ORDER BY rss.sequence_no DESC
                """,
                (l2["route_id"], l2["to_seq"]),
            )
            for b in l2_before:
                if b["stop_id"] in l1_map:
                    hub = l1_map[b["stop_id"]]
                    total_hops = (hub["sequence_no"] - l1["from_seq"]) + (l2["to_seq"] - b["sequence_no"])
                    # Prefer CBS as transfer hub if tied
                    bonus = -1 if "CBS" in hub["name"] else 0
                    score = total_hops + bonus
                    if best is None or score < best["score"]:
                        best = {
                            "score": score,
                            "total_hops": total_hops,
                            "hub": hub,
                            "leg1": l1,
                            "leg2": l2,
                        }
    return best


def _handle_route_lookup(route_num, lang):
    routes = query_all(
        "SELECT * FROM bus_routes WHERE route_number = %s AND is_active = 1 ORDER BY direction DESC, id ASC",
        (route_num,),
    )
    if not routes:
        msg = (
            f"Route {route_num} is not available in the database."
            if lang == "en"
            else f"ಮಾರ್ಗ {route_num} ಡೇಟಾಬೇಸ್‌ನಲ್ಲಿ ಲಭ್ಯವಿಲ್ಲ."
        )
        return {"intent": "route_info", "reply": msg, "language": lang}

    primary, stops, total_km = _get_route_with_stops(routes[0]["id"])
    buses = get_buses_for_route(route_number=route_num)
    tt, _ = get_route_timetable(primary["id"], day_filter="Today")
    stop_names = [s["name_kn"] or s["name"] if lang == "kn" else s["name"] for s in stops]
    dist_txt = f"{total_km:.2f} km" if total_km is not None else "—"
    highlight = ROUTE_HIGHLIGHTS.get(str(route_num), "")

    first_bus = tt["first_service_ampm"] if tt else "7:00 AM"
    last_bus = tt["last_service_ampm"] if tt else "9:00 PM"
    interval = tt["service_interval_min"] if tt else 60
    op_days = tt["operating_days"] if tt else "Daily"
    sample_deps, is_up = _upcoming_departures_for_stop(primary["id"], stops[0]["stop_id"], limit=4) if stops else ([], False)

    if sample_deps:
        timing_txt = (
            f"Service hours: {first_bus} – {last_bus} (every {interval} min, {op_days}).\n"
            f"Next scheduled departures: {', '.join(sample_deps)} ({tt['trip_count']} trips today)."
            if lang == "en"
            else f"ಸೇವಾ ಸಮಯ: {first_bus} – {last_bus} (ಪ್ರತಿ {interval} ನಿಮಿಷಕ್ಕೆ, {op_days}).\n"
            f"ಮುಂದಿನ ನಿಗದಿತ ಹೊರಡುವ ಸಮಯ: {', '.join(sample_deps)}."
        )
    else:
        timing_txt = (
            f"Service hours: {first_bus} – {last_bus} (every {interval} min, {op_days})."
            if lang == "en"
            else f"ಸೇವಾ ಸಮಯ: {first_bus} – {last_bus}."
        )

    bus_txt = (
        f"Operating bus unit(s): {', '.join(b['bus_number'] for b in buses)}."
        if buses
        else "Operating bus unit(s): Standard city buses assigned on this route."
    )
    platform_txt = primary.get("platform_info") or "Check at Mysuru City Bus Stand"
    fare_txt = primary.get("fare_info") or "Standard KSRTC City Fare (check on board)"

    if lang == "en":
        reply = (
            f"Route {primary['route_number']} ({primary['start_point']} ↔ {primary['destination']}):\n"
            f"{highlight}\n"
            f"Ordered Stops ({len(stops)}): {' → '.join(stop_names)}.\n"
            f"Distance: {dist_txt} | Platform: {platform_txt} | Fare: {fare_txt}.\n"
            f"{bus_txt}\n{timing_txt}"
        )
    else:
        reply = (
            f"ಮಾರ್ಗ {primary['route_number']} ({primary['start_point']} ↔ {primary['destination']}):\n"
            f"ನಿಲ್ದಾಣಗಳು ({len(stops)}): {' → '.join(stop_names)}.\n"
            f"ದೂರ: {dist_txt} | ಪ್ಲಾಟ್‌ಫಾರ್ಮ್: {platform_txt}.\n"
            f"{timing_txt}"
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
            "platform_info": platform_txt,
            "operating_hours": f"{first_bus} – {last_bus}",
            "fare_info": fare_txt,
            "total_distance_km": total_km,
            "stops": stops,
        },
        "buses": buses,
        "timetable_card": {
            "title": f"Route {primary['route_number']} Schedule Summary",
            "route_id": primary["id"],
            "route_number": primary["route_number"],
            "upcoming": [
                {
                    "route_number": primary["route_number"],
                    "direction": primary["direction"],
                    "departure_time_ampm": t["start_time_ampm"],
                    "operating_days": t["operating_days"],
                    "trip_label": t["trip_label"],
                }
                for t in (tt["trips"][:4] if tt and tt.get("trips") else [])
            ],
        } if tt and tt.get("has_timetable") else None,
        "map_stops": [s for s in stops if s["latitude"] is not None and s["longitude"] is not None],
        "suggested_view": "routes",
    }


def _handle_journey_search(from_stop, to_stop, lang):
    matches = query_all(
        """
        SELECT r.id, r.route_number, r.start_point, r.destination, r.direction,
               r.platform_info, r.operating_hours, r.fare_info,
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
        # Try 1-transfer connection across our 5 Mysuru routes!
        transfer = _find_transfer_journey(from_stop, to_stop)
        if transfer:
            hub = transfer["hub"]
            l1, l2 = transfer["leg1"], transfer["leg2"]
            if lang == "en":
                reply = (
                    f"No single direct bus connects {from_stop['name']} to {to_stop['name']}, "
                    f"but you can travel in 1 transfer via {hub['name']}:\n"
                    f"1. Board Route {l1['route_number']} ({l1['direction']}) from {from_stop['name']} → alight at {hub['name']}.\n"
                    f"2. Transfer to Route {l2['route_number']} ({l2['direction']}) from {hub['name']} → alight at {to_stop['name']}.\n"
                    f"Total stops across both legs: {transfer['total_hops']} stop(s). Open Timetable & ETA to check connecting departure times."
                )
            else:
                reply = (
                    f"{from_stop.get('name_kn') or from_stop['name']} ಇಂದ {to_stop.get('name_kn') or to_stop['name']} ಗೆ ನೇರ ಬಸ್ ಇಲ್ಲ, "
                    f"ಆದರೆ {hub.get('name_kn') or hub['name']} ಮೂಲಕ 1 ಬದಲಾವಣೆಯಲ್ಲಿ ಪ್ರಯಾಣಿಸಬಹುದು:\n"
                    f"1. ಮಾರ್ಗ {l1['route_number']} ಹತ್ತಿ {hub['name']} ನಲ್ಲಿ ಇಳಿಯಿರಿ.\n"
                    f"2. ಮಾರ್ಗ {l2['route_number']} ಹತ್ತಿ {to_stop['name']} ತಲುಪಿ."
                )
            return {
                "intent": "journey",
                "found": True,
                "is_transfer": True,
                "language": lang,
                "reply": reply,
                "from_stop": from_stop,
                "to_stop": to_stop,
                "transfer_hub": hub["name"],
                "suggested_view": "timetable",
            }

        reply = (
            f"No direct or 1-transfer route found from {from_stop['name']} to {to_stop['name']} among the 5 supported Mysuru routes (119, 116, 62, 303, 201)."
            if lang == "en"
            else f"{from_stop.get('name_kn') or from_stop['name']} ಇಂದ {to_stop.get('name_kn') or to_stop['name']} ಗೆ ಬೆಂಬಲಿತ 5 ಮೈಸೂರು ಮಾರ್ಗಗಳಲ್ಲಿ ನೇರ ಬಸ್ ಮಾರ್ಗ ಕಂಡುಬಂದಿಲ್ಲ."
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
            "facilities": r.get("facilities") or "Passenger Boarding Stop",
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

    dist_label = f"{distance_km:.2f} km" if distance_km is not None else "—"
    if next_bus:
        time_label = f"{next_bus['journey_duration_min']} min (scheduled)"
        eta_line_en = (
            f"Next scheduled bus: departs {from_stop['name']} at {next_bus['boarding_departure_ampm']} "
            f"(wait: {next_bus['waiting_time_min']} min), arrives {to_stop['name']} at {next_bus['destination_arrival_ampm']} "
            f"[{next_bus['bus_number']} | {next_bus['operating_days']}]."
        )
        eta_line_kn = (
            f"ಮುಂದಿನ ನಿಗದಿತ ಬಸ್: {next_bus['boarding_departure_ampm']} ಕ್ಕೆ ಹೊರಟು {next_bus['destination_arrival_ampm']} ಕ್ಕೆ ತಲುಪುತ್ತದೆ "
            f"(ಕಾಯುವ ಸಮಯ: {next_bus['waiting_time_min']} ನಿಮಿಷ, ಪ್ರಯಾಣ: {next_bus['journey_duration_min']} ನಿಮಿಷ)."
        )
    else:
        time_label = f"~{est_min} min (estimated)" if est_min is not None else "—"
        eta_line_en = (
            f"Daily scheduled departures start at {deps[0]} (no remaining departures later tonight)."
            if deps
            else "Check the Timetable & ETA tab for full schedule details."
        )
        eta_line_kn = (
            f"ದೈನಂದಿನ ನಿಗದಿತ ಸಮಯ: {', '.join(deps)}."
            if deps
            else "ಪೂರ್ಣ ವೇಳಾಪಟ್ಟಿಗಾಗಿ 'ವೇಳಾಪಟ್ಟಿ ಮತ್ತು ETA' ವಿಭಾಗವನ್ನು ನೋಡಿ."
        )

    alt_label = f" Alternative route(s): {', '.join(alt_numbers)}." if alt_numbers else ""
    inter_names = [s["name_kn"] or s["name"] if lang == "kn" else s["name"] for s in intermediates]
    inter_line_en = (
        f"Intermediate stops ({len(intermediates)}): {' → '.join(inter_names)}.\n"
        if intermediates
        else "Intermediate stops: None (adjacent stop).\n"
    )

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
            f"ಮಧ್ಯಂತರ ನಿಲ್ದಾಣಗಳು ({len(intermediates)}): {' → '.join(inter_names) if inter_names else 'ಇಲ್ಲ'}.\n"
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
            "fare_info": chosen.get("fare_info") or "Standard KSRTC City Fare (check on board)",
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
        ORDER BY CAST(r.route_number AS INT) ASC, r.id ASC
        """,
        (stop["id"],),
    )
    route_nums = sorted({r["route_number"] for r in routes}, key=lambda x: int(x))
    if not route_nums:
        msg = (
            f"{stop['name']} is in our stop directory, with no active route currently assigned."
            if lang == "en"
            else f"{stop.get('name_kn') or stop['name']} ನಿಲ್ದಾಣದಲ್ಲಿದೆ, ಆದರೆ ಸಕ್ರಿಯ ಮಾರ್ಗವನ್ನು ನಿಗದಿಪಡಿಸಲಾಗಿಲ್ಲ."
        )
        return {"intent": "stop_info", "language": lang, "reply": msg, "stop": stop, "routes": []}

    fac = stop.get("facilities") or "Passenger Boarding Stop"
    stop_sched, _ = get_next_buses_for_stop(stop["id"], day_filter="Today", limit=5)
    upcoming_items = stop_sched.get("upcoming", []) if stop_sched else []
    if upcoming_items:
        up_lines = [
            f"Route {u['route_number']} ({u['direction']}) — {u['departure_time_ampm']} (wait {u['waiting_time_min']} min)"
            for u in upcoming_items[:4]
        ]
        sched_txt_en = "\nNext scheduled arrivals:\n• " + "\n• ".join(up_lines)
        sched_txt_kn = "\nಮುಂದಿನ ನಿಗದಿತ ಸಮಯ:\n• " + "\n• ".join(up_lines)
    else:
        sched_txt_en = "\nService hours: 7:00 AM – 9:00 PM daily (check Timetable & ETA for full day schedule)."
        sched_txt_kn = "\nಸೇವಾ ಸಮಯ: ಪ್ರತಿದಿನ ಬೆಳಿಗ್ಗೆ 7:00 – ರಾತ್ರಿ 9:00."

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
            "Tap 'Use My Location' above (or open Nearby Bus Stops) so I can find the closest Mysuru bus stops to you."
            if lang == "en"
            else "ನಿಮ್ಮ ಹತ್ತಿರದ ಬಸ್ ನಿಲ್ದಾಣವನ್ನು ಹುಡುಕಲು ಮೇಲಿನ 'ನನ್ನ ಸ್ಥಳ ಬಳಸಿ' ಬಟನ್ ಒತ್ತಿ."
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
    header = "Nearest Mysuru bus stops to your location:\n" if lang == "en" else "ನಿಮ್ಮ ಸ್ಥಳಕ್ಕೆ ಹತ್ತಿರದ ಮೈಸೂರು ಬಸ್ ನಿಲ್ದಾಣಗಳು:\n"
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
        header = "Mysuru Transit fleet across our 5 supported routes:\n" if lang == "en" else "ನಮ್ಮ 5 ಮೈಸೂರು ಮಾರ್ಗಗಳ ಬಸ್‌ಗಳು:\n"
        return {"intent": "fleet", "language": lang, "reply": header + "\n".join(lines), "buses": buses, "suggested_view": "timetable"}

    buses = get_buses_for_route(route_number=route_num)
    r_row = query_one(
        "SELECT id, route_number, direction, start_point, destination FROM bus_routes WHERE route_number = %s AND direction = 'Outbound' AND is_active = 1 LIMIT 1",
        (str(route_num),),
    )
    tt, _ = get_route_timetable(r_row["id"], day_filter="All") if r_row else (None, None)
    trip_info = f" ({tt['trip_count']} daily trips, every {tt['service_interval_min']} min)" if tt and tt["trip_count"] else ""
    if not buses:
        reply = (
            f"Standard city buses operate on Route {route_num}{trip_info}."
            if lang == "en"
            else f"ಮಾರ್ಗ {route_num} ನಲ್ಲಿ ಸಾಮಾನ್ಯ ನಗರ ಬಸ್‌ಗಳು ಸೇವೆ ನೀಡುತ್ತವೆ."
        )
    else:
        lines = [f"• {b['bus_number']} ({b.get('vehicle_type') or 'City Bus'} — {b.get('direction') or ''})" for b in buses]
        reply = (
            f"Buses operating on Route {route_num}{trip_info}:\n" + "\n".join(lines)
            if lang == "en"
            else f"ಮಾರ್ಗ {route_num} ನಲ್ಲಿ ಓಡುವ ಬಸ್‌ಗಳು:\n" + "\n".join(lines)
        )
    return {"intent": "fleet", "language": lang, "reply": reply, "buses": buses, "route": r_row, "suggested_view": "timetable"}


def _handle_timetable_query(route_num, stop_obj, lang):
    now = now_ist()
    now_str = now.strftime("%H:%M")

    if stop_obj:
        route_id = None
        if route_num:
            r_match = query_one(
                "SELECT id FROM bus_routes WHERE route_number = %s AND is_active = 1 ORDER BY direction DESC, id ASC LIMIT 1",
                (str(route_num),),
            )
            route_id = r_match["id"] if r_match else None
        data, err = get_next_buses_for_stop(stop_obj["id"], route_id=route_id, day_filter="Today", limit=6)
        if err or not data:
            return {"intent": "timetable", "language": lang, "reply": err or "Could not load schedule for this stop.", "suggested_view": "timetable"}
        upcoming = data["upcoming"]
        earlier = data["earlier"]
        if upcoming:
            lines = [
                f"• Route {u['route_number']} ({u['direction']}) — Arr {u['arrival_time_ampm']} / Dep {u['departure_time_ampm']} (wait {u['waiting_time_min']} min | {u['operating_days']})"
                for u in upcoming
            ]
            reply = (
                f"SCHEDULED upcoming buses at {stop_obj['name']} (as of {fmt_ampm(now_str)} IST):\n" + "\n".join(lines)
                if lang == "en"
                else f"{stop_obj.get('name_kn') or stop_obj['name']} ನಿಲ್ದಾಣದ ಮುಂದಿನ ನಿಗದಿತ ಬಸ್ ಸಮಯ ({fmt_ampm(now_str)} IST):\n" + "\n".join(lines)
            )
        elif earlier:
            lines = [f"• Route {e['route_number']} ({e['direction']}) — {e['departure_time_ampm']} ({e['operating_days']})" for e in earlier[:4]]
            reply = (
                f"Services for today after {fmt_ampm(now_str)} IST have ended at {stop_obj['name']}. Regular daily departures start at:\n" + "\n".join(lines)
                if lang == "en"
                else f"ಇಂದು {fmt_ampm(now_str)} IST ನಂತರ {stop_obj.get('name_kn') or stop_obj['name']} ನಿಲ್ದಾಣದಲ್ಲಿ ಸೇವೆ ಮುಗಿದಿದೆ. ದೈನಂದಿನ ಮೊದಲ ಸಮಯಗಳು:\n" + "\n".join(lines)
            )
        else:
            reply = (
                f"Daily buses operate at {stop_obj['name']} between 7:00 AM and 9:00 PM."
                if lang == "en"
                else f"{stop_obj.get('name_kn') or stop_obj['name']} ನಿಲ್ದಾಣದಲ್ಲಿ ಪ್ರತಿದಿನ ಬೆಳಿಗ್ಗೆ 7:00 – ರಾತ್ರಿ 9:00 ಸೇವೆ ಇರುತ್ತದೆ."
            )
        return {
            "intent": "timetable",
            "language": lang,
            "reply": reply,
            "timetable_card": {
                "title": f"Scheduled Arrivals — {stop_obj['name']}",
                "schedule_type": "SCHEDULED",
                "query_time": fmt_ampm(now_str),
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

    if route_num:
        routes = query_all(
            "SELECT id, route_number, direction, start_point, destination FROM bus_routes WHERE route_number = %s AND is_active = 1 ORDER BY direction DESC, id ASC",
            (str(route_num),),
        )
        if not routes:
            return {"intent": "timetable", "language": lang, "reply": f"Route {route_num} is not supported.", "suggested_view": "timetable"}
        primary = routes[0]
        tt, _ = get_route_timetable(primary["id"], day_filter="Today")
        trips = tt["trips"] if tt else []
        upcoming_trips = [t for t in trips if t.get("is_upcoming")]
        svc_meta = (
            f"First bus: {tt['first_service_ampm']} | Last bus: {tt['last_service_ampm']} | Every {tt['service_interval_min']} min ({tt['operating_days']})"
            if tt else "7:00 AM – 9:00 PM Daily"
        )
        if upcoming_trips:
            lines = [
                f"• {t['trip_label']} ({t['bus_number']}): {t['start_time_ampm']} → {t['end_time_ampm']} ({t['duration_min']} min | {t['operating_days']})"
                for t in upcoming_trips[:5]
            ]
            reply = (
                f"SCHEDULED buses on Route {primary['route_number']} ({primary['start_point']} → {primary['destination']}):\n"
                f"{svc_meta}\nNext departures (as of {fmt_ampm(now_str)} IST):\n" + "\n".join(lines)
                if lang == "en"
                else f"ಮಾರ್ಗ {primary['route_number']} ನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ ({fmt_ampm(now_str)} IST):\n{svc_meta}\n" + "\n".join(lines)
            )
        elif trips:
            lines = [f"• {t['trip_label']}: {t['start_time_ampm']} → {t['end_time_ampm']} ({t['operating_days']})" for t in trips[:4]]
            reply = (
                f"SCHEDULED service on Route {primary['route_number']} has finished for tonight (after {fmt_ampm(now_str)} IST).\n"
                f"{svc_meta}\nFirst trips tomorrow:\n" + "\n".join(lines)
                if lang == "en"
                else f"ಇಂದು ರಾತ್ರಿ ಮಾರ್ಗ {primary['route_number']} ಸೇವೆ ಮುಗಿದಿದೆ.\n{svc_meta}\nನಾಳೆಯ ಮೊದಲ ಸಮಯಗಳು:\n" + "\n".join(lines)
            )
        else:
            reply = f"Route {route_num} operates daily: {svc_meta}."
        return {
            "intent": "timetable",
            "language": lang,
            "reply": reply,
            "route": primary,
            "timetable_card": {
                "title": f"Route {primary['route_number']} ({primary['direction']}) Timetable",
                "schedule_type": "SCHEDULED",
                "query_time": fmt_ampm(now_str),
                "route_id": primary["id"],
                "route_number": primary["route_number"],
                "trip_count": len(trips),
                "upcoming": [
                    {
                        "route_number": primary["route_number"],
                        "direction": primary["direction"],
                        "bus_number": t["bus_number"],
                        "arrival_time_ampm": t["start_time_ampm"],
                        "departure_time_ampm": t["start_time_ampm"],
                        "operating_days": t["operating_days"],
                        "trip_label": t["trip_label"],
                    }
                    for t in (upcoming_trips[:5] if upcoming_trips else trips[:4])
                ],
                "earlier": [],
            },
            "suggested_view": "timetable",
        }

    # General timetable summary across all 5 routes
    routes = query_all(
        "SELECT id, route_number, start_point, destination, first_service_time, last_service_time, service_interval_min "
        "FROM bus_routes WHERE direction = 'Outbound' AND is_active = 1 ORDER BY CAST(route_number AS INT) ASC"
    )
    lines = [
        f"• Route {r['route_number']}: {r['start_point']} ↔ {r['destination']} ({fmt_ampm(r['first_service_time'])} – {fmt_ampm(r['last_service_time'])}, every {r['service_interval_min']} min)"
        for r in routes
    ]
    reply = (
        "All 5 Mysuru bus routes operate daily on scheduled timetables:\n" + "\n".join(lines) +
        "\nAsk with a route number or stop name — e.g., 'What time does Route 119 reach Akashvani?' or 'Next bus on route 62'."
        if lang == "en"
        else "ಎಲ್ಲಾ 5 ಮೈಸೂರು ಬಸ್ ಮಾರ್ಗಗಳ ನಿಗದಿತ ವೇಳಾಪಟ್ಟಿ:\n" + "\n".join(lines)
    )
    return {"intent": "timetable", "language": lang, "reply": reply, "suggested_view": "timetable"}


def _handle_transport_faq(low, lang):
    """Answer general Mysuru city bus transportation & service FAQs cleanly."""
    if any(k in low for k in ("fare", "ticket", "price", "cost", "how much", "rupee", "rs", "shakti", "free for women", "ladies", "ಟಿಕೆಟ್", "ದರ", "ಶಕ್ತಿ", "ಉಚಿತ")):
        return (
            "Fare & Ticket Information:\n"
            "• Ordinary Mysuru city buses follow standard KSRTC stage-based fares — please confirm the exact ticket price with the conductor on board.\n"
            "• Under Karnataka's Shakti scheme, women residents of Karnataka travel free on eligible ordinary KSRTC city buses (carry a valid Karnataka ID).\n"
            "• Exact rupee amounts per stop are not stored here so outdated fares are never shown.",
            "faq",
        ) if lang == "en" else (
            "ಟಿಕೆಟ್ ಮತ್ತು ದರ ಮಾಹಿತಿ:\n"
            "• ಸಾಮಾನ್ಯ ಮೈಸೂರು ನಗರ ಬಸ್‌ಗಳಲ್ಲಿ KSRTC ಹಂತದ ದರಗಳು ಅನ್ವಯಿಸುತ್ತವೆ.\n"
            "• ಕರ್ನಾಟಕದ ಶಕ್ತಿ ಯೋಜನೆಯಡಿ ಅರ್ಹ ಮಹಿಳೆಯರಿಗೆ ಸಾಮಾನ್ಯ ಬಸ್‌ಗಳಲ್ಲಿ ಉಚಿತ ಪ್ರಯಾಣ ಲಭ್ಯವಿದೆ (ಮಾನ್ಯ ಗುರುತಿನ ಚೀಟಿ ಇರಲಿ).",
            "faq",
        )

    if any(k in low for k in ("pass", "student pass", "monthly pass", "senior citizen", "concession", "ಪಾಸ್", "ವಿದ್ಯಾರ್ಥಿ", "ಹಿರಿಯ ನಾಗರಿಕ")):
        return (
            "Bus Passes & Concessions:\n"
            "• KSRTC offers Student Passes, Monthly Commuter Passes, and Senior Citizen concessions on Mysuru city services.\n"
            "• Apply or renew through the Seva Sindhu portal or at the Mysuru City Bus Stand (CBS) pass counter with ID/student proof.",
            "faq",
        ) if lang == "en" else (
            "ಬಸ್ ಪಾಸ್ ಮತ್ತು ರಿಯಾಯಿತಿಗಳು:\n"
            "• ವಿದ್ಯಾರ್ಥಿ ಪಾಸ್, ಮಾಸಿಕ ಪಾಸ್ ಮತ್ತು ಹಿರಿಯ ನಾಗರಿಕರ ರಿಯಾಯಿತಿ KSRTC ನಗರ ಬಸ್‌ಗಳಲ್ಲಿ ಲಭ್ಯವಿದೆ.\n"
            "• ಸೇವಾ ಸಿಂಧು ಪೋರ್ಟಲ್ ಅಥವಾ ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣದ ಪಾಸ್ ಕೌಂಟರ್‌ನಲ್ಲಿ ಅರ್ಜಿ ಸಲ್ಲಿಸಬಹುದು.",
            "faq",
        )

    if any(k in low for k in ("platform", "which bay", "where to board", "cbs platform", "ಪ್ಲಾಟ್‌ಫಾರ್ಮ್")):
        routes = query_all(
            "SELECT route_number, destination, platform_info FROM bus_routes WHERE direction = 'Outbound' AND is_active = 1 ORDER BY CAST(route_number AS INT) ASC"
        )
        lines = [f"• Route {r['route_number']} (→ {r['destination']}): {r.get('platform_info') or 'Check at CBS'}" for r in routes]
        return (
            "Mysuru City Bus Stand (CBS) Boarding Platforms:\n" + "\n".join(lines) +
            "\n(Platform numbers may occasionally change — please confirm on CBS display boards.)",
            "faq",
        )

    if any(k in low for k in ("tourist", "places to visit", "sightseeing", "attraction", "visit in mysuru", "visit in mysore", "ಪ್ರವಾಸಿ")):
        return (
            "Tourist Attractions Connected by Our 5 Mysuru Bus Routes:\n"
            "• Chamundi Betta (Chamundi Hill) & Sri Chamundeshwari Temple → Route 201\n"
            "• Mysore Zoo & Race Course → Route 201\n"
            "• Mysore Palace → Route 116\n"
            "• Dodda Gadiyara (Clock Tower) → Route 119\n"
            "• KRS Dam & Brindavan Gardens → Route 303\n"
            "Ask me about any of these routes for stops and scheduled timings!",
            "faq",
        )

    if any(k in low for k in ("v-201l", "v201l", "volvo", "ac bus", "difference between 201")):
        return (
            "Route 201 vs AC Volvo V-201L:\n"
            "• Standard Route 201 runs CBS ↔ Hardinge Circle ↔ Mysore Zoo ↔ Race Course ↔ ATI ↔ Kurubarahalli Circle ↔ Chamundi Betta (Chamundi Hill).\n"
            "• AC Volvo V-201L is a separate service linking Chamundi Hill / Infosys / L&T. Do not confuse the two when boarding at CBS.",
            "faq",
        )

    if any(k in low for k in ("luggage", "bag", "cycle", "pet", "rules", "safety", "emergency", "helpline", "lost", "peak hour", "rush", "crowded", "traffic", "accessible", "wheelchair", "ಸ್ವಚ್ಛ")):
        return (
            "Mysuru City Bus Travel Tips & Passenger Info:\n"
            "• Peak hours: Typically 8:00–10:30 AM and 5:00–7:30 PM; allow extra buffer time during traffic.\n"
            "• Luggage: Small/medium personal bags are allowed; large commercial cargo may attract extra luggage charge.\n"
            "• Lost & Found / Complaints: Contact the KSRTC Mysuru City Bus Stand (CBS) help desk or call Karnataka Emergency Helpline 112.\n"
            "• Accessibility: Priority seating is reserved near the front for senior citizens, pregnant women, and persons with disabilities.",
            "faq",
        )

    if any(k in low for k in ("hi", "hello", "hey", "good morning", "good evening", "good afternoon", "namaskara", "namaste", "ನಮಸ್ಕಾರ", "ಹಲೋ")):
        return (
            "Hello! I'm the MYSURU TRANSIT Bus Assistant. I can help you with all 5 Mysuru routes (119, 116, 62, 303, 201), stops, scheduled timings (7:00 AM – 9:00 PM), journey duration, 1-transfer connections, fares & passes, CBS platforms, and Mysuru tourist spots. You can type or tap the microphone button to speak!",
            "greeting",
        ) if lang == "en" else (
            "ನಮಸ್ಕಾರ! ನಾನು MYSURU TRANSIT ಬಸ್ ಸಹಾಯಕ. ಮೈಸೂರು ಮಾರ್ಗಗಳು (119, 116, 62, 303, 201), ನಿಲ್ದಾಣಗಳು, ವೇಳಾಪಟ್ಟಿ, ಪ್ರಯಾಣದ ಅವಧಿ, ಟಿಕೆಟ್ ಮಾಹಿತಿ ಮತ್ತು ಪ್ರವಾಸಿ ಸ್ಥಳಗಳ ಬಗ್ಗೆ ಕೇಳಿ!",
            "greeting",
        )

    if any(k in low for k in ("thank", "thanks", "ಧನ್ಯವಾದ")):
        return (
            "You're welcome! Have a safe journey in Mysuru. Ask anytime if you need another bus route or schedule.",
            "greeting",
        ) if lang == "en" else (
            "ಸ್ವಾಗತ! ಮೈಸೂರಿನಲ್ಲಿ ಸುರಕ್ಷಿತ ಪ್ರಯಾಣ ಮಾಡಿ. ಯಾವುದೇ ಬಸ್ ಮಾಹಿತಿ ಬೇಕಿದ್ದರೆ ಕೇಳಿ.",
            "greeting",
        )

    if any(k in low for k in ("who are you", "what can you do", "help", "how to use", "features", "ಸಹಾಯ")):
        return (
            "Here's what I can answer about Mysuru local buses (Routes 119, 116, 62, 303, 201):\n"
            "• Next bus, first/last bus, frequency & exact stop arrival times (7:00 AM – 9:00 PM)\n"
            "• Direct & 1-transfer journeys between any two Mysuru stops with intermediate stops & duration\n"
            "• Boarding platforms at CBS, fares, bus passes & Shakti scheme info\n"
            "• Tourist places (Palace, Zoo, Chamundi Hill, KRS Dam / Brindavan Gardens)\n"
            "• Nearby stops using your location\n"
            "Tap the microphone button next to Ask to use voice input in English or Kannada!",
            "help",
        )

    return None, None


def process_assistant_query(message, language=None, user_lat=None, user_lon=None):
    """
    Main entry point for the database-backed Intelligent Bus Assistant.
    Answers strictly from Mysuru route, stop, fleet, timetable, and transit FAQ knowledge.
    """
    text = (message or "").strip()
    lang = _detect_language(text, language)

    if not text:
        return {
            "intent": "help",
            "language": lang,
            "reply": (
                "Ask me anything about Mysuru city buses (Routes 119, 116, 62, 303, 201) — e.g., 'Next bus on route 303', 'CBS to Chamundi Hill', 'Fare info', or 'What time does Route 119 reach Akashvani?'."
                if lang == "en"
                else "ಮೈಸೂರು ಬಸ್ ಮಾರ್ಗಗಳಾದ 119, 116, 62, 303, 201 ಬಗ್ಗೆ ಕೇಳಿ — ಉದಾ: 'ಮಾರ್ಗ 303 ಮುಂದಿನ ಬಸ್ ಯಾವಾಗ?'."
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

    # 1. Nearby stops
    asks_nearby = any(k in low for k in ("nearest", "nearby", "closest", "near me", "ಹತ್ತಿರ", "ಸಮೀಪ"))
    if asks_nearby and len(matched_stops) == 0:
        res = _handle_nearby(user_lat, user_lon, lang)
        res["engine"] = "rule_based"
        return res

    # 2. Journey between 2+ stops (direct OR 1-transfer connection!)
    if len(matched_stops) >= 2:
        res = _handle_journey_search(matched_stops[0], matched_stops[1], lang)
        res["engine"] = "rule_based"
        return res

    # 3. Fleet / which buses operate on route X
    asks_fleet = any(k in low for k in (
        "which buses", "what buses", "buses operate", "bus numbers", "fleet", "operating buses",
        "ಯಾವ ಬಸ್‌ಗಳು", "ಬಸ್ ಸಂಖ್ಯೆಗಳು",
    ))
    if asks_fleet:
        res = _handle_buses_on_route(matched_routes[0] if matched_routes else None, lang)
        res["engine"] = "rule_based"
        return res

    # 4. General Mysuru transport FAQs (fares, passes, tourist places, platforms, greetings, help)
    if not matched_routes and len(matched_stops) == 0:
        faq_reply, faq_intent = _handle_transport_faq(low, lang)
        if faq_reply:
            return {"intent": faq_intent, "language": lang, "reply": faq_reply, "engine": "rule_based"}

    # Check V-201L / fare / platform even if route number was mentioned
    if any(k in low for k in ("v-201l", "v201l", "difference between 201")):
        faq_reply, faq_intent = _handle_transport_faq(low, lang)
        if faq_reply:
            return {"intent": faq_intent, "language": lang, "reply": faq_reply, "engine": "rule_based"}

    if any(k in low for k in ("fare", "ticket", "price", "cost", "pass", "shakti", "platform", "which bay", "where to board", "ಟಿಕೆಟ್", "ದರ", "ಪ್ಲಾಟ್‌ಫಾರ್ಮ್")) and len(matched_stops) <= 1:
        faq_reply, faq_intent = _handle_transport_faq(low, lang)
        if faq_reply:
            return {"intent": faq_intent, "language": lang, "reply": faq_reply, "engine": "rule_based"}

    # 5. Timetable / schedule / arrival / first / last bus queries
    asks_timetable = any(k in low for k in (
        "next bus", "when will", "when is", "what time", "time does", "reach", "arrival", "arrive",
        "departure", "timetable", "schedule", "timing", "timings", "eta", "estimated arrival",
        "last bus", "first bus", "interval", "frequency", "how often", "operating hours",
        "waiting", "wait time", "how long", "duration",
        "ಯಾವಾಗ", "ಸಮಯ", "ವೇಳಾಪಟ್ಟಿ", "ತಲುಪುತ್ತದೆ", "ಎಷ್ಟು ಹೊತ್ತು", "ಕೊನೆಯ ಬಸ್", "ಮೊದಲ ಬಸ್",
    ))
    if asks_timetable:
        rn = matched_routes[0] if matched_routes else None
        st = matched_stops[0] if len(matched_stops) == 1 else None
        res = _handle_timetable_query(rn, st, lang)
        res["engine"] = "rule_based"
        return res

    # 6. All routes overview
    asks_all_routes = any(k in low for k in ("all routes", "which routes", "supported routes", "list routes", "our routes", "about routes", "ಎಲ್ಲಾ ಮಾರ್ಗ", "ಮಾರ್ಗಗಳ ಬಗ್ಗೆ"))
    if asks_all_routes:
        routes = query_all(
            "SELECT DISTINCT route_number, start_point, destination, first_service_time, last_service_time, service_interval_min "
            "FROM bus_routes WHERE direction = 'Outbound' AND is_active = 1 ORDER BY CAST(route_number AS INT) ASC"
        )
        lines = [
            f"• Route {r['route_number']}: {r['start_point']} ↔ {r['destination']} ({fmt_ampm(r['first_service_time'])}–{fmt_ampm(r['last_service_time'])}, every {r['service_interval_min']} min)"
            for r in routes
        ]
        header = "Mysuru Transit Supported Routes (Daily Service):\n" if lang == "en" else "ಬೆಂಬಲಿತ ಮೈಸೂರು ಬಸ್ ಮಾರ್ಗಗಳು:\n"
        return {"intent": "list_routes", "language": lang, "reply": header + "\n".join(lines), "engine": "rule_based"}

    # 7. Specific route lookup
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

    # 8. Specific stop lookup
    if len(matched_stops) == 1:
        res = _handle_stop_lookup(matched_stops[0], lang)
        res["engine"] = "rule_based"
        return res

    # 9. Unsupported route number check
    other_nums = re.findall(r"\b(\d{1,4})\b", low)
    if other_nums and not matched_routes:
        reply = (
            f"Route {other_nums[0]} is not currently included. MYSURU TRANSIT covers Mysuru city routes 119, 116, 62, 303, and 201. "
            "Ask me about any of these routes, their stops, or scheduled timings!"
            if lang == "en"
            else f"ಮಾರ್ಗ {other_nums[0]} ಪ್ರಸ್ತುತ ಲಭ್ಯವಿಲ್ಲ. MYSURU TRANSIT ಮೈಸೂರು ಮಾರ್ಗಗಳಾದ 119, 116, 62, 303 ಮತ್ತು 201 ಅನ್ನು ಮಾತ್ರ ಒಳಗೊಂಡಿದೆ."
        )
        return {"intent": "unsupported", "language": lang, "reply": reply, "engine": "rule_based"}

    # 10. Friendly helpful fallback (zero GPS mentions)
    reply = (
        "Here's how I can help with Mysuru city buses (Routes 119, 116, 62, 303, 201):\n"
        "• 'Tell me about route 201' or 'All routes'\n"
        "• 'How can I travel from Kuvempunagar to Chamundi Hill?'\n"
        "• 'What time does Route 119 reach Akashvani?'\n"
        "• 'What is the last bus on route 62?'\n"
        "• 'Bus fare, passes, and Shakti scheme info'\n"
        "• 'Tourist places by bus in Mysuru'"
        if lang == "en"
        else "ಮೈಸೂರು ನಗರ ಬಸ್ ಮಾಹಿತಿಗಾಗಿ (ಮಾರ್ಗಗಳು 119, 116, 62, 303, 201) ಹೀಗೆ ಕೇಳಬಹುದು:\n"
        "• 'ಮಾರ್ಗ 303 ಮುಂದಿನ ಬಸ್ ಯಾವಾಗ?'\n"
        "• 'ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣದಿಂದ ಇನ್ಫೋಸಿಸ್‌ಗೆ ಹೇಗೆ ಹೋಗುವುದು?'\n"
        "• 'ಮಾರ್ಗ 119 ತೋರಿಸಿ'\n"
        "• 'ಟಿಕೆಟ್ ದರ ಮತ್ತು ಪಾಸ್ ಮಾಹಿತಿ'"
    )
    return {"intent": "fallback", "language": lang, "reply": reply, "engine": "rule_based"}
