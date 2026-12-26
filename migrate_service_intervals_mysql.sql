-- ============================================================================
-- MYSURU TRANSIT — MySQL 8 Migration: Per-Route Service Hours & Interval Config
-- Adds first_service_time, last_service_time, service_interval_min,
-- operating_days, and is_sample_schedule to bus_routes.
-- Strictly MySQL 8.0 compatible and idempotent.
-- ============================================================================

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_routes ADD COLUMN first_service_time TIME NOT NULL DEFAULT ''07:00:00'' AFTER frequency_info',
    'SELECT ''bus_routes.first_service_time already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_routes' AND COLUMN_NAME = 'first_service_time'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_routes ADD COLUMN last_service_time TIME NOT NULL DEFAULT ''21:00:00'' AFTER first_service_time',
    'SELECT ''bus_routes.last_service_time already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_routes' AND COLUMN_NAME = 'last_service_time'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_routes ADD COLUMN service_interval_min INT NOT NULL DEFAULT 60 AFTER last_service_time',
    'SELECT ''bus_routes.service_interval_min already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_routes' AND COLUMN_NAME = 'service_interval_min'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_routes ADD COLUMN operating_days VARCHAR(80) NOT NULL DEFAULT ''Daily'' AFTER service_interval_min',
    'SELECT ''bus_routes.operating_days already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_routes' AND COLUMN_NAME = 'operating_days'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_routes ADD COLUMN is_sample_schedule TINYINT(1) NOT NULL DEFAULT 1 AFTER operating_days',
    'SELECT ''bus_routes.is_sample_schedule already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_routes' AND COLUMN_NAME = 'is_sample_schedule'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Default per-route intervals (7:00 AM - 9:00 PM)
UPDATE bus_routes SET first_service_time='07:00:00', last_service_time='21:00:00', service_interval_min=60, operating_days='Daily', is_sample_schedule=1 WHERE route_number IN ('119','116','303');
UPDATE bus_routes SET first_service_time='07:00:00', last_service_time='21:00:00', service_interval_min=45, operating_days='Daily', is_sample_schedule=1 WHERE route_number = '201';
UPDATE bus_routes SET first_service_time='07:00:00', last_service_time='21:00:00', service_interval_min=30, operating_days='Daily', is_sample_schedule=1 WHERE route_number = '62';
