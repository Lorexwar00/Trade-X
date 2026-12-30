-- M9: owner-scoped durable reminder policy intention, no scheduler/dispatch.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
CREATE TABLE trade_x.manual_alert_policy_revision(
 owner_id uuid NOT NULL REFERENCES trade_x.app_user(id),
 policy_id uuid NOT NULL, revision integer NOT NULL CHECK(revision BETWEEN 1 AND 65),
 operation_id uuid NOT NULL, instrument_id uuid NOT NULL, enabled boolean NOT NULL,
 anchor_date date NOT NULL CHECK(isfinite(anchor_date) AND anchor_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
 cadence_unit text NOT NULL CHECK(cadence_unit IN ('day','week','month','year')),
 cadence_every integer NOT NULL CHECK(cadence_every BETWEEN 1 AND 366),
 timezone text NOT NULL CHECK(length(timezone) BETWEEN 1 AND 64 AND timezone=btrim(timezone) AND timezone !~ '[[:cntrl:]]'),
 wall_time text NOT NULL CHECK(wall_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' AND length(wall_time)=5),
 recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(owner_id,policy_id,revision), UNIQUE(owner_id,operation_id),
 FOREIGN KEY(owner_id,instrument_id) REFERENCES trade_x.manual_instrument(owner_id,id),
 CHECK(cadence_unit NOT IN ('month','year') OR EXTRACT(DAY FROM anchor_date)<=28),
 CHECK(revision<65 OR NOT enabled)
);
ALTER TABLE trade_x.manual_alert_policy_revision ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.manual_alert_policy_revision FORCE ROW LEVEL SECURITY;
CREATE POLICY manual_alert_policy_owner ON trade_x.manual_alert_policy_revision
 USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid)
 WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
CREATE TRIGGER manual_alert_policy_immutable BEFORE UPDATE OR DELETE ON trade_x.manual_alert_policy_revision
 FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
REVOKE ALL ON trade_x.manual_alert_policy_revision FROM PUBLIC,trade_x_app_runtime;
GRANT SELECT,INSERT ON trade_x.manual_alert_policy_revision TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.save_my_manual_alert_policy(p_session bytea,p_owner uuid,p_policy uuid,p_operation uuid,p_instrument uuid,p_expected integer,p_enabled boolean,p_anchor date,p_unit text,p_every integer,p_timezone text,p_wall_time text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid; r trade_x.manual_alert_policy_revision%ROWTYPE; old trade_x.manual_alert_policy_revision%ROWTYPE;
BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF p_policy IS NULL OR p_operation IS NULL OR p_instrument IS NULL OR p_expected IS NULL OR p_expected NOT BETWEEN 0 AND 64 OR p_enabled IS NULL
 OR p_anchor IS NULL OR NOT isfinite(p_anchor) OR p_anchor NOT BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'
 OR p_unit IS NULL OR p_unit NOT IN ('day','week','month','year') OR p_every IS NULL OR p_every NOT BETWEEN 1 AND 366
 OR (p_unit IN ('month','year') AND EXTRACT(DAY FROM p_anchor)>28)
 OR p_timezone IS NULL OR length(p_timezone) NOT BETWEEN 1 AND 64 OR p_timezone<>btrim(p_timezone) OR p_timezone~'[[:cntrl:]]'
 OR NOT EXISTS(SELECT 1 FROM pg_timezone_names WHERE name=p_timezone)
 OR p_wall_time IS NULL OR length(p_wall_time)<>5 OR p_wall_time !~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' THEN
  RAISE EXCEPTION 'invalid manual alert policy' USING ERRCODE='22023';
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-manual-alert-policy:'||own::text,0));
 PERFORM 1 FROM trade_x.manual_instrument i WHERE i.owner_id=own AND i.id=p_instrument;
 IF NOT FOUND THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 -- A repeated identical operation returns its original immutable receipt, not the latest policy.
 SELECT * INTO r FROM trade_x.manual_alert_policy_revision a WHERE a.owner_id=own AND a.operation_id=p_operation;
 IF FOUND THEN
  IF (r.policy_id,r.instrument_id,r.revision,r.enabled,r.anchor_date,r.cadence_unit,r.cadence_every,r.timezone,r.wall_time)
     IS DISTINCT FROM (p_policy,p_instrument,p_expected+1,p_enabled,p_anchor,p_unit,p_every,p_timezone,p_wall_time) THEN
   RAISE EXCEPTION 'manual alert replay conflict' USING ERRCODE='40001';
  END IF;
  RETURN to_jsonb(r)-'owner_id';
 END IF;
 SELECT * INTO old FROM trade_x.manual_alert_policy_revision a WHERE a.owner_id=own AND a.policy_id=p_policy ORDER BY a.revision DESC LIMIT 1;
 IF FOUND THEN
  IF old.revision<>p_expected THEN RAISE EXCEPTION 'manual alert revision conflict' USING ERRCODE='40001'; END IF;
  IF old.instrument_id<>p_instrument THEN RAISE EXCEPTION 'immutable alert target differs' USING ERRCODE='22023'; END IF;
  IF old.revision>=64 AND NOT (old.revision=64 AND old.enabled AND NOT p_enabled AND
   (old.anchor_date,old.cadence_unit,old.cadence_every,old.timezone,old.wall_time) IS NOT DISTINCT FROM (p_anchor,p_unit,p_every,p_timezone,p_wall_time)) THEN
   RAISE EXCEPTION 'manual alert revision cap; final disable only' USING ERRCODE='22023';
  END IF;
 ELSE
  IF p_expected<>0 THEN RAISE EXCEPTION 'manual alert revision conflict' USING ERRCODE='40001'; END IF;
  IF (SELECT count(DISTINCT a.policy_id) FROM trade_x.manual_alert_policy_revision a WHERE a.owner_id=own)>=32 THEN
   RAISE EXCEPTION 'manual alert policy cap' USING ERRCODE='22023';
  END IF;
 END IF;
 INSERT INTO trade_x.manual_alert_policy_revision(owner_id,policy_id,revision,operation_id,instrument_id,enabled,anchor_date,cadence_unit,cadence_every,timezone,wall_time)
 VALUES(own,p_policy,p_expected+1,p_operation,p_instrument,p_enabled,p_anchor,p_unit,p_every,p_timezone,p_wall_time) RETURNING * INTO r;
 RETURN to_jsonb(r)-'owner_id';
END $$;
CREATE FUNCTION trade_x.list_my_manual_alert_policies(p_session bytea,p_owner uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid; doc jsonb;
BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 SELECT coalesce(jsonb_agg(to_jsonb(r)-'owner_id' ORDER BY r.policy_id),'[]'::jsonb) INTO doc
 FROM (SELECT DISTINCT ON(a.policy_id) a.* FROM trade_x.manual_alert_policy_revision a WHERE a.owner_id=own ORDER BY a.policy_id,a.revision DESC) r;
 RETURN doc;
END $$;
REVOKE ALL ON FUNCTION trade_x.save_my_manual_alert_policy(bytea,uuid,uuid,uuid,uuid,integer,boolean,date,text,integer,text,text),trade_x.list_my_manual_alert_policies(bytea,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.save_my_manual_alert_policy(bytea,uuid,uuid,uuid,uuid,integer,boolean,date,text,integer,text,text),trade_x.list_my_manual_alert_policies(bytea,uuid) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state)
 VALUES('0020_manual_alert_policy',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
