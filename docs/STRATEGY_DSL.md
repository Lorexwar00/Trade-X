# Strategy Lab V1 — scripting configurabile

Stato: scripting semplice, testuale e in stile Pine, portafoglio multi-strumento e tutte e tre le modalità sono ratificati. Le policy D1–D6 e il matching FIFO lotti S1 sono ratificati e riepilogati in `STRATEGY_DECISION_PACKET.md`. La baseline tecnica DSL v1 è stata selezionata per il design il 15 novembre, senza compatibilità Pine presunta; runtime, golden eseguibili, profili di contratto e sandbox restano da verificare prima di qualsiasi run. Nessuna AI e nessuna capability di ordine.

## Obiettivo e confine
Consentire al trader discrezionale di definire regole leggibili e configurabili per valutazioni storiche e forward. Il testo utente viene analizzato in una DSL (domain-specific language) pura e limitata, non eseguito come Python, JavaScript o shell. L'output descrive un target simulato di posizione/condizione per il motore interno; non produce richieste broker e non è un segnale distribuito agli altri utenti.

**Perimetro del dato V1:** l’input della DSL è quello allow-listed documentato qui (serie OHLCV, indicatori e parametri espliciti); GeoCase e record di notizie non alimentano decisioni storiche. L’event set point-in-time per strategie è una direzione V2 separata, specificata in `STORICO_EVENTI_E_BACKTEST_V2.md`; non aggiungere primitive/event feed al parser o al manifest V1.

## Modello proposto
- Editor con sintassi versionata, highlighting/errori statici, esempi e validazione prima del salvataggio.
- Input allow-listed: una serie OHLCV per ogni strumento selezionato nel portfolio; timestamp, venue e metadata da dataset manifest; indicatori deterministici inclusi esplicitamente; parametri numerici dichiarati e limitati; funzioni pure su finestre/lookback.
- Output candidato per run: target/intento simulato con timestamp causale e codice regola; modalità 1–2 emettono target per strumento, modalità 3 può generare decisioni coordinate. Ogni binding strumento dichiara il model type e seleziona engine/contract profile compatibili. G0-9 ratifica rolling spot a margine e CFD FX in V1 Strategy Lab; G0-10 ratifica per entrambi long/short e sizing per target notional firmato; G0-11 consente di comporre per strumento i tre model type nello stesso run con contratti/contabilità separate. Unità/valuta, budget/caps e policy collateral sono dettagli tecnici da chiudere prima dei run. Non estendere queste capability a conti reali.
- Sottoinsieme V1 candidato: aritmetica, confronti, logica booleana, `crosses_above/below`, SMA/EMA/RSI/ATR e massimo/minimo rolling, parametri dichiarati. Nessun loop definito dall'utente, recursion, reflection, import, `eval`, filesystem, rete, database, clock corrente o accesso a segreti.
- Esempio di sintassi candidata (non codice Python eseguibile):

```text
strategy "RSI pullback" {
  param period: int = 14 range 2..100
  series rsi: series<decimal> = RSI(close, period)

  on_bar {
    if crosses_above(rsi, 30) { target long }
    else if current(rsi) >= 70 { target flat }
    else { hold }
  }
}
```

`target` descrive soltanto uno stato per simulazione/analisi. Baseline anti-lookahead proposta: decisione a chiusura barra t, fill non prima del successivo open atteso; se questo manca il segnale è saltato definitivamente (D4). Per azioni/crypto spot e FX deliverable resta la baseline finanziata D1 senza prestiti/leva. G0-9 aggiunge ai run FX rolling margin e CFD con contratti separati; G0-10 ratifica long/short e sizing per target notional firmato, con margine/collateral validati separatamente. G0-11 permette di assegnare questi modelli e il deliverable spot per strumento nello stesso run senza fondere la contabilità. I termini eseguibili restano gated in `STRATEGY_FX_MARGIN_CFD.md`.
- Ogni versione salva sorgente, AST/canonical form, parser/compiler version, indicator/formula version, parametri, test fixture e hash. Cambiare un elemento crea nuova StrategyVersion.

## Contratto tecnico V1 e limiti per-binding
Il perimetro ratificato include portfolio multi-strumento, tre modalità strategiche esclusive per run, capitale/valuta base espliciti e sleeves/pool D2. D1 funded spot resta per azioni/crypto spot e FX deliverable. G0-9 aggiunge FX rolling spot margin e FX CFD con motori/ledger separati; G0-10 ratifica long/short e target notional firmato e G0-11 la composizione per strumento nello stesso run. Le semantiche tecniche per budget, caps, collateral, closeout, funding/rollover ed equity sono selezionate in `STRATEGY_FX_MARGIN_CFD.md` (`tx-fx-margin-v1`); ogni binding necessita comunque termini espliciti, completi e marcati per provenienza. Nessun netting/collateral transfer cross-engine. Futures, opzioni e strumenti senza multiplier/costi/conversione verificati restano fuori dal calcolo Strategy Lab V1.

### Modalità portfolio ratificate
1. **Regola condivisa, valutata separatamente per ogni strumento:** una StrategyVersion; indicatori e stato `hold` isolati per strumento; nessuna lettura cross-strumento.
2. **Regole indipendenti per strumento:** mapping esplicito da ogni strumento a una StrategyVersion e ai suoi parametri; il run congela il manifest completo e rende distinguibili i contributi nella scorecard.
3. **Strategia coordinata a livello portfolio:** la regola può leggere le serie selezionate e lo stato simulato del portfolio per produrre decisioni congiunte. Non accede a conti reali, credenziali o broker.

