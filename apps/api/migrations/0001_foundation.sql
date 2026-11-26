-- Trade-X foundation migration 0001.
-- PREREQUISITES (provisioned by the controlled DB bootstrap, not by this file):
--   * trade_x_schema_owner NOLOGIN NOBYPASSRLS owns schema trade_x and applies
--     this migration via the documented ephemeral migrator / SET ROLE flow.
--   * trade_x_identity_function_owner and trade_x_foundation_function_owner
--     exist as NOLOGIN, NOINHERIT, NOBYPASSRLS roles; neither owns these tables.
--   * trade_x_app_runtime exists and is a non-owner, non-BYPASSRLS caller.
--   * identity owner has only SELECT on app_user/auth_session; foundation owner
--     has explicit SELECT/UPDATE
--     on user_profile, SELECT on account, and EXECUTE on that identity helper.
--   * app_runtime has schema USAGE and EXECUTE only on the three API functions
--     below. PUBLIC has no schema/table/function privileges. No runtime login
--     may SET ROLE to either function owner.
--   * the controlled identity enrollment/test harness inserts an empty
--     user_profile atomically with each app_user principal; no trigger or
--     profile creation is exposed here.
--   * migration runner sets transaction-local trade_x.migration_checksum to
--     the lowercase SHA-256 hex of this exact file before executing it.
-- Migration intentionally fails if these bootstrap roles/helper are absent.
-- It does not create provider flows, principals, accounts, or runtime logins.

SET LOCAL search_path = pg_catalog, trade_x, pg_temp;

CREATE TABLE trade_x.schema_migration_history (
  version text PRIMARY KEY,
  checksum bytea NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT now(),
  applied_by text NOT NULL,
  execution_state text NOT NULL CHECK (execution_state IN ('started','applied','failed','rolled_forward')),
  duration_ms bigint,
  failure_code text
);

CREATE TABLE trade_x.app_user (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  issuer text NOT NULL CHECK (length(issuer) BETWEEN 1 AND 2048),
  subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 512),
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','disabled','deletion_pending','deleted')),
  email_verified_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (issuer, subject)
);

CREATE TABLE trade_x.auth_session (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES trade_x.app_user(id),
  issuer text NOT NULL CHECK (length(issuer) BETWEEN 1 AND 2048),
  session_id_hash bytea NOT NULL UNIQUE CHECK (octet_length(session_id_hash) = 32),
  issued_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (owner_id, id),
  CHECK (expires_at > issued_at)
);

CREATE TABLE trade_x.user_profile (
  owner_id uuid PRIMARY KEY REFERENCES trade_x.app_user(id),
  ui_language text NOT NULL DEFAULT 'it-IT' CHECK (ui_language = 'it-IT'),
  format_locale text CHECK (format_locale IS NULL OR length(format_locale) <= 32),
  timezone_iana text CHECK (timezone_iana IS NULL OR length(timezone_iana) <= 80),
  profile_display_currency char(3)
    CHECK (profile_display_currency IS NULL OR profile_display_currency ~ '^[A-Z]{3}$'),
  revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE trade_x.account (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES trade_x.app_user(id),
  label text NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 160),
  account_type_declared text NOT NULL
    CHECK (account_type_declared IN ('cash','margin','derivatives','unknown')),
  institution_kind_declared text
    CHECK (institution_kind_declared IN ('brokerage','exchange','wallet','other','unknown')),
  base_currency char(3)
    CHECK (base_currency IS NULL OR base_currency ~ '^[A-Z]{3}$'),
  source_kind text NOT NULL CHECK (source_kind IN ('manual','csv','api_read')),
  source_label text,
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','archived','revoked','error')),
  revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (owner_id, id)
);
CREATE INDEX account_owner_created_idx
  ON trade_x.account (owner_id, created_at DESC, id DESC);

ALTER TABLE trade_x.user_profile ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.user_profile FORCE ROW LEVEL SECURITY;
CREATE POLICY user_profile_owner_isolation ON trade_x.user_profile
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

ALTER TABLE trade_x.account ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.account FORCE ROW LEVEL SECURITY;
CREATE POLICY account_owner_isolation ON trade_x.account
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

ALTER TABLE trade_x.auth_session ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.auth_session FORCE ROW LEVEL SECURITY;
CREATE POLICY auth_session_identity_function_scope ON trade_x.auth_session
  USING (current_user = 'trade_x_identity_function_owner')
  WITH CHECK (current_user = 'trade_x_identity_function_owner');

GRANT USAGE ON SCHEMA trade_x TO trade_x_app_runtime,
  trade_x_identity_function_owner, trade_x_foundation_function_owner;
GRANT SELECT ON trade_x.app_user, trade_x.auth_session
  TO trade_x_identity_function_owner;
GRANT SELECT ON trade_x.user_profile, trade_x.account
  TO trade_x_foundation_function_owner;
GRANT UPDATE (ui_language, format_locale, timezone_iana,
  profile_display_currency, revision, updated_at)
  ON trade_x.user_profile TO trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.resolve_owner_for_session(p_session_hash bytea)
