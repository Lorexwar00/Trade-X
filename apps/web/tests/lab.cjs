/* node tests/lab.cjs da apps/web. Per usare il server di sviluppo,
 * TX_LAB_URL=http://localhost:3000/lab/index.html node tests/lab.cjs
 * Il costruttore è l'unica vista: si controllano caricamento, blocchi, nessun link al vecchio Lab,
 * e un backtest completo con un file M1 scelto dalla finestra. */
'use strict';

const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const url = new URL(
  process.env.TX_LAB_URL || pathToFileURL(path.resolve(__dirname, '../public/lab/index.html'))
);
const sizes = [
  { width: 1440, height: 960 },
  { width: 375, height: 812 },
];

// File M1 sintetico, due settimane di giorni feriali: formato time_utc,open,high,low,close,volume.
function m1Csv() {
  const lines = ['time_utc,open,high,low,close,volume'];
  let price = 1.1;
  let seed = 7;
  const rnd = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
  const start = Date.UTC(2024, 0, 8);
  for (let d = 0; d < 14; d++) {
    const day = new Date(start + d * 86400000);
    if (day.getUTCDay() === 0 || day.getUTCDay() === 6) continue;
    for (let m = 0; m < 1440; m++) {
      const t = new Date(day.getTime() + m * 60000).toISOString().slice(0, 19) + 'Z';
      const o = price;
      price = +(price + (rnd() - 0.5) * 0.0008).toFixed(5);
      const hi = +(Math.max(o, price) + rnd() * 0.0003).toFixed(5);
      const lo = +(Math.min(o, price) - rnd() * 0.0003).toFixed(5);
      lines.push([t, o.toFixed(5), hi.toFixed(5), lo.toFixed(5), price.toFixed(5), 10].join(','));
    }
  }
  return lines.join('\n') + '\n';
}

async function exercise(browser, viewport) {
  const page = await browser.newPage({ viewport, locale: 'it-IT', timezoneId: 'Europe/Rome' });
  page.setDefaultTimeout(7500);
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text());
  });
  // Il laboratorio deve poter completare l'intero percorso senza risorse esterne.
  await page.route('**/*', (route) => {
    const target = new URL(route.request().url());
    if (
      ['blob:', 'data:'].includes(target.protocol) ||
      (target.origin === url.origin && target.protocol === url.protocol)
    )
      return route.continue();
    errors.push('Connessione esterna inattesa a ' + target.origin);
    return route.abort();
  });

  const el = (selector) => page.locator(selector);
  async function checkLayout(stage) {
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => resolve())));
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert(overflow <= 0, stage + ' · Pagina più larga della finestra di ' + overflow + ' px');
    assert.deepEqual(errors, [], stage);
  }
  try {
    await page.goto(url.href);
    await el('.cmp-block').first().waitFor();
    assert.equal(await el('.cmp-block').count(), 8, 'Tokyo sweep: otto blocchi');
    assert.equal(await el('[data-act="legacy"]').count(), 0, 'Nessun link al vecchio Lab');
    await checkLayout('caricamento ' + viewport.width + ' px');

    await el('#setup button.primary').click();
    await el('#intraday-form input[type=file]').setInputFiles({
      name: 'EURUSD_M1_test.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from(m1Csv()),
    });
    await el('#intraday-form button.primary').click();
    await el('.ib-stats').waitFor();
    assert(await el('.ib-stats .stat').count() >= 4, 'Statistiche in R visibili');
    await checkLayout('backtest ' + viewport.width + ' px');
  } finally {
    await page.close();
  }
}

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.TX_CHROMIUM_PATH || undefined,
    args: ['--no-sandbox'],
  });
  try {
    for (const viewport of sizes) await exercise(browser, viewport);
    console.log('Collaudo del costruttore OK a ' + sizes.map((s) => s.width + ' px').join(' e '));
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
