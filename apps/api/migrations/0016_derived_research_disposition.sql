-- Logical disposition only. No raw-data erasure or backup/WAL purge claim.
-- Immutable records and reservations remain, including in lifetime caps and overlap.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
ALTER TABLE trade_x.derived_research_record ADD UNIQUE(id,owner_id,strategy_id);
CREATE TABLE trade_x.derived_research_disposition(
 record_id uuid NOT NULL, owner_id uuid NOT NULL, strategy_id uuid NOT NULL,
 revision bigint NOT NULL CHECK(revision>0), action text NOT NULL CHECK(action IN ('hide','expire_at')),
 expires_at timestamptz, recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 confirmed boolean NOT NULL CHECK(confirmed IS TRUE),
 PRIMARY KEY(record_id,revision), FOREIGN KEY(record_id,owner_id,strategy_id) REFERENCES trade_x.derived_research_record(id,owner_id,strategy_id),
 CHECK((action='hide' AND expires_at IS NULL) OR (action='expire_at' AND expires_at>recorded_at AND expires_at<=recorded_at+interval '365 days'))
);
ALTER TABLE trade_x.derived_research_disposition ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.derived_research_disposition FORCE ROW LEVEL SECURITY;
CREATE POLICY owner_scope ON trade_x.derived_research_disposition USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid) WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON trade_x.derived_research_disposition FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
REVOKE ALL ON trade_x.derived_research_disposition FROM PUBLIC,trade_x_app_runtime;
GRANT SELECT,INSERT ON trade_x.derived_research_disposition TO trade_x_foundation_function_owner;
SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.derived_visibility(p_owner uuid,p_record uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE d trade_x.derived_research_disposition%ROWTYPE; BEGIN
 SELECT * INTO d FROM trade_x.derived_research_disposition WHERE owner_id=p_owner AND record_id=p_record ORDER BY revision DESC LIMIT 1;
 RETURN jsonb_build_object('revision',coalesce(d.revision,0),'state',CASE WHEN d.action='hide' THEN 'hidden' WHEN d.expires_at<=statement_timestamp() THEN 'expired' ELSE 'visible' END,'expires_at',d.expires_at,'physical_erasure_verified',false);
END$$;
REVOKE ALL ON FUNCTION trade_x.derived_visibility(uuid,uuid) FROM PUBLIC,trade_x_app_runtime;
CREATE FUNCTION trade_x.dispose_my_derived_research(p_session bytea,p_owner uuid,p_sid uuid,p_id uuid,p_revision bigint,p_action text,p_expires timestamptz,p_confirm boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;v jsonb;at_time timestamptz; BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 PERFORM pg_advisory_xact_lock(hashtextextended('trade-x-derived-history:'||own::text,0));
 IF NOT EXISTS(SELECT 1 FROM trade_x.derived_research_record WHERE id=p_id AND owner_id=own AND strategy_id=p_sid) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 v:=trade_x.derived_visibility(own,p_id);at_time:=clock_timestamp();
 IF v->>'state'<>'visible' OR ((v->>'expires_at')::timestamptz<=at_time) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 IF p_revision IS NULL OR p_revision<0 OR p_revision IS DISTINCT FROM (v->>'revision')::bigint THEN RAISE EXCEPTION 'revision conflict' USING ERRCODE='40001';END IF;
 IF (p_revision>=32 AND p_action='expire_at') OR p_confirm IS DISTINCT FROM TRUE OR p_action IS NULL OR p_action NOT IN ('hide','expire_at') OR (p_action='hide' AND p_expires IS NOT NULL) OR (p_action='expire_at' AND (p_expires IS NULL OR p_expires<=at_time OR p_expires>at_time+interval '365 days' OR ((v->>'expires_at') IS NOT NULL AND p_expires>=(v->>'expires_at')::timestamptz))) THEN RAISE EXCEPTION 'invalid disposition' USING ERRCODE='22023';END IF;
 INSERT INTO trade_x.derived_research_disposition(record_id,owner_id,strategy_id,revision,action,expires_at,recorded_at,confirmed) VALUES(p_id,own,p_sid,p_revision+1,p_action,p_expires,at_time,TRUE);
 RETURN jsonb_build_object('revision',p_revision+1,'state',CASE WHEN p_action='hide' THEN 'hidden' ELSE 'visible' END,'expires_at',p_expires,'physical_erasure_verified',false);
END$$;
CREATE OR REPLACE FUNCTION trade_x.get_my_derived_research_record(p_session bytea,p_owner uuid,p_sid uuid,p_id uuid,p_request_hash text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;r trade_x.derived_research_record%ROWTYPE;h trade_x.research_holdout_registration%ROWTYPE;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF NOT EXISTS(SELECT 1 FROM trade_x.strategy WHERE id=p_sid AND owner_id=own) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 SELECT * INTO r FROM trade_x.derived_research_record WHERE id=p_id AND strategy_id=p_sid AND owner_id=own;
 IF NOT FOUND THEN RETURN NULL;END IF;
 IF trade_x.derived_visibility(own,r.id)->>'state' <> 'visible' THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002'; END IF;
 IF p_request_hash IS NOT NULL AND p_request_hash<>r.request_hash THEN RAISE EXCEPTION 'request conflict' USING ERRCODE='40001';END IF;

 SELECT * INTO h FROM trade_x.research_holdout_registration WHERE id=r.holdout_id AND owner_id=own;
 RETURN jsonb_build_object('id',r.id,'kind',r.kind,'strategy_id',r.strategy_id,'version_id',r.version_id,'version_hash',r.version_hash,'source_kind',r.source_kind,'summary_digest',r.summary_digest,'summary',r.summary,'recorded_at',r.recorded_at,'retention_assertion',r.retention_assertion,'retention',trade_x.derived_visibility(own,r.id),'registered_holdout',CASE WHEN h.id IS NULL THEN NULL ELSE jsonb_build_object('registered_at',h.registered_at,'start_ns',h.start_ns::text,'end_ns',h.end_ns::text,'overlap_count',h.overlap_count,'selection_digest',h.selection_digest) END);
END$$;
CREATE OR REPLACE FUNCTION trade_x.list_my_derived_research(p_session bytea,p_owner uuid,p_sid uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;records jsonb;attempts jsonb;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF NOT EXISTS(SELECT 1 FROM trade_x.strategy WHERE id=p_sid AND owner_id=own) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',r.id,'kind',r.kind,'version_id',r.version_id,'version_hash',r.version_hash,'source_kind',r.source_kind,'summary_digest',r.summary_digest,'recorded_at',r.recorded_at,'status',r.summary->>'status','scope_digest',r.summary->>'scope_digest','oos_opened',r.summary->'oos_opened','registered_overlap_count',h.overlap_count,'retention',trade_x.derived_visibility(own,r.id)) ORDER BY r.recorded_at DESC,r.id),'[]'::jsonb) INTO records FROM trade_x.derived_research_record r LEFT JOIN trade_x.research_holdout_registration h ON h.id=r.holdout_id AND h.owner_id=own WHERE r.owner_id=own AND r.strategy_id=p_sid AND trade_x.derived_visibility(own,r.id)->>'state'='visible';
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',h.id,'kind',h.kind,'version_id',h.version_id,'source_kind',h.source_kind,'registered_at',h.registered_at,'start_ns',h.start_ns::text,'end_ns',h.end_ns::text,'overlap_count',h.overlap_count) ORDER BY h.registered_at DESC,h.id),'[]'::jsonb) INTO attempts FROM trade_x.research_holdout_registration h WHERE h.owner_id=own AND h.strategy_id=p_sid AND NOT EXISTS(SELECT 1 FROM trade_x.derived_research_record r WHERE r.owner_id=own AND r.id=h.id);
 RETURN jsonb_build_object('records',records,'incomplete_registered_attempts',attempts,'hidden_or_expired_count',(SELECT count(*) FROM trade_x.derived_research_record r WHERE r.owner_id=own AND r.strategy_id=p_sid AND trade_x.derived_visibility(own,r.id)->>'state'<>'visible'),'owner_record_cap',64,'owner_registration_cap',128,'lifetime_holdout_freshness','not_verified');
END$$;
CREATE FUNCTION trade_x.list_my_context_rank_records(p_session bytea,p_owner uuid,p_sid uuid,p_scope text,p_source text,p_before timestamptz) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE own uuid;records jsonb;BEGIN
 own:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF NOT EXISTS(SELECT 1 FROM trade_x.strategy WHERE id=p_sid AND owner_id=own) THEN RAISE EXCEPTION 'not found' USING ERRCODE='P0002';END IF;
 IF p_scope IS NULL OR p_scope !~ '^[0-9a-f]{64}$' OR p_source IS NULL OR p_source NOT IN ('synthetic','caller_declared_retrospective') OR p_before IS NULL OR p_before>statement_timestamp() THEN RAISE EXCEPTION 'invalid rank scope' USING ERRCODE='22023';END IF;
 SELECT coalesce(jsonb_agg(trade_x.get_my_derived_research_record(p_session,p_owner,p_sid,r.id,NULL) ORDER BY r.recorded_at,r.id),'[]'::jsonb) INTO records
 FROM trade_x.derived_research_record r WHERE r.owner_id=own AND r.strategy_id=p_sid AND r.kind='chronological_study' AND r.source_kind=p_source AND r.summary->>'scope_digest'=p_scope AND r.recorded_at<p_before AND trade_x.derived_visibility(own,r.id)->>'state'='visible';
 RETURN records;
END$$;
REVOKE ALL ON FUNCTION trade_x.dispose_my_derived_research(bytea,uuid,uuid,uuid,bigint,text,timestamptz,boolean),trade_x.list_my_context_rank_records(bytea,uuid,uuid,text,text,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.dispose_my_derived_research(bytea,uuid,uuid,uuid,bigint,text,timestamptz,boolean),trade_x.list_my_context_rank_records(bytea,uuid,uuid,text,text,timestamptz) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state) VALUES('0016_derived_research_disposition',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
