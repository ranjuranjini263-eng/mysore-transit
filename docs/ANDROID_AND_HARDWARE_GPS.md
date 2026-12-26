# Dedicated Background GPS Tracking & Production Deployment Guide

Mobile browsers (`templates/driver_gps.html`) now use the **Screen Wake Lock API** and an **offline retry queue** (up to 50 fixes in `localStorage`). However, Android and iOS can still suspend JavaScript `watchPosition()` if a driver manually locks the screen or switches apps.

For reliable **24×7 background tracking** on Mysuru city buses, connect either an **Android Foreground Service** or a **dedicated hardware GPS tracker** directly to `POST /api/gps/update`.

---

## 1. Backend Endpoint Contract (Already Implemented)

- **URL:** `POST https://<your-domain>/api/gps/update`
- **Authentication** (either header works — never hardcode secrets in public repos or frontend JS):
  - **Per-bus tracker (recommended for drivers/hardware):** `X-Device-Token: <token from Admin → Fleet & Buses>`
  - **Fleet gateway / server-to-server:** `X-GPS-API-Key: <GPS_INGEST_API_KEY>`
- **JSON Payload:**
  ```json
  {
    "bus_number": "KA-09-UNIT-201",
    "latitude": 12.300812,
    "longitude": 76.667704,
    "speed_kmh": 24.5,
    "heading_deg": 182.0,
    "accuracy_m": 6.4,
    "tracking_mode": "REAL",
    "provider_name": "Android Foreground Service",
    "timestamp": "2026-12-26T05:00:00Z"
  }
  ```
- **Validation rules enforced by Flask (`services/tracking.py`):**
  - Rejects `(0, 0)`, out-of-range lat/lng, invalid `bus_id`, future skew `> 120s`, and unauthenticated calls (`401`).
  - Archives older out-of-order fixes in `gps_locations` without overwriting a newer `LIVE` position in `tracking_status`.
  - Marks bus `LIVE` (`<= 120s`), `STALE` (`121–600s`), or `OFFLINE` (`> 600s`).

Test this contract anytime with [`scripts/test_gps_device.py`](../scripts/test_gps_device.py):
```powershell
py -3 scripts/test_gps_device.py --url http://127.0.0.1:5000 `
  --bus-number KA-09-UNIT-201 --device-token <TOKEN> --lat 12.3008 --lon 76.6677
```

---

## 2. Option A — Android Foreground Service (Kotlin Blueprint)

A minimal Android app keeps GPS alive even when the screen is off or Google Maps is in the foreground.

### `AndroidManifest.xml` permissions (Android 14+ compatible)
```xml
<uses-permission android:name="android.permission.INTERNET" />
<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
<uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE_LOCATION" />
<uses-permission android:name="android.permission.POST_NOTIFICATIONS" />

<service
    android:name=".BusGpsForegroundService"
    android:exported="false"
    android:foregroundServiceType="location" />
```

### `BusGpsForegroundService.kt` (core location loop)
```kotlin
class BusGpsForegroundService : Service() {
    private lateinit var fusedClient: FusedLocationProviderClient
    private val httpClient = OkHttpClient()

