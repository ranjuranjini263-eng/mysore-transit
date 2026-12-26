-- ============================================================================
-- MYSURU TRANSIT — MySQL 8 Migration: Bus Timetable & ETA System Columns
-- Adds multi-bus FK, operating_days, and service active flag to bus_schedules.
-- Strictly MySQL 8.0 compatible and idempotent. Preserves all existing data!
-- ============================================================================

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_schedules ADD COLUMN bus_id INT NULL AFTER stop_id',
    'SELECT ''bus_schedules.bus_id already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_schedules' AND COLUMN_NAME = 'bus_id'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_schedules ADD COLUMN operating_days VARCHAR(80) NOT NULL DEFAULT ''Daily'' AFTER trip_label',
    'SELECT ''bus_schedules.operating_days already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_schedules' AND COLUMN_NAME = 'operating_days'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_schedules ADD COLUMN is_active TINYINT(1) NOT NULL DEFAULT 1 AFTER operating_days',
    'SELECT ''bus_schedules.is_active already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_schedules' AND COLUMN_NAME = 'is_active'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Add foreign key bus_schedules.bus_id -> buses.id if missing
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_schedules ADD CONSTRAINT fk_sched_bus FOREIGN KEY (bus_id) REFERENCES buses(id) ON DELETE SET NULL',
    'SELECT ''fk_sched_bus already exists'' AS info')
  FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_schedules' AND CONSTRAINT_NAME = 'fk_sched_bus'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Helpful index for timetable trip lookups
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'CREATE INDEX idx_sched_route_trip ON bus_schedules (route_id, trip_label, is_active)',
    'SELECT ''idx_sched_route_trip already exists'' AS info')
  FROM INFORMATION_SCHEMA.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_schedules' AND INDEX_NAME = 'idx_sched_route_trip'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
