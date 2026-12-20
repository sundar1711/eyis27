import json
import pymysql
from pymysql.cursors import DictCursor
from config import Config

CERT_TEMPLATE_CATEGORIES = ("first", "second", "third", "participation")


def default_cert_layout_dict(category="participation"):
    """Default percentage-based field layout for uploaded certificate templates."""
    return {
        "eyis_title": {
            "label": "Latest EYIS Title",
            "enabled": True,
            "x_pct": 50.0,
            "y_pct": 31.0,
            "font_size": 24,
            "font_family": "Times-BoldItalic",
            "color": "#B91C1C",
            "align": "center",
            "max_width_pct": 60.0,
            "prefix": "",
            "suffix": "",
        },
        "participant_name": {
            "label": "Participant Name",
            "enabled": True,
            "x_pct": 50.0,
            "y_pct": 47.0,
            "font_size": 26,
            "font_family": "Times-Bold",
            "color": "#0B4C8C",
            "align": "center",
            "max_width_pct": 72.0,
            "prefix": "",
            "suffix": "",
        },
        "college_and_dept": {
            "label": "Department & College",
            "enabled": True,
            "x_pct": 50.0,
            "y_pct": 55.0,
            "font_size": 15,
            "font_family": "Times-Bold",
            "color": "#162447",
            "align": "center",
            "max_width_pct": 78.0,
            "prefix": "",
            "suffix": "",
        },
        "college_name": {
            "label": "College Name Only",
            "enabled": False,
            "x_pct": 50.0,
            "y_pct": 59.0,
            "font_size": 15,
            "font_family": "Times-Bold",
            "color": "#162447",
            "align": "center",
            "max_width_pct": 76.0,
            "prefix": "",
            "suffix": "",
        },
        "department_name": {
            "label": "Department Name Only",
            "enabled": False,
            "x_pct": 50.0,
            "y_pct": 63.0,
            "font_size": 14,
            "font_family": "Times-Italic",
            "color": "#162447",
            "align": "center",
            "max_width_pct": 70.0,
            "prefix": "",
            "suffix": "",
        },
        "event_name": {
            "label": "Event Name",
            "enabled": True,
            "x_pct": 50.0,
            "y_pct": 63.0,
            "font_size": 18,
            "font_family": "Times-Bold",
            "color": "#0B4C8C",
            "align": "center",
            "max_width_pct": 72.0,
            "prefix": "",
            "suffix": "",
        },
        "prize_label": {
            "label": "Place / Award Label",
            "enabled": category in ("first", "second", "third"),
            "x_pct": 50.0,
            "y_pct": 70.0,
            "font_size": 17,
            "font_family": "Times-Bold",
            "color": "#B91C1C",
            "align": "center",
            "max_width_pct": 60.0,
            "prefix": "",
            "suffix": "",
        },
        "event_date": {
            "label": "Symposium Date",
            "enabled": True,
            "x_pct": 50.0,
            "y_pct": 76.5,
            "font_size": 14,
            "font_family": "Times-Bold",
            "color": "#162447",
            "align": "center",
            "max_width_pct": 50.0,
            "prefix": "",
            "suffix": "",
        },
    }

DEFAULT_COLLEGES = [
    "Kaleeshwari College, Sivakasi",
    "ANJA College, Sivakasi",
    "VVV College, Virudhunagar",
    "SRNM College, Sattur",
    "Rajapalayam Raju's College, Rajapalayam",
    "GVN College, Kovilpatti",
]

DEFAULT_DEPARTMENTS = [
    "B.Sc. Information Technology",
    "BCA (Computer Applications)",
    "B.Sc. Computer Science",
]

