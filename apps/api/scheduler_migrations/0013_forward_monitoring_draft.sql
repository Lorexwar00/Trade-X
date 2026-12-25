-- DORMANT operator-only companion to 0010; not in normal migration glob.
-- Internal metadata alerts/status only. No external send, no new capture path.
SET LOCAL ROLE trade_x_schema_owner;
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
CREATE TABLE trade_x.forward_alert_policy(
 owner_id uuid NOT NULL,strategy_id uuid NOT NULL,version_id uuid NOT NULL,revision bigint NOT NULL CHECK(revision>=1),
 enabled boolean NOT NULL DEFAULT false,candidate_min integer NOT NULL CHECK(candidate_min BETWEEN 1 AND 10000),cooldown_seconds integer NOT NULL CHECK(cooldown_seconds BETWEEN 60 AND 86400),muted_until timestamptz,updated_at timestamptz NOT NULL,
 PRIMARY KEY(owner_id,strategy_id,version_id),FOREIGN KEY(version_id,strategy_id,owner_id) REFERENCES trade_x.strategy_version(id,strategy_id,owner_id)
);
CREATE TABLE trade_x.forward_internal_alert(
 id uuid PRIMARY KEY,owner_id uuid NOT NULL,strategy_id uuid NOT NULL,version_id uuid NOT NULL,
 event_key text NOT NULL CHECK(event_key~'^[0-9a-f]{64}$'),category text NOT NULL CHECK(category IN ('candidate','quality_error','job_failed')),
 source_kind text NOT NULL CHECK(source_kind IN ('scheduler_status','verified_observed_aggregate')),reason_code text NOT NULL CHECK(reason_code~'^[a-z0-9_]{1,96}$'),available_at timestamptz NOT NULL,expires_at timestamptz NOT NULL,read_at timestamptz,
 CHECK(expires_at=available_at+interval '30 days' AND (read_at IS NULL OR read_at>=available_at)),UNIQUE(owner_id,strategy_id,version_id,event_key,category),FOREIGN KEY(version_id,strategy_id,owner_id) REFERENCES trade_x.strategy_version(id,strategy_id,owner_id)
);
CREATE INDEX forward_internal_alert_lookup ON trade_x.forward_internal_alert(owner_id,strategy_id,version_id,category,available_at DESC);
ALTER TABLE trade_x.forward_alert_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_alert_policy FORCE ROW LEVEL SECURITY;
CREATE POLICY forward_alert_policy_trusted ON trade_x.forward_alert_policy TO trade_x_foundation_function_owner,trade_x_schema_owner USING(true) WITH CHECK(true);
ALTER TABLE trade_x.forward_internal_alert ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_internal_alert FORCE ROW LEVEL SECURITY;
CREATE POLICY forward_internal_alert_trusted ON trade_x.forward_internal_alert TO trade_x_foundation_function_owner,trade_x_schema_owner USING(true) WITH CHECK(true);
REVOKE ALL ON trade_x.forward_alert_policy,trade_x.forward_internal_alert FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;
GRANT SELECT,INSERT,UPDATE ON trade_x.forward_alert_policy TO trade_x_foundation_function_owner;
GRANT SELECT,INSERT,UPDATE(read_at),DELETE ON trade_x.forward_internal_alert TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.set_my_forward_alert_policy(p_session bytea,p_owner uuid,p_strategy uuid,p_version uuid,p_revision bigint,p_enabled boolean,p_candidate_min integer,p_cooldown integer,p_muted_until timestamptz)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE owner uuid; active uuid; archived timestamptz; prev trade_x.forward_alert_policy%ROWTYPE; now_at timestamptz;
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF NOT trade_x.lock_active_forward_owner(owner) THEN RAISE EXCEPTION 'unauthenticated' USING ERRCODE='28000'; END IF;
 IF p_strategy IS NULL OR p_version IS NULL OR p_revision IS NULL OR p_revision<0 OR p_enabled IS NULL OR p_candidate_min IS NULL OR p_candidate_min NOT BETWEEN 1 AND 10000 OR p_cooldown IS NULL OR p_cooldown NOT BETWEEN 60 AND 86400 THEN RAISE EXCEPTION 'invalid explicit internal alert policy' USING ERRCODE='22023'; END IF;
 SELECT s.active_version_id,s.archived_at INTO active,archived FROM trade_x.strategy s WHERE s.owner_id=owner AND s.id=p_strategy FOR UPDATE;
 IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM trade_x.strategy_version v WHERE v.owner_id=owner AND v.strategy_id=p_strategy AND v.id=p_version) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 IF p_enabled AND (archived IS NOT NULL OR active IS DISTINCT FROM p_version) THEN RAISE EXCEPTION 'active unarchived version required' USING ERRCODE='22023'; END IF;
 now_at:=clock_timestamp();IF p_muted_until IS NOT NULL AND (p_muted_until<=now_at OR p_muted_until>now_at+interval '30 days') THEN RAISE EXCEPTION 'bounded mute interval' USING ERRCODE='22023'; END IF;
 SELECT p.* INTO prev FROM trade_x.forward_alert_policy p WHERE (p.owner_id,p.strategy_id,p.version_id)=(owner,p_strategy,p_version) FOR UPDATE;
 IF FOUND THEN
  IF prev.revision<>p_revision THEN RAISE EXCEPTION 'alert policy conflict' USING ERRCODE='40001'; END IF;
  UPDATE trade_x.forward_alert_policy p SET revision=p.revision+1,enabled=p_enabled,candidate_min=p_candidate_min,cooldown_seconds=p_cooldown,muted_until=p_muted_until,updated_at=now_at WHERE (p.owner_id,p.strategy_id,p.version_id)=(owner,p_strategy,p_version) RETURNING * INTO prev;
 ELSE
  IF p_revision<>0 THEN RAISE EXCEPTION 'alert policy conflict' USING ERRCODE='40001'; END IF;
  IF (SELECT count(*) FROM trade_x.forward_alert_policy p WHERE p.owner_id=owner AND p.strategy_id=p_strategy)>=32 THEN RAISE EXCEPTION 'alert policy cap' USING ERRCODE='22023'; END IF;
  INSERT INTO trade_x.forward_alert_policy VALUES(owner,p_strategy,p_version,1,p_enabled,p_candidate_min,p_cooldown,p_muted_until,now_at) RETURNING * INTO prev;
 END IF;
 RETURN to_jsonb(prev)-'owner_id';
