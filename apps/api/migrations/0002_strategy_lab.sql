-- Trade-X Strategy Lab persistence migration 0002.
-- Additive strategy/version/audit/run storage. Runtime has EXECUTE only.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;

CREATE TABLE trade_x.strategy (
  id uuid PRIMARY KEY,
  owner_id uuid NOT NULL REFERENCES trade_x.app_user(id),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 160),
  revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  active_version_id uuid,
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  UNIQUE (id, owner_id)
);
CREATE INDEX strategy_owner_created_idx
  ON trade_x.strategy (owner_id, created_at DESC, id DESC);

CREATE TABLE trade_x.strategy_version (
  id uuid PRIMARY KEY,
  strategy_id uuid NOT NULL,
  owner_id uuid NOT NULL,
  version_number integer NOT NULL CHECK (version_number > 0),
  strategy_name text NOT NULL CHECK (length(btrim(strategy_name)) BETWEEN 1 AND 160),
  content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
  spec jsonb NOT NULL CHECK (jsonb_typeof(spec) = 'object'),
  request_idempotency_key text,
  request_expected_revision bigint,
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  UNIQUE (strategy_id, version_number),
  UNIQUE (id, strategy_id, owner_id),
  UNIQUE (strategy_id, request_idempotency_key),
  CHECK ((request_idempotency_key IS NULL) = (request_expected_revision IS NULL)),
  CHECK (request_idempotency_key IS NULL OR length(request_idempotency_key) BETWEEN 16 AND 128),
  CHECK (request_expected_revision IS NULL OR request_expected_revision > 0),
  FOREIGN KEY (strategy_id, owner_id)
    REFERENCES trade_x.strategy (id, owner_id)
);
CREATE INDEX strategy_version_owner_idx
  ON trade_x.strategy_version (owner_id, strategy_id, version_number);

-- One pointer per strategy is the active-version invariant. The composite,
-- deferred FK prevents pointing across strategy or owner boundaries.
ALTER TABLE trade_x.strategy
  ADD CONSTRAINT strategy_active_version_same_owner_fk
  FOREIGN KEY (active_version_id, id, owner_id)
  REFERENCES trade_x.strategy_version (id, strategy_id, owner_id)
  DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE trade_x.strategy_promotion_audit (
  id uuid PRIMARY KEY,
  owner_id uuid NOT NULL,
  strategy_id uuid NOT NULL,
  previous_version_id uuid,
  active_version_id uuid NOT NULL,
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 2000),
  promoted_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  FOREIGN KEY (strategy_id, owner_id)
    REFERENCES trade_x.strategy (id, owner_id),
  FOREIGN KEY (previous_version_id, strategy_id, owner_id)
    REFERENCES trade_x.strategy_version (id, strategy_id, owner_id),
  FOREIGN KEY (active_version_id, strategy_id, owner_id)
    REFERENCES trade_x.strategy_version (id, strategy_id, owner_id)
);
CREATE INDEX strategy_promotion_owner_idx
  ON trade_x.strategy_promotion_audit (owner_id, strategy_id, promoted_at DESC, id DESC);

CREATE TABLE trade_x.strategy_run (
  id uuid PRIMARY KEY,
  owner_id uuid NOT NULL,
  strategy_id uuid NOT NULL,
  version_id uuid NOT NULL,
  run_kind text NOT NULL CHECK (run_kind IN ('backtest', 'forward')),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 200),
  request_hash text NOT NULL CHECK (request_hash ~ '^[0-9a-f]{64}$'),
  manifest jsonb NOT NULL CHECK (jsonb_typeof(manifest) = 'object'),
  result jsonb NOT NULL CHECK (jsonb_typeof(result) = 'object'),
  provenance jsonb NOT NULL CHECK (jsonb_typeof(provenance) = 'object'),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  UNIQUE (owner_id, idempotency_key),
  FOREIGN KEY (strategy_id, owner_id)
    REFERENCES trade_x.strategy (id, owner_id),
  FOREIGN KEY (version_id, strategy_id, owner_id)
    REFERENCES trade_x.strategy_version (id, strategy_id, owner_id)
);
CREATE INDEX strategy_run_owner_created_idx
  ON trade_x.strategy_run (owner_id, created_at DESC, id DESC);
CREATE INDEX strategy_run_strategy_version_idx
  ON trade_x.strategy_run (owner_id, strategy_id, version_id, created_at DESC);

