-- Trade-X V1 PostgreSQL physical schema candidate.
-- DESIGN ONLY: not an approved migration. Prior-revision DDL smoke passed in an
-- ephemeral local PostgreSQL 17.11 cluster on 2026-11-16; candidate has changed
-- since that smoke and must be re-smoked before acceptance. The latest auth and
-- import-purge RLS policies have not been executed because initdb stalled while
-- probing defaults; Docker was unavailable. No database was left running.
-- Prior-revision smoke baseline only: 91 forced-RLS, 54 append-only triggers,
-- four lifecycle guards. Current schema changed; that temporary cluster was
-- stopped/removed and no persistent DB was kept.
-- Identity issuer, key management,
-- retention durations, data entitlements, provider terms, and operational roles
-- remain deployment/legal gates. Apply through a reviewed expand/contract migration.

BEGIN;

CREATE SCHEMA IF NOT EXISTS trade_x;
SET LOCAL search_path = trade_x, public;

-- Identity rows are established by the future authentication adapter. Email is
-- deliberately not an identity key. No Trade-X password credential is stored.
CREATE TABLE app_user (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  issuer text NOT NULL,
  subject text NOT NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled','deletion_pending','deleted')),
  email_verified_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (issuer, subject)
);

CREATE TABLE user_profile (
  owner_id uuid PRIMARY KEY REFERENCES app_user(id),
  ui_language text NOT NULL DEFAULT 'it-IT' CHECK (ui_language = 'it-IT'),
  format_locale text,
  timezone_iana text,
  profile_display_currency char(3),
  revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE onboarding_progress (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  flow_version text NOT NULL, step_states jsonb NOT NULL DEFAULT '{}'::jsonb,
  completed_at timestamptz, revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (owner_id,id), UNIQUE (owner_id,flow_version)
);

CREATE TABLE auth_session (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  session_id_hash bytea NOT NULL, issuer text NOT NULL, issued_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL, revoked_at timestamptz,
  credential_key_version smallint NOT NULL CHECK(credential_key_version > 0),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  CHECK (expires_at > issued_at), UNIQUE(session_id_hash)
);

-- Invitation management is operator-only and intentionally outside trader RLS.
CREATE TABLE pilot_invitation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), token_hash bytea NOT NULL UNIQUE,
  status text NOT NULL CHECK (status IN ('issued','accepted','revoked','expired')),
  expires_at timestamptz NOT NULL, created_by_operator text NOT NULL,
  accepted_owner_id uuid REFERENCES app_user(id), accepted_at timestamptz,
  revoked_at timestamptz, created_at timestamptz NOT NULL DEFAULT now()
);
-- Anonymous identity flows have no owner until a verified callback is consumed.
-- Login resolves an active (issuer,subject); invitation creates/reuses only at
-- atomic invitation acceptance; registration only when server-side enrollment
-- mode is open and callback validation succeeds.
CREATE TABLE auth_attempt (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), flow_kind text NOT NULL CHECK(flow_kind IN ('login','invitation','registration')),
  flow_cookie_hash bytea NOT NULL UNIQUE, oidc_state_hash bytea UNIQUE, oidc_nonce_hash bytea NOT NULL,
  pkce_verifier_ciphertext bytea, pkce_key_version smallint NOT NULL CHECK(pkce_key_version > 0),
  credential_key_version smallint NOT NULL CHECK(credential_key_version > 0),
  invitation_id uuid REFERENCES pilot_invitation(id),
  state text NOT NULL CHECK(state IN ('started','provider_verified','invalid','accepted','expired','revoked')),
  provider_issuer text, provider_subject text, result_owner_id uuid, result_session_id uuid,
  expires_at timestamptz NOT NULL,
  completed_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
  CHECK((provider_issuer IS NULL) = (provider_subject IS NULL)),
  CHECK((result_owner_id IS NULL) = (result_session_id IS NULL)),
  CHECK((flow_kind='invitation') = (invitation_id IS NOT NULL)),
  CHECK(state <> 'provider_verified' OR (provider_issuer IS NOT NULL AND provider_subject IS NOT NULL)),
  CHECK((state='started') = (pkce_verifier_ciphertext IS NOT NULL)),
  CHECK(state <> 'accepted' OR completed_at IS NOT NULL),
  CHECK(state <> 'accepted' OR result_session_id IS NOT NULL),
  FOREIGN KEY(result_owner_id,result_session_id) REFERENCES auth_session(owner_id,id)
);
-- Composite target supports a semantic FK from anonymous idempotency rows.
ALTER TABLE auth_attempt ADD CONSTRAINT auth_attempt_id_flow_kind_uq UNIQUE(id,flow_kind);
-- Anonymous idempotency supports both flow starts and invitation acceptance.
-- Raw keys/cookies/derived sessions are never persisted; replayable cookies are
-- deterministically re-derived by the API from the raw request credentials and
-- versioned secrets, while only hashes and opaque result references are stored.
CREATE TABLE preauth_idempotency_record (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), operation text NOT NULL
    CHECK(operation IN ('start_login_attempt','start_invitation_attempt','start_registration_attempt','accept_invitation')),
  key_hash bytea NOT NULL, request_hash bytea NOT NULL,
  auth_attempt_id uuid NOT NULL, auth_attempt_flow_kind text NOT NULL
    CHECK(auth_attempt_flow_kind IN ('login','invitation','registration')),
  result_owner_id uuid, result_session_id uuid, response_status integer,
  credential_key_version smallint NOT NULL CHECK(credential_key_version > 0),
  record_state text NOT NULL CHECK(record_state IN ('reserved','completed')),
  expires_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
  UNIQUE(operation,key_hash),
  FOREIGN KEY(auth_attempt_id,auth_attempt_flow_kind) REFERENCES auth_attempt(id,flow_kind),
  FOREIGN KEY(result_owner_id,result_session_id) REFERENCES auth_session(owner_id,id),
  CHECK((record_state='completed') = (completed_at IS NOT NULL)),
  CHECK((result_owner_id IS NULL) = (result_session_id IS NULL)),
  CHECK(record_state <> 'completed' OR response_status IS NOT NULL),
  CHECK(operation <> 'accept_invitation' OR record_state <> 'completed' OR result_session_id IS NOT NULL),
  CHECK((operation='start_login_attempt' AND auth_attempt_flow_kind='login')
     OR (operation IN ('start_invitation_attempt','accept_invitation') AND auth_attempt_flow_kind='invitation')
     OR (operation='start_registration_attempt' AND auth_attempt_flow_kind='registration'))
);
CREATE TABLE pre_enrollment_session (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), session_cookie_hash bytea NOT NULL UNIQUE,
  auth_attempt_id uuid NOT NULL UNIQUE REFERENCES auth_attempt(id),
  credential_key_version smallint NOT NULL CHECK(credential_key_version > 0),
  issued_at timestamptz NOT NULL, expires_at timestamptz NOT NULL, revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK(expires_at > issued_at)
);
CREATE TABLE pilot_invitation_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), invitation_id uuid NOT NULL REFERENCES pilot_invitation(id),
  event_type text NOT NULL CHECK(event_type IN ('issued','revoked','accepted','expired')),
  actor_ref text NOT NULL, occurred_at timestamptz NOT NULL DEFAULT now(),
  request_ref text, reason_code text
);

CREATE TABLE account (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  label text NOT NULL, account_type_declared text NOT NULL CHECK (account_type_declared IN ('cash','margin','derivatives','unknown')),
  institution_kind_declared text CHECK(institution_kind_declared IN ('brokerage','exchange','wallet','other','unknown')),
  base_currency char(3), source_kind text NOT NULL CHECK(source_kind IN ('manual','csv','api_read')),
  source_label text, status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','archived','revoked','error')),
  revision bigint NOT NULL DEFAULT 1 CHECK(revision > 0), created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
);
CREATE INDEX account_owner_created_idx ON account(owner_id,created_at DESC,id DESC);

CREATE TABLE instrument (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  asset_class text NOT NULL CHECK(asset_class IN ('crypto','forex','equity','commodity','other')),
  symbol text NOT NULL, venue text, pair_base text, pair_quote text, quote_currency char(3),
  instrument_timezone text, session_calendar_ref text, contract_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id),
  CHECK((pair_base IS NULL) = (pair_quote IS NULL)),
  CHECK(asset_class <> 'forex' OR (pair_base IS NOT NULL AND pair_quote IS NOT NULL)),
  CHECK(pair_quote IS NULL OR (quote_currency IS NOT NULL AND quote_currency = pair_quote)),
  CHECK(pair_base IS NULL OR pair_base <> pair_quote),
  CHECK(asset_class <> 'forex' OR (pair_base ~ '^[A-Z]{3}$' AND pair_quote ~ '^[A-Z]{3}$'))
);
CREATE INDEX instrument_owner_symbol_idx ON instrument(owner_id,symbol,venue);

-- Immutable user-declared session rules used only when close-stamped bars must
-- be converted to [interval_start, interval_end). Inserted atomically with the
-- dataset revision; `rules` is validated and canonically hashed by the versioned
-- API parser. This is not an exchange/provider-verified calendar.
CREATE TABLE session_rule_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, instrument_id uuid NOT NULL,
  calendar_ref text NOT NULL, rule_version text NOT NULL, timezone_iana text NOT NULL,
  source_kind text NOT NULL CHECK(source_kind='user_declared_unverified'),
  source_ref text, rules jsonb NOT NULL CHECK(jsonb_typeof(rules)='object' AND rules ? 'weekly_sessions' AND jsonb_typeof(rules->'weekly_sessions')='array'),
  rule_hash bytea NOT NULL CHECK(octet_length(rule_hash)=32), created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,id,instrument_id), UNIQUE(owner_id,instrument_id,rule_hash),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id)
);

CREATE TABLE account_capability_evidence (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL,
  scope text NOT NULL, capability text NOT NULL, status text NOT NULL CHECK(status IN ('verified','user_declared_unverified','unknown','expired')),
  evidence_ref text, valid_from timestamptz, valid_until timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id),
  CHECK(valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from)
);

CREATE TABLE fill (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL, instrument_id uuid NOT NULL,
  side text NOT NULL CHECK(side IN ('buy','sell')), quantity numeric NOT NULL CHECK(quantity > 0),
  price numeric NOT NULL CHECK(price >= 0), price_currency char(3) NOT NULL,
  fee_amount numeric CHECK(fee_amount >= 0), fee_currency char(3),
  occurred_at timestamptz NOT NULL, ingested_at timestamptz NOT NULL DEFAULT now(),
  source_type text NOT NULL CHECK(source_type IN ('manual','csv','api_read')),
  source_provider text, source_key text, import_job_id uuid, source_row_id uuid,
  note text, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,account_id,id), UNIQUE(owner_id,account_id,instrument_id,id), UNIQUE(owner_id,account_id,id,import_job_id,source_row_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id),
  CHECK((fee_amount IS NULL) = (fee_currency IS NULL))
);
CREATE INDEX fill_account_time_idx ON fill(owner_id,account_id,occurred_at DESC,id DESC);
CREATE INDEX fill_instrument_time_idx ON fill(owner_id,instrument_id,occurred_at DESC,id DESC);
CREATE UNIQUE INDEX fill_source_dedupe_idx ON fill(owner_id,account_id,source_provider,source_key)
  WHERE source_provider IS NOT NULL AND source_key IS NOT NULL;

CREATE TABLE fill_correction (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, fill_id uuid NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), supersedes_id uuid,
  corrected_fields jsonb NOT NULL, reason text NOT NULL, actor_ref text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,fill_id,revision_no), UNIQUE(owner_id,fill_id,id),
  FOREIGN KEY(owner_id,fill_id) REFERENCES fill(owner_id,id),
  FOREIGN KEY(owner_id,fill_id,supersedes_id) REFERENCES fill_correction(owner_id,fill_id,id),
  CHECK((revision_no=1 AND supersedes_id IS NULL) OR (revision_no>1 AND supersedes_id IS NOT NULL))
);
CREATE UNIQUE INDEX fill_correction_one_successor_idx ON fill_correction(owner_id,fill_id,supersedes_id) WHERE supersedes_id IS NOT NULL;

CREATE TABLE cash_movement (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL,
  movement_type text NOT NULL CHECK(movement_type IN ('deposit','withdrawal','fee','funding','interest','adjustment','other')),
  amount numeric NOT NULL CHECK(amount <> 0), currency char(3) NOT NULL, occurred_at timestamptz NOT NULL,
  source_type text NOT NULL CHECK(source_type IN ('manual','csv','api_read')), source_provider text,
  source_key text, import_job_id uuid, source_row_id uuid, linked_fill_id uuid, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,account_id,id), UNIQUE(owner_id,account_id,id,import_job_id,source_row_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id),
  FOREIGN KEY(owner_id,account_id,linked_fill_id) REFERENCES fill(owner_id,account_id,id),
  CHECK((import_job_id IS NULL) = (source_row_id IS NULL))
);
CREATE INDEX cash_account_time_idx ON cash_movement(owner_id,account_id,occurred_at DESC,id DESC);
CREATE UNIQUE INDEX cash_source_dedupe_idx ON cash_movement(owner_id,account_id,source_provider,source_key)
  WHERE source_provider IS NOT NULL AND source_key IS NOT NULL;

CREATE TABLE cash_movement_correction (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, cash_movement_id uuid NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), supersedes_id uuid,
  corrected_fields jsonb NOT NULL, reason text NOT NULL, actor_ref text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,cash_movement_id,revision_no), UNIQUE(owner_id,cash_movement_id,id),
  FOREIGN KEY(owner_id,cash_movement_id) REFERENCES cash_movement(owner_id,id),
  FOREIGN KEY(owner_id,cash_movement_id,supersedes_id) REFERENCES cash_movement_correction(owner_id,cash_movement_id,id),
  CHECK((revision_no=1 AND supersedes_id IS NULL) OR (revision_no>1 AND supersedes_id IS NOT NULL))
);
CREATE UNIQUE INDEX cash_movement_correction_one_successor_idx ON cash_movement_correction(owner_id,cash_movement_id,supersedes_id) WHERE supersedes_id IS NOT NULL;

CREATE TABLE trade_group (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  account_id uuid NOT NULL, instrument_id uuid NOT NULL, label text, revision bigint NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,account_id,id), UNIQUE(owner_id,account_id,instrument_id,id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id), FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id)
);
CREATE TABLE trade_membership (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, trade_group_id uuid NOT NULL, fill_id uuid NOT NULL,
  account_id uuid NOT NULL, instrument_id uuid NOT NULL,
  revision_no bigint NOT NULL, active boolean NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,trade_group_id,fill_id,revision_no),
  FOREIGN KEY(owner_id,account_id,instrument_id,trade_group_id) REFERENCES trade_group(owner_id,account_id,instrument_id,id),
  FOREIGN KEY(owner_id,account_id,instrument_id,fill_id) REFERENCES fill(owner_id,account_id,instrument_id,id)
);
CREATE UNIQUE INDEX active_fill_group_idx ON trade_membership(owner_id,fill_id) WHERE active;