    private val locationCallback = object : LocationCallback() {
        override fun onLocationResult(result: LocationResult) {
            val loc = result.lastLocation ?: return
            val json = JSONObject().apply {
                put("bus_number", prefs.getString("bus_number", ""))
                put("latitude", loc.latitude)
                put("longitude", loc.longitude)
                put("accuracy_m", loc.accuracy.toDouble())
                if (loc.hasSpeed()) put("speed_kmh", (loc.speed * 3.6).coerceIn(0.0, 140.0))
                if (loc.hasBearing()) put("heading_deg", loc.bearing.toDouble())
                put("tracking_mode", "REAL")
                put("provider_name", "Android Foreground Service")
                put("timestamp", Instant.ofEpochMilli(loc.time).toString())
            }
            val req = Request.Builder()
                .url("${prefs.getString("server_url", "")}/api/gps/update")
                .header("X-Device-Token", prefs.getString("device_token", "") ?: "")
                .post(json.toString().toRequestBody("application/json".toMediaType()))
                .build()
            httpClient.newCall(req).enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) { /* buffer in Room DB for retry */ }
                override fun onResponse(call: Call, response: Response) { response.close() }
            })
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(101, buildPersistentNotification("Mysuru Transit GPS active"))
        val request = LocationRequest.Builder(Priority.PRIORITY_HIGH_ACCURACY, 5_000L)
            .setMinUpdateIntervalMillis(3_000L)
            .build()
        fusedClient = LocationServices.getFusedLocationProviderClient(this)
        fusedClient.requestLocationUpdates(request, locationCallback, Looper.getMainLooper())
        return START_STICKY
    }

    override fun onDestroy() {
        fusedClient.removeLocationUpdates(locationCallback)
        super.onDestroy()
    }

    override fun onBind(intent: Intent?) = null
}
```
> Store `device_token` using `EncryptedSharedPreferences` and disable battery optimization for the app on the bus phone.

---

## 3. Option B — Dedicated Hardware GPS Tracker (Traccar / Teltonika / ESP32)

| Hardware Setup | How to Connect |
|---|---|
| **Commercial AVL / Teltonika / Concox** via Traccar | Point Traccar's Event/Position forwarding webhook to a tiny adapter that transforms `{lat, lon, speed, course, fixTime}` → `POST /api/gps/update` with `X-GPS-API-Key`. |
| **ESP32 + NEO-6M GPS + SIM800L / SIM7600 LTE** | Send HTTPS POST every `5–10 s` with `X-Device-Token` and the JSON payload above. |
| **Multiple buses via KSRTC / GTFS-RT feed** | Subclass `GPSProviderAdapter` in `services/tracking.py` and set `GPS_PROVIDER_ENABLED=true`. |

---

## 4. PythonAnywhere MySQL 8, HTTPS & Google Maps Go-Live Checklist

1. **Back up your existing PythonAnywhere MySQL 8 database** before running migrations:
   ```bash
   mysqldump -u <username> -h <username>.mysql.pythonanywhere-services.com -p '<username>$mysuru_transit' > backup.sql
   ```
2. **Apply database schema (choose ONE):**
   - *Fresh DB:* import `pythonanywhere_setup.sql`.
   - *Existing v1/v2 DB:* run in order:
     1. `migrate_gps_system_mysql.sql`
     2. `migrate_verification_mysql.sql`
     3. `migrate_simulation_and_accuracy_mysql.sql`
     *(All scripts are now idempotent and strictly MySQL 8.0 compatible.)*
3. **Configure environment variables** (copy `.env.example` → `.env` or set in PythonAnywhere WSGI file):
   - `DB_ENGINE=mysql`, `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`
   - `SECRET_KEY` (strong random hex)
   - `SESSION_COOKIE_SECURE=true`
   - `GPS_PROVIDER_ENABLED=true`, `GPS_INGEST_API_KEY=<strong secret>`
   - `GOOGLE_MAPS_BROWSER_KEY` (HTTP referrer restricted to `https://<your-domain>/*`; enable **Maps JavaScript API** + **Places API**)
   - `GOOGLE_MAPS_SERVER_KEY` (IP restricted; enable **Routes API**)
4. **Verify deployment before going live:**
   ```bash
   python3 scripts/verify_deployment.py --probe-google
   ```
5. **Force HTTPS** in PythonAnywhere **Web → Force HTTPS**.
6. **Register real buses & generate Device Tokens** in **Admin Dashboard → Fleet & Buses**.
7. **Live smartphone check:** Open `https://<your-domain>/driver-gps` on a phone, authenticate, tap **Start Tracking**, and confirm the marker updates on **Live Bus Tracking → A. REAL GPS TRACKING**.
