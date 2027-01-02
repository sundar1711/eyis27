-- EYIS-2k'27 State Level Inter-Collegiate Meet Database Schema (MySQL 8 / MariaDB 10.4+)
CREATE DATABASE IF NOT EXISTS `eyis27`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE `eyis27`;

CREATE TABLE IF NOT EXISTS `colleges` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `name` VARCHAR(255) NOT NULL UNIQUE,
  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `departments` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `college_id` INT NOT NULL,
  `name` VARCHAR(255) NOT NULL,
  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_college_dept` (`college_id`, `name`),
  CONSTRAINT `fk_dept_college` FOREIGN KEY (`college_id`)
    REFERENCES `colleges`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `events` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `slug` VARCHAR(64) NOT NULL UNIQUE,
  `name` VARCHAR(150) NOT NULL,
  `max_participants` INT NOT NULL DEFAULT 1,
  `requires_ppt` TINYINT(1) NOT NULL DEFAULT 0,
  `has_prelims` TINYINT(1) NOT NULL DEFAULT 0,
  `rules` TEXT NOT NULL,
  `venue` VARCHAR(200) NOT NULL DEFAULT '',
  `prelims_venue` VARCHAR(200) NOT NULL DEFAULT '',
  `prelims_timing` VARCHAR(120) NOT NULL DEFAULT '',
  `timing` VARCHAR(120) NOT NULL DEFAULT '',
  `coordinator_name` VARCHAR(150) NOT NULL DEFAULT '',
  `coordinator_phone` VARCHAR(40) NOT NULL DEFAULT '',
  `display_order` INT NOT NULL DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `settings` (
  `setting_key` VARCHAR(100) PRIMARY KEY,
  `setting_value` TEXT NOT NULL,
  `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `teams` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `lot_number` INT NULL UNIQUE,
  `verification_status` VARCHAR(24) NOT NULL DEFAULT 'PENDING',
  `verified_at` TIMESTAMP NULL,
  `rejection_reason` VARCHAR(255) NULL,
  `receipt_verified` TINYINT(1) NOT NULL DEFAULT 0,
  `receipt_verified_at` TIMESTAMP NULL,
  `college_id` INT NULL,
  `college_name` VARCHAR(255) NOT NULL,
  `department_id` INT NULL,
  `department_name` VARCHAR(255) NOT NULL,
  `leader_email` VARCHAR(255) NOT NULL UNIQUE,
  `unique_participant_count` INT NOT NULL DEFAULT 0,
  `total_amount` INT NOT NULL DEFAULT 0,
  `payment_receipt_path` VARCHAR(500) NOT NULL,
  `payment_receipt_original_name` VARCHAR(255) NOT NULL,
  `ppt_path` VARCHAR(500) NULL,
  `ppt_original_name` VARCHAR(255) NULL,
  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT `fk_team_college` FOREIGN KEY (`college_id`)
    REFERENCES `colleges`(`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_team_dept` FOREIGN KEY (`department_id`)
    REFERENCES `departments`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `event_registrations` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `team_id` INT NOT NULL,
  `event_id` INT NOT NULL,
  `participant_name` VARCHAR(150) NOT NULL,
  `slot_index` INT NOT NULL DEFAULT 1,
  `winner_rank` TINYINT NULL COMMENT '1=First, 2=Second, 3=Third, NULL=Participation',
  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_team_event_slot` (`team_id`, `event_id`, `slot_index`),
  CONSTRAINT `fk_er_team` FOREIGN KEY (`team_id`)
    REFERENCES `teams`(`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_er_event` FOREIGN KEY (`event_id`)
    REFERENCES `events`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `email_logs` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `team_id` INT NOT NULL,
  `recipient_email` VARCHAR(255) NOT NULL,
  `subject` VARCHAR(255) NOT NULL,
  `status` VARCHAR(32) NOT NULL,
  `error_message` TEXT NULL,
  `sent_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT `fk_email_team` FOREIGN KEY (`team_id`)
    REFERENCES `teams`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `event_feedback` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `team_id` INT NOT NULL,
  `event_id` INT NOT NULL,
  `rating` TINYINT NOT NULL,
  `feedback_text` TEXT NOT NULL,
  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_feedback_team_event` (`team_id`, `event_id`),
  CONSTRAINT `fk_fb_team` FOREIGN KEY (`team_id`)
    REFERENCES `teams`(`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_fb_event` FOREIGN KEY (`event_id`)
    REFERENCES `events`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `general_feedback` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `team_id` INT NOT NULL UNIQUE,
  `rating` TINYINT NOT NULL,
  `feedback_text` TEXT NOT NULL,
  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT `fk_gfb_team` FOREIGN KEY (`team_id`)
    REFERENCES `teams`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `admin_audit_logs` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `admin_name` VARCHAR(100) NOT NULL,
  `admin_session_id` VARCHAR(64) NOT NULL DEFAULT '',
  `category` VARCHAR(32) NOT NULL DEFAULT 'general',
  `action` VARCHAR(64) NOT NULL,
  `title` VARCHAR(200) NOT NULL,
  `details` TEXT NULL,
  `target_label` VARCHAR(255) NULL,
  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_audit_created_at` (`created_at`),
  INDEX `idx_audit_category` (`category`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `page_visits` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `visitor_token` VARCHAR(64) NOT NULL DEFAULT '',
  `page_path` VARCHAR(255) NOT NULL,
  `page_label` VARCHAR(120) NOT NULL,
  `ip_address` VARCHAR(64) NOT NULL DEFAULT '',
  `visitor_location` VARCHAR(200) NOT NULL DEFAULT '',
  `device_type` VARCHAR(32) NOT NULL DEFAULT 'Desktop',
  `browser_os` VARCHAR(120) NOT NULL DEFAULT '',
  `user_agent` VARCHAR(500) NOT NULL DEFAULT '',
  `referrer` VARCHAR(300) NOT NULL DEFAULT '',
  `team_id` INT NULL,
  `visitor_identity` VARCHAR(255) NOT NULL DEFAULT '',
  `visited_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_visits_visited_at` (`visited_at`),
  INDEX `idx_visits_page_path` (`page_path`),
  INDEX `idx_visits_visitor_token` (`visitor_token`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `admin_sessions` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `session_id` VARCHAR(64) NOT NULL UNIQUE,
  `admin_id` VARCHAR(100) NOT NULL,
  `is_owner` TINYINT(1) NOT NULL DEFAULT 0,
  `status` VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
  `is_restricted` TINYINT(1) NOT NULL DEFAULT 0,
  `restricted_reason` VARCHAR(255) NULL,
  `restricted_by` VARCHAR(100) NULL,
  `restricted_at` TIMESTAMP NULL,
  `ip_address` VARCHAR(64) NOT NULL DEFAULT '',
  `device_type` VARCHAR(32) NOT NULL DEFAULT 'Desktop',
  `browser_os` VARCHAR(120) NOT NULL DEFAULT '',
  `user_agent` VARCHAR(500) NOT NULL DEFAULT '',
  `logged_in_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `last_seen_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `logged_out_at` TIMESTAMP NULL,
  INDEX `idx_admin_sessions_status` (`status`),
  INDEX `idx_admin_sessions_last_seen` (`last_seen_at`),
  INDEX `idx_admin_sessions_logged_in` (`logged_in_at`),
  INDEX `idx_admin_sessions_admin_id` (`admin_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
