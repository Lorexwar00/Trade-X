-- G08 owner-declared instrument membership metadata ONLY. No market data,
-- provider grants, capture jobs or network activation. Append-only history.
SET LOCAL search_path=pg_catalog,trade_x,pg_temp;
CREATE TABLE trade_x.user_watchlist_state(owner_id uuid PRIMARY KEY REFERENCES trade_x.app_user(id),created_at timestamptz NOT NULL DEFAULT statement_timestamp());
CREATE TABLE trade_x.user_watchlist_revision(
 owner_id uuid NOT NULL REFERENCES trade_x.user_watchlist_state(owner_id),instrument_id text NOT NULL,revision bigint NOT NULL CHECK(revision>=1),
 mic text NOT NULL CHECK(mic ~ '^[A-Z0-9][A-Z0-9._-]{0,31}$'),symbol text NOT NULL CHECK(symbol ~ '^[A-Z0-9][A-Z0-9._:/-]{0,31}$'),currency text NOT NULL CHECK(currency ~ '^[A-Z]{3}$'),
 country text NOT NULL CHECK(country ~ '^[A-Z]{2}$'),asset_class text NOT NULL CHECK(asset_class IN ('equity','etf','crypto','forex','commodity','index','future','other')),timezone text NOT NULL CHECK(length(timezone) BETWEEN 1 AND 64),
 listed_at timestamptz NOT NULL,effective_at timestamptz NOT NULL,available_at timestamptz NOT NULL,
 member boolean NOT NULL,watchlisted boolean NOT NULL,blacklisted boolean NOT NULL,
 CHECK(instrument_id=mic||':'||symbol AND listed_at<=effective_at AND effective_at=available_at AND (member OR (NOT watchlisted AND NOT blacklisted))),
 PRIMARY KEY(owner_id,instrument_id,revision)
);
ALTER TABLE trade_x.user_watchlist_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.user_watchlist_state FORCE ROW LEVEL SECURITY;
CREATE POLICY user_watchlist_state_owner ON trade_x.user_watchlist_state USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid) WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
ALTER TABLE trade_x.user_watchlist_revision ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_x.user_watchlist_revision FORCE ROW LEVEL SECURITY;
CREATE POLICY user_watchlist_revision_owner ON trade_x.user_watchlist_revision USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid) WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
REVOKE ALL ON trade_x.user_watchlist_state,trade_x.user_watchlist_revision FROM PUBLIC,trade_x_app_runtime;
GRANT SELECT,INSERT,UPDATE(created_at) ON trade_x.user_watchlist_state TO trade_x_foundation_function_owner;
GRANT SELECT,INSERT ON trade_x.user_watchlist_revision TO trade_x_foundation_function_owner;
CREATE TRIGGER user_watchlist_append_only BEFORE UPDATE OR DELETE ON trade_x.user_watchlist_revision FOR EACH ROW EXECUTE FUNCTION trade_x.reject_strategy_record_mutation();
SET LOCAL ROLE trade_x_foundation_function_owner;
CREATE FUNCTION trade_x.list_my_watchlist_revisions(p_session bytea,p_owner uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE owner uuid; doc jsonb;
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session,p_owner);
 SELECT coalesce(jsonb_agg(jsonb_build_object('instrument_id',r.instrument_id,'revision',r.revision,'mic',r.mic,'symbol',r.symbol,'currency',r.currency,'country',r.country,'asset_class',r.asset_class,'timezone',r.timezone,'listed_at',r.listed_at,'effective_at',r.effective_at,'available_at',r.available_at,'status',CASE WHEN r.member THEN 'active' ELSE 'not_member' END,'watchlisted',r.watchlisted,'blacklisted',r.blacklisted,'reason','owner_declared_membership') ORDER BY r.instrument_id,r.revision),'[]'::jsonb) INTO doc
 FROM trade_x.user_watchlist_revision r WHERE r.owner_id=owner;
 RETURN doc;
