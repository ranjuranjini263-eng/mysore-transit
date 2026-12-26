-- ============================================================================
-- MYSURU TRANSIT — MySQL 8 Migration: Accuracy, Tracking Mode & Simulation Tables
-- Strictly MySQL 8.0 compatible (uses INFORMATION_SCHEMA guards — NO MariaDB
-- "ADD COLUMN IF NOT EXISTS" syntax). Safe to re-run (idempotent).
-- Back up production database BEFORE running!
-- Preserves all existing bus, route, stop, and real GPS records.
-- ============================================================================

-- 1. gps_locations.accuracy_m
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE gps_locations ADD COLUMN accuracy_m DECIMAL(8, 2) NULL AFTER longitude',
    'SELECT ''gps_locations.accuracy_m already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'gps_locations' AND COLUMN_NAME = 'accuracy_m'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 2. gps_locations.tracking_mode
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE gps_locations ADD COLUMN tracking_mode ENUM(''REAL'', ''SIMULATED'') NOT NULL DEFAULT ''REAL'' AFTER heading_deg',
    'SELECT ''gps_locations.tracking_mode already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'gps_locations' AND COLUMN_NAME = 'tracking_mode'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 3. tracking_status.last_accuracy_m
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE tracking_status ADD COLUMN last_accuracy_m DECIMAL(8, 2) NULL AFTER last_longitude',
    'SELECT ''tracking_status.last_accuracy_m already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tracking_status' AND COLUMN_NAME = 'last_accuracy_m'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 4. tracking_status.tracking_mode
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE tracking_status ADD COLUMN tracking_mode ENUM(''REAL'', ''SIMULATED'') NOT NULL DEFAULT ''REAL'' AFTER last_updated_at',
    'SELECT ''tracking_status.tracking_mode already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tracking_status' AND COLUMN_NAME = 'tracking_mode'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 5. Isolated simulated GPS table
CREATE TABLE IF NOT EXISTS simulated_gps_locations (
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

-- 6. Normalized road route coordinates table
CREATE TABLE IF NOT EXISTS route_coordinates (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  route_id INT NOT NULL,
  point_seq INT NOT NULL,
  latitude DECIMAL(9, 6) NOT NULL,
  longitude DECIMAL(9, 6) NOT NULL,
  CONSTRAINT fk_rc_route FOREIGN KEY (route_id) REFERENCES bus_routes(id) ON DELETE CASCADE,
  UNIQUE KEY uq_rc_route_seq (route_id, point_seq),
  INDEX idx_rc_route_id (route_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
