-- ============================================================================
-- MYSURU TRANSIT — MySQL 8 Migration: User-Submitted Route Information Table
-- Strictly MySQL 8.0 compatible and idempotent.
-- ============================================================================

CREATE TABLE IF NOT EXISTS route_submissions (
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
