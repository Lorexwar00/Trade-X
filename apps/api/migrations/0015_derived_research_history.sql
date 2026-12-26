-- G10 owner-asserted compact DERIVED research records only. No raw market
-- observations, provider consent, live model registry, or scheduler. Separate
-- append-only holdout registration survives a failed/interrupted computation.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
CREATE TABLE trade_x.research_holdout_registration(
 id uuid PRIMARY KEY,owner_id uuid NOT NULL,strategy_id uuid NOT NULL,version_id uuid NOT NULL,
 version_hash text NOT NULL CHECK(version_hash ~ '^[0-9a-f]{64}$'),request_hash text NOT NULL CHECK(request_hash ~ '^[0-9a-f]{64}$'),selection_digest text NOT NULL CHECK(selection_digest ~ '^[0-9a-f]{64}$'),
 kind text NOT NULL CHECK(kind IN ('chronological_study','offline_model')),source_kind text NOT NULL CHECK(source_kind IN ('synthetic','caller_declared_retrospective')),
 symbols text[] NOT NULL CHECK(cardinality(symbols) BETWEEN 1 AND 8),start_ns numeric(21,0) NOT NULL,end_ns numeric(21,0) NOT NULL,CHECK(0<=start_ns AND start_ns<end_ns AND end_ns<=100000000000000000000),
 retention_assertion boolean NOT NULL CHECK(retention_assertion IS TRUE),overlap_count integer NOT NULL CHECK(overlap_count BETWEEN 0 AND 128),registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(id,owner_id,strategy_id), FOREIGN KEY(version_id,strategy_id,owner_id) REFERENCES trade_x.strategy_version(id,strategy_id,owner_id)
);
CREATE INDEX research_holdout_owner_idx ON trade_x.research_holdout_registration(owner_id,start_ns,end_ns);
CREATE TABLE trade_x.derived_research_record(
 id uuid PRIMARY KEY,owner_id uuid NOT NULL,strategy_id uuid NOT NULL,version_id uuid NOT NULL,
 version_hash text NOT NULL CHECK(version_hash ~ '^[0-9a-f]{64}$'),request_hash text NOT NULL CHECK(request_hash ~ '^[0-9a-f]{64}$'),
 kind text NOT NULL CHECK(kind IN ('chronological_study','offline_model')),source_kind text NOT NULL CHECK(source_kind IN ('synthetic','caller_declared_retrospective')),
 summary_digest text NOT NULL CHECK(summary_digest ~ '^[0-9a-f]{64}$'),summary jsonb NOT NULL CHECK(jsonb_typeof(summary)='object' AND octet_length(summary::text)<=100000),
 holdout_id uuid,recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),retention_assertion boolean NOT NULL CHECK(retention_assertion IS TRUE),
 FOREIGN KEY(version_id,strategy_id,owner_id) REFERENCES trade_x.strategy_version(id,strategy_id,owner_id),
 FOREIGN KEY(holdout_id,owner_id,strategy_id) REFERENCES trade_x.research_holdout_registration(id,owner_id,strategy_id), CHECK(holdout_id IS NULL OR holdout_id=id)
);
CREATE INDEX derived_research_owner_idx ON trade_x.derived_research_record(owner_id,strategy_id,recorded_at DESC,id DESC);
DO $$DECLARE t text;BEGIN
 FOREACH t IN ARRAY ARRAY['research_holdout_registration','derived_research_record'] LOOP
  EXECUTE format('ALTER TABLE trade_x.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE trade_x.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY owner_scope ON trade_x.%I USING(owner_id=nullif(current_setting(''app.owner_id'',true),'''')::uuid) WITH CHECK(owner_id=nullif(current_setting(''app.owner_id'',true),'''')::uuid)',t);
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON trade_x.%I FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation()',t);
 END LOOP;