DEFAULT_EVENTS = [
    {
        "slug": "software-contest",
        "name": "Software Contest",
        "max_participants": 1,
        "requires_ppt": 0,
        "has_prelims": 0,
        "rules": (
            "1. Only one participant per department.\n"
            "2. Problem will be given on the spot.\n"
            "3. Participants can use either C or Java for solving the problem.\n"
            "4. Time duration is one hour."
        ),
        "venue": "IT Programming Lab I",
        "prelims_venue": "",
        "prelims_timing": "",
        "timing": "10:15 AM – 11:30 AM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 1,
    },
    {
        "slug": "software-debugging",
        "name": "Software Debugging",
        "max_participants": 1,
        "requires_ppt": 0,
        "has_prelims": 0,
        "rules": (
            "1. One participant per Department.\n"
            "2. C and Java Language program will be given to the participant with bugs.\n"
            "3. The participant should correct the errors without removing any lines.\n"
            "4. Time duration is one hour."
        ),
        "venue": "IT Programming Lab II",
        "prelims_venue": "",
        "prelims_timing": "",
        "timing": "10:15 AM – 11:30 AM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 2,
    },
    {
        "slug": "quiz",
        "name": "Quiz",
        "max_participants": 2,
        "requires_ppt": 0,
        "has_prelims": 1,
        "rules": (
            "1. Two Participants per Department.\n"
            "2. Online preliminary test will be conducted.\n"
            "3. The top five teams of the preliminary test will be selected for the finals on stage."
        ),
        "venue": "IT Seminar Hall",
        "prelims_venue": "",
        "prelims_timing": "10:00 AM – 10:30 AM",
        "timing": "11:30 AM – 12:45 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 3,
    },
    {
        "slug": "word-hunt",
        "name": "Word Hunt",
        "max_participants": 2,
        "requires_ppt": 0,
        "has_prelims": 1,
        "rules": (
            "1. Two Participants per Department.\n"
            "2. Preliminary test will be conducted.\n"
            "3. The top five teams of the preliminary test will be selected for the finals on stage."
        ),
        "venue": "Conference Room – IT Block",
        "prelims_venue": "",
        "prelims_timing": "11:00 AM – 11:30 AM",
        "timing": "01:30 PM – 02:30 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 4,
    },
    {
        "slug": "treasure-hunt",
        "name": "Treasure Hunt",
        "max_participants": 2,
        "requires_ppt": 0,
        "has_prelims": 0,
        "rules": (
            "1. Two Participants per Department.\n"
            "2. Participants are advised to prepare topics in C, C++, Java, Python, Operating Systems, Machine Learning, Data Structures, and Cryptography.\n"
            "3. This is an on-system treasure hunt conducted in the computer lab, not an outdoor physical hunt.\n"
            "4. Evaluation will be based on both time and accuracy.\n"
            "5. If your answer to the first question does not match the stored result, you cannot move on to the next question.\n"
            "6. Time Limit is 60 Minutes.\n"
            "7. Tools Allowed: pen and paper only (No Compilers, calculators or phones).\n"
            "8. Chain Rule: Each Stage uses the exact number (N1 to N6) produced by the previous stage."
        ),
        "venue": "College Main Quadrangle",
        "prelims_venue": "",
        "prelims_timing": "",
        "timing": "02:30 PM – 03:30 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 5,
    },
    {
        "slug": "paper-presentation",
        "name": "Paper Presentation",
        "max_participants": 2,
        "requires_ppt": 1,
        "has_prelims": 0,
        "rules": (
            "1. Two Participants per Department.\n"
            "2. Full paper should reach us on or before 5th January 2027.\n"
            "3. Duration for presentation is 8 minutes and for question answering 2 minutes."
        ),
        "venue": "Main Auditorium",
        "prelims_venue": "",
        "prelims_timing": "",
        "timing": "10:30 AM – 12:30 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 6,
    },
    {
        "slug": "as-you-like-it",
        "name": "As You Like It",
        "max_participants": 5,
        "requires_ppt": 0,
        "has_prelims": 0,
        "rules": (
            "1. Five Participants per Department.\n"
            "2. Time limit is 5 minutes for each team.\n"
            "3. It must not contain anything that is offensive, or disrespectful to any group.\n"
            "4. Participants are not allowed to use fire or any kind of breakable things and sharp material on the stage."
        ),
        "venue": "Main Auditorium",
        "prelims_venue": "",
        "prelims_timing": "",
        "timing": "02:30 PM – 03:45 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 7,
    },
]

