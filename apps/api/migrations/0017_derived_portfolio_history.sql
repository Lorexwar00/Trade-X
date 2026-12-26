-- Compact portfolio DERIVED history, explicit owner authority only.
-- Raw prices/FX/positions/ledger/source descriptions are not stored.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
CREATE TABLE trade_x.portfolio_research_record(
 id uuid PRIMARY KEY,owner_id uuid NOT NULL REFERENCES trade_x.app_user(id),idempotency_digest text NOT NULL CHECK(idempotency_digest ~ '^[0-9a-f]{64}$'),
 request_hash text NOT NULL CHECK(request_hash ~ '^[0-9a-f]{64}$'),summary_digest text NOT NULL CHECK(summary_digest ~ '^[0-9a-f]{64}$'),
 summary jsonb NOT NULL CHECK(jsonb_typeof(summary)='object' AND octet_length(summary::text)<=48000),retention_assertion boolean NOT NULL CHECK(retention_assertion IS TRUE),
 recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),UNIQUE(id,owner_id),UNIQUE(owner_id,idempotency_digest)
);
CREATE INDEX portfolio_history_owner_idx ON trade_x.portfolio_research_record(owner_id,recorded_at DESC,id);
CREATE TABLE trade_x.portfolio_research_disposition(
 record_id uuid NOT NULL, owner_id uuid NOT NULL,revision bigint NOT NULL CHECK(revision>0),action text NOT NULL CHECK(action IN ('hide','expire_at')),
 expires_at timestamptz,recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),confirmed boolean NOT NULL CHECK(confirmed IS TRUE),
 PRIMARY KEY(record_id,revision),FOREIGN KEY(record_id,owner_id) REFERENCES trade_x.portfolio_research_record(id,owner_id),
 CHECK((action='hide' AND expires_at IS NULL) OR (action='expire_at' AND expires_at>recorded_at AND expires_at<=recorded_at+interval '365 days'))
);
DO $$DECLARE t text;BEGIN
 FOREACH t IN ARRAY ARRAY['portfolio_research_record','portfolio_research_disposition'] LOOP
  EXECUTE format('ALTER TABLE trade_x.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE trade_x.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON trade_x.%I FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation()',t);
 END LOOP;