-- Allocation is an append-only interpretation of an existing cash cost; it
-- never creates another cash debit. The unallocated residual is a projection.
CREATE TABLE fee_attribution_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL,
  cash_movement_id uuid NOT NULL, fill_id uuid, trade_group_id uuid,
  sequence_no bigint NOT NULL CHECK(sequence_no > 0), event_type text NOT NULL CHECK(event_type IN ('allocate','reverse')),
  amount numeric NOT NULL CHECK(amount > 0), currency char(3) NOT NULL,
  supersedes_event_id uuid, reason_code text NOT NULL, actor_ref text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,account_id,id),
  UNIQUE(owner_id,cash_movement_id,sequence_no),
  FOREIGN KEY(owner_id,account_id,cash_movement_id) REFERENCES cash_movement(owner_id,account_id,id),
  FOREIGN KEY(owner_id,account_id,fill_id) REFERENCES fill(owner_id,account_id,id),
  FOREIGN KEY(owner_id,account_id,trade_group_id) REFERENCES trade_group(owner_id,account_id,id),
  FOREIGN KEY(owner_id,supersedes_event_id) REFERENCES fee_attribution_event(owner_id,id),
  CHECK(num_nonnulls(fill_id,trade_group_id) = 1),
  CHECK((event_type='reverse') = (supersedes_event_id IS NOT NULL))
);

CREATE TABLE idempotency_record (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  operation text NOT NULL, key_hash bytea NOT NULL, request_hash bytea NOT NULL,
  record_state text NOT NULL DEFAULT 'reserved' CHECK(record_state IN ('reserved','completed')),
  response_ref uuid, response_status integer, expires_at timestamptz NOT NULL,
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,operation,key_hash),
  CHECK((record_state='completed') = (completed_at IS NOT NULL)),
  CHECK(record_state <> 'completed' OR response_status IS NOT NULL)
);

CREATE TABLE import_job (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id), account_id uuid NOT NULL,
  kind text NOT NULL CHECK(kind IN ('trade_csv')), state text NOT NULL CHECK(state IN ('created','uploaded','parsing','review_ready','committing','committed','failed','cancelled')),
  source_fingerprint_hash bytea CHECK(source_fingerprint_hash IS NULL OR octet_length(source_fingerprint_hash)=32),
  source_fingerprint_key_version smallint CHECK(source_fingerprint_key_version IS NULL OR source_fingerprint_key_version > 0),
  source_header_fingerprint_hash bytea CHECK(source_header_fingerprint_hash IS NULL OR octet_length(source_header_fingerprint_hash)=32),
  source_header_fingerprint_key_version smallint CHECK(source_header_fingerprint_key_version IS NULL OR source_header_fingerprint_key_version > 0),
  source_header_cells jsonb CHECK(source_header_cells IS NULL OR jsonb_typeof(source_header_cells)='array'),
  source_row_count bigint CHECK(source_row_count IS NULL OR source_row_count > 0),
  source_uploaded_at timestamptz, mapping_revision bigint CHECK(mapping_revision IS NULL OR mapping_revision > 0),
  retention_policy_revision_id uuid,
  retention_data_class text NOT NULL DEFAULT 'trade_import_staging' CHECK(retention_data_class='trade_import_staging'),
  staging_expires_at timestamptz, source_cells_purged_at timestamptz,
  parent_attempt_id uuid, idempotency_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id), FOREIGN KEY(owner_id,idempotency_id) REFERENCES idempotency_record(owner_id,id),
  FOREIGN KEY(owner_id,parent_attempt_id) REFERENCES import_job(owner_id,id),
  UNIQUE(owner_id,id,mapping_revision), UNIQUE(owner_id,id,account_id),
  UNIQUE(owner_id,id,source_header_fingerprint_hash,source_header_fingerprint_key_version),
  CHECK((source_fingerprint_hash IS NULL AND source_fingerprint_key_version IS NULL AND source_header_fingerprint_hash IS NULL AND source_header_fingerprint_key_version IS NULL AND source_header_cells IS NULL AND state IN ('created','failed','cancelled')) OR (source_fingerprint_hash IS NOT NULL AND source_fingerprint_key_version IS NOT NULL AND source_header_fingerprint_hash IS NOT NULL AND source_header_fingerprint_key_version IS NOT NULL AND source_row_count IS NOT NULL AND source_uploaded_at IS NOT NULL AND retention_policy_revision_id IS NOT NULL AND staging_expires_at IS NOT NULL AND ((source_cells_purged_at IS NULL AND source_header_cells IS NOT NULL) OR (source_cells_purged_at IS NOT NULL AND source_header_cells IS NULL)))),
  CHECK(source_cells_purged_at IS NULL OR state IN ('committed','cancelled','failed')),
  CHECK(source_cells_purged_at IS NULL OR source_header_cells IS NULL),
  CHECK(state NOT IN ('committed','cancelled') OR source_cells_purged_at IS NOT NULL)
);
-- Mapping definitions are immutable revisions. NULL means no mapping has
-- been accepted; non-null job/row pointers are FK-checked below.
CREATE TABLE import_mapping_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, import_job_id uuid NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), mapping_spec jsonb NOT NULL CHECK(jsonb_typeof(mapping_spec)='object'),
  source_header_hash bytea NOT NULL CHECK(octet_length(source_header_hash)=32),
  source_header_hash_key_version smallint NOT NULL CHECK(source_header_hash_key_version>0),
  actor_ref text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,import_job_id,revision_no), UNIQUE(owner_id,import_job_id,id),
  FOREIGN KEY(owner_id,import_job_id) REFERENCES import_job(owner_id,id),
  FOREIGN KEY(owner_id,import_job_id,source_header_hash,source_header_hash_key_version)
    REFERENCES import_job(owner_id,id,source_header_fingerprint_hash,source_header_fingerprint_key_version)
);
ALTER TABLE import_job ADD CONSTRAINT import_job_current_mapping_fk
  FOREIGN KEY(owner_id,id,mapping_revision) REFERENCES import_mapping_revision(owner_id,import_job_id,revision_no)
  DEFERRABLE INITIALLY DEFERRED;
CREATE INDEX import_job_state_idx ON import_job(owner_id,state,created_at);
CREATE TABLE import_row (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, import_job_id uuid NOT NULL,
  row_ordinal bigint NOT NULL CHECK(row_ordinal > 0), row_fingerprint_hash bytea NOT NULL CHECK(octet_length(row_fingerprint_hash)=32),
  fingerprint_key_version smallint NOT NULL CHECK(fingerprint_key_version > 0),
  source_cells jsonb CHECK(source_cells IS NULL OR jsonb_typeof(source_cells)='array'),
  mapped_candidate jsonb CHECK(mapped_candidate IS NULL OR jsonb_typeof(mapped_candidate)='object'),
  row_state text NOT NULL DEFAULT 'staged' CHECK(row_state IN ('staged','valid','warning','invalid','duplicate','skipped','committed','cancelled')),
  mapping_revision bigint CHECK(mapping_revision IS NULL OR mapping_revision > 0), validation_code text,
  row_revision bigint NOT NULL DEFAULT 1 CHECK(row_revision > 0),
  validation_errors jsonb NOT NULL DEFAULT '[]'::jsonb CHECK(jsonb_typeof(validation_errors)='array'),
  duplicate_resolution text CHECK(duplicate_resolution IN ('skip','keep_both')), duplicate_decision_id uuid,
  commit_result text CHECK(commit_result IN ('fill','cash_movement','source_pnl_observation')), commit_link_id uuid, purged_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,id,mapping_revision), UNIQUE(owner_id,id,import_job_id),
  UNIQUE(owner_id,import_job_id,id,commit_result),
  UNIQUE(owner_id,import_job_id,row_ordinal), FOREIGN KEY(owner_id,import_job_id) REFERENCES import_job(owner_id,id),
  FOREIGN KEY(owner_id,import_job_id,mapping_revision) REFERENCES import_mapping_revision(owner_id,import_job_id,revision_no)
    DEFERRABLE INITIALLY DEFERRED,
  CHECK((row_state NOT IN ('committed','skipped','cancelled')) OR (source_cells IS NULL AND mapped_candidate IS NULL AND purged_at IS NOT NULL)),
  CHECK((row_state='committed' AND commit_result IS NOT NULL) OR (row_state<>'committed' AND commit_result IS NULL)),
  CHECK((row_state='committed') = (commit_link_id IS NOT NULL)),
  CHECK(row_state <> 'skipped' OR duplicate_resolution='skip'),
  CHECK((duplicate_resolution IS NULL) = (duplicate_decision_id IS NULL))
);
CREATE INDEX import_row_review_idx ON import_row(owner_id,import_job_id,row_ordinal,row_state);
-- Duplicate detection may find multiple fills, cash movements, or source P&L
-- observations. Matches are
-- evidence only; a decision is an append-only user event scoped to mapping rev.

CREATE TABLE source_pnl_observation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL,
  instrument_id uuid, source_kind text NOT NULL CHECK(source_kind IN ('manual','csv','api_read')),
  source_provider text, source_key text, scope text NOT NULL CHECK(scope IN ('fill','position_cycle','statement_period','unknown')),
  amount numeric NOT NULL, currency char(3) NOT NULL,
  amount_basis text NOT NULL CHECK(amount_basis IN ('gross','net','unknown')),
  fee_coverage text NOT NULL CHECK(fee_coverage IN ('included','excluded','partial','unknown')),
  observed_at timestamptz NOT NULL, period_start timestamptz, period_end timestamptz,
  fill_id uuid, position_cycle_ref char(64), import_job_id uuid, source_row_id uuid,
  revision_no bigint NOT NULL DEFAULT 1 CHECK(revision_no > 0), supersedes_id uuid, correction_reason text,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,account_id,id),
  UNIQUE(owner_id,account_id,id,import_job_id,source_row_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id),
  FOREIGN KEY(owner_id,account_id,fill_id) REFERENCES fill(owner_id,account_id,id),
  FOREIGN KEY(owner_id,import_job_id,account_id) REFERENCES import_job(owner_id,id,account_id),
  FOREIGN KEY(owner_id,source_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id),
  FOREIGN KEY(owner_id,account_id,supersedes_id) REFERENCES source_pnl_observation(owner_id,account_id,id),
  CHECK((import_job_id IS NULL) = (source_row_id IS NULL)),
  -- Only the imported root revision owns the source row and its typed commit link.
  -- Corrections preserve source_kind='csv' and inherit provenance through supersedes_id.
  CHECK(((source_kind='csv' AND revision_no=1) = (import_job_id IS NOT NULL))),
  CHECK((period_start IS NULL) = (period_end IS NULL)),
  CHECK(period_end IS NULL OR period_end > period_start),
  CHECK((scope='fill') = (fill_id IS NOT NULL)),
  CHECK((scope='position_cycle') = (position_cycle_ref IS NOT NULL)),
  CHECK((scope='statement_period') = (period_start IS NOT NULL)),
  CHECK((revision_no=1 AND supersedes_id IS NULL AND correction_reason IS NULL)
     OR (revision_no>1 AND supersedes_id IS NOT NULL AND correction_reason IS NOT NULL AND length(btrim(correction_reason))>0))
);
-- The correction service locks the predecessor and must append only from the
-- current leaf, with revision_no = predecessor.revision_no + 1. It preserves
-- owner/account and scope identity (scope, instrument_id, and the applicable
-- fill_id, position_cycle_ref, or statement period); a stale target or scope
-- change is rejected. This unique index prevents concurrent double successors.
CREATE UNIQUE INDEX source_pnl_one_successor_idx ON source_pnl_observation(owner_id,account_id,supersedes_id)
  WHERE supersedes_id IS NOT NULL;
CREATE UNIQUE INDEX source_pnl_import_row_once_idx ON source_pnl_observation(owner_id,import_job_id,source_row_id)
  WHERE import_job_id IS NOT NULL AND source_row_id IS NOT NULL;
CREATE INDEX source_pnl_account_time_idx ON source_pnl_observation(owner_id,account_id,observed_at DESC,id DESC);

CREATE TABLE import_duplicate_match (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL, import_job_id uuid NOT NULL, import_row_id uuid NOT NULL,
  mapping_revision bigint NOT NULL CHECK(mapping_revision > 0),
  matched_fill_id uuid, matched_cash_movement_id uuid, matched_source_pnl_observation_id uuid,
  match_kind text NOT NULL CHECK(match_kind IN ('strong_key','candidate_fingerprint')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,import_job_id,account_id) REFERENCES import_job(owner_id,id,account_id),
  FOREIGN KEY(owner_id,import_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id),
  FOREIGN KEY(owner_id,import_job_id,mapping_revision) REFERENCES import_mapping_revision(owner_id,import_job_id,revision_no),
  FOREIGN KEY(owner_id,account_id,matched_fill_id) REFERENCES fill(owner_id,account_id,id),
  FOREIGN KEY(owner_id,account_id,matched_cash_movement_id) REFERENCES cash_movement(owner_id,account_id,id),
  FOREIGN KEY(owner_id,account_id,matched_source_pnl_observation_id) REFERENCES source_pnl_observation(owner_id,account_id,id),
  CHECK(num_nonnulls(matched_fill_id,matched_cash_movement_id,matched_source_pnl_observation_id)=1)
);
CREATE TABLE import_duplicate_decision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, import_job_id uuid NOT NULL, import_row_id uuid NOT NULL,
  mapping_revision bigint NOT NULL CHECK(mapping_revision > 0), decision text NOT NULL CHECK(decision IN ('skip','keep_both')),
  reason_code text NOT NULL CHECK(reason_code IN ('same_source_record','same_activity','intentional_repeat','false_positive','other')),
  actor_ref text NOT NULL, idempotency_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,import_row_id,mapping_revision,idempotency_id),
  UNIQUE(owner_id,id,import_job_id,import_row_id,mapping_revision,decision),
  FOREIGN KEY(owner_id,import_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id),
  FOREIGN KEY(owner_id,idempotency_id) REFERENCES idempotency_record(owner_id,id),
  FOREIGN KEY(owner_id,import_job_id,mapping_revision) REFERENCES import_mapping_revision(owner_id,import_job_id,revision_no)
);
ALTER TABLE import_row ADD CONSTRAINT import_row_duplicate_decision_fk
  FOREIGN KEY(owner_id,duplicate_decision_id,import_job_id,id,mapping_revision,duplicate_resolution)
  REFERENCES import_duplicate_decision(owner_id,id,import_job_id,import_row_id,mapping_revision,decision)
  DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE import_row_override_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, import_job_id uuid NOT NULL, import_row_id uuid NOT NULL,
  mapping_revision bigint NOT NULL CHECK(mapping_revision > 0), row_revision bigint NOT NULL CHECK(row_revision > 0),
  field_keys text[] NOT NULL CHECK(cardinality(field_keys)>0), payload_fingerprint_hash bytea NOT NULL CHECK(octet_length(payload_fingerprint_hash)=32),
  fingerprint_key_version smallint NOT NULL CHECK(fingerprint_key_version>0),
  reason_code text NOT NULL CHECK(reason_code IN ('source_correction','mapping_exception','timezone_correction','fee_annotation','instrument_disambiguation','other')),
  actor_ref text NOT NULL, idempotency_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,id,import_job_id,import_row_id),
  UNIQUE(owner_id,import_row_id,row_revision), UNIQUE(owner_id,import_row_id,mapping_revision,idempotency_id),
  FOREIGN KEY(owner_id,import_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id),
  FOREIGN KEY(owner_id,import_job_id,mapping_revision) REFERENCES import_mapping_revision(owner_id,import_job_id,revision_no),
  FOREIGN KEY(owner_id,idempotency_id) REFERENCES idempotency_record(owner_id,id)
);
-- Corrected values remain purgeable staging payload; the append-only event above
-- preserves only who/when/why/which fields and a keyed fingerprint.
CREATE TABLE import_row_override_payload (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, import_job_id uuid NOT NULL,
  import_row_id uuid NOT NULL, override_revision_id uuid NOT NULL,
  field_overrides jsonb NOT NULL CHECK(jsonb_typeof(field_overrides)='object'),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,override_revision_id),
  FOREIGN KEY(owner_id,import_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id),
  FOREIGN KEY(owner_id,override_revision_id,import_job_id,import_row_id)
    REFERENCES import_row_override_revision(owner_id,id,import_job_id,import_row_id)
);