Tutte e tre sono requisiti di prodotto ratificati. Ogni run usa una sola modalità, scelta dall'utente; modalità diverse non si compongono nello stesso run (ratificato il 13 novembre 2026). La modalità determina il manifest immutabile, il parser/AST, la gestione eventi e i golden tests.

| Modalità | Dove si configura | Stato e input strategico da congelare nel run |
|---|---|---|
| Condivisa per strumento | Una StrategyVersion si applica agli strumenti scelti | Hash della versione, parametri, stato indicatori per strumento indipendente; nessun input cross-asset |
| Regole distinte | UI associa una StrategyVersion a ogni strumento; non richiede import di codice tra script | Mapping completo e senza ambiguità, ID strumenti, versioni, parametri e dataset/calendar per ciascun binding |
| Coordinata portfolio | Un'unica StrategyVersion coordinatrice sul paniere selezionato | Versione coordinator, universo allow-listed, dataset/calendar per serie, stato simulato visibile e regola di disponibilità point-in-time |

In modalità 3 le primitive cross-series e portfolio sono definite dalla grammatica e dalla tabella di tipi sotto. `binding_ref` risolve in compilazione un ID del manifest congelato; non è un lookup dinamico. Le osservazioni non possono avere `available_at > decision_time`. Non si leggono cronologia futura, ordini non simulati o dati di conti reali.

Per la modalità coordinata si applica il modello point-in-time selezionato nella baseline DSL: decisione solo dopo la chiusura della barra; snapshot pre-batch alle disponibilità comuni; serie chiuse non aggiornate artificialmente, dati precedenti leggibili solo via lookup esplicito con `max_age`. L'ordine dei fill successivi e i batch simultanei sono definiti con D4–D6 e `tx-evaluation-v1`. I valori di freschezza sono richiesti nel manifest per ogni dataset/binding e non hanno default universale.

### Semantica V1 (baseline selezionata)
- Timestamp delle barre in UTC, intervallo/sessione dichiarati; input ordinato e deduplicato. Indicatori usano barre chiuse e non riempiono gap silenziosamente. Lookback non ancora disponibile è `na`; condizioni su `na` non scattano e producono warning di warm-up. La normale chiusura calendarizzata (notte/weekend/festività secondo il calendario sessione) non è un gap di dati; una barra attesa mancante è anomalia di copertura e va segnalata/gestita secondo la policy qualità.
- Il parser accetta dichiarazioni `param`, serie deterministiche e blocco `on_bar`; parametri sono tipizzati, con default/range espliciti. `hold` mantiene il target; il target non è un ordine.
- Baseline: per ogni serie, regole valutate al close della barra t; una transizione del target è fill simulato al successivo open atteso valido. Il runner ordina eventi UTC secondo calendario/sessione; D4 scarta definitivamente il segnale se l'open atteso in-session manca. Barre stale/duplicati e simultaneità usano le regole versionate in `tx-evaluation-v1`; i risultati restano gated dai valori `max_age` e dalle golden fixture.
- Stato iniziale: flat e cassa uguale al capitale del run, senza posizione ereditata né fill retroattivo. La prima decisione avviene solo al close della prima barra valida; il primo fill possibile è all'open successivo valido.
- Capitale iniziale e valuta base espliciti; allocation sleeve per strumenti nei modi 1–2 e target/pool nel modo 3. Conversione FX as-of al timestamp evento/mark, con fonte, freschezza e copertura; assenza/staleness impedisce KPI aggregati e lascia breakdown per valuta. Il capitale non è preso in prestito fra sleeve. Caps e contract terms sono definiti da `tx-fx-margin-v1`/binding e congelati nel manifest; profili incompleti bloccano il run.
- Commissione e slippage sono parametri separati; se si dispone solo di OHLC, il modello non inferisce spread/market impact reali. Costi sconosciuti sono mostrati come non modellati e impediscono etichette di validità comparativa.
- Modalità 1–2: valutazione pura per strumento; nessun lookup cross-asset. Modalità 3: lookup limitato ai dataset e allo stato portfolio inclusi nel manifest immutabile, con accesso solo point-in-time. La DSL non crea ordini pendenti definiti dall'utente né esegue intrabar; il runner può pianificare solo il fill simulato deterministico al successivo open previsto dal contract. Nessun loop non limitato. AST e manifest sono input del worker; nessun accesso a credenziali/provider.

### Decision package del run — policy ratificate e implementazione da verificare
Le policy D1–D6 fissano il comportamento finanziario; le baseline `tx-evaluation-v1`, `tx-fx-margin-v1` e `tx-indicators-v1` selezionano convenzioni tecniche deterministiche per il design. Non sono ancora golden runtime e non autorizzano da sole i run: restano necessari profili completi, fixture indipendenti, gate dataset/diritti, privacy e isolamento.

**Clock e disponibilità dei dati:** ogni OHLCV dichiara se il timestamp originale rappresenta l'inizio o la fine barra e la timezone IANA/session calendar. Il parser normalizza ogni barra all'intervallo UTC `[bar_start, bar_end)` e registra `available_at`; per CSV storico senza timestamp di disponibilità, proposta `available_at = bar_end`. Timestamp senza semantica o timezone ambigua bloccano il commit/run. Il motore valuta gli eventi sull'unione ordinata dei `bar_end`; tutte le barre con lo stesso `bar_end` formano un batch atomico. La strategia riceve soltanto barre con `available_at ≤ decision_time` e uno snapshot pre-batch dello stato portfolio; niente interpolazione o forward-fill implicito.

