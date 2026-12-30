-- M4 candidate: append-only owner-declared manual facts, no external feed/dispatch.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
CREATE TABLE trade_x.manual_instrument(
 owner_id uuid NOT NULL REFERENCES trade_x.app_user(id), id uuid NOT NULL,
 label text NOT NULL CHECK(length(btrim(label)) BETWEEN 1 AND 100 AND label !~ '[[:cntrl:]]'),
 group_label text NOT NULL CHECK(length(btrim(group_label)) BETWEEN 1 AND 80 AND group_label !~ '[[:cntrl:]]'),
 cadence_unit text NOT NULL CHECK(cadence_unit IN ('day','week','month','year')),
 cadence_every integer NOT NULL CHECK(cadence_every BETWEEN 1 AND 366),
 fields jsonb NOT NULL CHECK(jsonb_typeof(fields)='array' AND octet_length(fields::text)<=4096),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(owner_id,id)
);
CREATE TABLE trade_x.manual_observation(
 owner_id uuid NOT NULL, instrument_id uuid NOT NULL, id uuid NOT NULL,
 reference_at timestamptz NOT NULL, external_available_at timestamptz NOT NULL,
 recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 revision integer NOT NULL CHECK(revision BETWEEN 1 AND 1000000000),
 quality text NOT NULL CHECK(quality IN ('accepted','unverified','rejected')),
 provenance text NOT NULL CHECK(length(btrim(provenance)) BETWEEN 1 AND 240 AND provenance !~ '[[:cntrl:]]'),
 field_values jsonb NOT NULL CHECK(jsonb_typeof(field_values)='object' AND octet_length(field_values::text)<=2048),
 PRIMARY KEY(owner_id,id), UNIQUE(owner_id,instrument_id,reference_at,revision),
 FOREIGN KEY(owner_id,instrument_id) REFERENCES trade_x.manual_instrument(owner_id,id),
 CHECK(isfinite(reference_at) AND isfinite(external_available_at) AND reference_at<=external_available_at AND external_available_at<=recorded_at)
);
ALTER TABLE trade_x.manual_instrument ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.manual_instrument FORCE ROW LEVEL SECURITY;
ALTER TABLE trade_x.manual_observation ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.manual_observation FORCE ROW LEVEL SECURITY;
CREATE POLICY manual_instrument_owner ON trade_x.manual_instrument
 USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid)
 WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
CREATE POLICY manual_observation_owner ON trade_x.manual_observation
 USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid)
 WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
CREATE TRIGGER manual_instrument_immutable BEFORE UPDATE OR DELETE ON trade_x.manual_instrument
 FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
CREATE TRIGGER manual_observation_immutable BEFORE UPDATE OR DELETE ON trade_x.manual_observation
 FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
REVOKE ALL ON trade_x.manual_instrument,trade_x.manual_observation FROM PUBLIC,trade_x_app_runtime;
GRANT SELECT,INSERT ON trade_x.manual_instrument,trade_x.manual_observation TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_foundation_function_owner;

