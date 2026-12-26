-- ============================================================================
-- MYSURU TRANSIT — Safe MySQL 8 Migration for GPS Upload, Playback & Device Auth
-- Strictly MySQL 8.0 compatible (uses INFORMATION_SCHEMA guards). Idempotent.
-- Back up your database BEFORE running in production!
-- ============================================================================

-- 1. Add per-device hashed auth token column to buses
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE buses ADD COLUMN device_token_hash VARCHAR(255) NULL AFTER gps_device_id',
    'SELECT ''buses.device_token_hash already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'buses' AND COLUMN_NAME = 'device_token_hash'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 2. Extend gps_locations source_type enum
ALTER TABLE gps_locations
  MODIFY COLUMN source_type ENUM('real_gps', 'historical', 'simulated') NOT NULL DEFAULT 'real_gps';

-- 3. Add gps_locations.is_historical
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE gps_locations ADD COLUMN is_historical TINYINT(1) NOT NULL DEFAULT 0 AFTER source_type',
    'SELECT ''gps_locations.is_historical already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'gps_locations' AND COLUMN_NAME = 'is_historical'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 4. Add gps_locations.uploaded_by
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE gps_locations ADD COLUMN uploaded_by VARCHAR(80) NULL AFTER provider_name',
    'SELECT ''gps_locations.uploaded_by already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'gps_locations' AND COLUMN_NAME = 'uploaded_by'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 5. Add composite index for fast historical playback by bus + date (idempotent)
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'CREATE INDEX idx_gps_bus_hist_recorded ON gps_locations (bus_id, is_historical, recorded_at)',
    'SELECT ''idx_gps_bus_hist_recorded already exists'' AS info')
  FROM INFORMATION_SCHEMA.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'gps_locations' AND INDEX_NAME = 'idx_gps_bus_hist_recorded'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
