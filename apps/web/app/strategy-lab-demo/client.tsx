'use client';

import { useState, type FormEvent } from 'react';

const markets = [
  { mic: 'XNAS', name: 'USA', currency: 'USD', timezone: 'America/New_York' },
  { mic: 'XMIL', name: 'Italia', currency: 'EUR', timezone: 'Europe/Rome' },
  { mic: 'XETR', name: 'Germania', currency: 'EUR', timezone: 'Europe/Berlin' },
  { mic: 'XHKG', name: 'Hong Kong', currency: 'HKD', timezone: 'Asia/Hong_Kong' },
  { mic: 'XSHG', name: 'Cina continentale · Shanghai', currency: 'CNY', timezone: 'Asia/Shanghai' },
  { mic: 'XSHE', name: 'Cina continentale · Shenzhen', currency: 'CNY', timezone: 'Asia/Shanghai' },
] as const;

const rules = [
  { id: 'breakout_20_closes', label: 'Breakout 20 chiusure', example: { lookback: 20 } },
  { id: 'bull_flag', label: 'Bull flag', example: { impulse_bars: 4, flag_bars: 3 } },
  { id: 'ma20_reclaim', label: 'Reclaim MA20', example: { period: 20 } },
  { id: 'rsi_bounce', label: 'RSI bounce', example: { period: 14, oversold: 30 } },
  { id: 'orb', label: 'Opening range breakout', example: { range_minutes: 15, bar_minutes: 5 } },
] as const;

type RuleId = (typeof rules)[number]['id'];
type Scalar = string | number | boolean | null;

type DemoVersion = Readonly<{
  id: string;
  name: string;
  mic: string;
  symbol: string;
  ruleId: RuleId;
  parameters: Record<string, Scalar>;
}>;

function isParameterObject(value: unknown): value is Record<string, Scalar> {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return false;
  return Object.values(value).every((item) => (
    item === null ||
    typeof item === 'string' ||
    typeof item === 'boolean' ||
    (typeof item === 'number' && Number.isFinite(item))
  ));
}

function ruleLabel(id: RuleId) {
  return rules.find((rule) => rule.id === id)?.label ?? id;
}