END $$;
REVOKE ALL ON FUNCTION trade_x.set_my_forward_alert_policy(bytea,uuid,uuid,uuid,bigint,boolean,integer,integer,timestamptz) FROM PUBLIC,trade_x_forward_worker;
GRANT EXECUTE ON FUNCTION trade_x.set_my_forward_alert_policy(bytea,uuid,uuid,uuid,bigint,boolean,integer,integer,timestamptz) TO trade_x_app_runtime;

CREATE FUNCTION trade_x.emit_internal_forward_alert(p_owner uuid,p_strategy uuid,p_version uuid,p_event text,p_category text,p_source text,p_reason text,p_count integer)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE pol trade_x.forward_alert_policy%ROWTYPE; now_at timestamptz:=clock_timestamp();
BEGIN
 IF p_category NOT IN ('candidate','quality_error','job_failed') OR p_event !~ '^[0-9a-f]{64}$' OR p_reason !~ '^[a-z0-9_]{1,96}$' OR NOT trade_x.lock_active_forward_owner(p_owner) THEN RETURN; END IF;
 SELECT p.* INTO pol FROM trade_x.forward_alert_policy p WHERE (p.owner_id,p.strategy_id,p.version_id)=(p_owner,p_strategy,p_version) FOR UPDATE;
 IF NOT FOUND OR NOT pol.enabled OR (pol.muted_until IS NOT NULL AND pol.muted_until>now_at) OR (p_category='candidate' AND (p_count IS NULL OR p_count<pol.candidate_min OR p_source<>'verified_observed_aggregate')) THEN RETURN; END IF;
 IF EXISTS(SELECT 1 FROM trade_x.forward_internal_alert a WHERE (a.owner_id,a.strategy_id,a.version_id,a.category)=(p_owner,p_strategy,p_version,p_category) AND a.available_at>now_at-make_interval(secs=>pol.cooldown_seconds)) THEN RETURN; END IF;
 -- A bounded metadata log; no raw payload, metric, webhook or user target.
 IF (SELECT count(*) FROM trade_x.forward_internal_alert a WHERE (a.owner_id,a.strategy_id,a.version_id)=(p_owner,p_strategy,p_version))>=512 THEN RETURN; END IF;
 INSERT INTO trade_x.forward_internal_alert VALUES(gen_random_uuid(),p_owner,p_strategy,p_version,p_event,p_category,p_source,p_reason,now_at,now_at+interval '30 days',NULL) ON CONFLICT(owner_id,strategy_id,version_id,event_key,category) DO NOTHING;
