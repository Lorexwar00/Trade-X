# Trade-X — decision packet contabilità e performance conto

Aggiornato: 13 novembre 2026. **Le raccomandazioni A1–A7 sono ratificate dall’utente** per il calcolo analitico dei conti. Non confondere queste convenzioni con le metriche Strategy Lab: G0-6 e G0-7 riguardano lo Strategy Lab e non sono la fonte delle policy contabili conto.

## Perimetro già ratificato

- Conto individuale; registrazione multi-asset su crypto, FX, azioni e materie prime.
- Importazione manuale/CSV e API solo in lettura quando provider, scope, termini e disponibilità siano verificati.
- P&L Trade-X iniziale calcolabile soltanto su azioni, crypto spot e FX. Futures registrabili/importabili ma P&L interno `unavailable` in V1.
- Nessun ordine viene creato o trasmesso. P&L del provider e calcolo Trade-X sono viste separate; costi/depositi/prelievi non si contano due volte.

## Decisioni ratificate e specifiche residue

| ID | Policy | Decisione ratificata | Specifica residua |
|---|---|---|---|
| A1 | Matching dei lotti per il P&L analitico | **Ratificato: FIFO per lotti**, versionato e visibile; niente claim o output fiscale | Ricostruibile dal ledger fill; il metodo resta analitico, non fiscale. |
| A2 | Unità di trade per trade count/expectancy/PF | **Ratificato: ciclo di posizione** ricostruito dai fill attivi; ciclo termina quando la quantità torna a zero. Il gruppo `Trade` manuale resta journal/tagging e non cambia i lotti né i KPI | Chiusure parziali producono P&L realizzato progressivo; il conteggio per ciclo entra alla chiusura. Proposta tecnica account-specifica: ciclo chiuso con net P&L zero incluso nel trade count e nella media di expectancy (contributo zero), ma non è win né loss; PF usa soltanto somme positive/negative. Se gross loss=0 e gross profit>0, PF `unbounded`; se entrambi zero, PF `unavailable` con motivo `no_nonzero_closed_cycle_pnl`; se gross loss>0 e gross profit=0, PF=0. Cicli incompleti/FX non valorizzabile sono esclusi con stato `partial`, non trattati come zero. |
| A3 | Fee d'ingresso pagata con ciclo ancora aperto | **Ratificato:** dedurla una sola volta al pagamento da cash/P&L/equity; mostrarla come riga informativa “fee su cicli aperti”; attribuirla al ciclo nei KPI alla chiusura | Nessuna doppia detrazione e nessuna inclusione prematura del ciclo nei KPI chiusi. |
| A4 | Cash derivato e cash importato | **Ratificato:** eventi canonici con ID idempotenti; se sono disponibili sia fill sia cash leg sorgente, i leg sorgente governano il saldo e si collegano ai fill; nessun leg duplicato derivato. Snapshot è checkpoint, non movimento. Ambiguità blocca il commit o rende la riconciliazione `partial` | Previene doppio conteggio, in particolare per FX spot multi-valuta. |
| A5 | Base currency e dati FX | **Ratificato:** base currency opzionale, esplicita; senza base nessun consolidato. Conversione con rate point-in-time, source/as-of/direction e freshness versionata; oltre soglia niente carry-forward silenzioso, aggregato `partial`/`n/a` e dettagli locali visibili | Il valore tecnico della soglia si fissa per fonte/timeframe e va esposto nel manifest. |
| A6 | Rendimento account | **Ratificato:** nessuna card generica “return”. TWR e MWR/XIRR sono metriche separate, mostrate solo con saldi, cash flow e valutazioni completi; altrimenti si mostra P&L disponibile e il prerequisito mancante | Formule e convenzioni di periodo vanno versionate e dichiarate; nessuna misura implicita. |
| A7 | Drawdown e risk KPI del conto reale | **Ratificato:** non estendere la gerarchia drawdown dello Strategy Lab. Nel conto mostrare realized/unrealized/equity solo quando ricostruibili; nessun KPI principale di max drawdown conto finché curva/cash flow/mark policy non sono definiti | La decisione non sceglie un drawdown conto e non autorizza valori derivati da dati incompleti. |

