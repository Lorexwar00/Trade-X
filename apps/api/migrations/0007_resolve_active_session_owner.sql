-- Resolve an active owner from an opaque session hash without exposing auth_session.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;
SET LOCAL ROLE trade_x_identity_function_owner;

CREATE FUNCTION trade_x.resolve_active_session_owner(
  p_session_hash bytea,
  p_expected_issuer text
)
RETURNS TABLE (owner_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
  SELECT s.owner_id
  FROM trade_x.auth_session AS s
  JOIN trade_x.app_user AS u ON u.id = s.owner_id
  WHERE p_session_hash IS NOT NULL
    AND octet_length(p_session_hash) = 32
    AND p_expected_issuer IS NOT NULL
    AND length(p_expected_issuer) BETWEEN 1 AND 2048
    AND s.session_id_hash = p_session_hash
    AND s.issuer = p_expected_issuer
    AND u.issuer = p_expected_issuer
    AND u.status = 'active'
    AND s.revoked_at IS NULL
    AND s.expires_at > statement_timestamp()
$$;

REVOKE ALL ON FUNCTION trade_x.resolve_active_session_owner(bytea, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.resolve_active_session_owner(bytea, text) TO trade_x_app_runtime;

SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES ('0007_resolve_active_session_owner', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');
