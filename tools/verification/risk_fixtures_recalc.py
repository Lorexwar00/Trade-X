"""Ricalcolo indipendente delle fixture Risk 16-21 (docs/RISK_PERFORMANCE.md).

Usa solo aritmetica Decimal; non legge il codice dell'app. Ogni asserzione
riporta il valore atteso scritto nel documento. Esegue con:
    python tools/verification/risk_fixtures_recalc.py
"""

from __future__ import annotations

from decimal import Decimal as D

FAILURES: list[str] = []


def check(name: str, actual, expected) -> None:
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'} {name}: {actual} (atteso {expected})")
    if not ok:
        FAILURES.append(name)


def main() -> int:
    # Fixture 16: soglia 100 USD; ciclo -85 (incl. fee attribuita -5) e fee account-level -20.
    perdita_account = D("-85") + D("-20")
    check("F16 perdita account-level (USD)", -perdita_account, D("105"))
    check("F16 breach con soglia 100", -perdita_account >= D("100"), True)

    # Fixture 17: ciclo EUR -90 e fee EUR -5, EUR/USD 1,10 ai timestamp economici.
    rate = D("1.10")
    perdita_usd = (D("-90") + D("-5")) * rate
    check("F17 perdita USD", -perdita_usd, D("104.50"))
    check("F17 breach con soglia 100", -perdita_usd >= D("100"), True)
    check("F17 breakdown EUR", D("-90") + D("-5"), D("-95"))

    # Fixture 18: soglia 100 USD, crossing su -100 (>=), non su -99.
    check("F18 -99 non breacha", D("-99") <= D("-100"), False)
    check("F18 -100 breacha", D("-100") <= D("-100"), True)

    # Fixture 19: gross senza netting, EUR/USD 1,10 al mark.
    gross = D("9000") + D("2000") + D("1000") * D("1.10")
    check("F19 gross USD", gross, D("12100"))
    check("F19 breach soglia 10000", gross >= D("10000"), True)

    # Fixture 20: stesse posizioni, rate t0 = 1,10 vs replay con 1,20.
    gross_t0 = D("9000") + D("2000") + D("1000") * D("1.10")
    gross_t1 = D("9000") + D("2000") + D("1000") * D("1.20")
    check("F20 gross a t0", gross_t0, D("12100"))
    check("F20 replay con 1,20 diverge (deve fallire)", gross_t1 != gross_t0, True)

    # Fixture 21: deliverable 100 EUR pagati 110 USD; EUR/USD 1,12 allo snapshot.
    usd_residui = D("1000") - D("110")
    check("F21 saldo USD", usd_residui, D("890"))
    check("F21 gross FX deliverable (USD)", D("100") * D("1.12"), D("112"))
    check("F21 caso azionario gross (USD)", (D("5") * D("20") + D("50")) * D("1.12"), D("168"))

    if FAILURES:
        print(f"\n{len(FAILURES)} controlli falliti: {FAILURES}")
        return 1
    print("\nTutti i controlli Risk 16-21 superati.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
