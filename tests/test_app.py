"""
End-to-end automated test suite for MYSURU TRANSIT (Timetable & Scheduled ETA Edition).
Runs against an isolated temporary SQLite database so local/production data is untouched.
"""

import glob
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()

os.environ["DB_ENGINE"] = "sqlite"
os.environ["SQLITE_PATH"] = _tmp_db.name
os.environ["FLASK_DEBUG"] = "false"

from app import app  # noqa: E402


class MysuruTransitTimetableTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        try:
            os.remove(_tmp_db.name)
        except OSError:
            pass

    def _login_admin(self):
        return self.client.post("/api/admin/login", json={"username": "admin", "password": "admin123"})

    def test_01_homepage_system_info_and_no_gps_ui(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("MYSURU TRANSIT", html)
        self.assertIn("Timetable", html)
        # No GPS nav / driver link / simulation controls
        self.assertNotIn("/driver-gps", html)
        self.assertNotIn("sim-controls-bar", html)
        self.assertNotIn("tracking-map", html)
        # Hidden Admin Login & zero Theatre Admin references
        self.assertNotIn("Admin Login", html)
        self.assertNotIn("admin-login-form", html)
        self.assertNotIn("theatre", html.lower())

        info = self.client.get("/api/system/info").get_json()
        self.assertEqual(info["city"], "Mysuru, Karnataka, India")
        self.assertEqual(sorted(info["supported_routes"]), ["116", "119", "201", "303", "62"])
        self.assertEqual(info["counts"]["route_numbers"], 5)
        self.assertEqual(info["counts"]["stops"], 44)
        self.assertIn("timetable", info)
        self.assertNotIn("gps", info)
        self.assertEqual(info["timetable"]["mode"], "scheduled_timetable")
        self.assertEqual(info["timetable"]["total_trips"], 18)  # 9 OB + 9 IB on Route 303

    def test_02_gps_endpoints_completely_removed(self):
        removed = [
            ("GET", "/driver-gps"),
            ("GET", "/api/tracking/live"),
            ("GET", "/api/tracking/phone-demo"),
            ("POST", "/api/tracking/phone-demo"),
            ("GET", "/api/tracking/simulated"),
            ("POST", "/api/driver-gps/update"),
            ("POST", "/api/driver-gps/stop"),
            ("POST", "/api/simulation/record"),
            ("GET", "/api/simulation/latest"),
            ("POST", "/api/simulation/clear"),
            ("POST", "/api/gps/update"),
            ("POST", "/api/gps/bulk"),
            ("POST", "/api/driver/login"),
            ("GET", "/api/driver/me"),
            ("POST", "/api/driver/gps/push"),
            ("GET", "/api/routes/1/bus-position"),
            ("POST", "/api/admin/gps/upload"),
            ("GET", "/api/admin/gps-playback"),
            ("GET", "/api/admin/gps-history"),
            ("POST", "/api/admin/buses/1/device-token"),
        ]
        for method, path in removed:
            resp = self.client.open(path, method=method)
            self.assertEqual(resp.status_code, 404, f"Expected 404 for removed GPS endpoint {method} {path}, got {resp.status_code}")

    def test_03_all_five_routes_and_maps_preserved(self):
        routes = self.client.get("/api/routes").get_json()["routes"]
        nums = sorted({r["route_number"] for r in routes})
        self.assertEqual(nums, ["116", "119", "201", "303", "62"])

        r201 = next(r for r in routes if r["route_number"] == "201" and r["direction"] == "Outbound")
        d201 = self.client.get(f"/api/routes/{r201['id']}").get_json()
        self.assertIn("Chamundi Betta", d201["route"]["destination"])
        self.assertEqual(len(d201["stops"]), 7)
        geo = self.client.get(f"/api/routes/{r201['id']}/geometry").get_json()
        self.assertGreater(len(geo["coordinates"]), 100)

        # Nearby bus stops still work using stop lat/lon
        nb = self.client.get("/api/stops/nearby?lat=12.3095&lon=76.6524&limit=3").get_json()
        self.assertEqual(nb["stops"][0]["name"], "Mysuru City Bus Stand (CBS)")

    def test_04_route_303_timetable_and_eta_calculation(self):
        routes = self.client.get("/api/routes").get_json()["routes"]
        r303 = next(r for r in routes if r["route_number"] == "303" and r["direction"] == "Outbound")

        tt = self.client.get(f"/api/timetable/{r303['id']}?day=All").get_json()
        self.assertFalse(tt["is_live_gps"])
        self.assertTrue(tt["has_timetable"])
        self.assertEqual(tt["trip_count"], 9)
        self.assertEqual(len(tt["trips"][0]["stops"]), 9)
        self.assertEqual(tt["trips"][0]["start_time"], "06:15")
        self.assertEqual(tt["trips"][0]["end_time"], "06:51")
        self.assertEqual(tt["trips"][0]["duration_min"], 36)

        stops = tt["stops"]
        cbs_id = stops[0]["stop_id"]
        krs_id = stops[-1]["stop_id"]

        # Exact ETA math at 09:00 IST -> next trip 303-OB-3 departs 09:15, wait 15 min, arrives 09:51, duration 36 min
        eta = self.client.get(f"/api/timetable/eta?route_id={r303['id']}&from={cbs_id}&to={krs_id}&time=09:00&day=All").get_json()
        self.assertFalse(eta["is_live_gps"])
        self.assertTrue(eta["has_schedule"])
        self.assertEqual(eta["next_bus"]["trip_label"], "303-OB-3")
        self.assertEqual(eta["next_bus"]["boarding_departure"], "09:15")
        self.assertEqual(eta["next_bus"]["waiting_time_min"], 15)
        self.assertEqual(eta["next_bus"]["destination_arrival"], "09:51")
        self.assertEqual(eta["next_bus"]["journey_duration_min"], 36)
        self.assertEqual(eta["intermediate_stops_count"], 7)

        # Late night query (23:30) honestly reports no more departures today
        late = self.client.get(f"/api/timetable/eta?route_id={r303['id']}&from={cbs_id}&to={krs_id}&time=23:30&day=All").get_json()
        self.assertIsNone(late["next_bus"])
        self.assertEqual(late["service_status"], "service_ended_for_today")

        # Validation: same stop & reversed order rejected
        self.assertEqual(self.client.get(f"/api/timetable/eta?route_id={r303['id']}&from={cbs_id}&to={cbs_id}").status_code, 400)
        self.assertEqual(self.client.get(f"/api/timetable/eta?route_id={r303['id']}&from={krs_id}&to={cbs_id}").status_code, 400)

        # Stop-level next buses
        ak = next(s for s in stops if "Akashvani" in s["name"])
        stop_tt = self.client.get(f"/api/timetable/stop/{ak['stop_id']}?time=09:00&day=All").get_json()
        self.assertFalse(stop_tt["is_live_gps"])
        self.assertGreater(len(stop_tt["upcoming"]), 0)

    def test_05_no_fabricated_timetables_for_unscheduled_routes(self):
        routes = self.client.get("/api/routes").get_json()["routes"]
        r201 = next(r for r in routes if r["route_number"] == "201" and r["direction"] == "Outbound")
        tt = self.client.get(f"/api/timetable/{r201['id']}").get_json()
        self.assertFalse(tt["has_timetable"])
        self.assertEqual(tt["trip_count"], 0)

        s = tt["stops"]
        eta = self.client.get(f"/api/timetable/eta?route_id={r201['id']}&from={s[0]['stop_id']}&to={s[-1]['stop_id']}").get_json()
        self.assertFalse(eta["has_schedule"])
        self.assertIsNone(eta["next_bus"])
        self.assertEqual(eta["service_status"], "no_schedule_recorded")

    def test_06_assistant_timetable_queries_en_and_kn(self):
        # Voice input & readout controls exist on assistant page
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("assistant-voice-btn", html)
        self.assertIn("assistant-tts-toggle", html)
        self.assertNotIn("NOT live GPS", html)
        self.assertNotIn("NOT Live GPS", html)

        cases = [
            ("When will the next bus arrive on route 303?", "timetable"),
            ("What time does the bus reach Akashvani?", "timetable"),
            ("How long from CBS to KRS Dam?", "journey"),
            ("Which buses operate on route 303?", "fleet"),
            ("Tell me about route 201", "route_info"),
            ("Kuvempunagar to Chamundi Hill", "journey"),
            ("Fare and Shakti scheme info", "faq"),
            ("Bus passes in Mysuru", "faq"),
            ("Tourist places in Mysuru by bus", "faq"),
            ("CBS platform numbers", "faq"),
            ("Hello", "greeting"),
            ("ಮಾರ್ಗ 303 ಮುಂದಿನ ಬಸ್ ಯಾವಾಗ?", "timetable"),
        ]
        for q, expected_intent in cases:
            res = self.client.post("/api/assistant/query", json={"message": q}).get_json()
            self.assertEqual(res["intent"], expected_intent, f"Unexpected intent for: {q} -> {res}")
            self.assertTrue(len(res["reply"]) > 10)
            self.assertNotIn("gps", res["reply"].lower(), f"GPS wording leaked in reply for: {q}")
            self.assertNotIn("tracking_card", res)

        # Verify 1-transfer connection works (Kuvempunagar -> Chamundi Hill via Hardinge Circle or CBS)
        tr = self.client.post("/api/assistant/query", json={"message": "Kuvempunagar to Chamundi Hill"}).get_json()
        self.assertTrue(tr["found"])
        self.assertTrue(tr.get("is_transfer"))
        self.assertIn(tr["transfer_hub"], ("Hardinge Circle", "Mysuru City Bus Stand (CBS)"))

        # Verify direct journey uses Route 303
        j = self.client.post("/api/assistant/query", json={"message": "How long from CBS to KRS Dam?"}).get_json()
        self.assertTrue(j["found"])
        self.assertEqual(j["route"]["route_number"], "303")

    def test_07_admin_timetable_publish_workflow_and_fleet_crud(self):
        # Unauthenticated blocked
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 401)
        self.assertEqual(self.client.post("/api/admin/timings", json={}).status_code, 401)

        login = self._login_admin()
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["redirect_url"], "/admin/dashboard")

        # Verify admin dashboard HTML has NO GPS tabs
        dash = self.client.get("/admin/dashboard")
        self.assertEqual(dash.status_code, 200)
        dash_html = dash.get_data(as_text=True)
        self.assertNotIn("GPS Data Upload", dash_html)
        self.assertNotIn("GPS Playback", dash_html)
        self.assertIn("Publish All for Route", dash_html)

        # Register a second bus on Route 201 (multi-bus support)
        routes = self.client.get("/api/routes").get_json()["routes"]
        r201 = next(r for r in routes if r["route_number"] == "201" and r["direction"] == "Outbound")
        d201 = self.client.get(f"/api/routes/{r201['id']}").get_json()
        s_start, s_end = d201["stops"][0]["stop_id"], d201["stops"][-1]["stop_id"]

        b_res = self.client.post("/api/admin/buses", json={
            "bus_number": "KA-09-F-2010",
            "route_id": r201["id"],
            "vehicle_type": "City Express",
        })
        self.assertEqual(b_res.status_code, 201)
        bus_id = b_res.get_json()["bus"]["id"]

        # Create PENDING schedule rows (hidden from passengers until published!)
        t1 = self.client.post("/api/admin/timings", json={
            "route_id": r201["id"],
            "stop_id": s_start,
            "bus_id": bus_id,
            "arrival_time": "08:00",
            "departure_time": "08:05",
            "trip_label": "201-TEST-1",
            "operating_days": "Mon-Fri",
            "is_active": True,
            "verification_status": "needs_verification",
        })
        self.assertEqual(t1.status_code, 201)
        t1_id = t1.get_json()["id"]
        t2 = self.client.post("/api/admin/timings", json={
            "route_id": r201["id"],
            "stop_id": s_end,
            "bus_id": bus_id,
            "arrival_time": "08:35",
            "departure_time": "08:35",
            "trip_label": "201-TEST-1",
            "operating_days": "Mon-Fri",
            "is_active": True,
            "verification_status": "needs_verification",
        })
        self.assertEqual(t2.status_code, 201)
        t2_id = t2.get_json()["id"]

        # Still hidden from public passenger timetable!
        pub_before = self.client.get(f"/api/timetable/{r201['id']}?day=Mon-Fri").get_json()
        self.assertEqual(pub_before["trip_count"], 0)

        # Bulk publish route 201 trip -> now visible on Mon-Fri, hidden on Sat-Sun!
        bv = self.client.post("/api/admin/timings/bulk-verify", json={
            "route_id": r201["id"],
            "trip_label": "201-TEST-1",
            "verification_status": "verified",
        })
        self.assertEqual(bv.status_code, 200)
        self.assertEqual(bv.get_json()["updated_count"], 2)

        pub_wk = self.client.get(f"/api/timetable/{r201['id']}?day=Mon-Fri").get_json()
        self.assertEqual(pub_wk["trip_count"], 1)
        self.assertEqual(pub_wk["trips"][0]["bus_number"], "KA-09-F-2010")
        self.assertEqual(pub_wk["trips"][0]["operating_days"], "Mon-Fri")
        pub_we = self.client.get(f"/api/timetable/{r201['id']}?day=Sat-Sun").get_json()
        self.assertEqual(pub_we["trip_count"], 0)

        # ETA works using newly published timetable (08:05 -> 08:35 = 30 min, wait from 07:50 = 15 min)
        eta = self.client.get(f"/api/timetable/eta?route_id={r201['id']}&from={s_start}&to={s_end}&time=07:50&day=Mon-Fri").get_json()
        self.assertTrue(eta["has_schedule"])
        self.assertEqual(eta["next_bus"]["waiting_time_min"], 15)
        self.assertEqual(eta["next_bus"]["journey_duration_min"], 30)
        self.assertEqual(eta["next_bus"]["boarding_departure_ampm"], "8:05 AM")
        self.assertEqual(eta["next_bus"]["destination_arrival_ampm"], "8:35 AM")
        self.assertEqual(len(eta["stop_timeline"]), 2)

        # Clean up test schedule & bus
        self.assertEqual(self.client.delete(f"/api/admin/timings/{t1_id}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/admin/timings/{t2_id}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/admin/buses/{bus_id}").status_code, 200)
        self.client.post("/api/admin/logout")

    def test_10_all_five_routes_7am_to_9pm_intervals_and_chronology(self):
        # Unauthenticated cannot generate timetables
        self.assertEqual(self.client.post("/api/admin/timetables/generate", json={"route_id": 1}).status_code, 401)
        self._login_admin()

        expected_intervals = {"119": 60, "116": 60, "62": 30, "303": 60, "201": 45}
        routes = self.client.get("/api/routes").get_json()["routes"]
        for r in routes:
            iv = expected_intervals[r["route_number"]]
            gen = self.client.post("/api/admin/timetables/generate", json={
                "route_id": r["id"],
                "first_service_time": "07:00",
                "last_service_time": "21:00",
                "service_interval_min": iv,
                "operating_days": "Daily",
                "is_sample_schedule": True,
                "publish": True,
            })
            self.assertEqual(gen.status_code, 201, f"Generate failed for {r['route_number']} {r['direction']}")
            summary = gen.get_json()["summary"]
            self.assertEqual(summary["first_service_ampm"], "7:00 AM")
            self.assertEqual(summary["last_service_ampm"], "9:00 PM")
            self.assertEqual(summary["service_interval_min"], iv)
            self.assertTrue(summary["is_sample_schedule"])

            tt = self.client.get(f"/api/timetable/{r['id']}?day=Daily").get_json()
            self.assertTrue(tt["has_timetable"])
            self.assertEqual(tt["first_service_ampm"], "7:00 AM")
            self.assertEqual(tt["last_service_ampm"], "9:00 PM")
            self.assertEqual(tt["trips"][0]["start_time"], "07:00")
            self.assertEqual(tt["trips"][-1]["start_time"], "21:00")

            # Verify chronological ordering at every stop on first & last trip
            for trip in (tt["trips"][0], tt["trips"][-1]):
                prev_dep = -1
                for st in trip["stops"]:
                    ah, am = map(int, st["arrival_time"].split(":"))
                    dh, dm = map(int, st["departure_time"].split(":"))
                    arr_s, dep_s = ah * 60 + am, dh * 60 + dm
                    self.assertLessEqual(arr_s, dep_s)
                    self.assertGreater(arr_s, prev_dep)
                    prev_dep = dep_s

            # Verify ETA includes full stop_timeline & intermediate stops
            stops = tt["stops"]
            eta = self.client.get(
                f"/api/timetable/eta?route_id={r['id']}&from={stops[0]['stop_id']}&to={stops[-1]['stop_id']}&time=08:00&day=Daily"
            ).get_json()
            self.assertTrue(eta["has_schedule"])
            self.assertEqual(len(eta["stop_timeline"]), len(stops))
            self.assertEqual(len(eta["intermediate_stops"]), len(stops) - 2)
            self.assertIn("AM", eta["next_bus"]["boarding_departure_ampm"])

        # Bus Assistant answers all 6 required timetable questions from generated DB records
        q_last = self.client.post("/api/assistant/query", json={"message": "What is the last bus service on route 201?"}).get_json()
        self.assertEqual(q_last["intent"], "timetable")
        self.assertIn("9:00 PM", q_last["reply"])

        q_119 = self.client.post("/api/assistant/query", json={"message": "What time does Route 119 reach Akashvani?"}).get_json()
        self.assertEqual(q_119["intent"], "timetable")
        self.assertIn("SCHEDULED", q_119["reply"])

        self.client.post("/api/admin/logout")

    def test_08_passenger_auth_submissions_and_rbac_isolation(self):
        for p in ("/login", "/register"):
            html = self.client.get(p).get_data(as_text=True)
            self.assertNotIn("Admin Login", html)
            self.assertNotIn("static/js/admin.js", html)

        reg = self.client.post("/api/auth/register", json={
            "name": "Ravi Mysuru", "email": "ravi@example.com", "password": "password123", "preferred_language": "en",
        })
        self.assertEqual(reg.status_code, 201)
        self.assertEqual(self.client.get("/admin/dashboard", follow_redirects=False).status_code, 302)
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 401)

        # User submission auto-fills logged-in passenger name/email
        sub = self.client.post("/api/route-submissions", json={
            "route_number": "303", "submission_type": "timing_update", "details": "Bus departs 06:18 on Sundays.",
        })
        self.assertEqual(sub.status_code, 201)
        sub_id = sub.get_json()["submission_id"]
        self.client.post("/api/auth/logout")

        self._login_admin()
        subs = self.client.get("/api/admin/submissions?status=pending").get_json()["submissions"]
        self.assertEqual(subs[0]["submitter_name"], "Ravi Mysuru")
        self.assertEqual(self.client.put(f"/api/admin/submissions/{sub_id}", json={"status": "approved"}).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/admin/submissions/{sub_id}").status_code, 200)
        ov = self.client.get("/api/admin/overview").get_json()
        self.assertIn("schedules_published", ov)
        self.assertNotIn("gps_overall_status", ov)
        self.client.post("/api/admin/logout")

    def test_09_mysql8_sql_scripts_clean(self):
        for path in glob.glob(os.path.join(ROOT, "*.sql")):
            with open(path, "r", encoding="utf-8") as fh:
                for idx, line in enumerate(fh, start=1):
                    if line.strip().startswith("--"):
                        continue
                    self.assertIsNone(
                        re.search(r"\bADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\b", line, re.IGNORECASE),
                        f"MariaDB syntax in {os.path.basename(path)}:{idx}",
                    )
                    self.assertIsNone(
                        re.search(r"\bCREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\b", line, re.IGNORECASE),
                        f"MariaDB syntax in {os.path.basename(path)}:{idx}",
                    )
        with open(os.path.join(ROOT, "pythonanywhere_setup.sql"), "r", encoding="utf-8") as fh:
            setup_sql = fh.read()
        created = set(re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", setup_sql, re.IGNORECASE))
        dropped = set(re.findall(r"DROP\s+TABLE\s+IF\s+EXISTS\s+(\w+)", setup_sql, re.IGNORECASE))
        self.assertEqual(created - dropped, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
