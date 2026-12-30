export type Destination = {
  id: string;
  label: string;
  description: string;
  previewPath: string;
  status?: string;
};

export type NavigationGroup = {
  id: string;
  label: string;
  icon: string;
  destinations: Destination[];
};

export const overview: Destination = {
  id: 'app.overview',
  label: 'Panoramica',
  description: 'Una vista chiara del tuo processo di trading.',
  previewPath: '/preview',
};

export const navigation: NavigationGroup[] = [
  { id: 'overview', label: 'Panoramica', icon: '◫', destinations: [overview] },
  {
    id: 'workspace', label: 'Workspace', icon: '▦', destinations: [
      { id: 'app.workspace', label: 'Attività e appunti', description: 'Organizza il lavoro e riprendi da dove eri rimasto.', previewPath: '/preview/workspace' },
    ],
  },
  {
    id: 'markets', label: 'Mercati', icon: '⌁', destinations: [
      { id: 'market.watchlist', label: 'Watchlist', description: 'Strumenti inseriti manualmente; nessuna quotazione live in questa anteprima.', previewPath: '/preview/mercati' },
      { id: 'market.instrument', label: 'Strumenti e grafici', description: 'Grafici disponibili solo con dataset e diritti verificati.', previewPath: '/preview/mercati/strumenti', status: 'Richiede dati autorizzati' },
      { id: 'market.datasets', label: 'Dataset', description: 'Il laboratorio legge un CSV giornaliero OHLCV in memoria. Gli archivi condivisi restano in preparazione.', previewPath: '/preview/mercati/dataset', status: 'CSV locale disponibile' },
    ],
  },
  {
    id: 'context', label: 'Contesto', icon: '◎', destinations: [
      { id: 'context.inbox', label: 'Eventi e fonti', description: 'Registra manualmente eventi, fonti e ipotesi. Nessuna verifica automatica.', previewPath: '/preview/contesto' },
      { id: 'context.case', label: 'GeoCase', description: 'Il ciclo manuale e il what-if richiedono dati e verifiche non attivi qui.', previewPath: '/preview/contesto/geocase', status: 'Non disponibile' },
    ],
  },
  {
    id: 'trading', label: 'Il mio trading', icon: '▱', destinations: [
      { id: 'account.list', label: 'Conti', description: 'Gestione conti non disponibile in questa anteprima.', previewPath: '/preview/trading/conti', status: 'Non disponibile' },
      { id: 'account.operations', label: 'Operazioni', description: 'Registrazione manuale e import CSV non disponibili in questa anteprima.', previewPath: '/preview/trading/operazioni', status: 'Non disponibile' },
      { id: 'account.import', label: 'Importazioni', description: 'Anteprima e convalida import non disponibili in questa anteprima.', previewPath: '/preview/trading/importazioni', status: 'Non disponibile' },
      { id: 'journal.list', label: 'Journal', description: 'Note personali non persistenti non vengono raccolte in questa anteprima.', previewPath: '/preview/trading/journal', status: 'Non disponibile' },
    ],
  },
  {
    id: 'analysis', label: 'Analisi', icon: '↗', destinations: [
      { id: 'performance.overview', label: 'Performance', description: 'Le metriche appariranno solo con dati sufficienti e verificabili.', previewPath: '/preview/analisi/performance', status: 'In attesa dei dati' },
      { id: 'risk.overview', label: 'Rischio', description: 'Misure e soglie configurabili non sono attive in questa anteprima.', previewPath: '/preview/analisi/rischio', status: 'Non disponibile' },
      { id: 'strategy.list', label: 'Strategy Lab', description: 'Genera strategie e confronta simulazioni locali con dati sintetici o un CSV giornaliero.', previewPath: '/preview/analisi/strategie', status: 'Laboratorio disponibile' },
      { id: 'reports.list', label: 'Report', description: 'Report ed export non disponibili in questa anteprima.', previewPath: '/preview/analisi/report', status: 'Non disponibile' },
    ],
  },
];

export const settings: Destination[] = [
  { id: 'profile.preferences', label: 'Profilo', description: 'Preferenze di lingua, fuso orario e valuta non sono salvate in questa anteprima.', previewPath: '/preview/impostazioni/profilo', status: 'Non disponibile' },
  { id: 'connections.list', label: 'Connessioni', description: 'Nessun provider è configurato o collegato.', previewPath: '/preview/impostazioni/connessioni', status: 'Nessun provider' },
  { id: 'notifications.inbox', label: 'Notifiche', description: 'Notifiche non attive in questa anteprima.', previewPath: '/preview/impostazioni/notifiche', status: 'Non disponibile' },
  { id: 'privacy.export', label: 'Esporta dati', description: 'Esportazione disponibile dopo l’implementazione dei controlli di accesso e privacy.', previewPath: '/preview/impostazioni/privacy/esporta', status: 'Non disponibile' },
  { id: 'privacy.delete', label: 'Cancella dati', description: 'La cancellazione richiede un account e flussi verificati; non è attiva qui.', previewPath: '/preview/impostazioni/privacy/cancella', status: 'Non disponibile' },
];

export const destinations = [...navigation.flatMap((group) => group.destinations), ...settings];
export const previewPaths = destinations.map((destination) => destination.previewPath);