END $$;
REVOKE ALL ON FUNCTION trade_x.emit_internal_forward_alert(uuid,uuid,uuid,text,text,text,text,integer) FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;
CREATE FUNCTION trade_x.forward_job_alert_trigger()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE accepted integer;
BEGIN
 IF OLD.state=NEW.state THEN RETURN NEW; END IF;
 IF NEW.state='excluded' THEN
   PERFORM trade_x.emit_internal_forward_alert(NEW.owner_id,NEW.strategy_id,NEW.version_id,NEW.work_key,'job_failed','scheduler_status','job_excluded',NULL);
 ELSIF NEW.state='completed' THEN
   SELECT CASE WHEN jsonb_typeof(r.result->'evaluation'->'sample_count')='number' AND jsonb_typeof(r.result->'evaluation'->'scored_count')='number' AND jsonb_typeof(r.result->'evaluation'->'accepted_count')='number' AND (r.result->'evaluation'->>'sample_count')~'^(0|[1-9][0-9]{0,8})$' AND (r.result->'evaluation'->>'scored_count')~'^(0|[1-9][0-9]{0,8})$' AND (r.result->'evaluation'->>'accepted_count')~'^(0|[1-9][0-9]{0,8})$' THEN CASE WHEN (r.result->'evaluation'->>'accepted_count')::bigint<=(r.result->'evaluation'->>'scored_count')::bigint AND (r.result->'evaluation'->>'scored_count')::bigint<=(r.result->'evaluation'->>'sample_count')::bigint THEN (r.result->'evaluation'->>'accepted_count')::integer END END INTO accepted
   FROM trade_x.strategy_run r WHERE r.owner_id=NEW.owner_id AND r.id=NEW.run_id AND r.version_id=NEW.version_id AND r.provenance->>'capture_mode'='as_observed' AND r.result->'synthetic'='false'::jsonb;
   IF accepted IS NOT NULL THEN PERFORM trade_x.emit_internal_forward_alert(NEW.owner_id,NEW.strategy_id,NEW.version_id,NEW.work_key,'candidate','verified_observed_aggregate','known_candidate_count',accepted); END IF;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION trade_x.forward_job_alert_trigger() FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;
CREATE FUNCTION trade_x.forward_schedule_alert_trigger()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,trade_x,pg_temp AS $$
BEGIN
 IF OLD.enabled AND NOT NEW.enabled AND NEW.pause_reason NOT IN ('owner_disabled','owner_inactive','strategy_archived','version_changed') THEN
  PERFORM trade_x.emit_internal_forward_alert(NEW.owner_id,NEW.strategy_id,NEW.version_id,encode(sha256(convert_to(jsonb_build_object('schedule',NEW.id,'window',NEW.next_window_start,'reason',NEW.pause_reason)::text,'UTF8')),'hex'),'quality_error','scheduler_status','schedule_paused',NULL);
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION trade_x.forward_schedule_alert_trigger() FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;
CREATE FUNCTION trade_x.get_my_forward_dashboard(p_session bytea,p_owner uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE owner uuid; schedules jsonb; jobs jsonb; alerts jsonb; policies jsonb; now_at timestamptz:=statement_timestamp();
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session,p_owner);
 SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO schedules FROM (
  SELECT s.id,s.strategy_id,s.version_id,s.market,s.session_key,s.enabled,s.first_window_start,s.next_window_start,s.cadence_seconds,s.consented_at,s.consent_until,s.consent_revoked_at,s.pause_reason,s.missing_capture_attempts,s.capture_retry_after,
    g.source_id,g.feed_id,g.instrument_id,g.enabled AS grant_enabled,g.rights_until,g.storage_until,g.capture_verified,g.backup_isolation_verified,
    c.captured_at,c.observed_through,c.latest_available_at,c.retention_until,c.payload_purged_at,CASE WHEN c.id IS NULL THEN 'no_capture' WHEN c.payload_purged_at IS NOT NULL THEN 'purged' WHEN c.retention_until<=now_at OR NOT g.enabled OR g.rights_until<=now_at OR g.storage_until<=now_at OR s.consent_until<=now_at OR s.consent_revoked_at IS NOT NULL OR NOT g.capture_verified OR NOT g.derived_retention_permanent OR NOT g.backup_isolation_verified OR c.source_id IS DISTINCT FROM g.source_id OR g.version_hash IS DISTINCT FROM s.version_hash OR c.scope_ok IS DISTINCT FROM true THEN 'expired_or_revoked' ELSE 'declared_capture_metadata_only' END AS capture_status
  FROM trade_x.forward_schedule s JOIN trade_x.forward_capture_grant g ON (g.owner_id,g.strategy_id,g.version_id,g.market,g.session_key)=(s.owner_id,s.strategy_id,s.version_id,s.market,s.session_key)
  LEFT JOIN LATERAL(SELECT c0.id,c0.source_id,trade_x.forward_payload_scope_ok(c0.payload,g,s.version_hash) AS scope_ok,c0.captured_at,c0.observed_through,c0.latest_available_at,c0.retention_until,c0.payload_purged_at FROM trade_x.forward_capture_snapshot c0 WHERE c0.schedule_id=s.id AND (c0.owner_id,c0.strategy_id,c0.version_id,c0.market,c0.session_key)=(s.owner_id,s.strategy_id,s.version_id,s.market,s.session_key) ORDER BY c0.captured_at DESC,c0.id DESC LIMIT 1)c ON true
  WHERE s.owner_id=owner ORDER BY s.consented_at DESC,s.id LIMIT 32)x;
 SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO jobs FROM (SELECT j.id,j.schedule_id,j.strategy_id,j.version_id,j.market,j.session_key,j.window_start,j.window_end,j.state,j.attempts,j.completed_at,j.failure_reason,j.lease_expires FROM trade_x.forward_job j WHERE j.owner_id=owner ORDER BY j.window_end DESC,j.id LIMIT 64)x;
 SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO alerts FROM (SELECT a.id,a.strategy_id,a.version_id,a.category,a.source_kind,a.reason_code,a.available_at,a.expires_at,a.read_at FROM trade_x.forward_internal_alert a WHERE a.owner_id=owner AND a.expires_at>now_at ORDER BY a.available_at DESC,a.id LIMIT 64)x;
 SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO policies FROM (SELECT p.strategy_id,p.version_id,p.revision,p.enabled,p.candidate_min,p.cooldown_seconds,p.muted_until,p.updated_at FROM trade_x.forward_alert_policy p WHERE p.owner_id=owner ORDER BY p.updated_at DESC,p.strategy_id,p.version_id LIMIT 32)x;
 RETURN jsonb_build_object('draft_installed',true,'checked_at',now_at,'schedules',schedules,'jobs',jobs,'alerts',alerts,'alert_policies',policies,'page_caps',jsonb_build_object('schedules',32,'jobs',64,'alerts',64,'alert_policies',32));