La modalità coordinata usa una vista point-in-time: ogni osservazione espone `price_time`, `available_at`, età e stato calendario. Una chiusura regolare di sessione non è un dato mancante; il close precedente è disponibile solo come `lagged` tramite lookup esplicito con `max_age` dichiarato nel run. Se la freshness non è configurata, un input laggato richiesto restituisce `na`. Una barra attesa mancante durante sessione è `expected_bar_missing`, non last price: regola dipendente da quel valore non produce transizione e il run presenta warning o `insufficient_data` secondo la criticità dichiarata. In nessun caso un valore stale diventa “corrente”.

**Segnale, target e fill simulato:** il segnale al close produce un target interno al run; il motore pianifica un `EvaluationFill` al primo open successivo disponibile della stessa serie. Questo evento differito è una simulazione interna, non un ordine utente/broker o un ordine pendente nel conto reale. Se il dataset non contiene il successivo open nel periodo, il target resta senza fill e non viene retro-applicato a una barra successiva. Segnale, target, fill e costi conservano timestamp e reason distinti. Gap overnight/sessione usano il successivo open osservato; OHLC non fornisce spread/slippage, che non vengono inventati. Stop/target intrabar, partial fill per liquidità e market impact non fanno parte del baseline.

**Budget e modalità portfolio — D2 ratificata:** capitale iniziale `C0 > 0` e `run_base_currency` sono obbligatori; nessun deposito/prelievo esterno durante il run. Nelle modalità 1 e 2 setup congela uno sleeve isolato per strumento; capitale e P&L non migrano fra sleeve. In modalità 3 c'è un pool di cassa comune e la DSL coordinatrice può emettere target weight `w_i(t)` per strumento sulla base dello stato portfolio point-in-time. Il motore dimensiona il notional dal target weight e non accetta quantità arbitrarie. Il target weight è un output simulato, non un ordine.

Per la modalità coordinata, il target monetario è `w_i(t) × equity_MTM(t)` in run base currency, convertito con prezzi/FX point-in-time. Il segnale usa lo snapshot pre-batch; holdings non vengono ridimensionati salvo che un nuovo target weight lo richieda. I cambi target con fill open simultanei formano una batch: prima si applicano le uscite, poi si ripartisce pro-rata la cassa disponibile fra gli ingressi desiderati, senza priorità per symbol ID. Per fill a timestamp distinti si ricalcola la cassa al fill senza riserva anticipata (D5 ratificata). Al prezzo open, la quantità è arrotondata verso il basso allo step/lot affinché i costi modellati rientrino nella cassa allocata; se un gap lascia quantità sotto il minimo lotto, skip con `rejected_cash_constraint`, senza leva o saldo negativo. Una variazione target non disponibile per bar/FX/freshness non si retro-applica a un open successivo. Il manifest mostra target, prezzi/FX point-in-time, policy e scostamenti. Le semantiche delle policy sono specificate e versionate; runner, input completi per binding e verifica restano da implementare.

**Perimetro e prerequisiti finanziari — D1 + G0-9/G0-10/G0-11:** D1 funded long/flat/no-margin/no-leverage vale per azioni/crypto spot e FX deliverable. Per FX margin/CFD applicare solo i modelli ratificati e lo schema `STRATEGY_FX_MARGIN_CFD.md`: G0-11 consente model type diversi per strumento nel medesimo run, ma ogni binding conserva engine/contract profile/subledger propri. La DSL può esprimere target notional long/short firmati nei due model type a margine; il run resta bloccato finché contract profile, unità/valuta del notional, limiti di esposizione, margine/collateral, funding, closeout e golden fixtures non sono completi. Non usare saldi cash spot per rappresentare esposizione CFD/rolling; nessun netting o collateral transfer cross-engine è implicito. Futures commodity, opzioni e altri derivati restano fuori dal calcolo. Gli aggregate KPI richiedono conversioni FX point-in-time fresche e basi compatibili, altrimenti breakdown separati e stato `partial`/`n/a`.

**Costi e P&L — D3 ratificata:** il modello fee per classe/strumento è esplicito o dichiarato `unmodeled`; zero commissioni non è un default silenzioso. Ogni fee monetaria riduce cassa/P&L/equity una sola volta quando pagata, anche se il ciclo è ancora aperto. I KPI di trade cycle includono solo cicli chiusi e attribuiscono tutte le fee del ciclo al riepilogo `net_cycle_pnl` alla chiusura; questa attribuzione di report non crea un secondo evento o addebito in curva `E_real`/cash. La riga delle fee su cicli aperti è solo informativa e non additiva. Costi ignoti rendono il netto `partial` e non comparabile. La convenzione è versionata.

Le policy D1–D6 sono ratificate. Le convenzioni tecniche correnti sono definite nelle baseline versionate successive; restano da produrre e verificare le golden fixture e i valori operativi di freshness per fonte/timeframe. Nessun dettaglio tecnico può cambiare la scelta: missing next-open salta il segnale; batch simultanee pro-rata; fill distinti ricalcolati alla cassa corrente, senza riserva; mark a ogni close disponibile; niente interpolazione/carry oltre freshness; campione limitato visibile senza giudizio automatico.

### Grammatica tecnica selezionata per design (non ancora verificata in runtime)
La EBNF seguente è la grammatica completa `tx-strategy-dsl-v1`. Il lexer/parser deve implementarla senza estensioni permissive; ogni elemento non definito è errore statico.

