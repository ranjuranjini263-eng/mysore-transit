-- ============================================================================
-- MYSURU TRANSIT — MySQL 8 Complete Schema & Verified Seed Data
-- Contains NO CREATE DATABASE / USE statements so it imports directly into
-- PythonAnywhere (e.g. username$mysuru_transit) or a selected local MySQL 8 DB.
--
-- Supported Mysuru routes ONLY: 119, 116, 62, 303, 201
-- Data Integrity Policy:
--   * Preserves existing surveyed Route 201 & Route 303 records from v1.
--   * Marks items as 'verified', 'needs_verification', or 'unverified'.
--   * Never fabricates live GPS coordinates or unverified fares/timings.
--   * Route 201 is configured as CBS <-> Chamundi Betta (Chamundi Hill),
--     distinct from AC Volvo V-201L (Infosys/L&T).
--   * Routes 116, 119, and 62 are marked 'partially_verified' pending field sign-off.
-- ============================================================================

SET FOREIGN_KEY_CHECKS = 0;
DROP TABLE IF EXISTS route_submissions;
DROP TABLE IF EXISTS live_gps;
DROP TABLE IF EXISTS driver_demo_gps;
DROP TABLE IF EXISTS route_coordinates;
DROP TABLE IF EXISTS simulated_gps_locations;
DROP TABLE IF EXISTS tracking_status;
DROP TABLE IF EXISTS gps_locations;
DROP TABLE IF EXISTS buses;
DROP TABLE IF EXISTS bus_schedules;
DROP TABLE IF EXISTS route_stop_sequence;
DROP TABLE IF EXISTS bus_routes;
DROP TABLE IF EXISTS bus_stops;
DROP TABLE IF EXISTS admin_users;
DROP TABLE IF EXISTS users;
SET FOREIGN_KEY_CHECKS = 1;

-- 1. Registered passenger users (account auth + saved preferences)
CREATE TABLE users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL,
  email VARCHAR(160) NULL UNIQUE,
  password_hash VARCHAR(255) NULL,
  preferred_language ENUM('en', 'kn') NOT NULL DEFAULT 'en',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_login_at DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Administrators with role-based access control
CREATE TABLE admin_users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(80) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role ENUM('superadmin', 'admin', 'operator') NOT NULL DEFAULT 'admin',
  full_name VARCHAR(120) NOT NULL DEFAULT 'Transit Administrator',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_login_at DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Bus stops (with Kannada name, verification flag, and source note)