END$$;
REVOKE ALL ON trade_x.research_holdout_registration,trade_x.derived_research_record FROM PUBLIC,trade_x_app_runtime;
GRANT SELECT,INSERT ON trade_x.research_holdout_registration,trade_x.derived_research_record TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_foundation_function_owner;
-- Recursive bounded shape contract: no opaque JSON or nested raw arrays.
CREATE FUNCTION trade_x.derived_shape(v jsonb,s jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE item record;tag text;txt text;BEGIN
 IF v IS NULL OR s IS NULL THEN RETURN FALSE;END IF;
 IF jsonb_typeof(s)='object' THEN
  IF jsonb_typeof(v)<>'object' THEN RETURN FALSE;END IF;
  IF (SELECT count(*) FROM jsonb_object_keys(v))<>(SELECT count(*) FROM jsonb_object_keys(s)) THEN RETURN FALSE;END IF;
  FOR item IN SELECT key,value FROM jsonb_each(s) LOOP
   IF NOT trade_x.derived_shape(v->item.key,item.value) THEN RETURN FALSE;END IF;
  END LOOP;RETURN TRUE;
 END IF;
 IF jsonb_typeof(s)='array' THEN
  tag:=s->>0;
  IF tag='const' THEN RETURN v=s->1;END IF;
  IF tag='nullable' THEN RETURN v='null'::jsonb OR trade_x.derived_shape(v,s->1);END IF;
  IF tag='array' THEN
   IF jsonb_typeof(v)<>'array' THEN RETURN FALSE;END IF;
   IF jsonb_array_length(v)>(s->>2)::integer THEN RETURN FALSE;END IF;
   FOR item IN SELECT value FROM jsonb_array_elements(v) LOOP IF NOT trade_x.derived_shape(item.value,s->1) THEN RETURN FALSE;END IF;END LOOP;RETURN TRUE;
  END IF;
  IF tag='one' THEN RETURN trade_x.derived_shape(v,s->1) OR trade_x.derived_shape(v,s->2);END IF;
  RETURN FALSE;
 END IF;
 tag:=s#>>'{}';txt:=v#>>'{}';
 IF tag='boolean' THEN RETURN jsonb_typeof(v)='boolean';END IF;
 IF tag='integer' THEN
  IF jsonb_typeof(v)<>'number' OR txt !~ '^(0|[1-9][0-9]{0,9})$' THEN RETURN FALSE;END IF;RETURN txt::numeric<=4294967295;
 END IF;
 IF jsonb_typeof(v)<>'string' THEN RETURN FALSE;END IF;
 RETURN CASE tag
  WHEN 'id' THEN txt ~ '^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|ephemeral:[0-9a-f]{32})$'
  WHEN 'hash' THEN txt ~ '^[0-9a-f]{64}$'
  WHEN 'symbol' THEN txt ~ '^[A-Z0-9][A-Z0-9._:/-]{0,31}$'
  WHEN 'token' THEN txt ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}$'
  WHEN 'currency' THEN txt ~ '^[A-Z]{3}$'
  WHEN 'ns' THEN txt ~ '^[0-9]{1,21}$'
  WHEN 'instant' THEN txt ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
  WHEN 'decimal' THEN txt ~ '^-?[0-9]{1,129}([.][0-9]{1,128})?$'
  WHEN 'text' THEN length(txt) BETWEEN 1 AND 256 AND txt !~ '[[:cntrl:]]'
  WHEN 'short_text' THEN length(txt) BETWEEN 1 AND 64 AND txt !~ '[[:cntrl:]]'
  ELSE FALSE END;
END $$;
CREATE FUNCTION trade_x.derived_canonical_json(v jsonb) RETURNS text
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE out text;BEGIN
 IF jsonb_typeof(v)='object' THEN
  SELECT '{'||coalesce(string_agg(to_jsonb(key)::text||':'||trade_x.derived_canonical_json(value),',' ORDER BY key COLLATE "C"),'')||'}' INTO out FROM jsonb_each(v);RETURN out;
 ELSIF jsonb_typeof(v)='array' THEN
  SELECT '['||coalesce(string_agg(trade_x.derived_canonical_json(value),',' ORDER BY n),'')||']' INTO out FROM jsonb_array_elements(v) WITH ORDINALITY AS a(value,n);RETURN out;
 END IF;RETURN v::text;