```text
program          ::= "strategy" STRING "{" declaration* on_bar "}"
declaration      ::= param_decl | series_decl
param_decl       ::= numeric_param | bool_param
numeric_param    ::= "param" IDENT ":" ("int" | "decimal") "=" signed_numeric "range" signed_numeric ".." signed_numeric
bool_param       ::= "param" IDENT ":" "bool" "=" boolean_literal
series_decl      ::= "series" IDENT ":" series_type "=" expression
on_bar           ::= "on_bar" "{" rule "}"
rule             ::= if_clause ("else" if_clause)* ("else" block)?
if_clause        ::= "if" expression block
block            ::= "{" action* "}"
action           ::= "target" ("long" | "flat")
                  | "target_notional" "(" expression ")"
                  | "target_weight" "(" binding_ref "," expression ")"
                  | "target_notional" "(" binding_ref "," expression ")"
                  | "hold"
expression       ::= or_expr
or_expr          ::= and_expr ("or" and_expr)*
and_expr         ::= compare_expr ("and" compare_expr)*
compare_expr     ::= add_expr (("<"|"<="|">"|">="|"=="|"!=") add_expr)?
add_expr         ::= mul_expr (("+"|"-") mul_expr)*
mul_expr         ::= unary_expr (("*"|"/") unary_expr)*
unary_expr       ::= ("!"|"+"|"-") unary_expr | primary
primary          ::= scalar_literal | "na" | IDENT | function_call | mode3_call | "(" expression ")"
function_call    ::= IDENT "(" (expression ("," expression)*)? ")"
mode3_call       ::= "close_asof" "(" binding_ref ")"
                  | "portfolio_cash_free" "(" ")"
                  | "portfolio_equity_mtm" "(" ")"
                  | "position_notional_asof" "(" binding_ref ")"
binding_ref      ::= "binding" "(" STRING ")"
scalar_type      ::= "int" | "decimal" | "bool"
series_type      ::= "series<decimal>" | "series<bool>"
scalar_literal   ::= numeric_literal | "true" | "false"
boolean_literal  ::= "true" | "false"
signed_numeric   ::= ("+"|"-")? numeric_literal
numeric_literal  ::= DECIMAL | INTEGER
DECIMAL          ::= DIGIT+ "." DIGIT+ exponent? | DIGIT+ exponent
exponent         ::= ("e"|"E") ("+"|"-")? DIGIT+
INTEGER          ::= DIGIT+
IDENT            ::= (LETTER | "_") (LETTER | DIGIT | "_")*
STRING           ::= '"' (UNICODE_SCALAR | ESCAPE)* '"'
ESCAPE           ::= "\\" ('"' | "\\" | "n" | "r" | "t" | "u" HEX HEX HEX HEX)
LETTER           ::= "A".."Z" | "a".."z"
DIGIT            ::= "0".."9"
HEX              ::= DIGIT | "A".."F" | "a".."f"
UNICODE_SCALAR   ::= any Unicode scalar except U+0000..U+001F, U+007F, '"', and "\\"
```

Lexer policy: UTF-8 NFC, case-sensitive ASCII keywords/identifiers, no comments or multiline string; reject invalid Unicode scalars, escapes, non-finite numerics, numeric separators, implicit unit casts and tokens outside the grammar. Strings are accepted only for strategy title and `binding_ref`; title is metadata, binding string must resolve at compile time to exactly one instrument ID in the frozen manifest. Operator precedence is encoded above; comparisons are non-chainable. Type-specific range validation, units, Decimal128 semantics, built-ins, lookback and static limits are specified in the selected baseline below. `rule` is exhaustive: an omitted `else` means no action; mode 1–2 then resolves to `hold`, while mode 3 omits a binding action (also `hold`).

Le chiamate `mode3_call` sono primitive riservate e tipizzate, non estendibili dall'utente:

| Funzione | Tipo/unità | Semantica e `na` |
|---|---|---|
| `close_asof(binding("ID"))` | `series<decimal>`, valuta quotazione per unità strumento | Close disponibile al decision time; `na` se manca un dato fresco/as-of o è presente un gap atteso. |
| `portfolio_cash_free()` | `decimal`, valuta base run | Cassa libera e non riservata nello snapshot pre-batch; `na` se snapshot incompleto. |
| `portfolio_equity_mtm()` | `decimal`, valuta base run | Equity mark-to-market pre-batch; `na` se mark/FX necessari sono incompleti o non freschi. |
| `position_notional_asof(binding("ID"))` | `decimal` con segno, valuta base run | Notional simulato al mark/FX point-in-time; `na` se binding, mark o conversione non validi. |

Le primitive sono ammesse solo nel modo 3, usano lo snapshot pre-batch comune e risolvono binding soltanto nell'universo congelato. Nessun cast implicito fra unità; nessuna lettura di conti esterni. `max_age` è congelato per dataset nel manifest; non esiste carry-forward implicito.

`current(series)` è il built-in tipizzato che campiona una serie al decision event corrente (`series<decimal> → decimal`, `series<bool> → bool`) mantenendo l'unità. Le condizioni `if` accettano soltanto bool scalare; non esiste lifting implicito fra serie e scalari. Se un campione dipendente è `na`, la decisione dipendente è soppressa per quell'evento: nessun ramo `else` viene eseguito e il risultato è hold/azioni omesse per tutti i binding interessati. `na` non seleziona quindi accidentalmente il ramo alternativo.

Esempio coordinato: confronta due serie e assegna pesi ai rispettivi binding.

