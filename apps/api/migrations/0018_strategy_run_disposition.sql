-- Logical owner-controlled backtest visibility, not physical erasure.
-- Existing immutable strategy_run IDs, hashes, payloads, and unique keys stay intact.
-- The old list/detail/replay signatures and result shapes deliberately remain unchanged.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
ALTER TABLE trade_x.strategy_run ADD UNIQUE(id,owner_id,strategy_id);
CREATE TABLE trade_x.strategy_run_disposition(
 run_id uuid NOT NULL, owner_id uuid NOT NULL, strategy_id uuid NOT NULL,
 revision bigint NOT NULL CHECK(revision>0 AND revision<=33),
 action text NOT NULL CHECK(action IN ('hide','expire_at')),
 expires_at timestamptz, recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 confirmed boolean NOT NULL CHECK(confirmed IS TRUE),
 PRIMARY KEY(run_id,revision),
 FOREIGN KEY(run_id,owner_id,strategy_id) REFERENCES trade_x.strategy_run(id,owner_id,strategy_id),
 CHECK((action='hide' AND expires_at IS NULL) OR
       (action='expire_at' AND revision<=32 AND expires_at IS NOT NULL AND isfinite(expires_at) AND expires_at>recorded_at AND expires_at<=recorded_at+interval '365 days'))
);
ALTER TABLE trade_x.strategy_run_disposition ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.strategy_run_disposition FORCE ROW LEVEL SECURITY;
CREATE POLICY owner_scope ON trade_x.strategy_run_disposition
 USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid)
 WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON trade_x.strategy_run_disposition
 FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
REVOKE ALL ON trade_x.strategy_run_disposition FROM PUBLIC,trade_x_app_runtime;
GRANT SELECT,INSERT ON trade_x.strategy_run_disposition TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.run_visible_at(p_owner uuid,p_id uuid,p_at timestamptz) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
 SELECT p_at IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM trade_x.strategy_run_disposition d
  WHERE d.owner_id=p_owner AND d.run_id=p_id AND
   (d.action='hide' OR (d.expires_at IS NOT NULL AND d.expires_at<=p_at))
 );
$$;
REVOKE ALL ON FUNCTION trade_x.run_visible_at(uuid,uuid,timestamptz) FROM PUBLIC,trade_x_app_runtime;

CREATE FUNCTION trade_x.run_retention_at(p_owner uuid,p_id uuid,p_kind text,p_at timestamptz) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE d trade_x.strategy_run_disposition%ROWTYPE;managed boolean;
BEGIN
 SELECT * INTO d FROM trade_x.strategy_run_disposition WHERE owner_id=p_owner AND run_id=p_id ORDER BY revision DESC LIMIT 1;
 managed:=p_kind='backtest' AND NOT EXISTS(SELECT 1 FROM trade_x.strategy_forward_checkpoint c WHERE c.owner_id=p_owner AND c.run_id=p_id);
 RETURN jsonb_build_object('revision',coalesce(d.revision,0),
 'state',CASE WHEN d.action='hide' THEN 'hidden' WHEN d.expires_at<=p_at THEN 'expired' ELSE 'visible' END,
 'expires_at',d.expires_at,'managed',managed,
 'read_only_reason',CASE WHEN managed THEN NULL ELSE 'forward_or_checkpoint_read_only' END,
 'physical_erasure_verified',false);
END$$;
REVOKE ALL ON FUNCTION trade_x.run_retention_at(uuid,uuid,text,timestamptz) FROM PUBLIC,trade_x_app_runtime;