-- Typed, one-to-one source lineage for every imported ledger resource.
ALTER TABLE fill ADD CONSTRAINT fill_import_job_account_fk
  FOREIGN KEY(owner_id,import_job_id,account_id) REFERENCES import_job(owner_id,id,account_id)
  DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE fill ADD CONSTRAINT fill_import_row_fk
  FOREIGN KEY(owner_id,source_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id)
  DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE fill ADD CONSTRAINT fill_import_pair_ck CHECK((import_job_id IS NULL) = (source_row_id IS NULL));
ALTER TABLE fill ADD CONSTRAINT fill_csv_source_requires_import_ck
  CHECK((source_type='csv') = (import_job_id IS NOT NULL));
CREATE UNIQUE INDEX fill_import_row_once_idx ON fill(owner_id,import_job_id,source_row_id)
  WHERE import_job_id IS NOT NULL AND source_row_id IS NOT NULL;
ALTER TABLE cash_movement ADD CONSTRAINT cash_import_job_account_fk
  FOREIGN KEY(owner_id,import_job_id,account_id) REFERENCES import_job(owner_id,id,account_id)
  DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE cash_movement ADD CONSTRAINT cash_import_row_fk
  FOREIGN KEY(owner_id,source_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id)
  DEFERRABLE INITIALLY DEFERRED;
CREATE UNIQUE INDEX cash_import_row_once_idx ON cash_movement(owner_id,import_job_id,source_row_id)
  WHERE import_job_id IS NOT NULL AND source_row_id IS NOT NULL;
ALTER TABLE cash_movement ADD CONSTRAINT cash_csv_source_requires_import_ck
  CHECK((source_type='csv') = (import_job_id IS NOT NULL));
CREATE TABLE import_commit_link (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL,
  import_job_id uuid NOT NULL, import_row_id uuid NOT NULL, resource_kind text NOT NULL CHECK(resource_kind IN ('fill','cash_movement','source_pnl_observation')),
  fill_id uuid, cash_movement_id uuid, source_pnl_observation_id uuid, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,import_job_id,import_row_id),
  UNIQUE(owner_id,import_job_id,import_row_id,id),
  UNIQUE(owner_id,import_job_id,import_row_id,resource_kind),
  UNIQUE(owner_id,account_id,fill_id,import_job_id,import_row_id),
  UNIQUE(owner_id,account_id,cash_movement_id,import_job_id,import_row_id),
  UNIQUE(owner_id,account_id,source_pnl_observation_id,import_job_id,import_row_id),
  FOREIGN KEY(owner_id,import_job_id,account_id) REFERENCES import_job(owner_id,id,account_id),
  FOREIGN KEY(owner_id,import_row_id,import_job_id) REFERENCES import_row(owner_id,id,import_job_id),
  FOREIGN KEY(owner_id,account_id,fill_id,import_job_id,import_row_id) REFERENCES fill(owner_id,account_id,id,import_job_id,source_row_id),
  FOREIGN KEY(owner_id,account_id,cash_movement_id,import_job_id,import_row_id) REFERENCES cash_movement(owner_id,account_id,id,import_job_id,source_row_id),
  FOREIGN KEY(owner_id,account_id,source_pnl_observation_id,import_job_id,import_row_id)
    REFERENCES source_pnl_observation(owner_id,account_id,id,import_job_id,source_row_id),
  CHECK(num_nonnulls(fill_id,cash_movement_id,source_pnl_observation_id)=1),
  CHECK((resource_kind='fill' AND fill_id IS NOT NULL AND cash_movement_id IS NULL AND source_pnl_observation_id IS NULL)
     OR (resource_kind='cash_movement' AND fill_id IS NULL AND cash_movement_id IS NOT NULL AND source_pnl_observation_id IS NULL)
     OR (resource_kind='source_pnl_observation' AND fill_id IS NULL AND cash_movement_id IS NULL AND source_pnl_observation_id IS NOT NULL))
);
ALTER TABLE import_row ADD CONSTRAINT import_row_commit_link_fk
  FOREIGN KEY(owner_id,import_job_id,id,commit_link_id) REFERENCES import_commit_link(owner_id,import_job_id,import_row_id,id)
  DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE import_row ADD CONSTRAINT import_row_commit_kind_fk
  FOREIGN KEY(owner_id,import_job_id,id,commit_result)
  REFERENCES import_commit_link(owner_id,import_job_id,import_row_id,resource_kind)
  DEFERRABLE INITIALLY DEFERRED;
-- Reverse deferred references require every imported ledger item to have the
-- single typed link for its exact source row. Non-import records have NULL refs.
ALTER TABLE fill ADD CONSTRAINT fill_import_commit_link_fk
  FOREIGN KEY(owner_id,account_id,id,import_job_id,source_row_id)
  REFERENCES import_commit_link(owner_id,account_id,fill_id,import_job_id,import_row_id)
  DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE cash_movement ADD CONSTRAINT cash_import_commit_link_fk
  FOREIGN KEY(owner_id,account_id,id,import_job_id,source_row_id)
  REFERENCES import_commit_link(owner_id,account_id,cash_movement_id,import_job_id,import_row_id)
  DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE source_pnl_observation ADD CONSTRAINT source_pnl_import_commit_link_fk
  FOREIGN KEY(owner_id,account_id,id,import_job_id,source_row_id)
  REFERENCES import_commit_link(owner_id,account_id,source_pnl_observation_id,import_job_id,import_row_id)
  DEFERRABLE INITIALLY DEFERRED;

-- Rights decisions and retention rules are revisioned facts. A current row or a
-- user declaration never grants an unversioned permission to ingest or compute.
CREATE TABLE retention_policy (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), policy_key text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE retention_policy_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), retention_policy_id uuid NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), data_class text NOT NULL,
  status text NOT NULL CHECK(status IN ('draft','approved','revoked')),
  retention_days integer CHECK(retention_days IS NULL OR retention_days > 0),
  disposition text NOT NULL CHECK(disposition IN ('purge','review','retain_until_revoked')),
  legal_basis_ref text, approved_by text, approved_at timestamptz,
  effective_from timestamptz, effective_until timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(retention_policy_id,id), UNIQUE(retention_policy_id,revision_no), UNIQUE(id,data_class),
  FOREIGN KEY(retention_policy_id) REFERENCES retention_policy(id),
  CHECK(status <> 'approved' OR (retention_days IS NOT NULL AND approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CHECK(effective_until IS NULL OR effective_from IS NULL OR effective_until > effective_from)
);
ALTER TABLE import_job ADD CONSTRAINT import_job_staging_policy_class_fk
  FOREIGN KEY(retention_policy_revision_id,retention_data_class)
  REFERENCES retention_policy_revision(id,data_class);
CREATE TABLE data_entitlement (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  source_ref text NOT NULL, data_class text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,id,data_class)
);
CREATE TABLE entitlement_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, entitlement_id uuid NOT NULL,
  data_class text NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), status text NOT NULL CHECK(status IN ('unknown','user_declared_unverified','approved','expired','revoked')),
  reviewer_ref text, evidence_ref text, retention_policy_revision_id uuid,
  valid_from timestamptz, valid_until timestamptz, revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,entitlement_id,id), UNIQUE(owner_id,entitlement_id,revision_no),
  FOREIGN KEY(owner_id,entitlement_id,data_class) REFERENCES data_entitlement(owner_id,id,data_class),
  FOREIGN KEY(retention_policy_revision_id,data_class) REFERENCES retention_policy_revision(id,data_class),
  CHECK(valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from),
  CHECK(status <> 'approved' OR (reviewer_ref IS NOT NULL AND evidence_ref IS NOT NULL AND retention_policy_revision_id IS NOT NULL))
);
CREATE TABLE entitlement_scope (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, entitlement_id uuid NOT NULL,
  entitlement_revision_id uuid NOT NULL,
  operation text NOT NULL CHECK(operation IN ('receive','store','private_chart','compute','backtest','export','redistribute')),
  decision text NOT NULL CHECK(decision IN ('allow','deny','unknown','conditional')),
  conditions jsonb NOT NULL DEFAULT '{}'::jsonb, UNIQUE(owner_id,id), UNIQUE(owner_id,entitlement_revision_id,id),
  UNIQUE(owner_id,entitlement_revision_id,id,operation), UNIQUE(owner_id,entitlement_revision_id,operation),
  FOREIGN KEY(owner_id,entitlement_id) REFERENCES data_entitlement(owner_id,id),
  FOREIGN KEY(owner_id,entitlement_id,entitlement_revision_id) REFERENCES entitlement_revision(owner_id,entitlement_id,id)
);
CREATE TABLE market_dataset (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, instrument_id uuid NOT NULL,
  venue text, timeframe text NOT NULL, source_ref text NOT NULL,
  revision bigint NOT NULL DEFAULT 1 CHECK(revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,id,instrument_id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id)
);
CREATE TABLE dataset_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, dataset_id uuid NOT NULL, instrument_id uuid NOT NULL, revision_no bigint NOT NULL,
  content_hash bytea NOT NULL, entitlement_revision_id uuid NOT NULL, session_rule_snapshot_id uuid,
  timestamp_semantics text NOT NULL CHECK(timestamp_semantics IN ('bar_open_offset','bar_close_offset','bar_open_local','bar_close_local')),
  source_timezone text,
  volume_kind text NOT NULL CHECK(volume_kind IN ('none','base','quote','contracts','tick_count','other','unknown')),
  volume_unit text,
  adjustment_status text NOT NULL CHECK(adjustment_status IN ('adjusted','unadjusted','unknown')),
  adjustment_methodology_ref text CHECK(adjustment_methodology_ref IS NULL OR length(adjustment_methodology_ref) BETWEEN 1 AND 200),
  adjustment_evidence_locator text CHECK(adjustment_evidence_locator IS NULL OR length(adjustment_evidence_locator) BETWEEN 1 AND 2048),
  adjustment_evidence_sha256 text CHECK(adjustment_evidence_sha256 IS NULL OR adjustment_evidence_sha256 ~ '^[a-f0-9]{64}$'),
  adjustment_evidence_covers_from timestamptz, adjustment_evidence_covers_to timestamptz,
  adjustment_evidence_review_state text NOT NULL DEFAULT 'not_provided'
    CHECK(adjustment_evidence_review_state IN ('not_provided','owner_accepted','owner_rejected')),
  adjustment_evidence_reviewed_at timestamptz,
  status text NOT NULL CHECK(status IN ('preview','pending_rights','cleared','revoked','deleted')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,id,entitlement_revision_id),
  UNIQUE(owner_id,id,instrument_id), UNIQUE(owner_id,id,instrument_id,entitlement_revision_id), UNIQUE(owner_id,dataset_id,revision_no),
  FOREIGN KEY(owner_id,dataset_id,instrument_id) REFERENCES market_dataset(owner_id,id,instrument_id),
  FOREIGN KEY(owner_id,entitlement_revision_id) REFERENCES entitlement_revision(owner_id,id),
  FOREIGN KEY(owner_id,session_rule_snapshot_id,instrument_id) REFERENCES session_rule_snapshot(owner_id,id,instrument_id),
  CHECK((timestamp_semantics IN ('bar_close_offset','bar_close_local')) = (session_rule_snapshot_id IS NOT NULL)),
  CHECK((timestamp_semantics IN ('bar_open_local','bar_close_local')) = (source_timezone IS NOT NULL)),
  CHECK((volume_kind='other') = (volume_unit IS NOT NULL)),
  CHECK(volume_unit IS NULL OR length(volume_unit) <= 40),
  CHECK((adjustment_evidence_covers_from IS NULL) = (adjustment_evidence_covers_to IS NULL)),
  CHECK(adjustment_evidence_covers_to IS NULL OR adjustment_evidence_covers_to > adjustment_evidence_covers_from),
  CHECK(adjustment_evidence_review_state <> 'owner_accepted' OR
        (adjustment_status='adjusted' AND adjustment_methodology_ref IS NOT NULL
         AND (adjustment_evidence_locator IS NOT NULL OR adjustment_evidence_sha256 IS NOT NULL)
         AND adjustment_evidence_covers_from IS NOT NULL AND adjustment_evidence_covers_to IS NOT NULL
         AND adjustment_evidence_reviewed_at IS NOT NULL)),
  CHECK(adjustment_evidence_review_state <> 'owner_rejected' OR
        (adjustment_methodology_ref IS NOT NULL
         AND (adjustment_evidence_locator IS NOT NULL OR adjustment_evidence_sha256 IS NOT NULL)
         AND adjustment_evidence_covers_from IS NOT NULL AND adjustment_evidence_covers_to IS NOT NULL
         AND adjustment_evidence_reviewed_at IS NOT NULL)),
  CHECK(adjustment_evidence_review_state <> 'not_provided' OR
        (adjustment_methodology_ref IS NULL AND adjustment_evidence_locator IS NULL
         AND adjustment_evidence_sha256 IS NULL AND adjustment_evidence_covers_from IS NULL
         AND adjustment_evidence_covers_to IS NULL AND adjustment_evidence_reviewed_at IS NULL))
);
CREATE TABLE market_bar (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, dataset_revision_id uuid NOT NULL,
  interval_start timestamptz NOT NULL, interval_end timestamptz NOT NULL,
  open numeric NOT NULL CHECK(open > 0), high numeric NOT NULL CHECK(high > 0), low numeric NOT NULL CHECK(low > 0), close numeric NOT NULL CHECK(close > 0),
  volume numeric CHECK(volume >= 0), quality_flags text[] NOT NULL DEFAULT '{}',
  UNIQUE(owner_id,id), UNIQUE(owner_id,dataset_revision_id,interval_start),
  FOREIGN KEY(owner_id,dataset_revision_id) REFERENCES dataset_revision(owner_id,id),
  CHECK(interval_end > interval_start), CHECK(high >= GREATEST(open,close,low)), CHECK(low <= LEAST(open,close,high))
);
CREATE INDEX market_bar_time_idx ON market_bar(owner_id,dataset_revision_id,interval_start);
CREATE TABLE watchlist_entry (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, instrument_id uuid NOT NULL,
  group_name text, ordinal integer, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,instrument_id), FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id)
);