END $$;
CREATE FUNCTION trade_x.set_my_watchlist_member(p_session bytea,p_owner uuid,p_mic text,p_symbol text,p_currency text,p_country text,p_asset_class text,p_timezone text,p_listed_at timestamptz,p_expected_revision bigint,p_member boolean,p_watchlisted boolean,p_blacklisted boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,trade_x,pg_temp SET TimeZone='UTC' AS $$
DECLARE owner uuid; identifier text; old trade_x.user_watchlist_revision%ROWTYPE; rev bigint; now_at timestamptz;
BEGIN
 owner:=trade_x.strategy_lab_owner(p_session,p_owner);
 IF p_mic IS NULL OR p_mic !~ '^[A-Z0-9][A-Z0-9._-]{0,31}$' OR p_symbol IS NULL OR p_symbol !~ '^[A-Z0-9][A-Z0-9._:/-]{0,31}$' OR p_currency IS NULL OR p_currency !~ '^[A-Z]{3}$' OR p_country IS NULL OR p_country !~ '^[A-Z]{2}$' OR p_asset_class IS NULL OR p_asset_class NOT IN ('equity','etf','crypto','forex','commodity','index','future','other') OR p_timezone IS NULL OR length(p_timezone)>64 OR NOT EXISTS(SELECT 1 FROM pg_timezone_names WHERE name=p_timezone) OR p_listed_at IS NULL OR p_expected_revision IS NULL OR p_expected_revision<0 OR p_member IS NULL OR p_watchlisted IS NULL OR p_blacklisted IS NULL OR (NOT p_member AND (p_watchlisted OR p_blacklisted)) THEN
  RAISE EXCEPTION 'invalid declared membership metadata' USING ERRCODE='22023'; END IF;
 identifier:=p_mic||':'||p_symbol;
 INSERT INTO trade_x.user_watchlist_state(owner_id) VALUES(owner) ON CONFLICT DO NOTHING;
 PERFORM 1 FROM trade_x.user_watchlist_state s WHERE s.owner_id=owner FOR UPDATE;
 now_at:=clock_timestamp();
 IF p_listed_at>now_at THEN RAISE EXCEPTION 'future listing assertion' USING ERRCODE='22023'; END IF;
 SELECT r.* INTO old FROM trade_x.user_watchlist_revision r WHERE r.owner_id=owner AND r.instrument_id=identifier ORDER BY r.revision DESC LIMIT 1;
 IF FOUND THEN
  IF old.revision<>p_expected_revision THEN RAISE EXCEPTION 'membership revision conflict' USING ERRCODE='40001'; END IF;
  IF (old.mic,old.symbol,old.currency,old.country,old.asset_class,old.timezone,old.listed_at) IS DISTINCT FROM (p_mic,p_symbol,p_currency,p_country,p_asset_class,p_timezone,p_listed_at) THEN RAISE EXCEPTION 'immutable instrument identity differs' USING ERRCODE='22023'; END IF;
  IF (old.member,old.watchlisted,old.blacklisted)=(p_member,p_watchlisted,p_blacklisted) THEN RETURN trade_x.list_my_watchlist_revisions(p_session,p_owner); END IF;
  rev:=old.revision+1;
 ELSE
  IF p_expected_revision<>0 THEN RAISE EXCEPTION 'membership revision conflict' USING ERRCODE='40001'; END IF;
  IF NOT p_member OR (SELECT count(DISTINCT r.instrument_id) FROM trade_x.user_watchlist_revision r WHERE r.owner_id=owner)>=32 THEN RAISE EXCEPTION 'membership cap or empty creation' USING ERRCODE='22023'; END IF;
  rev:=1;
 END IF;
 IF (SELECT count(*) FROM trade_x.user_watchlist_revision r WHERE r.owner_id=owner)>=256 THEN RAISE EXCEPTION 'membership revision cap' USING ERRCODE='22023'; END IF;
 INSERT INTO trade_x.user_watchlist_revision(owner_id,instrument_id,revision,mic,symbol,currency,country,asset_class,timezone,listed_at,effective_at,available_at,member,watchlisted,blacklisted) VALUES(owner,identifier,rev,p_mic,p_symbol,p_currency,p_country,p_asset_class,p_timezone,p_listed_at,now_at,now_at,p_member,p_watchlisted,p_blacklisted);
 RETURN trade_x.list_my_watchlist_revisions(p_session,p_owner);
END $$;
REVOKE ALL ON FUNCTION trade_x.list_my_watchlist_revisions(bytea,uuid),trade_x.set_my_watchlist_member(bytea,uuid,text,text,text,text,text,text,timestamptz,bigint,boolean,boolean,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.list_my_watchlist_revisions(bytea,uuid),trade_x.set_my_watchlist_member(bytea,uuid,text,text,text,text,text,text,timestamptz,bigint,boolean,boolean,boolean) TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;
INSERT INTO trade_x.schema_migration_history(version,checksum,applied_by,execution_state) VALUES('0012_user_watchlist',decode(current_setting('trade_x.migration_checksum'),'hex'),session_user,'applied');
