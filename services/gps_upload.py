"""
GPS Data File Parser & Validator (CSV, JSON, GPX) for MYSURU TRANSIT.

IMPORTANT INTEGRITY RULE:
Uploaded files are ALWAYS stored with:
  source_type = 'historical'
  is_historical = 1
They NEVER overwrite the live `tracking_status` table and are ALWAYS labelled
as Historical Tracking / Playback (never Live GPS).
"""

import csv
import io
import json
import math
import xml.etree.ElementTree as ET

from db import execute_write, query_one
from services.tracking import now_utc_naive, parse_timestamp


def _normalize_route_ref(val):
    if val is None:
        return ""
    return str(val).strip()


def _validate_fix(item, default_bus, default_route_id, row_label):
    """Validate a single uploaded GPS record. Returns (clean_dict, error_str)."""
    # Resolve bus
    bus = default_bus
    raw_bus_num = str(item.get("bus_number") or item.get("bus") or "").strip()
    raw_device_id = str(item.get("gps_device_id") or item.get("device_id") or "").strip()

    if raw_device_id:
        found = query_one("SELECT * FROM buses WHERE gps_device_id = %s", (raw_device_id,))
        if found:
            bus = found
    elif raw_bus_num and bus is None:
        found = query_one("SELECT * FROM buses WHERE bus_number = %s", (raw_bus_num,))
        if found:
            bus = found
    elif raw_bus_num and bus is not None:
        # Allow matching either exact registered bus_number OR its assigned route number (e.g. "201")
        assigned_route = query_one("SELECT route_number FROM bus_routes WHERE id = %s", (default_route_id or bus.get("route_id"),))
        rn = str(assigned_route["route_number"]) if assigned_route else ""
        if raw_bus_num != bus["bus_number"] and raw_bus_num != rn:
            return None, f"{row_label}: bus_number '{raw_bus_num}' does not match selected bus '{bus['bus_number']}'."

    if not bus:
        return None, f"{row_label}: Could not match a registered bus."

    # Coordinates validation
    raw_lat = item.get("latitude") if item.get("latitude") is not None else item.get("lat")
    raw_lon = (
        item.get("longitude")
        if item.get("longitude") is not None
        else (item.get("lon") if item.get("lon") is not None else item.get("lng"))
    )
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        return None, f"{row_label}: Invalid numeric latitude/longitude ({raw_lat}, {raw_lon})."

    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        return None, f"{row_label}: Latitude/longitude must be finite numbers."
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None, f"{row_label}: Coordinates out of range ({lat}, {lon})."
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return None, f"{row_label}: Rejected unacquired GPS fix (0, 0)."

    # Speed validation (optional)
    speed_kmh = None
    raw_speed = item.get("speed_kmh") if item.get("speed_kmh") is not None else item.get("speed")
    if raw_speed is not None and str(raw_speed).strip() != "":
        try:
            speed_kmh = round(float(raw_speed), 2)
        except (TypeError, ValueError):
            return None, f"{row_label}: Invalid speed '{raw_speed}'."
        if speed_kmh < 0 or speed_kmh > 140:
            return None, f"{row_label}: Speed {speed_kmh} km/h out of range (0–140)."

    # Heading validation (optional)
    heading_deg = None
    raw_heading = item.get("heading_deg") if item.get("heading_deg") is not None else item.get("heading")
    if raw_heading is not None and str(raw_heading).strip() != "":
        try:
            heading_deg = round(float(raw_heading) % 360.0, 2)
        except (TypeError, ValueError):
            return None, f"{row_label}: Invalid heading '{raw_heading}'."

    # Timestamp validation (required for historical playback)
    raw_ts = item.get("timestamp") or item.get("recorded_at") or item.get("time")
    parsed_dt = parse_timestamp(raw_ts)
    if not parsed_dt:
        return None, f"{row_label}: Missing or invalid timestamp '{raw_ts}'."

    route_id = default_route_id or bus.get("route_id")

    return {
        "bus_id": bus["id"],
        "route_id": route_id,
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "speed_kmh": speed_kmh,
        "heading_deg": heading_deg,
        "recorded_at": parsed_dt.strftime("%Y-%m-%d %H:%M:%S"),
    }, None


