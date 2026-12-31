# Valori attesi DF-04 e DF-05 — da confermare

Stato: **confermato dal responsabile il 13 dicembre 2026** ("confermo", thread di progetto). Ogni valore è preso da un esempio già scritto nei documenti di progetto e ricalcolato in modo indipendente da `tools/verification/df04_df05_expected_values.py` (35/35 PASS). Il ricalcolo verifica l'aritmetica, non la scelta di business: quella resta una decisione tua.

## DF-04 — Contabilità

| ID | Caso | Valore atteso | Fonte |
|---|---|---|---|
| A1-FIFO | Compro 10 a 100, compro 10 a 110, vendo 15 a 120 | P&L realizzato **250** | ACCOUNTING_DECISION_PACKET A1 |
| A1-FIFO residuo | Stesso caso, unità rimaste | 5 unità con costo **550** | idem |
| A1-medio | Stesso caso con costo medio | costo medio **105**, P&L realizzato **225**, residuo costo **525** | idem |
| A2/A3-cassa | Capitale 1.000, compro 1 a 100 con fee 1 | cassa **899** dopo ingresso | idem |
| A3-ciclo | Stesso caso, vendo 1 a 120 con fee 1 | P&L del ciclo **18**, cassa finale **1.018**, fee totali **2** | idem |
| A5-saldo | Deposito 1.000, P&L 100, deposito 900 | cassa finale **2.000**, P&L **100** | ACCOUNTING_DECISION_PACKET A5/A6 |
| FX-ciclo | Azioni da 900 EUR: compro a 1,10 e vendo a 1,20; fee 2 EUR in entrata e in uscita | P&L lordo **90 USD**, fee **−2,20** e **−2,40**, P&L netto del ciclo **85,40 USD** | STRATEGY_EVALUATION (esempio cicli) |

## DF-05 — Strategy Lab

| ID | Caso | Valore atteso | Fonte |
|---|---|---|---|
| 7-ciclo | Capitale 10.000 USD; compro 10 a 1,10 e vendo 15 a 1,12 | ciclo long chiuso con **+0,20 USD**; resta uno short di **5** unità aperto | STRATEGY_EVALUATION caso 7 |
| 8-curve | Capitale 1.000; compro 1 a 100 con fee 2; mark 110; vendo a 110 con fee 2 | dopo ingresso: curva realizzata **998**, curva a mercato **1.008**; dopo uscita: **1.006** (P&L **+6**) | STRATEGY_EVALUATION caso 8 |
| 10-fee | Fee 3 USD su vendita di 15 unità che chiude 10 long e apre 5 short | allocazione **2** al ciclo chiuso e **1** al ciclo aperto | STRATEGY_EVALUATION caso 10 |
| SMA3 | Chiusure 1, 2, 3, 2, 4 | barre 3, 4, 5: **2**, **7/3**, **3** | STRATEGY_DSL golden 1 |
| EMA3 | Stesse chiusure | barre 4 e 5: **2** e **3** | idem |
| RSI3 (Wilder) | Stesse chiusure | barre 4 e 5: **66,67** e **83,33** | idem |
| ATR3 | Barre (massimo, minimo, chiusura): (2,0,1), (3,1,2), (4,2,3), (3,1,2), (5,3,4) | True range **2, 2, 2, 2, 3**; ATR delle barre 3, 4, 5: **2**, **2**, **7/3** | STRATEGY_DSL golden 2 |
| Crossing | a = 1, 1, 2; b = 1, 1, 1 | sopra: **na, falso, vero** | STRATEGY_DSL golden 3 |

## Conferma

- Valori di riferimento confermati dal responsabile il 13 dicembre 2026.
- Convenzione: due decimali per i valori monetari, frazioni esatte per gli indicatori, come nel documento di origine.

Non sono coperti: i casi avversi di DF-04 (duplicati, revisioni, cash flow), i casi di Strategy Lab con più strumenti e le modalità FX margin/CFD.
