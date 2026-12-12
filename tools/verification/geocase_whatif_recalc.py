"""Ricalcolo indipendente delle fixture what-if GeoCase (docs/GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md, righe 76 e 80).

Solo aritmetica Decimal, senza leggere il codice dell'app. Esegue con:
    python tools/verification/geocase_whatif_recalc.py
"""

from __future__ import annotations

from decimal import Decimal as D, ROUND_HALF_EVEN

FAILURES: list[str] = []


def check(name: str, actual, expected) -> None:
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'} {name}: {actual} (atteso {expected})")
    if not ok:
        FAILURES.append(name)


def q(value: D, places: str) -> D:
    return value.quantize(D(places), rounding=ROUND_HALF_EVEN)


def fixture_a() -> None:
    """Valuta USD; cash USD 1000, cash EUR 100, 10 unità a 50 EUR, moltiplicatore 1, EUR/USD 1,10.
    Shock: prezzo +10%, EUR/USD +5%. Atteso: 1750,75 USD, delta +90,75, +5,46686747%."""
    rate_before = D("1.10")
    rate_after = rate_before * (1 + D("5") / 100)
    value_before = D("1000") + (D("100") + D("10") * D("50")) * rate_before
    price_after = D("50") * (1 + D("10") / 100)
    value_after = D("1000") + (D("100") + D("10") * price_after) * rate_after
    delta = value_after - value_before
    pct = q(delta / value_before * 100, "0.00000001")
    check("A valore iniziale (USD)", value_before, D("1660"))
    check("A valore successivo (USD)", q(value_after, "0.01"), D("1750.75"))
    check("A delta (USD)", q(delta, "0.01"), D("90.75"))
    check("A delta %", pct, D("5.46686747"))


def fixture_b() -> None:
    """Valuta USD; cash USD 1000, posizione EUR short -2 x 50, long 4 x 25, cambio USD/EUR 0,8 (EUR/USD 1,25).
    Shock: nuovo prezzo short 60 EUR, EUR +10% vs USD. Atteso: 1000 -> 972,50 USD, delta -27,50, -2,75%."""
    rate_before = D(1) / D("0.8")
    rate_after = rate_before * (1 + D("10") / 100)
    short_before = D("-2") * D("50") * rate_before
    short_after = D("-2") * D("60") * rate_after
    long_before = D("4") * D("25") * rate_before
    long_after = D("4") * D("25") * rate_after
    total_before = D("1000") + short_before + long_before
    total_after = D("1000") + short_after + long_after
    check("B riga short prima (USD)", short_before, D("-125"))
    check("B riga short dopo (USD)", q(short_after, "0.01"), D("-165"))
    check("B riga long prima (USD)", long_before, D("125"))
    check("B riga long dopo (USD)", q(long_after, "0.01"), D("137.50"))
    check("B totale prima (USD)", total_before, D("1000"))
    check("B totale dopo (USD)", q(total_after, "0.01"), D("972.50"))
    check("B delta (USD)", q(total_after - total_before, "0.01"), D("-27.50"))
    check("B delta %", q((total_after - total_before) / total_before * 100, "0.01"), D("-2.75"))


def main() -> int:
    fixture_a()
    fixture_b()
    if FAILURES:
        print(f"\n{len(FAILURES)} controlli falliti: {FAILURES}")
        return 1
    print("\nTutti i controlli what-if GeoCase superati.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