```text
strategy "relative strength" {
  on_bar {
    if current(RSI(close_asof(binding("asset-a")), 14)) > current(RSI(close_asof(binding("asset-b")), 14)) {
      target_weight(binding("asset-a"), 0.6)
      target_weight(binding("asset-b"), 0.2)
    } else {
      target_weight(binding("asset-a"), 0.2)
      target_weight(binding("asset-b"), 0.6)
    }
  }
}
```
In modalità coordinata si possono emettere più azioni, una per binding: `target_weight(binding_id, w)` soltanto per funded spot e `target_notional(binding_id, amount)` soltanto per rolling margin/CFD. Il valore notional è firmato, espresso nella currency del profile e non una frazione implicita. Gli ID devono essere univoci e allow-listed. Ogni weight richiesto è `0 ≤ w_i ≤ max_weight_i`; la somma richiesta può superare 1 e rappresenta domanda di capitale, non leva autorizzata: il resource allocator applica D5 e la somma dei pesi funded finanziati non supera il capitale disponibile. Ogni richiesta notional margin/CFD rispetta i cap del profilo; collateral è assegnato separatamente senza netting cross-engine. Modalità 1–2 valutano una regola sul singolo binding isolato; funded spot ammette long/flat secondo D1, margin/CFD ammette notional firmato secondo G0-10.

**G0-10 ratificata:** per `rolling_spot_margin` e `fx_cfd` la strategia può assumere long/short e sizing per notional. In modalità 1–2 `target_notional(amount)` usa un importo firmato assoluto nella valuta del profile; in modalità 3 `target_notional(binding_id, amount)` fa lo stesso per il binding indicato. Segno positivo=long, negativo=short, zero=flat. Margine/collateral non è denominatore di sizing. Budget per sleeve/pool, cap espliciti, conversione valute e collateral sono validati separatamente. Il target richiesto non viene sovrascritto: `allocated_target`/`filled_target` possono risultare inferiori quando D5 assegna risorse, con residuo e motivo visibili; nessun suggerimento di size o leva. Il target-notional non esiste per funded spot se viola D1.

### Baseline DSL V1 implementabile (decisione tecnica, 15 novembre 2026)

Questa sezione restringe l'EBNF precedente a un linguaggio deterministico valutabile barra-per-barra. Mantiene l'esperienza testuale semplice ratificata e **non** dichiara compatibilità Pine. È la baseline tecnica corrente e prevale sulle etichette “candidato/proposta” nelle sezioni introduttive precedenti; non abilita il runner finché AST/versioni, golden fixture e isolamento non passano.

- Un programma contiene `strategy`, zero o più parametri e definizioni di serie, e un solo `on_bar`. Vietati definizioni ricorsive o forward references; la dipendenza è un DAG ordinato.
- Tipi scalari: `bool`, `int`, `decimal`, `series<decimal>`, `series<bool>`; `na` è un valore esplicito propagato, mai coerzito a zero/false. Literal numerici sono decimal base-10 a precisione finita e parametri hanno range/scale/massimo lookback dichiarati.
- Precedenza: `!`; `* /`; `+ -`; confronti (`< <= > >= == !=`); `and`; `or`. Nessuna conversione implicita fra booleano, quantità, prezzo, percentuale o stringa. Divisione per zero e overflow producono errore di valutazione con `reason`, non `NaN` silenzioso.
- Funzioni V1: `current(series)` campiona il valore al decision event e restituisce uno scalare con la stessa unità; `crosses_above(a,b)` e `crosses_below(a,b)` restituiscono un bool scalare relativo all'evento corrente, calcolato su campione corrente e precedente validi. Inoltre `SMA(series, length)`, `EMA(series, length)`, `RSI(series, length)`, `ATR(high, low, close, length)`, `highest(series, length)`, `lowest(series, length)`. `length` è intero nell'intervallo configurato; indicatori usano solo barre chiuse disponibili e `na` durante warm-up. Formule e seed sono definiti nella baseline tecnica successiva e versionati `tx-indicators-v1`.
- `if` usa solo condizioni bool scalari. Se la condizione o una dipendenza necessaria è `na`, la decisione dipendente è soppressa all'intero decision event (nessun `else`, warning; output hold/omesso), non viene trasformata in false. Modi 1–2 producono esattamente un esito target/hold per binding-evento. Modo 3 produce zero o più esiti, al massimo uno per binding allow-listed nello snapshot pre-batch; binding omesso equivale a hold, `hold` non si combina con altre azioni. Duplicati/contraddizioni sono errori. Le decisioni di tutti i binding dello stesso timestamp sono calcolate sul medesimo snapshot pre-batch.
- Mode 1 consente soltanto accesso alla serie del binding; mode 2 compila ciascuna StrategyVersion contro il proprio binding e vieta lookup esterni; mode 3 aggiunge una vista point-in-time e read-only delle serie allow-listed e del portfolio snapshot pre-batch. Tipi di output consentiti sono validati rispetto al `model_type`: funded spot solo long/flat; FX margin/CFD signed notional secondo G0-10. `target_weight` è solo mode 3.
- Parametri di sizing/cap/budget non sono definiti implicitamente dal codice DSL: provengono dal setup immutabile del run e devono superare i vincoli del relativo contract profile. Il target strategico resta immutato; l'allocator può produrre `allocated_target`/`filled_target` minori in base a budget/collateral disponibili, sempre con residuo e motivo espliciti. D5 disciplina la pro-rata fra richieste simultanee; nessun resize è occulto.
- Limiti statici: numero massimo di nodi AST, lunghezza lookback, strumenti, barre, output e costo risorse sono configurazione versionata dell'engine; i valori di deployment devono essere misurati con benchmark sintetico sul runner candidato. Finché tale envelope e l'isolamento non sono provati, compile/preview possono operare localmente, ma i run finanziari restano disabilitati.

