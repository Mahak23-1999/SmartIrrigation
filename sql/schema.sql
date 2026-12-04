-- Smart Irrigation & Crop Management - MySQL 8 / MariaDB 10.5+ schema
-- Idempotent: safe to run repeatedly (CREATE TABLE IF NOT EXISTS, INSERT IGNORE).
-- Create the database and a dedicated user first (see sql/create_database.sql).
-- Do not put semicolons inside comments or string literals: the app splits this file on semicolons.

-- ---------------------------------------------------------------- users
CREATE TABLE IF NOT EXISTS users (
    id              INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    name            VARCHAR(60)  NOT NULL,
    identifier      VARCHAR(254) NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    role            ENUM('user','moderator','admin') NOT NULL DEFAULT 'user',
    is_active       TINYINT(1)   NOT NULL DEFAULT 1,
    village         VARCHAR(80)  NULL,
    district        VARCHAR(80)  NULL,
    state           VARCHAR(80)  NULL,
    experience_years SMALLINT UNSIGNED NULL,
    bio             VARCHAR(600) NULL,
    avatar_path     VARCHAR(255) NULL,
    created_at      DATETIME     NOT NULL,
    UNIQUE KEY uq_users_identifier (identifier),
    KEY ix_users_state_district (state, district)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS categories (
    id         SMALLINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    slug       VARCHAR(40) NOT NULL,
    name       VARCHAR(80) NOT NULL,
    icon       VARCHAR(40) NOT NULL DEFAULT 'sprout',
    sort_order SMALLINT NOT NULL DEFAULT 0,
    UNIQUE KEY uq_categories_slug (slug)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS user_crops (
    id      INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id INT UNSIGNED NOT NULL,
    crop    VARCHAR(60)  NOT NULL,
    UNIQUE KEY uq_user_crop (user_id, crop),
    CONSTRAINT fk_user_crops_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS user_expertise (
    user_id     INT UNSIGNED NOT NULL,
    category_id SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (user_id, category_id),
    CONSTRAINT fk_expertise_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_expertise_category FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------- irrigation / IoT
CREATE TABLE IF NOT EXISTS sensor_readings (
    id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    ts            DATETIME NOT NULL,
    device_id     VARCHAR(40) NOT NULL,
    moisture_raw  SMALLINT UNSIGNED NOT NULL,
    moisture_pct  DECIMAL(5,1) NOT NULL,
    pump_on       TINYINT(1) NOT NULL DEFAULT 0,
    temperature   FLOAT NULL,
    humidity      FLOAT NULL,
    is_simulated  TINYINT(1) NOT NULL DEFAULT 0,
    KEY ix_readings_ts (ts),
    KEY ix_readings_device_ts (device_id, ts)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS events (
    id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    ts      DATETIME NOT NULL,
    kind    VARCHAR(20) NOT NULL,
    message VARCHAR(255) NOT NULL,
    KEY ix_events_ts (ts)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS irrigation_settings (
    setting_key   VARCHAR(40) NOT NULL PRIMARY KEY,
    setting_value VARCHAR(255) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS pump_commands (
    id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    ts           DATETIME NOT NULL,
    command      ENUM('on','off') NOT NULL,
    source       ENUM('manual','safety') NOT NULL DEFAULT 'manual',
    requested_by INT UNSIGNED NULL,
    status       ENUM('pending','delivered','expired') NOT NULL DEFAULT 'pending',
    expires_at   DATETIME NOT NULL,
    delivered_at DATETIME NULL,
    KEY ix_commands_status (status, id),
    CONSTRAINT fk_commands_user FOREIGN KEY (requested_by) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------- crop recommendation / soil reports
CREATE TABLE IF NOT EXISTS crop_recommendations (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id     INT UNSIGNED NOT NULL,
    ts          DATETIME NOT NULL,
    n_value     FLOAT NOT NULL,
    p_value     FLOAT NOT NULL,
    k_value     FLOAT NOT NULL,
    ph          FLOAT NOT NULL,
    temperature FLOAT NOT NULL,
    humidity    FLOAT NOT NULL,
    rainfall    FLOAT NOT NULL,
    top_crop    VARCHAR(60) NOT NULL,
    score       SMALLINT NOT NULL,
    engine      VARCHAR(20) NOT NULL,
    KEY ix_croprec_user (user_id, ts),
    CONSTRAINT fk_croprec_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS soil_reports (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id     INT UNSIGNED NOT NULL,
    created_at  DATETIME NOT NULL,
    source      ENUM('manual','upload') NOT NULL DEFAULT 'manual',
    source_file VARCHAR(255) NULL,
    n_value     FLOAT NOT NULL,
    p_value     FLOAT NOT NULL,
    k_value     FLOAT NOT NULL,
    ph          FLOAT NOT NULL,
    temperature FLOAT NOT NULL,
    humidity    FLOAT NOT NULL,
    rainfall    FLOAT NOT NULL,
    KEY ix_soilreports_user (user_id, created_at),
    CONSTRAINT fk_soilreports_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS soil_analyses (
    id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    report_id  BIGINT UNSIGNED NOT NULL,
    user_id    INT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL,
    top_crop   VARCHAR(60) NOT NULL,
    summary    VARCHAR(500) NOT NULL,
    level      VARCHAR(10) NOT NULL,
    KEY ix_analyses_user (user_id, created_at),
    CONSTRAINT fk_analyses_report FOREIGN KEY (report_id) REFERENCES soil_reports(id) ON DELETE CASCADE,
    CONSTRAINT fk_analyses_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------- community
CREATE TABLE IF NOT EXISTS posts (
    id               INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id          INT UNSIGNED NOT NULL,
    category_id      SMALLINT UNSIGNED NOT NULL,
    title            VARCHAR(160) NOT NULL,
    body             TEXT NOT NULL,
    crop             VARCHAR(60) NOT NULL,
    village          VARCHAR(80) NULL,
    district         VARCHAR(80) NULL,
    state            VARCHAR(80) NULL,
    growth_stage     VARCHAR(60) NULL,
    started_on       DATE NULL,
    status           ENUM('open','solved') NOT NULL DEFAULT 'open',
    view_count       INT UNSIGNED NOT NULL DEFAULT 0,
    is_hidden        TINYINT(1) NOT NULL DEFAULT 0,
    deleted_at       DATETIME NULL,
    last_activity_at DATETIME NOT NULL,
    created_at       DATETIME NOT NULL,
    updated_at       DATETIME NOT NULL,
    KEY ix_posts_activity (last_activity_at),
    KEY ix_posts_crop (crop),
    KEY ix_posts_category (category_id),
    KEY ix_posts_location (state, district),
    KEY ix_posts_user (user_id, created_at),
    CONSTRAINT fk_posts_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_posts_category FOREIGN KEY (category_id) REFERENCES categories(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS post_images (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    post_id    INT UNSIGNED NOT NULL,
    filename   VARCHAR(120) NOT NULL,
    position   TINYINT UNSIGNED NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL,
    KEY ix_post_images_post (post_id, position),
    CONSTRAINT fk_post_images_post FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS answers (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    post_id       INT UNSIGNED NOT NULL,
    user_id       INT UNSIGNED NOT NULL,
    parent_id     INT UNSIGNED NULL,
    reply_to_user_id INT UNSIGNED NULL,
    body          TEXT NOT NULL,
    is_hidden     TINYINT(1) NOT NULL DEFAULT 0,
    is_deleted    TINYINT(1) NOT NULL DEFAULT 0,
    created_at    DATETIME NOT NULL,
    updated_at    DATETIME NOT NULL,
    KEY ix_answers_post (post_id, parent_id, created_at),
    KEY ix_answers_user (user_id, created_at),
    CONSTRAINT fk_answers_post FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE,
    CONSTRAINT fk_answers_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_answers_parent FOREIGN KEY (parent_id) REFERENCES answers(id) ON DELETE CASCADE,
    CONSTRAINT fk_answers_reply_user FOREIGN KEY (reply_to_user_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS answer_votes (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    answer_id  INT UNSIGNED NOT NULL,
    user_id    INT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL,
    UNIQUE KEY uq_vote_once (answer_id, user_id),
    KEY ix_votes_created (created_at),
    CONSTRAINT fk_votes_answer FOREIGN KEY (answer_id) REFERENCES answers(id) ON DELETE CASCADE,
    CONSTRAINT fk_votes_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS accepted_solutions (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    post_id     INT UNSIGNED NOT NULL,
    answer_id   INT UNSIGNED NOT NULL,
    accepted_by INT UNSIGNED NOT NULL,
    accepted_at DATETIME NOT NULL,
    UNIQUE KEY uq_accepted_post (post_id),
    UNIQUE KEY uq_accepted_answer (answer_id),
    KEY ix_accepted_at (accepted_at),
    CONSTRAINT fk_accepted_post FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE,
    CONSTRAINT fk_accepted_answer FOREIGN KEY (answer_id) REFERENCES answers(id) ON DELETE CASCADE,
    CONSTRAINT fk_accepted_by FOREIGN KEY (accepted_by) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Append-only reputation ledger. Totals are always derived from this table.
CREATE TABLE IF NOT EXISTS reputation_events (
    id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id    INT UNSIGNED NOT NULL,
    actor_id   INT UNSIGNED NOT NULL,
    event_type ENUM('accepted_solution','helpful_answer','helpful_reply') NOT NULL,
    points     SMALLINT NOT NULL,
    note       VARCHAR(40) NULL,
    post_id    INT UNSIGNED NULL,
    answer_id  INT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL,
    UNIQUE KEY uq_rep_once (event_type, answer_id, actor_id),
    KEY ix_rep_user_time (user_id, created_at),
    CONSTRAINT fk_rep_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_rep_actor FOREIGN KEY (actor_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_rep_answer FOREIGN KEY (answer_id) REFERENCES answers(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS farmer_reputation (
    user_id          INT UNSIGNED NOT NULL PRIMARY KEY,
    total_points     INT NOT NULL DEFAULT 0,
    accepted_count   INT NOT NULL DEFAULT 0,
    helpful_count    INT NOT NULL DEFAULT 0,
    answers_count    INT NOT NULL DEFAULT 0,
    farmers_helped   INT NOT NULL DEFAULT 0,
    level            ENUM('bronze','silver','gold','platinum') NOT NULL DEFAULT 'bronze',
    updated_at       DATETIME NOT NULL,
    KEY ix_rep_points (total_points),
    CONSTRAINT fk_farmer_rep_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS leaderboard_records (
    id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    period_type    ENUM('weekly','monthly','all_time') NOT NULL,
    period_key     VARCHAR(12) NOT NULL,
    user_id        INT UNSIGNED NOT NULL,
    rank_pos       INT UNSIGNED NOT NULL,
    points         INT NOT NULL,
    accepted_count INT NOT NULL,
    helpful_count  INT NOT NULL,
    generated_at   DATETIME NOT NULL,
    UNIQUE KEY uq_lb_period_user (period_type, period_key, user_id),
    KEY ix_lb_rank (period_type, period_key, rank_pos),
    CONSTRAINT fk_lb_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS notifications (
    id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id    INT UNSIGNED NOT NULL,
    actor_id   INT UNSIGNED NULL,
    type       VARCHAR(30) NOT NULL,
    post_id    INT UNSIGNED NULL,
    answer_id  INT UNSIGNED NULL,
    message    VARCHAR(255) NOT NULL,
    is_read    TINYINT(1) NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL,
    KEY ix_notif_user (user_id, is_read, created_at),
    CONSTRAINT fk_notif_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_notif_actor FOREIGN KEY (actor_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS content_reports (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    reporter_id INT UNSIGNED NOT NULL,
    target_type ENUM('post','answer') NOT NULL,
    target_id   INT UNSIGNED NOT NULL,
    reason      ENUM('inappropriate','misleading','spam','unsafe_advice','other') NOT NULL,
    details     VARCHAR(500) NULL,
    status      ENUM('open','dismissed','removed') NOT NULL DEFAULT 'open',
    reviewed_by INT UNSIGNED NULL,
    reviewed_at DATETIME NULL,
    created_at  DATETIME NOT NULL,
    UNIQUE KEY uq_report_once (reporter_id, target_type, target_id),
    KEY ix_reports_status (status, created_at),
    CONSTRAINT fk_reports_reporter FOREIGN KEY (reporter_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------- seed data
INSERT IGNORE INTO categories (slug, name, icon, sort_order) VALUES
 ('crop-diseases',   'Crop diseases',               'bug',          1),
 ('pest-attacks',    'Pest attacks',                'bug',          2),
 ('soil-problems',   'Soil problems',               'mountain',     3),
 ('irrigation',      'Irrigation problems',         'droplets',     4),
 ('fertilizer',      'Fertilizer and nutrients',    'flask-conical',5),
 ('weather',         'Weather-related problems',    'cloud-rain',   6),
 ('crop-growth',     'Crop growth issues',          'sprout',       7),
 ('harvest-storage', 'Harvesting and storage',      'warehouse',    8),
 ('other',           'Other farming problems',      'circle-help',  9);

INSERT IGNORE INTO irrigation_settings (setting_key, setting_value) VALUES
 ('dry_threshold', '3500'),
 ('wet_threshold', '3000'),
 ('raw_dry', '4095'),
 ('raw_wet', '1500'),
 ('mode', 'auto'),
 ('max_run_seconds', '300'),
 ('command_ttl_seconds', '120'),
 ('critical_dry_threshold', '3900'),
 ('weather_hold_enabled', '0'),
 ('rain_hold_mm', '5'),
 ('rain_hold_prob', '60'),
 ('rain_hold_hours', '6'),
 ('farm_location', ''),
 ('weather_hold_active', '0');