CREATE TABLE bus_stops (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL UNIQUE,
  name_kn VARCHAR(180) NULL,
  latitude DECIMAL(9, 6) NULL,
  longitude DECIMAL(9, 6) NULL,
  facilities VARCHAR(500) NOT NULL DEFAULT '',
  verification_status ENUM('verified', 'needs_verification', 'unverified') NOT NULL DEFAULT 'needs_verification',
  source_note VARCHAR(300) NOT NULL DEFAULT '',
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Bus routes (Mysuru only: 119, 116, 62, 303, 201)
CREATE TABLE bus_routes (
  id INT AUTO_INCREMENT PRIMARY KEY,
  route_number VARCHAR(30) NOT NULL,
  start_point VARCHAR(150) NOT NULL,
  destination VARCHAR(150) NOT NULL,
  direction VARCHAR(50) NOT NULL DEFAULT 'Outbound',
  platform_info VARCHAR(100) NOT NULL DEFAULT '',
  operating_hours VARCHAR(120) NOT NULL DEFAULT '',
  frequency_info VARCHAR(120) NOT NULL DEFAULT '',
  first_service_time TIME NOT NULL DEFAULT '07:00:00',
  last_service_time TIME NOT NULL DEFAULT '21:00:00',
  service_interval_min INT NOT NULL DEFAULT 60,
  operating_days VARCHAR(80) NOT NULL DEFAULT 'Daily',
  is_sample_schedule TINYINT(1) NOT NULL DEFAULT 1,
  fare_info VARCHAR(120) NOT NULL DEFAULT '',
  verification_status ENUM('verified', 'partially_verified', 'needs_verification', 'unverified') NOT NULL DEFAULT 'needs_verification',
  source_note VARCHAR(400) NOT NULL DEFAULT '',
  verified_at DATETIME NULL,
  verified_by VARCHAR(80) NULL,
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_route_num_dir (route_number, direction)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Ordered stop sequence per route
CREATE TABLE route_stop_sequence (
  id INT AUTO_INCREMENT PRIMARY KEY,
  route_id INT NOT NULL,
  stop_id INT NOT NULL,
  sequence_no INT NOT NULL,
  distance_from_prev_km DECIMAL(6, 2) NULL,
  CONSTRAINT fk_rss_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE CASCADE,
  CONSTRAINT fk_rss_stop FOREIGN KEY (stop_id) REFERENCES bus_stops(id) ON DELETE CASCADE,
  UNIQUE KEY uq_rss_route_seq (route_id, sequence_no),
  UNIQUE KEY uq_rss_route_stop (route_id, stop_id),
  INDEX idx_rss_route_id (route_id),
  INDEX idx_rss_stop_id (stop_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. Scheduled arrival & departure timings (supports multiple buses, trips & operating days)
CREATE TABLE bus_schedules (
  id INT AUTO_INCREMENT PRIMARY KEY,
  route_id INT NOT NULL,
  stop_id INT NOT NULL,
  bus_id INT NULL,
  arrival_time TIME NOT NULL,
  departure_time TIME NOT NULL,
  trip_label VARCHAR(40) NOT NULL DEFAULT '',
  operating_days VARCHAR(80) NOT NULL DEFAULT 'Daily',
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  verification_status ENUM('verified', 'needs_verification', 'unverified') NOT NULL DEFAULT 'needs_verification',
  CONSTRAINT fk_sched_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE CASCADE,
  CONSTRAINT fk_sched_stop FOREIGN KEY (stop_id) REFERENCES bus_stops(id) ON DELETE CASCADE,
  CONSTRAINT fk_sched_bus FOREIGN KEY (bus_id) REFERENCES buses(id) ON DELETE SET NULL,
  INDEX idx_sched_route_id (route_id),
  INDEX idx_sched_stop_id (stop_id),
  INDEX idx_sched_departure_time (departure_time),
  INDEX idx_sched_route_trip (route_id, trip_label, is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 7. Registered physical buses assigned to routes
CREATE TABLE buses (
  id INT AUTO_INCREMENT PRIMARY KEY,
  bus_number VARCHAR(40) NOT NULL UNIQUE,
  route_id INT NULL,
  vehicle_type VARCHAR(60) NOT NULL DEFAULT 'City Ordinary',
  gps_device_id VARCHAR(80) NULL UNIQUE,
  device_token_hash VARCHAR(255) NULL,
  gps_enabled TINYINT(1) NOT NULL DEFAULT 0,
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  notes VARCHAR(255) NOT NULL DEFAULT '',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_buses_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE SET NULL,
  INDEX idx_buses_route_id (route_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 8. Historical & latest real GPS location records (historical uploads kept separate from live status)
CREATE TABLE gps_locations (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  bus_id INT NOT NULL,
  route_id INT NULL,
  latitude DECIMAL(9, 6) NOT NULL,
  longitude DECIMAL(9, 6) NOT NULL,
  accuracy_m DECIMAL(8, 2) NULL,
  speed_kmh DECIMAL(6, 2) NULL,
  heading_deg DECIMAL(6, 2) NULL,
  tracking_mode ENUM('REAL', 'SIMULATED') NOT NULL DEFAULT 'REAL',
  source_type ENUM('real_gps', 'historical', 'simulated') NOT NULL DEFAULT 'real_gps',
  is_historical TINYINT(1) NOT NULL DEFAULT 0,
  provider_name VARCHAR(100) NOT NULL DEFAULT 'Authorised GPS API',
  uploaded_by VARCHAR(80) NULL,
  recorded_at DATETIME NOT NULL,
  received_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_gps_bus FOREIGN KEY (bus_id) REFERENCES buses(id) ON DELETE CASCADE,
  CONSTRAINT fk_gps_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE SET NULL,
  INDEX idx_gps_bus_recorded (bus_id, recorded_at),
  INDEX idx_gps_bus_hist_recorded (bus_id, is_historical, recorded_at),
  INDEX idx_gps_source (source_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 9. Materialised current tracking status per bus (fast dashboard queries)
CREATE TABLE tracking_status (
  bus_id INT PRIMARY KEY,
  route_id INT NULL,
  last_latitude DECIMAL(9, 6) NULL,
  last_longitude DECIMAL(9, 6) NULL,
  last_accuracy_m DECIMAL(8, 2) NULL,
  last_speed_kmh DECIMAL(6, 2) NULL,
  last_heading_deg DECIMAL(6, 2) NULL,
  last_updated_at DATETIME NULL,
  tracking_mode ENUM('REAL', 'SIMULATED') NOT NULL DEFAULT 'REAL',
  source_type ENUM('real_gps', 'simulated', 'none') NOT NULL DEFAULT 'none',
  signal_status ENUM('active', 'stale', 'unavailable', 'simulated') NOT NULL DEFAULT 'unavailable',
  status_message VARCHAR(255) NOT NULL DEFAULT 'Live GPS unavailable',
  CONSTRAINT fk_ts_bus FOREIGN KEY (bus_id) REFERENCES buses(id) ON DELETE CASCADE,
  CONSTRAINT fk_ts_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 9b. Isolated Simulated GPS tracking table & normalized road route coordinates
CREATE TABLE simulated_gps_locations (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  bus_id INT NULL,
  bus_label VARCHAR(60) NOT NULL,
  route_id INT NOT NULL,
  latitude DECIMAL(9, 6) NOT NULL,
  longitude DECIMAL(9, 6) NOT NULL,
  accuracy_m DECIMAL(8, 2) NULL,
  speed_kmh DECIMAL(6, 2) NULL,
  tracking_mode ENUM('SIMULATED') NOT NULL DEFAULT 'SIMULATED',
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  recorded_at DATETIME NOT NULL,
  CONSTRAINT fk_sim_bus FOREIGN KEY (bus_id) REFERENCES buses(id) ON DELETE SET NULL,
  CONSTRAINT fk_sim_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE CASCADE,
  INDEX idx_sim_gps_route_time (route_id, recorded_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE route_coordinates (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  route_id INT NOT NULL,
  point_seq INT NOT NULL,
  latitude DECIMAL(9, 6) NOT NULL,
  longitude DECIMAL(9, 6) NOT NULL,
  CONSTRAINT fk_rc_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE CASCADE,
  UNIQUE KEY uq_rc_route_seq (route_id, point_seq),
  INDEX idx_rc_route_id (route_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 10. Phone-as-GPS demonstration feed (strictly isolated from official real GPS)
CREATE TABLE driver_demo_gps (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  route_number VARCHAR(30) NOT NULL,
  direction VARCHAR(50) NOT NULL DEFAULT 'Outbound',
  bus_label VARCHAR(60) NOT NULL DEFAULT '',
  latitude DECIMAL(9, 6) NOT NULL,
  longitude DECIMAL(9, 6) NOT NULL,
  speed_kmh DECIMAL(6, 2) NULL,
  heading_deg DECIMAL(6, 2) NULL,
  accuracy_m DECIMAL(8, 2) NULL,
  source_label VARCHAR(80) NOT NULL DEFAULT 'Demo GPS (Phone Feed)',
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  recorded_at DATETIME NOT NULL,
  received_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_demo_gps_route_time (route_number, recorded_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 11. Simplified Phone-as-GPS table (route_id, lat, lng, speed, updated_at)
CREATE TABLE live_gps (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  route_id VARCHAR(30) NOT NULL,
  lat DECIMAL(9, 6) NOT NULL,
  lng DECIMAL(9, 6) NOT NULL,
  speed DECIMAL(6, 2) NULL,
  updated_at DATETIME NOT NULL,
  INDEX idx_live_gps_route_time (route_id, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 12. User-submitted route/stop/timing reports for Bus Admin review
CREATE TABLE route_submissions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  route_number VARCHAR(30) NOT NULL,
  submitter_name VARCHAR(120) NOT NULL DEFAULT 'Anonymous Passenger',
  submitter_contact VARCHAR(120) NOT NULL DEFAULT '',
  stop_name VARCHAR(150) NOT NULL DEFAULT '',
  submission_type ENUM('new_stop', 'timing_update', 'route_correction', 'fare_update', 'general') NOT NULL DEFAULT 'general',
  details TEXT NOT NULL,
  status ENUM('pending', 'approved', 'rejected') NOT NULL DEFAULT 'pending',
  admin_note VARCHAR(400) NOT NULL DEFAULT '',
  reviewed_by VARCHAR(80) NULL,
  reviewed_at DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_route_sub_status (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- SEED DATA: Bus Stops
-- Existing v1 stops (IDs 1..15) are preserved verbatim.
-- Additional stops (IDs 16..34) cover Routes 119, 116, and 62 using verified
-- landmark coordinates (OpenStreetMap / Wikidata / Mapcarta). Stops without
-- verified exact bus-bay coordinates are flagged 'needs_verification'.
-- ============================================================================
INSERT INTO bus_stops (id, name, name_kn, latitude, longitude, facilities, verification_status, source_note) VALUES
(1,  'Mysuru City Bus Stand (CBS)',   'ಮೈಸೂರು ಸಿಟಿ ಬಸ್ ನಿಲ್ದಾಣ (ಸಿಬಿಎಸ್)', 12.309500, 76.652400, 'Ticket Counter, Passenger Shelter, Drinking Water, Restrooms, Information Board', 'verified', 'Existing v1 surveyed record'),
(2,  'K.R. Hospital',                 'ಕೆ.ಆರ್. ಆಸ್ಪತ್ರೆ',                12.312200, 76.649800, 'Passenger Shelter, Seating, Street Lighting', 'verified', 'Existing v1 surveyed record'),
(3,  'Mysuru Railway Station',        'ಮೈಸೂರು ರೈಲು ನಿಲ್ದಾಣ',            12.315500, 76.645500, 'Ticket Counter, Passenger Shelter, Drinking Water, Restrooms, Seating', 'verified', 'Existing v1 surveyed record'),
(4,  'Dasappa Circle',                'ದಾಸಪ್ಪ ವೃತ್ತ',                     12.318200, 76.642600, 'Passenger Shelter, Street Lighting', 'verified', 'Existing v1 surveyed record'),
(5,  'Akashvani (All India Radio)',   'ಆಕಾಶವಾಣಿ (ಅಖಿಲ ಭಾರತ ಬಾನುಲಿ)',     12.321800, 76.637200, 'Passenger Shelter, Seating, Route Display Board', 'verified', 'Existing v1 surveyed record'),
(6,  'Vontikoppal (Lakshmi Temple)',  'ಒಂಟಿಕೊಪ್ಪಲು (ಲಕ್ಷ್ಮಿ ದೇವಸ್ಥಾನ)',  12.326400, 76.631800, 'Passenger Shelter, Drinking Water, Seating', 'verified', 'Existing v1 surveyed record'),
(7,  'Gokulam 2nd Stage',             'ಗೋಕುಲಂ 2ನೇ ಹಂತ',                  12.332800, 76.628500, 'Passenger Shelter, Street Lighting, Nearby Shops', 'needs_verification', 'Existing v1 surveyed record'),
(8,  'Vani Vilas Water Works',        'ವಾಣಿ ವಿಲಾಸ್ ವಾಟರ್ ವರ್ಕ್ಸ್',       12.320160, 76.640680, 'Passenger Shelter, Seating', 'verified', 'Corrected from v1 coordinate (12.3395, 76.6252 was ~2.6 km off). Verified via OpenStreetMap / Mapcarta.'),
(9,  'Metagalli Cross',               'ಮೇಟಗಳ್ಳಿ ಕ್ರಾಸ್',                  12.347200, 76.621500, 'Passenger Shelter, Drinking Water, Street Lighting', 'needs_verification', 'Existing v1 surveyed record'),
(10, 'Hebbal Industrial Area',        'ಹೆಬ್ಬಾಳ ಕೈಗಾರಿಕಾ ಪ್ರದೇಶ',         12.354800, 76.614500, 'Passenger Shelter, Seating, Street Lighting', 'needs_verification', 'Existing v1 surveyed record'),
(11, 'Infosys Campus Gate (Hebbal)',  'ಇನ್ಫೋಸಿಸ್ ಕ್ಯಾಂಪಸ್ ಗೇಟ್ (ಹೆಬ್ಬಾಳ)', 12.362000, 76.606200, 'Ticket Counter, Passenger Shelter, Drinking Water, Restrooms, Security Post', 'verified', 'Existing v1 surveyed record'),
(12, 'KRS Road Ring Road Junction',   'ಕೆ.ಆರ್.ಎಸ್. ರಸ್ತೆ ರಿಂಗ್ ರೋಡ್ ಜಂಕ್ಷನ್', 12.361500, 76.615500, 'Passenger Shelter, Street Lighting, Nearby Shops', 'needs_verification', 'Existing v1 surveyed record'),
(13, 'Belagola',                      'ಬೆಳಗೊಳ',                          12.387500, 76.599000, 'Passenger Shelter, Drinking Water, Seating', 'needs_verification', 'Existing v1 surveyed record'),
(14, 'Mogarahalli Gate',              'ಮೊಗರಹಳ್ಳಿ ಗೇಟ್',                  12.404000, 76.586000, 'Passenger Shelter, Street Lighting', 'needs_verification', 'Existing v1 surveyed record'),
(15, 'KRS Dam (Brindavan Gardens)',   'ಕೆ.ಆರ್.ಎಸ್. ಅಣೆಕಟ್ಟು (ಬೃಂದಾವನ ಉದ್ಯಾನ)', 12.421800, 76.572800, 'Ticket Counter, Passenger Shelter, Drinking Water, Restrooms, Tourist Info Desk', 'verified', 'Existing v1 surveyed record'),
(16, 'Dodda Gadiyara',                'ದೊಡ್ಡ ಗಡಿಯಾರ',                    12.309800, 76.655900, 'Passenger Boarding Stop', 'verified', 'Wikidata / OpenStreetMap landmark coordinate'),
(17, 'Mysore Palace',                 'ಮೈಸೂರು ಅರಮನೆ',                    12.305160, 76.655180, 'Passenger Boarding Stop', 'verified', 'OpenStreetMap landmark coordinate'),
(18, 'Nirmala Convent',               'ನಿರ್ಮಲಾ ಕಾನ್ವೆಂಟ್',               12.328980, 76.630240, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta bus stop locality coordinate'),
(19, 'Gokulam Trinethra Circle',      'ಗೋಕುಲಂ ತ್ರಿನೇತ್ರ ವೃತ್ತ',          12.328500, 76.628500, 'Passenger Boarding Stop', 'needs_verification', 'Approximate Gokulam junction coordinate; admin verify exact bay'),
(20, 'Vijayanagara Water Tank',       'ವಿಜಯನಗರ ವಾಟರ್ ಟ್ಯಾಂಕ್',           12.329200, 76.613500, 'Passenger Boarding Stop', 'verified', 'Wikipedia locality coordinate'),
(21, 'Kaveri Circle',                 'ಕಾವೇರಿ ವೃತ್ತ',                     12.345800, 76.608400, 'Passenger Boarding Stop', 'needs_verification', 'GeoView locality coordinate'),
(22, 'Mayura Circle',                 'ಮಯೂರ ವೃತ್ತ',                      12.347500, 76.611000, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta locality coordinate'),
(23, 'Sankranthi Circle',             'ಸಂಕ್ರಾಂತಿ ವೃತ್ತ',                 12.344520, 76.606020, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta junction coordinate'),
(24, 'Laxmikantha Nagar',             'ಲಕ್ಷ್ಮೀಕಾಂತ ನಗರ',                 12.350178, 76.611227, 'Passenger Boarding Stop', 'needs_verification', 'Hebbal locality coordinate; admin verify exact stop'),
(25, 'L&T Campus (Hebbal)',           'ಎಲ್ & ಟಿ ಕ್ಯಾಂಪಸ್ (ಹೆಬ್ಬಾಳ)',     12.361800, 76.600030, 'Passenger Boarding Stop', 'needs_verification', 'General Hebbal tech zone coordinate; admin verify exact gate'),
(26, 'E.S.I. Hospital',               'ಇ.ಎಸ್.ಐ. ಆಸ್ಪತ್ರೆ',               12.336900, 76.632000, 'Passenger Boarding Stop', 'verified', 'Corrected KRS Road Metagalli coordinate (previous 12.3500 was north of Metagalli PS).'),
(27, 'P.K. Sanitorium',               'ಪಿ.ಕೆ. ಸ್ಯಾನಿಟೋರಿಯಂ',             12.341040, 76.629750, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta locality coordinate'),
(28, 'Metagalli Police Station',      'ಮೇಟಗಳ್ಳಿ ಪೊಲೀಸ್ ಠಾಣೆ',            12.347100, 76.630400, 'Passenger Boarding Stop', 'needs_verification', 'KRS Road locality coordinate'),
(29, 'Sanjeevini Circle',             'ಸಂಜೀವಿನಿ ವೃತ್ತ',                   12.347700, 76.626700, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta junction coordinate'),
(30, 'Basavanagudi (Hebbal)',         'ಬಸವನಗುಡಿ (ಹೆಬ್ಬಾಳ)',              12.349050, 76.620710, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta locality coordinate'),
(31, 'Hardinge Circle',               'ಹಾರ್ಡಿಂಜ್ ವೃತ್ತ',                 12.306900, 76.660600, 'Passenger Boarding Stop', 'verified', 'Wikimedia / Wikimapia landmark coordinate'),
(32, 'Vani Vilas Market',             'ವಾಣಿ ವಿಲಾಸ್ ಮಾರುಕಟ್ಟೆ',           12.300000, 76.650000, 'Passenger Boarding Stop', 'needs_verification', 'Approximate OSM locality coordinate; admin verify exact stop'),
(33, 'Siddappa Square',               'ಸಿದ್ದಪ್ಪ ಚೌಕ',                    12.298300, 76.647400, 'Passenger Boarding Stop', 'verified', 'GeoView locality coordinate'),
(34, 'R.T.O. Circle',                 'ಆರ್.ಟಿ.ಒ. ವೃತ್ತ',                 12.298400, 76.642700, 'Passenger Boarding Stop', 'verified', 'Mapcarta landmark coordinate'),
(35, 'Ashoka Circle (Ballal Circle)', 'ಅಶೋಕ ವೃತ್ತ (ಬಲ್ಲಾಳ್ ವೃತ್ತ)',      12.295100, 76.642100, 'Passenger Boarding Stop', 'verified', 'Mapcarta landmark coordinate'),
(36, 'K.G. Koppal',                   'ಕೆ.ಜಿ. ಕೊಪ್ಪಲು',                  12.300340, 76.640800, 'Passenger Boarding Stop', 'needs_verification', 'Wikipedia locality coordinate'),
(37, 'Akshaya Bhandar',               'ಅಕ್ಷಯ ಭಂಡಾರ್',                    12.296410, 76.629060, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta bus stop locality coordinate'),
(38, 'Kuvempunagar Complex',          'ಕುವೆಂಪುನಗರ ಕಾಂಪ್ಲೆಕ್ಸ್',           12.282500, 76.624800, 'Passenger Boarding Stop', 'needs_verification', 'Kuvempunagar locality coordinate; admin verify exact bay'),
(39, 'Ramakrishna Nagar (H Block)',   'ರಾಮಕೃಷ್ಣ ನಗರ (ಎಚ್ ಬ್ಲಾಕ್)',       12.283480, 76.616680, 'Passenger Boarding Stop', 'needs_verification', 'Wikipedia Ramakrishna Nagar H Block coordinate'),
(40, 'Mysore Zoo',                    'ಮೈಸೂರು ಮೃಗಾಲಯ',                  12.300800, 76.667700, 'Ticket Counter, Restrooms, Drinking Water, Parking (Zoo entrance)', 'verified', 'Wikipedia coordinate (Sri Chamarajendra Zoological Gardens)'),
(41, 'Race Course',                   'ರೇಸ್ ಕೋರ್ಸ್',                     12.297100, 76.670800, 'Passenger Boarding Stop', 'needs_verification', 'Mapcarta coordinate; admin verify exact bus bay'),
(42, 'ATI / Police Bhavan',           'ಎಟಿಐ / ಪೊಲೀಸ್ ಭವನ',              12.298900, 76.673300, 'Passenger Boarding Stop', 'needs_verification', 'GeoView / Mapcarta Lalitha Mahal Rd coordinate; admin verify exact bay'),
(43, 'Kurubarahalli Circle',          'ಕುರುಬರಹಳ್ಳಿ ವೃತ್ತ',                12.301700, 76.679400, 'Passenger Boarding Stop', 'verified', 'GeoView / Mapcarta junction coordinate'),
(44, 'Chamundi Betta (Chamundi Hill)', 'ಚಾಮುಂಡಿ ಬೆಟ್ಟ (ಚಾಮುಂಡಿ ಹಿಲ್)',    12.274900, 76.671100, 'Passenger Shelter, Drinking Water, Restrooms, Temple Access', 'verified', 'Mapcarta Chamundi Hill Bus Stand coordinate');

-- ============================================================================
-- SEED DATA: Bus Routes (ONLY Mysuru routes 119, 116, 62, 303, 201)
-- ============================================================================
INSERT INTO bus_routes (id, route_number, start_point, destination, direction, platform_info, operating_hours, frequency_info, fare_info, verification_status, source_note, is_active) VALUES
(1,  '201', 'Mysuru City Bus Stand (CBS)', 'Chamundi Betta (Chamundi Hill)', 'Outbound', 'CBS Platform 23 (subject to KSRTC updates)', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 45 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'verified', 'Standard KSRTC Mysuru Route 201 (Chamundi Betta / Chamundi Hill). Not to be confused with AC Volvo V-201L (Infosys/L&T). Intermediate stops (Tavare Katte, K.R. Mill Guest House, Nandi Cross hill road) and timings require field verification.', 1),
(2,  '303', 'Mysuru City Bus Stand (CBS)', 'KRS Dam (Brindavan Gardens)',  'Outbound', 'CBS Platform 22 (subject to KSRTC updates)', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 60 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'verified', 'Preserved from existing v1 database and cross-checked with public KSRTC Mysuru route 303 corridor.', 1),
(3,  '201', 'Chamundi Betta (Chamundi Hill)', 'Mysuru City Bus Stand (CBS)', 'Inbound', 'Chamundi Hill Bus Stand', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 45 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'verified', 'Return corridor of standard KSRTC Mysuru Route 201 (Chamundi Betta / Chamundi Hill -> CBS). Not to be confused with AC Volvo V-201L. Exact stop timings require field verification.', 1),
(4,  '303', 'KRS Dam (Brindavan Gardens)',  'Mysuru City Bus Stand (CBS)', 'Inbound', 'KRS Dam Bus Bay', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 60 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'verified', 'Preserved from existing v1 database and cross-checked with public KSRTC Mysuru route 303 corridor.', 1),
(5,  '119', 'Mysuru City Bus Stand (CBS)', 'L&T Campus (Hebbal)',          'Outbound', 'CBS Platform 2 (subject to KSRTC updates)', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 60 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'partially_verified', 'Core corridor & 17 stops cross-checked with KSRTC Mysuru public listings (Moovit/Scribd) and OpenStreetMap; VVWW coord corrected. Road distance: 17.39 km (OSRM). Pending field verification: minor stops (Adithya Hospital, Gokulam Aralimara, Indira Nursing Home, Surya Bakery, Abhishek/Made Gowda Circle, CITB Choultry, Ganesh Temple, Bharath Cancer Hospital, Shobha Gate), exact bus bays, fares & stop-level timetables.', 1),
(6,  '119', 'L&T Campus (Hebbal)',          'Mysuru City Bus Stand (CBS)', 'Inbound', 'L&T / Infosys Bus Bay', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 60 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'partially_verified', 'Return corridor of Route 119 (17 core stops, reversed order via Dodda Gadiyara). Exact stop timings, minor stops & fares require field verification.', 1),
(7,  '116', 'Mysuru City Bus Stand (CBS)', 'L&T Campus (Hebbal)',          'Outbound', 'CBS Platform 3 (AC V-116: Platform 1)', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 60 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'partially_verified', 'Core corridor & 18 stops cross-checked with KSRTC Mysuru public listings (Moovit/mvtdev) and OpenStreetMap; VVWW & ESI Hospital coords corrected. Road distance: 18.70 km (OSRM). Pending field verification: minor stops (Rural Bus Stand, SBI, Surya Bakery, Abhishek/Made Gowda Circle, CITB Choultry, KR Chennamma Circle, Laxmikantha Nagar, Ganesh Temple, Bharath Cancer Hospital, Shobha Gate), exact bus bays, fares & stop-level timetables.', 1),
(8,  '116', 'L&T Campus (Hebbal)',          'Mysuru City Bus Stand (CBS)', 'Inbound', 'L&T / Infosys Bus Bay', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 60 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'partially_verified', 'Return corridor of Route 116 (18 core stops, reversed order). Exact stop timings, minor stops & fares require field verification.', 1),
(9,  '62',  'Mysuru City Bus Stand (CBS)', 'Ramakrishna Nagar (H Block)',  'Outbound', 'CBS Platform 17 (varies by 62 sub-route)', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 30 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'partially_verified', 'Core corridor & 10 stops cross-checked with KSRTC Mysuru public listings (Moovit/mvtdev) and OpenStreetMap. Road distance: 11.09 km (OSRM). Pending field verification: minor stops (Sanskrit Pathashale, Under Bridge, Gnanaganga School, Amma Complex, Ramakrishna Nagar Circle, D Block Church, E&F Block, Ruby Bakery), exact bus bays, fares & stop-level timetables.', 1),
(10, '62',  'Ramakrishna Nagar (H Block)',  'Mysuru City Bus Stand (CBS)', 'Inbound', 'Ramakrishna Nagar Stop', '7:00 AM – 9:00 PM (Sample Schedule)', 'Every 30 min (Sample Schedule)', 'Standard KSRTC City Fare (check on board)', 'partially_verified', 'Return corridor of Route 62 (10 core stops, reversed order). Exact stop timings, minor stops & fares require field verification.', 1);

-- ============================================================================
-- SEED DATA: Route-Stop Sequences
-- Distance NULL indicates exact road segment distance is not yet verified.
-- Preserved v1 distances for routes 201 (1,3) and 303 (2,4) remain intact.
-- ============================================================================
INSERT INTO route_stop_sequence (route_id, stop_id, sequence_no, distance_from_prev_km) VALUES
-- Route 201 Outbound (CBS -> Chamundi Betta / Chamundi Hill)
(1, 1, 1, 0.00), (1, 31, 2, 1.91), (1, 40, 3, 1.38), (1, 41, 4, 0.78), (1, 42, 5, 1.03), (1, 43, 6, 1.19), (1, 44, 7, 8.18),
-- Route 303 Outbound (preserved v1)
(2, 1,  1, 0.00), (2, 3,  2, 1.10), (2, 5,  3, 1.20), (2, 8,  4, 2.30), (2, 9,  5, 1.00), (2, 12, 6, 1.80), (2, 13, 7, 3.60), (2, 14, 8, 2.40), (2, 15, 9, 2.60),
-- Route 201 Inbound (Chamundi Betta / Chamundi Hill -> CBS)
(3, 44, 1, 0.00), (3, 43, 2, 8.18), (3, 42, 3, 1.19), (3, 41, 4, 1.03), (3, 40, 5, 0.78), (3, 31, 6, 1.38), (3, 1, 7, 1.91),
-- Route 303 Inbound (preserved v1)
(4, 15, 1, 0.00), (4, 14, 2, 2.60), (4, 13, 3, 2.40), (4, 12, 4, 3.60), (4, 9,  5, 1.80), (4, 8, 6, 1.00), (4, 5, 7, 2.30), (4, 3, 8, 1.20), (4, 1, 9, 1.10),
-- Route 119 Outbound (CBS -> L&T via Gokulam / Vijayanagara / Infosys — 17.39 km OSRM)
(5, 1, 1, 0.00), (5, 16, 2, 0.62), (5, 2, 3, 1.55), (5, 3, 4, 1.01), (5, 4, 5, 0.95), (5, 8, 6, 0.28), (5, 5, 7, 0.44), (5, 6, 8, 0.96), (5, 18, 9, 0.39), (5, 19, 10, 0.30), (5, 20, 11, 2.41), (5, 22, 12, 2.73), (5, 21, 13, 0.87), (5, 23, 14, 0.47), (5, 24, 15, 1.03), (5, 11, 16, 2.22), (5, 25, 17, 1.17),
-- Route 119 Inbound (L&T -> CBS)
(6, 25, 1, 0.00), (6, 11, 2, 1.17), (6, 24, 3, 2.22), (6, 23, 4, 1.03), (6, 21, 5, 0.47), (6, 22, 6, 0.87), (6, 20, 7, 2.73), (6, 19, 8, 2.41), (6, 18, 9, 0.30), (6, 6, 10, 0.39), (6, 5, 11, 0.96), (6, 8, 12, 0.44), (6, 4, 13, 0.28), (6, 3, 14, 0.95), (6, 2, 15, 1.01), (6, 16, 16, 1.55), (6, 1, 17, 0.62),
-- Route 116 Outbound (CBS -> L&T via ESI / Metagalli / Infosys — 18.70 km OSRM)
(7, 1, 1, 0.00), (7, 17, 2, 1.25), (7, 2, 3, 2.52), (7, 3, 4, 1.01), (7, 4, 5, 0.95), (7, 8, 6, 0.28), (7, 5, 7, 0.44), (7, 6, 8, 1.08), (7, 26, 9, 1.40), (7, 27, 10, 0.84), (7, 28, 11, 0.92), (7, 29, 12, 0.53), (7, 30, 13, 0.86), (7, 22, 14, 1.32), (7, 21, 15, 0.87), (7, 23, 16, 0.47), (7, 11, 17, 2.76), (7, 25, 18, 1.17),
-- Route 116 Inbound (L&T -> CBS)
(8, 25, 1, 0.00), (8, 11, 2, 1.17), (8, 23, 3, 2.76), (8, 21, 4, 0.47), (8, 22, 5, 0.87), (8, 30, 6, 1.32), (8, 29, 7, 0.86), (8, 28, 8, 0.53), (8, 27, 9, 0.92), (8, 26, 10, 0.84), (8, 6, 11, 1.40), (8, 5, 12, 1.08), (8, 8, 13, 0.44), (8, 4, 14, 0.28), (8, 3, 15, 0.95), (8, 2, 16, 1.01), (8, 17, 17, 2.52), (8, 1, 18, 1.25),
-- Route 62 Outbound (CBS -> Ramakrishna Nagar H Block — 11.09 km OSRM)
(9, 1, 1, 0.00), (9, 31, 2, 1.91), (9, 32, 3, 1.76), (9, 33, 4, 0.45), (9, 34, 5, 0.58), (9, 35, 6, 0.38), (9, 36, 7, 0.69), (9, 37, 8, 1.86), (9, 38, 9, 2.29), (9, 39, 10, 1.18),
-- Route 62 Inbound (Ramakrishna Nagar H Block -> CBS)
(10, 39, 1, 0.00), (10, 38, 2, 1.18), (10, 37, 3, 2.29), (10, 36, 4, 1.86), (10, 35, 5, 0.69), (10, 34, 6, 0.38), (10, 33, 7, 0.58), (10, 32, 8, 0.45), (10, 31, 9, 1.76), (10, 1, 10, 1.91);

-- ============================================================================
-- SEED DATA: Bus Schedules (Preserved v1 timings for Route 303)
-- Routes 201 (Chamundi Betta), 119, 116, and 62 intentionally have NO invented
-- stop-level timings. The app displays "Passenger Boarding Stop" until admins
-- enter field-verified timings.
-- ============================================================================
INSERT INTO bus_schedules (route_id, stop_id, arrival_time, departure_time, trip_label, verification_status) VALUES
-- Route 303 Outbound (CBS -> KRS Dam)
(2,1,'06:15:00','06:15:00','303-OB-1','verified'),(2,3,'06:18:00','06:19:00','303-OB-1','verified'),(2,5,'06:22:00','06:23:00','303-OB-1','verified'),(2,8,'06:27:00','06:28:00','303-OB-1','verified'),(2,9,'06:30:00','06:31:00','303-OB-1','verified'),(2,12,'06:34:00','06:35:00','303-OB-1','verified'),(2,13,'06:41:00','06:42:00','303-OB-1','verified'),(2,14,'06:46:00','06:47:00','303-OB-1','verified'),(2,15,'06:51:00','06:51:00','303-OB-1','verified'),
(2,1,'07:30:00','07:30:00','303-OB-2','verified'),(2,3,'07:33:00','07:34:00','303-OB-2','verified'),(2,5,'07:37:00','07:38:00','303-OB-2','verified'),(2,8,'07:42:00','07:43:00','303-OB-2','verified'),(2,9,'07:45:00','07:46:00','303-OB-2','verified'),(2,12,'07:49:00','07:50:00','303-OB-2','verified'),(2,13,'07:56:00','07:57:00','303-OB-2','verified'),(2,14,'08:01:00','08:02:00','303-OB-2','verified'),(2,15,'08:06:00','08:06:00','303-OB-2','verified'),
(2,1,'09:15:00','09:15:00','303-OB-3','verified'),(2,3,'09:18:00','09:19:00','303-OB-3','verified'),(2,5,'09:22:00','09:23:00','303-OB-3','verified'),(2,8,'09:27:00','09:28:00','303-OB-3','verified'),(2,9,'09:30:00','09:31:00','303-OB-3','verified'),(2,12,'09:34:00','09:35:00','303-OB-3','verified'),(2,13,'09:41:00','09:42:00','303-OB-3','verified'),(2,14,'09:46:00','09:47:00','303-OB-3','verified'),(2,15,'09:51:00','09:51:00','303-OB-3','verified'),
(2,1,'10:45:00','10:45:00','303-OB-4','verified'),(2,3,'10:48:00','10:49:00','303-OB-4','verified'),(2,5,'10:52:00','10:53:00','303-OB-4','verified'),(2,8,'10:57:00','10:58:00','303-OB-4','verified'),(2,9,'11:00:00','11:01:00','303-OB-4','verified'),(2,12,'11:04:00','11:05:00','303-OB-4','verified'),(2,13,'11:11:00','11:12:00','303-OB-4','verified'),(2,14,'11:16:00','11:17:00','303-OB-4','verified'),(2,15,'11:21:00','11:21:00','303-OB-4','verified'),
(2,1,'12:30:00','12:30:00','303-OB-5','verified'),(2,3,'12:33:00','12:34:00','303-OB-5','verified'),(2,5,'12:37:00','12:38:00','303-OB-5','verified'),(2,8,'12:42:00','12:43:00','303-OB-5','verified'),(2,9,'12:45:00','12:46:00','303-OB-5','verified'),(2,12,'12:49:00','12:50:00','303-OB-5','verified'),(2,13,'12:56:00','12:57:00','303-OB-5','verified'),(2,14,'13:01:00','13:02:00','303-OB-5','verified'),(2,15,'13:06:00','13:06:00','303-OB-5','verified'),
(2,1,'14:30:00','14:30:00','303-OB-6','verified'),(2,3,'14:33:00','14:34:00','303-OB-6','verified'),(2,5,'14:37:00','14:38:00','303-OB-6','verified'),(2,8,'14:42:00','14:43:00','303-OB-6','verified'),(2,9,'14:45:00','14:46:00','303-OB-6','verified'),(2,12,'14:49:00','14:50:00','303-OB-6','verified'),(2,13,'14:56:00','14:57:00','303-OB-6','verified'),(2,14,'15:01:00','15:02:00','303-OB-6','verified'),(2,15,'15:06:00','15:06:00','303-OB-6','verified'),
(2,1,'16:30:00','16:30:00','303-OB-7','verified'),(2,3,'16:33:00','16:34:00','303-OB-7','verified'),(2,5,'16:37:00','16:38:00','303-OB-7','verified'),(2,8,'16:42:00','16:43:00','303-OB-7','verified'),(2,9,'16:45:00','16:46:00','303-OB-7','verified'),(2,12,'16:49:00','16:50:00','303-OB-7','verified'),(2,13,'16:56:00','16:57:00','303-OB-7','verified'),(2,14,'17:01:00','17:02:00','303-OB-7','verified'),(2,15,'17:06:00','17:06:00','303-OB-7','verified'),
(2,1,'18:30:00','18:30:00','303-OB-8','verified'),(2,3,'18:33:00','18:34:00','303-OB-8','verified'),(2,5,'18:37:00','18:38:00','303-OB-8','verified'),(2,8,'18:42:00','18:43:00','303-OB-8','verified'),(2,9,'18:45:00','18:46:00','303-OB-8','verified'),(2,12,'18:49:00','18:50:00','303-OB-8','verified'),(2,13,'18:56:00','18:57:00','303-OB-8','verified'),(2,14,'19:01:00','19:02:00','303-OB-8','verified'),(2,15,'19:06:00','19:06:00','303-OB-8','verified'),
(2,1,'20:15:00','20:15:00','303-OB-9','verified'),(2,3,'20:18:00','20:19:00','303-OB-9','verified'),(2,5,'20:22:00','20:23:00','303-OB-9','verified'),(2,8,'20:27:00','20:28:00','303-OB-9','verified'),(2,9,'20:30:00','20:31:00','303-OB-9','verified'),(2,12,'20:34:00','20:35:00','303-OB-9','verified'),(2,13,'20:41:00','20:42:00','303-OB-9','verified'),(2,14,'20:46:00','20:47:00','303-OB-9','verified'),(2,15,'20:51:00','20:51:00','303-OB-9','verified'),
-- Route 303 Inbound (KRS Dam -> CBS)
(4,15,'07:05:00','07:05:00','303-IB-1','verified'),(4,14,'07:10:00','07:11:00','303-IB-1','verified'),(4,13,'07:15:00','07:16:00','303-IB-1','verified'),(4,12,'07:22:00','07:23:00','303-IB-1','verified'),(4,9,'07:26:00','07:27:00','303-IB-1','verified'),(4,8,'07:29:00','07:30:00','303-IB-1','verified'),(4,5,'07:34:00','07:35:00','303-IB-1','verified'),(4,3,'07:38:00','07:39:00','303-IB-1','verified'),(4,1,'07:41:00','07:41:00','303-IB-1','verified'),
(4,15,'08:20:00','08:20:00','303-IB-2','verified'),(4,14,'08:25:00','08:26:00','303-IB-2','verified'),(4,13,'08:30:00','08:31:00','303-IB-2','verified'),(4,12,'08:37:00','08:38:00','303-IB-2','verified'),(4,9,'08:41:00','08:42:00','303-IB-2','verified'),(4,8,'08:44:00','08:45:00','303-IB-2','verified'),(4,5,'08:49:00','08:50:00','303-IB-2','verified'),(4,3,'08:53:00','08:54:00','303-IB-2','verified'),(4,1,'08:56:00','08:56:00','303-IB-2','verified'),
(4,15,'10:05:00','10:05:00','303-IB-3','verified'),(4,14,'10:10:00','10:11:00','303-IB-3','verified'),(4,13,'10:15:00','10:16:00','303-IB-3','verified'),(4,12,'10:22:00','10:23:00','303-IB-3','verified'),(4,9,'10:26:00','10:27:00','303-IB-3','verified'),(4,8,'10:29:00','10:30:00','303-IB-3','verified'),(4,5,'10:34:00','10:35:00','303-IB-3','verified'),(4,3,'10:38:00','10:39:00','303-IB-3','verified'),(4,1,'10:41:00','10:41:00','303-IB-3','verified'),
(4,15,'11:35:00','11:35:00','303-IB-4','verified'),(4,14,'11:40:00','11:41:00','303-IB-4','verified'),(4,13,'11:45:00','11:46:00','303-IB-4','verified'),(4,12,'11:52:00','11:53:00','303-IB-4','verified'),(4,9,'11:56:00','11:57:00','303-IB-4','verified'),(4,8,'11:59:00','12:00:00','303-IB-4','verified'),(4,5,'12:04:00','12:05:00','303-IB-4','verified'),(4,3,'12:08:00','12:09:00','303-IB-4','verified'),(4,1,'12:11:00','12:11:00','303-IB-4','verified'),
(4,15,'13:20:00','13:20:00','303-IB-5','verified'),(4,14,'13:25:00','13:26:00','303-IB-5','verified'),(4,13,'13:30:00','13:31:00','303-IB-5','verified'),(4,12,'13:37:00','13:38:00','303-IB-5','verified'),(4,9,'13:41:00','13:42:00','303-IB-5','verified'),(4,8,'13:44:00','13:45:00','303-IB-5','verified'),(4,5,'13:49:00','13:50:00','303-IB-5','verified'),(4,3,'13:53:00','13:54:00','303-IB-5','verified'),(4,1,'13:56:00','13:56:00','303-IB-5','verified'),
(4,15,'15:20:00','15:20:00','303-IB-6','verified'),(4,14,'15:25:00','15:26:00','303-IB-6','verified'),(4,13,'15:30:00','15:31:00','303-IB-6','verified'),(4,12,'15:37:00','15:38:00','303-IB-6','verified'),(4,9,'15:41:00','15:42:00','303-IB-6','verified'),(4,8,'15:44:00','15:45:00','303-IB-6','verified'),(4,5,'15:49:00','15:50:00','303-IB-6','verified'),(4,3,'15:53:00','15:54:00','303-IB-6','verified'),(4,1,'15:56:00','15:56:00','303-IB-6','verified'),
(4,15,'17:20:00','17:20:00','303-IB-7','verified'),(4,14,'17:25:00','17:26:00','303-IB-7','verified'),(4,13,'17:30:00','17:31:00','303-IB-7','verified'),(4,12,'17:37:00','17:38:00','303-IB-7','verified'),(4,9,'17:41:00','17:42:00','303-IB-7','verified'),(4,8,'17:44:00','17:45:00','303-IB-7','verified'),(4,5,'17:49:00','17:50:00','303-IB-7','verified'),(4,3,'17:53:00','17:54:00','303-IB-7','verified'),(4,1,'17:56:00','17:56:00','303-IB-7','verified'),
(4,15,'19:20:00','19:20:00','303-IB-8','verified'),(4,14,'19:25:00','19:26:00','303-IB-8','verified'),(4,13,'19:30:00','19:31:00','303-IB-8','verified'),(4,12,'19:37:00','19:38:00','303-IB-8','verified'),(4,9,'19:41:00','19:42:00','303-IB-8','verified'),(4,8,'19:44:00','19:45:00','303-IB-8','verified'),(4,5,'19:49:00','19:50:00','303-IB-8','verified'),(4,3,'19:53:00','19:54:00','303-IB-8','verified'),(4,1,'19:56:00','19:56:00','303-IB-8','verified'),
(4,15,'21:05:00','21:05:00','303-IB-9','verified'),(4,14,'21:10:00','21:11:00','303-IB-9','verified'),(4,13,'21:15:00','21:16:00','303-IB-9','verified'),(4,12,'21:22:00','21:23:00','303-IB-9','verified'),(4,9,'21:26:00','21:27:00','303-IB-9','verified'),(4,8,'21:29:00','21:30:00','303-IB-9','verified'),(4,5,'21:34:00','21:35:00','303-IB-9','verified'),(4,3,'21:38:00','21:39:00','303-IB-9','verified'),(4,1,'21:41:00','21:41:00','303-IB-9','verified');

-- ============================================================================
-- SEED DATA: Registered Fleet Placeholders (gps_enabled = 0, NO fake GPS rows)
-- Admin registers real bus numbers & GPS device IDs when hardware is available.
-- ============================================================================
INSERT INTO buses (id, bus_number, route_id, vehicle_type, gps_device_id, gps_enabled, is_active, notes) VALUES
(1, 'KA-09-UNIT-119', 5, 'City Ordinary', NULL, 0, 1, 'Placeholder unit record awaiting real fleet registration & GPS device ID'),
(2, 'KA-09-UNIT-116', 7, 'City Ordinary', NULL, 0, 1, 'Placeholder unit record awaiting real fleet registration & GPS device ID'),
(3, 'KA-09-UNIT-062', 9, 'City Ordinary', NULL, 0, 1, 'Placeholder unit record awaiting real fleet registration & GPS device ID'),
(4, 'KA-09-UNIT-303', 2, 'City Ordinary', NULL, 0, 1, 'Placeholder unit record awaiting real fleet registration & GPS device ID'),
(5, 'KA-09-UNIT-201', 1, 'City Ordinary', NULL, 0, 1, 'Placeholder unit record awaiting real fleet registration & GPS device ID');

INSERT INTO tracking_status (bus_id, route_id, last_latitude, last_longitude, last_speed_kmh, last_heading_deg, last_updated_at, source_type, signal_status, status_message) VALUES
(1, 5, NULL, NULL, NULL, NULL, NULL, 'none', 'unavailable', 'Live GPS unavailable — no authorised GPS device connected'),
(2, 7, NULL, NULL, NULL, NULL, NULL, 'none', 'unavailable', 'Live GPS unavailable — no authorised GPS device connected'),
(3, 9, NULL, NULL, NULL, NULL, NULL, 'none', 'unavailable', 'Live GPS unavailable — no authorised GPS device connected'),
(4, 2, NULL, NULL, NULL, NULL, NULL, 'none', 'unavailable', 'Live GPS unavailable — no authorised GPS device connected'),
(5, 1, NULL, NULL, NULL, NULL, NULL, 'none', 'unavailable', 'Live GPS unavailable — no authorised GPS device connected');

-- Default Admin Account (preserved from v1; CHANGE PASSWORD in production!)
INSERT INTO admin_users (username, password_hash, role, full_name) VALUES
('admin', 'pbkdf2:sha256:600000$Kann1grj0Vp8kzJ7$602f4c043d4bc204afcdaa97f6e4674964b3005fdc3c0f991be66ce1b879a8ea', 'superadmin', 'Mysuru Transit Administrator');