**Acceptance di grammatica proposta:** (1) test parser positivi per ogni costrutto ammesso, incluso `else if`, `current(series)` ed esempio modo 3 dimensionless, e snapshot AST canonico; (2) test negativi per statement sconosciuti, import, recursion, accesso a proprietà non allow-listed, chiamate non pure, loop, primitive modo 3 nei modi 1–2, binding fuori manifest, condizione non bool/scalare, unità incompatibili e divisione/overflow non gestiti; (3) i medesimi input e versioni generano gli stessi signal/target; (4) warm-up/`na` e indicatori hanno golden values indipendentemente ricalcolati, incluso il caso `na` che sopprime l'intero decision event senza valutare `else`; (5) ogni variazione di grammatica, indicatore o formula incrementa la versione e non altera run archiviati.

#### Technical baseline selected for V1 design — 15 November 2026

The following are team-selected deterministic conventions for the design baseline. They do not change G0/D1–D6/S1, do not identify a provider, and do not enable a run before runner/data-rights gates pass. Any change that affects a historical result requires a new engine/formula version and run.

- **Program and AST:** UTF-8 source; one `strategy` declaration; zero or more typed `param` declarations with explicit default, range and scale; zero or more topologically ordered `series` declarations; exactly one `on_bar`. No forward references, recursion, user-defined function, loop, import, dynamic property lookup, current clock or random source. Unknown tokens/fields and unknown functions fail closed. Store source, canonical AST, compiler/parser, DSL and indicator/formula version hashes in immutable `StrategyVersion`/run manifest.
- **Expression types:** `bool`, bounded `int`, base-10 `decimal`, `series<bool>` and `series<decimal>` with explicit unit metadata (`price`, `return`, `dimensionless`, `bar_count`). No implicit casts across units. Decimal operations use Decimal128 semantics (34 significant decimal digits, round-half-even at arithmetic context); financial execution quantization remains the binding's explicit tick/lot/fee rule. Non-finite values, overflow, divide-by-zero and invalid unit operations return typed evaluation error, never zero/NaN.
- **Series and built-ins:** only allow-listed `open/high/low/close/volume` fields present in the manifest. `current(series)` returns the scalar observation at the current decision event and preserves units; `if` accepts scalar bool only. A required `na` suppresses the dependent decision for the whole event without evaluating `else` (hold/omitted outputs). Volume-required indicators fail validation when volume is absent. `SMA(x,n)` is arithmetic mean of the last n valid closed observations. `EMA(x,n)` uses alpha `2/(n+1)` and first SMA(n) as seed. `RSI(x,n)` uses Wilder average gain/loss seeded from first n close-to-close changes; average loss 0 with gain >0 gives 100, both averages 0 gives 50. `ATR(h,l,c,n)` uses true range `max(h-l,abs(h-prev_close),abs(l-prev_close))`, first valid range `h-l`, then Wilder smoothing seeded by arithmetic mean of the first n ranges. `highest/lowest(x,n)` includes the current closed observation and requires n valid observations. Warm-up/any invalid operand gives `na`; no partial-window result.
- **Mode 3 only:** `close_asof(binding("ID"))` returns a quote-currency `series<decimal>` using only observations available at decision time and within the dataset's manifest `max_age`; apply `current(...)` to sample it for a scalar condition. `portfolio_cash_free()` and `portfolio_equity_mtm()` return run-base `decimal` from the common pre-batch simulated snapshot; `position_notional_asof(binding("ID"))` returns signed run-base `decimal` after point-in-time mark/FX conversion. Missing/stale/gap-invalid inputs or incomplete FX yield `na`, never implicit carry-forward or zero. IDs are compile-time resolved in the frozen allow-list. These calls are rejected in modes 1–2; no real-account state is accessible. Comparing values with incompatible units is a compile-time error.
- **Crossing:** `crosses_above(a,b)` returns a scalar `bool` for the current decision event and requires current `a>b` plus previous `a<=b`; `crosses_below` returns scalar `bool` and requires current `a<b` plus previous `a>=b`. Both need two valid observations; invalid or missing samples produce `na` and suppress the dependent decision under the event-level rule above. All indicator formulas/seed rules above are frozen under `tx-indicators-v1`; changing them increments that version.
- **Actions by model:** modi 1–2 valutano separatamente ogni binding; funded spot ammette `target long`, `target flat`, `hold`; rolling margin/CFD ammettono `target_notional(amount)` firmato. Modo 3 consente azioni per binding: `target_weight(binding_id, weight)` solo funded spot, `target_notional(binding_id, amount)` solo margin/CFD. Zero o più azioni, massimo una per binding; binding omesso o solo `hold` mantiene il target precedente; inizio flat/zero. Cap espliciti del run/profile bloccano o allocano secondo D5; model type diversi non condividono ledger/collateral.
- **Data clock and warm-up:** evaluate only after a bar closes and is available (`available_at <= decision_time`). CSV must declare start-stamp/end-stamp and timezone/calendar; normalize to UTC `[bar_start,bar_end)`. Technical default for historical CSV with no separate publication time is `available_at=bar_end`, recorded in the manifest and labelled assumed. For requested interval `[start,end)`, pre-start bars may be read only to warm indicators; they cannot emit targets or fills and are excluded from score/equity sample. Report both `requested_window` and `effective_scoring_window`, first/last usable observation, warm-up exclusions, coverage gaps and fill eligibility. No data outside the frozen dataset revision is queried.
- **Determinism and resource cap:** no floating wall clock, network, filesystem, environment, database, user code or external mutable state. Numeric budgets for AST nodes, max lookback, instruments, bars, memory, CPU, PID, output and wall time are versioned with the runner image; until a synthetic benchmark establishes a deployable envelope, preview/parse is allowed but execution remains disabled. Exceeding a cap returns `resource_limit` and removes the worker.

#### Data split, exposure and leakage contract

