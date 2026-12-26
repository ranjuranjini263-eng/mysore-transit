"""
End-to-end automated verification tests for MYSURU TRANSIT.
Runs against an isolated temporary SQLite database so no production data is touched.
"""

from datetime import datetime, timedelta, timezone
import os
import sys
import tempfile
import unittest

# Ensure project root is importable
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import Config

TMP_DB = os.path.join(tempfile.gettempdir(), "mysuru_transit_test.db")
if os.path.exists(TMP_DB):
    os.remove(TMP_DB)

Config.DB_ENGINE = "sqlite"
Config.SQLITE_PATH = TMP_DB
Config.GPS_INGEST_API_KEY = "test-gps-secret-key"

from app import app  # noqa: E402


class MysuruTransitTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(TMP_DB):
            os.remove(TMP_DB)

    def test_01_homepage_and_system_info(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"MYSURU TRANSIT", res.data)

        info = self.client.get("/api/system/info").get_json()
        self.assertEqual(info["counts"]["route_numbers"], 5)
        self.assertEqual(set(info["supported_routes"]), {"119", "116", "62", "303", "201"})
        self.assertFalse(info["gps"]["live_gps_available"])

    def test_02_all_five_routes_and_stop_sequences(self):
        data = self.client.get("/api/routes").get_json()
        nums = {r["route_number"] for r in data["routes"]}
        self.assertEqual(nums, {"119", "116", "62", "303", "201"})

        for route in data["routes"]:
            detail = self.client.get(f"/api/routes/{route['id']}").get_json()
            seqs = [s["sequence_no"] for s in detail["stops"]]
            self.assertEqual(seqs, sorted(seqs))
            self.assertGreaterEqual(len(seqs), 5)

    def test_03_journey_planner(self):
        stops = self.client.get("/api/stops").get_json()["stops"]
        by_name = {s["name"]: s["id"] for s in stops}
        cbs = by_name["Mysuru City Bus Stand (CBS)"]
        infosys = by_name["Infosys Campus Gate (Hebbal)"]
        res = self.client.get(f"/api/suggest?from={cbs}&to={infosys}").get_json()
        self.assertTrue(res["found"])
        self.assertEqual(res["route"]["route_number"] in {"119", "116"}, True)

    def test_04_nearby_stops(self):
        res = self.client.get("/api/stops/nearby?lat=12.3095&lon=76.6524&limit=5").get_json()
        self.assertEqual(len(res["stops"]), 5)
        self.assertEqual(res["stops"][0]["name"], "Mysuru City Bus Stand (CBS)")

    def test_05_assistant_english_and_kannada(self):
        r1 = self.client.post("/api/assistant/query", json={
            "message": "How can I travel from Mysuru City Bus Stand to Infosys?"
        }).get_json()
        self.assertEqual(r1["intent"], "journey")
        self.assertTrue(r1["found"])

        r2 = self.client.post("/api/assistant/query", json={
            "message": "Show me route 119"
        }).get_json()
        self.assertEqual(r2["intent"], "route_info")
        self.assertIn("119", r2["reply"])

        r3 = self.client.post("/api/assistant/query", json={
            "message": "ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣದಿಂದ ಇನ್ಫೋಸಿಸ್‌ಗೆ ಹೇಗೆ ಹೋಗುವುದು?"
        }).get_json()
        self.assertEqual(r3["language"], "kn")
        self.assertTrue(r3["found"])

        r4 = self.client.post("/api/assistant/query", json={
            "message": "Is route 303 currently being tracked?"
        }).get_json()
        self.assertEqual(r4["intent"], "tracking")
        self.assertTrue(any(w in r4["reply"].lower() for w in ("offline", "unconfigured", "unavailable")))

    def test_06_live_gps_honesty_and_simulated_separation(self):
        live = self.client.get("/api/tracking/live").get_json()
        self.assertFalse(live["live_gps_available"])
        self.assertEqual(live["mode"], "real_gps")

        sim = self.client.get("/api/tracking/simulated?time=07:45").get_json()
        self.assertTrue(sim["is_simulated"])
        self.assertEqual(sim["mode_label"], "Simulated GPS – Demonstration Only")

    def test_07_gps_ingestion_auth_and_active_signal(self):
        # Unauthorized rejected
        unauth = self.client.post("/api/gps/update", json={"bus_number": "KA-09-UNIT-303", "latitude": 12.32, "longitude": 76.63})
        self.assertEqual(unauth.status_code, 401)

        # Authorized real GPS fix accepted
        now_iso = datetime.now(timezone.utc).isoformat()
        ok = self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={
                "bus_number": "KA-09-UNIT-303",
                "latitude": 12.3218,
                "longitude": 76.6372,
                "speed_kmh": 24.0,
                "timestamp": now_iso,
            },
        )
        self.assertEqual(ok.status_code, 201)

        # Live dashboard now reflects genuine active signal
        live = self.client.get("/api/tracking/live?route_number=303").get_json()
        self.assertTrue(live["live_gps_available"])
        self.assertEqual(live["active_buses"], 1)
        self.assertEqual(live["buses"][0]["signal_status"], "active")
        self.assertIsNotNone(live["buses"][0]["location_context"]["eta_to_next_stop_min"])

        # Stale fix classified properly
        old_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={
                "bus_number": "KA-09-UNIT-119",
                "latitude": 12.3155,
                "longitude": 76.6455,
                "timestamp": old_iso,
            },
        )
        live_119 = self.client.get("/api/tracking/live?route_number=119").get_json()
        self.assertEqual(live_119["buses"][0]["signal_status"], "stale")

    def test_08_admin_auth_and_crud_updates_passenger_view(self):
        # Unauthenticated blocked
        self.assertEqual(self.client.get("/api/admin/buses").status_code, 401)

        # Login with existing seeded admin account
        login = self.client.post("/api/admin/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["role"], "superadmin")

        # Create stop via admin and verify visible in public /api/stops
        create = self.client.post("/api/admin/stops", json={
            "name": "Test Verification Stop",
            "name_kn": "ಪರೀಕ್ಷಾ ನಿಲ್ದಾಣ",
            "latitude": 12.3100,
            "longitude": 76.6400,
            "facilities": "Passenger Shelter",
            "verification_status": "verified",
        })
        self.assertEqual(create.status_code, 201)
        sid = create.get_json()["stop"]["id"]

        stops = self.client.get("/api/stops").get_json()["stops"]
        self.assertTrue(any(s["name"] == "Test Verification Stop" for s in stops))

        # Clean up stop
        self.assertEqual(self.client.delete(f"/api/admin/stops/{sid}").status_code, 200)

    def test_09_phone_demo_gps_isolated_from_real_live_gps(self):
        # /driver-gps page loads with secure Bus Driver GPS Tracker UI
        page = self.client.get("/driver-gps")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"BUS DRIVER GPS TRACKER", page.data)

        # Unsupported route rejected
        bad = self.client.post("/api/driver-gps/update", json={
            "route_number": "999",
            "latitude": 12.31,
            "longitude": 76.65,
        })
        self.assertEqual(bad.status_code, 400)

        # Valid phone demo GPS fix saved via POST /api/tracking/phone-demo into live_gps
        ok = self.client.post("/api/tracking/phone-demo", json={
            "route_id": "119",
            "direction": "Outbound",
            "lat": 12.3264,
            "lng": 76.6318,
            "speed": 21.5,
            "accuracy_m": 8.0,
        })
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.get_json()["record"]["source_label"], "Demo GPS (Phone Feed)")

        # Verify persisted inside live_gps table
        from db import query_all
        rows = query_all("SELECT route_id, lat, lng, speed, updated_at FROM live_gps WHERE route_id = '119'")
        self.assertGreaterEqual(len(rows), 1)
        self.assertAlmostEqual(float(rows[-1]["lat"]), 12.3264, places=4)

        # Visible in /api/tracking/phone-demo with both "119" and "Route 119"
        demo = self.client.get("/api/tracking/phone-demo?route_number=Route%20119").get_json()
        self.assertEqual(demo["active_feeds"], 1)
        self.assertEqual(demo["feeds"][0]["route_number"], "119")
        self.assertEqual(demo["feeds"][0]["source_label"], "Demo GPS (Phone Feed)")
        self.assertEqual(demo["feeds"][0]["signal_status"], "active")

        # Stop deactivates feed
        stop = self.client.post("/api/driver-gps/stop", json={"route_number": "119"})
        self.assertEqual(stop.status_code, 200)
        after = self.client.get("/api/tracking/phone-demo").get_json()
        self.assertEqual(after["active_feeds"], 0)

    def test_10_route_201_chamundi_betta_complete(self):
        routes = self.client.get("/api/routes").get_json()["routes"]
        r201_out = next(r for r in routes if r["route_number"] == "201" and r["direction"] == "Outbound")
        self.assertEqual(r201_out["route_name"], "Chamundi Betta / Chamundi Hill")
        self.assertIn("Chamundi Betta", r201_out["destination"])
        self.assertEqual(r201_out["city"], "Mysuru")

        # Ordered stops verified
        detail = self.client.get(f"/api/routes/{r201_out['id']}").get_json()
        names = [s["name"] for s in detail["stops"]]
        self.assertEqual(names[0], "Mysuru City Bus Stand (CBS)")
        self.assertEqual(names[-1], "Chamundi Betta (Chamundi Hill)")
        self.assertEqual(len(names), 7)
        self.assertNotIn("Infosys Campus Gate (Hebbal)", names)

        # Road geometry returns cached road polyline (>100 vertices)
        geo = self.client.get(f"/api/routes/{r201_out['id']}/geometry").get_json()
        self.assertEqual(geo["source"], "osrm_cached_route_201")
        self.assertGreater(len(geo["coordinates"]), 100)

        # Journey planner recommends 201 for CBS -> Chamundi Betta
        stops = {s["name"]: s["id"] for s in self.client.get("/api/stops").get_json()["stops"]}
        ok = self.client.get(f"/api/suggest?from={stops['Mysuru City Bus Stand (CBS)']}&to={stops['Chamundi Betta (Chamundi Hill)']}").get_json()
        self.assertTrue(ok["found"])
        self.assertEqual(ok["route"]["route_number"], "201")

        # Journey planner does NOT recommend 201 from unserved stop (Infosys)
        bad = self.client.get(f"/api/suggest?from={stops['Infosys Campus Gate (Hebbal)']}&to={stops['Chamundi Betta (Chamundi Hill)']}").get_json()
        self.assertFalse(bad["found"])

        # Bus Assistant English & Kannada queries
        for q in (
            "Which bus goes to Chamundi Hill?",
            "How can I reach Chamundi Betta?",
            "Show me the 201 bus route",
            "Where can I board the Chamundi Hill bus?",
            "ಚಾಮುಂಡಿ ಬೆಟ್ಟಕ್ಕೆ ಯಾವ ಬಸ್ ಹೋಗುತ್ತದೆ?",
        ):
            ans = self.client.post("/api/assistant/query", json={"message": q}).get_json()
            self.assertIn("201", ans["reply"])

        # All other four routes preserved
        nums = {r["route_number"] for r in routes}
        self.assertEqual(nums, {"119", "116", "62", "303", "201"})

    def test_11_gps_upload_playback_device_auth_and_guards(self):
        import io
        # 1. Authenticate as admin
        login = self.client.post("/api/admin/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(login.status_code, 200)

        # Find bus KA-09-UNIT-201 (assigned to Route 201 — Chamundi Betta)
        buses = self.client.get("/api/admin/buses").get_json()["buses"]
        bus201 = next(b for b in buses if b["bus_number"] == "KA-09-UNIT-201")
        self.assertNotIn("device_token_hash", bus201)

        # 2. Generate per-bus device token
        tok_res = self.client.post(f"/api/admin/buses/{bus201['id']}/device-token").get_json()
        device_token = tok_res["device_token"]
        self.assertTrue(len(device_token) >= 16)

        # 3. Upload CSV with 2 valid rows + 2 invalid rows (bad coords + (0,0))
        csv_data = (
            "timestamp,bus_number,latitude,longitude,speed\n"
            "2026-12-26T04:00:00Z,201,12.3095,76.6524,20\n"
            "2026-12-26T04:05:00Z,201,12.2749,76.6711,25\n"
            "2026-12-26T04:06:00Z,201,999.0,76.67,25\n"
            "2026-12-26T04:07:00Z,201,0.0,0.0,10\n"
        ).encode("utf-8")
        up_csv = self.client.post(
            "/api/admin/gps/upload",
            data={"bus_id": str(bus201["id"]), "file": (io.BytesIO(csv_data), "route201.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up_csv.status_code, 201)
        s_csv = up_csv.get_json()
        self.assertEqual(s_csv["accepted_count"], 2)
        self.assertEqual(s_csv["rejected_count"], 2)
        self.assertIn("Historical", s_csv["data_classification"])

        # 4. Upload JSON & GPX historical files
        json_data = b'[{"bus_number":"201","latitude":12.3008,"longitude":76.6677,"speed":22,"timestamp":"2026-12-26T04:10:00Z"}]'
        up_json = self.client.post(
            "/api/admin/gps/upload",
            data={"bus_id": str(bus201["id"]), "file": (io.BytesIO(json_data), "sample.json")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up_json.status_code, 201)
        self.assertEqual(up_json.get_json()["accepted_count"], 1)

        gpx_data = (
            b'<?xml version="1.0"?><gpx version="1.1"><trk><trkseg>'
            b'<trkpt lat="12.3017" lon="76.6794"><time>2026-12-26T04:15:00Z</time></trkpt>'
            b'</trkseg></trk></gpx>'
        )
        up_gpx = self.client.post(
            "/api/admin/gps/upload",
            data={"bus_id": str(bus201["id"]), "file": (io.BytesIO(gpx_data), "sample.gpx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up_gpx.status_code, 201)
        self.assertEqual(up_gpx.get_json()["accepted_count"], 1)

        # 5. Historical uploads must NEVER show up as LIVE GPS
        live_before = self.client.get("/api/tracking/live?route_number=201").get_json()
        self.assertEqual(live_before["buses"][0]["status_label"], "OFFLINE")
        self.assertIsNone(live_before["buses"][0]["latitude"])
        self.assertNotIn("gps_device_id", live_before["buses"][0])

        # 6. Historical playback returns all 4 uploaded points chronologically
        pb = self.client.get(f"/api/admin/gps-playback?bus_id={bus201['id']}&date=2026-12-26").get_json()
        self.assertFalse(pb["is_live"])
        self.assertEqual(pb["point_count"], 4)

        # 7. Reject malformed / out-of-range / future / invalid source_type GPS updates
        self.client.post("/api/admin/logout")
        bad_id = self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={"bus_id": "abc", "latitude": 12.3, "longitude": 76.6},
        )
        self.assertEqual(bad_id.status_code, 400)

        bad_zero = self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={"bus_number": "KA-09-UNIT-201", "latitude": 0, "longitude": 0},
        )
        self.assertEqual(bad_zero.status_code, 400)

        future_ts = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        bad_fut = self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={"bus_number": "KA-09-UNIT-201", "latitude": 12.3008, "longitude": 76.6677, "timestamp": future_ts},
        )
        self.assertEqual(bad_fut.status_code, 400)

        bad_src = self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={"bus_number": "KA-09-UNIT-201", "latitude": 12.3008, "longitude": 76.6677, "source_type": "fake"},
        )
        self.assertEqual(bad_src.status_code, 400)

        # 8. Driver login with wrong token fails (401), correct token succeeds (201 live push)
        drv_bad = self.client.post("/api/driver/login", json={"bus_number": "KA-09-UNIT-201", "device_token": "wrong-token"})
        self.assertEqual(drv_bad.status_code, 401)

        drv_ok = self.client.post("/api/driver/login", json={"bus_number": "KA-09-UNIT-201", "device_token": device_token})
        self.assertEqual(drv_ok.status_code, 200)

        now_iso = datetime.now(timezone.utc).isoformat()
        push1 = self.client.post("/api/driver/gps/push", json={
            "latitude": 12.3008, "longitude": 76.6677, "speed_kmh": 24.0, "timestamp": now_iso,
        })
        self.assertEqual(push1.status_code, 201)
        self.assertEqual(push1.get_json()["record"]["status_label"], "LIVE")

        # Delayed older fix archived without overwriting newer LIVE position
        older_iso = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
        push_old = self.client.post("/api/driver/gps/push", json={
            "latitude": 12.3095, "longitude": 76.6524, "speed_kmh": 15.0, "timestamp": older_iso,
        })
        self.assertEqual(push_old.status_code, 201)
        self.assertTrue(push_old.get_json()["record"]["out_of_order"])

        live_after = self.client.get("/api/tracking/live?route_number=201").get_json()
        self.assertEqual(live_after["buses"][0]["status_label"], "LIVE")
        self.assertAlmostEqual(live_after["buses"][0]["latitude"], 12.3008, places=4)
        self.assertEqual(live_after["buses"][0]["route_name"], "Chamundi Betta / Chamundi Hill")

        # Simulated fix does NOT overwrite live real_gps tracking_status
        self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={"bus_number": "KA-09-UNIT-201", "latitude": 12.2749, "longitude": 76.6711, "source_type": "simulated"},
        )
        live_still = self.client.get("/api/tracking/live?route_number=201").get_json()
        self.assertEqual(live_still["buses"][0]["status_label"], "LIVE")
        self.assertAlmostEqual(live_still["buses"][0]["latitude"], 12.3008, places=4)

    def test_12_maps_status_and_assistant_live_gps_queries(self):
        # /api/maps/status never leaks any server key
        m = self.client.get("/api/maps/status").get_json()
        self.assertIn("google_maps_browser_configured", m)
        self.assertIn("google_maps_server_configured", m)
        self.assertNotIn("server_key", str(m).lower())

        # /api/system/info exposes accurate overall_status and missing_config
        info = self.client.get("/api/system/info").get_json()
        self.assertIn(info["gps"]["overall_status"], {"LIVE", "STALE", "OFFLINE", "UNCONFIGURED"})
        self.assertIn("maps", info)

        # Bus Assistant answers live GPS queries accurately
        for q in (
            "Where is bus 201 now?",
            "Is the Chamundi Betta bus currently being tracked?",
            "When was the bus location last updated?",
        ):
            res = self.client.post("/api/assistant/query", json={"message": q}).get_json()
            self.assertEqual(res["intent"], "tracking")
            self.assertIn("overall_status", res)

    def test_13_routes_116_119_62_verified_distances_and_geometry(self):
        routes = self.client.get("/api/routes").get_json()["routes"]
        by_key = {(r["route_number"], r["direction"]): r for r in routes}

        expected = {
            ("116", "Outbound"): (18, 18.70),
            ("116", "Inbound"): (18, 18.70),
            ("119", "Outbound"): (17, 17.39),
            ("119", "Inbound"): (17, 17.39),
            ("62", "Outbound"): (10, 11.09),
            ("62", "Inbound"): (10, 11.09),
        }
        for key, (stop_cnt, dist_km) in expected.items():
            r = by_key[key]
            self.assertEqual(r["verification_status"], "partially_verified")
            detail = self.client.get(f"/api/routes/{r['id']}").get_json()
            self.assertEqual(len(detail["stops"]), stop_cnt)
            self.assertAlmostEqual(detail["total_distance_km"], dist_km, places=1)
            self.assertIsNotNone(detail["estimated_duration_minutes"])
            geo = self.client.get(f"/api/routes/{r['id']}/geometry").get_json()
            self.assertGreater(len(geo["coordinates"]), 100)

        # Verify corrected coordinates for VVWW & ESI Hospital
        stops = {s["name"]: s for s in self.client.get("/api/stops").get_json()["stops"]}
        self.assertAlmostEqual(stops["Vani Vilas Water Works"]["latitude"], 12.32016, places=4)
        self.assertAlmostEqual(stops["E.S.I. Hospital"]["latitude"], 12.33690, places=4)

        # Journey Planner recommends Route 62 for CBS -> Ramakrishna Nagar (H Block)
        j62 = self.client.get(
            f"/api/suggest?from={stops['Mysuru City Bus Stand (CBS)']['id']}&to={stops['Ramakrishna Nagar (H Block)']['id']}"
        ).get_json()
        self.assertTrue(j62["found"])
        self.assertEqual(j62["route"]["route_number"], "62")
        self.assertAlmostEqual(j62["distance_km"], 11.09, places=1)

        # Routes 201 (Chamundi Betta) and 303 preserved
        self.assertIn("Chamundi Betta", by_key[("201", "Outbound")]["destination"])
        self.assertIn("KRS Dam", by_key[("303", "Outbound")]["destination"])

    def test_14_assistant_tracking_cards_all_five_routes(self):
        # 1. All 5 required questions return structured tracking_card + verified map_stops
        cases = [
            ("Where is bus 201 now?", "201"),
            ("Where is bus 116 now?", "116"),
            ("Track bus 119.", "119"),
            ("Is bus 62 currently live?", "62"),
            ("Show me the Chamundi Betta bus location.", "201"),
            ("Show me the current location of bus 303.", "303"),
            ("ಚಾಮುಂಡಿ ಬೆಟ್ಟದ ಬಸ್ ಎಲ್ಲಿದೆ?", "201"),
        ]
        for query, expected_rn in cases:
            res = self.client.post("/api/assistant/query", json={"message": query}).get_json()
            self.assertEqual(res["intent"], "tracking", f"Failed intent for: {query}")
            card = res.get("tracking_card")
            self.assertIsNotNone(card, f"Missing tracking_card for: {query}")
            self.assertEqual(card["route_number"], expected_rn)
            self.assertGreater(len(res["map_stops"]), 0)

        # 2. Route 201 card shows provisional Platform 23 & V-201L distinction
        r201 = self.client.post("/api/assistant/query", json={"message": "Where is bus 201 now?"}).get_json()
        c201 = r201["tracking_card"]
        self.assertTrue(c201["platform_provisional"])
        self.assertIn("23", c201["platform_info"])
        self.assertIn("V-201L", c201["distinction_note"])
        self.assertEqual(c201["overall_status"], "LIVE")  # test_11 pushed live fix on KA-09-UNIT-201
        self.assertIsNotNone(c201["map_url"])
        self.assertIn("google.com/maps", c201["map_url"])
        self.assertIsNotNone(r201["live_bus_point"])

    def test_15_dual_mode_accuracy_and_simulation_isolation(self):
        # 1. Real GPS update stores accuracy_m and tracking_mode='REAL'
        now_iso = datetime.now(timezone.utc).isoformat()
        res_real = self.client.post(
            "/api/gps/update",
            headers={"X-GPS-API-Key": "test-gps-secret-key"},
            json={
                "bus_number": "KA-09-UNIT-201",
                "latitude": 12.2950,
                "longitude": 76.6680,
                "speed_kmh": 28.5,
                "accuracy_m": 12.4,
                "tracking_mode": "REAL",
                "timestamp": now_iso,
            },
        )
        self.assertEqual(res_real.status_code, 201)
        rec = res_real.get_json()["record"]
        self.assertAlmostEqual(rec["accuracy_m"], 12.4, places=1)
        self.assertEqual(rec["tracking_mode"], "REAL")

        live = self.client.get("/api/tracking/live?route_number=201").get_json()
        bus_row = live["buses"][0]
        self.assertEqual(bus_row["status_label"], "LIVE")
        self.assertEqual(bus_row["tracking_mode"], "REAL")
        self.assertAlmostEqual(bus_row["accuracy_m"], 12.4, places=1)

        # 2. Simulated GPS record persists separately in simulated_gps_locations
        from db import execute_write, query_one
        r62 = query_one("SELECT id FROM bus_routes WHERE route_number = '62' AND direction = 'Outbound'")
        sim_post = self.client.post(
            "/api/simulation/record",
            json={
                "route_id": r62["id"],
                "bus_label": "SIM-62",
                "latitude": 12.3012,
                "longitude": 76.6455,
                "speed_kmh": 22.0,
            },
        )
        self.assertEqual(sim_post.status_code, 201)
        sim_data = sim_post.get_json()["record"]
        self.assertEqual(sim_data["tracking_mode"], "SIMULATED")

        sim_latest = self.client.get(f"/api/simulation/latest?route_id={r62['id']}").get_json()
        self.assertTrue(sim_latest["active"])
        self.assertEqual(sim_latest["tracking_mode"], "SIMULATED")
        self.assertEqual(sim_latest["route_number"], "62")
        self.assertAlmostEqual(sim_latest["latitude"], 12.3012, places=4)

        # 3. Simulated record MUST NOT leak into /api/tracking/live or overwrite Route 201 REAL fix
        live_62 = self.client.get("/api/tracking/live?route_number=62").get_json()
        for b in live_62["buses"]:
            self.assertIsNone(b["latitude"])
            self.assertNotEqual(b["status_label"], "LIVE")
            self.assertEqual(b["tracking_mode"], "REAL")
        live_201_check = self.client.get("/api/tracking/live?route_number=201").get_json()
        self.assertEqual(live_201_check["buses"][0]["tracking_mode"], "REAL")
        self.assertAlmostEqual(live_201_check["buses"][0]["latitude"], 12.2950, places=4)

        # 4. Invalid simulation coordinates rejected
        bad_sim = self.client.post(
            "/api/simulation/record",
            json={"route_id": r62["id"], "latitude": 200.0, "longitude": 76.6},
        )
        self.assertEqual(bad_sim.status_code, 400)

        # 5. Clear simulation removes simulated record cleanly
        clr = self.client.post("/api/simulation/clear", json={"route_id": r62["id"]})
        self.assertEqual(clr.status_code, 200)
        sim_after = self.client.get(f"/api/simulation/latest?route_id={r62['id']}").get_json()
        self.assertFalse(sim_after["active"])

        # 6. route_coordinates table exists and serves /api/routes/<id>/geometry when populated
        r201 = query_one("SELECT id FROM bus_routes WHERE route_number = '201' AND direction = 'Outbound'")
        execute_write(
            "INSERT INTO route_coordinates (route_id, point_seq, latitude, longitude) VALUES (%s, 0, %s, %s)",
            (r201["id"], 12.3095, 76.6524),
        )
        execute_write(
            "INSERT INTO route_coordinates (route_id, point_seq, latitude, longitude) VALUES (%s, 1, %s, %s)",
            (r201["id"], 12.2749, 76.6711),
        )
        geo = self.client.get(f"/api/routes/{r201['id']}/geometry").get_json()
        self.assertEqual(geo["source"], "db_route_coordinates")
        self.assertEqual(len(geo["coordinates"]), 2)
        execute_write("DELETE FROM route_coordinates WHERE route_id = %s", (r201["id"],))

    def test_16_driver_resilience_and_mysql8_sql_scripts(self):
        # 1. Driver GPS page includes Wake Lock, offline queue, and HTTPS warning
        html = self.client.get("/driver-gps").get_data(as_text=True)
        self.assertIn("navigator.wakeLock", html)
        self.assertIn("OFFLINE_QUEUE_KEY", html)
        self.assertIn("https-warning", html)

        # 2. All .sql files must be strictly MySQL 8.0 compatible (no MariaDB IF NOT EXISTS on ALTER/INDEX)
        import glob
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for path in glob.glob(os.path.join(root, "*.sql")):
            with open(path, "r", encoding="utf-8") as fh:
                for idx, line in enumerate(fh, start=1):
                    if line.strip().startswith("--"):
                        continue
                    self.assertIsNone(
                        re.search(r"\bADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\b", line, re.IGNORECASE),
                        f"MariaDB-only ADD COLUMN IF NOT EXISTS in {os.path.basename(path)}:{idx}",
                    )
                    self.assertIsNone(
                        re.search(r"\bCREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\b", line, re.IGNORECASE),
                        f"MariaDB-only CREATE INDEX IF NOT EXISTS in {os.path.basename(path)}:{idx}",
                    )

        # 3. pythonanywhere_setup.sql drops every table it creates
        with open(os.path.join(root, "pythonanywhere_setup.sql"), "r", encoding="utf-8") as fh:
            setup_sql = fh.read()
        created = set(re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", setup_sql, re.IGNORECASE))
        dropped = set(re.findall(r"DROP\s+TABLE\s+IF\s+EXISTS\s+(\w+)", setup_sql, re.IGNORECASE))
        self.assertEqual(created - dropped, set())

    def test_17_bus_admin_overview_redirect_and_submissions(self):
        # 1. Confirm ZERO Theatre Admin references on / or /admin,
        #    and Admin Login is completely hidden from public passenger pages (/, /login)
        for path in ("/", "/admin"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200)
            body = resp.get_data(as_text=True).lower()
            self.assertNotIn("theatre", body)
            self.assertNotIn("theater", body)
        for pub_path in ("/", "/login", "/register"):
            pub_html = self.client.get(pub_path).get_data(as_text=True)
            self.assertNotIn("Admin Login", pub_html)
            self.assertNotIn("admin-login-form", pub_html)
            self.assertNotIn("static/js/admin.js", pub_html)

        # 2. Unauthenticated user cannot access /admin/dashboard or /api/admin/overview
        unauth_dash = self.client.get("/admin/dashboard", follow_redirects=False)
        self.assertEqual(unauth_dash.status_code, 302)
        self.assertIn("/admin", unauth_dash.headers["Location"])
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/submissions").status_code, 401)

        # 3. /bus-admin redirects cleanly to /admin when logged out
        ba = self.client.get("/bus-admin", follow_redirects=False)
        self.assertEqual(ba.status_code, 302)
        self.assertIn("/admin", ba.headers["Location"])

        # 4. Passenger submits route update (public POST, always stored as 'pending')
        sub_bad = self.client.post("/api/route-submissions", json={"route_number": "201", "details": "hi"})
        self.assertEqual(sub_bad.status_code, 400)
        sub_ok = self.client.post("/api/route-submissions", json={
            "route_number": "201",
            "submission_type": "new_stop",
            "submitter_name": "Test Commuter",
            "stop_name": "Tavare Katte",
            "details": "Bus 201 regularly stops at Tavare Katte junction.",
        })
        self.assertEqual(sub_ok.status_code, 201)
        sub_id = sub_ok.get_json()["submission_id"]
        self.assertEqual(sub_ok.get_json()["status"], "pending")

        # 5. Admin login returns redirect_url -> /admin/dashboard and unlocks overview + submissions
        login = self.client.post("/api/admin/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["redirect_url"], "/admin/dashboard")

        dash_ok = self.client.get("/admin/dashboard")
        self.assertEqual(dash_ok.status_code, 200)
        self.assertIn("Bus Admin Dashboard", dash_ok.get_data(as_text=True))

        ov = self.client.get("/api/admin/overview").get_json()
        self.assertEqual(ov["routes_total"], 10)
        self.assertEqual(ov["stops_total"], 44)
        self.assertEqual(ov["buses_total"], 5)
        self.assertEqual(ov["submissions_pending"], 1)
        self.assertEqual(len(ov["route_breakdown"]), 10)

        # 6. Admin reviews (approves) and deletes submission cleanly
        subs = self.client.get("/api/admin/submissions?status=pending").get_json()["submissions"]
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0]["id"], sub_id)

        rev = self.client.put(f"/api/admin/submissions/{sub_id}", json={
            "status": "approved", "admin_note": "Confirmed for field survey."
        })
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(rev.get_json()["submission"]["status"], "approved")

        self.assertEqual(self.client.delete(f"/api/admin/submissions/{sub_id}").status_code, 200)
        self.client.post("/api/admin/logout")
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 401)

    def test_18_passenger_register_login_and_rbac_isolation(self):
        # 1. /login and /register pages load cleanly
        for path in ("/login", "/register"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("user-login-form", resp.get_data(as_text=True))
            self.assertIn("user-register-form", resp.get_data(as_text=True))

        # 2. Reject invalid email & short password
        self.assertEqual(
            self.client.post("/api/auth/register", json={"name": "Asha", "email": "bad-email", "password": "secret"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/api/auth/register", json={"name": "Asha", "email": "asha@example.com", "password": "123"}).status_code,
            400,
        )

        # 3. Register valid passenger account
        reg = self.client.post(
            "/api/auth/register",
            json={
                "name": "Asha Mysuru",
                "email": "asha@example.com",
                "password": "mysuru-password",
                "preferred_language": "en",
            },
        )
        self.assertEqual(reg.status_code, 201)
        self.assertEqual(reg.get_json()["role"], "passenger")
        self.assertEqual(reg.get_json()["redirect_url"], "/")

        # Duplicate email rejected (409)
        dup = self.client.post(
            "/api/auth/register",
            json={"name": "Asha 2", "email": "ASHA@example.com", "password": "mysuru-password"},
        )
        self.assertEqual(dup.status_code, 409)

        # 4. Passenger session CANNOT access Bus Admin Dashboard or admin APIs
        self.assertEqual(self.client.get("/admin/dashboard", follow_redirects=False).status_code, 302)
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/submissions").status_code, 401)

        # 5. Passenger updates preferred language and submits route update with auto-filled user info
        pref = self.client.put("/api/auth/preferences", json={"preferred_language": "kn"})
        self.assertEqual(pref.status_code, 200)
        self.assertEqual(pref.get_json()["preferred_language"], "kn")

        me = self.client.get("/api/auth/me").get_json()
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["user"]["preferred_language"], "kn")

        # 6. Logout & re-login (wrong password 401, right password 200)
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        self.assertFalse(self.client.get("/api/auth/me").get_json()["authenticated"])
        self.assertEqual(
            self.client.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong"}).status_code,
            401,
        )
        ok = self.client.post("/api/auth/login", json={"email": "asha@example.com", "password": "mysuru-password"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["role"], "passenger")
        self.client.post("/api/auth/logout")


if __name__ == "__main__":
    unittest.main(verbosity=2)
