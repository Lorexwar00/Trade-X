-- Indexed, bounded run summaries; full result/provenance JSON remains out of history pages.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;
CREATE INDEX strategy_run_owner_strategy_created_idx
  ON trade_x.strategy_run (owner_id, strategy_id, created_at DESC, id DESC);

SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.list_my_strategy_runs(
  p_session_hash bytea, p_expected_owner_id uuid, p_strategy_id uuid,
  p_after_created_at timestamptz, p_after_id uuid, p_limit integer
)
RETURNS TABLE (
  run_id uuid, strategy_id uuid, version_id uuid, run_kind text,
  request_hash text, created_at timestamptz
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE v_owner_id uuid;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_strategy_id IS NULL OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
     OR ((p_after_created_at IS NULL) <> (p_after_id IS NULL)) THEN
    RAISE EXCEPTION 'invalid strategy run cursor' USING ERRCODE = '22023';
  END IF;
  PERFORM 1 FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;
  RETURN QUERY
  SELECT r.id, r.strategy_id, r.version_id, r.run_kind, r.request_hash, r.created_at
  FROM trade_x.strategy_run AS r
  WHERE r.owner_id = v_owner_id AND r.strategy_id = p_strategy_id
    AND (p_after_created_at IS NULL OR (r.created_at, r.id) < (p_after_created_at, p_after_id))
  ORDER BY r.created_at DESC, r.id DESC
  LIMIT p_limit + 1;
END;
$$;
REVOKE ALL ON FUNCTION trade_x.list_my_strategy_runs(bytea,uuid,uuid,timestamptz,uuid,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.list_my_strategy_runs(bytea,uuid,uuid,timestamptz,uuid,integer) TO trade_x_app_runtime;

SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES ('0004_strategy_run_history', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');
