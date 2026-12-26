#!/usr/bin/env python3
"""
MYSURU TRANSIT — External GPS Device / Android Service Test Client

Sends authenticated real-format GPS JSON payloads to POST /api/gps/update
(for testing hardware trackers, Traccar relays, or Android foreground services
against localhost or PythonAnywhere HTTPS).

Zero credentials are hardcoded — pass --api-key or --device-token (or set
GPS_INGEST_API_KEY in your environment).

Examples:
  # Single GPS fix using per-bus device token
  py -3 scripts/test_gps_device.py --url https://sinchana04.pythonanywhere.com ^
      --bus-number KA-09-UNIT-201 --device-token <TOKEN> --lat 12.3008 --lon 76.6677

  # Replay 5 sample road coordinates from cached Route 201 every 3 seconds
  py -3 scripts/test_gps_device.py --url http://127.0.0.1:5000 ^
      --bus-number KA-09-UNIT-201 --api-key <KEY> --replay-route 201 --steps 5 --interval 3
"""

import argparse
from datetime import datetime, timezone
import json
import os
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def post_fix(base_url, headers, payload):
    url = base_url.rstrip("/") + "/api/gps/update"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        return exc.code, body


def load_route_points(route_number, max_steps):
    path = os.path.join(ROOT, "static", "data", f"route_{route_number}_road.json")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Cached road file not found: {path}")
    data = json.load(open(path, "r", encoding="utf-8"))
    pts = data.get("outbound") or data.get("coordinates") or []
    if not pts:
        raise ValueError(f"No outbound coordinates found in {path}")
    step = max(1, len(pts) // max(1, max_steps))
    return pts[::step][:max_steps]


def main():
    parser = argparse.ArgumentParser(description="Test POST /api/gps/update as an external GPS device.")
    parser.add_argument("--url", default="http://127.0.0.1:5000", help="Base URL of Mysuru Transit server")
    parser.add_argument("--bus-number", required=True, help="Registered bus number, e.g. KA-09-UNIT-201")
    parser.add_argument("--api-key", default=os.environ.get("GPS_INGEST_API_KEY", ""), help="X-GPS-API-Key value")
    parser.add_argument("--device-token", default="", help="Per-bus X-Device-Token value")
    parser.add_argument("--lat", type=float, help="Single fix latitude")
    parser.add_argument("--lon", type=float, help="Single fix longitude")
    parser.add_argument("--speed", type=float, default=24.0, help="Speed in km/h")
    parser.add_argument("--accuracy", type=float, default=8.5, help="GPS accuracy in meters")
    parser.add_argument("--replay-route", choices=["201", "116", "119", "62"], help="Replay cached road points")
    parser.add_argument("--steps", type=int, default=5, help="Number of points to send during replay")
    parser.add_argument("--interval", type=float, default=3.0, help="Seconds between replay posts")
    args = parser.parse_args()

    headers = {}
    if args.device_token:
        headers["X-Device-Token"] = args.device_token
    elif args.api_key:
        headers["X-GPS-API-Key"] = args.api_key
    else:
        print("Error: provide --device-token or --api-key (or set GPS_INGEST_API_KEY).", file=sys.stderr)
        sys.exit(2)

    if args.replay_route:
        points = load_route_points(args.replay_route, args.steps)
        print(f"Sending {len(points)} fixes from route {args.replay_route} to {args.url} ...")
        for i, pt in enumerate(points, start=1):
            payload = {
                "bus_number": args.bus_number,
                "latitude": pt[0],
                "longitude": pt[1],
                "speed_kmh": args.speed,
                "accuracy_m": args.accuracy,
                "tracking_mode": "REAL",
                "provider_name": "test_gps_device.py",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            code, resp = post_fix(args.url, headers, payload)
            print(f"  [{i}/{len(points)}] HTTP {code} ({pt[0]:.5f}, {pt[1]:.5f}) -> {resp}")
            if i < len(points):
                time.sleep(args.interval)
    elif args.lat is not None and args.lon is not None:
        payload = {
            "bus_number": args.bus_number,
            "latitude": args.lat,
            "longitude": args.lon,
            "speed_kmh": args.speed,
            "accuracy_m": args.accuracy,
            "tracking_mode": "REAL",
            "provider_name": "test_gps_device.py",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        code, resp = post_fix(args.url, headers, payload)
        print(f"HTTP {code} -> {resp}")
    else:
        print("Error: specify either --lat & --lon OR --replay-route.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
