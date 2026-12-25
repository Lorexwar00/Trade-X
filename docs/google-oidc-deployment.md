# Trade-X 7B: private Google login and controlled deployment

Trade-X accepts a single configured, Google-verified account. Server-side code validates the authorization response (state HMAC, PKCE S256, nonce, issuer, signature, audience, expiry, email_verified and exact configured email). First accepted Google subject is bound to the sole Google principal in PostgreSQL; subsequent differing subjects are denied, not rebound. `TX_GOOGLE_ALLOWED_SUB` optionally pins it beforehand. The browser receives a random opaque, 12-hour Secure/HttpOnly/SameSite=Lax host-only session cookie; PostgreSQL keeps its SHA-256 hash. Logout requires the verified session and exact-origin, session-bound CSRF; it revokes only the current session. No provider access/refresh tokens are persisted. API is private, not publicly reachable; web proxy has closed auth and strategy routes. No broker order execution, market-data entitlement or continuous scheduler is implemented here.

## Google Console (operator action)

Create/choose a Google Cloud project, configure OAuth consent for an external account if required, add the chosen account as the test user while app remains in testing, and create OAuth client type **Web application**. Set Authorized redirect URI to `https://trade-x-web-development.up.railway.app/api/auth/google/callback` (exact, no trailing slash). JavaScript origin is not needed for this server-side code flow; if required by the console use only `https://trade-x-web-development.up.railway.app`. Keep the Client ID and secret in authorized server-side Railway configuration, never in the browser or repository. Provider access must be verified; a callback test is not evidence that the owner's live account is configured until Google authenticates it.

## Runtime configuration

**Web only**, server-side environment (no `NEXT_PUBLIC_` prefix):
- `TX_STRATEGY_PUBLIC_ORIGIN=https://trade-x-web-development.up.railway.app`
- `TX_STRATEGY_API_ORIGIN=http://trade-x-api.railway.internal:<actual API listening port>` (Railway private DNS; set the actual effective port and verify from the service. No trailing slash; no public API domain.)

**API only**, secret variables except public origin, non-secret client ID and allowed email:
- `TX_PUBLIC_ORIGIN=https://trade-x-web-development.up.railway.app`
- `TX_GOOGLE_CLIENT_ID` / `TX_GOOGLE_CLIENT_SECRET` from authorized Google OAuth client
- `TX_GOOGLE_ALLOWED_EMAIL` exact selected email; no wildcards or comma-separated list
- `TX_GOOGLE_ALLOWED_SUB` optional stable Google subject pin
- `TX_OIDC_STATE_HMAC_KEY_HEX` and `TX_CSRF_HMAC_KEY_HEX`, independently random 32-byte secrets encoded as 64 hex characters
- `TX_CURSOR_HMAC_KEY` separate random 32-byte hex secret (existing pagination cursors)
- `TX_DATABASE_URL` runtime-only login DSN (never the PostgreSQL admin URL, migration credential, or raw owner).

Do not print secrets, session cookies, authorization response or provider tokens. Disable API access logging (`uvicorn ... --no-access-log`) to avoid callback query values in app logs. Readiness routes are not a login test; API `/health` is liveness; `/health/ready` checks migration sentinels and runtime privileges; web `/api/health` is web liveness.

## One-off empty database bootstrap: separate identities

This is an operator procedure, **not an API start or pre-deploy command**. Inspect schema and confirm the database is the authorized empty PostgreSQL instance; take/verify the expected backup and confirm PostgreSQL 18. Do not expose a TCP port publicly or pass a database admin credential through the web or API service. In an authorized private-network shell with the controlled DB admin credential and exact repository checkout:

1. Apply `apps/api/migrations/0000_bootstrap_roles.sql`, once only, for the empty database: `psql "$ADMIN_DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f apps/api/migrations/0000_bootstrap_roles.sql`. It creates schema and five non-login capability roles; no login credentials. Do not use CI `tests/fixtures/create_test_roles.sql` or trust authentication in this environment.
2. In admin SQL, create distinct, restricted logins: `CREATE ROLE trade_x_runtime_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;` and `CREATE ROLE trade_x_migrator_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;`. Grant only `GRANT trade_x_app_runtime TO trade_x_runtime_login WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;` and `GRANT trade_x_app_migrator TO trade_x_migrator_login WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;`. Set separate high-entropy passwords using `psql`'s interactive `\password <login>` or equivalent secret-handling mechanism; do not embed passwords in SQL files or history.
3. In a separate controlled one-off migration process that is not the eventual API process, use only the ephemeral migrator DSN as `TX_MIGRATOR_DATABASE_URL`. From `apps/api` with hash-locked dependencies, run `python -m app.migrate`. Runner uses transactional advisory lock, checksum history, and SET LOCAL ROLE schema owner. Verify every expected migration including 0009 applied; do not alter recorded migration files.
4. After confirmed success, revoke/drop the ephemeral login (or at minimum disable LOGIN promptly, then drop once no sessions remain). Verify runtime login has only runtime membership and no role-owner/migrator/BYPASSRLS/superuser privileges, no direct auth/user/strategy table grants, narrow function EXECUTE only. Keep the admin credential exclusively in controlled administrative environment. Configure API with runtime login DSN only, never `TX_MIGRATOR_DATABASE_URL`, `ADMIN_DATABASE_URL` or `${Postgres.DATABASE_URL}` if that is the admin login.

If no authorized private-network one-off SQL/migrator execution facility is available, bootstrap is a manual prerequisite; do not use the running API service to stage/admin credentials or open a public database endpoint to avoid it. `railway ssh`/CLI may be used only from the authorized service/project with appropriate operator access; no one-off migration has been performed by this development change.

## Build and verification

Use existing service roots `apps/api` and `apps/web` (not a monorepo install path guessing). API install `python -m pip install --require-hashes -r requirements.lock`, start `uvicorn app.main:app --host :: --port "$PORT" --no-access-log` (private networking IPv6; verify actual port); readiness `/health/ready`. Web `pnpm install --frozen-lockfile`, `pnpm run build`, `pnpm exec next start --hostname 0.0.0.0 --port "$PORT"`, liveness `/api/health`. Keep API private; check web's fixed private upstream. No public admin/DB access. No migrations in either runtime start command.

CI API integration uses PostgreSQL 18 and disposable test roles/fixtures only; contract candidate remains on PG17. Run `python -m unittest discover -s tests -v`, `node --test tests/strategy-proxy.test.mjs tests/auth-proxy.test.mjs`, then web typecheck/build. Live deployment gate: CI pass; Sol review; DB migration and runtime-role readiness; web liveness; anonymous Strategy Lab/unauthorized account fail; authorized account login; new owner profile; logout revocation; no real data, trade or financial claims. Any missing provider configuration fails closed. Production user must complete Google sign-in directly; test fixtures cannot establish live access.
