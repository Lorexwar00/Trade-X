"""Ricalcolo indipendente dei valori attesi DF-04 (contabilità) e DF-05 (Strategy Lab).

Ogni caso indica la fonte nel documento, l'input, il valore atteso scritto nel documento
e il valore ricalcolato qui con aritmetica Decimal o frazioni esatte. Non legge il codice dell'app.
Esegue con: python tools/verification/df04_df05_expected_values.py
"""

from __future__ import annotations

from decimal import Decimal as D
from fractions import Fraction as F

RESULTS: list[tuple[str, str, object, object]] = []


def case(case_id: str, source: str, expected, computed) -> None:
    RESULTS.append((case_id, source, expected, computed))


def df04() -> None:
    # A1 FIFO: 10@100, 10@110, vendi 15@120
    fifo = 10 * (120 - 100) + 5 * (120 - 110)
    case("DF04-A1-FIFO", "ACCOUNTING_DECISION_PACKET A1", 250, fifo)
    case("DF04-A1-FIFO-costo-residuo", "ACCOUNTING_DECISION_PACKET A1", 550, 5 * 110)  # residuo = lotto da 110
    # A1 costo medio: (10*100+10*110)/20 = 105; realizzato 15*(120-105)
    avg_cost = D(10 * 100 + 10 * 110) / D(20)
    case("DF04-A1-costo-medio", "ACCOUNTING_DECISION_PACKET A1", 105, avg_cost)
    case("DF04-A1-costo-medio-realizzato", "ACCOUNTING_DECISION_PACKET A1", 225, 15 * (D(120) - avg_cost))
    case("DF04-A1-costo-medio-residuo", "ACCOUNTING_DECISION_PACKET A1", 525, 5 * avg_cost)
    # A2/A3: capitale 1000, buy 1@100 fee 1, sell 1@120 fee 1
    cash_after_entry = D(1000) - 100 - 1
    case("DF04-A2-cash-dopo-ingresso", "ACCOUNTING_DECISION_PACKET A2/A3", 899, cash_after_entry)
    net_cycle = (D(120) - 100) - 1 - 1
    case("DF04-A3-net-ciclo", "ACCOUNTING_DECISION_PACKET A2/A3", 18, net_cycle)
    case("DF04-A3-cash-finale", "ACCOUNTING_DECISION_PACKET A2/A3", 1018, D(1000) - 100 - 1 + 120 - 1)
    case("DF04-A3-fee-totali", "ACCOUNTING_DECISION_PACKET A2/A3", 2, D(1) + D(1))
    # A5/A6: deposito 1000, P&L 100, deposito 900 -> cash 2000, P&L 100
    case("DF04-A5-cash-finale", "ACCOUNTING_DECISION_PACKET A5/A6", 2000, D(1000) + 100 + 900)
    case("DF04-A5-pnl", "ACCOUNTING_DECISION_PACKET A5/A6", 100, D(100))
    # Ciclo con FX (STRATEGY_EVALUATION baseline, esempio): EUR900 buy@1.10, sell@1.20; fee EUR2 entry@1.10, exit@1.20
    buy_usd = D(900) * D("1.10")
    sell_usd = D(900) * D("1.20")
    fee_entry = D(2) * D("1.10")
    fee_exit = D(2) * D("1.20")
    net_fx = (sell_usd - buy_usd) - fee_entry - fee_exit
    case("DF04-FX-ciclo-P&L-lordo", "STRATEGY_EVALUATION baseline (esempio cicli)", D("90"), sell_usd - buy_usd)
    case("DF04-FX-fee-entry", "STRATEGY_EVALUATION baseline (esempio cicli)", D("-2.20"), -fee_entry)
    case("DF04-FX-fee-exit", "STRATEGY_EVALUATION baseline (esempio cicli)", D("-2.40"), -fee_exit)
    case("DF04-FX-net-ciclo", "STRATEGY_EVALUATION baseline (esempio cicli)", D("85.40"), net_fx)


