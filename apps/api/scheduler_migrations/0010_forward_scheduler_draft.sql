-- DORMANT DRAFT. Operator-only, not covered by normal migration glob.
-- Requires actual observed ingestion/rights, separately provisioned worker DB principal, and explicit release approval.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;
DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='trade_x_forward_worker' AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls) THEN
   RAISE EXCEPTION 'safe NOLOGIN forward worker capability role must be provisioned by operator';
 END IF;
END $$;
GRANT USAGE ON SCHEMA trade_x TO trade_x_forward_worker;

-- Operator/capture-admin trust boundary. No app or scheduler-role write access.
CREATE TABLE trade_x.forward_capture_grant (
 owner_id uuid NOT NULL, strategy_id uuid NOT NULL, version_id uuid NOT NULL,
 version_hash text NOT NULL CHECK (version_hash ~ '^[0-9a-f]{64}$'),
 market text NOT NULL CHECK (market ~ '^[A-Z0-9][A-Z0-9._-]{0,31}$'),
 session_key text NOT NULL CHECK (length(session_key) BETWEEN 1 AND 128),
 source_id text NOT NULL CHECK (length(source_id) BETWEEN 1 AND 160),
 feed_id text NOT NULL CHECK (length(feed_id) BETWEEN 1 AND 160),
 instrument_id text NOT NULL CHECK (length(instrument_id) BETWEEN 1 AND 160),
 capture_reference text NOT NULL CHECK(length(btrim(capture_reference)) BETWEEN 1 AND 256),
 clock_reference text NOT NULL CHECK(length(btrim(clock_reference)) BETWEEN 1 AND 256),
 calendar_reference text NOT NULL CHECK(length(btrim(calendar_reference)) BETWEEN 1 AND 256),
 backup_isolation_verified boolean NOT NULL DEFAULT false,
 rights_reference text NOT NULL CHECK (length(rights_reference) BETWEEN 1 AND 256),
 rights_valid_from timestamptz NOT NULL, rights_until timestamptz NOT NULL,
 storage_until timestamptz NOT NULL,
 CHECK(rights_valid_from<rights_until AND rights_valid_from<storage_until),
 derived_retention_permanent boolean NOT NULL DEFAULT false,
 derived_retention_reference text,
 capture_verified boolean NOT NULL DEFAULT false,
 enabled boolean NOT NULL DEFAULT false,
 CHECK ((derived_retention_permanent AND derived_retention_reference IS NOT NULL AND length(btrim(derived_retention_reference)) BETWEEN 1 AND 256)
    OR (NOT derived_retention_permanent AND derived_retention_reference IS NULL)),
 PRIMARY KEY(owner_id,strategy_id,version_id,market,session_key),
 FOREIGN KEY(version_id,strategy_id,owner_id) REFERENCES trade_x.strategy_version(id,strategy_id,owner_id)
);
CREATE TABLE trade_x.forward_capture_snapshot (
 id uuid PRIMARY KEY, schedule_id uuid NOT NULL,
 owner_id uuid NOT NULL, strategy_id uuid NOT NULL, version_id uuid NOT NULL,
 market text NOT NULL, session_key text NOT NULL, source_id text NOT NULL,
 window_start timestamptz NOT NULL, window_end timestamptz NOT NULL,
 observed_through timestamptz NOT NULL, captured_at timestamptz NOT NULL,
 latest_available_at timestamptz NOT NULL, retention_until timestamptz NOT NULL,
 snapshot_hash text NOT NULL CHECK (snapshot_hash ~ '^[0-9a-f]{64}$'),
 payload jsonb, payload_purged_at timestamptz,
 CHECK((payload IS NOT NULL AND jsonb_typeof(payload)='object' AND octet_length(payload::text)<=1000000 AND payload_purged_at IS NULL) OR (payload IS NULL AND payload_purged_at IS NOT NULL)),
 CHECK (window_start<window_end AND window_end<=observed_through AND observed_through<=captured_at AND latest_available_at<=captured_at AND retention_until>captured_at),
 UNIQUE(owner_id,strategy_id,version_id,market,session_key,window_start,window_end),
 FOREIGN KEY(owner_id,strategy_id,version_id,market,session_key) REFERENCES trade_x.forward_capture_grant(owner_id,strategy_id,version_id,market,session_key)
);
CREATE TABLE trade_x.forward_schedule (
 id uuid PRIMARY KEY, owner_id uuid NOT NULL, strategy_id uuid NOT NULL, version_id uuid NOT NULL,
 version_hash text NOT NULL CHECK(version_hash ~ '^[0-9a-f]{64}$'), market text NOT NULL, session_key text NOT NULL,
 cadence_seconds integer NOT NULL CHECK(cadence_seconds BETWEEN 60 AND 86400),
 first_window_start timestamptz NOT NULL,next_window_start timestamptz NOT NULL, enabled boolean NOT NULL DEFAULT true,
 missing_capture_attempts smallint NOT NULL DEFAULT 0 CHECK(missing_capture_attempts BETWEEN 0 AND 3),
 capture_retry_after timestamptz,
 pause_reason text,
 consented_at timestamptz NOT NULL DEFAULT statement_timestamp(), consent_until timestamptz NOT NULL, consent_revoked_at timestamptz, disabled_at timestamptz,
 CHECK(consented_at<consent_until AND consent_until<=consented_at+interval '30 days'),
 CHECK ((enabled AND disabled_at IS NULL AND pause_reason IS NULL AND consent_revoked_at IS NULL) OR (NOT enabled AND disabled_at IS NOT NULL AND pause_reason IS NOT NULL)),
 CHECK(consent_revoked_at IS NULL OR consent_revoked_at>=consented_at),
 CHECK(first_window_start>=consented_at AND next_window_start>=first_window_start AND mod(extract(epoch FROM (next_window_start-first_window_start)),cadence_seconds)=0),
 UNIQUE(id,owner_id,strategy_id,version_id,market,session_key),
 FOREIGN KEY(owner_id,strategy_id,version_id,market,session_key) REFERENCES trade_x.forward_capture_grant(owner_id,strategy_id,version_id,market,session_key)
);
ALTER TABLE trade_x.forward_capture_snapshot ADD CONSTRAINT forward_capture_schedule_exact_scope FOREIGN KEY(schedule_id,owner_id,strategy_id,version_id,market,session_key) REFERENCES trade_x.forward_schedule(id,owner_id,strategy_id,version_id,market,session_key);
CREATE UNIQUE INDEX forward_schedule_one_enabled_strategy ON trade_x.forward_schedule(owner_id,strategy_id) WHERE enabled;
CREATE INDEX forward_schedule_due_idx ON trade_x.forward_schedule(next_window_start,id) WHERE enabled;
CREATE TABLE trade_x.forward_job (
 id uuid PRIMARY KEY, schedule_id uuid NOT NULL REFERENCES trade_x.forward_schedule(id),
 owner_id uuid NOT NULL, strategy_id uuid NOT NULL, version_id uuid NOT NULL,
 capture_id uuid NOT NULL REFERENCES trade_x.forward_capture_snapshot(id),
 window_start timestamptz NOT NULL, window_end timestamptz NOT NULL,
 market text NOT NULL, session_key text NOT NULL,
 work_key text NOT NULL CHECK(work_key ~ '^[0-9a-f]{64}$'), run_id uuid NOT NULL UNIQUE,
 request_fingerprint text NOT NULL CHECK(request_fingerprint ~ '^[0-9a-f]{64}$'),
 lease_token uuid NOT NULL, lease_expires timestamptz NOT NULL,
 attempts integer NOT NULL CHECK(attempts BETWEEN 1 AND 3),
 state text NOT NULL CHECK(state IN ('leased','completed','excluded')),
 result_hash text CHECK(result_hash ~ '^[0-9a-f]{64}$'),
 completed_at timestamptz, failure_reason text,
 CHECK(window_start<window_end),
 CHECK((state='leased' AND result_hash IS NULL AND completed_at IS NULL AND failure_reason IS NULL)
    OR (state='completed' AND result_hash IS NOT NULL AND completed_at IS NOT NULL AND failure_reason IS NULL)
    OR (state='excluded' AND completed_at IS NOT NULL AND failure_reason IS NOT NULL)),
 UNIQUE(schedule_id,window_start,window_end), UNIQUE(owner_id,work_key),
 FOREIGN KEY(version_id,strategy_id,owner_id) REFERENCES trade_x.strategy_version(id,strategy_id,owner_id)
);