-- User-entered market/geopolitical context only. V1 does not fetch or verify
-- linked sources. The current row is revisioned for If-Match updates; linked
-- instruments are an explicit owner-scoped relation, never an inferred mapping.
CREATE TABLE context_entry (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  entry_type text NOT NULL CHECK(entry_type IN ('source','claim','note')),
  category text NOT NULL CHECK(category IN ('macro','geopolitical','central_bank','corporate','other')),
  title text NOT NULL CHECK(length(title) BETWEEN 1 AND 240),
  user_summary text CHECK(user_summary IS NULL OR length(user_summary) <= 8000),
  region text CHECK(region IS NULL OR length(region) <= 160),
  publisher_declared text CHECK(publisher_declared IS NULL OR length(publisher_declared) <= 200),
  source_url text CHECK(source_url IS NULL OR length(source_url) <= 2048),
  event_at timestamptz, published_at timestamptz, observed_at timestamptz NOT NULL,
  event_timezone text,
  verification_state text NOT NULL DEFAULT 'user_provided_unverified'
    CHECK(verification_state IN ('user_provided_unverified','reviewed','disputed','corrected','withdrawn')),
  revision bigint NOT NULL DEFAULT 1 CHECK(revision > 0), deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id)
);
CREATE INDEX context_entry_owner_time_idx ON context_entry(owner_id,observed_at DESC,id DESC)
  WHERE deleted_at IS NULL;
CREATE TABLE context_entry_instrument (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL,
  context_entry_id uuid NOT NULL, instrument_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,context_entry_id,instrument_id),
  FOREIGN KEY(owner_id,context_entry_id) REFERENCES context_entry(owner_id,id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id)
);

CREATE TABLE journal_entry (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  current_revision bigint NOT NULL DEFAULT 1, deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
);
CREATE TABLE journal_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, journal_entry_id uuid NOT NULL,
  revision_no bigint NOT NULL, title text NOT NULL, body_ciphertext bytea NOT NULL, body_nonce bytea NOT NULL,
  tags text[] NOT NULL DEFAULT '{}', linked_fill_id uuid, linked_instrument_id uuid, linked_strategy_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,journal_entry_id,revision_no),
  FOREIGN KEY(owner_id,journal_entry_id) REFERENCES journal_entry(owner_id,id),
  FOREIGN KEY(owner_id,linked_fill_id) REFERENCES fill(owner_id,id),
  FOREIGN KEY(owner_id,linked_instrument_id) REFERENCES instrument(owner_id,id)
);
CREATE INDEX journal_owner_created_idx ON journal_entry(owner_id,created_at DESC,id DESC);

-- GeoCase is user-authored and source-linked; no V1 fetch, AI, or causal inference.
CREATE TABLE geo_case (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id), current_revision bigint NOT NULL DEFAULT 1,
  state text NOT NULL CHECK(state IN ('draft','expectation_frozen','outcome_review','closed','archived')),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
);
CREATE TABLE geo_case_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL, revision_no bigint NOT NULL,
  title text NOT NULL, event_occurred_at timestamptz NOT NULL, published_at timestamptz, region text, recorded_at timestamptz NOT NULL DEFAULT now(),
  summary text, content_hash bytea, UNIQUE(owner_id,id), UNIQUE(owner_id,case_id,revision_no),
  UNIQUE(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id)
);
ALTER TABLE geo_case ADD CONSTRAINT geo_case_current_revision_fk
  FOREIGN KEY(owner_id,id,current_revision) REFERENCES geo_case_revision(owner_id,case_id,revision_no)
  DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE geo_case_revision_instrument (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, case_revision_id uuid NOT NULL,
  instrument_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,case_revision_id,instrument_id),
  FOREIGN KEY(owner_id,case_id,case_revision_id) REFERENCES geo_case_revision(owner_id,case_id,id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id)
);
CREATE TABLE geo_source_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  title text NOT NULL, source_ref text NOT NULL, publisher text NOT NULL, url text, published_at timestamptz, observed_at timestamptz NOT NULL,
  verification_state text NOT NULL CHECK(verification_state IN ('recorded','source_linked','reviewed','corroborated','disputed','revoked')),
  source_hash bytea, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id)
);
CREATE TABLE geo_claim_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  revision_no bigint NOT NULL, claim_text text NOT NULL,
  claim_status text NOT NULL CHECK(claim_status IN ('asserted','supported','disputed','withdrawn','unverified')),
  valid_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id)
);
CREATE TABLE geo_claim_source (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, claim_revision_id uuid NOT NULL,
  source_revision_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,claim_revision_id,source_revision_id),
  FOREIGN KEY(owner_id,case_id,claim_revision_id) REFERENCES geo_claim_revision(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id,source_revision_id) REFERENCES geo_source_revision(owner_id,case_id,id)
);
CREATE TABLE geo_classification (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  claim_revision_id uuid, taxonomy_version text NOT NULL, category text NOT NULL, rationale text,
  classified_by text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id),
  FOREIGN KEY(owner_id,case_id,claim_revision_id) REFERENCES geo_claim_revision(owner_id,case_id,id)
);
CREATE TABLE geo_hypothesis_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  revision_no bigint NOT NULL, market_factor text NOT NULL,
  direction text CHECK(direction IN ('up','down','mixed','unknown')),
  conditions text, horizon_start timestamptz, horizon_end timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id)
);
CREATE TABLE geo_hypothesis_instrument (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, hypothesis_revision_id uuid NOT NULL,
  instrument_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,hypothesis_revision_id,instrument_id),
  FOREIGN KEY(owner_id,case_id,hypothesis_revision_id) REFERENCES geo_hypothesis_revision(owner_id,case_id,id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id)
);
CREATE TABLE expectation_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  case_revision_id uuid NOT NULL,
  as_of timestamptz NOT NULL, content_hash bytea NOT NULL,
  expected_observable text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id),
  FOREIGN KEY(owner_id,case_id,case_revision_id) REFERENCES geo_case_revision(owner_id,case_id,id)
);
CREATE TABLE expectation_hypothesis (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, expectation_snapshot_id uuid NOT NULL,
  hypothesis_revision_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,expectation_snapshot_id,hypothesis_revision_id),
  FOREIGN KEY(owner_id,case_id,expectation_snapshot_id) REFERENCES expectation_snapshot(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id,hypothesis_revision_id) REFERENCES geo_hypothesis_revision(owner_id,case_id,id)
);
CREATE TABLE expectation_source (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, expectation_snapshot_id uuid NOT NULL,
  source_revision_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,expectation_snapshot_id,source_revision_id),
  FOREIGN KEY(owner_id,case_id,expectation_snapshot_id) REFERENCES expectation_snapshot(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id,source_revision_id) REFERENCES geo_source_revision(owner_id,case_id,id)
);
-- FX observations are directional and immutable. A conversion records the exact
-- observation used; inverse/triangulated rates are never implicit.
CREATE TABLE fx_rate_observation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  base_currency char(3) NOT NULL, quote_currency char(3) NOT NULL,
  quote_per_base numeric NOT NULL CHECK(quote_per_base > 0),
  observed_at timestamptz NOT NULL, source_kind text NOT NULL CHECK(source_kind IN ('user_manual','csv','dataset','provider_read')),
  source_ref text NOT NULL, dataset_revision_id uuid, quality_state text NOT NULL CHECK(quality_state IN ('valid','partial','unverified','stale','revoked')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,id,base_currency,quote_currency),
  FOREIGN KEY(owner_id,dataset_revision_id) REFERENCES dataset_revision(owner_id,id),
  CHECK(base_currency <> quote_currency)
);
CREATE INDEX fx_rate_pair_time_idx ON fx_rate_observation(owner_id,base_currency,quote_currency,observed_at DESC);

CREATE TABLE portfolio_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL,
  as_of timestamptz NOT NULL, content_hash bytea NOT NULL, source_status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,id,account_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id)
);
CREATE TABLE portfolio_position_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, portfolio_snapshot_id uuid NOT NULL,
  account_id uuid NOT NULL, instrument_id uuid NOT NULL,
  quantity numeric NOT NULL, mark_price numeric NOT NULL CHECK(mark_price > 0), mark_currency char(3) NOT NULL,
  marked_at timestamptz NOT NULL, source_ref text NOT NULL, dataset_revision_id uuid, fx_rate_observation_id uuid,
  quality_state text NOT NULL CHECK(quality_state IN ('valid','partial','stale','unavailable')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,portfolio_snapshot_id,instrument_id), UNIQUE(owner_id,portfolio_snapshot_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,account_id) REFERENCES portfolio_snapshot(owner_id,id,account_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id),
  FOREIGN KEY(owner_id,dataset_revision_id) REFERENCES dataset_revision(owner_id,id),
  FOREIGN KEY(owner_id,fx_rate_observation_id) REFERENCES fx_rate_observation(owner_id,id)
);
CREATE TABLE portfolio_cash_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, portfolio_snapshot_id uuid NOT NULL,
  account_id uuid NOT NULL, currency char(3) NOT NULL, balance numeric NOT NULL,
  observed_at timestamptz NOT NULL, source_ref text NOT NULL, fx_rate_observation_id uuid,
  quality_state text NOT NULL CHECK(quality_state IN ('valid','partial','stale','unavailable')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,portfolio_snapshot_id,currency), UNIQUE(owner_id,portfolio_snapshot_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,account_id) REFERENCES portfolio_snapshot(owner_id,id,account_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id),
  FOREIGN KEY(owner_id,fx_rate_observation_id) REFERENCES fx_rate_observation(owner_id,id)
);
CREATE TABLE what_if_run (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  expectation_snapshot_id uuid, portfolio_snapshot_id uuid NOT NULL, valuation_currency char(3) NOT NULL,
  aggregate_result jsonb NOT NULL, limitations jsonb NOT NULL,
  formula_version text NOT NULL, input_hash bytea NOT NULL, result_hash bytea,
  run_state text NOT NULL CHECK(run_state IN ('complete','partial','not_calculable')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,id,portfolio_snapshot_id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id),
  FOREIGN KEY(owner_id,case_id,expectation_snapshot_id) REFERENCES expectation_snapshot(owner_id,case_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id) REFERENCES portfolio_snapshot(owner_id,id)
);
CREATE TABLE what_if_shock (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, what_if_run_id uuid NOT NULL,
  portfolio_snapshot_id uuid NOT NULL, shock_order integer NOT NULL CHECK(shock_order > 0),
  shock_kind text NOT NULL CHECK(shock_kind IN ('position_price','currency_fx')),
  portfolio_position_snapshot_id uuid, affected_currency char(3),
  shock_unit text NOT NULL CHECK(shock_unit IN ('percent','absolute_price')),
  shock_value numeric NOT NULL, shock_currency char(3),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,what_if_run_id,shock_order), UNIQUE(owner_id,what_if_run_id,id),
  FOREIGN KEY(owner_id,what_if_run_id,portfolio_snapshot_id) REFERENCES what_if_run(owner_id,id,portfolio_snapshot_id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,portfolio_position_snapshot_id) REFERENCES portfolio_position_snapshot(owner_id,portfolio_snapshot_id,id),
  CHECK((shock_kind='position_price') = (portfolio_position_snapshot_id IS NOT NULL)),
  CHECK((shock_kind='currency_fx') = (affected_currency IS NOT NULL)),
  CHECK((shock_unit='absolute_price') = (shock_currency IS NOT NULL)),
  CHECK((shock_kind='currency_fx' AND shock_unit='percent') OR (shock_kind='position_price' AND shock_unit IN ('percent','absolute_price')))
);
CREATE TABLE what_if_result_line (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, what_if_run_id uuid NOT NULL, portfolio_snapshot_id uuid NOT NULL,
  shock_id uuid, row_kind text NOT NULL CHECK(row_kind IN ('position','cash')), portfolio_position_snapshot_id uuid, portfolio_cash_snapshot_id uuid, metric_key text NOT NULL,
  pre_shock_value numeric, post_shock_value numeric, currency char(3),
  result_state text NOT NULL CHECK(result_state IN ('valid','partial','not_calculable','excluded')),
  fx_rate_observation_id uuid, formula_version text NOT NULL, limitation_code text,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,what_if_run_id,portfolio_snapshot_id) REFERENCES what_if_run(owner_id,id,portfolio_snapshot_id),
  FOREIGN KEY(owner_id,what_if_run_id,shock_id) REFERENCES what_if_shock(owner_id,what_if_run_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,portfolio_position_snapshot_id) REFERENCES portfolio_position_snapshot(owner_id,portfolio_snapshot_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,portfolio_cash_snapshot_id) REFERENCES portfolio_cash_snapshot(owner_id,portfolio_snapshot_id,id),
  FOREIGN KEY(owner_id,fx_rate_observation_id) REFERENCES fx_rate_observation(owner_id,id),
  CHECK((row_kind='position' AND portfolio_position_snapshot_id IS NOT NULL AND portfolio_cash_snapshot_id IS NULL) OR (row_kind='cash' AND portfolio_cash_snapshot_id IS NOT NULL AND portfolio_position_snapshot_id IS NULL)),
  CHECK(result_state NOT IN ('not_calculable','excluded') OR post_shock_value IS NULL),
  CHECK(result_state <> 'excluded' OR pre_shock_value IS NULL)
);
CREATE TABLE outcome_verification (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  expectation_snapshot_id uuid NOT NULL, outcome_state text NOT NULL CHECK(outcome_state IN ('observed','not_observed','not_verifiable','disputed')),
  summary text NOT NULL, outcome_at timestamptz NOT NULL,
  evidence_state text NOT NULL CHECK(evidence_state IN ('recorded','reviewed','corroborated','disputed','outcome_verified')),
  verified_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,case_id,id), UNIQUE(owner_id,case_id,id,expectation_snapshot_id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id),
  FOREIGN KEY(owner_id,case_id,expectation_snapshot_id) REFERENCES expectation_snapshot(owner_id,case_id,id)
);
CREATE TABLE outcome_observation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  outcome_verification_id uuid NOT NULL, metric_key text NOT NULL, observed_value numeric NOT NULL,
  unit text NOT NULL, currency char(3), observed_from timestamptz NOT NULL, observed_to timestamptz NOT NULL,
  source_revision_id uuid NOT NULL, evidence_state text NOT NULL CHECK(evidence_state IN ('recorded','reviewed','corroborated','disputed','outcome_verified')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,case_id,outcome_verification_id) REFERENCES outcome_verification(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id,source_revision_id) REFERENCES geo_source_revision(owner_id,case_id,id),
  CHECK(observed_to > observed_from)
);
CREATE TABLE outcome_evidence (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, outcome_verification_id uuid NOT NULL,
  source_revision_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,outcome_verification_id,source_revision_id),
  FOREIGN KEY(owner_id,case_id,outcome_verification_id) REFERENCES outcome_verification(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id,source_revision_id) REFERENCES geo_source_revision(owner_id,case_id,id)
);
CREATE TABLE geo_post_mortem (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, case_id uuid NOT NULL,
  expectation_snapshot_id uuid NOT NULL,
  analysis text NOT NULL, observed_error_reason text, learning_notes text,
  attribution_state text NOT NULL CHECK(attribution_state IN ('reason_identified','no_determinable_reason','investigation_open')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,case_id,id), UNIQUE(owner_id,case_id,id,expectation_snapshot_id),
  FOREIGN KEY(owner_id,case_id) REFERENCES geo_case(owner_id,id),
  FOREIGN KEY(owner_id,case_id,expectation_snapshot_id) REFERENCES expectation_snapshot(owner_id,case_id,id)
);
CREATE TABLE post_mortem_outcome (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, post_mortem_id uuid NOT NULL,
  expectation_snapshot_id uuid NOT NULL, outcome_verification_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(owner_id,post_mortem_id,outcome_verification_id),
  FOREIGN KEY(owner_id,case_id,post_mortem_id,expectation_snapshot_id) REFERENCES geo_post_mortem(owner_id,case_id,id,expectation_snapshot_id),
  FOREIGN KEY(owner_id,case_id,outcome_verification_id,expectation_snapshot_id) REFERENCES outcome_verification(owner_id,case_id,id,expectation_snapshot_id)
);
CREATE TABLE post_mortem_evidence (
  owner_id uuid NOT NULL, case_id uuid NOT NULL, post_mortem_id uuid NOT NULL,
  source_revision_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,post_mortem_id,source_revision_id),
  FOREIGN KEY(owner_id,case_id,post_mortem_id) REFERENCES geo_post_mortem(owner_id,case_id,id),
  FOREIGN KEY(owner_id,case_id,source_revision_id) REFERENCES geo_source_revision(owner_id,case_id,id)
);

