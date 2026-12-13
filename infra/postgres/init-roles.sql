-- Provision dedicated non-privileged runtime role (NOBYPASSRLS) separate from migration/owner role.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'taskflow_app') THEN
        CREATE ROLE taskflow_app WITH LOGIN PASSWORD 'taskflow_app_dev_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

GRANT CONNECT ON DATABASE taskflow TO taskflow_app;
GRANT USAGE ON SCHEMA public TO taskflow_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO taskflow_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO taskflow_app;

-- Least-privilege backup role (NOSUPERUSER, NOBYPASSRLS, NOREPLICATION; PG16 backup functions only).
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'taskflow_backup') THEN
        CREATE ROLE taskflow_backup WITH LOGIN PASSWORD 'taskflow_backup_dev_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
    END IF;
END
$$;

GRANT pg_read_all_settings, pg_read_all_stats TO taskflow_backup;
GRANT EXECUTE ON FUNCTION
    pg_catalog.pg_backup_start(text, boolean),
    pg_catalog.pg_backup_stop(boolean),
    pg_catalog.pg_switch_wal()
TO taskflow_backup;
REVOKE ALL ON SCHEMA public FROM taskflow_backup;
