-- G10 owner-scoped metadata-only rename, independent of immutable versions,
-- retained runs and dormant scheduler 0013. No new role or external rights.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.rename_my_strategy(p_session bytea,p_owner uuid,p_strategy uuid,p_expected_revision bigint,p_name text)
RETURNS TABLE(id uuid,name text,revision bigint,active_version_id uuid,created_at timestamptz,updated_at timestamptz,archived_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE owner uuid; v_row trade_x.strategy%ROWTYPE; clean text;
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session,p_owner);clean:=btrim(p_name);
 IF p_strategy IS NULL OR p_expected_revision IS NULL OR p_expected_revision<1 OR clean IS NULL OR length(clean) NOT BETWEEN 1 AND 160 OR clean ~ '[[:cntrl:]]' THEN RAISE EXCEPTION 'invalid name metadata' USING ERRCODE='22023'; END IF;
 SELECT s.* INTO v_row FROM trade_x.strategy s WHERE s.id=p_strategy AND s.owner_id=owner FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'strategy not found' USING ERRCODE='P0002'; END IF;
 IF v_row.revision<>p_expected_revision THEN RAISE EXCEPTION 'strategy revision conflict' USING ERRCODE='40001'; END IF;
 IF v_row.name IS DISTINCT FROM clean THEN UPDATE trade_x.strategy s SET name=clean,revision=s.revision+1,updated_at=clock_timestamp() WHERE s.id=p_strategy AND s.owner_id=owner RETURNING s.* INTO v_row; END IF;
 RETURN QUERY SELECT v_row.id,v_row.name,v_row.revision,v_row.active_version_id,v_row.created_at,v_row.updated_at,v_row.archived_at;
END $$;
REVOKE ALL ON FUNCTION trade_x.rename_my_strategy(bytea,uuid,uuid,bigint,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.rename_my_strategy(bytea,uuid,uuid,bigint,text) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state) VALUES('0014_strategy_rename',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
