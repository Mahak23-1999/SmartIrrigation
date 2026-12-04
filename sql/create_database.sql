-- Run once as a MySQL administrator (for example: mysql -u root -p < sql/create_database.sql)
-- CHANGE THE PASSWORD below, then put the same value in your .env file (MYSQL_PASSWORD).

CREATE DATABASE IF NOT EXISTS smart_irrigation
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'smart_irrigation'@'localhost' IDENTIFIED BY 'SmartFarm';
GRANT ALL PRIVILEGES ON smart_irrigation.* TO 'smart_irrigation'@'localhost';
FLUSH PRIVILEGES;

-- Afterwards the tables are created automatically on first start, or manually with:
--   mysql -u smart_irrigation -p smart_irrigation < sql/schema.sql