ALTER TABLE trade_x.strategy ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.strategy FORCE ROW LEVEL SECURITY;
CREATE POLICY strategy_owner_isolation ON trade_x.strategy
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);
ALTER TABLE trade_x.strategy_version ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.strategy_version FORCE ROW LEVEL SECURITY;
CREATE POLICY strategy_version_owner_isolation ON trade_x.strategy_version
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);
ALTER TABLE trade_x.strategy_promotion_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.strategy_promotion_audit FORCE ROW LEVEL SECURITY;
CREATE POLICY strategy_promotion_owner_isolation ON trade_x.strategy_promotion_audit
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);
ALTER TABLE trade_x.strategy_run ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.strategy_run FORCE ROW LEVEL SECURITY;
CREATE POLICY strategy_run_owner_isolation ON trade_x.strategy_run
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

CREATE FUNCTION trade_x.reject_strategy_record_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
BEGIN
  RAISE EXCEPTION 'strategy versions, promotion audit, and runs are append-only'
    USING ERRCODE = '55000';
END;
$$;
CREATE TRIGGER strategy_version_append_only
  BEFORE UPDATE OR DELETE ON trade_x.strategy_version
  FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
CREATE TRIGGER strategy_promotion_append_only
  BEFORE UPDATE OR DELETE ON trade_x.strategy_promotion_audit
  FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
CREATE TRIGGER strategy_run_append_only
  BEFORE UPDATE OR DELETE ON trade_x.strategy_run
  FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();

REVOKE ALL ON trade_x.strategy, trade_x.strategy_version,
  trade_x.strategy_promotion_audit, trade_x.strategy_run FROM PUBLIC;
GRANT SELECT, INSERT ON trade_x.strategy, trade_x.strategy_version,
  trade_x.strategy_promotion_audit, trade_x.strategy_run
  TO trade_x_foundation_function_owner;
GRANT UPDATE (name, revision, active_version_id, updated_at)
  ON trade_x.strategy TO trade_x_foundation_function_owner;

SET LOCAL ROLE trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.strategy_lab_owner(p_session_hash bytea, p_expected_owner_id uuid)
RETURNS uuid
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
  RETURN v_owner_id;
END;
$$;
REVOKE ALL ON FUNCTION trade_x.strategy_lab_owner(bytea,uuid) FROM PUBLIC;

