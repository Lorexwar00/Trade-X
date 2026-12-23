-- Owner-scoped immutable version and bounded run detail reads.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;

SET LOCAL ROLE trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.get_my_strategy_version_detail(
  p_session_hash bytea, p_expected_owner_id uuid,
  p_strategy_id uuid, p_version_id uuid
)
RETURNS TABLE (
  version_id uuid, strategy_id uuid, version_number integer,
  strategy_name text, content_hash text, spec jsonb,
  created_at timestamptz, is_active boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_version trade_x.strategy_version%ROWTYPE;
  v_active_version_id uuid;
  v_payload_bytes integer;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_strategy_id IS NULL OR p_version_id IS NULL THEN
    RAISE EXCEPTION 'strategy and version ids are required' USING ERRCODE = '22023';
  END IF;
  SELECT version_row.* INTO v_version
  FROM trade_x.strategy_version AS version_row
  JOIN trade_x.strategy AS strategy_row
    ON strategy_row.id = version_row.strategy_id
   AND strategy_row.owner_id = version_row.owner_id
  WHERE version_row.owner_id = v_owner_id
    AND version_row.strategy_id = p_strategy_id
    AND version_row.id = p_version_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy version not found' USING ERRCODE = 'P0002';
  END IF;
  SELECT strategy_row.active_version_id INTO v_active_version_id
  FROM trade_x.strategy AS strategy_row
  WHERE strategy_row.id = p_strategy_id AND strategy_row.owner_id = v_owner_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;
  v_payload_bytes := octet_length(jsonb_build_object(
    'version', jsonb_build_object(
      'version_id', v_version.id, 'strategy_id', v_version.strategy_id,
      'version_number', v_version.version_number,
      'strategy_name', v_version.strategy_name,
      'content_hash', v_version.content_hash, 'spec', v_version.spec,
      'created_at', v_version.created_at,
      'is_active', (v_active_version_id IS NOT DISTINCT FROM v_version.id)
    )
  )::text);
  IF v_payload_bytes > 1900000 THEN
    RAISE EXCEPTION 'strategy version detail exceeds response limit' USING ERRCODE = 'TX001';
  END IF;
  RETURN QUERY SELECT v_version.id, v_version.strategy_id,
    v_version.version_number, v_version.strategy_name, v_version.content_hash,
    v_version.spec, v_version.created_at,
    (v_active_version_id IS NOT DISTINCT FROM v_version.id);
END;
$$;

CREATE FUNCTION trade_x.get_my_strategy_run_detail(
  p_session_hash bytea, p_expected_owner_id uuid,
  p_strategy_id uuid, p_run_id uuid
)
RETURNS TABLE (
  run_id uuid, strategy_id uuid, version_id uuid, run_kind text,
  request_hash text, created_at timestamptz,
  manifest jsonb, result jsonb, provenance jsonb
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_run trade_x.strategy_run%ROWTYPE;
  v_payload_bytes integer;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_strategy_id IS NULL OR p_run_id IS NULL THEN
    RAISE EXCEPTION 'strategy and run ids are required' USING ERRCODE = '22023';
  END IF;
  SELECT run_row.* INTO v_run
  FROM trade_x.strategy_run AS run_row
  JOIN trade_x.strategy AS strategy_row
    ON strategy_row.id = run_row.strategy_id
   AND strategy_row.owner_id = run_row.owner_id
  JOIN trade_x.strategy_version AS version_row
    ON version_row.id = run_row.version_id
   AND version_row.strategy_id = run_row.strategy_id
   AND version_row.owner_id = run_row.owner_id
  WHERE run_row.owner_id = v_owner_id
    AND run_row.strategy_id = p_strategy_id
    AND run_row.id = p_run_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy run not found' USING ERRCODE = 'P0002';
  END IF;
  v_payload_bytes := octet_length(jsonb_build_object(
    'run', jsonb_build_object(
      'run_id', v_run.id, 'strategy_id', v_run.strategy_id,
      'version_id', v_run.version_id, 'run_kind', v_run.run_kind,
      'request_hash', v_run.request_hash, 'created_at', v_run.created_at,
      'manifest', v_run.manifest, 'result', v_run.result,
      'provenance', v_run.provenance
    )
  )::text);
  IF v_payload_bytes > 1900000 THEN
    RAISE EXCEPTION 'strategy run detail exceeds response limit' USING ERRCODE = 'TX001';
  END IF;
  RETURN QUERY SELECT v_run.id, v_run.strategy_id, v_run.version_id,
    v_run.run_kind, v_run.request_hash, v_run.created_at,
    v_run.manifest, v_run.result, v_run.provenance;
END;
$$;

REVOKE ALL ON FUNCTION trade_x.get_my_strategy_version_detail(bytea,uuid,uuid,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.get_my_strategy_run_detail(bytea,uuid,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.get_my_strategy_version_detail(bytea,uuid,uuid,uuid) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.get_my_strategy_run_detail(bytea,uuid,uuid,uuid) TO trade_x_app_runtime;

SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES ('0006_strategy_read_details', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');
