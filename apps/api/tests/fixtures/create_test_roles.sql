-- Disposable integration-test roles only; apply solely to a fresh test cluster.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_test_api') THEN
    CREATE ROLE trade_x_test_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_test_migrator') THEN
    CREATE ROLE trade_x_test_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trade_x_test_api_privileged') THEN
    CREATE ROLE trade_x_test_api_privileged LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
END
$$;
GRANT trade_x_app_runtime TO trade_x_test_api
  WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;
GRANT trade_x_app_migrator TO trade_x_test_migrator
  WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;
GRANT trade_x_app_runtime TO trade_x_test_api_privileged
  WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;
GRANT trade_x_app_migrator TO trade_x_test_api_privileged
  WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;