def _parse_csv(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not reader.fieldnames:
        return [], ["CSV file has no header row."]
    rows = []
    for idx, row in enumerate(reader, start=2):
        # Lowercase stripped keys for flexible header matching
        cleaned = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        if not any(cleaned.values()):
            continue
        rows.append((f"Row {idx}", cleaned))
    return rows, []


def _parse_json(text):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], [f"Invalid JSON: {exc}"]
    if isinstance(data, dict):
        # Accept single fix OR wrapper {"records": [...]} / {"updates": [...]} / {"points": [...]}
        for key in ("records", "updates", "points", "data", "locations"):
            if isinstance(data.get(key), list):
                return [(f"Item {i+1}", item) for i, item in enumerate(data[key]) if isinstance(item, dict)], []
        return [("Item 1", data)], []
    if isinstance(data, list):
        return [(f"Item {i+1}", item) for i, item in enumerate(data) if isinstance(item, dict)], []
    return [], ["JSON root must be an object or array of GPS records."]


def _parse_gpx(text):
    # Guard against XML entity expansion by refusing DTD declarations
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        return [], ["GPX XML with DOCTYPE/ENTITY declarations is rejected for security."]
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return [], [f"Invalid GPX XML: {exc}"]

    items = []
    # Support default GPX namespace or namespace-less tags
    idx = 0
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("trkpt", "rtept", "wpt"):
            idx += 1
            rec = {
                "lat": elem.attrib.get("lat"),
                "lon": elem.attrib.get("lon"),
            }
            for child in elem:
                ctag = child.tag.split("}")[-1].lower()
                if ctag == "time" and child.text:
                    rec["timestamp"] = child.text.strip()
                elif ctag == "speed" and child.text:
                    # GPX speed is typically m/s; store as km/h if <= 40 m/s
                    try:
                        ms = float(child.text.strip())
                        rec["speed_kmh"] = round(ms * 3.6, 2) if ms >= 0 else None
                    except ValueError:
                        rec["speed_kmh"] = child.text.strip()
                elif ctag == "course" and child.text:
                    rec["heading_deg"] = child.text.strip()
            items.append((f"Trackpoint {idx}", rec))

    if not items:
        return [], ["No <trkpt>, <rtept>, or <wpt> elements found in GPX file."]
    return items, []


def process_gps_upload(file_bytes, filename, bus_id=None, route_id=None, uploaded_by="admin"):
    """
    Parse, validate, and persist an uploaded CSV / JSON / GPX GPS file as
    HISTORICAL data (source_type='historical', is_historical=1).
    Never updates `tracking_status` (live tracking table).
    """
    ext = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    if ext not in ("csv", "json", "gpx"):
        return None, "Unsupported file format. Allowed formats: CSV, JSON, GPX."

    bus = None
    if bus_id is not None:
        bus = query_one("SELECT * FROM buses WHERE id = %s", (int(bus_id),))
        if not bus:
            return None, "Selected bus not found."

    if route_id is not None:
        r_ok = query_one("SELECT id FROM bus_routes WHERE id = %s", (int(route_id),))
        if not r_ok:
            return None, "Selected route not found."
    elif bus:
        route_id = bus.get("route_id")

    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "File must be UTF-8 encoded text."

    if ext == "csv":
        parsed_rows, fatal = _parse_csv(text)
    elif ext == "json":
        parsed_rows, fatal = _parse_json(text)
    else:
        parsed_rows, fatal = _parse_gpx(text)

    if fatal:
        return None, fatal[0]

    accepted = []
    errors = []
    provider_label = f"Historical Upload ({ext.upper()}: {filename[:60]})"

    for row_label, raw_item in parsed_rows:
        clean, err = _validate_fix(raw_item, bus, route_id, row_label)
        if err:
            errors.append(err)
            continue
        execute_write(
            """
            INSERT INTO gps_locations
              (bus_id, route_id, latitude, longitude, speed_kmh, heading_deg,
               source_type, is_historical, provider_name, uploaded_by, recorded_at)
            VALUES (%s, %s, %s, %s, %s, %s, 'historical', 1, %s, %s, %s)
            """,
            (
                clean["bus_id"],
                clean["route_id"],
                clean["latitude"],
                clean["longitude"],
                clean["speed_kmh"],
                clean["heading_deg"],
                provider_label,
                uploaded_by,
                clean["recorded_at"],
            ),
        )
        accepted.append(clean)

    return {
        "filename": filename,
        "format": ext.upper(),
        "data_classification": "Historical Tracking / Playback (NOT Live GPS)",
        "total_records": len(parsed_rows),
        "accepted_count": len(accepted),
        "rejected_count": len(errors),
        "errors": errors[:50],
        "bus_id": bus["id"] if bus else None,
        "bus_number": bus["bus_number"] if bus else None,
        "route_id": route_id,
    }, None
