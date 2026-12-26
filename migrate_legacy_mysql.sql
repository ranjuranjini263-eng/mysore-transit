-- ============================================================================
-- MYSURU TRANSIT — Safe Migration Script for Existing MySQL 8 Databases
-- Preserves existing v1 data from: stops, routes, route_stops, timings, admin_users
-- Creates new tables: users, bus_stops, bus_routes, route_stop_sequence,
--                     bus_schedules, buses, gps_locations, tracking_status
-- ============================================================================

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL,
  email VARCHAR(160) NULL UNIQUE,
  preferred_language ENUM('en', 'kn') NOT NULL DEFAULT 'en',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Upgrade admin_users with RBAC columns if absent (MySQL 8.0 compatible)
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE admin_users ADD COLUMN role ENUM(''superadmin'', ''admin'', ''operator'') NOT NULL DEFAULT ''superadmin''',
    'SELECT ''admin_users.role already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'admin_users' AND COLUMN_NAME = 'role'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE admin_users ADD COLUMN full_name VARCHAR(120) NOT NULL DEFAULT ''Transit Administrator''',
    'SELECT ''admin_users.full_name already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'admin_users' AND COLUMN_NAME = 'full_name'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE admin_users ADD COLUMN created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP',
    'SELECT ''admin_users.created_at already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'admin_users' AND COLUMN_NAME = 'created_at'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE admin_users ADD COLUMN last_login_at DATETIME NULL',
    'SELECT ''admin_users.last_login_at already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'admin_users' AND COLUMN_NAME = 'last_login_at'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

CREATE TABLE IF NOT EXISTS bus_stops (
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

CREATE TABLE IF NOT EXISTS bus_routes (
  id INT AUTO_INCREMENT PRIMARY KEY,
  route_number VARCHAR(30) NOT NULL,
  start_point VARCHAR(150) NOT NULL,
  destination VARCHAR(150) NOT NULL,
  direction VARCHAR(50) NOT NULL DEFAULT 'Outbound',
  platform_info VARCHAR(100) NOT NULL DEFAULT '',
  operating_hours VARCHAR(120) NOT NULL DEFAULT '',
  frequency_info VARCHAR(120) NOT NULL DEFAULT '',
  fare_info VARCHAR(120) NOT NULL DEFAULT '',
  verification_status ENUM('verified', 'needs_verification', 'unverified') NOT NULL DEFAULT 'needs_verification',
  source_note VARCHAR(400) NOT NULL DEFAULT '',
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_route_num_dir (route_number, direction)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS route_stop_sequence (
  id INT AUTO_INCREMENT PRIMARY KEY,
  route_id INT NOT NULL,
  stop_id INT NOT NULL,
  sequence_no INT NOT NULL,
  distance_from_prev_km DECIMAL(6, 2) NULL,
  CONSTRAINT fk_rss_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE CASCADE,
  CONSTRAINT fk_rss_stop FOREIGN KEY (stop_id) REFERENCES bus_stops(id) ON DELETE CASCADE,
  UNIQUE KEY uq_rss_route_seq (route_id, sequence_no),
  UNIQUE KEY uq_rss_route_stop (route_id, stop_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS bus_schedules (
  id INT AUTO_INCREMENT PRIMARY KEY,
  route_id INT NOT NULL,
  stop_id INT NOT NULL,
  arrival_time TIME NOT NULL,
  departure_time TIME NOT NULL,
  trip_label VARCHAR(40) NOT NULL DEFAULT '',
  verification_status ENUM('verified', 'needs_verification', 'unverified') NOT NULL DEFAULT 'needs_verification',
  CONSTRAINT fk_sched_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE CASCADE,
  CONSTRAINT fk_sched_stop FOREIGN KEY (stop_id) REFERENCES bus_stops(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS buses (
  id INT AUTO_INCREMENT PRIMARY KEY,
  bus_number VARCHAR(40) NOT NULL UNIQUE,
  route_id INT NULL,
  vehicle_type VARCHAR(60) NOT NULL DEFAULT 'City Ordinary',
  gps_device_id VARCHAR(80) NULL UNIQUE,
  gps_enabled TINYINT(1) NOT NULL DEFAULT 0,
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  notes VARCHAR(255) NOT NULL DEFAULT '',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_buses_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS gps_locations (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  bus_id INT NOT NULL,
  route_id INT NULL,
  latitude DECIMAL(9, 6) NOT NULL,
  longitude DECIMAL(9, 6) NOT NULL,
  speed_kmh DECIMAL(6, 2) NULL,
  heading_deg DECIMAL(6, 2) NULL,
  source_type ENUM('real_gps', 'simulated') NOT NULL DEFAULT 'real_gps',
  provider_name VARCHAR(100) NOT NULL DEFAULT 'Authorised GPS API',
  recorded_at DATETIME NOT NULL,
  received_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_gps_bus FOREIGN KEY (bus_id) REFERENCES buses(id) ON DELETE CASCADE,
  CONSTRAINT fk_gps_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE SET NULL,
  INDEX idx_gps_bus_recorded (bus_id, recorded_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tracking_status (
  bus_id INT PRIMARY KEY,
  route_id INT NULL,
  last_latitude DECIMAL(9, 6) NULL,
  last_longitude DECIMAL(9, 6) NULL,
  last_speed_kmh DECIMAL(6, 2) NULL,
  last_heading_deg DECIMAL(6, 2) NULL,
  last_updated_at DATETIME NULL,
  source_type ENUM('real_gps', 'simulated', 'none') NOT NULL DEFAULT 'none',
  signal_status ENUM('active', 'stale', 'unavailable', 'simulated') NOT NULL DEFAULT 'unavailable',
  status_message VARCHAR(255) NOT NULL DEFAULT 'Live GPS unavailable',
  CONSTRAINT fk_ts_bus FOREIGN KEY (bus_id) REFERENCES buses(id) ON DELETE CASCADE,
  CONSTRAINT fk_ts_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Copy existing v1 records safely without duplicates
INSERT IGNORE INTO bus_stops (id, name, latitude, longitude, facilities, verification_status, source_note)
SELECT id, name, latitude, longitude, facilities, 'needs_verification', 'Migrated from v1 stops table'
FROM stops;

INSERT IGNORE INTO bus_routes (id, route_number, start_point, destination, direction, verification_status, source_note)
SELECT id, route_number, start_point, destination, direction, 'needs_verification', 'Migrated from v1 routes table'
FROM routes;

INSERT IGNORE INTO route_stop_sequence (id, route_id, stop_id, sequence_no, distance_from_prev_km)
SELECT id, route_id, stop_id, sequence_no, distance_from_prev_km
FROM route_stops;

INSERT INTO bus_schedules (route_id, stop_id, arrival_time, departure_time, verification_status)
SELECT t.route_id, t.stop_id, t.arrival_time, t.departure_time, 'needs_verification'
FROM timings t
WHERE NOT EXISTS (
  SELECT 1 FROM bus_schedules bs
  WHERE bs.route_id = t.route_id
    AND bs.stop_id = t.stop_id
    AND bs.arrival_time = t.arrival_time
    AND bs.departure_time = t.departure_time
);
