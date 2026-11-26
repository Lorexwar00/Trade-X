-- Operator-only bootstrap for a brand-new Trade-X database.
-- Never run against a database containing a project schema: inspect first.
-- This script creates capability roles and no login credentials.

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_schema_owner') THEN
    CREATE ROLE trade_x_schema_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_identity_function_owner') THEN
    CREATE ROLE trade_x_identity_function_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_foundation_function_owner') THEN
    CREATE ROLE trade_x_foundation_function_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_app_runtime') THEN
    CREATE ROLE trade_x_app_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_app_migrator') THEN
    CREATE ROLE trade_x_app_migrator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
END
$$;

DO $$
DECLARE unsafe_role text;
BEGIN
  SELECT rolname INTO unsafe_role
  FROM pg_roles
  WHERE rolname IN (
    'trade_x_schema_owner',
    'trade_x_identity_function_owner',
    'trade_x_foundation_function_owner',
    'trade_x_app_runtime',
    'trade_x_app_migrator'
  )
    AND (rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole
         OR rolinherit OR rolreplication OR rolbypassrls)
  LIMIT 1;
  IF unsafe_role IS NOT NULL THEN
    RAISE EXCEPTION 'unsafe pre-existing Trade-X role attributes: %', unsafe_role;
  END IF;
END
$$;

-- The non-login schema owner can switch to narrowly scoped function owners
-- while creating SECURITY DEFINER routines. Runtime logins get no membership.
GRANT trade_x_foundation_function_owner TO trade_x_schema_owner
  WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;
GRANT trade_x_identity_function_owner TO trade_x_schema_owner
  WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;
GRANT trade_x_schema_owner TO trade_x_app_migrator
  WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;

CREATE SCHEMA trade_x AUTHORIZATION trade_x_schema_owner;
REVOKE ALL ON SCHEMA trade_x FROM PUBLIC;
GRANT CREATE ON SCHEMA trade_x TO trade_x_foundation_function_owner,
  trade_x_identity_function_owner;