def df05() -> None:
    # Caso 7: C0=10000 USD, long 10@1.10, sell 15@1.12 -> chiude 10 (+0.20), apre short 5@1.12
    realized = 10 * (D("1.12") - D("1.10"))
    case("DF05-07-P&L-ciclo-long", "STRATEGY_EVALUATION caso 7", D("0.20"), realized)
    case("DF05-07-short-aperto", "STRATEGY_EVALUATION caso 7", 5, 15 - 10)
    # Caso 8: C0=1000, buy 1@100 fee 2; mark 110; sell 1@110 fee 2
    cash_entry = D(1000) - 100 - 2
    e_real_entry = cash_entry + 100            # posizione al costo
    e_mtm_entry = cash_entry + 110             # posizione a mark
    cash_exit = cash_entry + 110 - 2
    case("DF05-08-E-real-dopo-entry", "STRATEGY_EVALUATION caso 8", 998, e_real_entry)
    case("DF05-08-E-MTM-dopo-entry", "STRATEGY_EVALUATION caso 8", 1008, e_mtm_entry)
    case("DF05-08-curve-dopo-close", "STRATEGY_EVALUATION caso 8", 1006, cash_exit)
    case("DF05-08-P&L-ciclo", "STRATEGY_EVALUATION caso 8", 6, cash_exit - 1000)
    # Caso 10: fee 3 su sell di 15 unità che chiude 10 long e apre 5 short
    case("DF05-10-allocazione-chiuso", "STRATEGY_EVALUATION caso 10", 2, D(3) * D(10) / D(15))
    case("DF05-10-allocazione-aperto", "STRATEGY_EVALUATION caso 10", 1, D(3) * D(5) / D(15))
    # Indicatori DSL: close [1,2,3,2,4], length 3
    sma3 = [F(sum([1, 2, 3]), 3), F(sum([2, 3, 2]), 3), F(sum([3, 2, 4]), 3)]
    case("DF05-IND-SMA3-barra3", "STRATEGY_DSL golden 1", F(2), sma3[0])
    case("DF05-IND-SMA3-barra4", "STRATEGY_DSL golden 1", F(7, 3), sma3[1])
    case("DF05-IND-SMA3-barra5", "STRATEGY_DSL golden 1", F(3), sma3[2])
    alpha = F(2, 4)
    ema4 = alpha * 2 + (1 - alpha) * 2
    ema5 = alpha * 4 + (1 - alpha) * ema4
    case("DF05-IND-EMA3-barra4", "STRATEGY_DSL golden 1", F(2), ema4)
    case("DF05-IND-EMA3-barra5", "STRATEGY_DSL golden 1", F(3), ema5)
    # RSI Wilder length 3: variazioni barre 2..4: +1,+1,-1 ; barra 5: +2
    avg_gain = F(2, 3)
    avg_loss = F(1, 3)
    rsi4 = 100 - 100 / (1 + avg_gain / avg_loss)
    avg_gain5 = (avg_gain * 2 + 2) / 3
    avg_loss5 = (avg_loss * 2 + 0) / 3
    rsi5 = 100 - 100 / (1 + avg_gain5 / avg_loss5)
    case("DF05-IND-RSI-barra4", "STRATEGY_DSL golden 1", F(200, 3), rsi4)
    case("DF05-IND-RSI-barra5", "STRATEGY_DSL golden 1", F(250, 3), rsi5)
    # ATR length 3 su barre (H,L,C) = (2,0,1),(3,1,2),(4,2,3),(3,1,2),(5,3,4)
    bars = [(2, 0, 1), (3, 1, 2), (4, 2, 3), (3, 1, 2), (5, 3, 4)]
    tr = [bars[0][0] - bars[0][1]]
    for i in range(1, 5):
        h, l, _ = bars[i]
        pc = bars[i - 1][2]
        tr.append(max(h - l, abs(h - pc), abs(l - pc)))
    case("DF05-IND-TR", "STRATEGY_DSL golden 2", [2, 2, 2, 2, 3], tr)
    atr3 = F(sum(tr[:3]), 3)
    atr4 = (atr3 * 2 + tr[3]) / 3
    atr5 = (atr4 * 2 + tr[4]) / 3
    case("DF05-IND-ATR3-barra3", "STRATEGY_DSL golden 2", F(2), atr3)
    case("DF05-IND-ATR3-barra4", "STRATEGY_DSL golden 2", F(2), atr4)
    case("DF05-IND-ATR3-barra5", "STRATEGY_DSL golden 2", F(7, 3), atr5)
    # Crossing: a=[1,1,2], b=[1,1,1]
    a, b = [1, 1, 2], [1, 1, 1]
    cross = [None] + [a[i] > b[i] and a[i - 1] <= b[i - 1] for i in range(1, 3)]
    case("DF05-CROSS-above", "STRATEGY_DSL golden 3", [None, False, True], cross)


def main() -> int:
    df04()
    df05()
    fails = 0

    def norm(v):
        if isinstance(v, list):
            return [norm(x) for x in v]
        if v is None or isinstance(v, bool):
            return v
        if isinstance(v, D):
            return F(str(v))
        if isinstance(v, (int, F)):
            return F(v)
        return v

    print(f"{'ID':34} {'ESITO':6} {'ATTESO':>22} {'RICALCOLATO':>22}  FONTE")
    for case_id, source, expected, computed in RESULTS:
        ok = norm(expected) == norm(computed)
        fails += 0 if ok else 1
        print(f"{case_id:34} {'PASS' if ok else 'FAIL':6} {str(expected):>22} {str(computed):>22}  {source}")
    print(f"\n{len(RESULTS) - fails}/{len(RESULTS)} PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