- A run manifest records requested interval, effective scoring interval, dataset revision/hash, training/validation/forward ranges, warm-up lookback, calendar, timezone and split-policy version. Splits are chronological; no random split. Warm-up may read earlier bars, but scoring/trading starts only inside the effective interval.
- Forward test is a separate immutable run initiated manually, with a new frozen dataset revision/time boundary and no overlap with any previously exposed forward interval for that strategy decision. A KPI becomes exposed before the API/UI/export/report returns it. Once exposed, that interval is permanently excluded from independent holdout claims; future out-of-sample evidence must use unseen later data.
- Overlapping walk-forward windows, if later enabled, are labelled dependent and are not aggregated as independent trials. Baseline V1 does not claim statistical significance or a universal minimum sample threshold.
- Acceptance adds: warm-up preceding `requested_start` cannot generate trades; bars with `available_at` after decision time cannot influence signal or fill; missing expected bar follows D4 and the signal is discarded; repeated forward request over an exposed interval is rejected; requested/effective interval and exclusions reproduce exactly from the manifest.

## Isolamento e determinismo
- Parse → type-check/unit validation → static cost analysis → execution nel worker isolato.
- Unità compatibili (prezzo/ritorno/qty/timeframe) impediscono confronti senza senso dove possibile; timezone e lookback espliciti.
- Hard limits di barre, indicatori, memoria, CPU, wall time e output; superamento produce `resource_limit`, non blocca worker/API.
- Runtime senza egress rete, filesystem condiviso, variabili d'ambiente applicative o side effect; allowlist di funzioni chiusa e output serializzato con schema.
- Il testo DSL viene interpretato come AST dal motore deterministico; non viene tradotto/eseguito come Python o altro linguaggio generale. Ogni run usa un processo/container di job isolato con UID non privilegiato, root filesystem read-only, nessun host path/Docker socket/secret mount, scratch temporaneo quota-limitato, network namespace senza egress e profilo seccomp/capability ridotto. Imporre cap su CPU, RAM, PID, file descriptor, output e wall time con kill del processo scaduto. La piattaforma di hosting deve dimostrare questi confini prima di attivare run DSL; se non li può imporre, il Strategy Lab resta disabilitato.
- Il worker riceve solo ID/hash e bytes del dataset autorizzato già validato (o stream limitato), senza token provider o API Internet; non può leggere dataset di altri owner. Il dataset viene montato/fornito read-only e il volume scratch è distrutto al termine.
- Stessi sorgente/config/dataset/parser/engine producono stesso output; casualità non disponibile in V1. Il seed e la dipendenza da dataset sono registrati per ogni run.
- Valutazione e simulazione non espongono funzioni `place_order`, `buy`, `sell` verso adapter; il runtime non conosce credential/provider API.

