"""Motore what-if manuale GeoCase: calcolo puro, senza I/O.

Regole da docs/GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md:
- lo scenario rivaluta uno snapshot immutabile con shock esplicitati dall'utente;
- uno shock per posizione e uno per valuta; shock duplicati o conflittuali sono rifiutati;
- ogni riga è convertita una sola volta nella valuta di scenario;
- una riga senza mark o cambio fresco viene esclusa da entrambi i lati e lo stato diventa `partial`;
- delta percentuale solo se il valore iniziale è positivo;
- nessuna scrittura: la funzione non tocca database, ledger né stato globale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional


@dataclass(frozen=True)
class Position:
    position_id: str
    quantity: Decimal
    mark: Decimal
    currency: str
    multiplier: Decimal = Decimal(1)


@dataclass(frozen=True)
class Cash:
    cash_id: str
    amount: Decimal
    currency: str


@dataclass(frozen=True)
class Rate:
    """Cambio diretto base/quote: unità di quote per 1 base. `fresh` indica la freschezza."""

    base: str
    quote: str
    rate: Decimal
    fresh: bool = True


@dataclass(frozen=True)
class Snapshot:
    valuation_currency: str
    cash: tuple[Cash, ...]
    positions: tuple[Position, ...]
    rates: tuple[Rate, ...]


@dataclass(frozen=True)
class PriceShock:
    position_id: str
    mode: str  # "percent" | "absolute"
    value: Decimal


@dataclass(frozen=True)
class FxShock:
    currency: str  # valuta della riga rispetto alla valuta di scenario
    percent: Decimal


@dataclass(frozen=True)
class ScenarioResult:
    n_before: Decimal
    n_after: Decimal
    delta: Decimal
    delta_pct: Optional[Decimal]
    state: str
    excluded: tuple[str, ...] = field(default_factory=tuple)


class WhatIfError(ValueError):
    pass


def _rate_to(snapshot: Snapshot, currency: str) -> Optional[Decimal]:
    """Cambio per convertire 1 unità di `currency` in valuta di scenario, o None se non fresco/assente."""
    target = snapshot.valuation_currency
    if currency == target:
        return Decimal(1)
    for r in snapshot.rates:
        if r.base == currency and r.quote == target and r.fresh:
            return r.rate
        if r.base == target and r.quote == currency and r.fresh and r.rate != 0:
            return Decimal(1) / r.rate
    return None


def _validate(snapshot: Snapshot, price_shocks: tuple, fx_shocks: tuple) -> None:
    ids = [s.position_id for s in price_shocks]
    if len(ids) != len(set(ids)):
        raise WhatIfError("shock di prezzo duplicato per la stessa posizione")
    currencies = [s.currency for s in fx_shocks]
    if len(currencies) != len(set(currencies)):
        raise WhatIfError("shock FX duplicato per la stessa valuta")
    known = {p.position_id for p in snapshot.positions}
    for s in price_shocks:
        if s.position_id not in known:
            raise WhatIfError(f"shock su posizione non presente nello snapshot: {s.position_id}")


def run_scenario(snapshot: Snapshot, price_shocks: tuple = (), fx_shocks: tuple = ()) -> ScenarioResult:
    _validate(snapshot, price_shocks, fx_shocks)
    fx_by_currency = {s.currency: Decimal(1) + s.percent / 100 for s in fx_shocks}
    price_by_id = {s.position_id: s for s in price_shocks}

    n_before = Decimal(0)
    n_after = Decimal(0)
    excluded: list[str] = []

    def rows():
        for c in snapshot.cash:
            yield c.cash_id, c.currency, c.amount, c.amount
        for p in snapshot.positions:
            before_value = p.quantity * p.multiplier * p.mark
            shock = price_by_id.get(p.position_id)
            if shock is None:
                after_mark = p.mark
            elif shock.mode == "percent":
                after_mark = p.mark * (Decimal(1) + shock.value / 100)
            else:
                after_mark = shock.value
            yield p.position_id, p.currency, before_value, p.quantity * p.multiplier * after_mark

    for row_id, currency, v_before, v_after in rows():
        fx_before = _rate_to(snapshot, currency)
        if fx_before is None:
            excluded.append(row_id)
            continue
        # Lo shock FX si applica una sola volta alla conversione della valuta.
        fx_after = fx_before * fx_by_currency.get(currency, Decimal(1))
        n_before += v_before * fx_before
        n_after += v_after * fx_after

    state = "partial" if excluded else "complete"
    delta = n_after - n_before
    delta_pct = (delta / n_before * 100) if n_before > 0 else None
    return ScenarioResult(n_before, n_after, delta, delta_pct, state, tuple(excluded))
