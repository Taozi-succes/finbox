-- FinBox PostgreSQL 初始化脚本
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

ALTER DATABASE finbox SET timezone TO 'Asia/Shanghai';

-- 创建独立的自动化测试库，避免测试污染开发数据
SELECT 'CREATE DATABASE finbox_test OWNER finbox'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'finbox_test')\gexec

\connect finbox_test
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
ALTER DATABASE finbox_test SET timezone TO 'Asia/Shanghai';