-- No direct access by runtime or worker. Trusted definer sees queue metadata,
-- owner-scoped strategy/run access still uses established transaction-local RLS context.
ALTER TABLE trade_x.forward_capture_grant ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_capture_grant FORCE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_capture_snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_capture_snapshot FORCE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_schedule ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_schedule FORCE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_job ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.forward_job FORCE ROW LEVEL SECURITY;
CREATE POLICY forward_grant_trusted ON trade_x.forward_capture_grant TO trade_x_foundation_function_owner,trade_x_schema_owner USING(true) WITH CHECK(true);
CREATE POLICY forward_snapshot_trusted ON trade_x.forward_capture_snapshot TO trade_x_foundation_function_owner,trade_x_schema_owner USING(true) WITH CHECK(true);
CREATE POLICY forward_schedule_trusted ON trade_x.forward_schedule TO trade_x_foundation_function_owner,trade_x_schema_owner USING(true) WITH CHECK(true);
CREATE POLICY forward_job_trusted ON trade_x.forward_job TO trade_x_foundation_function_owner,trade_x_schema_owner USING(true) WITH CHECK(true);
REVOKE ALL ON trade_x.forward_capture_grant,trade_x.forward_capture_snapshot,trade_x.forward_schedule,trade_x.forward_job FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;
GRANT SELECT ON trade_x.forward_capture_grant,trade_x.forward_capture_snapshot TO trade_x_foundation_function_owner;
GRANT UPDATE (enabled) ON trade_x.forward_capture_grant TO trade_x_foundation_function_owner;
GRANT UPDATE (payload,payload_purged_at) ON trade_x.forward_capture_snapshot TO trade_x_foundation_function_owner;
GRANT SELECT,INSERT,UPDATE ON trade_x.forward_schedule,trade_x.forward_job TO trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.forward_capture_one_way_purge_guard()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,trade_x,pg_temp AS $$
BEGIN
 IF OLD.payload IS NULL OR OLD.payload_purged_at IS NOT NULL OR NEW.payload IS NOT NULL OR NEW.payload_purged_at IS NULL
   OR (NEW.id,NEW.schedule_id,NEW.owner_id,NEW.strategy_id,NEW.version_id,NEW.market,NEW.session_key,NEW.source_id,
       NEW.window_start,NEW.window_end,NEW.observed_through,NEW.captured_at,NEW.latest_available_at,
       NEW.retention_until,NEW.snapshot_hash)
      IS DISTINCT FROM
      (OLD.id,OLD.schedule_id,OLD.owner_id,OLD.strategy_id,OLD.version_id,OLD.market,OLD.session_key,OLD.source_id,
       OLD.window_start,OLD.window_end,OLD.observed_through,OLD.captured_at,OLD.latest_available_at,
       OLD.retention_until,OLD.snapshot_hash) THEN
   RAISE EXCEPTION 'capture payload permits only one-way purge' USING ERRCODE='55000';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER forward_capture_payload_one_way_purge
 BEFORE UPDATE ON trade_x.forward_capture_snapshot
 FOR EACH ROW EXECUTE FUNCTION trade_x.forward_capture_one_way_purge_guard();
REVOKE ALL ON FUNCTION trade_x.forward_capture_one_way_purge_guard() FROM PUBLIC;

