-- Trade-X forward-test persistence boundary.
-- Forward runs and checkpoints are inserted atomically by one definer function.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;

CREATE TABLE trade_x.strategy_forward_checkpoint (
  id uuid PRIMARY KEY,
  owner_id uuid NOT NULL,
  strategy_id uuid NOT NULL,
  version_id uuid NOT NULL,
  run_id uuid NOT NULL,
  work_key text NOT NULL CHECK (work_key ~ '^[0-9a-f]{64}$'),
  idempotency_key text NOT NULL CHECK (idempotency_key ~ '^forward:[0-9a-f]{64}$'),
  request_fingerprint text NOT NULL CHECK (request_fingerprint ~ '^[0-9a-f]{64}$'),
  request_hash text NOT NULL CHECK (request_hash ~ '^[0-9a-f]{64}$'),
  snapshot_hash text NOT NULL CHECK (snapshot_hash ~ '^[0-9a-f]{64}$'),
  market text NOT NULL CHECK (market ~ '^[A-Z0-9][A-Z0-9._-]{0,31}$'),
  session_key text NOT NULL CHECK (length(session_key) BETWEEN 1 AND 128),
  window_start timestamptz NOT NULL,
  window_end timestamptz NOT NULL,
  as_of timestamptz NOT NULL,
  finalize_after timestamptz NOT NULL,
  captured_at timestamptz NOT NULL,
  latest_available_at timestamptz NOT NULL,
  window_status text NOT NULL CHECK (window_status = 'closed'),
  committed_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  UNIQUE (owner_id, work_key),
  UNIQUE (owner_id, idempotency_key),
  UNIQUE (owner_id, run_id),
  CONSTRAINT strategy_forward_checkpoint_slot_unique
    UNIQUE (owner_id, strategy_id, version_id, market, session_key, window_start, window_end),
  CHECK (idempotency_key = 'forward:' || work_key),
  CHECK (window_start < window_end),
  CHECK (finalize_after >= window_end),
  CHECK (latest_available_at <= captured_at),
  FOREIGN KEY (strategy_id, owner_id)
    REFERENCES trade_x.strategy (id, owner_id),
  FOREIGN KEY (version_id, strategy_id, owner_id)
    REFERENCES trade_x.strategy_version (id, strategy_id, owner_id),
  FOREIGN KEY (run_id) REFERENCES trade_x.strategy_run (id)
);
CREATE INDEX strategy_forward_checkpoint_history_idx
  ON trade_x.strategy_forward_checkpoint (owner_id, strategy_id, committed_at DESC, id DESC);

ALTER TABLE trade_x.strategy_forward_checkpoint ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.strategy_forward_checkpoint FORCE ROW LEVEL SECURITY;
CREATE POLICY strategy_forward_checkpoint_owner_isolation
  ON trade_x.strategy_forward_checkpoint
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

CREATE FUNCTION trade_x.reject_forward_checkpoint_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
BEGIN
  RAISE EXCEPTION 'forward checkpoints are append-only' USING ERRCODE = '55000';
END;
$$;
CREATE TRIGGER strategy_forward_checkpoint_append_only
  BEFORE UPDATE OR DELETE ON trade_x.strategy_forward_checkpoint
  FOR EACH ROW EXECUTE FUNCTION trade_x.reject_forward_checkpoint_mutation();

REVOKE ALL ON trade_x.strategy_forward_checkpoint FROM PUBLIC;
GRANT SELECT, INSERT ON trade_x.strategy_forward_checkpoint
  TO trade_x_foundation_function_owner;

-- Remove the generic recorder from runtime. Backtests get a narrow wrapper
-- which hard-codes run_kind='backtest'; forward insertion is internal-only.
SET LOCAL ROLE trade_x_foundation_function_owner;
REVOKE ALL ON FUNCTION trade_x.record_my_strategy_run(
  bytea,uuid,uuid,uuid,uuid,text,text,text,jsonb,jsonb,jsonb
) FROM PUBLIC, trade_x_app_runtime;

