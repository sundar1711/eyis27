import pymysql
from pymysql.cursors import DictCursor
from config import Config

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
        "rules": (
            "1. Individual event (1 participant per team).\n"
            "2. Languages permitted: C, C++, Python, or Java.\n"
            "3. Problem statements will be provided on the spot.\n"
            "4. Internet access and external devices are strictly prohibited.\n"
            "5. Judges' decision will be final."
        ),
        "venue": "IT Programming Lab I",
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
        "rules": (
            "1. Individual event (1 participant per team).\n"
            "2. Participants must identify and fix syntax, logical, and runtime errors.\n"
            "3. Preliminary written round followed by a practical debugging round.\n"
            "4. Time limit will be strictly enforced.\n"
            "5. Judges' decision will be final."
        ),
        "venue": "IT Programming Lab II",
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
        "rules": (
            "1. Maximum of 2 participants per team.\n"
            "2. Questions will cover Computer Science, IT trends, and General Tech.\n"
            "3. Preliminary written round; top 6 teams qualify for the stage finals.\n"
            "4. Electronic gadgets are not permitted inside the hall.\n"
            "5. Quizmaster's decision will be final."
        ),
        "venue": "IT Seminar Hall",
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
        "rules": (
            "1. Maximum of 2 participants per team.\n"
            "2. Mixed word-puzzle, clue-based, and vocabulary rounds covering technical and general concepts.\n"
            "3. Preliminary round followed by buzzer/stage finals.\n"
            "4. Prompting from the audience will lead to disqualification.\n"
            "5. Judges' decision will be final."
        ),
        "venue": "Conference Room – IT Block",
        "timing": "01:30 PM – 02:30 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 4,
    },
    {
        "slug": "treasure-hunt",
        "name": "Treasure Hunt",
        "max_participants": 3,
        "requires_ppt": 0,
        "rules": (
            "1. Maximum of 3 participants per team.\n"
            "2. Teams must decode sequential clues across the campus.\n"
            "3. Damaging campus property or interfering with other teams is prohibited.\n"
            "4. All team members must remain together during clue verification.\n"
            "5. First team to reach the final treasure wins."
        ),
        "venue": "College Main Quadrangle",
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
        "rules": (
            "1. Maximum of 2 participants per team.\n"
            "2. Teams must upload their presentation (.ppt, .pptx, or .pdf) during registration.\n"
            "3. Topics may cover AI, Cybersecurity, Cloud Computing, IoT, or Emerging IT.\n"
            "4. Presentation duration: 7 minutes + 3 minutes Q&A.\n"
            "5. Judges' decision will be final."
        ),
        "venue": "Main Auditorium",
        "timing": "10:30 AM – 12:30 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 6,
    },
    {
        "slug": "as-you-like-it",
        "name": "As You Like It",
        "max_participants": 4,
        "requires_ppt": 0,
        "rules": (
            "1. Maximum of 4 participants per team.\n"
            "2. Creative tech-themed performance (skit, mime, ad-zap, or variety act).\n"
            "3. Maximum stage time: 5 minutes.\n"
            "4. Content must remain respectful and college-appropriate.\n"
            "5. Judges' decision will be final."
        ),
        "venue": "Main Auditorium",
        "timing": "02:30 PM – 03:45 PM",
        "coordinator_name": "",
        "coordinator_phone": "",
        "display_order": 7,
    },
]

DEFAULT_SETTINGS = {
    "overall_rules": (
        "1. Only one-time online registration is permitted per college team using a valid Coordinator / Team Leader email address.\n"
        "2. Each participant is permitted to participate in only ONE event, with a registration fee of ₹236 per participant (inclusive of all taxes).\n"
        "3. All participants must carry their valid college ID card and the assigned Lot Number on the day of the symposium.\n"
        "4. Teams are not required to participate in all events; you may register for one or more events of your choice.\n"
        "5. For Paper Presentation, uploading the presentation file (.ppt, .pptx, or .pdf) during registration is mandatory.\n"
        "6. Participants must report at their respective event venues at least 15 minutes before the scheduled timing.\n"
        "7. Formal dress code and strict discipline must be maintained inside the campus.\n"
        "8. The decision of the judges and event coordinators will be final and binding."
    ),
    "payment_instructions": (
        "Registration Fee: ₹236 per participant (inclusive of all taxes; each participant is allowed in only one event).\n"
        "UPI ID: vhnsnit.eyis27@okaxis (Update in Admin Panel)\n"
        "Account Name: Head, Department of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College\n"
        "Please complete the UPI/Bank transfer for the calculated total amount and upload a clear screenshot or PDF receipt that clearly shows the UPI Reference Number, Transaction ID, Paid Amount, and Payment Status."
    ),
    "event_date": "March 2027",
    "whatsapp_group_link": "",
    "smtp_host": "",
    "smtp_port": "",
    "smtp_username": "",
    "smtp_password": "",
    "smtp_from_name": "",
    "smtp_use_tls": "true",
    "feedback_enabled": "false",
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
                  `rules` TEXT NOT NULL,
                  `venue` VARCHAR(200) NOT NULL DEFAULT '',
                  `timing` VARCHAR(120) NOT NULL DEFAULT '',
                  `coordinator_name` VARCHAR(150) NOT NULL DEFAULT '',
                  `coordinator_phone` VARCHAR(40) NOT NULL DEFAULT '',
                  `display_order` INT NOT NULL DEFAULT 0
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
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
                          slug, name, max_participants, requires_ppt, rules,
                          venue, timing, coordinator_name, coordinator_phone, display_order
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            ev["slug"],
                            ev["name"],
                            ev["max_participants"],
                            ev["requires_ppt"],
                            ev["rules"],
                            ev["venue"],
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
