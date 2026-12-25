-- G03 additive archive metadata, independent of dormant scheduler_migrations/0010.
-- No version/run deletion, no active pointer or content hash change, no scheduler activation.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;
ALTER TABLE trade_x.strategy ADD COLUMN archived_at timestamptz;
GRANT UPDATE (archived_at) ON trade_x.strategy TO trade_x_foundation_function_owner;

-- Invoker semantics preserve admin fixture operations and existing RLS.
-- SHARE locks pair with existing concurrent backtest SHARE locks (no lock upgrade).
-- Serialize new children with archive/restore; missing parent is still handled
-- by the existing composite FK (the original integrity error is preserved).
CREATE FUNCTION trade_x.guard_unarchived_strategy_child() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, trade_x, pg_temp AS $$
DECLARE v_archived_at timestamptz;
BEGIN
  SELECT s.archived_at INTO v_archived_at FROM trade_x.strategy AS s
  WHERE s.id=NEW.strategy_id AND s.owner_id=NEW.owner_id FOR SHARE;
  IF FOUND AND v_archived_at IS NOT NULL THEN
    RAISE EXCEPTION 'strategy archived' USING ERRCODE='TX002';
  END IF;
  RETURN NEW;
END;$$;
REVOKE ALL ON FUNCTION trade_x.guard_unarchived_strategy_child() FROM PUBLIC;
CREATE TRIGGER strategy_archive_version_guard BEFORE INSERT ON trade_x.strategy_version
  FOR EACH ROW EXECUTE FUNCTION trade_x.guard_unarchived_strategy_child();
CREATE TRIGGER strategy_archive_promotion_guard BEFORE INSERT ON trade_x.strategy_promotion_audit
  FOR EACH ROW EXECUTE FUNCTION trade_x.guard_unarchived_strategy_child();
CREATE TRIGGER strategy_archive_run_guard BEFORE INSERT ON trade_x.strategy_run
  FOR EACH ROW EXECUTE FUNCTION trade_x.guard_unarchived_strategy_child();

SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.list_my_strategy_summaries_archive(
  p_session_hash bytea,p_expected_owner_id uuid,p_after_created_at timestamptz,p_after_id uuid,p_limit integer
) RETURNS TABLE(id uuid,name text,revision bigint,active_version_id uuid,created_at timestamptz,updated_at timestamptz,archived_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE v_owner_id uuid;
BEGIN
  v_owner_id:=trade_x.strategy_lab_owner(p_session_hash,p_expected_owner_id);
  IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100 OR ((p_after_created_at IS NULL)<>(p_after_id IS NULL)) THEN
    RAISE EXCEPTION 'invalid strategy page cursor' USING ERRCODE='22023';
  END IF;
  RETURN QUERY SELECT s.id,s.name,s.revision,s.active_version_id,s.created_at,s.updated_at,s.archived_at
  FROM trade_x.strategy s WHERE s.owner_id=v_owner_id AND (p_after_created_at IS NULL OR (s.created_at,s.id)<(p_after_created_at,p_after_id))
  ORDER BY s.created_at DESC,s.id DESC LIMIT p_limit+1;
END;$$;
CREATE FUNCTION trade_x.get_my_strategy_detail_archive(p_session_hash bytea,p_expected_owner_id uuid,p_strategy_id uuid)
RETURNS TABLE(id uuid,name text,revision bigint,active_version_id uuid,created_at timestamptz,updated_at timestamptz,archived_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE v_owner_id uuid;
BEGIN
  v_owner_id:=trade_x.strategy_lab_owner(p_session_hash,p_expected_owner_id);
  IF p_strategy_id IS NULL THEN RAISE EXCEPTION 'strategy id required' USING ERRCODE='22023'; END IF;
  RETURN QUERY SELECT s.id,s.name,s.revision,s.active_version_id,s.created_at,s.updated_at,s.archived_at FROM trade_x.strategy s WHERE s.id=p_strategy_id AND s.owner_id=v_owner_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'strategy not found' USING ERRCODE='P0002'; END IF;
END;$$;
CREATE FUNCTION trade_x.set_my_strategy_archive(p_session_hash bytea,p_expected_owner_id uuid,p_strategy_id uuid,p_expected_revision bigint,p_archived boolean)
RETURNS TABLE(id uuid,name text,revision bigint,active_version_id uuid,created_at timestamptz,updated_at timestamptz,archived_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp AS $$
DECLARE v_owner_id uuid; v_strategy trade_x.strategy%ROWTYPE;
BEGIN
  v_owner_id:=trade_x.strategy_lab_owner(p_session_hash,p_expected_owner_id);
  IF p_strategy_id IS NULL OR p_expected_revision IS NULL OR p_expected_revision<1 OR p_archived IS NULL THEN
    RAISE EXCEPTION 'invalid archive request' USING ERRCODE='22023';
  END IF;
  SELECT s.* INTO v_strategy FROM trade_x.strategy s WHERE s.id=p_strategy_id AND s.owner_id=v_owner_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'strategy not found' USING ERRCODE='P0002'; END IF;
  IF v_strategy.revision<>p_expected_revision THEN RAISE EXCEPTION 'strategy revision conflict' USING ERRCODE='40001'; END IF;
  IF (v_strategy.archived_at IS NOT NULL)<>p_archived THEN
    UPDATE trade_x.strategy s SET archived_at=CASE WHEN p_archived THEN statement_timestamp() ELSE NULL END,
      revision=s.revision+1,updated_at=statement_timestamp()
      WHERE s.id=p_strategy_id AND s.owner_id=v_owner_id RETURNING s.* INTO v_strategy;
  END IF;
  RETURN QUERY SELECT v_strategy.id,v_strategy.name,v_strategy.revision,v_strategy.active_version_id,v_strategy.created_at,v_strategy.updated_at,v_strategy.archived_at;
END;$$;
REVOKE ALL ON FUNCTION trade_x.list_my_strategy_summaries_archive(bytea,uuid,timestamptz,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.get_my_strategy_detail_archive(bytea,uuid,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION trade_x.set_my_strategy_archive(bytea,uuid,uuid,bigint,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.list_my_strategy_summaries_archive(bytea,uuid,timestamptz,uuid,integer),trade_x.get_my_strategy_detail_archive(bytea,uuid,uuid),trade_x.set_my_strategy_archive(bytea,uuid,uuid,bigint,boolean) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state)
VALUES ('0011_strategy_archive',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