-- Narrow identity helper: the identity-function owner can lock and return only
-- an active/inactive bit, not profile, email, session, or provider data.
-- UPDATE(status) is granted only so SELECT FOR SHARE can serialize a check
-- against owner disablement; no callable API exposes a status mutation.
GRANT UPDATE (status) ON trade_x.app_user TO trade_x_identity_function_owner;
SET LOCAL ROLE trade_x_identity_function_owner;
CREATE FUNCTION trade_x.lock_active_forward_owner(p_owner uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE active boolean;
BEGIN
 IF p_owner IS NULL THEN RETURN false; END IF;
 SELECT u.status='active' INTO active FROM trade_x.app_user u WHERE u.id=p_owner FOR SHARE;
 RETURN coalesce(active,false);
END $$;
REVOKE ALL ON FUNCTION trade_x.lock_active_forward_owner(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.lock_active_forward_owner(uuid) TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_schema_owner;

SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.purge_expired_forward_capture_payloads(p_limit integer)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE purged integer; now_at timestamptz:=statement_timestamp();
BEGIN
 IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 500 THEN
   RAISE EXCEPTION 'bounded purge batch required' USING ERRCODE='22023';
 END IF;
 WITH doomed AS (
   SELECT c.id
   FROM trade_x.forward_capture_snapshot c
   LEFT JOIN trade_x.forward_capture_grant g
     ON (g.owner_id,g.strategy_id,g.version_id,g.market,g.session_key)=(c.owner_id,c.strategy_id,c.version_id,c.market,c.session_key)
   LEFT JOIN trade_x.forward_schedule s ON s.id=c.schedule_id
   WHERE c.payload IS NOT NULL
     AND (s.id IS NULL OR s.consent_revoked_at IS NOT NULL OR s.consent_until<=now_at OR c.window_start<s.first_window_start OR mod(extract(epoch FROM (c.window_start-s.first_window_start)),s.cadence_seconds)<>0 OR c.window_end>=s.consent_until OR c.window_end-c.window_start<>make_interval(secs=>s.cadence_seconds) OR c.retention_until>s.consent_until OR c.retention_until>least(g.rights_until,g.storage_until) OR c.window_start<g.rights_valid_from OR c.retention_until<=now_at OR g.enabled IS DISTINCT FROM true OR g.rights_until<=now_at OR g.storage_until<=now_at OR g.capture_verified IS DISTINCT FROM true OR g.derived_retention_permanent IS DISTINCT FROM true OR g.backup_isolation_verified IS DISTINCT FROM true OR c.source_id IS DISTINCT FROM g.source_id OR g.version_hash IS DISTINCT FROM s.version_hash OR NOT trade_x.forward_payload_scope_ok(c.payload,g,s.version_hash) OR NOT trade_x.lock_active_forward_owner(c.owner_id))
   ORDER BY c.retention_until,c.id
   LIMIT p_limit
   FOR UPDATE OF c SKIP LOCKED
 )
 UPDATE trade_x.forward_capture_snapshot c
 SET payload=NULL,payload_purged_at=now_at
 FROM doomed d WHERE c.id=d.id;
 GET DIAGNOSTICS purged=ROW_COUNT;
 RETURN purged;
END $$;
REVOKE ALL ON FUNCTION trade_x.purge_expired_forward_capture_payloads(integer) FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;

-- Integrity only: future trusted collector must independently prove receipt,
-- event sequence, clock, calendar and license before administrative insertion.
-- No client or worker can mark a payload trusted. No actual collector installed.
CREATE FUNCTION trade_x.forward_payload_scope_ok(p jsonb,g trade_x.forward_capture_grant,v_hash text)
RETURNS boolean LANGUAGE plpgsql SET search_path=pg_catalog,trade_x,pg_temp AS $$
BEGIN
 RETURN coalesce(jsonb_typeof(p)='object' AND p->>'evidence_mode'='as_observed'
  AND p->>'source_id'=g.source_id AND p->>'feed_id'=g.feed_id AND p->>'instrument_id'=g.instrument_id
  AND p->>'capture_reference'=g.capture_reference AND p->>'clock_reference'=g.clock_reference AND p->>'calendar_reference'=g.calendar_reference
  AND p->>'metadata_contract'='observed-capture-metadata-v1' AND p->>'metadata_digest' ~ '^[0-9a-f]{64}$'
  AND p->>'version_hash'=v_hash,false);
END $$;
REVOKE ALL ON FUNCTION trade_x.forward_payload_scope_ok(jsonb,trade_x.forward_capture_grant,text) FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;

-- Dormant operator insert defense. This checks stored scope, consent and
-- metadata integrity; it is NOT verification of a provider receipt. There is
-- no runtime capture insert privilege or actual collector in the application.
CREATE FUNCTION trade_x.guard_forward_capture_insert()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE srow trade_x.forward_schedule%ROWTYPE; grow trade_x.forward_capture_grant%ROWTYPE; active uuid; archived timestamptz; now_at timestamptz;
BEGIN
 SELECT s.* INTO srow FROM trade_x.forward_schedule s WHERE s.id=NEW.schedule_id FOR SHARE;
 IF NOT FOUND OR (srow.owner_id,srow.strategy_id,srow.version_id,srow.market,srow.session_key) IS DISTINCT FROM (NEW.owner_id,NEW.strategy_id,NEW.version_id,NEW.market,NEW.session_key) OR NOT srow.enabled OR srow.consent_revoked_at IS NOT NULL OR NEW.window_start<srow.first_window_start OR mod(extract(epoch FROM (NEW.window_start-srow.first_window_start)),srow.cadence_seconds)<>0 OR NEW.window_end-NEW.window_start<>make_interval(secs=>srow.cadence_seconds) OR NEW.window_end>=srow.consent_until THEN RAISE EXCEPTION 'capture outside exact schedule consent' USING ERRCODE='22023'; END IF;
 IF NOT trade_x.lock_active_forward_owner(NEW.owner_id) THEN RAISE EXCEPTION 'inactive owner' USING ERRCODE='22023'; END IF;
 PERFORM set_config('app.owner_id',NEW.owner_id::text,true);
 SELECT s.active_version_id,s.archived_at INTO active,archived FROM trade_x.strategy s WHERE s.id=NEW.strategy_id AND s.owner_id=NEW.owner_id FOR SHARE;
 IF NOT FOUND OR archived IS NOT NULL OR active IS DISTINCT FROM NEW.version_id THEN RAISE EXCEPTION 'capture requires active unarchived version' USING ERRCODE='22023'; END IF;
 SELECT g.* INTO grow FROM trade_x.forward_capture_grant g WHERE (g.owner_id,g.strategy_id,g.version_id,g.market,g.session_key)=(NEW.owner_id,NEW.strategy_id,NEW.version_id,NEW.market,NEW.session_key) FOR SHARE;
 now_at:=clock_timestamp();
 IF NOT FOUND OR NOT grow.enabled OR NOT grow.capture_verified OR NOT grow.backup_isolation_verified OR NOT grow.derived_retention_permanent OR grow.version_hash<>srow.version_hash OR NEW.source_id<>grow.source_id OR NEW.window_start<grow.rights_valid_from OR least(grow.rights_until,grow.storage_until,srow.consent_until)<=now_at OR NEW.captured_at>now_at OR NEW.retention_until<=now_at OR NEW.retention_until>least(grow.rights_until,grow.storage_until,srow.consent_until) OR NEW.payload IS NULL OR NOT trade_x.forward_payload_scope_ok(NEW.payload,grow,srow.version_hash) OR NEW.snapshot_hash IS DISTINCT FROM encode(sha256(convert_to(NEW.payload::text,'UTF8')),'hex') THEN RAISE EXCEPTION 'capture rights/scope/metadata integrity unavailable' USING ERRCODE='22023'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION trade_x.guard_forward_capture_insert() FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;
GRANT EXECUTE ON FUNCTION trade_x.guard_forward_capture_insert() TO trade_x_schema_owner;
SET LOCAL ROLE trade_x_schema_owner;
CREATE TRIGGER forward_capture_insert_consent BEFORE INSERT ON trade_x.forward_capture_snapshot FOR EACH ROW EXECUTE FUNCTION trade_x.guard_forward_capture_insert();
SET LOCAL ROLE trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.enable_my_forward_schedule(p_session_hash bytea,p_expected_owner uuid,p_strategy uuid,p_version uuid,
 p_market text,p_session_key text,p_cadence integer,p_first_window_start timestamptz,p_confirmed boolean)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE owner uuid; active uuid; archived timestamptz; consent_end timestamptz; v_hash text; v_spec jsonb; sid uuid; grow trade_x.forward_capture_grant%ROWTYPE; now_at timestamptz:=statement_timestamp();
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session_hash,p_expected_owner);
 IF NOT trade_x.lock_active_forward_owner(owner) THEN RAISE EXCEPTION 'unauthenticated' USING ERRCODE='28000'; END IF;
 IF p_confirmed IS DISTINCT FROM true OR p_cadence IS NULL OR p_cadence NOT BETWEEN 60 AND 86400 OR p_first_window_start IS NULL OR p_first_window_start<now_at THEN
  RAISE EXCEPTION 'explicit consent and future bounded start required' USING ERRCODE='22023'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(owner::text||':'||p_strategy::text,0));
 SELECT s.active_version_id,s.archived_at INTO active,archived FROM trade_x.strategy s WHERE s.owner_id=owner AND s.id=p_strategy FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 IF archived IS NOT NULL THEN RAISE EXCEPTION 'strategy archived' USING ERRCODE='TX002'; END IF;
 IF active IS DISTINCT FROM p_version THEN RAISE EXCEPTION 'version not active' USING ERRCODE='40001'; END IF;
 SELECT v.content_hash,v.spec INTO v_hash,v_spec FROM trade_x.strategy_version v WHERE v.owner_id=owner AND v.strategy_id=p_strategy AND v.id=p_version;
 IF NOT FOUND OR v_spec->>'engine_version' IS DISTINCT FROM 'quant-observed-v1' OR v_spec->>'rule' IS DISTINCT FROM 'quant_l1_residual_v1' THEN
   RAISE EXCEPTION 'observed engine not approved; retrospective versions cannot be scheduled' USING ERRCODE='22023'; END IF;
 SELECT g.* INTO grow FROM trade_x.forward_capture_grant g WHERE g.owner_id=owner AND g.strategy_id=p_strategy AND g.version_id=p_version AND g.market=p_market AND g.session_key=p_session_key FOR SHARE;
 IF NOT FOUND OR NOT grow.enabled OR NOT grow.capture_verified OR NOT grow.backup_isolation_verified OR grow.version_hash<>v_hash
   OR grow.rights_valid_from>p_first_window_start OR grow.rights_until<=p_first_window_start+make_interval(secs=>p_cadence)
   OR grow.storage_until<=p_first_window_start+make_interval(secs=>p_cadence)
   OR NOT grow.derived_retention_permanent OR grow.derived_retention_reference IS NULL THEN
   RAISE EXCEPTION 'capture/rights/storage/derived-retention not approved' USING ERRCODE='22023'; END IF;
 consent_end:=least(grow.rights_until,grow.storage_until,now_at+interval '30 days');
 IF consent_end<=p_first_window_start+make_interval(secs=>p_cadence) THEN RAISE EXCEPTION 'bounded consent window unavailable' USING ERRCODE='22023'; END IF;
 sid:=gen_random_uuid();
 INSERT INTO trade_x.forward_schedule(id,owner_id,strategy_id,version_id,version_hash,market,session_key,cadence_seconds,first_window_start,next_window_start,consent_until) VALUES(sid,owner,p_strategy,p_version,v_hash,p_market,p_session_key,p_cadence,p_first_window_start,p_first_window_start,consent_end);
 RETURN sid;
