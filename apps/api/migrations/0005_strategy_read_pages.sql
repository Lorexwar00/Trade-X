-- Owner-scoped, bounded strategy and version summary reads.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;

SET LOCAL ROLE trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.get_my_strategy_detail(
  p_session_hash bytea, p_expected_owner_id uuid, p_strategy_id uuid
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
  IF p_strategy_id IS NULL THEN
    RAISE EXCEPTION 'strategy id is required' USING ERRCODE = '22023';
  END IF;
  PERFORM 1 FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;
  RETURN QUERY
  SELECT s.id, s.name, s.revision, s.active_version_id, s.created_at, s.updated_at
  FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id;
END;
$$;

CREATE FUNCTION trade_x.list_my_strategy_versions(
  p_session_hash bytea, p_expected_owner_id uuid, p_strategy_id uuid,
  p_before_version_number integer, p_limit integer
)
RETURNS TABLE (
  version_id uuid, strategy_id uuid, version_number integer,
  strategy_name text, content_hash text, created_at timestamptz, is_active boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE v_owner_id uuid;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_strategy_id IS NULL OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
     OR (p_before_version_number IS NOT NULL AND p_before_version_number < 1) THEN
    RAISE EXCEPTION 'invalid strategy version page' USING ERRCODE = '22023';
  END IF;
  PERFORM 1 FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;
  RETURN QUERY
  SELECT v.id, v.strategy_id, v.version_number, v.strategy_name,
    v.content_hash, v.created_at, (s.active_version_id IS NOT DISTINCT FROM v.id)
  FROM trade_x.strategy_version AS v
  JOIN trade_x.strategy AS s ON s.id = v.strategy_id AND s.owner_id = v.owner_id
  WHERE v.owner_id = v_owner_id AND v.strategy_id = p_strategy_id
    AND (p_before_version_number IS NULL OR v.version_number < p_before_version_number)
  ORDER BY v.version_number DESC, v.id DESC
  LIMIT p_limit + 1;
END;
$$;

REVOKE ALL ON FUNCTION trade_x.get_my_strategy_detail(bytea,uuid,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.list_my_strategy_versions(bytea,uuid,uuid,integer,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.get_my_strategy_detail(bytea,uuid,uuid) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.list_my_strategy_versions(bytea,uuid,uuid,integer,integer) TO trade_x_app_runtime;

SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES ('0005_strategy_read_pages', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');

