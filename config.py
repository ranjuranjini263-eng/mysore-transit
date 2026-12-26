"""
Central configuration for MYSURU TRANSIT — Smart Local Bus Assistant & Information System.
Update credentials via environment variables (recommended) or defaults below.
"""

import os


def _load_dotenv_file():
    """Lightweight stdlib .env loader (does not overwrite existing OS env vars)."""
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                    val = val[1:-1]
                if key and key not in os.environ:
                    os.environ[key] = val
    except OSError:
        pass


_load_dotenv_file()


class Config:
    # Flask session secret key (set SECRET_KEY env var in production)
    SECRET_KEY = os.environ.get("SECRET_KEY", "mysuru-transit-dev-secret-key-2026")

    # Database engine: "mysql" for MySQL 8, "sqlite" for local/cloud fallback
    DB_ENGINE = os.environ.get("DB_ENGINE", "sqlite").lower()
    SQLITE_PATH = os.environ.get(
        "SQLITE_PATH",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "mysuru_transit.db"),
    )

    # MySQL 8 database credentials
    DB_CONFIG = {
        "host": os.environ.get("DB_HOST", "localhost"),
        "port": int(os.environ.get("DB_PORT", "3306")),
        "user": os.environ.get("DB_USER", "root"),
        "password": os.environ.get("DB_PASSWORD", ""),
        "database": os.environ.get("DB_NAME", "mysuru_transit"),
    }

    # Strict city scope: only these 5 Mysuru bus routes are supported initially
    SUPPORTED_ROUTE_NUMBERS = ("119", "116", "62", "303", "201")

    # Travel time estimation fallback constants (only used when schedule durations are missing)
    AVG_BUS_SPEED_KMH = float(os.environ.get("AVG_BUS_SPEED_KMH", "18.0"))
    HALT_TIME_MIN = float(os.environ.get("HALT_TIME_MIN", "1.0"))

    # Real GPS Tracking configuration
    # Set GPS_PROVIDER_ENABLED=true and GPS_INGEST_API_KEY=<secret> when connecting
    # authorised GPS hardware or a KSRTC/telematics feed.
    GPS_PROVIDER_ENABLED = os.environ.get("GPS_PROVIDER_ENABLED", "false").lower() == "true"
    GPS_PROVIDER_NAME = os.environ.get("GPS_PROVIDER_NAME", "No authorised GPS feed connected")
    GPS_PROVIDER_ENDPOINT = os.environ.get("GPS_PROVIDER_ENDPOINT", "")
    GPS_INGEST_API_KEY = os.environ.get("GPS_INGEST_API_KEY", "")

    # Signal freshness thresholds (seconds)
    GPS_ACTIVE_THRESHOLD_SEC = int(os.environ.get("GPS_ACTIVE_THRESHOLD_SEC", "120"))   # <= 2 min: active (LIVE)
    GPS_STALE_THRESHOLD_SEC = int(os.environ.get("GPS_STALE_THRESHOLD_SEC", "600"))     # <= 10 min: stale; > 10 min: offline

    # GPS upload & ingestion limits
    MAX_UPLOAD_SIZE_BYTES = int(os.environ.get("MAX_UPLOAD_SIZE_BYTES", str(5 * 1024 * 1024)))  # 5 MB
    GPS_MAX_FUTURE_SKEW_SEC = int(os.environ.get("GPS_MAX_FUTURE_SKEW_SEC", "120"))             # Reject fixes > 2 min in future
    ALLOWED_UPLOAD_EXTENSIONS = ("csv", "json", "gpx")
    UPLOAD_FOLDER = os.environ.get(
        "UPLOAD_FOLDER",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads"),
    )

    # Optional HTTPS cookie hardening (set SESSION_COOKIE_SECURE=true in production HTTPS)
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    CORS_ALLOWED_ORIGINS = [
        o.strip() for o in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()
    ]

    # Google Maps Platform credentials (keep separate browser vs server keys!)
    # GOOGLE_MAPS_BROWSER_KEY: restricted by HTTP referrer (Maps JavaScript API, Places JS)
    # GOOGLE_MAPS_SERVER_KEY : restricted by server IP (Routes API, Geocoding) — NEVER sent to browser!
    GOOGLE_MAPS_BROWSER_KEY = os.environ.get("GOOGLE_MAPS_BROWSER_KEY", "").strip()
    GOOGLE_MAPS_SERVER_KEY = os.environ.get("GOOGLE_MAPS_SERVER_KEY", "").strip()
    GOOGLE_MAPS_MAP_ID = os.environ.get("GOOGLE_MAPS_MAP_ID", "").strip()

    # Optional future AI assistant integration (rule-based NLP is default)
    AI_ASSISTANT_ENABLED = os.environ.get("AI_ASSISTANT_ENABLED", "false").lower() == "true"
    AI_ASSISTANT_PROVIDER = os.environ.get("AI_ASSISTANT_PROVIDER", "rule_based")

    # Flask server settings
    DEBUG = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    HOST = os.environ.get("FLASK_HOST", "127.0.0.1")
    PORT = int(os.environ.get("FLASK_PORT", "5000"))
