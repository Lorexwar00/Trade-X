/* Grafico SVG interattivo. Le discontinuità interrompono sia linea sia area. */
(function () {
  'use strict';
  const date = (iso) =>
    new Date(iso + 'T12:00Z').toLocaleDateString('it-IT', {
      day: 'numeric',
      month: 'short',
      year: '2-digit',
      timeZone: 'UTC',
    });
  const fmt = (n, dec = 2) =>
    n.toLocaleString('it-IT', { minimumFractionDigits: dec, maximumFractionDigits: dec });
  function spark(values) {
    const min = Math.min(...values),
      span = Math.max(...values) - min || 1;
    return (
      '<svg class="spark" viewBox="0 0 94 32" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.7" d="' +
      values
        .map(
          (v, i) =>
            (i ? 'L' : 'M') +
            ((i * 92) / (values.length - 1)).toFixed(1) +
            ' ' +
            (29 - (26 * (v - min)) / span).toFixed(1)
        )
        .join('') +
      '"/></svg>'
    );
  }
  let observer;
  function mount(el, result, mode, currency, showBase) {
    observer?.disconnect();
    const points = result.curve,
      last = points.length - 1,
      dd = mode === 'drawdown';
    const key = dd ? 'drawdown' : mode === 'realized' ? 'realized' : 'equity';
    const base = showBase && key === 'equity';
    const ink = dd ? '#ff8b89' : '#b0f883',
      second = '#92a6ff';
    const fillMap = new Map(result.fills.map((f) => [f.date, f]));
    const all = points.flatMap((p) => (base ? [p[key], p.benchmark] : [p[key]])).filter(Number.isFinite);
    const lo = Math.min(...all),
      hi = dd ? 0 : Math.max(...all);
    const range = hi - lo || Math.max(1, hi * 0.02);
    const lower = lo - range * 0.092,
      upper = hi + range * 0.07;
    let selected = last;
    const value = (n) => (Number.isFinite(n) ? fmt(n) + (dd ? '%' : ' ' + currency) : 'n.d.');
    function draw() {
      const w = el.clientWidth,
        h = el.clientHeight;
      if (w < 150 || h < 100) return;
      const small = w < 530,
        ticks = small ? 3 : 6,
        parts = 4;
      const places = range > 10 ? 0 : range > 1 ? 1 : 2;
      const gutter = Math.max(42, Math.max(fmt(lower, places).length, fmt(upper, places).length) * 7 + 15);
      const width = w - gutter - 4,
        height = h - 42;
      const x = (i) => 5 + (width * i) / last;
      const y = (v) => 9 + ((upper - v) / (upper - lower)) * height;
      const xaxis = Array.from({ length: ticks + 1 }, (_, j) => {
        const i = Math.round((j * last) / ticks);
        return (
          '<text x="' +
          x(i) +
          '" y="' +
          (h - 5) +
          '" text-anchor="' +
          (j === 0 ? 'start' : j === ticks ? 'end' : 'middle') +
          '">' +
          date(points[i].date) +
          '</text>'
        );
      }).join('');
      const yaxis = Array.from({ length: parts + 1 }, (_, j) => {
        const n = hi - (range * j) / parts,
          yy = y(n);
        return (
          '<path d="M5 ' +
          yy +
          'H' +
          x(last) +
          '" stroke="#29313b" stroke-dasharray="3 4"/><text x="' +
          (w - 1) +
          '" y="' +
          (yy + 4) +
          '" text-anchor="end">' +
          fmt(n, places) +
          (dd ? '%' : '') +
          '</text>'
        );
      }).join('');
      function line(name, stroke, area) {
        const segments = [];
        let start = null;
        points.forEach((p, i) => {
          if (p.gapBefore || p[name] == null) start = null;
          if (p[name] == null) return;
          if (!start) {
            start = [];
            segments.push(start);
          }
          start.push([x(i).toFixed(2), y(p[name]).toFixed(2)]);
        });
        return segments
          .map((a) => {
            const path = 'M' + a.join('L'),
              foot = dd ? y(0) : height + 9;
            return (
              (area ? '<path fill="url(#area)" d="' + path + 'V' + foot + 'H' + a[0][0] + 'Z"/>' : '') +
              '<path fill="none" stroke="' +
              stroke +
              '" stroke-linejoin="round" stroke-linecap="round" stroke-width="' +
              (area ? 2.3 : 1.55) +
              '" d="' +
              path +
              '"/>'
            );
          })
          .join('');
      }
      const pins = points
        .map((p, i) => {
          if (p.gapBefore)
            return '<path stroke="#e9b86d" stroke-dasharray="2 4" d="M' + x(i) + ' 8V' + (height + 9) + '"/>';
          const f = fillMap.get(p.date);
          if (!f || dd || fillMap.size > 55) return '';
          return (
            '<circle cx="' +
            x(i) +
            '" cy="' +
            y(p[key]) +
            '" r="4.3" stroke="#10151c" stroke-width="2" fill="' +
            (f.side === 'buy' ? ink : '#ff948f') +
            '"/>'
          );
        })
        .join('');
      el.innerHTML =
        '<svg width="' +
        w +
        '" height="' +
        h +
        '" aria-hidden="true"><defs><linearGradient id="area" x1="0" x2="0" y1="0" y2="1"><stop stop-color="' +
        ink +
        '" stop-opacity=".24"/><stop offset="1" stop-color="' +
        ink +
        '" stop-opacity=".012"/></linearGradient></defs>' +
        yaxis +
        xaxis +
        (base ? line('benchmark', second, false) : '') +
        line(key, ink, true) +
        pins +
        '<g class="cursor" visibility="hidden"><path stroke="#a9b5c5" stroke-dasharray="3 4" d="M0 5V' +
        (height + 9) +
        '"/><circle fill="' +
        ink +
        '" stroke="#0f1218" stroke-width="2" r="5"/></g></svg><div class="tip" hidden></div>';
      const tip = el.querySelector('.tip'),
        marker = el.querySelector('.cursor');
      function inspect(i, visible = true) {
        selected = Math.min(last, Math.max(0, i));
        const p = points[selected],
          f = fillMap.get(p.date),
          left = x(selected);
        marker.setAttribute('transform', 'translate(' + left + ',0)');
        marker.setAttribute('visibility', visible ? 'visible' : 'hidden');
        marker.querySelector('circle').setAttribute('cy', y(p[key] ?? 0));
        tip.hidden = !visible;
        tip.innerHTML =
          '<b>' +
          date(p.date) +
          '</b><br>' +
          (dd ? 'Drawdown' : mode === 'realized' ? 'Realizzato' : 'Strategia') +
          ' · ' +
          value(p[key]) +
          (base ? '<br>Passivo · ' + value(p.benchmark) : '') +
          (f ? '<br>' + (f.side === 'buy' ? 'Ingresso' : 'Uscita') + ' · ' + fmt(f.price, 4) : '') +
          (p.gapBefore ? '<br>Interruzione dei dati' : '');
        tip.style.left =
          Math.max(0, Math.min(w - tip.offsetWidth, left > w / 2 ? left - tip.offsetWidth - 12 : left + 12)) +
          'px';
        el.setAttribute('aria-valuenow', selected);
        el.setAttribute('aria-valuetext', tip.innerText);
      }
      el.setAttribute('aria-valuemax', last);
      el.onpointermove = (e) =>
        inspect(Math.round(((e.clientX - el.getBoundingClientRect().left - 5) / width) * last));
      el.onpointerdown = el.onpointermove;
      el.onpointerleave = () => inspect(selected, false);
      el.onblur = el.onpointerleave;
      el.onfocus = () => inspect(selected);
      el.onkeydown = (e) => {
        const to = {
          ArrowLeft: selected - 1,
          ArrowRight: selected + 1,
          Home: 0,
          End: last,
          PageDown: selected + 10,
          PageUp: selected - 10,
        };
        if (Object.hasOwn(to, e.key)) {
          e.preventDefault();
          inspect(to[e.key]);
        }
      };
      inspect(selected, false);
    }
    observer = new ResizeObserver(draw);
    observer.observe(el);
    draw();
  }
  globalThis.TXPlot = { mount, spark, clear: () => observer?.disconnect() };
})();