END $$;
REVOKE ALL ON FUNCTION trade_x.enable_my_forward_schedule(bytea,uuid,uuid,uuid,text,text,integer,timestamptz,boolean) FROM PUBLIC,trade_x_forward_worker;
GRANT EXECUTE ON FUNCTION trade_x.enable_my_forward_schedule(bytea,uuid,uuid,uuid,text,text,integer,timestamptz,boolean) TO trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.purge_expired_forward_capture_payloads(integer) TO trade_x_schema_owner;

CREATE FUNCTION trade_x.disable_my_forward_schedule(p_session_hash bytea,p_expected_owner uuid,p_schedule uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE owner uuid; target trade_x.forward_schedule%ROWTYPE;
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session_hash,p_expected_owner);
 IF NOT trade_x.lock_active_forward_owner(owner) THEN RAISE EXCEPTION 'unauthenticated' USING ERRCODE='28000'; END IF;
 -- Resolve only an owned schedule; serialize consent creation/revocation
 -- for the same strategy before locking the exact schedule. A paused or
 -- archived schedule can still revoke its own consent. Never apply old
 -- consent revocation to another still-valid scope/window consent.
 SELECT s.* INTO target FROM trade_x.forward_schedule s WHERE s.owner_id=owner AND s.id=p_schedule;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(owner::text||':'||target.strategy_id::text,0));
 SELECT s.* INTO target FROM trade_x.forward_schedule s WHERE s.owner_id=owner AND s.id=p_schedule FOR UPDATE;
 IF NOT FOUND THEN RETURN false; END IF;
 UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=coalesce(s.disabled_at,clock_timestamp()),capture_retry_after=NULL,pause_reason=coalesce(s.pause_reason,'owner_disabled'),consent_revoked_at=coalesce(s.consent_revoked_at,clock_timestamp()) WHERE s.id=target.id;
 IF NOT EXISTS(SELECT 1 FROM trade_x.forward_schedule other WHERE other.id<>target.id AND (other.owner_id,other.strategy_id,other.version_id,other.market,other.session_key)=(target.owner_id,target.strategy_id,target.version_id,target.market,target.session_key) AND other.consent_revoked_at IS NULL AND other.consent_until>clock_timestamp()) THEN
  UPDATE trade_x.forward_capture_grant g SET enabled=false WHERE (g.owner_id,g.strategy_id,g.version_id,g.market,g.session_key)=(target.owner_id,target.strategy_id,target.version_id,target.market,target.session_key);
 END IF;
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION trade_x.disable_my_forward_schedule(bytea,uuid,uuid) FROM PUBLIC,trade_x_forward_worker;
GRANT EXECUTE ON FUNCTION trade_x.disable_my_forward_schedule(bytea,uuid,uuid) TO trade_x_app_runtime;

CREATE FUNCTION trade_x.require_forward_worker_login()
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE login_oid oid; worker_oid oid;
BEGIN
 SELECT oid INTO login_oid FROM pg_roles WHERE rolname=session_user;
 SELECT oid INTO worker_oid FROM pg_roles WHERE rolname='trade_x_forward_worker';
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)
 OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=session_user AND NOT rolinherit)
 OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='trade_x_forward_worker' AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)
 OR NOT pg_has_role(session_user,'trade_x_forward_worker','member')
 OR pg_has_role(session_user,'trade_x_app_runtime','member') THEN
   RAISE EXCEPTION 'forward worker login required' USING ERRCODE='28000';
 END IF;
 IF login_oid IS NULL OR worker_oid IS NULL
   OR NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=login_oid AND m.roleid=worker_oid AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option)
   OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=login_oid AND (m.roleid<>worker_oid OR m.admin_option OR m.inherit_option OR NOT m.set_option))
   OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=worker_oid) THEN
   RAISE EXCEPTION 'dedicated non-inheriting worker role proof failed' USING ERRCODE='28000';
 END IF;