CREATE FUNCTION trade_x.record_my_backtest_run(
  p_session_hash bytea, p_expected_owner_id uuid, p_run_id uuid,
  p_strategy_id uuid, p_version_id uuid, p_idempotency_key text,
  p_request_hash text, p_manifest jsonb, p_result jsonb, p_provenance jsonb
)
RETURNS TABLE (
  run_id uuid, strategy_id uuid, version_id uuid, run_kind text,
  idempotency_key text, request_hash text, created_at timestamptz,
  manifest jsonb, result jsonb, provenance jsonb, replayed boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
BEGIN
  -- Authenticate before rejecting the reserved forward idempotency namespace.
  PERFORM trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_idempotency_key ~ '^forward:[0-9a-f]{64}$' THEN
    RAISE EXCEPTION 'forward idempotency key namespace is reserved'
      USING ERRCODE = '22023';
  END IF;
  RETURN QUERY
  SELECT * FROM trade_x.record_my_strategy_run(
    p_session_hash, p_expected_owner_id, p_run_id, p_strategy_id,
    p_version_id, 'backtest', p_idempotency_key, p_request_hash,
    p_manifest, p_result, p_provenance
  );
END;
$$;
REVOKE ALL ON FUNCTION trade_x.record_my_backtest_run(
  bytea,uuid,uuid,uuid,uuid,text,text,jsonb,jsonb,jsonb
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.record_my_backtest_run(
  bytea,uuid,uuid,uuid,uuid,text,text,jsonb,jsonb,jsonb
) TO trade_x_app_runtime;

-- Low-level persistence primitive: a typed planner/runner must validate source data and registry identity before invoking it.
CREATE FUNCTION trade_x.commit_my_forward_checkpoint(
  p_session_hash bytea,
  p_expected_owner_id uuid,
  p_run_id uuid,
  p_strategy_id uuid,
  p_version_id uuid,
  p_plan_state text,
  p_plan_reason text,
  p_work_key text,
  p_request_fingerprint text,
  p_request_hash text,
  p_idempotency_key text,
  p_market text,
  p_session_key text,
  p_window_start timestamptz,
  p_window_end timestamptz,
  p_as_of timestamptz,
  p_finalize_after timestamptz,
  p_evaluated_at timestamptz,
  p_captured_at timestamptz,
  p_latest_available_at timestamptz,
  p_window_status text,
  p_data_present boolean,
  p_calendar_gap boolean,
  p_rights_state text,
  p_snapshot_hash text,
  p_manifest jsonb,
  p_result jsonb,
  p_provenance jsonb
)
RETURNS TABLE (
  outcome_state text, outcome_reason text, run_id uuid, replayed boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_active_version_id uuid;
  v_boundary_version_id uuid;
  v_checkpoint trade_x.strategy_forward_checkpoint%ROWTYPE;
  v_run trade_x.strategy_run%ROWTYPE;
  v_now timestamptz := statement_timestamp();
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_strategy_id IS NULL THEN
    RAISE EXCEPTION 'strategy id is required' USING ERRCODE = '22023';
  END IF;

  -- Promotions and this boundary serialize on the same row. The lock is taken
  -- before idempotency lookup so replay and promotion cannot race.
  SELECT s.active_version_id INTO v_active_version_id
  FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id
  FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;

  IF p_window_status IS NULL OR p_window_status NOT IN ('open', 'closed') THEN
    RAISE EXCEPTION 'window status must be open or closed' USING ERRCODE = '22023';
  END IF;
  IF p_plan_state IS NULL OR p_plan_state NOT IN ('ready', 'deferred', 'excluded')
     OR p_plan_reason IS NULL OR p_plan_reason NOT IN (
       'ready', 'finalization_pending', 'window_open', 'missing_data',
       'future_data', 'calendar_gap', 'rights_unknown', 'rights_denied',
       'version_not_active_at_boundary', 'version_no_longer_active_at_commit'
     ) THEN
    RAISE EXCEPTION 'invalid forward plan state or reason' USING ERRCODE = '22023';
  END IF;
  IF p_plan_state = 'deferred' THEN
    IF p_plan_reason = 'ready' THEN
      RAISE EXCEPTION 'deferred plan cannot have ready reason' USING ERRCODE = '22023';
    END IF;
    RETURN QUERY SELECT 'deferred'::text, p_plan_reason, NULL::uuid, false;
    RETURN;
  ELSIF p_plan_state = 'excluded' THEN
    IF p_plan_reason = 'ready' OR p_plan_reason IN ('finalization_pending', 'window_open') THEN
      RAISE EXCEPTION 'excluded plan has a transient or ready reason' USING ERRCODE = '22023';
    END IF;
    RETURN QUERY SELECT 'excluded'::text, p_plan_reason, NULL::uuid, false;
    RETURN;
  ELSIF p_plan_reason <> 'ready' THEN
    RAISE EXCEPTION 'ready plan must have ready reason' USING ERRCODE = '22023';
  END IF;

  IF p_run_id IS NULL OR p_version_id IS NULL
     OR p_work_key IS NULL OR p_work_key !~ '^[0-9a-f]{64}$'
     OR p_request_fingerprint IS NULL OR p_request_fingerprint !~ '^[0-9a-f]{64}$'
     OR p_request_hash IS NULL OR p_request_hash !~ '^[0-9a-f]{64}$'
     OR p_snapshot_hash IS NULL OR p_snapshot_hash !~ '^[0-9a-f]{64}$'
     OR p_idempotency_key IS DISTINCT FROM ('forward:' || p_work_key)
     OR p_market IS NULL OR p_market !~ '^[A-Z0-9][A-Z0-9._-]{0,31}$'
     OR p_session_key IS NULL OR length(p_session_key) NOT BETWEEN 1 AND 128
     OR p_window_start IS NULL OR p_window_end IS NULL OR p_as_of IS NULL
     OR p_finalize_after IS NULL OR p_evaluated_at IS NULL
     OR p_manifest IS NULL OR jsonb_typeof(p_manifest) <> 'object'
     OR p_result IS NULL OR jsonb_typeof(p_result) <> 'object'
     OR p_provenance IS NULL OR jsonb_typeof(p_provenance) <> 'object' THEN
    RAISE EXCEPTION 'invalid ready forward checkpoint' USING ERRCODE = '22023';
  END IF;

  IF p_window_status = 'open' OR p_evaluated_at < p_window_end
     OR p_evaluated_at < p_finalize_after OR p_as_of < p_finalize_after THEN
    RETURN QUERY SELECT 'deferred'::text,
      CASE WHEN p_window_status = 'open' OR p_evaluated_at < p_window_end
        THEN 'window_open'::text ELSE 'finalization_pending'::text END,
      NULL::uuid, false;
    RETURN;
  END IF;
  IF p_as_of > v_now OR p_evaluated_at > v_now OR p_finalize_after > v_now
     OR p_as_of > p_evaluated_at
     OR (p_captured_at IS NOT NULL AND p_captured_at > p_as_of)
     OR (p_latest_available_at IS NOT NULL AND p_latest_available_at > p_as_of)
     OR p_latest_available_at > p_captured_at THEN
    RETURN QUERY SELECT 'excluded'::text, 'future_data'::text, NULL::uuid, false;
    RETURN;
  END IF;
  IF p_data_present IS DISTINCT FROM true OR p_captured_at IS NULL
     OR p_latest_available_at IS NULL THEN
    RETURN QUERY SELECT 'excluded'::text, 'missing_data'::text, NULL::uuid, false;
    RETURN;
  END IF;
  IF p_calendar_gap IS DISTINCT FROM false THEN
    RETURN QUERY SELECT 'excluded'::text, 'calendar_gap'::text, NULL::uuid, false;
    RETURN;
  END IF;
  IF p_rights_state IS NULL OR p_rights_state = 'unknown' THEN
    RETURN QUERY SELECT 'excluded'::text, 'rights_unknown'::text, NULL::uuid, false;
    RETURN;
  ELSIF p_rights_state = 'denied' THEN
    RETURN QUERY SELECT 'excluded'::text, 'rights_denied'::text, NULL::uuid, false;
    RETURN;
  ELSIF p_rights_state <> 'approved' THEN
    RAISE EXCEPTION 'invalid forward data-rights state' USING ERRCODE = '22023';
  END IF;
  IF p_latest_available_at > p_captured_at THEN
    RETURN QUERY SELECT 'excluded'::text, 'future_data'::text, NULL::uuid, false;
    RETURN;
  END IF;
  IF p_window_start >= p_window_end OR p_finalize_after < p_window_end THEN
    RAISE EXCEPTION 'invalid forward window or cutoff' USING ERRCODE = '22023';
  END IF;

  -- A deferred/excluded attempt never reaches this table and therefore never
  -- consumes its idempotency key. Identical replay is returned before checking
  -- the current active pointer, so a later promotion cannot erase history.
  SELECT c.* INTO v_checkpoint
  FROM trade_x.strategy_forward_checkpoint AS c
  WHERE c.owner_id = v_owner_id AND c.work_key = p_work_key;
  IF FOUND THEN
    SELECT r.* INTO v_run FROM trade_x.strategy_run AS r
    WHERE r.id = v_checkpoint.run_id AND r.owner_id = v_owner_id;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'forward checkpoint has no matching run' USING ERRCODE = '40001';
    END IF;
    IF v_checkpoint.request_fingerprint = p_request_fingerprint
       AND v_checkpoint.request_hash = p_request_hash
       AND v_checkpoint.snapshot_hash = p_snapshot_hash
       AND v_checkpoint.strategy_id = p_strategy_id
       AND v_checkpoint.version_id = p_version_id
       AND v_checkpoint.run_id = p_run_id
       AND v_checkpoint.idempotency_key = p_idempotency_key
       AND v_checkpoint.market = p_market
       AND v_checkpoint.session_key = p_session_key
       AND v_checkpoint.window_start = p_window_start
       AND v_checkpoint.window_end = p_window_end
       AND v_checkpoint.as_of = p_as_of
       AND v_checkpoint.finalize_after = p_finalize_after
       AND v_checkpoint.captured_at = p_captured_at
       AND v_checkpoint.latest_available_at = p_latest_available_at
       AND v_checkpoint.window_status = p_window_status
       AND v_run.strategy_id = p_strategy_id
       AND v_run.version_id = p_version_id
       AND v_run.run_kind = 'forward'
       AND v_run.idempotency_key = p_idempotency_key
       AND v_run.request_hash = p_request_hash
       AND v_run.manifest = p_manifest
       AND v_run.result = p_result
       AND v_run.provenance = p_provenance THEN
      RETURN QUERY SELECT 'replayed'::text, 'ready'::text,
        v_checkpoint.run_id, true;
      RETURN;
    END IF;
    RAISE EXCEPTION 'forward checkpoint key conflicts with stored input'
      USING ERRCODE = '40001';
  END IF;

  -- Same normalized slot may not be recorded under a different work key.
  IF EXISTS (SELECT 1 FROM trade_x.strategy_forward_checkpoint AS c
    WHERE c.owner_id = v_owner_id AND c.strategy_id = p_strategy_id
      AND c.version_id = p_version_id AND c.market = p_market
      AND c.session_key = p_session_key AND c.window_start = p_window_start
      AND c.window_end = p_window_end) THEN
    RAISE EXCEPTION 'forward checkpoint slot conflicts with stored key'
      USING ERRCODE = '40001';
  END IF;
  -- A pre-0008 run may already own the reserved key. Fail closed; do not
  -- relabel its run kind, attach a checkpoint, delete or rewrite audit.
  IF EXISTS (SELECT 1 FROM trade_x.strategy_run AS r
    WHERE r.owner_id = v_owner_id AND r.idempotency_key = p_idempotency_key) THEN
    RAISE EXCEPTION 'forward checkpoint key conflicts with existing run'
      USING ERRCODE = '40001';
  END IF;

  SELECT a.active_version_id INTO v_boundary_version_id
  FROM trade_x.strategy_promotion_audit AS a
  WHERE a.owner_id = v_owner_id AND a.strategy_id = p_strategy_id
    AND a.promoted_at <= p_window_start
  ORDER BY a.promoted_at DESC, a.id DESC
  LIMIT 1;
  IF NOT FOUND OR v_boundary_version_id IS DISTINCT FROM p_version_id THEN
    RETURN QUERY SELECT 'excluded'::text,
      'version_not_active_at_boundary'::text, NULL::uuid, false;
    RETURN;
  END IF;
  IF v_active_version_id IS DISTINCT FROM p_version_id THEN
    RETURN QUERY SELECT 'version_no_longer_active'::text,
      'version_no_longer_active_at_commit'::text, NULL::uuid, false;
    RETURN;
  END IF;

  BEGIN
  INSERT INTO trade_x.strategy_run
    (id, owner_id, strategy_id, version_id, run_kind, idempotency_key,
     request_hash, manifest, result, provenance)
  VALUES
    (p_run_id, v_owner_id, p_strategy_id, p_version_id, 'forward',
     p_idempotency_key, p_request_hash, p_manifest, p_result, p_provenance);

  INSERT INTO trade_x.strategy_forward_checkpoint
    (id, owner_id, strategy_id, version_id, run_id, work_key,
     idempotency_key, request_fingerprint, request_hash, snapshot_hash,
     market, session_key, window_start, window_end, as_of, finalize_after,
     captured_at, latest_available_at, window_status)
  VALUES
    (p_run_id, v_owner_id, p_strategy_id, p_version_id, p_run_id, p_work_key,
     p_idempotency_key, p_request_fingerprint, p_request_hash, p_snapshot_hash,
     p_market, p_session_key, p_window_start, p_window_end, p_as_of,
     p_finalize_after, p_captured_at, p_latest_available_at, 'closed');
  EXCEPTION WHEN unique_violation THEN
    -- Includes a concurrent collision across differently locked strategies.
    RAISE EXCEPTION 'forward checkpoint conflicts with an existing run or slot'
      USING ERRCODE = '40001';
  END;

  RETURN QUERY SELECT 'created'::text, 'ready'::text, p_run_id, false;
END;
$$;

REVOKE ALL ON FUNCTION trade_x.commit_my_forward_checkpoint(
  bytea,uuid,uuid,uuid,uuid,text,text,text,text,text,text,text,text,
  timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,
  timestamptz,text,boolean,boolean,text,text,jsonb,jsonb,jsonb
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.commit_my_forward_checkpoint(
  bytea,uuid,uuid,uuid,uuid,text,text,text,text,text,text,text,text,
  timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,
  timestamptz,text,boolean,boolean,text,text,jsonb,jsonb,jsonb
) TO trade_x_app_runtime;

SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES ('0008_forward_checkpoints', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');
