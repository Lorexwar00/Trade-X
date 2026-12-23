-- Bounded keyset-paged strategy summaries; no version or promotion arrays.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;
SET LOCAL ROLE trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.list_my_strategy_summaries(
  p_session_hash bytea, p_expected_owner_id uuid,
  p_after_created_at timestamptz, p_after_id uuid, p_limit integer
)
RETURNS TABLE (
  id uuid, name text, revision bigint, active_version_id uuid,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE v_owner_id uuid;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
     OR ((p_after_created_at IS NULL) <> (p_after_id IS NULL)) THEN
    RAISE EXCEPTION 'invalid strategy page cursor' USING ERRCODE = '22023';
  END IF;
  RETURN QUERY
  SELECT s.id, s.name, s.revision, s.active_version_id, s.created_at, s.updated_at
  FROM trade_x.strategy AS s
  WHERE s.owner_id = v_owner_id
    AND (p_after_created_at IS NULL OR (s.created_at, s.id) < (p_after_created_at, p_after_id))
  ORDER BY s.created_at DESC, s.id DESC
  LIMIT p_limit + 1;
END;
$$;
REVOKE ALL ON FUNCTION trade_x.list_my_strategy_summaries(bytea,uuid,timestamptz,uuid,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.list_my_strategy_summaries(bytea,uuid,timestamptz,uuid,integer) TO trade_x_app_runtime;

SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES ('0003_strategy_summary_paging', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');
