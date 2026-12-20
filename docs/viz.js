/* viz.js — tiny dependency-free SVG chart kit for the portfolio dashboards.
 * Every chart: responsive width, hover tooltip, legend for >= 2 series,
 * and a collapsible "View data table" for accessibility.
 *
 * API (all return nothing; call again to re-render after a filter change):
 *   Viz.kpis(el, [{label, value, sub, tone:'good'|'bad'|undefined, hero:bool}])
 *   Viz.hbar(el, {data:[{label, value, color?}], fmt, ref:{value,label}?, color?})
 *   Viz.columns(el, {data:[{label, value}], fmt, color?, ref?})
 *   Viz.line(el, {labels:[...], series:[{name, values, color?}], fmt, ref?, area?:bool, yMin?})
 *   Viz.stacked(el, {labels:[...], series:[{name, values, color?}], fmt, percent?:bool})
 *   Viz.segbar(el, {parts:[{name, value, color?}], fmt})
 *   Viz.table(el, {columns:[{key,label,fmt?}], rows:[...]})
 *   Viz.fmt.money / money0 / compactMoney / pct / pct0 / num / days
 */
(function () {
  const SERIES = ['--series-1','--series-2','--series-3','--series-4','--series-5','--series-6','--series-7','--series-8'];
  const DARK_INK = new Set(['--series-4', '--warning']);
  const css = (v) => v.startsWith('--') ? `var(${v})` : v;
  const NS = 'http://www.w3.org/2000/svg';
  const charts = [];

  const fmt = {
    num: (v) => Math.round(v).toLocaleString('en-US'),
    num1: (v) => v.toLocaleString('en-US', { maximumFractionDigits: 1, minimumFractionDigits: 1 }),
    money: (v) => '$' + v.toLocaleString('en-US', { maximumFractionDigits: 0 }),
    money2: (v) => '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    compactMoney: (v) => {
      const a = Math.abs(v), s = v < 0 ? '-' : '';
      if (a >= 1e6) return s + '$' + (a / 1e6).toFixed(a >= 1e7 ? 1 : 2).replace(/\.0+$/, '') + 'M';
      if (a >= 1e3) return s + '$' + (a / 1e3).toFixed(a >= 1e5 ? 0 : 1).replace(/\.0$/, '') + 'K';
      return s + '$' + Math.round(a);
    },
    compact: (v) => {
      const a = Math.abs(v);
      if (a >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, '') + 'M';
      if (a >= 1e4) return Math.round(v / 1e3) + 'K';
      return Math.round(v).toLocaleString('en-US');
    },
    pct: (v) => (v * 100).toFixed(1) + '%',
    pct0: (v) => Math.round(v * 100) + '%',
    days: (v) => v.toFixed(1) + ' days',
  };

  // ---------- helpers ----------
  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function h(tag, attrs, parent, html) {
    const n = document.createElement(tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (html != null) n.innerHTML = html;
    if (parent) parent.appendChild(n);
    return n;
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / p;
    const step = n <= 1 ? 1 : n <= 1.2 ? 1.2 : n <= 1.5 ? 1.5 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 3 ? 3 : n <= 4 ? 4 : n <= 5 ? 5 : n <= 6 ? 6 : n <= 8 ? 8 : 10;
    return step * p;
  }
  function ticks(max, count) {
    // Local fix: pick a tick count whose step is a round number (1/2/5 x 10^k) so axes do not
    // show labels like 8% / 15% / 23% or 625 / 1,875.
    const nice = (st) => { const p = Math.pow(10, Math.floor(Math.log10(st))); const n = +(st / p).toFixed(6); return n === 1 || n === 2 || n === 5 || n === 10; };
    for (const k of [count, 5, 3, 6, 2]) { if (max > 0 && nice(max / k)) { count = k; break; } }
    const out = [];
    for (let i = 0; i <= count; i++) out.push((max / count) * i);
    return out;
  }
  function tickFmt(f) {
    if (f === fmt.money || f === fmt.money2 || f === fmt.compactMoney) return fmt.compactMoney;
    if (f === fmt.num) return fmt.compact;
    if (f === fmt.pct) return fmt.pct0;
    if (f === fmt.days) return (v) => Math.round(v) + 'd';
    return f;
  }
  function colorOf(i, c) { return c ? css(c) : css(SERIES[i % SERIES.length]); }
  function textWidth(s, size) { return String(s).length * (size || 12) * 0.58; }

  // tooltip
  let tip;
  function tooltip() {
    if (!tip) tip = h('div', { class: 'tooltip', role: 'status' }, document.body);
    return tip;
  }
  function showTip(evt, title, rows) {
    const t = tooltip();
    t.innerHTML = `<div class="tt-title">${esc(title)}</div>` + rows.map((r) =>
      `<div class="tt-row"><span>${r.color ? `<i style="background:${r.color}"></i>` : ''}${esc(r.name)}</span><b>${esc(r.value)}</b></div>`).join('');
    const pad = 14, w = t.offsetWidth || 180, hgt = t.offsetHeight || 60;
    let x = evt.clientX + pad, y = evt.clientY + pad;
    if (x + w > window.innerWidth - 8) x = evt.clientX - w - pad;
    if (y + hgt > window.innerHeight - 8) y = evt.clientY - hgt - pad;
    t.style.left = x + 'px'; t.style.top = y + 'px'; t.style.opacity = 1;
  }
  function hideTip() { if (tip) tip.style.opacity = 0; }

  function frame(container) {
    container.innerHTML = '';
    const chart = h('div', { class: 'chart' }, container);
    return chart;
  }
  function legend(container, series) {
    if (series.length < 2) return;
    const lg = h('div', { class: 'legend' }, container);
    series.forEach((s, i) => h('span', {}, lg, `<i style="background:${colorOf(i, s.color)}"></i>${esc(s.name)}`));
  }
  function dataTable(container, columns, rows) {
    const d = h('details', {}, container);
    h('summary', {}, d, 'View data table');
    const t = h('table', { class: 'data' }, d);
    t.innerHTML = '<thead><tr>' + columns.map((c) => `<th>${esc(c)}</th>`).join('') + '</tr></thead><tbody>' +
      rows.map((r) => '<tr>' + r.map((v) => `<td>${esc(v)}</td>`).join('') + '</tr>').join('') + '</tbody>';
  }
  function register(container, fn, opts) {
    const existing = charts.find((c) => c.container === container);
    if (existing) { existing.fn = fn; existing.opts = opts; } else charts.push({ container, fn, opts });
  }
  // Bar path: square at the baseline, 4px rounded data end.
  function hbarPath(x0, y, w, hgt, r) {
    r = Math.min(r, hgt / 2, w);
    if (w <= 0) return '';
    return `M${x0},${y}H${x0 + w - r}Q${x0 + w},${y} ${x0 + w},${y + r}V${y + hgt - r}Q${x0 + w},${y + hgt} ${x0 + w - r},${y + hgt}H${x0}Z`;
  }
  function colPath(x, y0, w, hgt, r) {
    r = Math.min(r, w / 2, hgt);
    if (hgt <= 0) return '';
    const top = y0 - hgt;
    return `M${x},${y0}V${top + r}Q${x},${top} ${x + r},${top}H${x + w - r}Q${x + w},${top} ${x + w},${top + r}V${y0}Z`;
  }

  // ---------- KPI tiles ----------
  function kpis(container, items) {
    container.innerHTML = '';
    container.classList.add('kpis');
    items.forEach((k) => {
      const d = h('div', { class: 'kpi' + (k.hero ? ' hero' : '') }, container);
      h('div', { class: 'label' }, d, esc(k.label));
      h('div', { class: 'value' }, d, esc(k.value));
      if (k.sub) h('div', { class: 'sub' + (k.tone ? ' ' + k.tone : '') }, d, esc(k.sub));
    });
  }

  // ---------- horizontal bars ----------
  function hbar(container, o) {
    register(container, hbar, o);
    const chart = frame(container);
    const f = o.fmt || fmt.num;
    const data = o.data;
    const W = chart.clientWidth || 520;
    const labelW = Math.min(190, Math.max(...data.map((d) => textWidth(d.label, 12))) + 12);
    const valueW = Math.max(...data.map((d) => textWidth(f(d.value), 12))) + 10;
    const row = 30, barH = Math.min(20, o.barHeight || 20), top = 6, bottom = 22;
    const H = top + data.length * row + bottom;
    const plotW = Math.max(60, W - labelW - valueW);
    const maxV = niceMax(Math.max(o.ref ? o.ref.value : 0, ...data.map((d) => d.value)));
    const x = (v) => labelW + (v / maxV) * plotW;
    const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': o.title || 'bar chart' }, chart);
    const tk = ticks(maxV, 4), tf = tickFmt(f);
    tk.forEach((t) => {
      el('line', { x1: x(t), x2: x(t), y1: top, y2: H - bottom, class: t === 0 ? 'baseline' : 'gridline' }, svg);
      el('text', { x: x(t), y: H - 6, 'text-anchor': 'middle', class: 'axis-text' }, svg).textContent = tf(t);
    });
    const valueLabels = [];
    data.forEach((d, i) => {
      const y = top + i * row + (row - barH) / 2;
      el('text', { x: labelW - 10, y: y + barH / 2 + 4, 'text-anchor': 'end', class: 'axis-text', style: 'fill:var(--text-primary)' }, svg).textContent = d.label;
      const p = el('path', { d: hbarPath(x(0), y, x(d.value) - x(0), barH, 4), fill: d.color ? css(d.color) : colorOf(0, o.color) }, svg);
      valueLabels.push(el('text', { x: x(d.value) + 6, y: y + barH / 2 + 4, class: 'label-text' }, svg));
      valueLabels[valueLabels.length - 1].textContent = f(d.value);
      const hit = el('rect', { x: 0, y: top + i * row, width: W, height: row, class: 'hit' }, svg);
      hit.addEventListener('mousemove', (e) => { p.setAttribute('opacity', 0.85); showTip(e, d.label, (d.tip || [{ name: o.valueLabel || 'Value', value: f(d.value) }])); });
      hit.addEventListener('mouseleave', () => { p.removeAttribute('opacity'); hideTip(); });
    });
    if (o.ref) {
      el('line', { x1: x(o.ref.value), x2: x(o.ref.value), y1: top - 2, y2: H - bottom, class: 'refline' }, svg);
      // local fix (healthcare-revenue-cycle-analysis): ref.label === '' hides the in-plot label (it can collide with the last bar's value)
      if (o.ref.label !== '') el('text', { x: x(o.ref.value) + 4, y: H - bottom - 4, class: 'axis-text' }, svg).textContent = `${o.ref.label} ${f(o.ref.value)}`;
      valueLabels.forEach((n) => svg.appendChild(n));  // local fix: value labels (with halo) sit above the ref line
    }
    dataTable(container, [o.labelHeader || 'Category', o.valueLabel || 'Value'], data.map((d) => [d.label, f(d.value)]));
  }

  // ---------- vertical columns ----------
  function columns(container, o) {
    register(container, columns, o);
    const chart = frame(container);
    const f = o.fmt || fmt.num;
    const data = o.data;
    const W = chart.clientWidth || 520, H = o.height || 240;
    const left = 48, right = 8, top = 22, bottom = 26;
    const plotW = W - left - right, plotH = H - top - bottom;
    const maxV = niceMax(Math.max(o.ref ? o.ref.value : 0, ...data.map((d) => d.value)));
    const band = plotW / data.length, bw = Math.min(24, band * 0.62);
    const y = (v) => top + plotH - (v / maxV) * plotH;
    const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img' }, chart);
    const tf = tickFmt(f);
    ticks(maxV, 4).forEach((t) => {
      el('line', { x1: left, x2: W - right, y1: y(t), y2: y(t), class: t === 0 ? 'baseline' : 'gridline' }, svg);
      el('text', { x: left - 8, y: y(t) + 4, 'text-anchor': 'end', class: 'axis-text' }, svg).textContent = tf(t);
    });
    const every = Math.ceil(data.length / Math.max(1, Math.floor(plotW / 46)));
    const maxI = data.reduce((m, d, i) => (d.value > data[m].value ? i : m), 0);
    data.forEach((d, i) => {
      const cx = left + band * i + band / 2;
      const p = el('path', { d: colPath(cx - bw / 2, y(0), bw, y(0) - y(d.value), 4), fill: d.color ? css(d.color) : colorOf(0, o.color) }, svg);
      if (i % every === 0) el('text', { x: cx, y: H - 8, 'text-anchor': 'middle', class: 'axis-text' }, svg).textContent = d.label;
      if (o.labelAll || i === maxI) el('text', { x: cx, y: y(d.value) - 6, 'text-anchor': 'middle', class: 'label-text' }, svg).textContent = (o.labelFmt || tf)(d.value);
      const hit = el('rect', { x: left + band * i, y: top, width: band, height: plotH, class: 'hit' }, svg);
      hit.addEventListener('mousemove', (e) => { p.setAttribute('opacity', 0.85); showTip(e, d.label, d.tip || [{ name: o.valueLabel || 'Value', value: f(d.value) }]); });
      hit.addEventListener('mouseleave', () => { p.removeAttribute('opacity'); hideTip(); });
    });
    if (o.ref) {
      el('line', { x1: left, x2: W - right, y1: y(o.ref.value), y2: y(o.ref.value), class: 'refline' }, svg);
      el('text', { x: W - right, y: y(o.ref.value) - 5, 'text-anchor': 'end', class: 'axis-text' }, svg).textContent = `${o.ref.label} ${f(o.ref.value)}`;
    }
    dataTable(container, [o.labelHeader || 'Category', o.valueLabel || 'Value'], data.map((d) => [d.label, f(d.value)]));
  }

  // ---------- lines ----------
  function line(container, o) {
    register(container, line, o);
    container.innerHTML = '';
    legend(container, o.series);
    const chart = h('div', { class: 'chart' }, container);
    const f = o.fmt || fmt.num;
    const W = chart.clientWidth || 520, H = o.height || 240;
    const left = 52, right = o.endLabels === false ? 26 : 60, top = 14, bottom = 26;
    const plotW = W - left - right, plotH = H - top - bottom;
    const all = o.series.flatMap((s) => s.values.filter((v) => v != null));
    const yMin = o.yMin != null ? o.yMin : 0;
    const maxV = niceMax(Math.max(o.ref ? o.ref.value : 0, ...all));
    const n = o.labels.length;
    const x = (i) => left + (n === 1 ? plotW / 2 : (plotW * i) / (n - 1));
    const y = (v) => top + plotH - ((v - yMin) / (maxV - yMin)) * plotH;
    const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img' }, chart);
    const tf = tickFmt(f);
    ticks(maxV - yMin, 4).forEach((t0) => {
      const t = t0 + yMin;
      el('line', { x1: left, x2: W - right, y1: y(t), y2: y(t), class: t === yMin ? 'baseline' : 'gridline' }, svg);
      el('text', { x: left - 8, y: y(t) + 4, 'text-anchor': 'end', class: 'axis-text' }, svg).textContent = tf(t);
    });
    const every = Math.ceil(n / Math.max(1, Math.floor(plotW / 52)));
    o.labels.forEach((l, i) => { if (i % every === 0) el('text', { x: x(i), y: H - 8, 'text-anchor': 'middle', class: 'axis-text' }, svg).textContent = l; });
    if (o.ref) {
      el('line', { x1: left, x2: W - right, y1: y(o.ref.value), y2: y(o.ref.value), class: 'refline' }, svg);
      el('text', { x: left + 4, y: y(o.ref.value) - 5, class: 'axis-text' }, svg).textContent = `${o.ref.label} ${f(o.ref.value)}`;
    }
    o.series.forEach((s, si) => {
      const c = colorOf(si, s.color);
      const pts = s.values.map((v, i) => (v == null ? null : [x(i), y(v)]));
      const d = pts.reduce((acc, p, i) => (p ? acc + (acc && pts[i - 1] ? 'L' : 'M') + p[0].toFixed(1) + ',' + p[1].toFixed(1) : acc), '');
      if (o.area && o.series.length === 1) {
        const valid = pts.filter(Boolean);
        el('path', { d: d + `L${valid[valid.length - 1][0]},${y(yMin)}L${valid[0][0]},${y(yMin)}Z`, fill: c, opacity: 0.1 }, svg);
      }
      el('path', { d, fill: 'none', stroke: c, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }, svg);
      const lastI = s.values.map((v, i) => (v == null ? -1 : i)).filter((i) => i >= 0).pop();
      el('circle', { cx: x(lastI), cy: y(s.values[lastI]), r: 4, fill: c, stroke: 'var(--surface-1)', 'stroke-width': 2 }, svg);
      if (o.endLabels !== false && o.series.length <= 4) el('text', { x: x(lastI) + 8, y: y(s.values[lastI]) + 4, class: 'label-text' }, svg).textContent = (o.labelFmt || tf)(s.values[lastI]);
    });
    const cross = el('line', { y1: top, y2: top + plotH, class: 'baseline', opacity: 0 }, svg);
    const dots = o.series.map((s, si) => el('circle', { r: 4, fill: colorOf(si, s.color), stroke: 'var(--surface-1)', 'stroke-width': 2, opacity: 0 }, svg));
    const hit = el('rect', { x: left, y: top, width: plotW, height: plotH, class: 'hit' }, svg);
    hit.addEventListener('mousemove', (e) => {
      const r = svg.getBoundingClientRect();
      const px = e.clientX - r.left;
      const i = Math.max(0, Math.min(n - 1, Math.round(((px - left) / plotW) * (n - 1))));
      cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('opacity', 1);
      o.series.forEach((s, si) => {
        if (s.values[i] == null) { dots[si].setAttribute('opacity', 0); return; }
        dots[si].setAttribute('cx', x(i)); dots[si].setAttribute('cy', y(s.values[i])); dots[si].setAttribute('opacity', 1);
      });
      showTip(e, o.labels[i], o.series.map((s, si) => ({ name: s.name, value: s.values[i] == null ? '—' : f(s.values[i]), color: colorOf(si, s.color) })));
    });
    hit.addEventListener('mouseleave', () => { cross.setAttribute('opacity', 0); dots.forEach((d) => d.setAttribute('opacity', 0)); hideTip(); });
    dataTable(container, [o.labelHeader || 'Period', ...o.series.map((s) => s.name)], o.labels.map((l, i) => [l, ...o.series.map((s) => (s.values[i] == null ? '—' : f(s.values[i])))]));
  }

  // ---------- stacked columns ----------
  function stacked(container, o) {
    register(container, stacked, o);
    container.innerHTML = '';
    legend(container, o.series);
    const chart = h('div', { class: 'chart' }, container);
    const f = o.percent ? fmt.pct : (o.fmt || fmt.num);
    const W = chart.clientWidth || 520, H = o.height || 240;
    const left = 52, right = 8, top = 12, bottom = 26;
    const plotW = W - left - right, plotH = H - top - bottom;
    const n = o.labels.length;
    const totals = o.labels.map((_, i) => o.series.reduce((a, s) => a + (s.values[i] || 0), 0));
    const val = (s, i) => (o.percent ? (totals[i] ? (s.values[i] || 0) / totals[i] : 0) : s.values[i] || 0);
    const maxV = o.percent ? 1 : niceMax(Math.max(...totals));
    const band = plotW / n, bw = Math.min(24, band * 0.62);
    const y = (v) => top + plotH - (v / maxV) * plotH;
    const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img' }, chart);
    const tf = tickFmt(f);
    ticks(maxV, 4).forEach((t) => {
      el('line', { x1: left, x2: W - right, y1: y(t), y2: y(t), class: t === 0 ? 'baseline' : 'gridline' }, svg);
      el('text', { x: left - 8, y: y(t) + 4, 'text-anchor': 'end', class: 'axis-text' }, svg).textContent = tf(t);
    });
    const every = Math.ceil(n / Math.max(1, Math.floor(plotW / 46)));
    o.labels.forEach((l, i) => {
      const cx = left + band * i + band / 2;
      let acc = 0;
      const lastSi = o.series.map((s, si) => (val(s, i) > 0 ? si : -1)).filter((si) => si >= 0).pop();
      o.series.forEach((s, si) => {
        const v = val(s, i);
        if (v <= 0) return;
        const y0 = y(acc), y1 = y(acc + v);
        const hgt = Math.max(0, y0 - y1 - (acc > 0 ? 2 : 0));
        const base = acc > 0 ? y0 - 2 : y0;
        el('path', { d: si === lastSi ? colPath(cx - bw / 2, base, bw, hgt, 4) : `M${cx - bw / 2},${base}V${base - hgt}H${cx + bw / 2}V${base}Z`, fill: colorOf(si, s.color) }, svg);
        acc += v;
      });
      if (i % every === 0) el('text', { x: cx, y: H - 8, 'text-anchor': 'middle', class: 'axis-text' }, svg).textContent = l;
      const hit = el('rect', { x: left + band * i, y: top, width: band, height: plotH, class: 'hit' }, svg);
      hit.addEventListener('mousemove', (e) => showTip(e, l, o.series.map((s, si) => ({ name: s.name, value: f(val(s, i)), color: colorOf(si, s.color) })).reverse().concat(o.percent ? [] : [{ name: 'Total', value: f(totals[i]) }])));
      hit.addEventListener('mouseleave', hideTip);
    });
    dataTable(container, [o.labelHeader || 'Period', ...o.series.map((s) => s.name)], o.labels.map((l, i) => [l, ...o.series.map((s) => f(val(s, i)))]));
  }

  // ---------- tall segmented bar (one whole, split into parts) ----------
  function segbar(container, o) {
    register(container, segbar, o);
    container.innerHTML = '';
    const f = o.fmt || fmt.num;
    const total = o.parts.reduce((a, p) => a + p.value, 0);
    const bar = h('div', { class: 'segbar', role: 'img', 'aria-label': o.parts.map((p) => `${p.name} ${f(p.value)} (${fmt.pct(p.value / total)})`).join(', ') }, container);
    const W = container.clientWidth || 520;
    o.parts.forEach((p, i) => {
      if (p.value <= 0) return;
      const share = p.value / total;
      const cv = p.color || SERIES[i % SERIES.length];
      const d = h('div', { class: DARK_INK.has(cv) ? 'dark-ink' : '' }, bar);
      d.style.flex = `${share} 1 0`;
      d.style.background = css(cv);
      const label = fmt.pct0(share);
      if (share * W > textWidth(label, 12) + 16) d.textContent = label;
      d.addEventListener('mousemove', (e) => showTip(e, p.name, [{ name: o.valueLabel || 'Amount', value: f(p.value) }, { name: 'Share', value: fmt.pct(share) }]));
      d.addEventListener('mouseleave', hideTip);
    });
    legend(container, o.parts.map((p, i) => ({ name: p.name, color: p.color || SERIES[i % SERIES.length] })));
    dataTable(container, ['Part', o.valueLabel || 'Amount', 'Share'], o.parts.map((p) => [p.name, f(p.value), fmt.pct(p.value / total)]));
  }

  // ---------- plain table ----------
  function table(container, o) {
    container.innerHTML = '';
    const t = h('table', { class: 'data' }, container);
    t.innerHTML = '<thead><tr>' + o.columns.map((c) => `<th>${esc(c.label)}</th>`).join('') + '</tr></thead><tbody>' +
      o.rows.map((r) => '<tr>' + o.columns.map((c) => `<td>${c.html ? c.html(r) : esc(c.fmt ? c.fmt(r[c.key]) : r[c.key])}</td>`).join('') + '</tr>').join('') + '</tbody>';
  }

  // re-render on resize
  let rt;
  window.addEventListener('resize', () => {
    clearTimeout(rt);
    rt = setTimeout(() => charts.forEach((c) => { if (document.body.contains(c.container)) c.fn(c.container, c.opts); }), 120);
  });

  window.Viz = { kpis, hbar, columns, line, stacked, segbar, table, fmt };
})();
