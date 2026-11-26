-- scripts/dev_roles.sql
-- Local development & testing only: provisions login privilege and passwords for application roles.
-- Executed automatically via docker-entrypoint-initdb.d mount in local docker-compose.
-- Production deployments provision passwords out-of-band via Kubernetes Secrets / Terraform.

DO $$
BEGIN
    -- gst_app_user
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_app_user') THEN
        CREATE ROLE gst_app_user WITH LOGIN PASSWORD 'gst_app_dev_password' NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    ELSE
        ALTER ROLE gst_app_user WITH LOGIN PASSWORD 'gst_app_dev_password';
    END IF;

    -- gst_control_plane_user
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_control_plane_user') THEN
        CREATE ROLE gst_control_plane_user WITH LOGIN PASSWORD 'gst_control_plane_dev_password' NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE;
    ELSE
        ALTER ROLE gst_control_plane_user WITH LOGIN PASSWORD 'gst_control_plane_dev_password';
    END IF;

    -- gst_migrator
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_migrator') THEN
        CREATE ROLE gst_migrator WITH LOGIN PASSWORD 'gst_migrator_dev_password' NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE;
    ELSE
        ALTER ROLE gst_migrator WITH LOGIN PASSWORD 'gst_migrator_dev_password';
    END IF;
END $$;
