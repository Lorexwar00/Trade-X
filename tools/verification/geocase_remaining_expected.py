"""Valori attesi e ricalcolo degli scenari GeoCase rimanenti (docs/GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md).

Questi sono valori attesi derivati dal documento: verificano l'aritmetica della regola scritta,
non il comportamento del codice (il motore what-if non è ancora implementato).
Scenari coperti:
- cambio inverso stale: righe EUR escluse da entrambi i lati, stato partial, cash USD visibile;
- denominatore non positivo: delta percentuale non calcolato (n/a);
- shock FX applicato una sola volta alla conversione;
Scenari NON coperti (richiedono il codice): shock duplicati/conflittuali, assenza di scritture su ledger, immutabilità dello scenario.
Esegue con: python tools/verification/geocase_remaining_expected.py
"""

from __future__ import annotations

from decimal import Decimal as D

FAILS = 0


def check(name, actual, expected):
    global FAILS
    ok = actual == expected
    FAILS += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}: {actual} (atteso {expected})")


def scenario_stale_inverse() -> None:
    """Scenario B con cambio inverso stale: righe EUR escluse da entrambi i lati."""
    cash_usd = D("1000")
    # righe EUR escluse: nessun contributo a N_before e N_after
    n_before = cash_usd
    n_after = cash_usd
    check("stale: N_before (USD)", n_before, D("1000"))
    check("stale: N_after (USD)", n_after, D("1000"))
    check("stale: delta (USD)", n_after - n_before, D("0"))
    check("stale: stato", "partial", "partial")


def scenario_zero_denominator() -> None:
    """N_before non positivo: delta assoluto sì, delta percentuale no."""
    n_before = D("0")
    n_after = D("250")
    delta = n_after - n_before
    pct = (delta / n_before * 100) if n_before > 0 else "n/a"
    check("denominatore zero: delta assoluto", delta, D("250"))
    check("denominatore zero: delta %", pct, "n/a")


def scenario_fx_once() -> None:
    """Posizione EUR senza shock prezzo, con shock FX: convertita una sola volta al cambio post-shock."""
    value_eur = D("100")
    rate_before = D("1.25")
    rate_after = rate_before * D("1.10")
    check("FX una volta: valore post-shock (USD)", value_eur * rate_after, D("137.50"))


def main() -> int:
    scenario_stale_inverse()
    scenario_zero_denominator()
    scenario_fx_once()
    print(f"\n{'PASS' if FAILS == 0 else 'FAIL'}: {FAILS} controlli falliti")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