CREATE FUNCTION trade_x.create_my_manual_instrument(p_session bytea,p_owner uuid,p_id uuid,p_label text,p_group text,p_unit text,p_every integer,p_fields jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid; f jsonb; k text; seen text[]:=ARRAY[]::text[]; r trade_x.manual_instrument%ROWTYPE;
BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF p_id IS NULL OR coalesce(length(btrim(p_label)),0) NOT BETWEEN 1 AND 100 OR p_label~'[[:cntrl:]]' OR coalesce(length(btrim(p_group)),0) NOT BETWEEN 1 AND 80 OR p_group~'[[:cntrl:]]'
 OR p_unit IS NULL OR p_unit NOT IN ('day','week','month','year') OR p_every IS NULL OR p_every NOT BETWEEN 1 AND 366
 OR jsonb_typeof(p_fields) IS DISTINCT FROM 'array' OR octet_length(p_fields::text)>4096 THEN
  RAISE EXCEPTION 'invalid manual instrument' USING ERRCODE='22023';
 END IF;
 IF jsonb_array_length(p_fields) NOT BETWEEN 1 AND 12 THEN RAISE EXCEPTION 'invalid manual fields' USING ERRCODE='22023'; END IF;
 FOR f IN SELECT value FROM jsonb_array_elements(p_fields) LOOP
  IF jsonb_typeof(f) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'invalid manual field' USING ERRCODE='22023'; END IF;
  IF f - ARRAY['key','label','unit']::text[] <> '{}'::jsonb OR jsonb_typeof(f->'key') IS DISTINCT FROM 'string'
  OR jsonb_typeof(f->'label') IS DISTINCT FROM 'string' OR jsonb_typeof(f->'unit') IS DISTINCT FROM 'string'
  OR (f->>'key') !~ '^[a-z][a-z0-9_]{0,31}$'
  OR length(btrim(f->>'label')) NOT BETWEEN 1 AND 80 OR (f->>'label')~'[[:cntrl:]]'
  OR length(btrim(f->>'unit')) NOT BETWEEN 1 AND 24 OR (f->>'unit')~'[[:cntrl:]]' OR f->>'unit'<>btrim(f->>'unit') THEN
   RAISE EXCEPTION 'invalid manual field' USING ERRCODE='22023';
  END IF;
  k:=f->>'key';
  IF k=ANY(seen) THEN RAISE EXCEPTION 'duplicate manual field' USING ERRCODE='22023'; END IF;
  seen:=array_append(seen,k);
 END LOOP;
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-manual:'||own::text,0));
 SELECT * INTO r FROM trade_x.manual_instrument i WHERE i.owner_id=own AND i.id=p_id;
 IF FOUND THEN
  IF (r.label,r.group_label,r.cadence_unit,r.cadence_every,r.fields) IS DISTINCT FROM (p_label,p_group,p_unit,p_every,p_fields) THEN RAISE EXCEPTION 'instrument conflict' USING ERRCODE='40001'; END IF;
 ELSE
  IF (SELECT count(*) FROM trade_x.manual_instrument i WHERE i.owner_id=own)>=32 THEN RAISE EXCEPTION 'manual instrument cap' USING ERRCODE='22023'; END IF;
  INSERT INTO trade_x.manual_instrument(owner_id,id,label,group_label,cadence_unit,cadence_every,fields)
   VALUES(own,p_id,p_label,p_group,p_unit,p_every,p_fields) RETURNING * INTO r;
 END IF;
 RETURN to_jsonb(r)-'owner_id';
END $$;

CREATE FUNCTION trade_x.append_my_manual_observation(p_session bytea,p_owner uuid,p_id uuid,p_instrument uuid,p_reference timestamptz,p_external timestamptz,p_expected integer,p_quality text,p_provenance text,p_values jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid; instrument trade_x.manual_instrument%ROWTYPE; r trade_x.manual_observation%ROWTYPE; now_at timestamptz; prev_at timestamptz; prev integer; f jsonb; k text; number_value text;
BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF p_id IS NULL OR p_instrument IS NULL OR p_reference IS NULL OR p_external IS NULL OR NOT isfinite(p_reference) OR NOT isfinite(p_external) OR p_external<p_reference
 OR p_expected IS NULL OR p_expected NOT BETWEEN 0 AND 999999999
 OR p_quality IS NULL OR p_quality NOT IN ('accepted','unverified','rejected')
 OR coalesce(length(btrim(p_provenance)),0) NOT BETWEEN 1 AND 240 OR p_provenance~'[[:cntrl:]]'
 OR jsonb_typeof(p_values) IS DISTINCT FROM 'object' OR octet_length(p_values::text)>2048 THEN
  RAISE EXCEPTION 'invalid manual observation' USING ERRCODE='22023';
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-manual:'||own::text,0));
 SELECT * INTO instrument FROM trade_x.manual_instrument i WHERE i.owner_id=own AND i.id=p_instrument;
 IF NOT FOUND THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 IF (SELECT count(*) FROM jsonb_object_keys(p_values))<>jsonb_array_length(instrument.fields) THEN RAISE EXCEPTION 'invalid manual value keys' USING ERRCODE='22023'; END IF;
 FOR f IN SELECT value FROM jsonb_array_elements(instrument.fields) LOOP
  k:=f->>'key';
  IF NOT (p_values?k) OR jsonb_typeof(p_values->k) NOT IN ('string','null') OR (p_quality='accepted' AND p_values->k='null'::jsonb) THEN
   RAISE EXCEPTION 'invalid manual value type' USING ERRCODE='22023';
  END IF;
  number_value:=p_values->>k;
  IF number_value IS NOT NULL AND number_value !~ '^-?(0|[1-9][0-9]{0,18})([.][0-9]{1,12})?$' THEN RAISE EXCEPTION 'invalid manual decimal' USING ERRCODE='22023'; END IF;
 END LOOP;
 SELECT * INTO r FROM trade_x.manual_observation o WHERE o.owner_id=own AND o.id=p_id;
 IF FOUND THEN
  IF (r.instrument_id,r.reference_at,r.external_available_at,r.revision,r.quality,r.provenance,r.field_values) IS DISTINCT FROM (p_instrument,p_reference,p_external,p_expected+1,p_quality,p_provenance,p_values) THEN RAISE EXCEPTION 'observation replay conflict' USING ERRCODE='40001'; END IF;
  RETURN to_jsonb(r)-'owner_id';
 END IF;
 SELECT coalesce(max(o.revision) FILTER (WHERE o.reference_at=p_reference),0),max(o.recorded_at) INTO prev,prev_at
  FROM trade_x.manual_observation o WHERE o.owner_id=own AND o.instrument_id=p_instrument;
 IF prev<>p_expected THEN RAISE EXCEPTION 'manual revision conflict' USING ERRCODE='40001'; END IF;
 IF (SELECT count(*) FROM trade_x.manual_observation o WHERE o.owner_id=own AND o.instrument_id=p_instrument)>=2048 THEN
  RAISE EXCEPTION 'manual observation cap' USING ERRCODE='22023';
 END IF;
 now_at:=clock_timestamp();
 IF prev_at>=now_at THEN RAISE EXCEPTION 'server clock not advanced' USING ERRCODE='40001'; END IF;
 IF p_external>now_at THEN RAISE EXCEPTION 'future external availability' USING ERRCODE='22023'; END IF;
 INSERT INTO trade_x.manual_observation(owner_id,instrument_id,id,reference_at,external_available_at,recorded_at,revision,quality,provenance,field_values)
 VALUES(own,p_instrument,p_id,p_reference,p_external,now_at,p_expected+1,p_quality,p_provenance,p_values) RETURNING * INTO r;
 RETURN to_jsonb(r)-'owner_id';
END $$;

CREATE FUNCTION trade_x.list_my_manual_instruments(p_session bytea,p_owner uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid; doc jsonb; BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 SELECT coalesce(jsonb_agg(to_jsonb(i)-'owner_id' ORDER BY i.created_at,i.id),'[]'::jsonb) INTO doc
 FROM trade_x.manual_instrument i WHERE i.owner_id=own;
 RETURN doc;
END $$;

CREATE FUNCTION trade_x.get_my_manual_snapshot(p_session bytea,p_owner uuid,p_instrument uuid,p_cutoff timestamptz)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid; instrument trade_x.manual_instrument%ROWTYPE; cutoff timestamptz; doc jsonb; BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 cutoff:=coalesce(p_cutoff,statement_timestamp());
 IF NOT isfinite(cutoff) OR cutoff>statement_timestamp() THEN RAISE EXCEPTION 'invalid cutoff' USING ERRCODE='22023'; END IF;
 SELECT * INTO instrument FROM trade_x.manual_instrument i WHERE i.owner_id=own AND i.id=p_instrument AND i.created_at<=cutoff;
 IF NOT FOUND THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(t)-'owner_id' ORDER BY t.reference_at DESC),'[]'::jsonb) INTO doc FROM (
  SELECT DISTINCT ON(o.reference_at) o.* FROM trade_x.manual_observation o
  WHERE o.owner_id=own AND o.instrument_id=p_instrument AND o.external_available_at<=cutoff AND o.recorded_at<=cutoff
  ORDER BY o.reference_at DESC,o.revision DESC LIMIT 2
 ) t;
 RETURN jsonb_build_object('instrument',to_jsonb(instrument)-'owner_id','cutoff',cutoff,'current',doc->0,'previous',doc->1,'provenance_kind','owner_declared','history_is_verified_feed',false);
END $$;

REVOKE ALL ON FUNCTION trade_x.create_my_manual_instrument(bytea,uuid,uuid,text,text,text,integer,jsonb),trade_x.append_my_manual_observation(bytea,uuid,uuid,uuid,timestamptz,timestamptz,integer,text,text,jsonb),trade_x.list_my_manual_instruments(bytea,uuid),trade_x.get_my_manual_snapshot(bytea,uuid,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.create_my_manual_instrument(bytea,uuid,uuid,text,text,text,integer,jsonb),trade_x.append_my_manual_observation(bytea,uuid,uuid,uuid,timestamptz,timestamptz,integer,text,text,jsonb),trade_x.list_my_manual_instruments(bytea,uuid),trade_x.get_my_manual_snapshot(bytea,uuid,uuid,timestamptz) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state)
 VALUES('0019_manual_registry',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