## Fixture sintetiche illustrative

### A1 — metodo di matching

Sequenza: acquista 10 unità a 100, acquista 10 a 110, vendi 15 a 120; nessuna fee o FX.

- FIFO: realizza `10 × (120−100) + 5 × (120−110) = 250`; restano 5 unità con costo 550.
- Costo medio: costo medio `105`; realizza `15 × (120−105) = 225`; restano 5 unità con costo 525.
- Entrambe le viste arrivano allo stesso profitto economico cumulato a mark 120; differisce la ripartizione fra P&L realizzato e non realizzato. Il metodo selezionato deve essere visibile in ogni report/run e non modificare i fill originali.

### A2/A3 — ciclo e fee

Capitale iniziale 1.000 USD; acquisto 1 unità a 100 con fee 1 USD; successiva vendita a 120 con fee 1 USD.

- Dopo l'ingresso: cash 899, posizione al costo 100, net P&L realizzato `−1`, fee su ciclo aperto `1` informativa. Nessun profitto di prezzo è ancora realizzato.
- Dopo la chiusura: net P&L del ciclo `+18`, trade count `1`; cash finale 1.018. Le fee totali sono 2, dedotte ciascuna una volta.
- Un salvataggio retry dello stesso fill/cash event non deve generare un secondo addebito.

### A4 — FX e duplicazione cash

Un fill spot acquista 10.000 EUR contro USD a 1,10. Se lo statement fornisce il fill e due cash leg (−11.000 USD, +10.000 EUR), il saldo deriva da una sola coppia canonica; il checkpoint provider a fine periodo verifica i saldi e non è un terzo movimento. Se i leg importati non si possono collegare senza ambiguità, non sommarli a quelli derivati.

### A5/A6 — valute e rendimento

Deposito 1.000 USD, successivo profitto realizzato 100 USD e ulteriore deposito 900 USD: il P&L resta 100, il cash finale è 2.000. Il return non è calcolabile da questi soli dati: per TWR servono valutazioni alle boundary dei flussi; per MWR date/amount di ogni flusso e valore finale. Se manca una valutazione o conversione FX essenziale, non mostrare un return zero o consolidato inventato.

## Acceptance da congelare dopo ratifica

1. Golden fixture riproduce i risultati FIFO/weighted-average sopra e mostra metodo/versione; report esplicita che non è una dichiarazione fiscale.
2. Trade count/expectancy/PF derivano da cicli di posizione chiusi, non dal numero di gruppi manuali. Ciclo a net P&L zero conta nel trade count e nel denominatore expectancy, ma non in win/loss; PF zero-loss è `unbounded` se gross profit>0 e `unavailable` se gross profit=0. Cicli incompleti restano fuori dal campione con copertura `partial`; partial close/reversal, fill fuori ordine e correction revision hanno casi espliciti.
3. Evento FX con cash legs sia source sia derivati non duplica il saldo; snapshot riconcilia e non posta cash. Duplicate event ID è idempotente.
4. Fee su ciclo aperto riduce una volta il P&L/cash/equity; close attribuisce la fee al ciclo senza seconda detrazione.
5. TWR/MWR sono `n/a` o assenti quando mancano gli input necessari; depositi/prelievi non diventano P&L. Currency aggregate espone rate/source/as-of/direction; FX stale produce `partial`/`n/a` secondo completezza.
6. Drawdown conto reale è disabilitato o esplicitamente marcato non disponibile quando non è possibile ricostruire una curva account completa e verificabile secondo A7 ratificata; G0-7 resta limitato allo Strategy Lab. Abilitazione solo dopo ricostruzione, formula versionata e golden fixture PASS.

Le fixture sono candidate e non eseguite; import e P&L restano disabilitati dove la policy necessaria non è approvata. Per le formule e acceptance già dettagliate, vedere [`CONTABILITA_IMPORT.md`](CONTABILITA_IMPORT.md), [`RISK_PERFORMANCE.md`](RISK_PERFORMANCE.md) e [`STRATEGY_EVALUATION.md`](STRATEGY_EVALUATION.md).
