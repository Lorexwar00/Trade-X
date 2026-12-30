/* Trade-X · Catalogo del costruttore: timeframe disponibili e descrizione breve di ogni indicatore o strategia.
 * Dati costanti, nessun accesso a rete o storage. Le descrizioni sono in italiano e corte, come richiesto da Lorenzo. */
(function () {
  'use strict';

  // Timeframe ricavati dal M1, in minuti. Tutti allineati all'UTC (il giorno D1 inizia alle 00:00 UTC).
  const TIMEFRAMES = [
    { id: 'M1',  minutes: 1,    label: 'M1 (dato di partenza)' },
    { id: 'M5',  minutes: 5,    label: 'M5' },
    { id: 'M10', minutes: 10,   label: 'M10' },
    { id: 'M15', minutes: 15,   label: 'M15' },
    { id: 'M30', minutes: 30,   label: 'M30' },
    { id: 'H1',  minutes: 60,   label: 'H1' },
    { id: 'H4',  minutes: 240,  label: 'H4' },
    { id: 'D1',  minutes: 1440, label: 'D1' }
  ];

  // Ogni voce: id, nome visibile, tipo e descrizione breve.
  const INDICATORS = [
    { id: 'sessioni', name: 'Sessioni e box',
      kind: 'Indicatore',
      description: 'Finestre di orario inserite a mano (fino a 4), ciascuna con il suo fuso e l\'ora legale. Ogni sessione disegna un box con massimo e minimo, sfumato sul grafico.' },
    { id: 'livelli', name: 'Livelli di sessione',
      kind: 'Indicatore',
      description: 'Massimo e minimo di ogni sessione. La linea resta ferma e dritta finché il prezzo non la tocca, poi si ferma.' },
    { id: 'rl', name: 'RL (livello di riferimento)',
      kind: 'Indicatore',
      description: 'Massimo e minimo di una sessione di riferimento, scelta dal menu. Di default è la Tokyo precedente alla box. Può fare da obiettivo (TP) oppure da pivot, con tre segnali: rottura, rimbalzo, sweep (bozza provvisoria).' },
    { id: 'bias', name: 'Bias H4',
      kind: 'Filtro',
      description: 'Direzione del mercato sul timeframe di bias. È rialzista dopo una chiusura sopra l\'ultimo massimo confermato (pivot 2+2), ribassista dopo una chiusura sotto l\'ultimo minimo. Con il filtro attivo si fanno long solo con bias rialzista.' },
    { id: 'pivot', name: 'Pivot 2+2',
      kind: 'Indicatore',
      description: 'Massimo o minimo locale confermato quando ci sono 2 barre più basse (o più alte) prima e 2 dopo. Si conferma solo a barre chiuse, quindi non cambia nel tempo.' },
    { id: 'sweep', name: 'Sweep della box',
      kind: 'Filtro',
      description: 'Manipolazione del massimo o minimo della box. Tipo A: la box viene rotta e recuperata nella stessa candela, con chiusura nel terzo estremo. Tipo B: il prezzo tocca la fascia vicino alla box entro 3 pip senza romperla, e conferma.' },
    { id: 'choc', name: 'Choc 1 e choc 2',
      kind: 'Filtro',
      description: 'Due rotture consecutive sulla struttura (M5 di default): prima chiusura sopra l\'ultimo pivot formato dopo lo sweep (choc 1), poi sopra il pivot formato dopo il choc 1 (choc 2).' },
    { id: 'zona', name: 'Zona 75–78,6%',
      kind: 'Filtro',
      description: 'Zona di ingresso tra il 75% e il 78,6% dell\'impulso, dal punto estremo dello sweep fino al massimo (minimo) del choc 2.' },
    { id: 'medie', name: 'Medie EMA di entrata',
      kind: 'Filtro',
      description: 'Medie esponenziali 8, 18, 50 e 200 sul M1. L\'entrata richiede chiusura sopra (sotto) tutte e quattro, dopo il tocco della zona.' },
    { id: 'rmin', name: 'R minimo per aprire',
      kind: 'Filtro',
      description: 'Distanza tra entrata e target RL divisa per la distanza tra entrata e stop. Se il risultato è sotto la soglia, il setup non apre. Vale per il ruolo TP.' },
    { id: 'tokyo_sweep', name: 'Tokyo sweep',
      kind: 'Strategia',
      description: 'Strategia su EURUSD: la box di Tokyo viene manipolata dopo la chiusura, con bias H4, sweep, due choc su M5, zona 75–78,6% e entrata M1 sulle medie. Stop al minimo (massimo) dello sweep, uscita sull\'RL o alle 22:00 di Roma.' }
  ];

  const api = { TIMEFRAMES, INDICATORS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') window.TradeXCatalogo = api;
})();