DEFAULT_SETTINGS = {
    "overall_rules": (
        "1. Students from B.Sc(CS), B.C.A, and B.Sc(IT) disciplines are eligible to participate in these events.\n"
        "2. One team per department and a team of Maximum 15 participants are allowed.\n"
        "3. A College may allow more than one team from different departments.\n"
        "4. Registration fee per student is Rs. 236/-.\n"
        "5. Participants must bring their bonafide certificate duly signed by the HOD.\n"
        "6. Students are expected to wear their ID card at all times.\n"
        "7. Lunch will be provided.\n"
        "8. Only one-time online registration is permitted per team through this portal using a valid Coordinator / Team Leader email address on or before 4th Jan 2027.\n"
        "9. Vulgarities in any form will lead to disqualification of the entire team.\n"
        "10. In all the competitions, the Judge's decision will be final.\n"
        "11. Spot registration is not permitted.\n"
        "12. The Overall championship will be determined strictly on the basis of technical events only. (Excluding 'As You Like It')"
    ),
    "payment_instructions": (
        "Registration Fee: ₹236 per participant (inclusive of all taxes; each participant is allowed in only one event).\n"
        "UPI ID: vhnsnit.eyis27@okaxis (Update in Admin Panel)\n"
        "Account Name: Head, Department of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College\n"
        "Please complete the UPI/Bank transfer for the calculated total amount and upload a clear screenshot or PDF receipt that clearly shows the UPI Reference Number, Transaction ID, Paid Amount, and Payment Status."
    ),
    "event_date": "7th January, 2027",
    "valedictory_timing": "",
    "valedictory_venue": "",
    "whatsapp_group_link": "",
    "payment_upi_id": "",
    "payment_payee_name": "VHNSN College (IT Dept)",
    "payment_upi_mc": "",
    "mail_transport": "smtp",
    "mail_api_key": "",
    "mail_webhook_url": "",
    "mail_webhook_secret": "",
    "smtp_host": "",
    "smtp_port": "",
    "smtp_username": "",
    "smtp_password": "",
    "smtp_from_name": "",
    "smtp_use_tls": "true",
    "feedback_enabled": "false",
    "event_title": "EYIS-2k'27",
    "eyis_ended": "false",
    "eyis_ended_at": "",
    "overall_winner_team_id": "",
    "overall_runner_team_id": "",
    "team_login_disabled": "false",
}


def _ssl_kwargs():
    if Config.MYSQL_SSL_CA:
        return {"ssl": {"ca": Config.MYSQL_SSL_CA}}
    if Config.MYSQL_USE_SSL and not Config.MYSQL_SSL_DISABLED:
        return {"ssl": {}}
    return {}


def get_server_connection():
    kwargs = {
        "host": Config.MYSQL_HOST,
        "port": Config.MYSQL_PORT,
        "user": Config.MYSQL_USER,
        "password": Config.MYSQL_PASSWORD,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": True,
    }
    kwargs.update(_ssl_kwargs())
    return pymysql.connect(**kwargs)


def get_connection(autocommit=False):
    kwargs = {
        "host": Config.MYSQL_HOST,
        "port": Config.MYSQL_PORT,
        "user": Config.MYSQL_USER,
        "password": Config.MYSQL_PASSWORD,
        "database": Config.MYSQL_DB,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": autocommit,
    }
    kwargs.update(_ssl_kwargs())
    return pymysql.connect(**kwargs)