CREATE FUNCTION trade_x.get_my_strategy_run_retention(p_session bytea,p_owner uuid,p_sid uuid,p_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;k text;at_time timestamptz;
BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 PERFORM pg_advisory_xact_lock_shared(hashtextextended('trade-x-run-history:'||own::text,0));
 PERFORM trade_x.strategy_lab_owner(p_session,p_owner);
 at_time:=clock_timestamp();
 SELECT r.run_kind INTO k FROM trade_x.strategy_run r WHERE r.id=p_id AND r.owner_id=own AND r.strategy_id=p_sid;
 IF NOT FOUND OR NOT trade_x.run_visible_at(own,p_id,at_time) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 RETURN trade_x.run_retention_at(own,p_id,k,at_time);
END$$;

CREATE FUNCTION trade_x.dispose_my_strategy_run(p_session bytea,p_owner uuid,p_sid uuid,p_id uuid,p_revision bigint,p_action text,p_expires timestamptz,p_confirm boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;k text;v jsonb;at_time timestamptz;
BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-run-history:'||own::text,0));
 PERFORM trade_x.strategy_lab_owner(p_session,p_owner);
 at_time:=clock_timestamp();
 SELECT r.run_kind INTO k FROM trade_x.strategy_run r WHERE r.id=p_id AND r.owner_id=own AND r.strategy_id=p_sid;
 IF NOT FOUND OR NOT trade_x.run_visible_at(own,p_id,at_time) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 v:=trade_x.run_retention_at(own,p_id,k,at_time);
 IF (v->>'managed')::boolean IS DISTINCT FROM TRUE THEN RAISE EXCEPTION 'forward run read only' USING ERRCODE='22023';END IF;
 IF p_revision IS NULL OR p_revision<0 OR p_revision IS DISTINCT FROM (v->>'revision')::bigint THEN RAISE EXCEPTION 'revision conflict' USING ERRCODE='40001';END IF;
 IF p_confirm IS DISTINCT FROM TRUE OR p_action IS NULL OR p_action NOT IN ('hide','expire_at')
 OR (p_action='hide' AND p_expires IS NOT NULL)
 OR (p_action='expire_at' AND (p_revision>=32 OR p_expires IS NULL OR NOT isfinite(p_expires) OR p_expires<=at_time OR p_expires>at_time+interval '365 days' OR ((v->>'expires_at') IS NOT NULL AND p_expires>=(v->>'expires_at')::timestamptz)))
 THEN RAISE EXCEPTION 'invalid disposition' USING ERRCODE='22023';END IF;
 INSERT INTO trade_x.strategy_run_disposition(run_id,owner_id,strategy_id,revision,action,expires_at,recorded_at,confirmed)
 VALUES(p_id,own,p_sid,p_revision+1,p_action,p_expires,at_time,TRUE);
 RETURN jsonb_build_object('revision',p_revision+1,'state',CASE WHEN p_action='hide' THEN 'hidden' ELSE 'visible' END,
 'expires_at',p_expires,'managed',true,'read_only_reason',NULL,'physical_erasure_verified',false);
END$$;

-- Single bounded page, matching legacy cursor, with additional metadata only
-- on the new native endpoint. Failed/hidden runs do not consume visible pages.
CREATE FUNCTION trade_x.list_my_visible_strategy_runs(p_session_hash bytea,p_expected_owner_id uuid,p_strategy_id uuid,
 p_after_created_at timestamptz,p_after_id uuid,p_limit integer)
RETURNS TABLE(run_id uuid,strategy_id uuid,version_id uuid,run_kind text,request_hash text,created_at timestamptz,retention jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;at_time timestamptz;
BEGIN
 own:=trade_x.strategy_lab_owner(p_session_hash,p_expected_owner_id);
 IF p_strategy_id IS NULL OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
 OR ((p_after_created_at IS NULL)<>(p_after_id IS NULL)) THEN RAISE EXCEPTION 'invalid strategy run cursor' USING ERRCODE='22023';END IF;
 PERFORM pg_advisory_xact_lock_shared(hashtextextended('trade-x-run-history:'||own::text,0));
 PERFORM trade_x.strategy_lab_owner(p_session_hash,p_expected_owner_id);
 at_time:=clock_timestamp();
 IF NOT EXISTS(SELECT 1 FROM trade_x.strategy s WHERE s.id=p_strategy_id AND s.owner_id=own)
 THEN RAISE EXCEPTION 'strategy not found' USING ERRCODE='P0002';END IF;
 RETURN QUERY SELECT r.id,r.strategy_id,r.version_id,r.run_kind,r.request_hash,r.created_at,trade_x.run_retention_at(own,r.id,r.run_kind,at_time)
 FROM trade_x.strategy_run r WHERE r.owner_id=own AND r.strategy_id=p_strategy_id
 AND (p_after_created_at IS NULL OR (r.created_at,r.id)<(p_after_created_at,p_after_id))
 AND trade_x.run_visible_at(own,r.id,at_time)
 ORDER BY r.created_at DESC,r.id DESC LIMIT p_limit+1;
END$$;
CREATE OR REPLACE FUNCTION trade_x.list_my_strategy_runs(p_session_hash bytea,p_expected_owner_id uuid,p_strategy_id uuid,
 p_after_created_at timestamptz,p_after_id uuid,p_limit integer)
RETURNS TABLE(run_id uuid,strategy_id uuid,version_id uuid,run_kind text,request_hash text,created_at timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
 SELECT x.run_id,x.strategy_id,x.version_id,x.run_kind,x.request_hash,x.created_at
 FROM trade_x.list_my_visible_strategy_runs(p_session_hash,p_expected_owner_id,p_strategy_id,p_after_created_at,p_after_id,p_limit) x
 ORDER BY x.created_at DESC,x.run_id DESC;
$$;
REVOKE ALL ON FUNCTION trade_x.get_my_strategy_run_retention(bytea,uuid,uuid,uuid),trade_x.dispose_my_strategy_run(bytea,uuid,uuid,uuid,bigint,text,timestamptz,boolean),trade_x.list_my_visible_strategy_runs(bytea,uuid,uuid,timestamptz,uuid,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.get_my_strategy_run_retention(bytea,uuid,uuid,uuid),trade_x.dispose_my_strategy_run(bytea,uuid,uuid,uuid,bigint,text,timestamptz,boolean),trade_x.list_my_visible_strategy_runs(bytea,uuid,uuid,timestamptz,uuid,integer) TO trade_x_app_runtime;

CREATE OR REPLACE FUNCTION trade_x.record_my_strategy_run(p_session_hash bytea, p_expected_owner_id uuid, p_run_id uuid,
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

  -- Serialize owner-key replay with one-way disposition. A hidden or expired
  -- row still owns its original ID and idempotency key.
  PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-run-history:'||v_owner_id::text,0));
  PERFORM trade_x.strategy_lab_owner(p_session_hash,p_expected_owner_id);
  SELECT r.* INTO v_run FROM trade_x.strategy_run AS r
  WHERE r.owner_id = v_owner_id AND r.idempotency_key = p_idempotency_key;
  IF FOUND THEN
    IF NOT trade_x.run_visible_at(v_owner_id,v_run.id,clock_timestamp()) THEN
      RAISE EXCEPTION 'strategy run not found' USING ERRCODE='P0002';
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
    IF NOT trade_x.run_visible_at(v_owner_id,v_run.id,clock_timestamp()) THEN
      RAISE EXCEPTION 'strategy run not found' USING ERRCODE='P0002';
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

CREATE OR REPLACE FUNCTION trade_x.get_my_strategy_run_detail(p_session_hash bytea, p_expected_owner_id uuid,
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
  PERFORM pg_advisory_xact_lock_shared(hashtextextended('trade-x-run-history:'||v_owner_id::text,0));
  PERFORM trade_x.strategy_lab_owner(p_session_hash,p_expected_owner_id);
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
    AND run_row.id = p_run_id
    AND trade_x.run_visible_at(v_owner_id,run_row.id,clock_timestamp());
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

-- CREATE OR REPLACE preserves prior grants; explicitly deny generic runtime
-- recorder (only the 0008 backtest wrapper is callable by runtime).
REVOKE ALL ON FUNCTION trade_x.record_my_strategy_run(bytea,uuid,uuid,uuid,uuid,text,text,text,jsonb,jsonb,jsonb) FROM PUBLIC,trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state)
 VALUES('0018_strategy_run_disposition',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