END $$;
REVOKE ALL ON FUNCTION trade_x.get_my_forward_dashboard(bytea,uuid) FROM PUBLIC,trade_x_forward_worker;
GRANT EXECUTE ON FUNCTION trade_x.get_my_forward_dashboard(bytea,uuid) TO trade_x_app_runtime;
CREATE FUNCTION trade_x.ack_my_forward_alert(p_session bytea,p_owner uuid,p_alert uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE owner uuid; affected boolean;
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session,p_owner);
 UPDATE trade_x.forward_internal_alert a SET read_at=coalesce(a.read_at,statement_timestamp()) WHERE a.owner_id=owner AND a.id=p_alert AND a.expires_at>statement_timestamp();affected:=FOUND;RETURN affected;
END $$;
REVOKE ALL ON FUNCTION trade_x.ack_my_forward_alert(bytea,uuid,uuid) FROM PUBLIC,trade_x_forward_worker;
GRANT EXECUTE ON FUNCTION trade_x.ack_my_forward_alert(bytea,uuid,uuid) TO trade_x_app_runtime;
CREATE FUNCTION trade_x.purge_expired_forward_alerts(p_limit integer)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE n integer;
BEGIN
 IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 500 THEN RAISE EXCEPTION 'bounded purge' USING ERRCODE='22023'; END IF;
 WITH doomed AS(SELECT a.id FROM trade_x.forward_internal_alert a WHERE a.expires_at<=statement_timestamp() OR NOT trade_x.lock_active_forward_owner(a.owner_id) ORDER BY a.expires_at,a.id LIMIT p_limit FOR UPDATE OF a SKIP LOCKED)
 DELETE FROM trade_x.forward_internal_alert a USING doomed d WHERE a.id=d.id;GET DIAGNOSTICS n=ROW_COUNT;RETURN n;
END $$;
REVOKE ALL ON FUNCTION trade_x.purge_expired_forward_alerts(integer) FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;
GRANT EXECUTE ON FUNCTION trade_x.purge_expired_forward_alerts(integer) TO trade_x_schema_owner;
-- Triggers execute only through existing trusted draft transitions. Schema
-- owner needs EXECUTE on trigger function solely for creation, no app grant.
GRANT EXECUTE ON FUNCTION trade_x.forward_job_alert_trigger(),trade_x.forward_schedule_alert_trigger() TO trade_x_schema_owner;
SET LOCAL ROLE trade_x_schema_owner;
CREATE TRIGGER forward_job_internal_alert AFTER UPDATE ON trade_x.forward_job FOR EACH ROW EXECUTE FUNCTION trade_x.forward_job_alert_trigger();
CREATE TRIGGER forward_schedule_internal_alert AFTER UPDATE ON trade_x.forward_schedule FOR EACH ROW EXECUTE FUNCTION trade_x.forward_schedule_alert_trigger();
RESET ROLE;
