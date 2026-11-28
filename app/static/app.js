/* Logika UI – filtrování, řazení a seskupování probíhá v prohlížeči nad daty z /api/products. */

const DEFAULT_FILTERS = {
  mode: 'new', height: 162, fit: 'stock', unknownSize: false, q: '',
  priceMin: null, priceMax: null, discount: false, starred: false,
  bikeType: [], wheel: [], suspension: [], brakes: [], fork: [], chainrings: [], material: [],
  travelMin: null, weightMax: null, women: false, hideEbike: true, hideKids: true,
  unknownSpecs: true, hideSources: [], location: '', brands: [], group: true, sort: 'value',
};
// mezivýsledky filtrování mimo reaktivní data Alpine (zápis během vykreslení by spouštěl překreslení)
const MEMO = {};

const ARRAY_KEYS = ['bikeType', 'wheel', 'suspension', 'brakes', 'fork', 'chainrings', 'material', 'hideSources', 'brands'];

const LABELS = {
  wheel: { '26': '26"', '27.5': '27,5"', '29': '29"', '28': '28" (700c)', 'mullet': 'mullet', '24': '24"', '20': '20"' },
  bikeType: { mtb: 'horské', cross: 'krosové', trek: 'trekové', gravel: 'gravel' },
  suspension: { hardtail: 'hardtail', full: 'celoodpružené', rigid: 'bez odpružení' },
  brakes: { hydraulic: 'hydraulické kotoučové', mechanical: 'mechanické kotoučové', rim: 'V-brzdy (ráfkové)', disc: 'kotoučové' },
  fork: { air: 'vzduchová', coil: 'pružinová' },
  material: { alu: 'hliník', carbon: 'karbon', steel: 'ocel' },
};