-- Strategy DSL/run artifacts are immutable and physically separate from account fills.
CREATE TABLE strategy (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  name text NOT NULL, status text NOT NULL CHECK(status IN ('active','archived')),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
);
CREATE TABLE workspace_item (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  item_kind text NOT NULL CHECK(item_kind IN ('routine','task','reminder_link')),
  title text NOT NULL CHECK(length(title) BETWEEN 1 AND 160), body text CHECK(body IS NULL OR length(body) <= 4000),
  state text NOT NULL CHECK(state IN ('open','done','archived')), due_at timestamptz,
  related_account_id uuid, related_trade_group_id uuid, related_strategy_id uuid, related_geo_case_id uuid,
  revision bigint NOT NULL DEFAULT 1 CHECK(revision > 0), deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,related_account_id) REFERENCES account(owner_id,id),
  FOREIGN KEY(owner_id,related_trade_group_id) REFERENCES trade_group(owner_id,id),
  FOREIGN KEY(owner_id,related_strategy_id) REFERENCES strategy(owner_id,id),
  FOREIGN KEY(owner_id,related_geo_case_id) REFERENCES geo_case(owner_id,id),
  CHECK(item_kind <> 'reminder_link' OR num_nonnulls(related_account_id,related_trade_group_id,related_strategy_id,related_geo_case_id) = 1),
  CHECK(item_kind = 'reminder_link' OR num_nonnulls(related_account_id,related_trade_group_id,related_strategy_id,related_geo_case_id) = 0)
);
CREATE INDEX workspace_item_owner_due_idx ON workspace_item(owner_id,due_at,id) WHERE deleted_at IS NULL;
CREATE TABLE strategy_version (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, strategy_id uuid NOT NULL,
  version_no bigint NOT NULL, source_text text NOT NULL, ast jsonb NOT NULL, content_hash bytea NOT NULL,
  parser_version text NOT NULL, formula_version text NOT NULL, params jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,strategy_id,version_no),
  FOREIGN KEY(owner_id,strategy_id) REFERENCES strategy(owner_id,id)
);
CREATE TABLE contract_profile (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  display_name text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
);
CREATE TABLE contract_profile_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, contract_profile_id uuid NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), model_type text NOT NULL CHECK(model_type IN ('deliverable_spot_funded','rolling_spot_margin','fx_cfd')),
  provenance_state text NOT NULL CHECK(provenance_state IN ('user_declared_unverified','reviewed')),
  provider_or_contract_family text, contract_id text,
  base_currency char(3) NOT NULL, quote_currency char(3) NOT NULL, quote_convention text NOT NULL CHECK(quote_convention IN ('quote_per_base','base_per_quote')),
  settlement_currency char(3) NOT NULL, collateral_currency char(3), target_notional_currency char(3) NOT NULL,
  quantity_unit text NOT NULL, contract_size numeric NOT NULL CHECK(contract_size > 0),
  minimum_quantity numeric NOT NULL CHECK(minimum_quantity > 0), quantity_step numeric NOT NULL CHECK(quantity_step > 0),
  contract_multiplier numeric NOT NULL CHECK(contract_multiplier > 0), point_value numeric CHECK(point_value IS NULL OR point_value > 0),
  pnl_formula_id text NOT NULL, pnl_formula_version text NOT NULL,
  mark_side text NOT NULL CHECK(mark_side IN ('bid','ask','mid','profile_defined')),
  initial_margin_method text CHECK(initial_margin_method IN ('not_applicable','percent','tiered','fixed_amount')),
  maintenance_margin_method text CHECK(maintenance_margin_method IN ('not_applicable','percent','tiered','fixed_amount')),
  funding_method text CHECK(funding_method IN ('not_applicable','fixed_rate','benchmark_spread','schedule')),
  funding_cutoff_local time, funding_timezone text, rollover_calendar_ref text,
  closeout_method text, negative_balance_terms text, source_ref text, evidence_ref text,
  terms_hash bytea NOT NULL, valid_from timestamptz NOT NULL, valid_until timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,contract_profile_id,id), UNIQUE(owner_id,contract_profile_id,revision_no), UNIQUE(owner_id,id,model_type), UNIQUE(owner_id,id,target_notional_currency),
  FOREIGN KEY(owner_id,contract_profile_id) REFERENCES contract_profile(owner_id,id),
  CHECK(base_currency <> quote_currency), CHECK(valid_until IS NULL OR valid_until > valid_from),
  CHECK((model_type = 'deliverable_spot_funded'
      AND initial_margin_method IS NOT DISTINCT FROM 'not_applicable'
      AND maintenance_margin_method IS NOT DISTINCT FROM 'not_applicable'
      AND funding_method IS NOT DISTINCT FROM 'not_applicable')
     OR (model_type IN ('rolling_spot_margin','fx_cfd')
      AND collateral_currency IS NOT NULL AND initial_margin_method IS NOT NULL
      AND maintenance_margin_method IS NOT NULL AND funding_method IS NOT NULL
      AND initial_margin_method <> 'not_applicable' AND maintenance_margin_method <> 'not_applicable'
      AND funding_method <> 'not_applicable'))
);
CREATE TABLE contract_margin_tier (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, contract_profile_revision_id uuid NOT NULL,
  tier_order integer NOT NULL CHECK(tier_order > 0), notional_upper_bound numeric,
  notional_currency char(3) NOT NULL, initial_margin_rate numeric CHECK(initial_margin_rate IS NULL OR initial_margin_rate >= 0),
  maintenance_margin_rate numeric CHECK(maintenance_margin_rate IS NULL OR maintenance_margin_rate >= 0),
  fixed_initial_margin numeric CHECK(fixed_initial_margin IS NULL OR fixed_initial_margin >= 0),
  fixed_maintenance_margin numeric CHECK(fixed_maintenance_margin IS NULL OR fixed_maintenance_margin >= 0),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,contract_profile_revision_id,id), UNIQUE(owner_id,contract_profile_revision_id,tier_order),
  FOREIGN KEY(owner_id,contract_profile_revision_id) REFERENCES contract_profile_revision(owner_id,id),
  CHECK(notional_upper_bound IS NULL OR notional_upper_bound > 0)
);
CREATE TABLE contract_funding_term (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, contract_profile_revision_id uuid NOT NULL,
  direction text NOT NULL CHECK(direction IN ('long','short','both')), effective_from timestamptz NOT NULL, effective_until timestamptz,
  rate numeric NOT NULL, rate_basis text NOT NULL CHECK(rate_basis IN ('annualized','daily','per_rollover','formula_ref')),
  day_count_basis text, rollover_day_multiplier numeric NOT NULL CHECK(rollover_day_multiplier > 0),
  charge_currency char(3) NOT NULL, calendar_ref text NOT NULL, cutoff_local time NOT NULL, timezone_iana text NOT NULL,
  source_ref text NOT NULL, formula_ref text, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,contract_profile_revision_id,id),
  FOREIGN KEY(owner_id,contract_profile_revision_id) REFERENCES contract_profile_revision(owner_id,id),
  CHECK(effective_until IS NULL OR effective_until > effective_from),
  CHECK(rate_basis <> 'formula_ref' OR formula_ref IS NOT NULL)
);
CREATE TABLE strategy_cost_profile (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  name text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
);
CREATE TABLE strategy_cost_profile_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, cost_profile_id uuid NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), provenance_state text NOT NULL CHECK(provenance_state IN ('user_declared_unverified','reviewed')),
  source_ref text, content_hash bytea NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,cost_profile_id,id), UNIQUE(owner_id,cost_profile_id,revision_no),
  FOREIGN KEY(owner_id,cost_profile_id) REFERENCES strategy_cost_profile(owner_id,id)
);
CREATE TABLE strategy_cost_component (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, cost_profile_revision_id uuid NOT NULL,
  component_order integer NOT NULL CHECK(component_order > 0), cost_kind text NOT NULL CHECK(cost_kind IN ('commission','spread','slippage','conversion')),
  calculation_method text NOT NULL, rate_or_amount numeric NOT NULL CHECK(rate_or_amount >= 0), currency char(3), basis text NOT NULL,
  source_ref text, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,cost_profile_revision_id,component_order),
  FOREIGN KEY(owner_id,cost_profile_revision_id) REFERENCES strategy_cost_profile_revision(owner_id,id)
);
CREATE TABLE evaluation_run (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  kind text NOT NULL CHECK(kind IN ('backtest','forwardtest')), mode smallint NOT NULL CHECK(mode BETWEEN 1 AND 3),
  status text NOT NULL CHECK(status IN ('queued','running','cancel_requested','cancelled','completed','partial','failed','insufficient_data')),
  initial_capital numeric NOT NULL CHECK(initial_capital > 0), base_currency char(3) NOT NULL,
  requested_start timestamptz NOT NULL, requested_end timestamptz NOT NULL,
  configuration_version text NOT NULL,
  manifest jsonb NOT NULL, manifest_hash bytea NOT NULL, parent_run_id uuid,
  engine_version text NOT NULL, requested_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
  UNIQUE(owner_id,id), FOREIGN KEY(owner_id,parent_run_id) REFERENCES evaluation_run(owner_id,id),
  CHECK(requested_end > requested_start)
);
CREATE INDEX evaluation_strategy_created_idx ON evaluation_run(owner_id,requested_at DESC,id DESC);
CREATE TABLE evaluation_window (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, evaluation_run_id uuid NOT NULL,
  window_key text NOT NULL, split_kind text NOT NULL CHECK(split_kind IN ('backtest','forward','holdout')),
  starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
  state text NOT NULL CHECK(state IN ('planned','running','completed','partial','insufficient_data','failed','cancelled')),
  exposure_committed_at timestamptz, parent_window_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,evaluation_run_id,id), UNIQUE(owner_id,evaluation_run_id,id,window_key),
  UNIQUE(owner_id,evaluation_run_id,window_key),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id,parent_window_id) REFERENCES evaluation_window(owner_id,evaluation_run_id,id),
  CHECK(ends_at > starts_at)
);
CREATE INDEX evaluation_window_range_idx ON evaluation_window(owner_id,evaluation_run_id,starts_at,ends_at);
CREATE TABLE run_binding (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, evaluation_run_id uuid NOT NULL,
  instrument_id uuid NOT NULL, strategy_version_id uuid NOT NULL, model_type text NOT NULL CHECK(model_type IN ('deliverable_spot_funded','rolling_spot_margin','fx_cfd')),
  contract_profile_revision_id uuid NOT NULL, cost_profile_revision_id uuid NOT NULL,
  contract_profile_hash bytea NOT NULL, cost_profile_hash bytea NOT NULL,
  resolved_params jsonb NOT NULL CHECK(jsonb_typeof(resolved_params) = 'object'),
  budget numeric CHECK(budget IS NULL OR budget > 0), allocation_fraction numeric CHECK(allocation_fraction IS NULL OR allocation_fraction BETWEEN 0 AND 1),
  target_notional_currency char(3) NOT NULL, binding_order integer NOT NULL CHECK(binding_order >= 0),
  UNIQUE(owner_id,id), UNIQUE(owner_id,evaluation_run_id,id),
  UNIQUE(owner_id,evaluation_run_id,id,instrument_id), UNIQUE(owner_id,id,instrument_id),
  UNIQUE(owner_id,id,contract_profile_revision_id), UNIQUE(owner_id,evaluation_run_id,instrument_id),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,instrument_id) REFERENCES instrument(owner_id,id),
  FOREIGN KEY(owner_id,strategy_version_id) REFERENCES strategy_version(owner_id,id),
  FOREIGN KEY(owner_id,contract_profile_revision_id,model_type) REFERENCES contract_profile_revision(owner_id,id,model_type),
  FOREIGN KEY(owner_id,contract_profile_revision_id,target_notional_currency) REFERENCES contract_profile_revision(owner_id,id,target_notional_currency),
  FOREIGN KEY(owner_id,cost_profile_revision_id) REFERENCES strategy_cost_profile_revision(owner_id,id)
);
CREATE TABLE run_dataset_binding (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, run_binding_id uuid NOT NULL,
  dataset_revision_id uuid NOT NULL, instrument_id uuid NOT NULL, entitlement_revision_id uuid NOT NULL,
  UNIQUE(owner_id,id), UNIQUE(owner_id,id,entitlement_revision_id), UNIQUE(owner_id,run_binding_id),
  FOREIGN KEY(owner_id,run_binding_id) REFERENCES run_binding(owner_id,id),
  FOREIGN KEY(owner_id,run_binding_id,instrument_id) REFERENCES run_binding(owner_id,id,instrument_id),
  FOREIGN KEY(owner_id,dataset_revision_id,instrument_id,entitlement_revision_id) REFERENCES dataset_revision(owner_id,id,instrument_id,entitlement_revision_id),
  FOREIGN KEY(owner_id,entitlement_revision_id) REFERENCES entitlement_revision(owner_id,id)
);
CREATE TABLE run_dataset_scope_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, run_dataset_binding_id uuid NOT NULL,
  entitlement_revision_id uuid NOT NULL, entitlement_scope_id uuid NOT NULL,
  operation text NOT NULL CHECK(operation IN ('compute','backtest','private_chart','export')),
  decision text NOT NULL CHECK(decision IN ('allow','conditional')),
  conditions_satisfied boolean NOT NULL, checked_at timestamptz NOT NULL, scope_hash bytea NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,run_dataset_binding_id,operation),
  FOREIGN KEY(owner_id,run_dataset_binding_id,entitlement_revision_id) REFERENCES run_dataset_binding(owner_id,id,entitlement_revision_id),
  FOREIGN KEY(owner_id,entitlement_revision_id,entitlement_scope_id,operation)
    REFERENCES entitlement_scope(owner_id,entitlement_revision_id,id,operation),
  CHECK(conditions_satisfied)
);
CREATE TABLE evaluation_fill (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, evaluation_run_id uuid NOT NULL,
  run_binding_id uuid NOT NULL, side text NOT NULL CHECK(side IN ('buy','sell')),
  quantity numeric NOT NULL CHECK(quantity > 0), price numeric NOT NULL CHECK(price > 0), currency char(3) NOT NULL,
  fee numeric NOT NULL DEFAULT 0 CHECK(fee >= 0), occurred_at timestamptz NOT NULL,
  requested_target numeric, allocated_target numeric, filled_target numeric, residual_target numeric,
  target_currency char(3), raw_quantity numeric, rounding_rule text, fx_rate_observation_id uuid,
  fx_rate_base_currency char(3), fx_rate_quote_currency char(3),
  fill_reason text, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,evaluation_run_id,run_binding_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id,run_binding_id) REFERENCES run_binding(owner_id,evaluation_run_id,id),
  FOREIGN KEY(owner_id,fx_rate_observation_id,fx_rate_base_currency,fx_rate_quote_currency)
    REFERENCES fx_rate_observation(owner_id,id,base_currency,quote_currency),
  CHECK((fx_rate_observation_id IS NULL) = (fx_rate_base_currency IS NULL)),
  CHECK((fx_rate_observation_id IS NULL) = (fx_rate_quote_currency IS NULL)),
  CHECK(raw_quantity IS NULL OR raw_quantity > 0),
  CHECK((requested_target IS NULL) = (target_currency IS NULL))
);
CREATE TABLE evaluation_ledger_entry (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, evaluation_run_id uuid NOT NULL,
  run_binding_id uuid NOT NULL, entry_type text NOT NULL CHECK(entry_type IN ('cash_leg','commission','spread','slippage','conversion','funding','realized_pnl','variation_settlement','collateral_reserved','collateral_released','margin_adjustment')),
  occurred_at timestamptz NOT NULL,
  amount numeric NOT NULL, currency char(3) NOT NULL, source_fill_id uuid,
  contract_profile_revision_id uuid NOT NULL,
  source_fx_rate_id uuid, source_fx_base_currency char(3), source_fx_quote_currency char(3),
  funding_term_id uuid, margin_tier_id uuid,
  conversion_from_currency char(3), conversion_to_currency char(3),
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id,run_binding_id) REFERENCES run_binding(owner_id,evaluation_run_id,id),
  FOREIGN KEY(owner_id,run_binding_id,contract_profile_revision_id)
    REFERENCES run_binding(owner_id,id,contract_profile_revision_id),
  FOREIGN KEY(owner_id,evaluation_run_id,run_binding_id,source_fill_id)
    REFERENCES evaluation_fill(owner_id,evaluation_run_id,run_binding_id,id),
  FOREIGN KEY(owner_id,source_fx_rate_id,source_fx_base_currency,source_fx_quote_currency)
    REFERENCES fx_rate_observation(owner_id,id,base_currency,quote_currency),
  FOREIGN KEY(owner_id,contract_profile_revision_id,funding_term_id)
    REFERENCES contract_funding_term(owner_id,contract_profile_revision_id,id),
  FOREIGN KEY(owner_id,contract_profile_revision_id,margin_tier_id)
    REFERENCES contract_margin_tier(owner_id,contract_profile_revision_id,id),
  CHECK((source_fx_rate_id IS NULL) = (source_fx_base_currency IS NULL)),
  CHECK((source_fx_rate_id IS NULL) = (source_fx_quote_currency IS NULL)),
  CHECK(entry_type <> 'conversion' OR (source_fx_rate_id IS NOT NULL AND conversion_from_currency = source_fx_base_currency AND conversion_to_currency = source_fx_quote_currency AND currency = conversion_to_currency)),
  CHECK(entry_type <> 'funding' OR funding_term_id IS NOT NULL)
);
CREATE TABLE kpi_result (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, evaluation_run_id uuid NOT NULL,
  scope_kind text NOT NULL CHECK(scope_kind IN ('run','window','binding','binding_window')),
  evaluation_window_id uuid, run_binding_id uuid,
  metric_key text NOT NULL, metric_state text NOT NULL CHECK(metric_state IN ('valid','partial','unavailable','not_applicable','unbounded')),
  value numeric, unit text NOT NULL, currency char(3), as_of timestamptz NOT NULL, sample_count integer NOT NULL CHECK(sample_count >= 0),
  formula_version text NOT NULL, limitations jsonb NOT NULL DEFAULT '[]'::jsonb,
  source_refs jsonb NOT NULL DEFAULT '[]'::jsonb, numerator numeric, denominator numeric, reason_code text,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE NULLS NOT DISTINCT(owner_id,evaluation_run_id,evaluation_window_id,run_binding_id,metric_key),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id,evaluation_window_id) REFERENCES evaluation_window(owner_id,evaluation_run_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id,run_binding_id) REFERENCES run_binding(owner_id,evaluation_run_id,id),
  CHECK((scope_kind='run' AND evaluation_window_id IS NULL AND run_binding_id IS NULL)
     OR (scope_kind='window' AND evaluation_window_id IS NOT NULL AND run_binding_id IS NULL)
     OR (scope_kind='binding' AND evaluation_window_id IS NULL AND run_binding_id IS NOT NULL)
     OR (scope_kind='binding_window' AND evaluation_window_id IS NOT NULL AND run_binding_id IS NOT NULL)),
  CHECK(jsonb_typeof(limitations)='array' AND jsonb_typeof(source_refs)='array'),
  CHECK((metric_state='valid' AND value IS NOT NULL AND reason_code IS NULL)
     OR (metric_state='partial' AND reason_code IS NOT NULL)
     OR (metric_state IN ('unavailable','not_applicable') AND value IS NULL AND reason_code IS NOT NULL)
     OR (metric_state='unbounded' AND value IS NULL AND numerator IS NOT NULL AND numerator > 0 AND denominator IS NOT NULL AND denominator = 0 AND reason_code IS NOT NULL))
);

