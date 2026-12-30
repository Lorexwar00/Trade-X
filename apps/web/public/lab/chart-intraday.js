/* Trade-X · Grafico intraday SVG per il laboratorio: candele, box di sessione sfocate in sottofondo,
 * massimi e minimi di sessione come linee che restano attive finché il prezzo non le tocca.
 * Funzione pura: restituisce una stringa SVG, nessun accesso a rete o storage. */
(function () {
  'use strict';

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  // bars: candele { t, o, h, l, c } (t = inizio barra, ms UTC), già aggregate al timeframe scelto.
  // boxes: [{ name, startAt, endAt, high, low, color }]  (la box è disegnata dall'inizio alla fine sessione).
  // levels: [{ session, kind: 'high'|'low', price, from, touchAt|null }]  (touchAt null = ancora attivo).
  function svgIntraday(o) {
    const W = o.width || 960, H = o.height || 420, pad = { l: 56, r: 64, t: 16, b: 28 };
    const bars = o.bars || [];
    if (!bars.length) return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + W + ' ' + H + '"></svg>';
    const t0 = o.from !== undefined ? o.from : bars[0].t;
    const t1 = o.to !== undefined ? o.to : bars[bars.length - 1].t + (o.barMs || 60000);
    let lo = Infinity, hi = -Infinity;
    bars.forEach((b) => { lo = Math.min(lo, b.l); hi = Math.max(hi, b.h); });
    (o.boxes || []).forEach((b) => { lo = Math.min(lo, b.low); hi = Math.max(hi, b.high); });
    const span = hi - lo || 1;
    lo -= span * 0.04; hi += span * 0.04;
    const x = (t) => pad.l + ((t - t0) / (t1 - t0)) * (W - pad.l - pad.r);
    const y = (p) => pad.t + (1 - (p - lo) / (hi - lo)) * (H - pad.t - pad.b);
    const cw = Math.max(1, ((W - pad.l - pad.r) / Math.max(1, (t1 - t0) / (o.barMs || 60000))) * 0.7);

    // Sfondo: box di sessione sfocate (filtro gaussiano), sotto le candele.
    const boxes = (o.boxes || []).map((b) => {
      const x0 = x(Math.max(b.startAt, t0)), x1 = x(Math.min(b.endAt, t1));
      if (x1 <= x0) return '';
      return '<rect x="' + x0.toFixed(1) + '" y="' + y(b.high).toFixed(1) + '" width="' + (x1 - x0).toFixed(1) +
        '" height="' + Math.max(1, y(b.low) - y(b.high)).toFixed(1) + '" fill="' + (b.color || '#6b8fd6') +
        '" fill-opacity="0.22"><title>' + esc(b.name) + '</title></rect>';
    }).join('');

    // Candele
    const candles = bars.map((b) => {
      const up = b.c >= b.o, cx = x(b.t + (o.barMs || 60000) / 2);
      const col = up ? '#3fb27f' : '#e5534b';
      const top = y(Math.max(b.o, b.c)), bot = y(Math.min(b.o, b.c));
      return '<line x1="' + cx.toFixed(1) + '" x2="' + cx.toFixed(1) + '" y1="' + y(b.h).toFixed(1) + '" y2="' + y(b.l).toFixed(1) +
        '" stroke="' + col + '" stroke-width="1"/><rect x="' + (cx - cw / 2).toFixed(1) + '" y="' + top.toFixed(1) +
        '" width="' + cw.toFixed(1) + '" height="' + Math.max(1, bot - top).toFixed(1) + '" fill="' + col + '"/>';
    }).join('');

    // Livelli di sessione: attivi fino al tocco, poi si fermano.
    const lines = (o.levels || []).map((l) => {
      const xa = x(Math.max(l.from, t0));
      const xb = l.touchAt ? x(Math.min(l.touchAt, t1)) : W - pad.r;
      if (xb <= xa) return '';
      const col = l.kind === 'high' ? '#c9a227' : '#8b5cf6';
      return '<line x1="' + xa.toFixed(1) + '" x2="' + xb.toFixed(1) + '" y1="' + y(l.price).toFixed(1) + '" y2="' + y(l.price).toFixed(1) +
        '" stroke="' + col + '" stroke-width="1.4"' + (l.touchAt ? '' : ' stroke-dasharray="4 3"') + '><title>' +
        esc(l.session + ' ' + (l.kind === 'high' ? 'massimo' : 'minimo') + ' ' + l.price) + '</title></line>' +
        '<text x="' + (W - pad.r + 4) + '" y="' + (y(l.price) + (l.kind === 'high' ? -3 : 12)).toFixed(1) + '" font-size="11" fill="' + col + '">' +
        esc(l.session.slice(0, 3) + (l.kind === 'high' ? ' H' : ' L')) + '</text>';
    }).join('');

    // Asse dei prezzi
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => {
      const p = lo + (hi - lo) * (1 - f);
      return '<text x="' + (pad.l - 6) + '" y="' + (y(p) + 4).toFixed(1) + '" font-size="11" text-anchor="end" fill="#888">' + p.toFixed(5) + '</text>';
    }).join('');

    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="Grafico intraday">' +
      '<defs><filter id="tx-blur" x="-5%" y="-5%" width="110%" height="110%"><feGaussianBlur stdDeviation="6"/></filter></defs>' +
      '<g filter="url(#tx-blur)">' + boxes + '</g>' + candles + lines + ticks + '</svg>';
  }

  const api = { svgIntraday };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') window.TradeXChart = api;
})();
