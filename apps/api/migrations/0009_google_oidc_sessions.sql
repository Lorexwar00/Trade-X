-- Single-account Google OIDC session issue/revoke boundary.
-- Google signature, issuer, audience, expiry, nonce and verified allowlisted
-- email are checked in the API before it calls these narrow functions. The
-- database permanently binds the first accepted Google subject to one owner.
SET LOCAL search_path = pg_catalog, trade_x, pg_temp;

CREATE UNIQUE INDEX app_user_google_singleton_uidx
  ON trade_x.app_user (issuer)
  WHERE issuer = 'https://accounts.google.com';

-- Only the identity function owner receives these column-specific table grants.
-- The API role still cannot read or write auth tables directly.
GRANT INSERT (issuer, subject, email_verified_at)
  ON trade_x.app_user TO trade_x_identity_function_owner;
GRANT INSERT (owner_id)
  ON trade_x.user_profile TO trade_x_identity_function_owner;
GRANT INSERT (owner_id, issuer, session_id_hash, issued_at, expires_at)
  ON trade_x.auth_session TO trade_x_identity_function_owner;
GRANT UPDATE (revoked_at)
  ON trade_x.auth_session TO trade_x_identity_function_owner;

SET LOCAL ROLE trade_x_identity_function_owner;
CREATE FUNCTION trade_x.issue_google_session(
  p_session_hash bytea,
  p_subject text,
  p_issued_at timestamptz,
  p_expires_at timestamptz
)
RETURNS TABLE (owner_id uuid)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
DECLARE
  v_owner_id uuid;
  v_subject text;
  v_status text;
BEGIN
  IF p_session_hash IS NULL OR octet_length(p_session_hash) <> 32
     OR p_subject IS NULL OR length(p_subject) NOT BETWEEN 1 AND 512
     OR (p_subject COLLATE pg_catalog."C") !~ '^[A-Za-z0-9._:-]+$'
     OR p_issued_at IS NULL OR p_expires_at IS NULL
     OR p_issued_at < statement_timestamp() - interval '60 seconds'
     OR p_issued_at > statement_timestamp() + interval '60 seconds'
     OR p_expires_at <= p_issued_at
     OR p_expires_at > p_issued_at + interval '12 hours' THEN
    RAISE EXCEPTION 'invalid Google session' USING ERRCODE = '22023';
  END IF;

  -- The partial unique index makes Google a singleton provider for this app.
  -- A pre-existing different subject must never be silently rebound.
  PERFORM pg_advisory_xact_lock(6075998819421309::bigint);
  SELECT u.id, u.subject, u.status
    INTO v_owner_id, v_subject, v_status
    FROM trade_x.app_user AS u
   WHERE u.issuer = 'https://accounts.google.com';

  IF NOT FOUND THEN
    INSERT INTO trade_x.app_user (issuer, subject, email_verified_at)
      VALUES ('https://accounts.google.com', p_subject, statement_timestamp())
      ON CONFLICT (issuer) WHERE issuer = 'https://accounts.google.com' DO NOTHING
      RETURNING id INTO v_owner_id;

    -- A simultaneous first login may have won the unique index race.
    IF v_owner_id IS NULL THEN
      SELECT u.id, u.subject, u.status
        INTO v_owner_id, v_subject, v_status
        FROM trade_x.app_user AS u
       WHERE u.issuer = 'https://accounts.google.com';
      IF NOT FOUND THEN
        RAISE EXCEPTION 'Google identity unavailable' USING ERRCODE = '28000';
      END IF;
    ELSE
      v_subject := p_subject;
      v_status := 'active';
    END IF;
  END IF;

  IF v_subject IS DISTINCT FROM p_subject OR v_status <> 'active' THEN
    RAISE EXCEPTION 'Google identity unavailable' USING ERRCODE = '28000';
  END IF;

  PERFORM set_config('app.owner_id', v_owner_id::text, true);
  INSERT INTO trade_x.user_profile (owner_id)
    VALUES (v_owner_id)
    ON CONFLICT DO NOTHING;

  INSERT INTO trade_x.auth_session
    (owner_id, issuer, session_id_hash, issued_at, expires_at)
  VALUES
    (v_owner_id, 'https://accounts.google.com', p_session_hash, p_issued_at, p_expires_at);

  RETURN QUERY SELECT v_owner_id;
END;
$$;
REVOKE ALL ON FUNCTION trade_x.issue_google_session(bytea,text,timestamptz,timestamptz)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.issue_google_session(bytea,text,timestamptz,timestamptz)
  TO trade_x_app_runtime;

CREATE FUNCTION trade_x.revoke_google_session(
  p_session_hash bytea,
  p_expected_owner_id uuid
)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, trade_x, pg_temp
AS $$
BEGIN
  IF p_session_hash IS NULL OR octet_length(p_session_hash) <> 32
     OR p_expected_owner_id IS NULL THEN
    RETURN false;
  END IF;
  UPDATE trade_x.auth_session AS s
     SET revoked_at = statement_timestamp()
    FROM trade_x.app_user AS u
   WHERE s.session_id_hash = p_session_hash
     AND s.owner_id = p_expected_owner_id
     AND s.issuer = 'https://accounts.google.com'
     AND s.owner_id = u.id
     AND u.issuer = s.issuer
     AND u.status = 'active'
     AND s.revoked_at IS NULL
     AND s.expires_at > statement_timestamp();
  RETURN FOUND;
END;
$$;
REVOKE ALL ON FUNCTION trade_x.revoke_google_session(bytea,uuid)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION trade_x.revoke_google_session(bytea,uuid)
  TO trade_x_app_runtime;
SET LOCAL ROLE trade_x_schema_owner;

INSERT INTO trade_x.schema_migration_history
  (version, checksum, applied_by, execution_state)
VALUES (
  '0009_google_oidc_sessions',
  decode(current_setting('trade_x.migration_checksum'), 'hex'),
  session_user,
  'applied'
);