CREATE TABLE evaluation_closeout_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, evaluation_run_id uuid NOT NULL,
  run_binding_id uuid NOT NULL, contract_profile_revision_id uuid NOT NULL,
  trigger_kind text NOT NULL CHECK(trigger_kind IN ('maintenance_margin_breach','negative_balance','scheduled_rollover','user_assumption')),
  reason_code text NOT NULL, triggered_at timestamptz NOT NULL,
  reference_mark numeric NOT NULL CHECK(reference_mark > 0), reference_currency char(3) NOT NULL,
  reference_mark_at timestamptz NOT NULL, mark_source_ref text NOT NULL,
  fx_rate_observation_id uuid, fx_rate_base_currency char(3), fx_rate_quote_currency char(3),
  outcome_state text NOT NULL CHECK(outcome_state IN ('closed','partial','not_filled','unavailable')),
  closeout_fill_id uuid, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id,run_binding_id) REFERENCES run_binding(owner_id,evaluation_run_id,id),
  FOREIGN KEY(owner_id,run_binding_id,contract_profile_revision_id) REFERENCES run_binding(owner_id,id,contract_profile_revision_id),
  FOREIGN KEY(owner_id,evaluation_run_id,run_binding_id,closeout_fill_id) REFERENCES evaluation_fill(owner_id,evaluation_run_id,run_binding_id,id),
  FOREIGN KEY(owner_id,fx_rate_observation_id,fx_rate_base_currency,fx_rate_quote_currency) REFERENCES fx_rate_observation(owner_id,id,base_currency,quote_currency),
  CHECK((fx_rate_observation_id IS NULL) = (fx_rate_base_currency IS NULL)),
  CHECK((fx_rate_observation_id IS NULL) = (fx_rate_quote_currency IS NULL)),
  CHECK((outcome_state IN ('closed','partial')) = (closeout_fill_id IS NOT NULL))
);
CREATE TABLE window_exposure_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, evaluation_run_id uuid NOT NULL,
  evaluation_window_id uuid NOT NULL, window_key text NOT NULL,
  channel text NOT NULL CHECK(channel IN ('ui','api','export','report','notification')), artifact_ref uuid,
  exposed_metrics text[] NOT NULL CHECK(cardinality(exposed_metrics) > 0),
  idempotency_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,id,channel),
  UNIQUE(owner_id,id,evaluation_run_id,evaluation_window_id,window_key,channel,exposed_metrics),
  UNIQUE(owner_id,evaluation_run_id,window_key,channel,idempotency_id),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id,evaluation_window_id,window_key) REFERENCES evaluation_window(owner_id,evaluation_run_id,id,window_key),
  FOREIGN KEY(owner_id,idempotency_id) REFERENCES idempotency_record(owner_id,id),
  CHECK(channel <> 'report' OR artifact_ref IS NULL)
);