END$$;
CREATE POLICY owner_scope ON trade_x.portfolio_research_record USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid) WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
CREATE POLICY owner_scope ON trade_x.portfolio_research_disposition USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid) WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
REVOKE ALL ON trade_x.portfolio_research_record,trade_x.portfolio_research_disposition FROM PUBLIC,trade_x_app_runtime;
GRANT SELECT,INSERT ON trade_x.portfolio_research_record,trade_x.portfolio_research_disposition TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.portfolio_report_shape(v jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,trade_x,pg_temp AS $$SELECT trade_x.derived_shape(v,$portfolio${"as_observed":["const",false],"base_currency":"currency","bindings":["array",{"currency":"currency","effective_evidence_digest":"hash","evidence_digest":"hash","leg_policy_digest":"hash","market":"token","revision":"integer","simulation_digest":"hash","source_kind":["one",["const","synthetic"],["const","caller_declared_retrospective"]],"source_rights_asserted":["const",true],"source_window_end":"instant","source_window_start":"instant","strategy_id":"id","symbol":"symbol","version_hash":"hash","version_id":"id"},8],"calendar_verified":["const",false],"extension":["nullable",{"evidence_digest":"hash","fx_max_age_seconds":"integer","fx_observation_count":"integer","maintenance_short_pct":["nullable","decimal"],"source_kind":["const","caller_declared_retrospective"],"source_rights_asserted":["const",true]}],"metrics":{"ambiguous_intrabar_count":"integer","fees":"decimal","fills_count":"integer","final_cash":"decimal","final_equity":["nullable","decimal"],"final_gross_exposure":["nullable","decimal"],"initial_cash":"decimal","maintenance_trigger_count":"integer","maintenance_unknown_count":"integer","open_positions_count":"integer","realized_net_pnl":"decimal","short_collateral":"decimal","signal_fail":"integer","signal_pass":"integer","signal_unknown":"integer","unresolved_positions_count":"integer"},"order_execution":["const",false],"original_manifest_digest":"hash","original_result_digest":"hash","physical_erasure_verified":["const",false],"portfolio_policy_digest":"hash","promotion_performed":["const",false],"provider_verified":["const",false],"raw_retained":["const",false],"request_hash":"hash","requested_end":"instant","requested_start":"instant","retention_assertion":["const",true],"retention_scope":["const","compact_derived_portfolio_aggregates_and_digests_only"],"schema":["const","derived-portfolio-history-v1"],"scope_digest":"hash","simulation_only":["const",true],"source_kind":["one",["const","synthetic"],["one",["const","caller_declared_retrospective"],["const","mixed_synthetic_caller_declared"]]]}$portfolio$::jsonb)$$;
REVOKE ALL ON FUNCTION trade_x.portfolio_report_shape(jsonb) FROM PUBLIC,trade_x_app_runtime;
CREATE FUNCTION trade_x.portfolio_visibility(p_owner uuid,p_record uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE d trade_x.portfolio_research_disposition%ROWTYPE; BEGIN
 SELECT * INTO d FROM trade_x.portfolio_research_disposition WHERE owner_id=p_owner AND record_id=p_record ORDER BY revision DESC LIMIT 1;
 RETURN jsonb_build_object('revision',coalesce(d.revision,0),'state',CASE WHEN d.action='hide' THEN 'hidden' WHEN d.expires_at<=statement_timestamp() THEN 'expired' ELSE 'visible' END,'expires_at',d.expires_at,'physical_erasure_verified',false);
END$$;
REVOKE ALL ON FUNCTION trade_x.portfolio_visibility(uuid,uuid) FROM PUBLIC,trade_x_app_runtime;
CREATE FUNCTION trade_x.dispose_my_portfolio_research(p_session bytea,p_owner uuid,p_id uuid,p_revision bigint,p_action text,p_expires timestamptz,p_confirm boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;v jsonb;at_time timestamptz; BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-portfolio-history:'||own::text,0));
 IF NOT EXISTS(SELECT 1 FROM trade_x.portfolio_research_record WHERE id=p_id AND owner_id=own) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 v:=trade_x.portfolio_visibility(own,p_id);at_time:=clock_timestamp();
 IF v->>'state'<>'visible' OR ((v->>'expires_at')::timestamptz<=at_time) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 IF p_revision IS NULL OR p_revision<0 OR p_revision IS DISTINCT FROM (v->>'revision')::bigint THEN RAISE EXCEPTION 'revision conflict' USING ERRCODE='40001';END IF;
 IF (p_revision>=32 AND p_action='expire_at') OR p_confirm IS DISTINCT FROM TRUE OR p_action IS NULL OR p_action NOT IN ('hide','expire_at') OR (p_action='hide' AND p_expires IS NOT NULL) OR (p_action='expire_at' AND (p_expires IS NULL OR p_expires<=at_time OR p_expires>at_time+interval '365 days' OR ((v->>'expires_at') IS NOT NULL AND p_expires>=(v->>'expires_at')::timestamptz))) THEN RAISE EXCEPTION 'invalid disposition' USING ERRCODE='22023';END IF;
 INSERT INTO trade_x.portfolio_research_disposition(record_id,owner_id,revision,action,expires_at,recorded_at,confirmed) VALUES(p_id,own,p_revision+1,p_action,p_expires,at_time,TRUE);
 RETURN jsonb_build_object('revision',p_revision+1,'state',CASE WHEN p_action='hide' THEN 'hidden' ELSE 'visible' END,'expires_at',p_expires,'physical_erasure_verified',false);
END$$;
CREATE FUNCTION trade_x.get_my_portfolio_research(p_session bytea,p_owner uuid,p_id uuid,p_request_hash text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;r trade_x.portfolio_research_record%ROWTYPE;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 SELECT * INTO r FROM trade_x.portfolio_research_record WHERE id=p_id AND owner_id=own;
 IF NOT FOUND THEN RETURN NULL;END IF;
 IF trade_x.portfolio_visibility(own,r.id)->>'state'<>'visible' THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 IF p_request_hash IS NOT NULL AND p_request_hash<>r.request_hash THEN RAISE EXCEPTION 'request conflict' USING ERRCODE='40001';END IF;
 RETURN jsonb_build_object('id',r.id,'request_hash',r.request_hash,'summary_digest',r.summary_digest,'summary',r.summary,'recorded_at',r.recorded_at,'retention_assertion',r.retention_assertion,'retention',trade_x.portfolio_visibility(own,r.id));
END$$;
CREATE FUNCTION trade_x.record_my_portfolio_research(p_session bytea,p_owner uuid,p_id uuid,p_key_digest text,p_request_hash text,p_summary_digest text,p_summary jsonb,p_rights boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;existing jsonb;prior_id uuid;b jsonb;s trade_x.strategy%ROWTYPE;version_spec jsonb;primary_stream jsonb;previous_id text;seen_instruments text[]:=ARRAY[]::text[];instrument_key text;sid uuid;vid uuid;start_time timestamptz;end_time timestamptz;ext jsonb;metrics jsonb;has_caller boolean:=false;has_synthetic boolean:=false;expected_source text;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF p_rights IS DISTINCT FROM TRUE OR p_id IS NULL OR p_key_digest IS NULL OR p_key_digest !~ '^[0-9a-f]{64}$' OR p_request_hash IS NULL OR p_request_hash !~ '^[0-9a-f]{64}$' OR p_summary_digest IS NULL OR p_summary_digest !~ '^[0-9a-f]{64}$' OR p_summary IS NULL OR octet_length(p_summary::text)>48000 OR NOT trade_x.portfolio_report_shape(p_summary) OR p_summary->>'request_hash' IS DISTINCT FROM p_request_hash OR encode(sha256(convert_to(trade_x.derived_canonical_json(p_summary),'UTF8')),'hex') IS DISTINCT FROM p_summary_digest OR encode(sha256(convert_to(trade_x.derived_canonical_json(jsonb_build_object('bindings',p_summary->'bindings','base_currency',p_summary->'base_currency','portfolio_policy_digest',p_summary->'portfolio_policy_digest','extension',p_summary->'extension','requested_start',p_summary->'requested_start','requested_end',p_summary->'requested_end')),'UTF8')),'hex') IS DISTINCT FROM p_summary->>'scope_digest' THEN RAISE EXCEPTION 'invalid compact portfolio report' USING ERRCODE='22023';END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-portfolio-history:'||own::text,0));
 SELECT id INTO prior_id FROM trade_x.portfolio_research_record WHERE owner_id=own AND idempotency_digest=p_key_digest;
 IF FOUND AND prior_id IS DISTINCT FROM p_id THEN RAISE EXCEPTION 'idempotency conflict' USING ERRCODE='40001';END IF;
 existing:=trade_x.get_my_portfolio_research(p_session,p_owner,p_id,p_request_hash);
 IF existing IS NOT NULL THEN
  IF prior_id IS DISTINCT FROM p_id OR existing->>'summary_digest' IS DISTINCT FROM p_summary_digest THEN RAISE EXCEPTION 'portfolio replay conflict' USING ERRCODE='40001';END IF;
  RETURN jsonb_build_object('record',existing,'replayed',true);
 END IF;
 IF (SELECT count(*) FROM trade_x.portfolio_research_record WHERE owner_id=own)>=64 THEN RAISE EXCEPTION 'portfolio history cap' USING ERRCODE='22023';END IF;
 start_time:=(p_summary->>'requested_start')::timestamptz;end_time:=(p_summary->>'requested_end')::timestamptz;
 ext:=p_summary->'extension';metrics:=p_summary->'metrics';
 IF jsonb_array_length(p_summary->'bindings') NOT BETWEEN 2 AND 8 OR NOT start_time<end_time OR end_time>statement_timestamp() OR (metrics->>'unresolved_positions_count')::numeric>(metrics->>'open_positions_count')::numeric OR (metrics->>'open_positions_count')::numeric>8 OR (metrics->>'initial_cash')::numeric<=0 OR (metrics->>'fees')::numeric<0 OR (metrics->>'short_collateral')::numeric<0 OR (metrics->>'final_gross_exposure')::numeric<0 OR ((metrics->'final_equity'='null'::jsonb) IS DISTINCT FROM (metrics->'final_gross_exposure'='null'::jsonb)) OR ((metrics->>'open_positions_count')::numeric=0 AND ((metrics->>'final_gross_exposure')::numeric IS DISTINCT FROM 0::numeric OR (metrics->>'short_collateral')::numeric<>0 OR (metrics->>'final_equity')::numeric IS DISTINCT FROM (metrics->>'final_cash')::numeric)) OR (ext='null'::jsonb AND ((metrics->>'maintenance_trigger_count')::numeric<>0 OR (metrics->>'maintenance_unknown_count')::numeric<>0)) OR (ext<>'null'::jsonb AND ((ext->>'fx_observation_count')::numeric>128 OR (ext->>'fx_max_age_seconds')::numeric NOT BETWEEN 1 AND 604800 OR ((ext->>'fx_observation_count')::numeric=0 AND ext->'maintenance_short_pct'='null'::jsonb) OR (ext->'maintenance_short_pct'<>'null'::jsonb AND (ext->>'maintenance_short_pct')::numeric NOT BETWEEN 0.01 AND 100) OR (ext->'maintenance_short_pct'='null'::jsonb AND ((metrics->>'maintenance_trigger_count')::numeric<>0 OR (metrics->>'maintenance_unknown_count')::numeric<>0)))) THEN RAISE EXCEPTION 'invalid compact portfolio bounds' USING ERRCODE='22023';END IF;
 -- Bind exact sorted immutable references. Lock each strategy in the same
 -- deterministic order, including active-version and archive/revision guard.
 FOR b IN SELECT value FROM jsonb_array_elements(p_summary->'bindings') LOOP
  IF (b->>'strategy_id') !~ '^[0-9a-f-]{36}$' OR (b->>'version_id') !~ '^[0-9a-f-]{36}$' OR (previous_id IS NOT NULL AND previous_id>=b->>'strategy_id') OR (b->>'revision')::numeric<1 OR NOT ((b->>'source_window_start')::timestamptz<=start_time AND end_time<=(b->>'source_window_end')::timestamptz AND (b->>'source_window_end')::timestamptz<=statement_timestamp()) OR (ext='null'::jsonb AND b->>'currency'<>p_summary->>'base_currency') THEN RAISE EXCEPTION 'invalid canonical binding' USING ERRCODE='22023';END IF;
  sid:=(b->>'strategy_id')::uuid;vid:=(b->>'version_id')::uuid;previous_id:=b->>'strategy_id';
  SELECT * INTO s FROM trade_x.strategy WHERE id=sid AND owner_id=own FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
  IF s.archived_at IS NOT NULL THEN RAISE EXCEPTION 'archived' USING ERRCODE='TX002';END IF;
  IF s.revision IS DISTINCT FROM (b->>'revision')::bigint OR s.active_version_id IS DISTINCT FROM vid THEN RAISE EXCEPTION 'strategy revision/active version conflict' USING ERRCODE='40001';END IF;
  SELECT spec INTO version_spec FROM trade_x.strategy_version WHERE id=vid AND strategy_id=sid AND owner_id=own AND content_hash=b->>'version_hash';
  IF NOT FOUND THEN RAISE EXCEPTION 'version not found' USING ERRCODE='P0002';END IF;
  IF version_spec->>'rule' IS DISTINCT FROM 'filter_pipeline_v2' OR version_spec->>'engine_version' IS DISTINCT FROM 'filter-pipeline-v2' THEN RAISE EXCEPTION 'advanced version required' USING ERRCODE='22023';END IF;
  SELECT v INTO primary_stream FROM jsonb_array_elements((version_spec->'parameters'->>'pipeline')::jsonb->'streams') v WHERE v->>'id'=(version_spec->'parameters'->>'pipeline')::jsonb->>'primary';
  IF primary_stream IS NULL OR (primary_stream->>'mic',primary_stream->>'symbol',primary_stream->>'currency') IS DISTINCT FROM (b->>'market',b->>'symbol',b->>'currency') OR encode(sha256(convert_to(trade_x.derived_canonical_json((version_spec->'parameters'->>'simulation')::jsonb),'UTF8')),'hex') IS DISTINCT FROM b->>'simulation_digest' THEN RAISE EXCEPTION 'immutable primary/simulation scope mismatch' USING ERRCODE='22023';END IF;
  instrument_key:=(primary_stream->>'mic')||':'||(primary_stream->>'symbol');
  IF instrument_key=ANY(seen_instruments) THEN RAISE EXCEPTION 'duplicate portfolio instrument' USING ERRCODE='22023';END IF;seen_instruments:=array_append(seen_instruments,instrument_key);
  has_synthetic:=has_synthetic OR b->>'source_kind'='synthetic';has_caller:=has_caller OR b->>'source_kind'='caller_declared_retrospective';
 END LOOP;
 has_caller:=has_caller OR (ext<>'null'::jsonb AND (ext->>'fx_observation_count')::numeric>0);
 expected_source:=CASE WHEN has_caller AND has_synthetic THEN 'mixed_synthetic_caller_declared' WHEN has_caller THEN 'caller_declared_retrospective' ELSE 'synthetic' END;
 IF p_summary->>'source_kind' IS DISTINCT FROM expected_source THEN RAISE EXCEPTION 'mixed source declaration mismatch' USING ERRCODE='22023';END IF;
 INSERT INTO trade_x.portfolio_research_record(id,owner_id,idempotency_digest,request_hash,summary_digest,summary,retention_assertion) VALUES(p_id,own,p_key_digest,p_request_hash,p_summary_digest,p_summary,TRUE);
 RETURN jsonb_build_object('record',trade_x.get_my_portfolio_research(p_session,p_owner,p_id,p_request_hash),'replayed',false);
END$$;
CREATE FUNCTION trade_x.list_my_portfolio_research(p_session bytea,p_owner uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;records jsonb;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',r.id,'recorded_at',r.recorded_at,'summary_digest',r.summary_digest,'base_currency',r.summary->>'base_currency','source_kind',r.summary->>'source_kind','binding_count',jsonb_array_length(r.summary->'bindings'),'retention',trade_x.portfolio_visibility(own,r.id)) ORDER BY r.recorded_at DESC,r.id),'[]'::jsonb) INTO records FROM trade_x.portfolio_research_record r WHERE r.owner_id=own AND trade_x.portfolio_visibility(own,r.id)->>'state'='visible';
 RETURN jsonb_build_object('records',records,'owner_record_cap',64,'hidden_or_expired_count',(SELECT count(*) FROM trade_x.portfolio_research_record r WHERE r.owner_id=own AND trade_x.portfolio_visibility(own,r.id)->>'state'<>'visible'),'physical_erasure_verified',false);
END$$;
REVOKE ALL ON FUNCTION trade_x.get_my_portfolio_research(bytea,uuid,uuid,text),trade_x.record_my_portfolio_research(bytea,uuid,uuid,text,text,text,jsonb,boolean),trade_x.list_my_portfolio_research(bytea,uuid),trade_x.dispose_my_portfolio_research(bytea,uuid,uuid,bigint,text,timestamptz,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.get_my_portfolio_research(bytea,uuid,uuid,text),trade_x.record_my_portfolio_research(bytea,uuid,uuid,text,text,text,jsonb,boolean),trade_x.list_my_portfolio_research(bytea,uuid),trade_x.dispose_my_portfolio_research(bytea,uuid,uuid,bigint,text,timestamptz,boolean) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state) VALUES('0017_derived_portfolio_history',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
