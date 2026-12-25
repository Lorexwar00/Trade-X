# Quantitative Strategy Lab — research v1

Select `Quantitativa L1 + residuo` in Strategy Lab, save an immutable version, activate it, and select that version before running a scenario/import. The v1 research hypothesis combines best-bid/ask size imbalance and a benchmark-relative residual z-score. It is not a validated trading strategy, order engine, or guarantee of profitability. Lookback, timeframe and forecast horizon are separate. Higher confirmation uses complete session-aligned bars, not fabricated gaps. 20-second bars derive from trades, never from candle-imputed queue data.

## Available workflows

- **Server synthetic scenario:** deterministic local test data, never a market feed; stored separately with synthetic provenance. Computational pair budget limits warmup; insufficient evidence stays unavailable.
- **Owned historical JSON:** explicitly declared retrospective delay, source, calendar and permission to retain. The server generates decisions, hypothetical bid/ask outcomes, labels and prior-only calibration; clients cannot submit probabilities, labels or as-observed proof. Raw input snapshot and result are retained in the owner-scoped immutable backtest record within the storage cap.
- **Alpaca historical preview:** only pinned symbols; up to 24h / two 250-record pages per query, IEX stock 1-minute bars or US crypto BBO/trades. No claims of SIP/consolidated or worldwide coverage. Exact source ns retained as strings; partial pagination and absent records explicit. Preview not stored and never automatically converted to observed evidence.
- **Provider crypto research import:** 20s pinned crypto pairs only; a complete bounded historical trade/BBO bundle plus declared calendar/delay, server storage approval, then same retrospective simulator. No partial payload saved. Provider response is a normalized server bundle, not raw network bytes. Historical backtest is pinned to immutable version selected active at start; not atomic active-at-commit forward guarantee.

## JSON import shape

All price/size/volume numbers are ordinary decimal **strings**; missing volume/trade ID is explicit `null`. ISO timestamps require timezone; source events support 9 fractional digits. No extra fields. `bars` are only the selected base timeframe; for 20s provide trades for both asset and benchmark, leave bars empty. Missing BBO or trades may prevent a label or a signal; no missing data is filled from candles.

```json
{
  "source_description":"Owned historical export",
  "rights_to_store":true,
  "availability_delay_ms":0,
  "retrieved_at":"2026-06-01T22:00:00Z",
  "market":"XNAS",
  "timezone":"America/New_York",
  "calendar_source":"Declared source for session windows",
  "sessions":[{"open":"2026-06-01T13:30:00Z","close":"2026-06-01T20:00:00Z"}],
  "evaluation_start":"2026-06-01T15:00:00Z",
  "evaluation_end":"2026-06-01T15:05:00Z",
  "bars":[{"symbol":"AAA","start":"2026-06-01T13:30:00Z","end":"2026-06-01T13:31:00Z","open":"100","high":"101","low":"99","close":"100.2","volume":"100"}],
  "quotes":[{"symbol":"AAA","t":"2026-06-01T15:00:00.123456789Z","bid":"100.1","bid_size":"10","ask":"100.2","ask_size":"8"}],
  "trades":[{"symbol":"AAA","t":"2026-06-01T15:00:00.223456789Z","price":"100.2","size":"0.001","trade_id":"export-id-1"}]
}
```

This is a shape example, deliberately not a complete lookback/benchmark dataset. Match pinned symbol names and frame. Calendar windows are source-declared, not independently verified. Explicit retrospective delay is an assumption, not true event availability; zero delay is hypothetical, not observed proof. The importer bounds raw input to 1 MB, saved result+source to 1.5 MB, 500 bars per instrument, 5,000 quotes/trades each, 128 session windows and at most eight non-overlapping scored decisions; partition large windows. Pair/event-work budgets may reduce warmup. Context counts distinguish unfilled or unresolved simulations from closed results; ES97.5 requires enough completed prior outcomes, not a guarantee of safe risk.

## Server provider approval (defaults disabled)

Secrets are server variables, never chat/UI values: `TX_ALPACA_KEY_ID`, `TX_ALPACA_SECRET_KEY` (Paper/data credentials). Explicit verified flags are required: `TX_ALPACA_MARKET_DATA_ENABLED`, `TX_ALPACA_PROVIDER_APPROVED`, `TX_ALPACA_DATA_RIGHTS_VERIFIED`, `TX_ALPACA_TIMESTAMP_MAPPING_VERIFIED`, and endpoint-specific `TX_ALPACA_IEX_ENTITLEMENT_VERIFIED` or `TX_ALPACA_CRYPTO_US_ENTITLEMENT_VERIFIED`. Persisting provider imports additionally requires `TX_ALPACA_STORAGE_RIGHTS_VERIFIED`. Flags are exact `true`; missing/other values deny. Do not set until actual account entitlement, terms and retention rights are verified. No credentials or flags are sent to the browser. Provider GETs run in a bounded subprocess (18s hard deadline, one process, cooldown); only provider import proxy timeout may be 60s; other routes retain 30s. Idempotency and source hash protect stored research, and retries do not silently overwrite prior results.

## Forward status

Continuous real forward execution remains disabled. A fixture-only atomic checkpoint port exists, but real observed capture, licensed storage, approved calendar and secure owner-consented worker principal are separate prerequisites. Retrospective data may not be marked as observed or used to masquerade as live forward evidence. No automatic order placement, broker/trading endpoint, or additional paid service.