## Acceptance criteria
1. Syntax/type error viene mostrato prima del run con riga/colonna; non esegue codice parziale.
2. Import, accesso filesystem, network, `eval`, loop non limitati e funzioni non allow-listed sono rifiutati nel parse/compile test; worker runtime dimostra egress disabilitato, rootfs read-only, UID non privilegiato, nessun mount/secret host, limiti CPU/RAM/PID/FD/output e kill su deadline.
3. Limiti su barre/CPU/memoria/PID/FD/output sono testati con fixture di abuso; il run termina con stato e reason, il processo/container viene rimosso e altri job/API non sono degradati o possono essere recuperati senza perdita/duplicazione.
4. Una modifica alla DSL/parser/indicatore/parametro crea versione o engine revision tracciata e non cambia una run storica.
5. Golden cases verificano indicator warm-up, NaN, pausa sessione regolare vs barra attesa mancante, timezone, cross-bar e target position; valori non disponibili propagano stato n/a/invalid e non `0`.
6. Simulazione distingue segnale calcolato, target posizione e fill assunto; la UI mostra timestamp di decisione/fill, costi e convenzione.
7. Nessuna DSL capability può inviare ordini, leggere token o dati di un altro owner; test statici e runtime lo confermano.
8. Fixture portfolio con almeno due strumenti prova target per serie, timestamp UTC con sessioni differenti, allocazioni, cash non negativo, fill al prossimo open della singola serie, FX as-of, rounding e aggregazione portfolio; input mancanti/stale bloccano solo KPI che li richiedono e non confluiscono in `0`.
9. Le fixture distinguono i limiti di capitale: modalità 1–2 non prendono capitale a prestito da altre sleeve e calcolano cap/saldi per sleeve; in modalità 3 i target weight richiesti si applicano all'equity MTM point-in-time e possono superare in aggregato il pool disponibile, ma D5 alloca in modo deterministico e la somma dei pesi funded effettivi/cassa non supera capitale/cash. Rolling margin/CFD possono avere notional superiore all'equity soltanto entro cap/collateral espliciti del contract profile; niente collateral borrowing/netting implicito. Duplicate timestamp, missing bars e simultaneous signals hanno outcome/versione documentati.
10. Acceptance distinte coprono tutte le modalità ratificate: stesso AST applicato a simboli con stato isolato; mapping completo e immutabile di regole diverse ai simboli; strategia coordinata che confronta almeno due serie mediante `close_asof(binding(...))` e legge snapshot con le primitive portfolio, solo con informazioni disponibili al timestamp decisionale. Si verifica `na` per dato stale/mancante, rifiuto statico delle primitive nei modi 1–2, binding non allow-listed e unità incompatibili. Tutte restituiscono run ripetibile e scorecard con contributi per strumento e totale portfolio.
11. Prima dell'accodamento il validatore rifiuta modalità multiple nello stesso run, mapping incompleto/duplicato in modalità 2 e qualunque input cross-strumento esposto alla modalità 1; nessun errore di binding crea un job parziale.
12. Un run è ispezionabile/esportabile con mode, hash StrategyVersion e mapping, dataset ID/revision/hash dove la licenza lo permette, timeframe/calendari, cost/fill policy, split, engine/parser/formula version, config, warnings, coverage e limiti applicati. Export rispetta gli stessi owner check e retention dei dati sorgente.
13. Eseguire o fallire un run modifica soltanto record con `evaluation_run_id` e lo stato del job; fixture confronta prima/dopo trade/fill/cash, journal, performance e rischio account reali e richiede zero variazioni. Query e aggregati conto escludono sempre `EvaluationFill`/ledger simulato.
14. Un `real_trade_observation` collegato volontariamente a una StrategyVersion resta osservazione dell'account; non può essere classificato come backtest/forward fill né aggregato con la scorecard simulata senza vista distinta e disclosure esplicita.
15. Timestamp OHLCV senza start/end semantics o timezone non possono essere normalizzati/accodati; fixture start-stamp vs end-stamp prova lo stesso istante `available_at` atteso e che una barra post-decisione non influenza il batch.
16. Fixture con due serie che chiudono allo stesso UTC `bar_end` dimostra batch atomico e snapshot pre-batch; un bar event successivo non cambia retroattivamente la decisione precedente. Chiudere sessione, holiday calendar, `expected_bar_missing` e `max_age` scaduto producono stati distinti e nessun valore zero implicito.
17. Il segnale al close crea un EvaluationFill interno solo al successivo open atteso valido. Una chiusura calendarizzata non è missing; se manca il prezzo open atteso in-session, il segnale viene scartato definitivamente con reason `expected_bar_missing`, senza fill al successivo open t2. Gap di prezzo con open presente usa il prezzo osservato e il cost model esplicito. Nessun fill retroattivo o mutazione di conti reali.
18. Fixture capitale per modalità 1/2 prova sleeves isolate, somme dei cap ≤100%, cap non trasferito tra strumenti e P&L riutilizzato soltanto entro la sleeve secondo policy versionata; modalità 3 prova budget comune e batch simultaneo senza priorità arbitraria né cassa negativa.
19. Fee entry/exit, costo esplicito zero e costo non modellato hanno output attesi distinti; fee pagata su posizione aperta entra nella curva realized/cassa solo secondo la convenzione ratificata, resta assegnata al ciclo per expectancy/PF e non aggiunge P&L mark-to-market. `unmodeled` impedisce etichetta di net comparable.
20. FX fixture congela pair direction, unit step, cash ledger in valute, conversione FX as-of e no-negative-cash. Una coppia o unit convention ambigua blocca il run; manca conversione di portfolio base → breakdown originali resta, aggregato dipendente diventa `partial`/`n/a`.
21. In modalità coordinata, `target_weight` rifiuta binding non allow-listed, duplicati, peso negativo o sopra `max_weight_i`; la somma dei pesi richiesti può superare 1 e passa al resource allocator D5. `allocated_weight`/`filled_weight` espongono la quota effettiva; la somma funded effettiva e cassa disponibile non diventano negative dopo gap/costi. Target invariati non generano turnover; modalità 1–2 rifiutano primitive cross-binding. Batch simultanee riducono/chiudono prima e allocano ingressi pro-rata senza priorità per symbol ID.
22. Un run con model type FX misti assegna esattamente un binding/engine/contract profile per strumento; fixture sintetica con funded spot, rolling margin e CFD verifica subledger/costi/collateral isolati e nessun netting/trasferimento implicito. La modalità strategica è unica per run. Aggregati si producono soltanto se valuta base, conversioni as-of, marks e denominatori sono compatibili; altrimenti metriche restano per-engine oppure `partial`/`n/a`.
23. **D5 ratificata:** per fill coordinati asincroni, la batch simultanea è allocata pro-rata; ciascun timestamp successivo ricalcola sulla cassa corrente senza riserve. La fixture verifica che non vi sia priorità per symbol ID e che il risultato sia deterministico.
24. **D4 ratificata:** una barra attesa mancante in-session salta definitivamente il segnale; weekend/festività calendarizzati non sono gap. La fixture verifica reason `expected_bar_missing` e la visibilità della copertura/stato KPI dipendente.

## Dettagli tecnici ancora da definire
- Runner image, resource envelope, deployment isolation evidence, supported calendars/timeframes and market-specific freshness values; numeric limits will be selected after benchmark and remain an activation gate.
- Binding profiles still need fully populated instrument-specific lot/tick/cost/FX conversion/contract terms; no universal market/provider defaults are assumed. Such missing values block the binding, not silently fill zero.
- Tutte e tre le modalità strategiche e una modalità per run sono ratificate. Per azioni/crypto spot e FX deliverable vale il modello funded long/flat D1 senza prestiti/leva; per rolling spot margin e FX CFD nello Strategy Lab vale G0-10: direzione long/short e target notional firmato, con margine/collateral validati separatamente. G0-11 ratifica model type FX composabili per strumento nello stesso run, con contratti e contabilità distinti. Sleeves/pool, nessun flusso esterno, batch pro-rata e ricalcolo ai timestamp distinti sono vincoli approvati e specificati nelle baseline FX/valutazione; KPI aggregati non comparabili o con input incompleti restano `partial`/`n/a`, senza netting o condivisione impliciti.
- Gestione di strumenti con contract multiplier/funding e corporate action; non abilitarli nel motore finché formula e metadata non sono definiti.
- Integrazione editor, limiti di risorse e sandbox specifici del runtime dopo prototipo/benchmark.
- Dataset OHLCV disponibili in beta: nessun feed pagato; valutare upload utente separato dai CSV delle operazioni in `MERCATI_CONTESTO_BETA.md`.