CREATE TABLE risk_policy (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, account_id uuid NOT NULL,
  current_revision bigint NOT NULL DEFAULT 1 CHECK(current_revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,id,account_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id)
);
CREATE TABLE risk_policy_revision (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, risk_policy_id uuid NOT NULL,
  revision_no bigint NOT NULL CHECK(revision_no > 0), window_timezone text NOT NULL,
  active boolean NOT NULL, rules jsonb NOT NULL CHECK(jsonb_typeof(rules) = 'array' AND jsonb_array_length(rules) > 0),
  notifications_opt_in boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,risk_policy_id,revision_no), UNIQUE(owner_id,risk_policy_id,id),
  FOREIGN KEY(owner_id,risk_policy_id) REFERENCES risk_policy(owner_id,id)
);
-- Creation and revision append update the current pointer in a single transaction.
ALTER TABLE risk_policy ADD CONSTRAINT risk_policy_current_revision_fk
  FOREIGN KEY(owner_id,id,current_revision) REFERENCES risk_policy_revision(owner_id,risk_policy_id,revision_no)
  DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE risk_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, risk_policy_id uuid NOT NULL,
  policy_revision_id uuid NOT NULL, account_id uuid NOT NULL, portfolio_snapshot_id uuid NOT NULL,
  as_of timestamptz NOT NULL, snapshot_hash bytea NOT NULL,
  quality_state text NOT NULL CHECK(quality_state IN ('valid','partial','stale','unavailable')),
  formula_version text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,id,risk_policy_id,policy_revision_id), UNIQUE(owner_id,id,account_id,portfolio_snapshot_id),
  FOREIGN KEY(owner_id,risk_policy_id,policy_revision_id) REFERENCES risk_policy_revision(owner_id,risk_policy_id,id),
  FOREIGN KEY(owner_id,risk_policy_id,account_id) REFERENCES risk_policy(owner_id,id,account_id),
  FOREIGN KEY(owner_id,account_id) REFERENCES account(owner_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,account_id) REFERENCES portfolio_snapshot(owner_id,id,account_id)
);
CREATE TABLE risk_snapshot_input (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, risk_snapshot_id uuid NOT NULL,
  account_id uuid NOT NULL, portfolio_snapshot_id uuid NOT NULL,
  input_kind text NOT NULL CHECK(input_kind IN ('position_mark','cash_balance','fill','cash_movement','fee_attribution')),
  portfolio_position_snapshot_id uuid, portfolio_cash_snapshot_id uuid, fill_id uuid, cash_movement_id uuid,
  fee_attribution_id uuid, amount numeric NOT NULL, currency char(3) NOT NULL,
  economic_at timestamptz NOT NULL, observed_at timestamptz NOT NULL, source_fx_rate_id uuid,
  freshness_state text NOT NULL CHECK(freshness_state IN ('fresh','stale','unknown','not_applicable')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,risk_snapshot_id,account_id,portfolio_snapshot_id) REFERENCES risk_snapshot(owner_id,id,account_id,portfolio_snapshot_id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,portfolio_position_snapshot_id) REFERENCES portfolio_position_snapshot(owner_id,portfolio_snapshot_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id,portfolio_cash_snapshot_id) REFERENCES portfolio_cash_snapshot(owner_id,portfolio_snapshot_id,id),
  FOREIGN KEY(owner_id,account_id,fill_id) REFERENCES fill(owner_id,account_id,id),
  FOREIGN KEY(owner_id,account_id,cash_movement_id) REFERENCES cash_movement(owner_id,account_id,id),
  FOREIGN KEY(owner_id,account_id,fee_attribution_id) REFERENCES fee_attribution_event(owner_id,account_id,id),
  FOREIGN KEY(owner_id,source_fx_rate_id) REFERENCES fx_rate_observation(owner_id,id),
  CHECK(num_nonnulls(portfolio_position_snapshot_id,portfolio_cash_snapshot_id,fill_id,cash_movement_id,fee_attribution_id) = 1),
  CHECK((input_kind='position_mark') = (portfolio_position_snapshot_id IS NOT NULL)),
  CHECK((input_kind='cash_balance') = (portfolio_cash_snapshot_id IS NOT NULL)),
  CHECK((input_kind='fill') = (fill_id IS NOT NULL)),
  CHECK((input_kind='cash_movement') = (cash_movement_id IS NOT NULL)),
  CHECK((input_kind='fee_attribution') = (fee_attribution_id IS NOT NULL))
);
CREATE TABLE risk_evaluation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, risk_policy_id uuid NOT NULL,
  policy_revision_id uuid NOT NULL, risk_snapshot_id uuid NOT NULL, input_snapshot jsonb NOT NULL,
  evaluation_state text NOT NULL CHECK(evaluation_state IN ('complete','partial','not_calculable')),
  evaluated_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,risk_policy_id) REFERENCES risk_policy(owner_id,id),
  FOREIGN KEY(owner_id,risk_policy_id,policy_revision_id)
    REFERENCES risk_policy_revision(owner_id,risk_policy_id,id),
  FOREIGN KEY(owner_id,risk_snapshot_id,risk_policy_id,policy_revision_id)
    REFERENCES risk_snapshot(owner_id,id,risk_policy_id,policy_revision_id)
);
CREATE TABLE risk_alert (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, risk_evaluation_id uuid NOT NULL,
  rule_key text NOT NULL, crossing_sequence integer NOT NULL, state text NOT NULL CHECK(state IN ('breach','recovered','quality_suspended')),
  occurred_at timestamptz NOT NULL, delivered_at timestamptz, dedupe_key bytea NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,dedupe_key),
  FOREIGN KEY(owner_id,risk_evaluation_id) REFERENCES risk_evaluation(owner_id,id)
);
CREATE TABLE notification (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  category text NOT NULL CHECK(category IN ('risk','system','report','journal_reminder')),
  source_ref text, safe_summary text NOT NULL, state text NOT NULL CHECK(state IN ('unread','read','archived')),
  read_at timestamptz, revision bigint NOT NULL DEFAULT 1 CHECK(revision > 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
);

CREATE TABLE report_run (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  report_kind text NOT NULL CHECK(report_kind IN ('period_review','strategy_evaluation','import_reconciliation','data_quality')),
  evaluation_run_id uuid,
  scope_ref text NOT NULL, scope_snapshot jsonb NOT NULL, scope_hash bytea NOT NULL,
  state text NOT NULL CHECK(state IN ('requested','queued','generating','ready','partial','failed','expired')),
  template_version text NOT NULL, payload jsonb, idempotency_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz, expires_at timestamptz,
  UNIQUE(owner_id,id), UNIQUE(owner_id,idempotency_id), UNIQUE(owner_id,id,evaluation_run_id),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,idempotency_id) REFERENCES idempotency_record(owner_id,id),
  CHECK((report_kind='strategy_evaluation') = (evaluation_run_id IS NOT NULL)),
  CHECK(octet_length(scope_hash)=32),
  CHECK(jsonb_typeof(scope_snapshot)='object' AND scope_snapshot ? 'selector' AND scope_snapshot ? 'as_of' AND scope_snapshot ? 'resolved_resources' AND jsonb_typeof(scope_snapshot->'resolved_resources')='array' AND scope_snapshot ? 'formula_versions'),
  CHECK(state NOT IN ('ready','partial') OR payload IS NOT NULL),
  CHECK(payload IS NULL OR jsonb_typeof(payload)='object')
);
-- Typed lineage from a report to the exact exposure events committed before any
-- forward KPI enters a report payload. The channel FK prevents relabeling UI/API
-- exposure as a report disclosure.
CREATE TABLE report_exposure_link (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL,
  report_run_id uuid NOT NULL, evaluation_run_id uuid NOT NULL, evaluation_window_id uuid NOT NULL,
  window_key text NOT NULL, metric_keys text[] NOT NULL CHECK(cardinality(metric_keys) > 0),
  window_exposure_event_id uuid NOT NULL,
  channel text NOT NULL DEFAULT 'report' CHECK(channel='report'),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,report_run_id,window_exposure_event_id),
  FOREIGN KEY(owner_id,report_run_id,evaluation_run_id) REFERENCES report_run(owner_id,id,evaluation_run_id),
  FOREIGN KEY(owner_id,window_exposure_event_id,evaluation_run_id,evaluation_window_id,window_key,channel,metric_keys)
    REFERENCES window_exposure_event(owner_id,id,evaluation_run_id,evaluation_window_id,window_key,channel,exposed_metrics)
);
CREATE TABLE export_job (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  scope_keys text[] NOT NULL CHECK(cardinality(scope_keys) > 0 AND scope_keys <@ ARRAY['accounts','fills','cash_movements','trades','journal','strategies','evaluations','geo_cases','report']::text[]),
  report_run_id uuid, state text NOT NULL CHECK(state IN ('queued','running','completed','failed','revoked','expired')),
  idempotency_id uuid NOT NULL, expires_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,idempotency_id) REFERENCES idempotency_record(owner_id,id),
  FOREIGN KEY(owner_id,report_run_id) REFERENCES report_run(owner_id,id),
  CHECK(('report'=ANY(scope_keys)) = (report_run_id IS NOT NULL)),
  CHECK(report_run_id IS NULL OR scope_keys=ARRAY['report']::text[])
);
CREATE TABLE export_artifact (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, export_job_id uuid NOT NULL,
  opaque_object_ref text NOT NULL, content_hash bytea NOT NULL, expires_at timestamptz NOT NULL,
  revoked_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,export_job_id) REFERENCES export_job(owner_id,id)
);
CREATE TABLE deletion_job (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  state text NOT NULL CHECK(state IN ('requested','revoke_pending','purging','retention_pending','completed','completed_with_retention_notice','failed')),
  requested_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz, failure_code text,
  resumed_at timestamptz, UNIQUE(owner_id,id)
);
CREATE TABLE deletion_status_capability (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, deletion_job_id uuid NOT NULL,
  token_hash bytea NOT NULL CHECK(octet_length(token_hash)=32), token_key_version smallint NOT NULL CHECK(token_key_version > 0), expires_at timestamptz NOT NULL,
  revoked_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(deletion_job_id), UNIQUE(token_hash),
  FOREIGN KEY(owner_id,deletion_job_id) REFERENCES deletion_job(owner_id,id)
);
CREATE TABLE deletion_tombstone (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, deletion_job_id uuid NOT NULL,
  object_kind text NOT NULL CHECK(object_kind IN ('owner_profile','account','trading_ledger','import_staging','market_dataset','market_bars','journal','workspace','watchlist','strategy','strategy_runs','risk','geo_case','notifications','reports','exports','external_object','audit_reference')),
  opaque_object_ref text NOT NULL, state text NOT NULL CHECK(state IN ('pending','purging','retention_held','completed','failed')),
  lineage_artifact_id uuid NOT NULL, retention_policy_revision_id uuid, failure_code text,
  next_retry_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,deletion_job_id,object_kind,opaque_object_ref),
  FOREIGN KEY(owner_id,deletion_job_id) REFERENCES deletion_job(owner_id,id)
);
CREATE TABLE audit_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid REFERENCES app_user(id),
  actor_ref text NOT NULL, action text NOT NULL, result text NOT NULL, request_id text,
  object_ref text, metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE outbox_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  event_type text NOT NULL DEFAULT 'job.dispatch_requested' CHECK(event_type='job.dispatch_requested'),
  job_dispatch_id uuid NOT NULL,
  event_schema_version integer NOT NULL CHECK(event_schema_version > 0),
  dedupe_key text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,dedupe_key)
);
-- No arbitrary event payload exists: the wake-up contains only this opaque event ID.
CREATE INDEX outbox_dispatch_event_idx ON outbox_event(owner_id,job_dispatch_id,created_at);
CREATE FUNCTION notify_outbox_event() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,trade_x AS $$
BEGIN
  PERFORM pg_notify('trade_x_outbox', NEW.id::text);
  RETURN NEW;
END $$;
CREATE TRIGGER outbox_event_notify_after_insert
AFTER INSERT ON outbox_event FOR EACH ROW EXECUTE FUNCTION notify_outbox_event();
-- Authoritative job queue in PostgreSQL; an outbox event is atomically created
-- as a durable wake-up/integration signal but never becomes a second job state.
-- Coordinator can claim only through narrow functions and queue metadata RLS.
CREATE TABLE job_dispatch (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES app_user(id),
  job_kind text NOT NULL CHECK(job_kind IN ('dataset_commit','trade_csv_import','evaluation','report','export','deletion')),
  dataset_revision_id uuid, import_job_id uuid, evaluation_run_id uuid,
  report_run_id uuid, export_job_id uuid, deletion_job_id uuid,
  state text NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','running','succeeded','failed','cancelled','dead_letter')),
  idempotency_id uuid NOT NULL, available_at timestamptz NOT NULL DEFAULT now(),
  attempts_started integer NOT NULL DEFAULT 0 CHECK(attempts_started >= 0),
  max_attempts integer NOT NULL CHECK(max_attempts > 0), lease_generation bigint NOT NULL DEFAULT 0 CHECK(lease_generation >= 0),
  cancel_requested_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id),
  UNIQUE(owner_id,idempotency_id),
  FOREIGN KEY(owner_id,idempotency_id) REFERENCES idempotency_record(owner_id,id),
  FOREIGN KEY(owner_id,dataset_revision_id) REFERENCES dataset_revision(owner_id,id),
  FOREIGN KEY(owner_id,import_job_id) REFERENCES import_job(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,report_run_id) REFERENCES report_run(owner_id,id),
  FOREIGN KEY(owner_id,export_job_id) REFERENCES export_job(owner_id,id),
  FOREIGN KEY(owner_id,deletion_job_id) REFERENCES deletion_job(owner_id,id),
  CHECK (
    (job_kind='dataset_commit' AND dataset_revision_id IS NOT NULL AND num_nonnulls(import_job_id,evaluation_run_id,report_run_id,export_job_id,deletion_job_id)=0)
    OR (job_kind='trade_csv_import' AND import_job_id IS NOT NULL AND num_nonnulls(dataset_revision_id,evaluation_run_id,report_run_id,export_job_id,deletion_job_id)=0)
    OR (job_kind='evaluation' AND evaluation_run_id IS NOT NULL AND num_nonnulls(dataset_revision_id,import_job_id,report_run_id,export_job_id,deletion_job_id)=0)
    OR (job_kind='report' AND report_run_id IS NOT NULL AND num_nonnulls(dataset_revision_id,import_job_id,evaluation_run_id,export_job_id,deletion_job_id)=0)
    OR (job_kind='export' AND export_job_id IS NOT NULL AND num_nonnulls(dataset_revision_id,import_job_id,evaluation_run_id,report_run_id,deletion_job_id)=0)
    OR (job_kind='deletion' AND deletion_job_id IS NOT NULL AND num_nonnulls(dataset_revision_id,import_job_id,evaluation_run_id,report_run_id,export_job_id)=0)
  )
);
ALTER TABLE outbox_event ADD CONSTRAINT outbox_event_dispatch_owner_fk
  FOREIGN KEY(owner_id,job_dispatch_id) REFERENCES job_dispatch(owner_id,id);
CREATE UNIQUE INDEX outbox_one_dispatch_requested_idx
  ON outbox_event(owner_id,job_dispatch_id)
  WHERE event_type='job.dispatch_requested';
CREATE INDEX job_dispatch_claim_idx ON job_dispatch(state,available_at,created_at,id) WHERE state='queued';
CREATE UNIQUE INDEX job_dispatch_one_active_dataset ON job_dispatch(owner_id,dataset_revision_id) WHERE dataset_revision_id IS NOT NULL AND state IN ('queued','running');
CREATE UNIQUE INDEX job_dispatch_one_active_import ON job_dispatch(owner_id,import_job_id) WHERE import_job_id IS NOT NULL AND state IN ('queued','running');
CREATE UNIQUE INDEX job_dispatch_one_active_evaluation ON job_dispatch(owner_id,evaluation_run_id) WHERE evaluation_run_id IS NOT NULL AND state IN ('queued','running');
CREATE UNIQUE INDEX job_dispatch_one_active_report ON job_dispatch(owner_id,report_run_id) WHERE report_run_id IS NOT NULL AND state IN ('queued','running');
CREATE UNIQUE INDEX job_dispatch_one_active_export ON job_dispatch(owner_id,export_job_id) WHERE export_job_id IS NOT NULL AND state IN ('queued','running');
CREATE UNIQUE INDEX job_dispatch_one_active_deletion ON job_dispatch(owner_id,deletion_job_id) WHERE deletion_job_id IS NOT NULL AND state IN ('queued','running');
CREATE TABLE job_attempt (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL,
  job_dispatch_id uuid NOT NULL, attempt_no integer NOT NULL CHECK(attempt_no > 0),
  state text NOT NULL CHECK(state IN ('running','succeeded','failed','cancelled','dead_letter')),
  started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
  error_code text, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  UNIQUE(owner_id,job_dispatch_id,attempt_no), UNIQUE(owner_id,job_dispatch_id,id),
  FOREIGN KEY(owner_id,job_dispatch_id) REFERENCES job_dispatch(owner_id,id)
);
CREATE TABLE job_lease (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, job_attempt_id uuid NOT NULL,
  job_dispatch_id uuid NOT NULL, lease_generation bigint NOT NULL CHECK(lease_generation > 0),
  lease_token_hash bytea NOT NULL, acquired_at timestamptz NOT NULL, lease_until timestamptz NOT NULL,
  released_at timestamptz, released_reason text, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,job_dispatch_id,job_attempt_id) REFERENCES job_attempt(owner_id,job_dispatch_id,id),
  UNIQUE(owner_id,job_dispatch_id,lease_generation), CHECK(lease_until > acquired_at)
);
CREATE UNIQUE INDEX job_lease_one_active_idx ON job_lease(owner_id,job_attempt_id) WHERE released_at IS NULL;
CREATE TABLE dead_letter_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, job_attempt_id uuid NOT NULL,
  failure_code text NOT NULL, payload_hash bytea NOT NULL, disposition text NOT NULL CHECK(disposition IN ('pending','retry_authorized','discarded','resolved')),
  created_at timestamptz NOT NULL DEFAULT now(), resolved_at timestamptz, UNIQUE(owner_id,id),
  UNIQUE(owner_id,job_attempt_id), FOREIGN KEY(owner_id,job_attempt_id) REFERENCES job_attempt(owner_id,id)
);

