# Trade-X multi-market Strategy Lab — checkpoint tranche 1

**Data:** 2026-12-22  
**Esito:** PARTIAL — deterministic core validated; synthetic market registry and offline Alpaca-shaped parser added; no API, UI, DB persistence, or provider transport yet.  
**Branch:** codex/multimarket-strategy-lab-20261222, from baseline main commit 8f1309da87f9964f7c0c15b74a1f3916603d96db.  
**Head at checkpoint:** 924d7a2e0b493b5260856e7aab900b7204697587.  
**PR:** not opened; implementation and feature acceptance are incomplete.  
**Roles/model selection recorded:** coordinator GPT-6 (runtime does not expose a verifiable Luna Max variant); baseline/markets subagent GPT-6 Luna Max; upstream/evaluation subagent GPT-6 Luna High; one independent reviewer GPT-6.2 Sol High. Only the core has passed independent review so far.

## Work and evidence

### Deterministic core
Files: apps/api/app/strategy_lab/core.py and apps/api/tests/test_strategy_lab_core.py.

Core includes validated UTC OHLCV bars with availability cutoff; deterministic breakout, bull flag, MA20 reclaim, RSI bounce and ORB predicates; explicit costs with unknown inputs marked unmodeled; immutable in-memory strategy versions and promotion history. It has no provider, broker or order adapter.

The Sol reviewer reviewed exact commit 6a77fc3ea53c1903e8e4a51a484199a1d24235e4 and independently ran 21/21 core tests in memory. Previous findings were fixed: ORB continuity across intermediate bars; Wilder RSI history and reset at unrecognized gaps; Decimal contexts independent from caller traps; invalid parameter types; stale, wrong-duration and volume cases. The review did not cover later market files.

GitHub Actions run 51121500391 for the exact code HEAD 924d7a2e0b493b5260856e7aab900b7204697587 passed 3/3 workflow jobs: API tests (Python 3.12), Web typecheck/build (Node 24) and API contract gates/OpenAPI/schema on PostgreSQL 17. The API job reported 82 tests, OK. Earlier run 51120662463 failed only because one new test expected different wording; the assertion was corrected in the tested commit. This is CI evidence, not local execution.

### Market registry and read-only provider contract
Files: apps/api/app/strategy_lab/markets.py and apps/api/tests/test_strategy_lab_markets.py, commits 0b6be158440030ed52645c0934b291c317d6d124 and ef13bff8a68f993671eec1c2daf6eeb4a7a1b56e.

Registry fixtures cover XNAS, XMIL, XETR, XHKG, XSHG and XSHE. Session splits, IANA timezones, synthetic closure vectors, tick/lot and corporate-action metadata are explicitly unverified synthetic fixtures, not exchange facts. MarketBar extends the core Bar and carries interval/provenance/feed/adjustment metadata. Freshness uses explicit as-of and max-age inputs.

The Alpaca-shaped v2 parser accepts only an already supplied payload and requires explicit per-bar availability. It has no HTTP transport, pagination loop, credential lookup, network use or entitlement. The contract denies provider data by default for unknown provider status, rights, credentials, network, coverage and timestamp mapping. No Alpaca account or provider was contacted. Rights, history, quota, latency and non-US provider coverage are not established; no live global coverage is claimed.

The market tests are included in run 51121500391 and all 82 API tests passed. An independent Sol review of this market tranche is pending.

## Compatibility and unresolved scope

The files above are additive and isolated under app/strategy_lab; they do not alter RiskPolicy, StrategyRun, accounting, existing API routes, route allowlists, auth, schema or public preview. They cannot yet be used through a product API/UI.

The current mandated continuous forward evaluator diverges from docs/STRATEGY_EVALUATION.md and docs/MANDATO_SVILUPPO.md, which describe forward as manually advanced/on-request. The new user mandate explicitly asks continuous evaluation; this checkpoint records the divergence, but no worker/job or incompatible contract has been changed. A durable, concurrent, DB-backed forward service is still missing.

Other unmet requirements include a composable DSL/Strategy Builder UI, persistent version registry and transaction-level single-active constraint, complete backtest and Monte Carlo/walk-forward pipeline, market calendars/FX and provider inventory with confirmed terms/quotas/coverage, all-active continuous forward jobs, contextual evaluation with drift/uncertainty, news ingestion, end-to-end UI/accessibility tests, and an isolated local demo. Existing private routes remain closed without trusted authentication. No deploy, paid service, broker connection, credentials or real order was used.

ASSISTENTE_MASTER.md and MASEM evidence are documented in the tranche 0 checkpoint. OneDrive current bytes were not independently readable (403); the local file and Notion pointer match expected v1.4 size/hash. The upstream MIT source remains pinned at 3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd; no upstream code or license has been copied into this tranche.

## Next steps

1. Confirm CI for exact current code, fix any failures, then request the same independent Sol reviewer to inspect the full tranche.
2. Integrate and test the isolated evaluator/ledger candidate; record precisely what remains in-memory.
3. Add a synthetic-only product entry point only if it preserves existing trusted-session route boundaries, then run end-to-end tests through that entry point.
4. Update this checkpoint with commit, CI/review evidence and remaining gates. Main, merge, production and Railway deployment remain untouched.