export default function StrategyLabDemoClient() {
  const [name, setName] = useState('Strategia demo sintetica');
  const [mic, setMic] = useState<(typeof markets)[number]['mic']>('XNAS');
  const [symbol, setSymbol] = useState('SYN-US-01');
  const [ruleId, setRuleId] = useState<RuleId>('breakout_20_closes');
  const [parametersText, setParametersText] = useState('{\n  "lookback": 20\n}');
  const [versions, setVersions] = useState<DemoVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [message, setMessage] = useState('');

  function onRuleChange(nextRule: RuleId) {
    const rule = rules.find((item) => item.id === nextRule);
    setRuleId(nextRule);
    setParametersText(JSON.stringify(rule?.example ?? {}, null, 2));
    setMessage('');
  }

  function createVersion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    let parsed: unknown;
    try {
      parsed = JSON.parse(parametersText);
    } catch {
      setMessage('Parametri non validi: inserisci un oggetto JSON.');
      return;
    }

    if (!isParameterObject(parsed)) {
      setMessage('Inserisci un oggetto JSON piatto con valori semplici.');
      return;
    }
    if (!name.trim() || !symbol.trim()) {
      setMessage('Nome strategia e strumento sono obbligatori.');
      return;
    }

    const versionNumber = versions.length + 1;
    const version: DemoVersion = Object.freeze({
      id: 'demo-v' + versionNumber,
      name: name.trim(),
      mic,
      symbol: symbol.trim(),
      ruleId,
      parameters: Object.freeze({ ...parsed }),
    });

    setVersions((current) => [...current, version]);
    setMessage('Creata ' + version.id + ' solo nella memoria di questa pagina.');
  }

  const selectedMarket = markets.find((market) => market.mic === mic);

  return (
    <main className="tx-demo" id="demo-main">
      <a className="tx-demo-skip" href="#demo-main-content">Salta al contenuto della demo</a>

      <header className="tx-demo-header">
        <p className="tx-demo-kicker">TRADE-X · LABORATORIO LOCALE</p>
        <h1>Strategy Lab — demo UX</h1>
        <p>
          Questa schermata mostra flussi d’interfaccia con sole fixture sintetiche.
          Non collega il core Python, non legge o salva dati e non invia richieste API.
        </p>
        <div className="tx-demo-banner" role="note" id="demo-local-limits">
          <strong>Demo locale, non un backtest.</strong>
          <span>
            Mercati e strumenti sono sintetici e non verificati. Non sono mostrati
            prezzi, rendimenti, KPI o risultati finanziari.
          </span>
        </div>
      </header>

      <nav className="tx-demo-nav" aria-label="Sezioni della demo Strategy Lab">
        <a href="#configurazione">Configurazione</a>
        <a href="#versioni">Versioni</a>
        <a href="#backtest">Backtest</a>
        <a href="#forward">Forward test</a>
        <a href="#contesto">Contesto e news</a>
      </nav>

      <div className="tx-demo-layout" id="demo-main-content" tabIndex={-1}>
        <section className="tx-demo-card" id="configurazione" aria-labelledby="config-title">
          <div className="tx-demo-card-heading">
            <div>
              <p className="tx-demo-kicker">01 · CONFIGURAZIONE</p>
              <h2 id="config-title">Crea una versione demo</h2>
            </div>
            <span className="tx-demo-status">Solo memoria locale</span>
          </div>

          <form onSubmit={createVersion} aria-describedby="demo-local-limits">
            <label htmlFor="strategy-name">Nome strategia</label>
            <input
              id="strategy-name"
              name="strategy-name"
              value={name}
              maxLength={100}
              onChange={(event) => setName(event.currentTarget.value)}
              autoComplete="off"
            />

            <label htmlFor="market">Mercato fixture</label>
            <select
              id="market"
              name="market"
              value={mic}
              onChange={(event) => setMic(event.currentTarget.value as typeof mic)}
            >
              {markets.map((market) => (
                <option key={market.mic} value={market.mic}>
                  {market.name} · {market.mic} · fixture sintetica
                </option>
              ))}
            </select>

            {selectedMarket && (
              <p className="tx-demo-help">
                {selectedMarket.currency} · {selectedMarket.timezone} ·
                sessioni, tick, lotti e festività non verificati
              </p>
            )}

            <label htmlFor="symbol">Identificatore strumento sintetico</label>
            <input
              id="symbol"
              name="symbol"
              value={symbol}
              maxLength={32}
              onChange={(event) => setSymbol(event.currentTarget.value)}
              autoComplete="off"
              aria-describedby="symbol-help"
            />
            <p className="tx-demo-help" id="symbol-help">
              Usa un identificatore di fixture, non un ticker reale.
            </p>

            <label htmlFor="rule">Regola</label>
            <select
              id="rule"
              name="rule"
              value={ruleId}
              onChange={(event) => onRuleChange(event.currentTarget.value as RuleId)}
            >
              {rules.map((rule) => (
                <option key={rule.id} value={rule.id}>{rule.label}</option>
              ))}
            </select>

            <label htmlFor="parameters">Parametri JSON</label>
            <textarea
              id="parameters"
              name="parameters"
              rows={5}
              spellCheck={false}
              value={parametersText}
              onChange={(event) => setParametersText(event.currentTarget.value)}
              aria-describedby="parameters-help"
            />
            <p className="tx-demo-help" id="parameters-help">
              Esempio sintattico per la demo, non una soglia consigliata.
              La schermata valida soltanto JSON piatto; non esegue la regola.
            </p>

            <div className="tx-demo-form-actions">
              <button type="submit">Crea versione demo</button>
              <span className="tx-demo-help">Le versioni create non persistono.</span>
            </div>

            <p className="tx-demo-live" role="status" aria-live="polite">
              {message}
            </p>
          </form>
        </section>

        <section className="tx-demo-card" id="versioni" aria-labelledby="versions-title">
          <div className="tx-demo-card-heading">
            <div>
              <p className="tx-demo-kicker">02 · REGISTRO LOCALE</p>
              <h2 id="versions-title">Versioni demo</h2>
            </div>
            <span className="tx-demo-status">{versions.length} create in questa pagina</span>
          </div>

          {versions.length === 0 ? (
            <p className="tx-demo-empty">
              Nessuna versione demo ancora creata. Le versioni appariranno qui dopo
              la validazione della configurazione.
            </p>
          ) : (
            <ol className="tx-demo-version-list">
              {versions.map((version) => {
                const selected = selectedVersionId === version.id;
                return (
                  <li className="tx-demo-version" key={version.id}>
                    <div className="tx-demo-version-heading">
                      <h3>{version.id}: {version.name}</h3>
                      {selected && <span className="tx-demo-status">Selezionata nella demo</span>}
                    </div>
                    <dl>
                      <div><dt>Mercato</dt><dd>{version.mic} · sintetico</dd></div>
                      <div><dt>Strumento</dt><dd>{version.symbol} · sintetico</dd></div>
                      <div><dt>Regola</dt><dd>{ruleLabel(version.ruleId)}</dd></div>
                      <div>
                        <dt>Parametri</dt>
                        <dd><code>{JSON.stringify(version.parameters)}</code></dd>
                      </div>
                    </dl>
                    <button
                      type="button"
                      className="tx-demo-secondary"
                      aria-pressed={selected}
                      onClick={() => setSelectedVersionId(selected ? null : version.id)}
                    >
                      {selected ? 'Rimuovi selezione demo' : 'Seleziona nella demo'}
                    </button>
                  </li>
                );
              })}
            </ol>
          )}

          <p className="tx-demo-help">
            La selezione è solo stato temporaneo della UI; non promuove una versione
            nel registro del prodotto e non avvia forward test.
          </p>
        </section>

        <section className="tx-demo-card tx-demo-unavailable" id="backtest" aria-labelledby="backtest-title">
          <p className="tx-demo-kicker">03 · ESECUZIONE</p>
          <h2 id="backtest-title">Backtest non disponibile</h2>
          <p>
            Questa demo non invoca il core Python, non legge un dataset e non calcola
            risultati. Nessun punteggio o rendimento di esempio viene mostrato.
          </p>
          <button type="button" disabled aria-describedby="backtest-reason">
            Avvia backtest
          </button>
          <p className="tx-demo-help" id="backtest-reason">
            Richiede integrazione autenticata, dataset autorizzato e runner verificato.
          </p>
        </section>

        <section className="tx-demo-card tx-demo-unavailable" id="forward" aria-labelledby="forward-title">
          <p className="tx-demo-kicker">04 · MONITORAGGIO</p>
          <h2 id="forward-title">Forward test non disponibile</h2>
          <p>
            Nessun job, ledger o dato continuo viene creato. La selezione di una
            versione qui sopra non equivale a una versione attiva nel prodotto.
          </p>
          <button type="button" disabled aria-describedby="forward-reason">
            Avvia forward test
          </button>
          <p className="tx-demo-help" id="forward-reason">
            Richiede servizio autenticato, storage, dati con diritti verificati e worker.
          </p>
        </section>

        <section className="tx-demo-card tx-demo-unavailable" id="contesto" aria-labelledby="context-title">
          <p className="tx-demo-kicker">05 · CONTESTO</p>
          <h2 id="context-title">Contesto e news non disponibili</h2>
          <p>
            La demo non carica feed, articoli o fonti esterne e non inventa eventi
            sintetici da presentare come notizie.
          </p>
          <div className="tx-demo-empty" role="status">
            Nessuna fonte collegata. Ingestione, timestamp e deduplica non sono implementati qui.
          </div>
        </section>
      </div>

      <footer className="tx-demo-footer">
        <p>
          Limiti: sviluppo locale Next.js; stato perso ricaricando la pagina; nessuna
          API, account, database, provider, feed o collegamento al core Python.
        </p>
      </footer>
    </main>
  );
}