function kola() {
  return {
    all: [], dataVersion: 0, sources: {}, blocked: {}, details: {}, lastRun: null, loaded: false, showSources: false,
    f: structuredClone(DEFAULT_FILTERS),
    status: { running: false, sources: {} }, showProgress: false, fullRefresh: false,
    filtersOpen: false, limit: 60, compare: [], showCompare: false, detail: null, history: [],
    opts: {
      bikeType: [['mtb', 'horské (MTB)'], ['cross', 'krosové'], ['trek', 'trekové'], ['gravel', 'gravel']],
      wheel: [['26', '26"'], ['27.5', '27,5"'], ['29', '29"'], ['28', '28" (700c)'], ['mullet', 'mullet']],
      suspension: [['hardtail', 'hardtail'], ['full', 'celoodpružené'], ['rigid', 'bez odpružení']],
      brakes: [['hydraulic', 'hydraulické'], ['mechanical', 'mechanické'], ['rim', 'V-brzdy']],
      fork: [['air', 'vzduchová'], ['coil', 'pružinová']],
      chainrings: [[1, '1×'], [2, '2×'], [3, '3×']],
      material: [['alu', 'hliník'], ['carbon', 'karbon'], ['steel', 'ocel']],
    },

    async init() {
      this.readUrl();
      try { this.compare = JSON.parse(localStorage.getItem('kola-compare') || '[]'); } catch (e) { this.compare = []; }
      this.$watch('f', () => { this.writeUrl(); this.limit = 60; }, { deep: true });
      this.$watch('compare', v => { try { localStorage.setItem('kola-compare', JSON.stringify(v)); } catch (e) {} });
      await this.load();
      await this.pollStatus(true);
    },

    async load() {
      const r = await fetch('/api/products');
      const d = await r.json();
      this.sources = d.sources;
      this.blocked = d.blocked || {};
      this.details = {};
      this.lastRun = d.last_run;
      const runStart = d.last_run ? d.last_run.started : null;
      const hadOlder = runStart && d.items.some(p => p.first_seen < runStart);
      for (const p of d.items) {
        p.isNew = !!(hadOlder && p.first_seen >= runStart);
        p.dropped = !!(p.price_prev && p.price && p.price < p.price_prev - 0.5);
        p._search = [p.name, p.brand, p.source, this.sources[p.source]?.label, p.specs.groupset, p.location].join(' ').toLowerCase()
          .normalize('NFD').replace(/[̀-ͯ]/g, '');
      }
      this.all = d.items;
      this.dataVersion++;
      this.compare = this.compare.filter(id => d.items.some(p => p.id === id));
      this.loaded = true;
    },

    // ---------- URL stav ----------
    readUrl() {
      const q = new URLSearchParams(location.hash.slice(1));
      for (const [k, def] of Object.entries(DEFAULT_FILTERS)) {
        if (!q.has(k)) continue;
        const v = q.get(k);
        if (ARRAY_KEYS.includes(k)) this.f[k] = v ? v.split(',').map(x => (k === 'chainrings' ? +x : x)) : [];
        else if (typeof def === 'boolean') this.f[k] = v === '1';
        else if (typeof def === 'number' || def === null && ['priceMin', 'priceMax', 'travelMin', 'weightMax'].includes(k)) this.f[k] = v === '' ? null : +v;
        else this.f[k] = v;
      }
    },
    writeUrl() {
      const q = new URLSearchParams();
      for (const [k, def] of Object.entries(DEFAULT_FILTERS)) {
        const v = this.f[k];
        if (JSON.stringify(v) === JSON.stringify(def)) continue;
        if (Array.isArray(v)) q.set(k, v.join(','));
        else if (typeof v === 'boolean') q.set(k, v ? '1' : '0');
        else q.set(k, v ?? '');
      }
      history.replaceState(null, '', '#' + q.toString());
    },
    resetFilters() { const h = this.f.height; this.f = structuredClone(DEFAULT_FILTERS); this.f.height = h; },
    setMode(m) {
      this.f.mode = m;
      if (m === 'bazar') { this.f.unknownSize = true; if (this.f.sort === 'value') this.f.sort = '-new'; }
    },
    toggle(key, val) {
      const a = this.f[key];
      const i = a.indexOf(val);
      if (i >= 0) a.splice(i, 1); else a.push(val);
    },

    // ---------- velikosti ----------
    fits(v) {
      const h = this.f.height;
      if (!h || !v.rider_min || !v.rider_max) return null;
      return h >= v.rider_min - 2 && h <= v.rider_max + 2;
    },
    fitState(p) {
      if (!p.variants.length) return 'unknown';
      const fit = p.variants.filter(v => this.fits(v));
      if (!fit.length) return p.variants.every(v => this.fits(v) === null) ? 'unknown' : 'no';
      if (fit.some(v => v.in_stock === true)) return 'stock';
      if (fit.some(v => v.in_stock === null) && p.in_stock) return 'likely';
      return 'order';
    },
    sizeClass(v) {
      const f = this.fits(v);
      if (f && v.in_stock) return 'fit stock';
      if (f && v.in_stock === null) return 'fit likely';
      if (f) return 'fit nostock';
      return v.in_stock === false ? 'nostock' : '';
    },
    sizeTitle(v) {
      const h = v.rider_min ? `${v.rider_min}–${v.rider_max} cm (${v.height_src})` : 'výška neuvedena';
      const a = v.availability || (v.in_stock === null ? 'dostupnost neuvedena' : v.in_stock ? 'skladem' : 'není skladem');
      return `${v.size_raw}: ${h}, ${a}`;
    },
    fitText(p) {
      const st = p.fitState;
      const fit = p.variants.filter(v => this.fits(v)).map(v => v.size || v.size_raw);
      return {
        stock: `✔ vhodná velikost skladem (${fit.join(', ')})`,
        likely: `≈ vhodná velikost ${fit.join(', ')} – kolo je dostupné, sklad velikosti neuveden`,
        order: `vhodná velikost ${fit.join(', ')} jen na objednávku/dotaz`,
        no: 'žádná nabízená velikost neodpovídá výšce',
        unknown: p.is_bazar ? 'velikost rámu v inzerátu neuvedena' : 'velikosti neuvedeny',
      }[st];
    },
    fitSizesText(p) {
      const fit = p.variants.filter(v => this.fits(v));
      const st = fit.filter(v => v.in_stock).map(v => v.size || v.size_raw);
      if (st.length) return 'skladem ' + st.join(', ');
      if (fit.length) return 'vhodná ' + fit.map(v => v.size || v.size_raw).join(', ') + ' (na dotaz)';
      return p.availability || '';
    },

    // ---------- filtrování ----------
    get filtered() {
      // výsledek se pamatuje, dokud se nezmění filtry nebo data (šablona ho čte na více místech)
      const key = JSON.stringify(this.f) + '|' + this.dataVersion;
      if (MEMO.fKey === key) return MEMO.fVal;
      const f = this.f;
      const q = f.q.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').split(/\s+/).filter(Boolean);
      const unk = f.unknownSpecs;
      const inSet = (arr, val) => !arr.length || (val == null ? unk : arr.includes(val));
      const out = [];
      for (const p of this.all) {
        const s = p.specs;
        if (f.mode === 'new' && p.is_bazar) continue;
        if (f.mode === 'bazar' && !p.is_bazar) continue;
        if (f.hideSources.includes(p.source)) continue;
        if (f.hideEbike && s.ebike) continue;
        if (f.hideKids && (['12', '16', '20', '24'].includes(s.wheel) || s.kids && !['26', '27.5', '29', 'mullet'].includes(s.wheel))) continue;
        if (f.women && !s.women) continue;
        if (f.discount && !p.discount_pct) continue;
        if (f.starred && !p.starred) continue;
        if (f.priceMin && (p.price || 0) < f.priceMin) continue;
        if (f.priceMax && (!p.price || p.price > f.priceMax)) continue;
        if (!inSet(f.bikeType, s.bike_type)) continue;
        if (!inSet(f.wheel, s.wheel)) continue;
        if (!inSet(f.suspension, s.suspension)) continue;
        if (f.brakes.length && !(s.brakes === 'disc' ? unk : inSet(f.brakes, s.brakes))) continue;
        if (!inSet(f.fork, s.fork_type)) continue;
        if (!inSet(f.chainrings, s.chainrings)) continue;
        if (!inSet(f.material, s.material)) continue;
        if (f.travelMin && (s.fork_travel == null ? !unk : s.fork_travel < f.travelMin)) continue;
        if (f.weightMax && (s.weight == null ? !unk : s.weight > f.weightMax)) continue;
        if (f.brands.length && !f.brands.includes(this.brandOf(p))) continue;
        if (f.location && p.is_bazar && !p.location.toLowerCase().includes(f.location.toLowerCase())) continue;
        if (q.length && !q.every(t => p._search.includes(t))) continue;
        p.fitState = this.fitState(p);
        if (f.fit !== 'all') {
          const ok = f.fit === 'stock' ? ['stock', 'likely'] : ['stock', 'likely', 'order'];
          if (!(ok.includes(p.fitState) || (f.unknownSize && p.fitState === 'unknown'))) continue;
        }
        out.push(p);
      }
      MEMO.fKey = key; MEMO.fVal = out;
      return out;
    },

    get view() {
      const key = JSON.stringify(this.f) + '|' + this.dataVersion;
      if (MEMO.vKey === key) return MEMO.vVal;
      const items = this.filtered;
      let groups;
      if (this.f.group && this.f.mode !== 'bazar') {
        const m = new Map();
        for (const p of items) {
          const k = p.is_bazar ? 'b' + p.id : p.group_key || 'u' + p.id;
          if (!m.has(k)) m.set(k, []);
          m.get(k).push(p);
        }
        groups = [...m.entries()].map(([key, offers]) => {
          offers.sort((a, b) => this.fitRank(a) - this.fitRank(b) || (a.price || 1e9) - (b.price || 1e9));
          return { key, best: offers[0], offers };
        });
      } else {
        groups = items.map(p => ({ key: 'p' + p.id, best: p, offers: [p] }));
      }
      const s = this.f.sort;
      const val = {
        value: g => -(g.best.value || 0),
        price: g => g.best.price || 1e9,
        '-price': g => -(g.best.price || 0),
        '-discount': g => -(g.best.discount_pct || 0),
        '-score': g => -(g.best.score || 0) * 1e7 + (g.best.price || 0) / 1e3,
        weight: g => g.best.specs.weight || 99,
        '-new': g => -(Date.parse(g.best.first_seen) || 0) - this.postedTs(g.best),
      }[s] || (g => 0);
      MEMO.vKey = key;
      MEMO.vVal = groups.sort((a, b) => val(a) - val(b));
      return MEMO.vVal;
    },
    fitRank(p) { return { stock: 0, likely: 1, order: 2, unknown: 3, no: 4 }[p.fitState] ?? 5; },
    postedTs(p) {
      if (!p.posted) return 0;
      const [d, m, y] = p.posted.split('.').map(Number);
      return new Date(y, m - 1, d).getTime();
    },
    brandOf(p) {
      return (p.brand || p.name.split(/\s+/)[0] || '').trim().toLowerCase().replace(/^./, c => c.toUpperCase());
    },
    get brandList() {
      const c = {};
      for (const p of this.all) {
        if (this.f.mode === 'new' && p.is_bazar || this.f.mode === 'bazar' && !p.is_bazar) continue;
        const b = this.brandOf(p);
        if (b) c[b] = (c[b] || 0) + 1;
      }
      return Object.entries(c).filter(e => e[1] > 1 || !this.all[0]?.is_bazar).sort((a, b) => a[0].localeCompare(b[0], 'cs'));
    },
    get countBySource() {
      const c = {};
      for (const p of this.all) c[p.source] = (c[p.source] || 0) + 1;
      return c;
    },

    // ---------- zobrazení ----------
    money(v) { return v ? Math.round(v).toLocaleString('cs-CZ') + ' Kč' : 'cena neuvedena'; },
    sourceLabel(k) { return this.sources[k]?.label || k; },
    specLine(p) {
      const s = p.specs, out = [];
      if (s.bike_type && s.bike_type !== 'mtb') out.push(LABELS.bikeType[s.bike_type]);
      if (s.wheel) out.push(LABELS.wheel[s.wheel] || s.wheel);
      if (s.suspension) out.push(LABELS.suspension[s.suspension]);
      if (s.fork_travel || s.fork_type) out.push([s.fork_travel ? s.fork_travel + ' mm' : '', s.fork_type ? LABELS.fork[s.fork_type] : ''].join(' ').trim());
      if (s.brakes) out.push(LABELS.brakes[s.brakes]);
      if (s.chainrings && s.cogs) out.push(`${s.chainrings}×${s.cogs}`); else if (s.speeds) out.push(`${s.speeds} rychl.`);
      if (s.groupset) out.push(s.groupset);
      if (s.material) out.push(LABELS.material[s.material]);
      if (s.weight) out.push(String(s.weight).replace('.', ',') + ' kg');
      if (s.year) out.push(s.year);
      if (s.women) out.push('dámské');
      if (s.ebike) out.push('⚡ e-kolo');
      return out.join(' · ') || 'parametry neuvedeny';
    },
    scoreTitle(p) {
      return (p.score_why.length ? p.score_why.join('\n') : 'Z dostupných údajů nelze body přidělit') +
        (p.value ? `\n\n= ${p.value} bodu na 10 000 Kč` : '');
    },
    stClass(s) { return { 'hotovo': 'ok', 'chyba': 'err', 'čeká': 'wait' }[s] || 'run'; },
    lastRunText() {
      if (!this.lastRun) return 'Nabídka zatím nebyla stažena';
      const d = new Date(this.lastRun.finished);
      return `Aktualizováno ${d.toLocaleString('cs-CZ', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' })} · ${this.all.length} položek`;
    },

    // ---------- akce ----------
    async startRefresh() {
      await fetch('/api/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ full: this.fullRefresh }) });
      this.showProgress = true;
      this.pollStatus();
    },
    async pollStatus(once) {
      const r = await fetch('/api/status');
      this.status = await r.json();
      if (this.status.running) {
        this.showProgress = true;
        this._wasRunning = true;
        setTimeout(() => this.pollStatus(), 1500);
      } else if (this._wasRunning) {
        this._wasRunning = false;
        await this.load();
      }
    },
    async toggleStar(p) {
      p.starred = !p.starred;
      this.dataVersion++;
      await fetch('/api/favorite', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: p.url, starred: p.starred, note: p.note || '' }) });
    },
    async saveNote(p) {
      await fetch('/api/favorite', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: p.url, starred: !!p.starred, note: p.note || '' }) });
    },
    toggleCompare(id) {
      const i = this.compare.indexOf(id);
      if (i >= 0) this.compare.splice(i, 1);
      else if (this.compare.length < 4) this.compare.push(id);
      if (this.compare.length < 2) this.showCompare = false;
    },
    async openDetail(g) {
      this.history = [];
      this.detail = { ...g, best: { ...g.best, params: {} } };
      const [full, hist] = await Promise.all([
        this.loadDetail(g.best.id),
        fetch(`/api/products/${g.best.id}/history`).then(r => r.json()).catch(() => []),
      ]);
      if (this.detail && this.detail.best.id === g.best.id) {
        if (full) this.detail = { ...g, best: { ...g.best, params: full.params, description: full.description } };
        this.history = hist;
      }
    },
    historyText() {
      const h = this.history;
      if (h.length < 2) return 'Zatím jen jedna cena – historie vznikne dalšími obnoveními.';
      const min = Math.min(...h.map(x => x.price)), max = Math.max(...h.map(x => x.price));
      return `${h.length} změn od ${new Date(h[0].ts).toLocaleDateString('cs-CZ')} · nejníže ${this.money(min)} · nejvýše ${this.money(max)}`;
    },
    sparkline(h) {
      if (!h || !h.length) return '';
      const pts = h.length === 1 ? [h[0], { ...h[0], ts: new Date().toISOString() }] : [...h, { ...h[h.length - 1], ts: new Date().toISOString() }];
      const xs = pts.map(p => Date.parse(p.ts)), ys = pts.map(p => p.price);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const W = 280, H = 56, pad = 4;
      const sx = x => pad + (x1 === x0 ? 0 : (x - x0) / (x1 - x0)) * (W - 2 * pad);
      const sy = y => H - pad - (y1 === y0 ? 0.5 : (y - y0) / (y1 - y0)) * (H - 2 * pad);
      let d = '';
      pts.forEach((p, i) => {
        const x = sx(xs[i]), y = sy(ys[i]);
        d += i === 0 ? `M${x},${y}` : ` H${x} V${y}`;
      });
      return `<svg viewBox="0 0 ${W} ${H}" class="spark" role="img" aria-label="vývoj ceny"><path d="${d}" fill="none" stroke="currentColor" stroke-width="2"/></svg>`;
    },

    // ---------- porovnání ----------
    compareHtml() {
      const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
      const head = '<thead><tr><th></th>' + this.compareItems.map(p =>
        `<th><img src="${esc(p.image)}" referrerpolicy="no-referrer" alt=""><div class="cmp-name">${esc(p.name)}</div>` +
        `<a href="${esc(p.url)}" target="_blank" rel="noopener" class="link">do obchodu ↗</a> ` +
        `<button class="link" data-remove="${p.id}">odebrat</button></th>`).join('') + '</tr></thead>';
      const body = '<tbody>' + this.compareRows.map(row =>
        `<tr class="${row.diff ? 'diff' : ''}"><td class="rl">${esc(row.label)}</td>` +
        row.cells.map((c, i) => `<td class="${row.best === i ? 'best' : ''}">${esc(c)}</td>`).join('') + '</tr>').join('') + '</tbody>';
      return head + body;
    },
    onCompareClick(e) {
      const id = e.target?.dataset?.remove;
      if (id) this.toggleCompare(+id);
    },
    get compareItems() { return this.compare.map(id => this.details[id] || this.all.find(p => p.id === id)).filter(Boolean); },
    async openCompare() {
      await Promise.all(this.compare.map(id => this.loadDetail(id)));
      this.showCompare = true;
    },
    async loadDetail(id) {
      if (this.details[id]) return this.details[id];
      try {
        const r = await fetch(`/api/products/${id}`);
        if (r.ok) {
          const d = await r.json();
          const base = this.all.find(p => p.id === id) || {};
          this.details = { ...this.details, [id]: { ...base, params: d.params || {}, description: d.description || base.description } };
        }
      } catch (e) {}
      return this.details[id];
    },
    get compareRows() {
      const items = this.compareItems;
      const L = (k, map) => p => (p.specs[k] == null ? '—' : (map ? map[p.specs[k]] || p.specs[k] : p.specs[k]));
      const defs = [
        ['Cena', p => this.money(p.price), p => p.price, 'min'],
        ['Sleva', p => (p.discount_pct ? `−${p.discount_pct} %` : '—'), p => p.discount_pct || 0, 'max'],
        ['Obchod', p => this.sourceLabel(p.source)],
        ['Vhodná velikost', p => this.fitSizesText(p) || '—'],
        ['Všechny velikosti', p => p.variants.map(v => v.size || v.size_raw).join(', ') || '—'],
        ['Typ kola', L('bike_type', LABELS.bikeType)],
        ['Průměr kol', L('wheel', LABELS.wheel)],
        ['Odpružení', L('suspension', LABELS.suspension)],
        ['Vidlice', p => [p.specs.fork_travel ? p.specs.fork_travel + ' mm' : '', p.specs.fork_type ? LABELS.fork[p.specs.fork_type] : ''].join(' ').trim() || '—', p => (p.specs.fork_type === 'air' ? 1000 : 0) + (p.specs.fork_travel || 0), 'max'],
        ['Brzdy', L('brakes', LABELS.brakes), p => ({ hydraulic: 3, mechanical: 2, disc: 1.5, rim: 1 }[p.specs.brakes] || 0), 'max'],
        ['Převody', p => (p.specs.chainrings && p.specs.cogs ? `${p.specs.chainrings}×${p.specs.cogs}` : p.specs.speeds || '—')],
        ['Skupina', L('groupset')],
        ['Materiál', L('material', LABELS.material)],
        ['Hmotnost', p => (p.specs.weight ? String(p.specs.weight).replace('.', ',') + ' kg' : '—'), p => p.specs.weight || null, 'min'],
        ['Modelový rok', L('year')],
        ['Skóre výbavy', p => p.score, p => p.score, 'max'],
        ['Cena/výbava', p => p.value ?? '—', p => p.value || 0, 'max'],
      ];
      // parametry obchodu, které mají všechny porovnávané položky
      const common = ['Vidlice', 'Model přední vidlice', 'Přehazovačka', 'Řazení', 'Kliky', 'Kazeta', 'Vícekolečko', 'Model brzdy', 'Brzdy', 'Pláště', 'Pneu', 'Sedlovka'];
      for (const k of common) {
        if (items.filter(p => p.params && p.params[k]).length >= 2) defs.push([k, p => (p.params && p.params[k]) || '—']);
      }
      return defs.map(([label, fmt, num, dir]) => {
        const cells = items.map(fmt).map(String);
        let best = -1;
        if (num) {
          const nums = items.map(num);
          const valid = nums.map((n, i) => [n, i]).filter(x => x[0] != null && x[0] !== 0 || dir === 'min' && x[0]);
          if (valid.length > 1 && new Set(valid.map(v => v[0])).size > 1) {
            best = valid.sort((a, b) => (dir === 'min' ? a[0] - b[0] : b[0] - a[0]))[0][1];
          }
        }
        return { label, cells, diff: new Set(cells).size > 1, best };
      });
    },
  };
}