END $$;
CREATE FUNCTION trade_x.derived_report_shape(v jsonb,kind text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE contract jsonb;BEGIN
 contract:=CASE kind WHEN 'chronological_study' THEN $chron${"activation_blockers":["const",[]],"as_observed":["const",false],"calendar_verified":["const",false],"candidates":["array",{"candidate_hash":"hash","candidate_id":"id","eligible":"boolean","kind":"token","parameter":["nullable",{"filter_index":"integer","stage_index":"integer","unit":"token","value":"decimal"}],"training_score":["nullable","decimal"],"validation_score":["nullable","decimal"]},8],"context_rows":["array",{"available_at":"instant","candidate_hash":"hash","candidate_id":"id","closed_cycles":"integer","context":{"market":"token","month_utc":["nullable","integer"],"regime":"token","session_utc_open_hour":["nullable","integer"]},"net_cash":["nullable","decimal"],"status":"token","validation_score":["nullable","decimal"],"validation_window":{"end_exclusive":"instant","expected_decisions":"integer","first_close":"instant","last_close":"instant","start":"instant"}},24],"context_suggestion":["const",null],"diagnostics_oos":["nullable",{"execution_shocks":["array",{"reason":["nullable","token"],"report":["nullable",{"ambiguous_intrabar_count":"integer","benchmark_return_pct":["nullable","decimal"],"cagr":["nullable","decimal"],"closed_cycle_net_pnl":["nullable","decimal"],"completed_cycles":"integer","currency":"currency","decision_counts":{"expected":"integer","fail":"integer","missing":"integer","pass":"integer","unknown":"integer"},"expectancy_cash":["nullable","decimal"],"fees":["nullable","decimal"],"final_cash":["nullable","decimal"],"final_equity":["nullable","decimal"],"flat_cycles":"integer","initial_cash":["nullable","decimal"],"losses":"integer","max_drawdown_pct":["nullable","decimal"],"profit_factor":["nullable","decimal"],"realized_net_pnl":["nullable","decimal"],"reasons":["array","token",16],"return_pct":["nullable","decimal"],"score_net_return_minus_drawdown_pct":["nullable","decimal"],"sharpe":["nullable","decimal"],"sortino":["nullable","decimal"],"status":"token","undefined_metrics_reason":"text","win_rate_pct":["nullable","decimal"],"window":{"end_exclusive":"instant","expected_decisions":"integer","first_close":"instant","last_close":"instant","start":"instant"},"wins":"integer"}],"scenario":"token","status":"token"},2],"metrics":{"benchmark_basis":"text","benchmark_instrument":"token","benchmark_return_pct":["nullable","decimal"],"cagr_pct":["nullable","decimal"],"equity_basis":"text","periods_per_year_declared":"integer","reasons":["array","token",16],"risk_free_period_return":"decimal","same_window_equity_return_pct":["nullable","decimal"],"sample_returns":"integer","sharpe":["nullable","decimal"],"sortino":["nullable","decimal"]}}],"kind":["const","chronological_study"],"lifetime_holdout_freshness":["const","not_verified"],"model":["const",null],"oos_metrics":["nullable",{"ambiguous_intrabar_count":"integer","benchmark_return_pct":["nullable","decimal"],"cagr":["nullable","decimal"],"closed_cycle_net_pnl":["nullable","decimal"],"completed_cycles":"integer","currency":"currency","decision_counts":{"expected":"integer","fail":"integer","missing":"integer","pass":"integer","unknown":"integer"},"expectancy_cash":["nullable","decimal"],"fees":["nullable","decimal"],"final_cash":["nullable","decimal"],"final_equity":["nullable","decimal"],"flat_cycles":"integer","initial_cash":["nullable","decimal"],"losses":"integer","max_drawdown_pct":["nullable","decimal"],"profit_factor":["nullable","decimal"],"realized_net_pnl":["nullable","decimal"],"reasons":["array","token",16],"return_pct":["nullable","decimal"],"score_net_return_minus_drawdown_pct":["nullable","decimal"],"sharpe":["nullable","decimal"],"sortino":["nullable","decimal"],"status":"token","undefined_metrics_reason":"text","win_rate_pct":["nullable","decimal"],"window":{"end_exclusive":"instant","expected_decisions":"integer","first_close":"instant","last_close":"instant","start":"instant"},"wins":"integer"}],"oos_opened":"boolean","oos_window":["nullable",{"end_exclusive":"instant","expected_decisions":"integer","first_close":"instant","last_close":"instant","start":"instant"}],"original_manifest_digest":"hash","original_report_digest":"hash","promotion_performed":["const",false],"provider_verified":["const",false],"raw_retained":["const",false],"retention_scope":["const","compact_derived_aggregates_spec_digests_and_offline_model_only"],"schema":["const","derived-research-history-v1"],"scope":{"leg_policy_digest":"hash","portfolio_policy_digest":"hash","primary":"token","simulation_digest":"hash","streams":["array",{"bar_mode":"token","currency":"currency","feed":"token","id":"token","interval_seconds":"integer","mic":"token","symbol":"token"},8]},"scope_digest":"hash","selected_candidate_id":["nullable","id"],"selected_candidate_spec":["nullable",{"engine_version":"token","experimental_only":["const",true],"parameters_digest":"hash","rule":"token","saved_version_id":["nullable","id"]}],"selection_digest":["nullable","hash"],"selection_settings":{"ablation":["nullable",{"filter_index":"integer","stage_index":"integer"}],"bootstrap_block":"integer","bootstrap_reps":"integer","diagnostics":["nullable",{"adverse_open_gap_bps":"decimal","delay_expected_opens":"integer","periods_per_year":"integer"}],"optimizer":["nullable",{"filter_index":"integer","maximum":"decimal","minimum":"decimal","mode":"token","sample_count":"integer","stage_index":"integer","step":"decimal"}],"requested_end":["nullable","instant"],"requested_start":["nullable","instant"],"seed":"integer","split":{"fold_count":"integer","gap_bars":"integer","min_closed_trades":"integer","mode":"token","oos_bars":"integer","train_bars":"integer","validation_bars":"integer"}},"simulation_only":["const",true],"source_evidence_digest":["nullable","hash"],"source_kind":["one",["const","synthetic"],["const","caller_declared_retrospective"]],"source_rights":["one",["const","local_synthetic_explicit_retention"],["const","explicit_caller_retention_assertion_not_independently_verified"]],"status":"token","strategy_id":"id","symbols":["array","symbol",8],"train_metrics":["const",null],"validation_metrics":["const",null],"version_hash":"hash","version_id":"id"}$chron$::jsonb WHEN 'offline_model' THEN $model${"activation_blockers":["array","token",16],"as_observed":["const",false],"calendar_verified":["const",false],"candidates":["const",[]],"context_rows":["const",[]],"context_suggestion":["nullable",{"candidate_threshold":"decimal","context":{"market":"short_text","month":"integer","regime":"short_text","session":"short_text","timezone":"short_text"},"interpretation":"text","manual_review_only":["const",true],"model_digest":"hash"}],"diagnostics_oos":["const",null],"kind":["const","offline_model"],"lifetime_holdout_freshness":["const","not_verified"],"model":["nullable",{"adaptive_threshold":"decimal","algorithm":"token","base_threshold":"decimal","benchmark_probability":"decimal","completed_through_ns":"ns","config_fingerprint":"hash","context":["nullable",{"market":"short_text","month":"integer","regime":"short_text","session":"short_text","timezone":"short_text"}],"engine_version":"token","feature":"token","fit_training_digest":"hash","intercept":"decimal","iterations":"integer","model_digest":"hash","model_schema":"token","slope_scaled":"decimal","source_scope":["one",{"availability":["const","synthetic_assumption"],"description":"text","kind":["const","server_generated_synthetic_fixture"],"provider_verified":["const",false],"rights":["const","local_fixture_only"]},{"availability":["const","caller_declared_retrospective_assumption"],"calendar":"token","delay_ns":"ns","description":"text","kind":["const","caller_supplied_retrospective"],"provider_verified":["const",false],"rights":["const","caller_assertion_not_verified"]}],"strategy_id":"id","target":"token","target_acceptance":"decimal","threshold_learning_rate":"decimal","threshold_max":"decimal","threshold_min":"decimal","train_threshold_acceptance_rate":"decimal","training_evidence_digest":"hash","training_sample_count":"integer","version_hash":"hash","version_id":"id"}],"oos_metrics":["nullable",{"benchmark_brier":["nullable","decimal"],"brier":["nullable","decimal"],"calibration_bias":["nullable","decimal"],"class_shift":["nullable","decimal"],"context_matched":"integer","cutoff_ns":"ns","evidence_digest":"hash","expected":"integer","labeled":"integer","missing_count":"integer","reasons":["nullable",["array","token",16]],"score_shift":["nullable","decimal"],"start_ns":"ns","statistics":["nullable",{"mean_scaled_score":"decimal","negative_or_flat_count":"integer","positive_count":"integer","prevalence":"decimal","sample_count":"integer"}],"status":["nullable","token"],"threshold_diagnostics":["nullable",{"adaptive":{"accepted_count":"integer","label_count":"integer","mean_hypothetical_net_return":["nullable","decimal"],"net_return_insufficient_sample":"boolean","threshold":"decimal"},"base":{"accepted_count":"integer","label_count":"integer","mean_hypothetical_net_return":["nullable","decimal"],"net_return_insufficient_sample":"boolean","threshold":"decimal"}}]}],"oos_opened":"boolean","oos_window":["nullable",{"cutoff_ns":"ns","start_ns":"ns"}],"original_manifest_digest":"hash","original_report_digest":"hash","promotion_performed":["const",false],"provider_verified":["const",false],"raw_retained":["const",false],"retention_scope":["const","compact_derived_aggregates_spec_digests_and_offline_model_only"],"schema":["const","derived-research-history-v1"],"scope":{"research_spec_hash":"hash","settings_digest":"hash"},"scope_digest":"hash","selected_candidate_id":["const",null],"selected_candidate_spec":["const",null],"selection_digest":["nullable","hash"],"selection_settings":{"context":["nullable",{"market":"short_text","month":"integer","regime":"short_text","session":"short_text","timezone":"short_text"}],"gap_count":"integer","max_calibration_bias":"decimal","max_class_shift":"decimal","max_score_shift":"decimal","min_oos":"integer","min_validation":"integer","oos_count":"integer","train_count":"integer","validation_count":"integer"},"simulation_only":["const",true],"source_evidence_digest":["nullable","hash"],"source_kind":["one",["const","synthetic"],["const","caller_declared_retrospective"]],"source_rights":["one",["const","local_synthetic_explicit_retention"],["const","explicit_caller_retention_assertion_not_independently_verified"]],"status":"token","strategy_id":"id","symbols":["array","symbol",8],"train_metrics":["nullable",{"benchmark_brier":["nullable","decimal"],"brier":["nullable","decimal"],"calibration_bias":["nullable","decimal"],"class_shift":["nullable","decimal"],"context_matched":"integer","cutoff_ns":"ns","evidence_digest":"hash","expected":"integer","labeled":"integer","missing_count":"integer","reasons":["nullable",["array","token",16]],"score_shift":["nullable","decimal"],"start_ns":"ns","statistics":["nullable",{"mean_scaled_score":"decimal","negative_or_flat_count":"integer","positive_count":"integer","prevalence":"decimal","sample_count":"integer"}],"status":["nullable","token"],"threshold_diagnostics":["nullable",{"adaptive":{"accepted_count":"integer","label_count":"integer","mean_hypothetical_net_return":["nullable","decimal"],"net_return_insufficient_sample":"boolean","threshold":"decimal"},"base":{"accepted_count":"integer","label_count":"integer","mean_hypothetical_net_return":["nullable","decimal"],"net_return_insufficient_sample":"boolean","threshold":"decimal"}}]}],"validation_metrics":["nullable",{"benchmark_brier":["nullable","decimal"],"brier":["nullable","decimal"],"calibration_bias":["nullable","decimal"],"class_shift":["nullable","decimal"],"context_matched":"integer","cutoff_ns":"ns","evidence_digest":"hash","expected":"integer","labeled":"integer","missing_count":"integer","reasons":["nullable",["array","token",16]],"score_shift":["nullable","decimal"],"start_ns":"ns","statistics":["nullable",{"mean_scaled_score":"decimal","negative_or_flat_count":"integer","positive_count":"integer","prevalence":"decimal","sample_count":"integer"}],"status":["nullable","token"],"threshold_diagnostics":["nullable",{"adaptive":{"accepted_count":"integer","label_count":"integer","mean_hypothetical_net_return":["nullable","decimal"],"net_return_insufficient_sample":"boolean","threshold":"decimal"},"base":{"accepted_count":"integer","label_count":"integer","mean_hypothetical_net_return":["nullable","decimal"],"net_return_insufficient_sample":"boolean","threshold":"decimal"}}]}],"version_hash":"hash","version_id":"id"}$model$::jsonb ELSE NULL END;
 RETURN trade_x.derived_shape(v,contract);
END $$;
CREATE FUNCTION trade_x.derived_version_symbols(p_owner uuid,p_sid uuid,p_vid uuid,p_kind text) RETURNS text[]
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE spec jsonb;symbols text[];BEGIN
 SELECT v.spec INTO spec FROM trade_x.strategy_version v WHERE v.id=p_vid AND v.strategy_id=p_sid AND v.owner_id=p_owner;
 IF NOT FOUND THEN RAISE EXCEPTION 'version not found' USING ERRCODE='P0002';END IF;
 IF p_kind='chronological_study' AND spec->>'rule'='filter_pipeline_v2' THEN
  SELECT array_agg(symbol ORDER BY symbol COLLATE "C") INTO symbols FROM (SELECT DISTINCT value->>'symbol' AS symbol FROM jsonb_array_elements((spec->'parameters'->>'pipeline')::jsonb->'streams')) q;
 ELSIF p_kind='offline_model' AND spec->>'rule'='quant_l1_residual_v1' THEN
  SELECT array_agg(symbol ORDER BY symbol COLLATE "C") INTO symbols FROM (SELECT DISTINCT x AS symbol FROM unnest(ARRAY[spec->'parameters'->>'asset_symbol',spec->'parameters'->>'benchmark_symbol']) x) q;
 ELSE RAISE EXCEPTION 'derived family mismatch' USING ERRCODE='22023';END IF;
 RETURN symbols;
END $$;
REVOKE ALL ON FUNCTION trade_x.derived_shape(jsonb,jsonb),trade_x.derived_canonical_json(jsonb),trade_x.derived_report_shape(jsonb,text),trade_x.derived_version_symbols(uuid,uuid,uuid,text) FROM PUBLIC;
-- Lock the owner across all strategy families; symbol overlap intentionally
-- ignores feed/source/currency to err on the side of flagging possible reuse.
CREATE FUNCTION trade_x.research_history_guard(p_owner uuid,p_sid uuid,p_vid uuid,p_hash text,p_revision bigint,p_kind text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE s trade_x.strategy%ROWTYPE; BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-derived-history:'||p_owner::text,0));
 SELECT * INTO s FROM trade_x.strategy WHERE id=p_sid AND owner_id=p_owner FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 IF s.archived_at IS NOT NULL THEN RAISE EXCEPTION 'archived' USING ERRCODE='TX002'; END IF;
 IF s.revision IS DISTINCT FROM p_revision OR (p_kind='offline_model' AND s.active_version_id IS DISTINCT FROM p_vid) THEN RAISE EXCEPTION 'strategy revision/active version conflict' USING ERRCODE='40001'; END IF;
 IF NOT EXISTS(SELECT 1 FROM trade_x.strategy_version v WHERE v.id=p_vid AND v.strategy_id=p_sid AND v.owner_id=p_owner AND v.content_hash=p_hash) THEN RAISE EXCEPTION 'version not found' USING ERRCODE='P0002'; END IF;
END $$;
REVOKE ALL ON FUNCTION trade_x.research_history_guard(uuid,uuid,uuid,text,bigint,text) FROM PUBLIC;
CREATE FUNCTION trade_x.get_my_derived_research_record(p_session bytea,p_owner uuid,p_sid uuid,p_id uuid,p_request_hash text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;r trade_x.derived_research_record%ROWTYPE;h trade_x.research_holdout_registration%ROWTYPE;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF NOT EXISTS(SELECT 1 FROM trade_x.strategy WHERE id=p_sid AND owner_id=own) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 SELECT * INTO r FROM trade_x.derived_research_record WHERE id=p_id AND strategy_id=p_sid AND owner_id=own;
 IF NOT FOUND THEN RETURN NULL;END IF;
 IF p_request_hash IS NOT NULL AND p_request_hash<>r.request_hash THEN RAISE EXCEPTION 'request conflict' USING ERRCODE='40001';END IF;

 SELECT * INTO h FROM trade_x.research_holdout_registration WHERE id=r.holdout_id AND owner_id=own;
 RETURN jsonb_build_object('id',r.id,'kind',r.kind,'strategy_id',r.strategy_id,'version_id',r.version_id,'version_hash',r.version_hash,'source_kind',r.source_kind,'summary_digest',r.summary_digest,'summary',r.summary,'recorded_at',r.recorded_at,'retention_assertion',r.retention_assertion,'registered_holdout',CASE WHEN h.id IS NULL THEN NULL ELSE jsonb_build_object('registered_at',h.registered_at,'start_ns',h.start_ns::text,'end_ns',h.end_ns::text,'overlap_count',h.overlap_count,'selection_digest',h.selection_digest) END);
END$$;
CREATE FUNCTION trade_x.reserve_my_research_holdout(p_session bytea,p_owner uuid,p_sid uuid,p_vid uuid,p_vhash text,p_revision bigint,p_id uuid,p_request_hash text,p_selection_digest text,p_kind text,p_source text,p_symbols text[],p_start numeric,p_end numeric,p_rights boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;h trade_x.research_holdout_registration%ROWTYPE;n integer;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF p_rights IS DISTINCT FROM TRUE OR p_id IS NULL OR p_request_hash IS NULL OR p_request_hash !~ '^[0-9a-f]{64}$' OR p_selection_digest IS NULL OR p_selection_digest !~ '^[0-9a-f]{64}$' OR p_kind IS NULL OR p_kind NOT IN ('chronological_study','offline_model') OR p_source IS NULL OR p_source NOT IN ('synthetic','caller_declared_retrospective') OR p_symbols IS NULL OR cardinality(p_symbols) NOT BETWEEN 1 AND 8 OR EXISTS(SELECT 1 FROM unnest(p_symbols) x WHERE x IS NULL OR x !~ '^[A-Z0-9][A-Z0-9._:/-]{0,31}$') OR p_start IS NULL OR p_end IS NULL OR p_start<>trunc(p_start) OR p_end<>trunc(p_end) OR NOT(0<=p_start AND p_start<p_end AND p_end<=100000000000000000000) THEN RAISE EXCEPTION 'invalid registry input' USING ERRCODE='22023'; END IF;
 PERFORM trade_x.research_history_guard(own,p_sid,p_vid,p_vhash,p_revision,p_kind);
 IF p_symbols IS DISTINCT FROM trade_x.derived_version_symbols(own,p_sid,p_vid,p_kind) THEN RAISE EXCEPTION 'holdout symbol scope mismatch' USING ERRCODE='22023';END IF;
 SELECT * INTO h FROM trade_x.research_holdout_registration WHERE id=p_id AND owner_id=own;
 IF FOUND THEN
  IF (h.strategy_id,h.version_id,h.version_hash,h.request_hash,h.selection_digest,h.kind,h.source_kind,h.symbols,h.start_ns,h.end_ns) IS DISTINCT FROM (p_sid,p_vid,p_vhash,p_request_hash,p_selection_digest,p_kind,p_source,p_symbols,p_start,p_end) THEN RAISE EXCEPTION 'holdout request conflict' USING ERRCODE='40001';END IF;
  IF EXISTS(SELECT 1 FROM trade_x.derived_research_record r WHERE r.id=p_id AND r.owner_id=own) THEN RETURN jsonb_build_object('finalized',true);END IF;
  RAISE EXCEPTION 'holdout already registered without final report' USING ERRCODE='TX003';
 ELSE
  IF (SELECT count(*) FROM trade_x.research_holdout_registration WHERE owner_id=own)>=128 OR (SELECT count(*) FROM trade_x.derived_research_record WHERE owner_id=own)>=64 THEN RAISE EXCEPTION 'research history cap' USING ERRCODE='22023';END IF;
  SELECT count(*) INTO n FROM trade_x.research_holdout_registration WHERE owner_id=own AND symbols && p_symbols AND start_ns<p_end AND p_start<end_ns;
  INSERT INTO trade_x.research_holdout_registration(id,owner_id,strategy_id,version_id,version_hash,request_hash,selection_digest,kind,source_kind,symbols,start_ns,end_ns,overlap_count,retention_assertion) VALUES(p_id,own,p_sid,p_vid,p_vhash,p_request_hash,p_selection_digest,p_kind,p_source,p_symbols,p_start,p_end,n,TRUE) RETURNING * INTO h;
 END IF;
 RETURN jsonb_build_object('registered_at',h.registered_at,'overlap_count',h.overlap_count,'start_ns',h.start_ns::text,'end_ns',h.end_ns::text,'selection_digest',h.selection_digest);
END$$;
CREATE FUNCTION trade_x.record_my_derived_research(p_session bytea,p_owner uuid,p_sid uuid,p_vid uuid,p_vhash text,p_revision bigint,p_id uuid,p_request_hash text,p_kind text,p_source text,p_summary_digest text,p_summary jsonb,p_rights boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;existing jsonb;h trade_x.research_holdout_registration%ROWTYPE;opened boolean;version_spec jsonb;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF p_rights IS DISTINCT FROM TRUE OR p_id IS NULL OR p_request_hash IS NULL OR p_request_hash !~ '^[0-9a-f]{64}$' OR p_summary_digest IS NULL OR p_summary_digest !~ '^[0-9a-f]{64}$' OR p_kind IS NULL OR p_kind NOT IN ('chronological_study','offline_model') OR p_source IS NULL OR p_source NOT IN ('synthetic','caller_declared_retrospective') OR p_summary IS NULL OR jsonb_typeof(p_summary)<>'object' OR octet_length(p_summary::text)>100000 OR p_summary->>'schema' IS DISTINCT FROM 'derived-research-history-v1' OR p_summary->>'version_id' IS DISTINCT FROM p_vid::text OR p_summary->>'strategy_id' IS DISTINCT FROM p_sid::text OR p_summary->>'version_hash' IS DISTINCT FROM p_vhash OR p_summary->>'kind' IS DISTINCT FROM p_kind OR p_summary->>'source_kind' IS DISTINCT FROM p_source OR p_summary->'simulation_only' IS DISTINCT FROM 'true'::jsonb OR p_summary->'as_observed' IS DISTINCT FROM 'false'::jsonb OR p_summary->'raw_retained' IS DISTINCT FROM 'false'::jsonb OR p_summary->'promotion_performed' IS DISTINCT FROM 'false'::jsonb OR p_summary->'provider_verified' IS DISTINCT FROM 'false'::jsonb OR jsonb_typeof(p_summary->'oos_opened') IS DISTINCT FROM 'boolean' OR NOT trade_x.derived_report_shape(p_summary,p_kind) OR encode(sha256(convert_to(trade_x.derived_canonical_json(p_summary),'UTF8')),'hex') IS DISTINCT FROM p_summary_digest OR encode(sha256(convert_to(trade_x.derived_canonical_json(p_summary->'scope'),'UTF8')),'hex') IS DISTINCT FROM p_summary->>'scope_digest' OR (p_kind='offline_model' AND encode(sha256(convert_to(trade_x.derived_canonical_json(p_summary->'selection_settings'),'UTF8')),'hex') IS DISTINCT FROM p_summary->'scope'->>'settings_digest') THEN RAISE EXCEPTION 'invalid derived report or retention authority' USING ERRCODE='22023';END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-derived-history:'||own::text,0));
 existing:=trade_x.get_my_derived_research_record(p_session,p_owner,p_sid,p_id,p_request_hash);IF existing IS NOT NULL THEN RETURN existing;END IF;
 PERFORM trade_x.research_history_guard(own,p_sid,p_vid,p_vhash,p_revision,p_kind);
 IF (SELECT count(*) FROM trade_x.derived_research_record WHERE owner_id=own)>=64 THEN RAISE EXCEPTION 'research history cap' USING ERRCODE='22023';END IF;
 IF p_summary->'symbols' IS DISTINCT FROM to_jsonb(trade_x.derived_version_symbols(own,p_sid,p_vid,p_kind)) OR (p_source='synthetic') IS DISTINCT FROM (p_summary->>'source_rights'='local_synthetic_explicit_retention') THEN RAISE EXCEPTION 'derived source/symbol scope mismatch' USING ERRCODE='22023';END IF;
 IF p_kind='chronological_study' THEN
  SELECT spec INTO version_spec FROM trade_x.strategy_version WHERE id=p_vid AND strategy_id=p_sid AND owner_id=own;
  IF p_summary->'scope'->'streams' IS DISTINCT FROM (version_spec->'parameters'->>'pipeline')::jsonb->'streams' OR p_summary->'scope'->>'primary' IS DISTINCT FROM (version_spec->'parameters'->>'pipeline')::jsonb->>'primary' OR p_summary->'scope'->>'simulation_digest' IS DISTINCT FROM encode(sha256(convert_to(trade_x.derived_canonical_json((version_spec->'parameters'->>'simulation')::jsonb),'UTF8')),'hex') THEN RAISE EXCEPTION 'immutable study scope mismatch' USING ERRCODE='22023';END IF;
 END IF;
 IF p_kind='offline_model' AND p_summary->'model'<>'null'::jsonb AND (p_summary->'model'->>'version_id' IS DISTINCT FROM p_vid::text OR p_summary->'model'->>'strategy_id' IS DISTINCT FROM p_sid::text OR p_summary->'model'->>'version_hash' IS DISTINCT FROM p_vhash OR encode(sha256(convert_to(trade_x.derived_canonical_json((p_summary->'model')-'model_digest'),'UTF8')),'hex') IS DISTINCT FROM p_summary->'model'->>'model_digest' OR (p_source='synthetic') IS DISTINCT FROM (p_summary->'model'->'source_scope'->>'kind'='server_generated_synthetic_fixture')) THEN RAISE EXCEPTION 'model digest or source mismatch' USING ERRCODE='22023';END IF;
 opened:=(p_summary->>'oos_opened')::boolean;
 SELECT * INTO h FROM trade_x.research_holdout_registration WHERE id=p_id AND owner_id=own;
 IF opened IS DISTINCT FROM (h.id IS NOT NULL) OR (opened AND (h.strategy_id,h.version_id,h.version_hash,h.request_hash,h.selection_digest,h.kind,h.source_kind) IS DISTINCT FROM (p_sid,p_vid,p_vhash,p_request_hash,p_summary->>'selection_digest',p_kind,p_source)) THEN RAISE EXCEPTION 'holdout registration mismatch' USING ERRCODE='40001';END IF;
 IF opened THEN
  IF p_summary->'oos_window'='null'::jsonb OR p_summary->'oos_metrics'='null'::jsonb OR p_summary->'symbols' IS DISTINCT FROM to_jsonb(h.symbols) THEN RAISE EXCEPTION 'registered evidence mismatch' USING ERRCODE='40001';END IF;
  IF p_kind='chronological_study' THEN
   IF h.start_ns IS DISTINCT FROM extract(epoch FROM (p_summary->'oos_window'->>'start')::timestamptz)*1000000000 OR h.end_ns IS DISTINCT FROM extract(epoch FROM (p_summary->'oos_window'->>'end_exclusive')::timestamptz)*1000000000 OR p_summary->'oos_metrics'->'window' IS DISTINCT FROM p_summary->'oos_window' OR p_summary->'selected_candidate_spec'='null'::jsonb OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(p_summary->'candidates') v WHERE v->>'candidate_id'=p_summary->>'selected_candidate_id' AND v->'eligible'='true'::jsonb) THEN RAISE EXCEPTION 'registered study bounds or selection mismatch' USING ERRCODE='40001';END IF;
  ELSIF h.start_ns IS DISTINCT FROM (p_summary->'oos_window'->>'start_ns')::numeric OR h.end_ns IS DISTINCT FROM (p_summary->'oos_window'->>'cutoff_ns')::numeric OR p_summary->'oos_metrics'->>'start_ns' IS DISTINCT FROM p_summary->'oos_window'->>'start_ns' OR p_summary->'oos_metrics'->>'cutoff_ns' IS DISTINCT FROM p_summary->'oos_window'->>'cutoff_ns' OR p_summary->'model'='null'::jsonb THEN RAISE EXCEPTION 'registered model bounds mismatch' USING ERRCODE='40001';END IF;
 ELSIF p_summary->'oos_window'<>'null'::jsonb OR p_summary->'oos_metrics'<>'null'::jsonb THEN RAISE EXCEPTION 'unopened holdout has metrics' USING ERRCODE='40001';END IF;

 INSERT INTO trade_x.derived_research_record(id,owner_id,strategy_id,version_id,version_hash,request_hash,kind,source_kind,summary_digest,summary,holdout_id,retention_assertion) VALUES(p_id,own,p_sid,p_vid,p_vhash,p_request_hash,p_kind,p_source,p_summary_digest,p_summary,CASE WHEN opened THEN p_id END,TRUE);
 RETURN trade_x.get_my_derived_research_record(p_session,p_owner,p_sid,p_id,p_request_hash);
END$$;
CREATE FUNCTION trade_x.list_my_derived_research(p_session bytea,p_owner uuid,p_sid uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;records jsonb;attempts jsonb;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF NOT EXISTS(SELECT 1 FROM trade_x.strategy WHERE id=p_sid AND owner_id=own) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',r.id,'kind',r.kind,'version_id',r.version_id,'version_hash',r.version_hash,'source_kind',r.source_kind,'summary_digest',r.summary_digest,'recorded_at',r.recorded_at,'status',r.summary->>'status','scope_digest',r.summary->>'scope_digest','oos_opened',r.summary->'oos_opened','registered_overlap_count',h.overlap_count) ORDER BY r.recorded_at DESC,r.id),'[]'::jsonb) INTO records FROM trade_x.derived_research_record r LEFT JOIN trade_x.research_holdout_registration h ON h.id=r.holdout_id AND h.owner_id=own WHERE r.owner_id=own AND r.strategy_id=p_sid;
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',h.id,'kind',h.kind,'version_id',h.version_id,'source_kind',h.source_kind,'registered_at',h.registered_at,'start_ns',h.start_ns::text,'end_ns',h.end_ns::text,'overlap_count',h.overlap_count) ORDER BY h.registered_at DESC,h.id),'[]'::jsonb) INTO attempts FROM trade_x.research_holdout_registration h WHERE h.owner_id=own AND h.strategy_id=p_sid AND NOT EXISTS(SELECT 1 FROM trade_x.derived_research_record r WHERE r.owner_id=own AND r.id=h.id);
 RETURN jsonb_build_object('records',records,'incomplete_registered_attempts',attempts,'owner_record_cap',64,'owner_registration_cap',128,'lifetime_holdout_freshness','not_verified');
END$$;
REVOKE ALL ON FUNCTION trade_x.get_my_derived_research_record(bytea,uuid,uuid,uuid,text),trade_x.reserve_my_research_holdout(bytea,uuid,uuid,uuid,text,bigint,uuid,text,text,text,text,text[],numeric,numeric,boolean),trade_x.record_my_derived_research(bytea,uuid,uuid,uuid,text,bigint,uuid,text,text,text,text,jsonb,boolean),trade_x.list_my_derived_research(bytea,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.get_my_derived_research_record(bytea,uuid,uuid,uuid,text),trade_x.reserve_my_research_holdout(bytea,uuid,uuid,uuid,text,bigint,uuid,text,text,text,text,text[],numeric,numeric,boolean),trade_x.record_my_derived_research(bytea,uuid,uuid,uuid,text,bigint,uuid,text,text,text,text,jsonb,boolean),trade_x.list_my_derived_research(bytea,uuid,uuid) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state) VALUES('0015_derived_research_history',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
