/* node tests/lab.cjs da apps/web. Per usare il server di sviluppo,
 * TX_LAB_URL=http://localhost:3000/lab/index.html node tests/lab.cjs */
'use strict';

const { chromium } = require('playwright');
const { readFile } = require('node:fs/promises');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { demo, csv } = require('../public/lab/data.js');

const url = new URL(
  process.env.TX_LAB_URL || pathToFileURL(path.resolve(__dirname, '../public/lab/index.html'))
);
const sizes = [
  { width: 1440, height: 960 },
  { width: 375, height: 812 },
];

async function exercise(browser, viewport) {
  const page = await browser.newPage({ viewport, locale: 'it-IT', timezoneId: 'Europe/Rome' });
  page.setDefaultTimeout(7500);
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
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
  const act = (name) =>
    el('[data-act="' + name + '"]:visible')
      .first()
      .click();
  const submit = (selector) => el(selector + ' button.primary').click();
  const waitChart = async (sessions) => {
    await el('#plot[aria-valuemax="' + (sessions - 1) + '"] svg').waitFor();
    assert.equal(await el('.stats .stat').count(), 4);
  };
  async function checkLayout(stage) {
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => resolve())));
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert(overflow <= 0, stage + ' · Pagina più larga della finestra di ' + overflow + ' px');
    assert.deepEqual(errors, [], stage);
  }
  async function inspectChart() {
    const chart = el('#plot');
    await chart.hover();
    await chart.locator('.tip').waitFor();
    const before = +(await chart.getAttribute('aria-valuenow'));
    const text = await chart.getAttribute('aria-valuetext');
    assert(before > 0 && before < 349 && text);
    await chart.press('ArrowRight');
    assert.equal(+(await chart.getAttribute('aria-valuenow')), before + 1);
    assert.notEqual(await chart.getAttribute('aria-valuetext'), text);
    await chart.press('ArrowLeft');
    assert.equal(await chart.getAttribute('aria-valuetext'), text);
    await chart.press('End');
    assert.equal(await chart.getAttribute('aria-valuenow'), '349');
    await chart.press('Home');
    assert.equal(await chart.getAttribute('aria-valuenow'), '0');
  }
  try {
    await page.goto(url.href);
    // Il costruttore è la vista principale: il percorso giornaliero si apre dal link dedicato.
    await page.locator('[data-act="legacy"]').click();
    await waitChart(350);
    await checkLayout('Laboratorio');
    assert(await page.evaluate(async () => {
      await document.fonts.ready;
      return document.fonts.check('16px Inter');
    }), 'Il carattere del laboratorio deve essere disponibile anche offline.');
    await inspectChart();
    const initial = await el('.stats').innerText();
    await el('[data-tab="metrics"]').click();
    assert.match(await el('.facts').innerText(), /Utile realizzato netto/);
    await el('[data-tab="stress"]').click();
    assert.equal(await el('.records tbody tr').count(), 3);
    const stress = await el('.records tbody tr td:nth-child(3)').allInnerTexts();
    assert(new Set(stress).size === 3, 'Lo stress deve riflettere i diversi costi');
    await el('[data-view="drawdown"]').click();
    await el('[data-view="realized"]').click();
    await checkLayout('Realizzato e stress');
    await el('[data-view="equity"]').click();
    await el('[data-tab="ledger"]').click();
    const ledgerFile = page.waitForEvent('download');
    await act('ledger');
    const ledger = await readFile(await (await ledgerFile).path(), 'utf8');
    assert.match(ledger, /segnale,esecuzione,lato/);
    assert.match(ledger, /,uscita,/);
    await el('#dataset').selectOption('shock');
    await page.waitForFunction(() => document.querySelector('#dataset')?.value === 'shock');
    await el('select[name=kind]').selectOption('rsi');
    await el('#params [name=period]').fill('16');
    await submit('#setup');
    await waitChart(350);
    assert.equal(await el('#dataset').inputValue(), 'shock');
    assert.match(await el('.figure h2').innerText(), /RSI 16/);
    const afterRun = await el('.stats').innerText();
    assert.notEqual(afterRun, initial);

    await act('script');
    const script = el('#modal textarea');
    assert.match(await script.inputValue(), /strategy "RSI"/);
    await script.fill('strategy "RSI" {');
    await submit('#rules-form');
    await el('#dialog-error').waitFor();
    assert.match(await el('#dialog-error').innerText(), /Riga 1/);
    await checkLayout('Editor regole');
    await act('close');
    assert.equal(await el('.stats').innerText(), afterRun);
    await act('script');
    const changed = (await script.inputValue()).replace('= 16 range', '= 17 range');
    await script.fill(changed);
    await submit('#rules-form');
    await waitChart(350);
    assert.equal(await el('#params [name=period]').inputValue(), '17');

    await act('generate');
    const variants = el('#variants tbody tr');
    await variants.nth(23).waitFor();
    assert.equal(await variants.count(), 24);
    await checkLayout('Confronto');
    const allFile = page.waitForEvent('download');
    await act('grid-csv');
    const all = await readFile(await (await allFile).path(), 'utf8');
    assert.equal(all.trim().split('\n').length, 25);
    assert.match(all, /serie_sha256/);
    assert.match(all, /2025-05-09/);
    assert(!all.includes('2025-12-05'));
    const rule = await variants.first().locator('td b').first().textContent();
    await variants.first().locator('[data-pick]').click();
    await waitChart(350);
    assert.equal(await el('.figure h2').textContent(), rule);
    const picked = await el('.stats').innerText();
    await act('verify');
    await act('reveal');
    await waitChart(150);
    await checkLayout('Verifica storica');
    await act('back');
    await waitChart(350);
    assert.equal(await el('.stats').innerText(), picked);
    assert.match(await el('.split').innerText(), /già consultata/);

    const name = 'Prova ' + viewport.width;
    await act('save');
    await el('#save-version input[name=name]').fill(name);
    await submit('#save-version');
    await el('#modal').waitFor({ state: 'hidden' });
    await page.reload();
    await page.locator('[data-act="legacy"]').click();
    await waitChart(350);
    await act('archive');
    await checkLayout('Archivio');
    assert.equal(await el('.audit').count(), 0, 'Ogni serie ha la sua traccia di consultazione');
    await el('[data-load]').first().click();
    await waitChart(350);
    assert.equal(await el('.figure h2').innerText(), name);
    assert.equal(await el('#dataset').inputValue(), 'shock');
    assert.equal(await el('.stats').innerText(), picked);
    assert.match(await el('.split').innerText(), /già consultata/);

    const downloaded = page.waitForEvent('download');
    await act('export');
    const report = JSON.parse(await readFile(await (await downloaded).path(), 'utf8'));
    assert.equal(report.dataset, 'shock');
    assert.equal(report.curve.length, 350);
    assert.equal(report.previouslyViewed, true);
    assert.equal(report.name, name);
    assert.equal(report.section, 'train');

    await act('archive');
    await el('.audit summary').click();
    assert.equal(await el('.audit tbody tr').count(), 1);
    await act('import');
    await el('#read-json input').setInputFiles({
      name: 'prova.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(report)),
    });
    await submit('#read-json');
    await waitChart(350);
    assert.equal(await el('.stats').innerText(), picked);
    await el('#top [data-act=data]').click();
    const upload = async (text) => {
      await el('#csv-form input[type=file]').setInputFiles({
        name: 'serie-locale.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from(text),
      });
      await submit('#csv-form');
    };
    await checkLayout('Dati');
    await upload('date,open,high,low,close,volume\n2024-01-08,4,1,1,3,200');
    await el('#inline-error')
      .filter({ hasText: /minimo e massimo/ })
      .waitFor();
    await upload(csv(demo('range').slice(0, 400)));
    await waitChart(280);
    assert.equal(await el('#dataset').inputValue(), 'csv');
    assert.match(await el('#footer').innerText(), /CSV locale.*400 sedute/);
    await checkLayout('CSV importato');
    console.log('OK · ' + viewport.width + ' px · grafico, regole, 24 varianti, verifica, archivio e CSV');
  } catch (err) {
    if (errors.length) console.error(errors);
    throw err;
  } finally {
    await page.close();
  }
}

(async () => {
  // TX_CHROMIUM_PATH permette di usare un browser già installato, senza scaricarne uno nuovo.
  const browser = await chromium.launch(
    process.env.TX_CHROMIUM_PATH ? { executablePath: process.env.TX_CHROMIUM_PATH } : {}
  );
  try {
    for (const viewport of sizes) await exercise(browser, viewport);
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