CREATE FUNCTION trade_x.create_strategy(
  p_session_hash bytea, p_expected_owner_id uuid, p_strategy_id uuid,
  p_version_id uuid, p_name text, p_version_number integer, p_spec jsonb,
  p_content_hash text
)
RETURNS TABLE (
  strategy_id uuid, version_id uuid, name text, revision bigint,
  created_at timestamptz, updated_at timestamptz, replayed boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_strategy trade_x.strategy%ROWTYPE;
  v_version trade_x.strategy_version%ROWTYPE;
  v_inserted integer;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_strategy_id IS NULL OR p_version_id IS NULL
     OR p_version_number IS DISTINCT FROM 1 OR p_spec IS NULL
     OR jsonb_typeof(p_spec) <> 'object'
     OR p_content_hash IS NULL OR p_content_hash !~ '^[0-9a-f]{64}$'
     OR p_spec ->> 'content_hash' IS DISTINCT FROM p_content_hash
     OR length(btrim(coalesce(p_name, ''))) NOT BETWEEN 1 AND 160 THEN
    RAISE EXCEPTION 'invalid initial strategy version' USING ERRCODE = '22023';
  END IF;

  INSERT INTO trade_x.strategy (id, owner_id, name)
  VALUES (p_strategy_id, v_owner_id, btrim(p_name))
  ON CONFLICT (id) DO NOTHING;
  GET DIAGNOSTICS v_inserted = ROW_COUNT;
  SELECT s.* INTO v_strategy FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy identity conflict' USING ERRCODE = '40001';
  END IF;

  IF v_inserted = 0 THEN
    SELECT v.* INTO v_version FROM trade_x.strategy_version AS v
    WHERE v.id = p_version_id AND v.strategy_id = p_strategy_id AND v.owner_id = v_owner_id;
    IF FOUND AND v_version.version_number = 1
       AND v_version.strategy_name = btrim(p_name)
       AND v_version.spec = p_spec AND v_version.content_hash = p_content_hash THEN
      RETURN QUERY SELECT v_strategy.id, v_version.id, v_strategy.name,
        v_strategy.revision, v_strategy.created_at, v_strategy.updated_at, true;
      RETURN;
    END IF;
    RAISE EXCEPTION 'strategy creation retry conflicts with stored version'
      USING ERRCODE = '40001';
  END IF;

  INSERT INTO trade_x.strategy_version
    (id, strategy_id, owner_id, version_number, strategy_name, content_hash, spec)
  VALUES (p_version_id, p_strategy_id, v_owner_id, 1, btrim(p_name), p_content_hash, p_spec)
  ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS v_inserted = ROW_COUNT;
  IF v_inserted = 0 THEN
    RAISE EXCEPTION 'initial version id or number conflict' USING ERRCODE = '40001';
  END IF;
  -- The initial version remains experimental until explicitly promoted.
  RETURN QUERY SELECT s.id, p_version_id, s.name, s.revision, s.created_at, s.updated_at, false
  FROM trade_x.strategy AS s WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id;
END;
$$;

CREATE FUNCTION trade_x.append_strategy_version(
  p_session_hash bytea, p_expected_owner_id uuid, p_strategy_id uuid,
  p_expected_revision bigint, p_idempotency_key text,
  p_version_id uuid, p_version_number integer,
  p_spec jsonb, p_content_hash text, p_name text
)
RETURNS TABLE (
  strategy_id uuid, version_id uuid, name text, revision bigint,
  created_at timestamptz, updated_at timestamptz, replayed boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_strategy trade_x.strategy%ROWTYPE;
  v_version trade_x.strategy_version%ROWTYPE;
  v_next_version integer;
  v_inserted integer;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_strategy_id IS NULL OR p_version_id IS NULL OR p_expected_revision IS NULL
     OR p_expected_revision < 1 OR p_version_number IS NULL OR p_version_number < 2
     OR length(coalesce(p_idempotency_key, '')) NOT BETWEEN 16 AND 128
     OR p_spec IS NULL OR jsonb_typeof(p_spec) <> 'object'
     OR p_content_hash IS NULL OR p_content_hash !~ '^[0-9a-f]{64}$'
     OR p_spec ->> 'content_hash' IS DISTINCT FROM p_content_hash
     OR length(btrim(coalesce(p_name, ''))) NOT BETWEEN 1 AND 160 THEN
    RAISE EXCEPTION 'invalid strategy version' USING ERRCODE = '22023';
  END IF;
  SELECT s.* INTO v_strategy FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;

  SELECT v.* INTO v_version FROM trade_x.strategy_version AS v
  WHERE v.id = p_version_id AND v.strategy_id = p_strategy_id AND v.owner_id = v_owner_id;
  IF FOUND THEN
    IF v_version.version_number = p_version_number
       AND v_version.strategy_name = btrim(p_name)
       AND v_version.request_idempotency_key = p_idempotency_key
       AND v_version.request_expected_revision = p_expected_revision
       AND v_version.spec = p_spec AND v_version.content_hash = p_content_hash THEN
      RETURN QUERY SELECT v_strategy.id, v_version.id, v_strategy.name,
        v_strategy.revision, v_strategy.created_at, v_strategy.updated_at, true;
      RETURN;
    END IF;
    RAISE EXCEPTION 'version id retry conflicts with stored payload' USING ERRCODE = '40001';
  END IF;
  IF v_strategy.revision <> p_expected_revision THEN
    RAISE EXCEPTION 'strategy revision conflict' USING ERRCODE = '40001';
  END IF;
  SELECT coalesce(max(v.version_number), 0) + 1 INTO v_next_version
  FROM trade_x.strategy_version AS v
  WHERE v.strategy_id = p_strategy_id AND v.owner_id = v_owner_id;
  IF p_version_number <> v_next_version THEN
    RAISE EXCEPTION 'strategy version number conflict' USING ERRCODE = '40001';
  END IF;

  INSERT INTO trade_x.strategy_version
    (id, strategy_id, owner_id, version_number, strategy_name, content_hash, spec,
     request_idempotency_key, request_expected_revision)
  VALUES (p_version_id, p_strategy_id, v_owner_id, p_version_number,
    btrim(p_name), p_content_hash, p_spec, p_idempotency_key, p_expected_revision)
  ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS v_inserted = ROW_COUNT;
  IF v_inserted = 0 THEN
    RAISE EXCEPTION 'strategy version id or number already exists' USING ERRCODE = '40001';
  END IF;
  UPDATE trade_x.strategy AS s SET name = btrim(p_name),
    revision = s.revision + 1, updated_at = statement_timestamp()
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id RETURNING s.* INTO v_strategy;
  RETURN QUERY SELECT v_strategy.id, p_version_id, v_strategy.name,
    v_strategy.revision, v_strategy.created_at, v_strategy.updated_at, false;
END;
$$;

CREATE FUNCTION trade_x.promote_strategy_version(
  p_session_hash bytea, p_expected_owner_id uuid, p_strategy_id uuid,
  p_version_id uuid, p_expected_revision bigint, p_reason text
)
RETURNS TABLE (
  strategy_id uuid, previous_version_id uuid, active_version_id uuid,
  revision bigint, promoted_at timestamptz, reason text
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_strategy trade_x.strategy%ROWTYPE;
  v_previous_version_id uuid;
  v_reason text;
  v_promoted_at timestamptz;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  v_reason := btrim(coalesce(p_reason, ''));
  IF p_strategy_id IS NULL OR p_version_id IS NULL OR p_expected_revision IS NULL
     OR p_expected_revision < 1 OR length(v_reason) NOT BETWEEN 1 AND 2000 THEN
    RAISE EXCEPTION 'invalid promotion request' USING ERRCODE = '22023';
  END IF;
  SELECT s.* INTO v_strategy FROM trade_x.strategy AS s
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;
  IF v_strategy.active_version_id = p_version_id THEN
    SELECT a.previous_version_id, a.reason, a.promoted_at
      INTO v_previous_version_id, v_reason, v_promoted_at
    FROM trade_x.strategy_promotion_audit AS a
    WHERE a.strategy_id = p_strategy_id AND a.owner_id = v_owner_id
      AND a.active_version_id = p_version_id
    ORDER BY a.promoted_at DESC, a.id DESC LIMIT 1;
    IF NOT FOUND OR v_strategy.revision <> p_expected_revision + 1
       OR v_reason IS DISTINCT FROM btrim(coalesce(p_reason, '')) THEN
      RAISE EXCEPTION 'promotion retry conflicts with stored promotion'
        USING ERRCODE = '40001';
    END IF;
    RETURN QUERY SELECT v_strategy.id, v_previous_version_id,
      v_strategy.active_version_id, v_strategy.revision,
      v_promoted_at, v_reason;
    RETURN;
  END IF;
  IF v_strategy.revision <> p_expected_revision THEN
    RAISE EXCEPTION 'strategy revision conflict' USING ERRCODE = '40001';
  END IF;
  PERFORM 1 FROM trade_x.strategy_version AS v
  WHERE v.id = p_version_id AND v.strategy_id = p_strategy_id AND v.owner_id = v_owner_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy version not found' USING ERRCODE = 'P0002';
  END IF;
  v_previous_version_id := v_strategy.active_version_id;
  v_promoted_at := clock_timestamp();
  INSERT INTO trade_x.strategy_promotion_audit AS audit_event
    (id, owner_id, strategy_id, previous_version_id, active_version_id, reason, promoted_at)
  VALUES (gen_random_uuid(), v_owner_id, p_strategy_id,
    v_previous_version_id, p_version_id, v_reason, v_promoted_at)
  RETURNING audit_event.promoted_at INTO v_promoted_at;
  UPDATE trade_x.strategy AS s SET active_version_id = p_version_id,
    revision = s.revision + 1, updated_at = v_promoted_at
  WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id RETURNING s.* INTO v_strategy;
  RETURN QUERY SELECT v_strategy.id, v_previous_version_id, v_strategy.active_version_id,
    v_strategy.revision, v_promoted_at, v_reason;
END;
$$;

CREATE FUNCTION trade_x.get_my_strategies(
  p_session_hash bytea, p_expected_owner_id uuid, p_limit integer DEFAULT 1000
)
RETURNS TABLE (
  id uuid, name text, revision bigint, active_version_id uuid,
  created_at timestamptz, updated_at timestamptz, versions jsonb, promotions jsonb
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE v_owner_id uuid;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 1000 THEN
    RAISE EXCEPTION 'invalid strategy limit' USING ERRCODE = '22023';
  END IF;
  RETURN QUERY
  SELECT s.id, s.name, s.revision, s.active_version_id, s.created_at, s.updated_at,
    coalesce((SELECT jsonb_agg(jsonb_build_object(
      'id', v.id, 'version_number', v.version_number, 'strategy_name', v.strategy_name,
      'request_idempotency_key', v.request_idempotency_key,
      'request_expected_revision', v.request_expected_revision,
      'content_hash', v.content_hash,
      'spec', v.spec, 'created_at', v.created_at
    ) ORDER BY v.version_number) FROM trade_x.strategy_version AS v
      WHERE v.strategy_id = s.id AND v.owner_id = v_owner_id), '[]'::jsonb),
    coalesce((SELECT jsonb_agg(jsonb_build_object(
      'promotion_id', a.id, 'previous_version_id', a.previous_version_id,
      'active_version_id', a.active_version_id, 'reason', a.reason,
      'promoted_at', a.promoted_at
    ) ORDER BY a.promoted_at, a.id) FROM trade_x.strategy_promotion_audit AS a
      WHERE a.strategy_id = s.id AND a.owner_id = v_owner_id), '[]'::jsonb)
  FROM trade_x.strategy AS s WHERE s.owner_id = v_owner_id
  ORDER BY s.created_at DESC, s.id DESC LIMIT p_limit;
END;
$$;

CREATE FUNCTION trade_x.get_my_strategy(
  p_session_hash bytea, p_expected_owner_id uuid, p_strategy_id uuid
)
RETURNS TABLE (
  id uuid, name text, revision bigint, active_version_id uuid,
  created_at timestamptz, updated_at timestamptz, versions jsonb, promotions jsonb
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
  RETURN QUERY
  SELECT s.id, s.name, s.revision, s.active_version_id, s.created_at, s.updated_at,
    coalesce((SELECT jsonb_agg(jsonb_build_object(
      'id', v.id, 'version_number', v.version_number, 'strategy_name', v.strategy_name,
      'request_idempotency_key', v.request_idempotency_key,
      'request_expected_revision', v.request_expected_revision,
      'content_hash', v.content_hash,
      'spec', v.spec, 'created_at', v.created_at
    ) ORDER BY v.version_number) FROM trade_x.strategy_version AS v
      WHERE v.strategy_id = s.id AND v.owner_id = v_owner_id), '[]'::jsonb),
    coalesce((SELECT jsonb_agg(jsonb_build_object(
      'promotion_id', a.id, 'previous_version_id', a.previous_version_id,
      'active_version_id', a.active_version_id, 'reason', a.reason,
      'promoted_at', a.promoted_at
    ) ORDER BY a.promoted_at, a.id) FROM trade_x.strategy_promotion_audit AS a
      WHERE a.strategy_id = s.id AND a.owner_id = v_owner_id), '[]'::jsonb)
  FROM trade_x.strategy AS s
  WHERE s.owner_id = v_owner_id AND s.id = p_strategy_id;
END;
$$;

CREATE FUNCTION trade_x.record_my_strategy_run(
  p_session_hash bytea, p_expected_owner_id uuid, p_run_id uuid,
  p_strategy_id uuid, p_version_id uuid, p_run_kind text,
  p_idempotency_key text, p_request_hash text, p_manifest jsonb,
  p_result jsonb, p_provenance jsonb
)
RETURNS TABLE (
  run_id uuid, strategy_id uuid, version_id uuid, run_kind text,
  idempotency_key text, request_hash text, created_at timestamptz,
  manifest jsonb, result jsonb, provenance jsonb, replayed boolean
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_active_version_id uuid;
  v_run trade_x.strategy_run%ROWTYPE;
  v_inserted integer;
BEGIN
  v_owner_id := trade_x.strategy_lab_owner(p_session_hash, p_expected_owner_id);
  IF p_run_id IS NULL OR p_strategy_id IS NULL OR p_version_id IS NULL
     OR p_run_kind IS NULL OR p_run_kind NOT IN ('backtest', 'forward')
     OR length(coalesce(p_idempotency_key, '')) NOT BETWEEN 1 AND 200
     OR p_request_hash IS NULL OR p_request_hash !~ '^[0-9a-f]{64}$'
     OR p_manifest IS NULL OR jsonb_typeof(p_manifest) <> 'object'
     OR p_result IS NULL OR jsonb_typeof(p_result) <> 'object'
     OR p_provenance IS NULL OR jsonb_typeof(p_provenance) <> 'object' THEN
    RAISE EXCEPTION 'invalid simulation run' USING ERRCODE = '22023';
  END IF;

  SELECT r.* INTO v_run FROM trade_x.strategy_run AS r
  WHERE r.owner_id = v_owner_id AND r.idempotency_key = p_idempotency_key;
  IF FOUND THEN
    IF v_run.request_hash = p_request_hash AND v_run.strategy_id = p_strategy_id
       AND v_run.version_id = p_version_id AND v_run.run_kind = p_run_kind THEN
      RETURN QUERY SELECT v_run.id, v_run.strategy_id, v_run.version_id,
        v_run.run_kind, v_run.idempotency_key, v_run.request_hash, v_run.created_at,
        v_run.manifest, v_run.result, v_run.provenance, true;
      RETURN;
    END IF;
    RAISE EXCEPTION 'idempotency key conflicts with stored run' USING ERRCODE = '40001';
  END IF;

  SELECT s.active_version_id INTO v_active_version_id
  FROM trade_x.strategy AS s WHERE s.id = p_strategy_id AND s.owner_id = v_owner_id FOR SHARE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy not found' USING ERRCODE = 'P0002';
  END IF;
  PERFORM 1 FROM trade_x.strategy_version AS v
  WHERE v.id = p_version_id AND v.strategy_id = p_strategy_id AND v.owner_id = v_owner_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'strategy version not found' USING ERRCODE = 'P0002';
  END IF;
  IF p_run_kind = 'forward' AND v_active_version_id IS DISTINCT FROM p_version_id THEN
    RAISE EXCEPTION 'forward run requires the active strategy version' USING ERRCODE = '22023';
  END IF;

  INSERT INTO trade_x.strategy_run
    (id, owner_id, strategy_id, version_id, run_kind, idempotency_key,
     request_hash, manifest, result, provenance)
  VALUES (p_run_id, v_owner_id, p_strategy_id, p_version_id, p_run_kind,
    p_idempotency_key, p_request_hash, p_manifest, p_result, p_provenance)
  ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS v_inserted = ROW_COUNT;
  IF v_inserted = 0 THEN
    SELECT r.* INTO v_run FROM trade_x.strategy_run AS r
    WHERE r.owner_id = v_owner_id AND r.idempotency_key = p_idempotency_key;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'run id or idempotency key conflict' USING ERRCODE = '40001';
    END IF;
    IF v_run.request_hash = p_request_hash AND v_run.strategy_id = p_strategy_id
       AND v_run.version_id = p_version_id AND v_run.run_kind = p_run_kind THEN
      RETURN QUERY SELECT v_run.id, v_run.strategy_id, v_run.version_id,
        v_run.run_kind, v_run.idempotency_key, v_run.request_hash, v_run.created_at,
        v_run.manifest, v_run.result, v_run.provenance, true;
      RETURN;
    END IF;
    RAISE EXCEPTION 'idempotency key conflicts with stored run' USING ERRCODE = '40001';
  END IF;
  RETURN QUERY SELECT r.id, r.strategy_id, r.version_id, r.run_kind,
    r.idempotency_key, r.request_hash, r.created_at,
    r.manifest, r.result, r.provenance, false
  FROM trade_x.strategy_run AS r WHERE r.id = p_run_id AND r.owner_id = v_owner_id;
END;
$$;

REVOKE ALL ON FUNCTION trade_x.strategy_lab_owner(bytea,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.create_strategy(bytea,uuid,uuid,uuid,text,integer,jsonb,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.append_strategy_version(bytea,uuid,uuid,bigint,text,uuid,integer,jsonb,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.promote_strategy_version(bytea,uuid,uuid,uuid,bigint,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.get_my_strategies(bytea,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.get_my_strategy(bytea,uuid,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.record_my_strategy_run(bytea,uuid,uuid,uuid,uuid,text,text,text,jsonb,jsonb,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.create_strategy(bytea,uuid,uuid,uuid,text,integer,jsonb,text) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.append_strategy_version(bytea,uuid,uuid,bigint,text,uuid,integer,jsonb,text,text) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.promote_strategy_version(bytea,uuid,uuid,uuid,bigint,text) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.get_my_strategies(bytea,uuid,integer) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.get_my_strategy(bytea,uuid,uuid) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.record_my_strategy_run(bytea,uuid,uuid,uuid,uuid,text,text,text,jsonb,jsonb,jsonb) TO trade_x_app_runtime;

SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES ('0002_strategy_lab', decode(current_setting('trade_x.migration_checksum'), 'hex'), session_user, 'applied');