-- Typed lineage nodes link each stored/derived object to its actual owner row;
-- edges drive revocation, purge and tombstone replay without filename-based IDs.
CREATE TABLE lineage_artifact (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL,
  artifact_kind text NOT NULL CHECK(artifact_kind IN ('import_job','dataset_revision','market_bar','portfolio_snapshot','risk_snapshot','evaluation_run','evaluation_window','report_run','export_job','export_artifact','journal_revision','geo_source_revision','context_entry','fill','cash_movement','external_object')),
  import_job_id uuid, dataset_revision_id uuid, market_bar_id uuid, portfolio_snapshot_id uuid, risk_snapshot_id uuid,
  evaluation_run_id uuid, evaluation_window_id uuid, report_run_id uuid, export_job_id uuid, export_artifact_id uuid,
  journal_revision_id uuid, geo_source_revision_id uuid, context_entry_id uuid, fill_id uuid, cash_movement_id uuid,
  opaque_object_ref text, content_hash bytea, retention_policy_revision_id uuid,
  lifecycle_state text NOT NULL CHECK(lifecycle_state IN ('active','revoked','purge_pending','purged','retention_held')),
  created_at timestamptz NOT NULL DEFAULT now(), revoked_at timestamptz, purged_at timestamptz,
  UNIQUE(owner_id,id),
  FOREIGN KEY(owner_id,import_job_id) REFERENCES import_job(owner_id,id),
  FOREIGN KEY(owner_id,dataset_revision_id) REFERENCES dataset_revision(owner_id,id),
  FOREIGN KEY(owner_id,market_bar_id) REFERENCES market_bar(owner_id,id),
  FOREIGN KEY(owner_id,portfolio_snapshot_id) REFERENCES portfolio_snapshot(owner_id,id),
  FOREIGN KEY(owner_id,risk_snapshot_id) REFERENCES risk_snapshot(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_run_id) REFERENCES evaluation_run(owner_id,id),
  FOREIGN KEY(owner_id,evaluation_window_id) REFERENCES evaluation_window(owner_id,id),
  FOREIGN KEY(owner_id,report_run_id) REFERENCES report_run(owner_id,id),
  FOREIGN KEY(owner_id,export_job_id) REFERENCES export_job(owner_id,id),
  FOREIGN KEY(owner_id,export_artifact_id) REFERENCES export_artifact(owner_id,id),
  FOREIGN KEY(owner_id,journal_revision_id) REFERENCES journal_revision(owner_id,id),
  FOREIGN KEY(owner_id,geo_source_revision_id) REFERENCES geo_source_revision(owner_id,id),
  FOREIGN KEY(owner_id,context_entry_id) REFERENCES context_entry(owner_id,id),
  FOREIGN KEY(owner_id,fill_id) REFERENCES fill(owner_id,id),
  FOREIGN KEY(owner_id,cash_movement_id) REFERENCES cash_movement(owner_id,id),
  FOREIGN KEY(retention_policy_revision_id) REFERENCES retention_policy_revision(id),
  CHECK((artifact_kind='external_object') = (opaque_object_ref IS NOT NULL)),
  CHECK((artifact_kind='external_object' AND opaque_object_ref IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='import_job' AND import_job_id IS NOT NULL AND num_nonnulls(dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='dataset_revision' AND dataset_revision_id IS NOT NULL AND num_nonnulls(import_job_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='market_bar' AND market_bar_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='portfolio_snapshot' AND portfolio_snapshot_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='risk_snapshot' AND risk_snapshot_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='evaluation_run' AND evaluation_run_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='evaluation_window' AND evaluation_window_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='report_run' AND report_run_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='export_job' AND export_job_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='export_artifact' AND export_artifact_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='journal_revision' AND journal_revision_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,geo_source_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='geo_source_revision' AND geo_source_revision_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,context_entry_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='context_entry' AND context_entry_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,fill_id,cash_movement_id)=0)
     OR (artifact_kind='fill' AND fill_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,cash_movement_id)=0)
     OR (artifact_kind='cash_movement' AND cash_movement_id IS NOT NULL AND num_nonnulls(import_job_id,dataset_revision_id,market_bar_id,portfolio_snapshot_id,risk_snapshot_id,evaluation_run_id,evaluation_window_id,report_run_id,export_job_id,export_artifact_id,journal_revision_id,geo_source_revision_id,context_entry_id,fill_id)=0))
);
CREATE TABLE lineage_edge (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL,
  parent_artifact_id uuid NOT NULL, child_artifact_id uuid NOT NULL,
  derivation_kind text NOT NULL CHECK(derivation_kind IN ('uploaded_as','parsed_to','derived_from','calculated_from','reported_from','exported_from','copied_to')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id), UNIQUE(owner_id,parent_artifact_id,child_artifact_id,derivation_kind),
  FOREIGN KEY(owner_id,parent_artifact_id) REFERENCES lineage_artifact(owner_id,id),
  FOREIGN KEY(owner_id,child_artifact_id) REFERENCES lineage_artifact(owner_id,id),
  CHECK(parent_artifact_id <> child_artifact_id)
);
ALTER TABLE deletion_tombstone ADD CONSTRAINT deletion_tombstone_lineage_fk
  FOREIGN KEY(owner_id,lineage_artifact_id) REFERENCES lineage_artifact(owner_id,id);
ALTER TABLE deletion_tombstone ADD CONSTRAINT deletion_tombstone_retention_fk
  FOREIGN KEY(retention_policy_revision_id) REFERENCES retention_policy_revision(id);
CREATE TABLE schema_migration_history (
  version text PRIMARY KEY, checksum bytea NOT NULL, applied_at timestamptz NOT NULL DEFAULT now(),
  applied_by text NOT NULL, execution_state text NOT NULL CHECK(execution_state IN ('started','applied','failed','rolled_forward')),
  duration_ms bigint, failure_code text
);

CREATE FUNCTION trade_x.reject_append_only_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'append-only record cannot be changed: %.%', TG_TABLE_SCHEMA, TG_TABLE_NAME
    USING ERRCODE = '55000';
END;
$$;
CREATE FUNCTION trade_x.guard_evaluation_run_update() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE allowed boolean;
BEGIN
  IF (to_jsonb(NEW) - ARRAY['status','completed_at']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','completed_at']) THEN
    RAISE EXCEPTION 'evaluation run manifest and inputs are immutable' USING ERRCODE = '55000';
  END IF;
  allowed := NEW.status = OLD.status
    OR (OLD.status='queued' AND NEW.status IN ('running','cancelled','failed','insufficient_data'))
    OR (OLD.status='running' AND NEW.status IN ('cancel_requested','completed','partial','failed','insufficient_data'))
    OR (OLD.status='cancel_requested' AND NEW.status IN ('cancelled','completed','partial','failed'));
  IF NOT allowed THEN
    RAISE EXCEPTION 'invalid evaluation run state transition: % -> %', OLD.status, NEW.status USING ERRCODE = '55000';
  END IF;
  IF NEW.status IN ('completed','partial','cancelled','failed','insufficient_data') AND NEW.completed_at IS NULL THEN
    RAISE EXCEPTION 'terminal evaluation run requires completed_at' USING ERRCODE = '23514';
  END IF;
  IF OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
    RAISE EXCEPTION 'evaluation run completion time is immutable' USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;
CREATE FUNCTION trade_x.guard_dataset_revision_update() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE allowed boolean;
BEGIN
  IF (to_jsonb(NEW) - 'status') IS DISTINCT FROM (to_jsonb(OLD) - 'status') THEN
    RAISE EXCEPTION 'dataset revision content and rights lineage are immutable' USING ERRCODE = '55000';
  END IF;
  allowed := NEW.status = OLD.status
    OR (OLD.status='preview' AND NEW.status IN ('pending_rights','deleted'))
    OR (OLD.status='pending_rights' AND NEW.status IN ('cleared','revoked','deleted'))
    OR (OLD.status='cleared' AND NEW.status IN ('revoked','deleted'))
    OR (OLD.status='revoked' AND NEW.status='deleted');
  IF NOT allowed THEN
    RAISE EXCEPTION 'invalid dataset revision state transition: % -> %', OLD.status, NEW.status USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;
CREATE FUNCTION trade_x.guard_notification_update() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE allowed boolean;
BEGIN
  IF (to_jsonb(NEW) - ARRAY['state','read_at','revision','updated_at'])
       IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state','read_at','revision','updated_at']) THEN
    RAISE EXCEPTION 'notification source and content are immutable' USING ERRCODE = '55000';
  END IF;
  IF NEW.revision <> OLD.revision + 1 THEN
    RAISE EXCEPTION 'notification revision must increase by exactly one' USING ERRCODE = '40001';
  END IF;
  allowed := NEW.state = OLD.state
    OR (OLD.state='unread' AND NEW.state IN ('read','archived'))
    OR (OLD.state='read' AND NEW.state='archived');
  IF NOT allowed OR (NEW.state='unread' AND NEW.read_at IS NOT NULL)
     OR (NEW.state IN ('read','archived') AND NEW.read_at IS NULL) THEN
    RAISE EXCEPTION 'invalid notification state transition or read timestamp' USING ERRCODE = '23514';
  END IF;
  IF NEW.updated_at < OLD.updated_at THEN
    RAISE EXCEPTION 'notification updated_at cannot move backwards' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$$;
CREATE FUNCTION trade_x.guard_evaluation_window_update() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE allowed boolean;
BEGIN
  IF (to_jsonb(NEW) - ARRAY['state','exposure_committed_at']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state','exposure_committed_at']) THEN
    RAISE EXCEPTION 'evaluation window definition is immutable' USING ERRCODE = '55000';
  END IF;
  allowed := NEW.state = OLD.state
    OR (OLD.state='planned' AND NEW.state IN ('running','cancelled','failed','insufficient_data'))
    OR (OLD.state='running' AND NEW.state IN ('completed','partial','cancelled','failed','insufficient_data'));
  IF NOT allowed THEN
    RAISE EXCEPTION 'invalid evaluation window state transition: % -> %', OLD.state, NEW.state USING ERRCODE = '55000';
  END IF;
  IF OLD.exposure_committed_at IS NOT NULL AND NEW.exposure_committed_at IS DISTINCT FROM OLD.exposure_committed_at THEN
    RAISE EXCEPTION 'window exposure commitment is immutable' USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER evaluation_run_guard_update BEFORE UPDATE ON evaluation_run
  FOR EACH ROW EXECUTE FUNCTION trade_x.guard_evaluation_run_update();
CREATE TRIGGER evaluation_window_guard_update BEFORE UPDATE ON evaluation_window
  FOR EACH ROW EXECUTE FUNCTION trade_x.guard_evaluation_window_update();
CREATE TRIGGER dataset_revision_guard_update BEFORE UPDATE ON dataset_revision
  FOR EACH ROW EXECUTE FUNCTION trade_x.guard_dataset_revision_update();
CREATE TRIGGER notification_guard_update BEFORE UPDATE ON notification
  FOR EACH ROW EXECUTE FUNCTION trade_x.guard_notification_update();
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'fill','fill_correction','cash_movement','cash_movement_correction','fee_attribution_event',
    'fx_rate_observation','portfolio_snapshot','portfolio_position_snapshot','portfolio_cash_snapshot',
    'journal_revision','geo_case_revision','geo_case_revision_instrument','geo_source_revision','geo_claim_revision','geo_claim_source',
    'geo_classification','geo_hypothesis_revision','geo_hypothesis_instrument','expectation_snapshot','expectation_hypothesis','expectation_source',
    'what_if_run','what_if_shock','what_if_result_line','outcome_verification','outcome_observation',
    'outcome_evidence','geo_post_mortem','post_mortem_outcome','post_mortem_evidence','strategy_version',
    'contract_profile_revision','contract_margin_tier','contract_funding_term',
    'strategy_cost_profile_revision','strategy_cost_component','run_binding','run_dataset_binding',
    'run_dataset_scope_snapshot','evaluation_fill','evaluation_ledger_entry','kpi_result',
    'window_exposure_event','report_exposure_link','evaluation_closeout_event','session_rule_snapshot','risk_policy_revision','risk_snapshot','risk_snapshot_input','risk_evaluation','risk_alert',
    'entitlement_revision','entitlement_scope','retention_policy_revision','pilot_invitation_event',
    'import_mapping_revision','import_duplicate_decision','import_row_override_revision','import_commit_link','source_pnl_observation',
    'lineage_edge','audit_event'
  ] LOOP
    EXECUTE format('CREATE TRIGGER %I_append_only BEFORE UPDATE OR DELETE ON trade_x.%I FOR EACH ROW EXECUTE FUNCTION trade_x.reject_append_only_mutation()', t, t);
  END LOOP;
END $$;

-- Owner rows are defense-in-depth protected. API/worker roles must not own tables
-- or BYPASSRLS. The migration process creates these policies after role setup.
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT table_schema, table_name
           FROM information_schema.columns
           WHERE table_schema = 'trade_x' AND column_name = 'owner_id'
  LOOP
    EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY', t.table_schema, t.table_name);
    EXECUTE format('ALTER TABLE %I.%I FORCE ROW LEVEL SECURITY', t.table_schema, t.table_name);
    EXECUTE format('CREATE POLICY owner_isolation ON %I.%I USING (owner_id = nullif(current_setting(''app.owner_id'', true), '''')::uuid) WITH CHECK (owner_id = nullif(current_setting(''app.owner_id'', true), '''')::uuid)', t.table_schema, t.table_name);
  END LOOP;
END $$;

-- Session lookup starts from a cookie hash before an owner context exists.
-- Only SECURITY DEFINER functions owned by this exact NOLOGIN role may cross
-- owners on auth_session; no application login receives this capability.
CREATE POLICY auth_session_identity_function_scope ON auth_session
  USING (current_user = 'trade_x_identity_function_owner')
  WITH CHECK (current_user = 'trade_x_identity_function_owner');

-- Status polling has no live app owner context after account deletion. Only
-- the exact NOLOGIN deletion function owner may resolve a capability by token
-- hash, then it derives owner_id from the match before reading job/tombstones.
CREATE POLICY deletion_status_capability_function_scope ON deletion_status_capability
  FOR SELECT
  USING (current_user = 'trade_x_deletion_function_owner');

-- Idempotent status-cookie recovery is limited to this one operation. The
-- identity function verifies key hash + canonical request hash, derives the
-- stored owner, then reads only the linked deletion capability metadata.
CREATE POLICY deletion_status_replay_idempotency_scope ON idempotency_record
  FOR SELECT
  USING (current_user = 'trade_x_identity_function_owner'
         AND operation = 'POST:/api/v1/me/deletion-requests:v1');

-- The purge routine may enumerate only expired import-job metadata across
-- owners. It receives column-level SELECT only for this metadata; it then sets
-- the verified owner context before touching any staging child rows.
CREATE POLICY import_expired_staging_metadata_scope ON import_job
  FOR SELECT
  USING (
    current_user = 'trade_x_import_function_owner'
    AND state IN ('uploaded','parsing','review_ready','failed')
    AND source_cells_purged_at IS NULL
    AND staging_expires_at <= statement_timestamp()
  );

-- Coordinator cross-owner visibility exists only while a narrowly-owned
-- SECURITY DEFINER routine is active as this exact NOLOGIN role; app sessions
-- cannot SET ROLE to it. The role still has no BYPASSRLS or domain-table grants.
CREATE POLICY job_dispatch_coordinator_scope ON job_dispatch
  USING (current_user = 'trade_x_job_function_owner')
  WITH CHECK (current_user = 'trade_x_job_function_owner');
CREATE POLICY job_attempt_coordinator_scope ON job_attempt
  USING (current_user = 'trade_x_job_function_owner')
  WITH CHECK (current_user = 'trade_x_job_function_owner');
CREATE POLICY job_lease_coordinator_scope ON job_lease
  USING (current_user = 'trade_x_job_function_owner')
  WITH CHECK (current_user = 'trade_x_job_function_owner');
CREATE POLICY outbox_event_coordinator_scope ON outbox_event
  USING (current_user = 'trade_x_job_function_owner')
  WITH CHECK (current_user = 'trade_x_job_function_owner');
CREATE POLICY dead_letter_coordinator_scope ON dead_letter_event
  USING (current_user = 'trade_x_job_function_owner')
  WITH CHECK (current_user = 'trade_x_job_function_owner');

COMMIT;

-- REMAINING DESIGN / MIGRATION GATES (not claims that these entities are absent):
-- * Runtime roles and exact table/column grants plus executable identity/session/idempotency/job/import routines.
-- * State-transition guards for auth/session/job/outbox/export/deletion/lineage lifecycle and replay tests.
-- * Test append-only, evaluation run/window guards, RLS, owner isolation, cross-owner FK denial and missing context.
-- * Migration runner must consume schema_migration_history; define online-index strategy and N->N+1/rollback proofs.
-- * Validate DSL AST, KPI scope and exact FX currency-direction constraints with executable golden fixtures.
-- * Geo taxonomy governance and atomic API-to-relation cardinalities need explicit acceptance tests.
-- * Object storage, encryption/key rotation, artifact authorization, retention periods, legal hold and tombstone replay are deployment/legal gates.
-- * Email/news provider data, broker credentials, order/execution tables and AI/RAG/MCP are intentionally absent from V1.
