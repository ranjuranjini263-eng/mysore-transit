-- ============================================================================
-- MYSURU TRANSIT — MySQL 8 Migration: Partially Verified Status + Audit Fields
-- Strictly MySQL 8.0 compatible (uses INFORMATION_SCHEMA guards). Idempotent.
-- Back up production database BEFORE running!
-- Preserves Route 201 (Chamundi Betta) and Route 303 untouched.
-- ============================================================================

ALTER TABLE bus_routes
  MODIFY COLUMN verification_status ENUM('verified', 'partially_verified', 'needs_verification', 'unverified') NOT NULL DEFAULT 'needs_verification';

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_routes ADD COLUMN verified_at DATETIME NULL AFTER source_note',
    'SELECT ''bus_routes.verified_at already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_routes' AND COLUMN_NAME = 'verified_at'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE bus_routes ADD COLUMN verified_by VARCHAR(80) NULL AFTER verified_at',
    'SELECT ''bus_routes.verified_by already exists'' AS info')
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'bus_routes' AND COLUMN_NAME = 'verified_by'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Fix verified OpenStreetMap/Mapcarta stop coordinates for VVWW & ESI Hospital
UPDATE bus_stops
SET latitude = 12.320160,
    longitude = 76.640680,
    verification_status = 'verified',
    source_note = 'Corrected from v1 coordinate (12.3395, 76.6252 was ~2.6 km off). Verified via OpenStreetMap / Mapcarta.'
WHERE id = 8 AND name = 'Vani Vilas Water Works';

UPDATE bus_stops
SET latitude = 12.336900,
    longitude = 76.632000,
    verification_status = 'verified',
    source_note = 'Corrected KRS Road Metagalli coordinate (previous 12.3500 was north of Metagalli PS).'
WHERE id = 26 AND name = 'E.S.I. Hospital';

-- Update Routes 116, 119, 62 status to 'partially_verified' with explicit audit metadata
UPDATE bus_routes
SET verification_status = 'partially_verified',
    verified_at = '2026-12-26 09:55:00',
    verified_by = 'System Audit (Pending Field Sign-off)'
WHERE route_number IN ('116', '119', '62');