RETURNS TABLE (
  owner_id uuid, principal_status text, revoked_at timestamptz, expires_at timestamptz
)
LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
  SELECT s.owner_id, u.status, s.revoked_at, s.expires_at
  FROM trade_x.auth_session AS s
  JOIN trade_x.app_user AS u ON u.id = s.owner_id
  WHERE octet_length(p_session_hash) = 32
    AND s.session_id_hash = p_session_hash
$$;
ALTER FUNCTION trade_x.resolve_owner_for_session(bytea)
  OWNER TO trade_x_identity_function_owner;
SET LOCAL ROLE trade_x_identity_function_owner;
REVOKE ALL ON FUNCTION trade_x.resolve_owner_for_session(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.resolve_owner_for_session(bytea)
  TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_schema_owner;

CREATE FUNCTION trade_x.get_my_profile(p_session_hash bytea, p_expected_owner_id uuid)
RETURNS TABLE (
  id uuid, created_at timestamptz, ui_language text, format_locale text,
  timezone_iana text, profile_display_currency char(3), revision bigint,
  updated_at timestamptz
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE v_owner_id uuid;
BEGIN
  SELECT s.owner_id INTO v_owner_id
  FROM trade_x.resolve_owner_for_session(p_session_hash) AS s
  WHERE s.owner_id = p_expected_owner_id AND s.principal_status = 'active'
    AND s.revoked_at IS NULL AND s.expires_at > statement_timestamp();
  IF v_owner_id IS NULL THEN
    RAISE EXCEPTION 'unauthenticated' USING ERRCODE = '28000';
  END IF;
  PERFORM set_config('app.owner_id', v_owner_id::text, true);
  RETURN QUERY
    SELECT p.owner_id, p.created_at, p.ui_language, p.format_locale,
           p.timezone_iana, p.profile_display_currency, p.revision, p.updated_at
    FROM trade_x.user_profile AS p WHERE p.owner_id = v_owner_id;
END;
$$;

CREATE FUNCTION trade_x.update_my_profile(
  p_session_hash bytea, p_expected_owner_id uuid,
  p_expected_revision bigint, p_patch jsonb
)
RETURNS TABLE (
  id uuid, created_at timestamptz, ui_language text, format_locale text,
  timezone_iana text, profile_display_currency char(3), revision bigint,
  updated_at timestamptz
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE v_owner_id uuid;
BEGIN
  SELECT s.owner_id INTO v_owner_id
  FROM trade_x.resolve_owner_for_session(p_session_hash) AS s
  WHERE s.owner_id = p_expected_owner_id AND s.principal_status = 'active'
    AND s.revoked_at IS NULL AND s.expires_at > statement_timestamp();
  IF v_owner_id IS NULL THEN
    RAISE EXCEPTION 'unauthenticated' USING ERRCODE = '28000';
  END IF;
  IF p_session_hash IS NULL OR octet_length(p_session_hash) <> 32
     OR p_expected_revision IS NULL OR p_expected_revision < 1
     OR p_patch IS NULL OR jsonb_typeof(p_patch) <> 'object'
     OR p_patch = '{}'::jsonb
     OR (p_patch - ARRAY['ui_language','format_locale','timezone_iana','profile_display_currency']) <> '{}'::jsonb THEN
    RAISE EXCEPTION 'invalid profile patch' USING ERRCODE = '22023';
  END IF;
  IF p_patch ? 'ui_language' AND (jsonb_typeof(p_patch->'ui_language') <> 'string'
      OR p_patch->>'ui_language' <> 'it-IT') THEN
    RAISE EXCEPTION 'unsupported ui language' USING ERRCODE = '22023';
  END IF;
  IF p_patch ? 'format_locale' AND
       (jsonb_typeof(p_patch->'format_locale') NOT IN ('string','null')
        OR (jsonb_typeof(p_patch->'format_locale') = 'string'
            AND length(p_patch->>'format_locale') > 32))
     OR p_patch ? 'timezone_iana' AND
       (jsonb_typeof(p_patch->'timezone_iana') NOT IN ('string','null')
        OR (jsonb_typeof(p_patch->'timezone_iana') = 'string'
            AND (length(p_patch->>'timezone_iana') > 80
                 OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_timezone_names AS tz
                                WHERE tz.name = p_patch->>'timezone_iana'))))
     OR p_patch ? 'profile_display_currency' AND
       (jsonb_typeof(p_patch->'profile_display_currency') NOT IN ('string','null')
        OR (jsonb_typeof(p_patch->'profile_display_currency') = 'string'
            AND p_patch->>'profile_display_currency' !~ '^[A-Z]{3}$')) THEN
    RAISE EXCEPTION 'invalid profile field' USING ERRCODE = '22023';
  END IF;
  PERFORM set_config('app.owner_id', v_owner_id::text, true);
  PERFORM 1 FROM trade_x.user_profile AS p
   WHERE p.owner_id = v_owner_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'profile unavailable' USING ERRCODE = 'P0002';
  END IF;
  IF (SELECT p.revision FROM trade_x.user_profile AS p
       WHERE p.owner_id = v_owner_id) <> p_expected_revision THEN
    RAISE EXCEPTION 'profile revision conflict' USING ERRCODE = '40001';
  END IF;
  RETURN QUERY
    UPDATE trade_x.user_profile AS p
       SET ui_language = CASE WHEN p_patch ? 'ui_language' THEN p_patch->>'ui_language' ELSE p.ui_language END,
           format_locale = CASE WHEN p_patch ? 'format_locale' THEN p_patch->>'format_locale' ELSE p.format_locale END,
           timezone_iana = CASE WHEN p_patch ? 'timezone_iana' THEN p_patch->>'timezone_iana' ELSE p.timezone_iana END,
           profile_display_currency = CASE WHEN p_patch ? 'profile_display_currency'
             THEN (p_patch->>'profile_display_currency')::char(3) ELSE p.profile_display_currency END,
           revision = p.revision + 1,
           updated_at = statement_timestamp()
     WHERE p.owner_id = v_owner_id
     RETURNING p.owner_id, p.created_at, p.ui_language, p.format_locale,
               p.timezone_iana, p.profile_display_currency, p.revision, p.updated_at;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'profile unavailable' USING ERRCODE = 'P0002';
  END IF;
END;
$$;

CREATE FUNCTION trade_x.list_my_accounts(
  p_session_hash bytea, p_expected_owner_id uuid,
  p_cursor_created_at timestamptz, p_cursor_id uuid, p_limit integer
)
RETURNS TABLE (
  id uuid, label text, account_type_declared text,
  institution_kind_declared text, base_currency char(3), source_kind text,
  source_label text, status text, revision bigint,
  created_at timestamptz, updated_at timestamptz, has_more boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE v_owner_id uuid;
BEGIN
  SELECT s.owner_id INTO v_owner_id
  FROM trade_x.resolve_owner_for_session(p_session_hash) AS s
  WHERE s.owner_id = p_expected_owner_id AND s.principal_status = 'active'
    AND s.revoked_at IS NULL AND s.expires_at > statement_timestamp();
  IF v_owner_id IS NULL THEN
    RAISE EXCEPTION 'unauthenticated' USING ERRCODE = '28000';
  END IF;
  IF p_limit IS NULL OR p_limit < 1 OR p_limit > 100
     OR (p_cursor_created_at IS NULL) <> (p_cursor_id IS NULL) THEN
    RAISE EXCEPTION 'invalid account page' USING ERRCODE = '22023';
  END IF;
  PERFORM set_config('app.owner_id', v_owner_id::text, true);
  RETURN QUERY
    WITH candidates AS MATERIALIZED (
      SELECT a.*
      FROM trade_x.account AS a
      WHERE a.owner_id = v_owner_id
        AND (p_cursor_created_at IS NULL
             OR (a.created_at, a.id) < (p_cursor_created_at, p_cursor_id))
      ORDER BY a.created_at DESC, a.id DESC
      LIMIT p_limit + 1
    ), numbered AS (
      SELECT c.*, row_number() OVER (ORDER BY c.created_at DESC, c.id DESC) AS ordinal,
             count(*) OVER () AS page_count
      FROM candidates AS c
    )
    SELECT n.id, n.label, n.account_type_declared,
           n.institution_kind_declared, n.base_currency, n.source_kind,
           n.source_label, n.status, n.revision, n.created_at, n.updated_at,
           n.page_count > p_limit
    FROM numbered AS n
    WHERE n.ordinal <= p_limit
    ORDER BY n.created_at DESC, n.id DESC;
END;
$$;

ALTER FUNCTION trade_x.get_my_profile(bytea,uuid) OWNER TO trade_x_foundation_function_owner;
ALTER FUNCTION trade_x.update_my_profile(bytea,uuid,bigint,jsonb) OWNER TO trade_x_foundation_function_owner;
ALTER FUNCTION trade_x.list_my_accounts(bytea,uuid,timestamptz,uuid,integer)
  OWNER TO trade_x_foundation_function_owner;

REVOKE ALL ON SCHEMA trade_x FROM PUBLIC;
REVOKE ALL ON trade_x.app_user, trade_x.auth_session,
  trade_x.user_profile, trade_x.account FROM PUBLIC;
SET LOCAL ROLE trade_x_foundation_function_owner;
REVOKE ALL ON FUNCTION trade_x.get_my_profile(bytea,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.update_my_profile(bytea,uuid,bigint,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.list_my_accounts(bytea,uuid,timestamptz,uuid,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.get_my_profile(bytea,uuid) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.update_my_profile(bytea,uuid,bigint,jsonb) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.list_my_accounts(bytea,uuid,timestamptz,uuid,integer)
  TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;

INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES
  ('0001_foundation', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');
-- Record started/failed states outside this transaction so rollback remains
-- auditable; the applied version/checksum commits atomically with the DDL.