END $$;
REVOKE ALL ON FUNCTION trade_x.require_forward_worker_login() FROM PUBLIC,trade_x_app_runtime,trade_x_forward_worker;

CREATE FUNCTION trade_x.claim_due_forward_job()
RETURNS TABLE(job_id uuid,lease_token uuid,lease_expires timestamptz,owner_id uuid,strategy_id uuid,version_id uuid,
 version_hash text,market text,session_key text,window_start timestamptz,window_end timestamptz,
 snapshot_id uuid,snapshot_hash text,captured_at timestamptz,latest_available_at timestamptz,payload jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE srow trade_x.forward_schedule%ROWTYPE; crow trade_x.forward_capture_snapshot%ROWTYPE;
 grow trade_x.forward_capture_grant%ROWTYPE; jrow trade_x.forward_job%ROWTYPE;
 active uuid; archived timestamptz; v_hash text; wk text; fp text; token uuid; misses smallint;
 now_at timestamptz:=statement_timestamp(); wend timestamptz;
BEGIN
 PERFORM trade_x.require_forward_worker_login();
 -- Select the due schedule even when capture is missing so the absence is
 -- recorded, backed off, and eventually paused instead of remaining invisible.
 SELECT s.* INTO srow FROM trade_x.forward_schedule s
 WHERE s.enabled AND s.next_window_start+make_interval(secs=>s.cadence_seconds)<=now_at
   AND (s.capture_retry_after IS NULL OR s.capture_retry_after<=now_at)
   AND NOT EXISTS(SELECT 1 FROM trade_x.forward_job j WHERE j.schedule_id=s.id AND j.window_start=s.next_window_start AND j.state='leased' AND j.lease_expires>now_at)
 ORDER BY s.next_window_start,s.id LIMIT 1 FOR UPDATE OF s SKIP LOCKED;
 IF NOT FOUND THEN RETURN; END IF;
 IF NOT trade_x.lock_active_forward_owner(srow.owner_id) THEN
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=clock_timestamp(),capture_retry_after=NULL,pause_reason='owner_inactive' WHERE s.id=srow.id;
   RETURN;
 END IF;
 PERFORM set_config('app.owner_id',srow.owner_id::text,true);
 SELECT st.active_version_id,st.archived_at INTO active,archived FROM trade_x.strategy st WHERE st.owner_id=srow.owner_id AND st.id=srow.strategy_id FOR UPDATE;
 SELECT v.content_hash INTO v_hash FROM trade_x.strategy_version v WHERE v.owner_id=srow.owner_id AND v.strategy_id=srow.strategy_id AND v.id=srow.version_id;
 IF archived IS NOT NULL OR srow.consent_until<=clock_timestamp() OR srow.next_window_start<srow.consented_at OR srow.next_window_start+make_interval(secs=>srow.cadence_seconds)>=srow.consent_until THEN
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=clock_timestamp(),capture_retry_after=NULL,pause_reason=CASE WHEN archived IS NOT NULL THEN 'strategy_archived' ELSE 'consent_expired_or_window_outside_consent' END WHERE s.id=srow.id;
   RETURN;
 END IF;
 IF active IS DISTINCT FROM srow.version_id OR v_hash IS DISTINCT FROM srow.version_hash THEN
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=clock_timestamp(),capture_retry_after=NULL,pause_reason='version_changed' WHERE s.id=srow.id;
   RETURN;
 END IF;
 SELECT g.* INTO grow FROM trade_x.forward_capture_grant g
 WHERE (g.owner_id,g.strategy_id,g.version_id,g.market,g.session_key)=(srow.owner_id,srow.strategy_id,srow.version_id,srow.market,srow.session_key)
 FOR SHARE;
 now_at:=clock_timestamp();
 IF NOT FOUND OR NOT grow.enabled OR NOT grow.capture_verified OR NOT grow.backup_isolation_verified OR grow.version_hash<>srow.version_hash
   OR grow.rights_valid_from>srow.next_window_start OR grow.rights_until<=now_at OR grow.storage_until<=now_at
   OR NOT grow.derived_retention_permanent OR grow.derived_retention_reference IS NULL THEN
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=now_at,capture_retry_after=NULL,pause_reason='rights_or_derived_retention_unavailable' WHERE s.id=srow.id;
   RETURN;
 END IF;
 wend:=srow.next_window_start+make_interval(secs=>srow.cadence_seconds);
 SELECT c.* INTO crow FROM trade_x.forward_capture_snapshot c
 WHERE c.schedule_id=srow.id AND (c.owner_id,c.strategy_id,c.version_id,c.market,c.session_key)=(srow.owner_id,srow.strategy_id,srow.version_id,srow.market,srow.session_key)
   AND c.window_start=srow.next_window_start AND c.window_end=wend
 FOR SHARE;
 now_at:=clock_timestamp();
 IF grow.rights_until<=now_at OR grow.storage_until<=now_at OR srow.consent_until<=now_at THEN
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=now_at,capture_retry_after=NULL,pause_reason='rights_or_derived_retention_unavailable' WHERE s.id=srow.id;
   RETURN;
 END IF;
 IF NOT FOUND THEN
   misses:=least(srow.missing_capture_attempts+1,3)::smallint;
   IF misses>=3 THEN
     UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=now_at,missing_capture_attempts=3,capture_retry_after=NULL,pause_reason='capture_missing_after_retries' WHERE s.id=srow.id;
   ELSE
     UPDATE trade_x.forward_schedule s SET missing_capture_attempts=misses,capture_retry_after=now_at+make_interval(secs=>300*misses) WHERE s.id=srow.id;
   END IF;
   RETURN;
 END IF;
 IF crow.payload IS NULL OR crow.source_id<>grow.source_id OR crow.version_id<>srow.version_id
   OR crow.window_start<>srow.next_window_start OR crow.window_end<>wend OR crow.window_end>now_at
   OR crow.captured_at>now_at OR crow.latest_available_at>crow.captured_at OR crow.retention_until<=now_at
   OR crow.retention_until>least(grow.storage_until,grow.rights_until,srow.consent_until)
   OR NOT trade_x.forward_payload_scope_ok(crow.payload,grow,srow.version_hash)
   OR crow.snapshot_hash IS DISTINCT FROM encode(sha256(convert_to(crow.payload::text,'UTF8')),'hex') THEN
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=now_at,missing_capture_attempts=0,capture_retry_after=NULL,pause_reason='capture_invalid_expired_or_purged' WHERE s.id=srow.id;
   RETURN;
 END IF;
 wk:=encode(sha256(convert_to(jsonb_build_object('family','scheduled-forward-v1','owner',srow.owner_id,'strategy',srow.strategy_id,'version',srow.version_id,'market',srow.market,'session',srow.session_key,'start',srow.next_window_start,'end',wend)::text,'UTF8')),'hex');
 fp:=encode(sha256(convert_to(jsonb_build_object('work_key',wk,'version_hash',srow.version_hash,'snapshot_hash',crow.snapshot_hash,'capture_id',crow.id,
   'captured_at',crow.captured_at,'latest_available_at',crow.latest_available_at,'observed_through',crow.observed_through,
   'source_id',crow.source_id,'feed_id',grow.feed_id,'instrument_id',grow.instrument_id,'capture_reference',grow.capture_reference,'clock_reference',grow.clock_reference,'calendar_reference',grow.calendar_reference,'backup_isolation_verified',grow.backup_isolation_verified,'rights_reference',grow.rights_reference,'rights_valid_from',grow.rights_valid_from,'rights_until',grow.rights_until,'storage_until',grow.storage_until,'consent_until',srow.consent_until,
   'retention_until',crow.retention_until,'window_start',crow.window_start,'window_end',crow.window_end,
   'derived_retention_reference',grow.derived_retention_reference)::text,'UTF8')),'hex');
 SELECT j.* INTO jrow FROM trade_x.forward_job j WHERE j.schedule_id=srow.id AND j.window_start=srow.next_window_start AND j.window_end=wend FOR UPDATE;
 now_at:=clock_timestamp();
 IF grow.rights_until<=now_at OR grow.storage_until<=now_at OR srow.consent_until<=now_at OR crow.retention_until<=now_at THEN
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=now_at,capture_retry_after=NULL,pause_reason='capture_rights_or_retention_expired_before_lease' WHERE s.id=srow.id;
   RETURN;
 END IF;
 token:=gen_random_uuid();
 IF FOUND THEN
   IF jrow.state<>'leased' OR jrow.lease_expires>now_at THEN RETURN; END IF;
   IF jrow.attempts>=3 OR jrow.capture_id<>crow.id OR jrow.request_fingerprint<>fp THEN
     UPDATE trade_x.forward_job j SET state='excluded',completed_at=now_at,failure_reason='lease_attempts_exhausted_or_snapshot_changed' WHERE j.id=jrow.id;
     UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=now_at,capture_retry_after=NULL,pause_reason='lease_attempts_exhausted_or_pinned_capture_changed' WHERE s.id=srow.id;
     RETURN;
   END IF;
   UPDATE trade_x.forward_job j SET lease_token=token,lease_expires=now_at+interval '90 seconds',attempts=j.attempts+1 WHERE j.id=jrow.id RETURNING * INTO jrow;
 ELSE
   INSERT INTO trade_x.forward_job(id,schedule_id,owner_id,strategy_id,version_id,capture_id,window_start,window_end,market,session_key,work_key,run_id,request_fingerprint,lease_token,lease_expires,attempts,state)
   VALUES(gen_random_uuid(),srow.id,srow.owner_id,srow.strategy_id,srow.version_id,crow.id,srow.next_window_start,wend,srow.market,srow.session_key,wk,gen_random_uuid(),fp,token,now_at+interval '90 seconds',1,'leased') RETURNING * INTO jrow;
 END IF;
 UPDATE trade_x.forward_schedule s SET missing_capture_attempts=0,capture_retry_after=NULL WHERE s.id=srow.id;
 now_at:=clock_timestamp();
 IF grow.rights_until<=now_at OR grow.storage_until<=now_at OR srow.consent_until<=now_at OR crow.retention_until<=now_at OR jrow.lease_expires<=now_at THEN
   UPDATE trade_x.forward_job j SET state='excluded',completed_at=now_at,failure_reason='capture_rights_retention_or_lease_expired_before_return' WHERE j.id=jrow.id;
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=now_at,capture_retry_after=NULL,pause_reason='capture_rights_retention_or_lease_expired_before_return' WHERE s.id=srow.id;
   RETURN;
 END IF;
 RETURN QUERY SELECT jrow.id,jrow.lease_token,jrow.lease_expires,jrow.owner_id,jrow.strategy_id,jrow.version_id,srow.version_hash,jrow.market,jrow.session_key,jrow.window_start,jrow.window_end,crow.id,crow.snapshot_hash,crow.captured_at,crow.latest_available_at,crow.payload;
END $$;
REVOKE ALL ON FUNCTION trade_x.claim_due_forward_job() FROM PUBLIC,trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.claim_due_forward_job() TO trade_x_forward_worker;

CREATE FUNCTION trade_x.commit_leased_forward_job(p_job uuid,p_lease uuid,p_result jsonb)
RETURNS TABLE(outcome_state text,outcome_reason text,run_id uuid,replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE jrow trade_x.forward_job%ROWTYPE; srow trade_x.forward_schedule%ROWTYPE; crow trade_x.forward_capture_snapshot%ROWTYPE;
 grow trade_x.forward_capture_grant%ROWTYPE; active uuid; archived timestamptz; boundary uuid; v_hash text;
 now_at timestamptz:=statement_timestamp(); rh text; req_hash text; fp text; m jsonb; prov jsonb; reason text;
BEGIN
 PERFORM trade_x.require_forward_worker_login();
 IF p_result IS NULL OR jsonb_typeof(p_result)<>'object' THEN
   RAISE EXCEPTION 'bounded aggregate-only observed-source simulation result required' USING ERRCODE='22023'; END IF;
 IF octet_length(p_result::text)>1000000
   OR p_result->'simulation_only' IS DISTINCT FROM 'true'::jsonb OR p_result->'synthetic' IS DISTINCT FROM 'false'::jsonb
   OR p_result-ARRAY['simulation_only','synthetic','snapshot_hash','version_hash','evaluation']<>'{}'::jsonb
   OR jsonb_typeof(p_result->'evaluation') IS DISTINCT FROM 'object' THEN
   RAISE EXCEPTION 'bounded aggregate-only observed-source simulation result required' USING ERRCODE='22023'; END IF;
 IF (SELECT count(*) FROM jsonb_object_keys(p_result->'evaluation')) NOT BETWEEN 1 AND 10
   OR EXISTS(SELECT 1 FROM jsonb_each(p_result->'evaluation') e
       WHERE e.key<>ALL(ARRAY['sample_count','scored_count','accepted_count','win_count','loss_count','unresolved_count',
                              'net_expectancy_r','max_drawdown_r','expected_shortfall_975_r','brier_score']::text[])
          OR jsonb_typeof(e.value)<>'number'
          OR (e.key=ANY(ARRAY['sample_count','scored_count','accepted_count','win_count','loss_count','unresolved_count']::text[])
              AND (e.value #>> '{}') !~ '^(0|[1-9][0-9]{0,8})$')) THEN
   RAISE EXCEPTION 'aggregate metrics only; raw payloads are not persistable' USING ERRCODE='22023'; END IF;
 IF NOT (p_result->'evaluation' ? 'sample_count')
 OR ((p_result->'evaluation' ? 'scored_count') AND (p_result->'evaluation'->>'scored_count')::bigint>(p_result->'evaluation'->>'sample_count')::bigint)
 OR ((p_result->'evaluation' ? 'accepted_count') AND (NOT (p_result->'evaluation' ? 'scored_count') OR (p_result->'evaluation'->>'accepted_count')::bigint>(p_result->'evaluation'->>'scored_count')::bigint))
 OR ((p_result->'evaluation' ?| ARRAY['win_count','loss_count','unresolved_count']) AND (NOT (p_result->'evaluation' ? 'accepted_count') OR coalesce((p_result->'evaluation'->>'win_count')::bigint,0)+coalesce((p_result->'evaluation'->>'loss_count')::bigint,0)+coalesce((p_result->'evaluation'->>'unresolved_count')::bigint,0)>(p_result->'evaluation'->>'accepted_count')::bigint)) THEN
   RAISE EXCEPTION 'incoherent or unknown aggregate counts' USING ERRCODE='22023'; END IF;
 SELECT j.* INTO jrow FROM trade_x.forward_job j WHERE j.id=p_job AND j.lease_token=p_lease;
 IF NOT FOUND THEN RAISE EXCEPTION 'invalid lease' USING ERRCODE='28000'; END IF;
 SELECT s.* INTO srow FROM trade_x.forward_schedule s WHERE s.id=jrow.schedule_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'invalid lease' USING ERRCODE='28000'; END IF;
 -- Claim/commit/disable lock schedule before job. Re-read lease after taking locks.
 SELECT j.* INTO jrow FROM trade_x.forward_job j WHERE j.id=p_job AND j.lease_token=p_lease FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'invalid lease' USING ERRCODE='28000'; END IF;
 rh:=encode(sha256(convert_to(p_result::text,'UTF8')),'hex');
 IF jrow.state='completed' THEN
   IF jrow.result_hash IS DISTINCT FROM rh THEN RAISE EXCEPTION 'completed job payload differs' USING ERRCODE='40001'; END IF;
   RETURN QUERY SELECT 'replayed'::text,'ready'::text,jrow.run_id,true; RETURN;
 END IF;
 IF jrow.state='excluded' THEN RETURN QUERY SELECT 'excluded'::text,jrow.failure_reason,NULL::uuid,false; RETURN; END IF;
 IF jrow.lease_expires<=clock_timestamp() THEN RAISE EXCEPTION 'expired lease' USING ERRCODE='40001'; END IF;
 IF (jrow.owner_id,jrow.strategy_id,jrow.version_id,jrow.market,jrow.session_key,jrow.window_start) IS DISTINCT FROM (srow.owner_id,srow.strategy_id,srow.version_id,srow.market,srow.session_key,srow.next_window_start) THEN RAISE EXCEPTION 'job/schedule scope mismatch' USING ERRCODE='40001'; END IF;
 PERFORM set_config('app.owner_id',jrow.owner_id::text,true);
 IF NOT trade_x.lock_active_forward_owner(jrow.owner_id) THEN reason:='owner_inactive'; END IF;
 SELECT st.active_version_id,st.archived_at INTO active,archived FROM trade_x.strategy st WHERE st.owner_id=jrow.owner_id AND st.id=jrow.strategy_id FOR UPDATE;
 SELECT v.content_hash INTO v_hash FROM trade_x.strategy_version v WHERE v.owner_id=jrow.owner_id AND v.strategy_id=jrow.strategy_id AND v.id=jrow.version_id;
 SELECT a.active_version_id INTO boundary FROM trade_x.strategy_promotion_audit a WHERE a.owner_id=jrow.owner_id AND a.strategy_id=jrow.strategy_id AND a.promoted_at<=jrow.window_start ORDER BY a.promoted_at DESC,a.id DESC LIMIT 1;
 IF reason IS NULL AND (NOT srow.enabled OR srow.consent_revoked_at IS NOT NULL) THEN reason:='owner_schedule_disabled';
 ELSIF reason IS NULL AND archived IS NOT NULL THEN reason:='strategy_archived';
 ELSIF reason IS NULL AND (srow.consent_until<=clock_timestamp() OR jrow.window_start<srow.consented_at OR jrow.window_end>=srow.consent_until) THEN reason:='consent_expired_or_window_outside_consent';
 ELSIF reason IS NULL AND (active IS DISTINCT FROM jrow.version_id OR v_hash IS DISTINCT FROM srow.version_hash) THEN reason:='version_no_longer_active_at_commit';
 ELSIF reason IS NULL AND boundary IS DISTINCT FROM jrow.version_id THEN reason:='version_not_active_at_boundary';
 END IF;
 SELECT g.* INTO grow FROM trade_x.forward_capture_grant g WHERE (g.owner_id,g.strategy_id,g.version_id,g.market,g.session_key)=(jrow.owner_id,jrow.strategy_id,jrow.version_id,jrow.market,jrow.session_key) FOR SHARE;
 IF reason IS NULL AND (NOT FOUND OR NOT grow.enabled OR NOT grow.capture_verified OR NOT grow.backup_isolation_verified OR grow.rights_valid_from>jrow.window_start OR grow.rights_until<=clock_timestamp() OR grow.storage_until<=clock_timestamp()
   OR grow.version_hash<>srow.version_hash OR NOT grow.derived_retention_permanent OR grow.derived_retention_reference IS NULL) THEN reason:='capture_rights_or_derived_retention_revoked'; END IF;
 SELECT c.* INTO crow FROM trade_x.forward_capture_snapshot c WHERE c.id=jrow.capture_id FOR SHARE;
 now_at:=clock_timestamp();
 IF reason IS NULL AND (grow.rights_until<=now_at OR grow.storage_until<=now_at OR srow.consent_until<=now_at) THEN reason:='capture_rights_or_derived_retention_revoked'; END IF;
 IF reason IS NULL AND (NOT FOUND OR (crow.schedule_id,crow.owner_id,crow.strategy_id,crow.version_id,crow.market,crow.session_key,crow.window_start,crow.window_end) IS DISTINCT FROM (jrow.schedule_id,jrow.owner_id,jrow.strategy_id,jrow.version_id,jrow.market,jrow.session_key,jrow.window_start,jrow.window_end)
  OR crow.source_id<>grow.source_id OR crow.retention_until>least(grow.storage_until,grow.rights_until,srow.consent_until) OR crow.retention_until<=now_at OR crow.payload IS NULL OR crow.captured_at>now_at OR crow.latest_available_at>crow.captured_at
  OR NOT trade_x.forward_payload_scope_ok(crow.payload,grow,srow.version_hash)
  OR crow.snapshot_hash IS DISTINCT FROM encode(sha256(convert_to(crow.payload::text,'UTF8')),'hex')) THEN reason:='capture_missing_or_invalid'; END IF;
 IF reason IS NULL THEN
   fp:=encode(sha256(convert_to(jsonb_build_object('work_key',jrow.work_key,'version_hash',srow.version_hash,'snapshot_hash',crow.snapshot_hash,'capture_id',crow.id,
     'captured_at',crow.captured_at,'latest_available_at',crow.latest_available_at,'observed_through',crow.observed_through,
     'source_id',crow.source_id,'feed_id',grow.feed_id,'instrument_id',grow.instrument_id,'capture_reference',grow.capture_reference,'clock_reference',grow.clock_reference,'calendar_reference',grow.calendar_reference,'backup_isolation_verified',grow.backup_isolation_verified,'rights_reference',grow.rights_reference,'rights_valid_from',grow.rights_valid_from,'rights_until',grow.rights_until,'storage_until',grow.storage_until,'consent_until',srow.consent_until,
     'retention_until',crow.retention_until,'window_start',crow.window_start,'window_end',crow.window_end,
     'derived_retention_reference',grow.derived_retention_reference)::text,'UTF8')),'hex');
   IF jrow.request_fingerprint IS DISTINCT FROM fp THEN reason:='pinned_capture_fingerprint_changed'; END IF;
 END IF;
 IF reason IS NOT NULL THEN
  UPDATE trade_x.forward_job j SET state='excluded',completed_at=clock_timestamp(),failure_reason=reason WHERE j.id=p_job;
  UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=coalesce(s.disabled_at,clock_timestamp()),capture_retry_after=NULL,pause_reason=coalesce(s.pause_reason,reason) WHERE s.id=srow.id;
  RETURN QUERY SELECT 'excluded'::text,reason,NULL::uuid,false; RETURN;
 END IF;
 IF p_result->>'snapshot_hash' IS DISTINCT FROM crow.snapshot_hash OR p_result->>'version_hash' IS DISTINCT FROM srow.version_hash THEN RAISE EXCEPTION 'result not bound to leased snapshot/version' USING ERRCODE='22023'; END IF;
 -- Recheck lease after waiting for strategy/grant/capture locks; do not commit expired work.
 IF jrow.lease_expires<=clock_timestamp() THEN RAISE EXCEPTION 'expired lease' USING ERRCODE='40001'; END IF;
 m:=jsonb_build_object('run_kind','forward','source_kind','verified_observed_capture','simulation_only',true,'synthetic',false,'version_hash',srow.version_hash,'snapshot_hash',crow.snapshot_hash,'capture_id',crow.id,'work_key',jrow.work_key,'request_fingerprint',jrow.request_fingerprint,'window_start',jrow.window_start,'window_end',jrow.window_end,'as_of',crow.captured_at);
 prov:=jsonb_build_object('source_id',grow.source_id,'feed_id',grow.feed_id,'instrument_id',grow.instrument_id,'rights_reference',grow.rights_reference,'storage_until',grow.storage_until,'consent_until',srow.consent_until,'retention_until',crow.retention_until,'capture_mode','as_observed','simulation_only',true,'synthetic',false,'worker_lease',true);
 req_hash:=encode(sha256(convert_to(jsonb_build_object('manifest',m,'result',p_result,'provenance',prov)::text,'UTF8')),'hex');
 now_at:=clock_timestamp();
 IF grow.rights_until<=now_at OR grow.storage_until<=now_at OR srow.consent_until<=now_at THEN reason:='capture_rights_or_derived_retention_revoked';
 ELSIF crow.retention_until<=now_at THEN reason:='capture_missing_or_invalid'; END IF;
 IF reason IS NOT NULL THEN
   UPDATE trade_x.forward_job j SET state='excluded',completed_at=now_at,failure_reason=reason WHERE j.id=p_job;
   UPDATE trade_x.forward_schedule s SET enabled=false,disabled_at=coalesce(s.disabled_at,now_at),capture_retry_after=NULL,pause_reason=coalesce(s.pause_reason,reason) WHERE s.id=srow.id;
   RETURN QUERY SELECT 'excluded'::text,reason,NULL::uuid,false; RETURN;
 END IF;
 IF jrow.lease_expires<=now_at THEN RAISE EXCEPTION 'expired lease' USING ERRCODE='40001'; END IF;
 BEGIN
  INSERT INTO trade_x.strategy_run(id,owner_id,strategy_id,version_id,run_kind,idempotency_key,request_hash,manifest,result,provenance)
   VALUES(jrow.run_id,jrow.owner_id,jrow.strategy_id,jrow.version_id,'forward','forward:'||jrow.work_key,req_hash,m,p_result,prov);
  INSERT INTO trade_x.strategy_forward_checkpoint(id,owner_id,strategy_id,version_id,run_id,work_key,idempotency_key,request_fingerprint,request_hash,snapshot_hash,market,session_key,window_start,window_end,as_of,finalize_after,captured_at,latest_available_at,window_status)
   VALUES(gen_random_uuid(),jrow.owner_id,jrow.strategy_id,jrow.version_id,jrow.run_id,jrow.work_key,'forward:'||jrow.work_key,jrow.request_fingerprint,req_hash,crow.snapshot_hash,jrow.market,jrow.session_key,jrow.window_start,jrow.window_end,crow.captured_at,jrow.window_end,crow.captured_at,crow.latest_available_at,'closed');
 EXCEPTION WHEN unique_violation THEN RAISE EXCEPTION 'forward slot already recorded or conflict' USING ERRCODE='40001'; END;
 UPDATE trade_x.forward_job j SET state='completed',result_hash=rh,completed_at=clock_timestamp() WHERE j.id=p_job;
 UPDATE trade_x.forward_schedule s SET next_window_start=jrow.window_end,missing_capture_attempts=0,capture_retry_after=NULL WHERE s.id=srow.id;
 RETURN QUERY SELECT 'created'::text,'ready'::text,jrow.run_id,false;
END $$;
REVOKE ALL ON FUNCTION trade_x.commit_leased_forward_job(uuid,uuid,jsonb) FROM PUBLIC,trade_x_app_runtime;
GRANT EXECUTE ON FUNCTION trade_x.commit_leased_forward_job(uuid,uuid,jsonb) TO trade_x_forward_worker;
RESET ROLE;