def ensure_database_and_tables():
    """Creates database, tables, and seeds default records if missing."""
    srv_conn = get_server_connection()
    try:
        with srv_conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{Config.MYSQL_DB}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        srv_conn.close()

    conn = get_connection(autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `colleges` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `name` VARCHAR(255) NOT NULL UNIQUE,
                  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `departments` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `college_id` INT NOT NULL,
                  `name` VARCHAR(255) NOT NULL,
                  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  UNIQUE KEY `uq_college_dept` (`college_id`, `name`),
                  CONSTRAINT `fk_dept_college` FOREIGN KEY (`college_id`)
                    REFERENCES `colleges`(`id`) ON DELETE CASCADE
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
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
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
                SELECT COLUMN_NAME
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'events'
                """,
                (Config.MYSQL_DB,),
            )
            event_cols = {r["COLUMN_NAME"] for r in cur.fetchall()}
            if "has_prelims" not in event_cols:
                cur.execute(
                    "ALTER TABLE `events` ADD COLUMN `has_prelims` TINYINT(1) NOT NULL DEFAULT 0 AFTER `requires_ppt`"
                )
            if "prelims_venue" not in event_cols:
                cur.execute(
                    "ALTER TABLE `events` ADD COLUMN `prelims_venue` VARCHAR(200) NOT NULL DEFAULT '' AFTER `venue`"
                )
            if "prelims_timing" not in event_cols:
                cur.execute(
                    "ALTER TABLE `events` ADD COLUMN `prelims_timing` VARCHAR(120) NOT NULL DEFAULT '' AFTER `prelims_venue`"
                )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `settings` (
                  `setting_key` VARCHAR(100) PRIMARY KEY,
                  `setting_value` TEXT NOT NULL,
                  `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `teams` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `lot_number` INT NULL UNIQUE,
                  `verification_status` VARCHAR(24) NOT NULL DEFAULT 'PENDING',
                  `verified_at` TIMESTAMP NULL,
                  `rejection_reason` VARCHAR(255) NULL,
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
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            # Safe idempotent migration for existing databases
            cur.execute(
                """
                SELECT COLUMN_NAME, IS_NULLABLE
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'teams'
                """,
                (Config.MYSQL_DB,),
            )
            team_cols = {r["COLUMN_NAME"]: r for r in cur.fetchall()}
            if "lot_number" in team_cols and team_cols["lot_number"]["IS_NULLABLE"] == "NO":
                cur.execute("ALTER TABLE `teams` MODIFY COLUMN `lot_number` INT NULL")
            if "verification_status" not in team_cols:
                cur.execute(
                    "ALTER TABLE `teams` ADD COLUMN `verification_status` VARCHAR(24) NOT NULL DEFAULT 'PENDING' AFTER `lot_number`"
                )
                cur.execute(
                    "UPDATE `teams` SET `verification_status` = 'APPROVED' WHERE `lot_number` IS NOT NULL"
                )
            if "verified_at" not in team_cols:
                cur.execute(
                    "ALTER TABLE `teams` ADD COLUMN `verified_at` TIMESTAMP NULL AFTER `verification_status`"
                )
            if "rejection_reason" not in team_cols:
                cur.execute(
                    "ALTER TABLE `teams` ADD COLUMN `rejection_reason` VARCHAR(255) NULL AFTER `verified_at`"
                )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `event_registrations` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `team_id` INT NOT NULL,
                  `event_id` INT NOT NULL,
                  `participant_name` VARCHAR(150) NOT NULL,
                  `slot_index` INT NOT NULL DEFAULT 1,
                  `winner_rank` TINYINT NULL,
                  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  UNIQUE KEY `uq_team_event_slot` (`team_id`, `event_id`, `slot_index`),
                  CONSTRAINT `fk_er_team` FOREIGN KEY (`team_id`)
                    REFERENCES `teams`(`id`) ON DELETE CASCADE,
                  CONSTRAINT `fk_er_event` FOREIGN KEY (`event_id`)
                    REFERENCES `events`(`id`) ON DELETE CASCADE
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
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
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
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
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `general_feedback` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `team_id` INT NOT NULL UNIQUE,
                  `rating` TINYINT NOT NULL,
                  `feedback_text` TEXT NOT NULL,
                  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  CONSTRAINT `fk_gfb_team` FOREIGN KEY (`team_id`)
                    REFERENCES `teams`(`id`) ON DELETE CASCADE
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `certificate_templates` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `category` VARCHAR(24) NOT NULL,
                  `version_number` INT NOT NULL DEFAULT 1,
                  `template_name` VARCHAR(180) NOT NULL,
                  `template_type` VARCHAR(24) NOT NULL DEFAULT 'builtin',
                  `file_path` VARCHAR(500) NULL,
                  `original_filename` VARCHAR(255) NULL,
                  `page_width` DOUBLE NOT NULL DEFAULT 841.89,
                  `page_height` DOUBLE NOT NULL DEFAULT 595.27,
                  `layout_json` TEXT NOT NULL,
                  `eyis_title_snapshot` VARCHAR(150) NOT NULL DEFAULT '',
                  `is_active` TINYINT(1) NOT NULL DEFAULT 0,
                  `notes` VARCHAR(255) NULL,
                  `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  KEY `idx_cert_tpl_cat_active` (`category`, `is_active`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )

            # Seed built-in certificate template v1 per category if missing
            for cat in CERT_TEMPLATE_CATEGORIES:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM certificate_templates WHERE category = %s",
                    (cat,),
                )
                if cur.fetchone()["cnt"] == 0:
                    cur.execute(
                        """
                        INSERT INTO certificate_templates (
                          category, version_number, template_name, template_type,
                          file_path, original_filename, page_width, page_height,
                          layout_json, eyis_title_snapshot, is_active, notes
                        ) VALUES (%s, 1, %s, 'builtin', NULL, NULL, 841.89, 595.27, %s, %s, 1, %s)
                        """,
                        (
                            cat,
                            "Default Built-in EYIS Design",
                            json.dumps(default_cert_layout_dict(cat)),
                            DEFAULT_SETTINGS["event_title"],
                            "Initial built-in certificate layout",
                        ),
                    )

            # Seed colleges if empty
            cur.execute("SELECT COUNT(*) AS cnt FROM colleges")
            if cur.fetchone()["cnt"] == 0:
                for col_name in DEFAULT_COLLEGES:
                    cur.execute("INSERT INTO colleges (name) VALUES (%s)", (col_name,))
                    col_id = cur.lastrowid
                    for dept_name in DEFAULT_DEPARTMENTS:
                        cur.execute(
                            "INSERT INTO departments (college_id, name) VALUES (%s, %s)",
                            (col_id, dept_name),
                        )

            # Seed events if empty
            cur.execute("SELECT COUNT(*) AS cnt FROM events")
            if cur.fetchone()["cnt"] == 0:
                for ev in DEFAULT_EVENTS:
                    cur.execute(
                        """
                        INSERT INTO events (
                          slug, name, max_participants, requires_ppt, has_prelims, rules,
                          venue, prelims_venue, prelims_timing, timing, coordinator_name, coordinator_phone, display_order
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            ev["slug"],
                            ev["name"],
                            ev["max_participants"],
                            ev["requires_ppt"],
                            ev["has_prelims"],
                            ev["rules"],
                            ev["venue"],
                            ev.get("prelims_venue", ""),
                            ev["prelims_timing"],
                            ev["timing"],
                            ev["coordinator_name"],
                            ev["coordinator_phone"],
                            ev["display_order"],
                        ),
                    )

            # Seed settings if missing
            for k, v in DEFAULT_SETTINGS.items():
                cur.execute(
                    "INSERT IGNORE INTO settings (setting_key, setting_value) VALUES (%s, %s)",
                    (k, v),
                )

            # Update unmodified default rules & UPI placeholder
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(setting_value, 'vhnsnit.ice26@okaxis', 'vhnsnit.eyis27@okaxis')
                WHERE setting_key = 'payment_instructions' AND setting_value LIKE '%vhnsnit.ice26@okaxis%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(
                    REPLACE(setting_value, 'vhnsnit.eyis26@okaxis', 'vhnsnit.eyis27@okaxis'),
                    '₹300',
                    '₹236'
                )
                WHERE setting_key = 'payment_instructions'
                  AND (setting_value LIKE '%vhnsnit.eyis26@okaxis%' OR setting_value LIKE '%₹300%')
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(setting_value, '₹300', '₹236')
                WHERE setting_key = 'overall_rules' AND setting_value LIKE '%₹300%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(setting_value, '2026', '2027')
                WHERE setting_key = 'event_date' AND setting_value LIKE '%2026%'
                """
            )
            cur.execute(
                """
                DELETE FROM departments
                WHERE name IN ('M.Sc. Information Technology', 'M.Sc. Computer Science')
                """
            )
            cur.execute(
                """
                UPDATE events
                SET rules = REPLACE(rules, '(.ppt or .pptx)', '(.ppt, .pptx, or .pdf)')
                WHERE slug = 'paper-presentation' AND rules LIKE '%(.ppt or .pptx)%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(setting_value, '(.ppt / .pptx)', '(.ppt, .pptx, or .pdf)')
                WHERE setting_key = 'overall_rules' AND setting_value LIKE '%(.ppt / .pptx)%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(
                    setting_value,
                    'Each participant is required to pay a registration fee of ₹236 (a student participating in multiple events pays ₹236 once).',
                    'Each participant is permitted to participate in only ONE event, with a registration fee of ₹236 per participant.'
                )
                WHERE setting_key = 'overall_rules'
                  AND setting_value LIKE '%a student participating in multiple events pays ₹236 once%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(
                    setting_value,
                    'Registration Fee: ₹236 per unique participant.',
                    'Registration Fee: ₹236 per participant (inclusive of all taxes; each participant is allowed in only one event).'
                )
                WHERE setting_key = 'payment_instructions'
                  AND setting_value LIKE '%Registration Fee: ₹236 per unique participant.%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(
                    setting_value,
                    'Registration Fee: ₹236 per participant (each participant is allowed in only one event).',
                    'Registration Fee: ₹236 per participant (inclusive of all taxes; each participant is allowed in only one event).'
                )
                WHERE setting_key = 'payment_instructions'
                  AND setting_value LIKE '%Registration Fee: ₹236 per participant (each participant is allowed in only one event).%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(
                    setting_value,
                    'a registration fee of ₹236 per participant.',
                    'a registration fee of ₹236 per participant (inclusive of all taxes).'
                )
                WHERE setting_key = 'overall_rules'
                  AND setting_value LIKE '%a registration fee of ₹236 per participant.%'
                  AND setting_value NOT LIKE '%inclusive of all taxes%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(setting_value, 'using a valid Team Leader email address.', 'using a valid Coordinator / Team Leader email address.')
                WHERE setting_key = 'overall_rules'
                  AND setting_value LIKE '%using a valid Team Leader email address.%'
                """
            )
            cur.execute(
                """
                UPDATE settings
                SET setting_value = REPLACE(
                    REPLACE(
                        setting_value,
                        'Head, Dept. of IT, VHNSN College',
                        'Head, Department of Information Technology, Virudhunagar Hindu Nadars'' Senthikumara Nadar College'
                    ),
                    'Head, Dept. of IT, Virudhunagar Hindu Nadars'' Senthikumara Nadar College',
                    'Head, Department of Information Technology, Virudhunagar Hindu Nadars'' Senthikumara Nadar College'
                )
                WHERE setting_key = 'payment_instructions'
                  AND setting_value LIKE '%Dept. of IT%'
                """
            )
            # Rename Connections -> Word Hunt cleanly
            cur.execute("SELECT id FROM events WHERE LOWER(name) = 'word hunt' LIMIT 1")
            if not cur.fetchone():
                cur.execute(
                    """
                    UPDATE events
                    SET name = 'Word Hunt',
                        slug = 'word-hunt',
                        rules = REPLACE(
                            rules,
                            'Visual and clue-based rounds connecting technical and general concepts.',
                            'Mixed word-puzzle, clue-based, and vocabulary rounds covering technical and general concepts.'
                        )
                    WHERE slug = 'connections' OR LOWER(name) = 'connections'
                    """
                )

            # One-time migration to apply updated EYIS-2k'27 general & event-wise rules
            cur.execute(
                "SELECT setting_value FROM settings WHERE setting_key = 'rules_schema_version'"
            )
            ver_row = cur.fetchone()
            if not ver_row or ver_row["setting_value"] != "eyis-2k27-v2":
                for ev in DEFAULT_EVENTS:
                    cur.execute(
                        """
                        UPDATE events
                        SET max_participants = %s,
                            rules = %s
                        WHERE slug = %s
                        """,
                        (ev["max_participants"], ev["rules"], ev["slug"]),
                    )
                cur.execute(
                    """
                    INSERT INTO settings (setting_key, setting_value)
                    VALUES ('overall_rules', %s)
                    ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                    """,
                    (DEFAULT_SETTINGS["overall_rules"],),
                )
                cur.execute(
                    """
                    INSERT INTO settings (setting_key, setting_value)
                    VALUES ('rules_schema_version', 'eyis-2k27-v2')
                    ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                    """
                )

            # One-time migration to set the official competition date on certificates
            cur.execute(
                "SELECT setting_value FROM settings WHERE setting_key = 'cert_date_version'"
            )
            date_ver_row = cur.fetchone()
            if not date_ver_row or date_ver_row["setting_value"] != "eyis-2k27-jan7":
                cur.execute(
                    """
                    INSERT INTO settings (setting_key, setting_value)
                    VALUES ('event_date', %s)
                    ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                    """,
                    (DEFAULT_SETTINGS["event_date"],),
                )
                cur.execute(
                    """
                    INSERT INTO settings (setting_key, setting_value)
                    VALUES ('cert_date_version', 'eyis-2k27-jan7')
                    ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                    """
                )

            # One-time migration to enable prelims timings for Quiz & Word Hunt
            cur.execute(
                "SELECT setting_value FROM settings WHERE setting_key = 'prelims_schema_version'"
            )
            prelims_ver_row = cur.fetchone()
            if not prelims_ver_row or prelims_ver_row["setting_value"] != "eyis-2k27-prelims-v1":
                for slug_name, default_pt in (
                    ("quiz", "10:00 AM – 10:30 AM"),
                    ("word-hunt", "11:00 AM – 11:30 AM"),
                ):
                    cur.execute(
                        """
                        UPDATE events
                        SET has_prelims = 1,
                            prelims_timing = CASE WHEN TRIM(prelims_timing) = '' THEN %s ELSE prelims_timing END
                        WHERE slug = %s
                        """,
                        (default_pt, slug_name),
                    )
                cur.execute(
                    """
                    INSERT INTO settings (setting_key, setting_value)
                    VALUES ('prelims_schema_version', 'eyis-2k27-prelims-v1')
                    ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                    """
                )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_settings_dict(conn=None):
    close_conn = False
    if conn is None:
        conn = get_connection(autocommit=True)
        close_conn = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT setting_key, setting_value FROM settings")
            rows = cur.fetchall()
            return {row["setting_key"]: row["setting_value"] for row in rows}
    finally:
        if close_conn:
            conn.close()
