// Code Atlas page: the galaxy (a Barnes-Hut force layout of files on canvas, coloured by folder or language, sized by rank), with search, a file card, PNG export, and tabs for hotspots, cycles and stats.
(function () {
  'use strict';
  const { h, api, toast, guard } = window.kit;
  const app = document.getElementById('app');
  const LANG = { python: '#6f8cff', javascript: '#ffd23f', typescript: '#3ddc97', go: '#29c5f6', java: '#ff5d73', kotlin: '#b07cff', csharp: '#9be15d', rust: '#ff8a45', c: '#a9b6c8', cpp: '#ff6fd8', ruby: '#ff3b6b', php: '#ffb3a1' };
  const LANG_LIGHT = { python: '#3657d6', javascript: '#b38600', typescript: '#0f9d63', go: '#0090b8', java: '#d6304a', kotlin: '#7b3fe0', csharp: '#4f9a14', rust: '#d1561a', c: '#55657a', cpp: '#c42aa5', ruby: '#c3123f', php: '#b0563f' };
  const S = { repos: [], repo: null, graph: null, tab: 'galaxy', views: {}, galaxy: null, select: null, pending: null };

  function dark() {
    const m = getComputedStyle(document.body).backgroundColor.match(/\d+(\.\d+)?/g);
    if (!m) return true;
    const [r, g, b] = m.map(Number);
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 < 0.5;
  }
  function groupColor(i, isDark) { const hue = (i * 137.508 + 205) % 360; return `hsl(${hue.toFixed(1)} ${isDark ? 85 : 70}% ${isDark ? 64 : 42}%)`; }
  function langColor(lang, isDark) { return (isDark ? LANG : LANG_LIGHT)[lang] || (isDark ? '#c8ccd4' : '#5a6270'); }
  function base(p) { return p.split('/').pop(); }
  function dir(p) { const i = p.lastIndexOf('/'); return i < 0 ? '' : p.slice(0, i); }
  function fmt(n) { return Number(n || 0).toLocaleString(); }
  function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

  class Tree {
    constructor() { this.cap = 0; }
    grow(n) {
      const next = { kid: new Int32Array(n * 4), body: new Int32Array(n) };
      for (const k of ['x0', 'y0', 'sz', 'm', 'mx', 'my']) next[k] = new Float64Array(n);
      if (this.cap) { for (const k of ['x0', 'y0', 'sz', 'm', 'mx', 'my', 'kid', 'body']) next[k].set(this[k]); }
      Object.assign(this, next); this.cap = n;
    }
    cell(x0, y0, sz) {
      if (this.used >= this.cap) this.grow(this.cap * 2);
      const c = this.used++;
      this.x0[c] = x0; this.y0[c] = y0; this.sz[c] = sz; this.m[c] = 0; this.mx[c] = 0; this.my[c] = 0; this.body[c] = -1;
      this.kid[c * 4] = this.kid[c * 4 + 1] = this.kid[c * 4 + 2] = this.kid[c * 4 + 3] = -1;
      return c;
    }
    build(n, X, Y, M) {
      if (this.cap < n * 3 + 8) this.grow(n * 3 + 8);
      this.used = 0;
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (let i = 0; i < n; i++) { if (X[i] < minX) minX = X[i]; if (X[i] > maxX) maxX = X[i]; if (Y[i] < minY) minY = Y[i]; if (Y[i] > maxY) maxY = Y[i]; }
      const size = Math.max(maxX - minX, maxY - minY, 1) + 2;
      const root = this.cell(minX - 1, minY - 1, size);
      for (let i = 0; i < n; i++) this.insert(root, i, X, Y, M, 0);
      return root;
    }
    insert(c, i, X, Y, M, depth) {
      for (;;) {
        this.m[c] += M[i]; this.mx[c] += X[i] * M[i]; this.my[c] += Y[i] * M[i];
        const b = this.body[c];
        if (b === -1 && this.kid[c * 4] === -1 && this.kid[c * 4 + 1] === -1 && this.kid[c * 4 + 2] === -1 && this.kid[c * 4 + 3] === -1) { this.body[c] = i; return; }
        if (depth > 40) return;
        if (b >= 0) { this.body[c] = -2; this.place(c, b, X, Y, M, depth); }
        const half = this.sz[c] / 2;
        const q = (X[i] >= this.x0[c] + half ? 1 : 0) + (Y[i] >= this.y0[c] + half ? 2 : 0);
        let k = this.kid[c * 4 + q];
        if (k === -1) { k = this.cell(this.x0[c] + (q & 1 ? half : 0), this.y0[c] + (q & 2 ? half : 0), half); this.kid[c * 4 + q] = k; this.body[k] = i; this.m[k] = M[i]; this.mx[k] = X[i] * M[i]; this.my[k] = Y[i] * M[i]; return; }
        c = k; depth++;
      }
    }
    place(c, b, X, Y, M, depth) {
      const half = this.sz[c] / 2;
      const q = (X[b] >= this.x0[c] + half ? 1 : 0) + (Y[b] >= this.y0[c] + half ? 2 : 0);
      const k = this.cell(this.x0[c] + (q & 1 ? half : 0), this.y0[c] + (q & 2 ? half : 0), half);
      this.kid[c * 4 + q] = k; this.body[k] = b; this.m[k] = M[b]; this.mx[k] = X[b] * M[b]; this.my[k] = Y[b] * M[b];
    }
  }

  class Galaxy {
    constructor() {
      this.root = h('div', { class: 'ca-stage' });
      this.canvas = h('canvas');
      this.ctx = this.canvas.getContext('2d');
      this.tip = h('div', { class: 'ca-tip ca-glass', hidden: true });
      this.panel = h('aside', { class: 'ca-panel ca-glass' });
      this.legend = h('div', { class: 'ca-legend ca-glass' });
      this.meta = h('div', { class: 'ca-meta ca-glass' });
      this.opts = { imports: true, refs: false, labels: true, color: 'folder' };
      this.cam = { x: 0, y: 0, k: 1 };
      this.tree = new Tree();
      this.hover = -1; this.sel = -1; this.focusSet = null; this.groupOff = new Set();
      this.dirty = true; this.alpha = 0; this.raf = 0; this.dpr = 1;
      this.root.append(this.canvas, this.controls(), this.legend, this.meta, this.tip, this.panel);
      this.bind();
      new ResizeObserver(() => this.resize()).observe(this.root);
      matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => this.restyle());
      setInterval(() => { if (this.isDark !== dark()) this.restyle(); }, 2000);
    }

    controls() {
      this.search = h('input', { class: 'k-input ca-glass', placeholder: 'Search files and symbols…', 'aria-label': 'Search files and symbols' });
      this.hits = h('div', { class: 'ca-hits ca-glass', hidden: true });
      const chip = (label, key, dot) => { const b = h('button', { class: this.opts[key] ? 'is-on' : '', title: 'Show ' + label.toLowerCase() }, dot ? h('i', { class: 'dot' }) : null, label); b.onclick = () => { this.opts[key] = !this.opts[key]; b.classList.toggle('is-on', this.opts[key]); this.dirty = true; }; return b; };
      const mode = (label, value) => { const b = h('button', { class: this.opts.color === value ? 'is-on' : '', 'data-color': value }, label); b.onclick = () => { this.opts.color = value; for (const x of b.parentNode.querySelectorAll('[data-color]')) x.classList.toggle('is-on', x === b); this.restyle(); }; return b; };
      const act = (label, title, fn) => h('button', { title, onclick: fn }, label);
      return h('div', { class: 'ca-bar' },
        h('div', { class: 'ca-search' }, this.search, this.hits),
        h('div', { class: 'ca-chips ca-glass' }, chip('Imports', 'imports', true), chip('References', 'refs', true), chip('Labels', 'labels'), h('i', { class: 'sep' }), mode('Folders', 'folder'), mode('Languages', 'lang')),
        h('div', { class: 'ca-grow' }),
        h('div', { class: 'ca-chips ca-glass' }, act('Fit', 'Fit everything in view', () => this.fit(true)), act('Shake', 'Run the layout again', () => this.reheat(0.8)), act('Save PNG', 'Save this view as a picture in your work folder', () => this.exportPng())));
    }

    load(graph) {
      this.graph = graph;
      const N = graph.nodes.length;
      this.n = N;
      this.X = new Float64Array(N); this.Y = new Float64Array(N); this.VX = new Float64Array(N); this.VY = new Float64Array(N);
      this.M = new Float64Array(N); this.R = new Float64Array(N); this.fixed = new Uint8Array(N);
      this.deg = new Float64Array(N);
      const counts = new Map();
      for (const n of graph.nodes) counts.set(n.group, (counts.get(n.group) || 0) + 1);
      const top = [...counts.entries()].sort((a, b) => b[1] - a[1]);
      this.twoLevel = top.length && top[0][1] > N * 0.55 && N > 30;
      this.groups = new Map();
      graph.nodes.forEach((n, i) => {
        const parts = n.path.split('/');
        n.g = this.twoLevel && parts.length > 2 && parts[0] === top[0][0] ? parts[0] + '/' + parts[1] : (parts.length > 1 ? parts[0] : '(top level)');
        if (!this.groups.has(n.g)) this.groups.set(n.g, { name: n.g, count: 0, index: 0 });
        this.groups.get(n.g).count++;
        this.R[i] = 2.2 + 15 * Math.sqrt(n.rank || 0) + Math.min(3, Math.log10((n.lines || 1) + 1) * 0.6);
        this.M[i] = 1 + 8 * (n.rank || 0);
      });
      const order = [...this.groups.values()].sort((a, b) => b.count - a.count);
      order.forEach((g, i) => { g.index = i; });
      this.groupOrder = order;
      this.adj = Array.from({ length: N }, () => []); this.adjImp = Array.from({ length: N }, () => []);
      for (const e of graph.edges) { this.adj[e[0]].push(e[1]); this.adj[e[1]].push(e[0]); if (e[2] === 0) { this.adjImp[e[0]].push(e[1]); this.adjImp[e[1]].push(e[0]); } this.deg[e[0]]++; this.deg[e[1]]++; }
      const outRefs = new Map();
      this.physEdges = graph.edges.filter((e) => {
        if (e[2] === 0) return true;
        const c = outRefs.get(e[0]) || 0; if (c >= 4) return false; outRefs.set(e[0], c + 1); return true;
      });
      const G = order.length;
      const spread = 60 * Math.sqrt(N);
      order.forEach((g, i) => { const a = i * 2.39996; const r = spread * Math.sqrt((i + 0.5) / Math.max(1, G)); g.cx = Math.cos(a) * r; g.cy = Math.sin(a) * r; });
      graph.nodes.forEach((n, i) => {
        const g = this.groups.get(n.g); const a = Math.random() * Math.PI * 2; const r = Math.sqrt(Math.random()) * (12 + 8 * Math.sqrt(g.count));
        this.X[i] = g.cx + Math.cos(a) * r; this.Y[i] = g.cy + Math.sin(a) * r;
      });
      this.byPath = new Map(graph.nodes.map((n, i) => [n.path, i]));
      this.importCount = graph.edges.filter((e) => e[2] === 0).length; this.refCount = graph.edges.length - this.importCount;
      this.sel = -1; this.hover = -1; this.focusSet = null; this.groupOff.clear();
      this.panel.classList.remove('is-open');
      this.restyle();
      this.stars = Array.from({ length: 260 }, () => ({ x: Math.random(), y: Math.random(), r: Math.random() * 1.2 + 0.2, a: Math.random() * 0.6 + 0.15, d: Math.random() * 0.6 + 0.2 }));
      this.meta.replaceChildren(h('b', { text: fmt(N) }), ' files · ', h('b', { text: fmt(graph.edges.filter((e) => e[2] === 0).length) }), ' imports · ', h('b', { text: fmt(graph.edges.filter((e) => e[2] === 1).length) }), ' name links');
      this.bySize = [...Array(N).keys()].sort((a, b) => this.R[b] - this.R[a]);
      this.fit(false);
      this.fitted = false;
      this.reheat(1);
    }

    restyle() {
      this.isDark = dark();
      if (!this.graph) return;
      const byColor = this.opts.color === 'lang';
      this.colors = this.graph.nodes.map((n) => byColor ? langColor(n.lang, this.isDark) : groupColor(this.groups.get(n.g).index, this.isDark));
      this.sprites = new Map();
      this.renderLegend();
      this.dirty = true;
    }

    renderLegend() {
      const byColor = this.opts.color === 'lang';
      let items;
      if (byColor) {
        const c = new Map(); for (const n of this.graph.nodes) c.set(n.lang, (c.get(n.lang) || 0) + 1);
        items = [...c.entries()].sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ key: k, label: k, count: v, color: langColor(k, this.isDark) }));
      } else {
        items = this.groupOrder.map((g) => ({ key: g.name, label: g.name, count: g.count, color: groupColor(g.index, this.isDark) }));
      }
      const shown = items.slice(0, 14);
      this.legend.replaceChildren(...shown.map((it) => h('button', { class: this.groupOff.has(it.key) ? 'is-off' : '', title: 'Click to hide or show ' + it.label, onclick: () => { this.groupOff.has(it.key) ? this.groupOff.delete(it.key) : this.groupOff.add(it.key); this.renderLegend(); this.dirty = true; } }, h('i', { style: { background: it.color, color: it.color } }), it.label, h('span', { text: fmt(it.count) }))), ...(items.length > 14 ? [h('span', { class: 'k-muted', text: `+${items.length - 14} more` })] : []));
    }

    hidden(i) { const n = this.graph.nodes[i]; return this.groupOff.size && this.groupOff.has(this.opts.color === 'lang' ? n.lang : n.g); }

    sprite(color) {
      let s = this.sprites.get(color);
      if (s) return s;
      const size = 64; s = document.createElement('canvas'); s.width = s.height = size;
      const c = s.getContext('2d'); const g = c.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
      g.addColorStop(0, color); g.addColorStop(0.18, color); g.addColorStop(0.35, this.withAlpha(color, 0.35)); g.addColorStop(1, this.withAlpha(color, 0));
      c.fillStyle = g; c.fillRect(0, 0, size, size);
      this.sprites.set(color, s);
      return s;
    }
    withAlpha(color, a) { return color.startsWith('hsl(') ? color.replace(')', ` / ${a})`) : color + Math.round(a * 255).toString(16).padStart(2, '0'); }

    reheat(a) { this.alpha = Math.max(this.alpha, a); this.dirty = true; this.loop(); }

    tick() {
      const N = this.n, X = this.X, Y = this.Y, VX = this.VX, VY = this.VY, M = this.M, alpha = this.alpha;
      const t = this.tree; const root = t.build(N, X, Y, M);
      const theta2 = 0.81, strength = -55;
      const stack = new Int32Array(t.used + 8);
      for (let i = 0; i < N; i++) {
        let sp = 0; stack[sp++] = root; let fx = 0, fy = 0; const xi = X[i], yi = Y[i];
        while (sp) {
          const c = stack[--sp]; const m = t.m[c]; if (!m) continue;
          const cx = t.mx[c] / m, cy = t.my[c] / m; let dx = cx - xi, dy = cy - yi; let l2 = dx * dx + dy * dy;
          const s = t.sz[c];
          const leaf = t.body[c] >= 0;
          if (leaf || s * s < theta2 * l2) {
            if (leaf && t.body[c] === i) continue;
            if (l2 < 1) { dx = (Math.random() - 0.5); dy = (Math.random() - 0.5); l2 = 1; }
            const w = strength * m * alpha / l2;
            fx += dx * w; fy += dy * w;
          } else {
            for (let q = 0; q < 4; q++) { const k = t.kid[c * 4 + q]; if (k !== -1) stack[sp++] = k; }
          }
        }
        VX[i] += fx * 1; VY[i] += fy * 1;
      }
      for (const e of this.physEdges) {
        const a = e[0], b = e[1]; if (a === b) continue;
        let dx = X[b] + VX[b] - X[a] - VX[a], dy = Y[b] + VY[b] - Y[a] - VY[a]; let l = Math.sqrt(dx * dx + dy * dy) || 1;
        const want = (e[2] === 0 ? 26 : 44) + this.R[a] + this.R[b];
        const k = (e[2] === 0 ? 0.7 * Math.min(1, 0.25 + e[3]) : 0.25) / Math.min(this.deg[a], this.deg[b]);
        const f = (l - want) / l * alpha * k; dx *= f; dy *= f;
        const ba = this.deg[a] / (this.deg[a] + this.deg[b]);
        VX[b] -= dx * ba; VY[b] -= dy * ba; VX[a] += dx * (1 - ba); VY[a] += dy * (1 - ba);
      }
      const gsum = new Map();
      for (let i = 0; i < N; i++) { const g = this.graph.nodes[i].g; let s = gsum.get(g); if (!s) gsum.set(g, s = [0, 0, 0]); s[0] += X[i]; s[1] += Y[i]; s[2]++; }
      for (let i = 0; i < N; i++) {
        const s = gsum.get(this.graph.nodes[i].g);
        VX[i] += (s[0] / s[2] - X[i]) * 0.03 * alpha - X[i] * 0.0015 * alpha;
        VY[i] += (s[1] / s[2] - Y[i]) * 0.03 * alpha - Y[i] * 0.0015 * alpha;
        if (this.fixed[i]) { VX[i] = VY[i] = 0; continue; }
        VX[i] *= 0.6; VY[i] *= 0.6; X[i] += VX[i]; Y[i] += VY[i];
      }
      this.alpha += (0 - this.alpha) * 0.0228;
    }

    loop() {
      if (this.raf) return;
      const frame = () => {
        this.raf = 0;
        if (!this.graph || !this.root.isConnected) return;
        if (this.alpha > 0.004) {
          const until = performance.now() + (this.n > 2000 ? 14 : 10);
          do this.tick(); while (performance.now() < until && this.alpha > 0.004 && this.n < 800);
          if (!this.fitted && this.alpha < 0.55) { this.fit(false); this.fitted = true; }
          this.dirty = true;
        }
        if (this.flight) this.fly();
        if (this.dirty) { this.draw(this.ctx, this.w, this.h, this.dpr); this.dirty = false; }
        if (this.alpha > 0.004 || this.flight) this.raf = requestAnimationFrame(frame);
      };
      this.raf = requestAnimationFrame(frame);
    }

    resize() {
      const r = this.root.getBoundingClientRect();
      this.dpr = Math.min(2, window.devicePixelRatio || 1); this.w = r.width; this.h = r.height;
      this.canvas.width = Math.round(r.width * this.dpr); this.canvas.height = Math.round(r.height * this.dpr);
      this.dirty = true; this.loop(); if (!this.raf) { this.draw(this.ctx, this.w, this.h, this.dpr); }
    }

    toScreen(x, y) { return [(x - this.cam.x) * this.cam.k + this.w / 2, (y - this.cam.y) * this.cam.k + this.h / 2]; }
    toWorld(sx, sy) { return [(sx - this.w / 2) / this.cam.k + this.cam.x, (sy - this.h / 2) / this.cam.k + this.cam.y]; }

    neighbours(i) { return new Set([i, ...(this.opts.refs ? this.adj[i] : this.adjImp[i])]); }

    draw(ctx, W, H, dpr, forExport) {
      if (!this.graph || !W) return;
      const isDark = this.isDark, cam = this.cam, N = this.n, X = this.X, Y = this.Y, R = this.R;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
      const bg = ctx.createRadialGradient(W * 0.5, H * 0.45, 0, W * 0.5, H * 0.5, Math.max(W, H) * 0.75);
      if (isDark) { bg.addColorStop(0, '#141a2e'); bg.addColorStop(0.55, '#0b0e19'); bg.addColorStop(1, '#05060b'); }
      else { bg.addColorStop(0, '#ffffff'); bg.addColorStop(0.6, '#f3f5fb'); bg.addColorStop(1, '#e6eaf3'); }
      ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
      if (isDark) {
        for (const s of this.stars) {
          const sx = ((s.x * W - cam.x * cam.k * 0.04 * s.d) % W + W) % W, sy = ((s.y * H - cam.y * cam.k * 0.04 * s.d) % H + H) % H;
          ctx.globalAlpha = s.a; ctx.fillStyle = '#cdd7ff'; ctx.fillRect(sx, sy, s.r, s.r);
        }
        ctx.globalAlpha = 1;
      }
      ctx.setTransform(dpr * cam.k, 0, 0, dpr * cam.k, dpr * (W / 2 - cam.x * cam.k), dpr * (H / 2 - cam.y * cam.k));
      const focus = this.sel >= 0 ? this.neighbours(this.sel) : this.focusSet || (this.hover >= 0 ? this.neighbours(this.hover) : null);
      const active = this.sel >= 0 ? this.sel : this.hover;
      const lw = 1 / cam.k;
      if (isDark) ctx.globalCompositeOperation = 'lighter';
      const edges = this.graph.edges;
      const want = (e) => (e[2] === 0 ? this.opts.imports : this.opts.refs) && !this.hidden(e[0]) && !this.hidden(e[1]);
      const buckets = new Map();
      for (const e of edges) {
        if (!want(e)) continue;
        const key = this.colors[e[0]] + (e[2] ? '|r' : e[3] < 0.5 ? '|f' : '|i');
        let b = buckets.get(key); if (!b) buckets.set(key, b = []); b.push(e);
      }
      const shown = this.opts.imports ? this.importCount : 0; const baseAlpha = (focus ? 0.05 : 1) * (isDark ? 0.34 : 0.3) * Math.min(1, Math.sqrt(900 / Math.max(1, shown + (this.opts.refs ? this.refCount * 0.3 : 0))));
      for (const [key, list] of buckets) {
        const [color, kind] = key.split('|');
        ctx.strokeStyle = color; ctx.globalAlpha = baseAlpha * (kind === 'r' ? 0.6 : kind === 'f' ? 0.35 : 1); ctx.lineWidth = lw * (kind === 'i' ? 0.9 : 0.6);
        ctx.beginPath();
        for (const e of list) { ctx.moveTo(X[e[0]], Y[e[0]]); ctx.lineTo(X[e[1]], Y[e[1]]); }
        ctx.stroke();
      }
      if (focus && active >= 0) {
        ctx.globalAlpha = isDark ? 0.85 : 0.7; ctx.lineWidth = lw * 1.6;
        for (const e of edges) {
          if ((e[0] !== active && e[1] !== active) || !want(e)) continue;
          ctx.strokeStyle = e[0] === active ? this.colors[e[1]] : this.colors[e[0]];
          ctx.beginPath(); ctx.moveTo(X[e[0]], Y[e[0]]); ctx.lineTo(X[e[1]], Y[e[1]]); ctx.stroke();
          if (e[2] === 0) this.arrow(ctx, e[0], e[1], lw);
        }
      } else if (this.focusSet) {
        ctx.globalAlpha = 0.9; ctx.lineWidth = lw * 1.8;
        for (const e of edges) {
          if (e[2] !== 0 || !this.focusSet.has(e[0]) || !this.focusSet.has(e[1])) continue;
          ctx.strokeStyle = isDark ? '#ff6b6b' : '#d42a2a';
          ctx.beginPath(); ctx.moveTo(X[e[0]], Y[e[0]]); ctx.lineTo(X[e[1]], Y[e[1]]); ctx.stroke(); this.arrow(ctx, e[0], e[1], lw);
        }
      }
      const minScreen = 0.6 / cam.k;
      {
        for (let i = 0; i < N; i++) {
          if (this.hidden(i)) continue;
          const r = Math.max(R[i], 2.4 / cam.k);
          const glow = 0.55 + Math.min(0.45, (this.graph.nodes[i].rank || 0));
          ctx.globalAlpha = (focus && !focus.has(i) ? 0.08 : glow) * (isDark ? 1 : 0.3);
          const s = r * 4.2; ctx.drawImage(this.sprite(this.colors[i]), X[i] - s / 2, Y[i] - s / 2, s, s);
        }
      }
      ctx.globalCompositeOperation = 'source-over';
      const byColor = new Map();
      for (let i = 0; i < N; i++) { if (this.hidden(i)) continue; const k = this.colors[i] + (focus && !focus.has(i) ? '|d' : ''); let b = byColor.get(k); if (!b) byColor.set(k, b = []); b.push(i); }
      for (const [key, list] of byColor) {
        const [color, dim] = key.split('|');
        ctx.globalAlpha = dim ? (isDark ? 0.18 : 0.15) : 1; ctx.fillStyle = isDark ? color : color;
        ctx.beginPath();
        for (const i of list) { const r = Math.max(minScreen, R[i] * (isDark ? 0.62 : 0.8), (isDark ? 1.3 : 2.3) / cam.k); ctx.moveTo(X[i] + r, Y[i]); ctx.arc(X[i], Y[i], r, 0, Math.PI * 2); }
        ctx.fill();
        if (!isDark && !dim) { ctx.strokeStyle = 'rgba(255,255,255,.9)'; ctx.lineWidth = lw * 0.8; ctx.stroke(); }
      }
      if (isDark) {
        ctx.fillStyle = '#ffffff'; ctx.globalAlpha = 0.85; ctx.beginPath();
        for (let i = 0; i < N; i++) { if (this.hidden(i) || (focus && !focus.has(i))) continue; const r = R[i] * 0.22; if (r * cam.k < 0.8) continue; ctx.moveTo(X[i] + r, Y[i]); ctx.arc(X[i], Y[i], r, 0, Math.PI * 2); }
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (active >= 0) {
        ctx.strokeStyle = isDark ? '#ffffff' : '#1f2328'; ctx.lineWidth = lw * 1.6;
        ctx.beginPath(); ctx.arc(X[active], Y[active], R[active] * (isDark ? 0.62 : 0.8) + 4 / cam.k, 0, Math.PI * 2); ctx.stroke();
      }
      if (this.opts.labels || forExport) this.labels(ctx, W, H, dpr, focus, active);
    }

    arrow(ctx, a, b, lw) {
      const X = this.X, Y = this.Y; const dx = X[b] - X[a], dy = Y[b] - Y[a]; const l = Math.hypot(dx, dy) || 1;
      const r = this.R[b] * (this.isDark ? 0.62 : 0.8) + 2 * lw; const ux = dx / l, uy = dy / l; const tx = X[b] - ux * r, ty = Y[b] - uy * r; const s = 6 * lw;
      ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(tx - ux * s - uy * s * 0.6, ty - uy * s + ux * s * 0.6); ctx.lineTo(tx - ux * s + uy * s * 0.6, ty - uy * s - ux * s * 0.6); ctx.closePath(); ctx.fillStyle = ctx.strokeStyle; ctx.fill();
    }

    labels(ctx, W, H, dpr, focus, active) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const cam = this.cam; const order = [];
      if (focus) { for (const i of [...focus].sort((a, b) => this.R[b] - this.R[a]).slice(0, 36)) order.push(i); if (active >= 0 && !order.includes(active)) order.unshift(active); } else {
        const idx = this.bySize.filter((i) => !this.hidden(i));
        const budget = Math.min(60, Math.round(12 + cam.k * 14));
        for (const i of idx) { if (order.length >= budget) break; if (this.R[i] * cam.k > 5 || order.length < 10) order.push(i); }
      }
      ctx.font = '500 11.5px Inter, "Segoe UI", system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
      const boxes = [];
      for (const i of order) {
        const [sx, sy] = this.toScreen(this.X[i], this.Y[i]);
        if (sx < -50 || sy < -20 || sx > W + 50 || sy > H + 20) continue;
        const text = base(this.graph.nodes[i].path); const w = ctx.measureText(text).width + 6; const y = sy + this.R[i] * cam.k * 0.7 + 4;
        const box = [sx - w / 2, y, sx + w / 2, y + 14];
        if (i !== active && boxes.some((b) => !(box[2] < b[0] || box[0] > b[2] || box[3] < b[1] || box[1] > b[3]))) continue;
        boxes.push(box);
        ctx.lineWidth = 3; ctx.strokeStyle = this.isDark ? 'rgba(5,6,11,.85)' : 'rgba(255,255,255,.92)'; ctx.strokeText(text, sx, y);
        ctx.fillStyle = i === active ? (this.isDark ? '#fff' : '#000') : (this.isDark ? 'rgba(226,232,255,.9)' : 'rgba(31,35,40,.88)'); ctx.fillText(text, sx, y);
      }
    }

    pick(sx, sy) {
      const [wx, wy] = this.toWorld(sx, sy); let best = -1, bd = Infinity;
      const slack = 6 / this.cam.k;
      for (let i = 0; i < this.n; i++) {
        if (this.hidden(i)) continue;
        const dx = this.X[i] - wx, dy = this.Y[i] - wy; const d = dx * dx + dy * dy; const r = this.R[i] * 0.8 + slack;
        if (d < r * r && d < bd) { bd = d; best = i; }
      }
      return best;
    }

    bind() {
      const c = this.canvas; let down = null;
      c.addEventListener('pointerdown', (e) => {
        c.setPointerCapture(e.pointerId);
        const r = c.getBoundingClientRect(); const sx = e.clientX - r.left, sy = e.clientY - r.top; const i = this.pick(sx, sy);
        down = { sx, sy, x: e.clientX, y: e.clientY, cam: { ...this.cam }, node: i, moved: false };
        if (i >= 0) { this.fixed[i] = 1; }
        c.classList.add('is-drag');
      });
      c.addEventListener('pointermove', (e) => {
        const r = c.getBoundingClientRect(); const sx = e.clientX - r.left, sy = e.clientY - r.top;
        if (down) {
          const dx = e.clientX - down.x, dy = e.clientY - down.y;
          if (Math.abs(dx) + Math.abs(dy) > 3) down.moved = true;
          if (down.node >= 0 && down.moved) { const [wx, wy] = this.toWorld(sx, sy); this.X[down.node] = wx; this.Y[down.node] = wy; this.reheat(0.12); }
          else if (down.node < 0) { this.cam.x = down.cam.x - dx / this.cam.k; this.cam.y = down.cam.y - dy / this.cam.k; this.dirty = true; this.loop(); }
          return;
        }
        if (!this.graph) return;
        const i = this.pick(sx, sy);
        c.classList.toggle('is-node', i >= 0);
        if (i !== this.hover) { this.hover = i; this.dirty = true; this.loop(); }
        if (i >= 0) {
          const n = this.graph.nodes[i];
          this.tip.replaceChildren(h('b', { text: n.path }), h('span', { text: `${n.lang} · ${fmt(n.lines)} lines · rank ${(n.rank * 100).toFixed(1)}` + (n.commits ? ` · ${n.commits} commits` : '') + ` · ${this.adj[i].length} links` }));
          this.tip.hidden = false; this.tip.style.left = Math.min(sx, this.w - 300) + 'px'; this.tip.style.top = Math.min(sy, this.h - 60) + 'px';
        } else this.tip.hidden = true;
      });
      const up = (e) => {
        if (!down) return;
        c.classList.remove('is-drag');
        if (down.node >= 0) { if (!down.moved) this.fixed[down.node] = 0; }
        if (!down.moved) { if (down.node >= 0) this.choose(down.node); else this.clear(); }
        down = null;
      };
      c.addEventListener('pointerup', up); c.addEventListener('pointercancel', up);
      c.addEventListener('pointerleave', () => { if (!down && this.hover !== -1) { this.hover = -1; this.tip.hidden = true; this.dirty = true; this.loop(); } });
      c.addEventListener('dblclick', (e) => { const r = c.getBoundingClientRect(); const i = this.pick(e.clientX - r.left, e.clientY - r.top); if (i >= 0) { this.fixed[i] = 0; this.flyTo(i, 4); } });
      c.addEventListener('wheel', (e) => {
        e.preventDefault();
        const r = c.getBoundingClientRect(); const sx = e.clientX - r.left, sy = e.clientY - r.top;
        const [wx, wy] = this.toWorld(sx, sy);
        const k = Math.max(0.03, Math.min(12, this.cam.k * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))));
        this.cam.k = k; this.cam.x = wx - (sx - this.w / 2) / k; this.cam.y = wy - (sy - this.h / 2) / k;
        this.flight = null; this.dirty = true; this.loop();
      }, { passive: false });
      this.search.addEventListener('input', debounce(() => this.find(this.search.value), 120));
      this.search.addEventListener('keydown', (e) => {
        const items = [...this.hits.querySelectorAll('button')]; let at = items.findIndex((b) => b.classList.contains('is-on'));
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; items.forEach((b, j) => b.classList.toggle('is-on', j === at)); }
        else if (e.key === 'Enter' && items.length) { (items[at] || items[0]).click(); }
        else if (e.key === 'Escape') { this.hits.hidden = true; this.search.blur(); }
      });
      this.search.addEventListener('blur', () => setTimeout(() => { this.hits.hidden = true; }, 180));
      this.search.addEventListener('focus', () => { if (this.hits.childElementCount) this.hits.hidden = false; });
    }

    async find(q) {
      q = q.trim();
      if (!q || !this.graph) { this.hits.hidden = true; return; }
      const low = q.toLowerCase();
      const files = [];
      this.graph.nodes.forEach((n, i) => { const p = n.path.toLowerCase(); const at = p.indexOf(low); if (at >= 0) files.push({ i, s: (base(p).startsWith(low) ? 0 : base(p).includes(low) ? 1 : 2) - (n.rank || 0) }); });
      files.sort((a, b) => a.s - b.s);
      const render = (symbols) => {
        const fileHits = files.slice(0, 8).map(({ i }) => { const n = this.graph.nodes[i]; return h('button', { onmousedown: (e) => e.preventDefault(), onclick: () => { this.hits.hidden = true; this.flyTo(i); this.choose(i); } }, h('i', { style: { background: this.colors[i] } }), h('b', { text: base(n.path) }), h('small', { text: n.path })); });
        const symHits = (symbols || []).slice(0, 8).map((s) => { const i = this.byPath.get(s.path); return h('button', { onmousedown: (e) => e.preventDefault(), onclick: () => { this.hits.hidden = true; if (i != null) { this.flyTo(i); this.choose(i, s.line); } } }, h('i', { class: 'sym', style: { background: i != null ? this.colors[i] : 'var(--ink-3)' } }), h('b', { text: (s.parent ? s.parent + '.' : '') + s.name + '  ' }), h('small', { text: `${s.kind} · ${s.path}:${s.line}` })); });
        const all = [...fileHits, ...symHits];
        this.hits.replaceChildren(...(all.length ? all : [h('div', { class: 'k-muted k-small', style: { padding: '8px' }, text: 'Nothing matches.' })]));
        if (all[0]) all[0].classList.add('is-on');
        this.hits.hidden = document.activeElement !== this.search;
      };
      render(null);
      const got = await api('api/search', { query: { repo: S.repo && S.repo.id, q } }).catch(() => null);
      if (got && this.search.value.trim() === q) render(got.symbols);
    }

    fit(animate) {
      if (!this.n) return;
      const xs = [], ys = [];
      for (let i = 0; i < this.n; i++) { if (!this.hidden(i)) { xs.push(this.X[i]); ys.push(this.Y[i]); } }
      if (!xs.length) return;
      xs.sort((a, b) => a - b); ys.sort((a, b) => a - b);
      const cut = Math.floor(xs.length * (xs.length > 50 ? 0.015 : 0)); const pad = 30;
      const minX = xs[cut] - pad, maxX = xs[xs.length - 1 - cut] + pad, minY = ys[cut] - pad, maxY = ys[ys.length - 1 - cut] + pad;
      const k = Math.min(6, 0.88 * Math.min(this.w / Math.max(1, maxX - minX), (this.h - 90) / Math.max(1, maxY - minY)));
      const target = { x: (minX + maxX) / 2, y: (minY + maxY) / 2 - 20 / k, k };
      if (animate) this.flight = { from: { ...this.cam }, to: target, t0: performance.now(), ms: 650 }; else this.cam = target;
      this.dirty = true; this.loop();
    }

    flyTo(i, k) {
      const near = [i, ...this.adjImp[i]];
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const j of near) { minX = Math.min(minX, this.X[j]); maxX = Math.max(maxX, this.X[j]); minY = Math.min(minY, this.Y[j]); maxY = Math.max(maxY, this.Y[j]); }
      const room = this.w > 760 ? this.w - 420 : this.w;
      const fitK = Math.min(0.8 * room / Math.max(60, maxX - minX), 0.8 * (this.h - 100) / Math.max(60, maxY - minY));
      const kk = Math.max(0.15, Math.min(k || 2.5, 2.5, fitK));
      const cx = near.length > 1 ? (minX + maxX) / 2 : this.X[i], cy = near.length > 1 ? (minY + maxY) / 2 : this.Y[i];
      this.flight = { from: { ...this.cam }, to: { x: cx + (this.w > 760 ? 200 / kk : 0), y: cy, k: kk }, t0: performance.now(), ms: 700 };
      this.loop();
    }

    fly() {
      const f = this.flight; const t = Math.min(1, (performance.now() - f.t0) / f.ms); const e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      const lk = Math.log(f.from.k) + (Math.log(f.to.k) - Math.log(f.from.k)) * e;
      this.cam = { x: f.from.x + (f.to.x - f.from.x) * e, y: f.from.y + (f.to.y - f.from.y) * e, k: Math.exp(lk) };
      this.dirty = true; if (t >= 1) this.flight = null;
    }

    clear() { this.sel = -1; this.focusSet = null; this.panel.classList.remove('is-open'); this.dirty = true; this.loop(); }

    highlight(paths) {
      const set = new Set(paths.map((p) => this.byPath.get(p)).filter((i) => i != null));
      this.sel = -1; this.focusSet = set; this.panel.classList.remove('is-open'); this.dirty = true;
      let x = 0, y = 0; for (const i of set) { x += this.X[i]; y += this.Y[i]; }
      if (set.size) this.flight = { from: { ...this.cam }, to: { x: x / set.size, y: y / set.size, k: Math.max(this.cam.k, 1.4) }, t0: performance.now(), ms: 700 };
      this.loop();
    }

    async choose(i, line) {
      this.sel = i; this.focusSet = null; this.dirty = true; this.loop();
      const n = this.graph.nodes[i];
      this.panel.replaceChildren(h('header', null, h('div', { class: 'k-row' }, h('span', { class: 'k-spin' }), h('h3', { class: 'k-grow', text: base(n.path) }))));
      this.panel.classList.add('is-open');
      const got = await guard(() => api('api/file', { query: { repo: S.repo.id, path: n.path } }));
      if (!got || this.sel !== i) return;
      this.panel.replaceChildren(...this.card(i, got, line));
      const hit = this.panel.querySelector('.is-hit'); if (hit) hit.scrollIntoView({ block: 'center' });
    }

    card(i, got, line) {
      const n = this.graph.nodes[i]; const f = got.file;
      const link = (path, extra) => { const j = this.byPath.get(path); return h('button', { title: path, onclick: () => { if (j != null) { this.flyTo(j); this.choose(j); } } }, h('i', { style: { background: j != null ? this.colors[j] : 'var(--ink-3)' } }), h('span', { text: path }), extra ? h('em', { class: 'k-muted', text: extra }) : null); };
      const classes = new Set(got.symbols.filter((s) => !['function', 'method', 'var', 'const', 'macro'].includes(s.kind)).map((s) => s.name));
      const outline = got.symbols.length ? h('div', { class: 'ca-outline' }, got.symbols.slice(0, 400).map((s) => h('div', { class: (line && s.line === line ? 'is-hit ' : '') + (s.parent && classes.has(s.parent) ? 'nest' : ''), title: (s.signature || s.name) + (s.doc ? '\n' + s.doc : '') }, h('em', { text: s.line }), h('span', { class: ['class', 'struct', 'interface', 'trait', 'enum', 'impl', 'type', 'record', 'object', 'module'].includes(s.kind) ? 'k-class' : 'k-fn', text: s.signature || `${s.kind} ${s.name}` })))) : h('div', { class: 'k-muted k-small', text: 'No symbols found in this file.' });
      const local = got.imports.filter((x) => x.targets.length);
      const external = [...new Set(got.imports.filter((x) => !x.targets.length).map((x) => x.spec))];
      const sec = (title, count, body) => h('section', { class: 'ca-sec' }, h('h4', null, title, count != null ? h('span', { text: '· ' + count }) : null), body);
      return [
        h('header', null,
          h('div', { class: 'k-row' }, h('i', { style: { width: '10px', height: '10px', borderRadius: '50%', background: this.colors[i], boxShadow: `0 0 10px ${this.colors[i]}`, flex: 'none' } }), h('h3', { class: 'k-grow', text: base(n.path) }), kit.badge(n.lang, 'info'), h('button', { class: 'k-btn k-btn--ghost', title: 'Close', text: '✕', onclick: () => this.clear() })),
          h('div', { class: 'dir', text: dir(n.path) || '(top level)' })),
        h('div', { class: 'body' },
          h('div', { class: 'ca-facts' }, [[fmt(f.lines), 'lines'], [fmt(f.complexity), 'complexity'], [(n.rank * 100).toFixed(1), 'rank'], [fmt(f.commits), 'commits']].map(([v, l]) => h('div', null, h('b', { text: v }), h('span', { text: l })))),
          sec('Outline', got.symbols.length, outline),
          sec('Imports', local.length, local.length ? h('div', { class: 'ca-links' }, local.flatMap((x) => x.targets.slice(0, 3).map((t) => link(t)))) : h('div', { class: 'k-muted k-small', text: 'No files of this repository.' })),
          external.length ? sec('External', external.length, h('div', { class: 'ca-links' }, h('div', { class: 'ext', text: external.slice(0, 24).join(', ') + (external.length > 24 ? ' …' : '') }))) : null,
          sec('Imported by', got.importers.length, got.importers.length ? h('div', { class: 'ca-links' }, got.importers.slice(0, 40).map((x) => link(x.path))) : h('div', { class: 'k-muted k-small', text: 'No file imports it.' })),
          got.uses.length || got.used_by.length ? sec('Linked by name', null, h('div', { class: 'ca-links' }, [...got.used_by.map((x) => link(x.path, 'uses it')), ...got.uses.map((x) => link(x.path, 'it uses'))].slice(0, 16))) : null),
      ];
    }

    async exportPng() {
      if (!this.graph) return;
      const scale = 2; const W = this.w, H = this.h;
      const c = document.createElement('canvas'); c.width = Math.round(W * scale); c.height = Math.round(H * scale);
      const ctx = c.getContext('2d');
      const keep = this.opts.labels; this.draw(ctx, W, H, scale, true); this.opts.labels = keep;
      ctx.setTransform(scale, 0, 0, scale, 0, 0); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
      const title = this.graph.repo.name; const sub = `${fmt(this.n)} files · ${fmt(this.graph.edges.length)} links · Code Atlas`;
      ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
      ctx.font = '650 22px Inter, "Segoe UI", system-ui, sans-serif'; ctx.fillStyle = this.isDark ? '#f1f4ff' : '#14171c'; ctx.fillText(title, 24, H - 44);
      ctx.font = '400 13px Inter, "Segoe UI", system-ui, sans-serif'; ctx.fillStyle = this.isDark ? 'rgba(200,210,240,.7)' : 'rgba(40,46,56,.65)'; ctx.fillText(sub, 24, H - 22);
      const blob = await new Promise((r) => c.toBlob(r, 'image/png'));
      if (!blob) { toast('Could not make the picture.', 'error'); return; }
      const got = await guard(() => api('api/export', { body: blob, query: { repo: S.repo.id } }));
      if (got) toast('Saved ' + got.path, 'ok', 7000);
    }
  }

  function setRepo(repo) {
    S.repo = repo;
    S.views = {};
    if (S.select) S.select.value = repo ? String(repo.id) : '';
    kit.subtitle(repo ? `${repo.root} · ${fmt(repo.files)} files · ${fmt(repo.lines)} lines · indexed ${new Date(repo.indexed_at * 1000).toLocaleString()}` : 'The shape of your code: a ranked map, its hotspots and cycles');
  }

  async function loadRepos(pick) {
    const got = await guard(() => api('api/repos'));
    if (!got) return;
    S.repos = got.repos;
    const chosen = S.repos.find((r) => String(r.id) === String(pick)) || S.repos.find((r) => S.repo && r.id === S.repo.id) || S.repos[0] || null;
    header();
    setRepo(chosen);
    for (const job of got.indexing || []) follow(job.id, job.title);
    render();
  }

  function header() {
    const buttons = [];
    if (S.repos.length) {
      S.select = h('select', { class: 'k-select', 'aria-label': 'Repository', onchange: () => { setRepo(S.repos.find((r) => String(r.id) === S.select.value)); render(); } }, S.repos.map((r) => h('option', { value: String(r.id), text: r.name })));
      buttons.push(S.select, h('button', { class: 'k-btn', title: 'Index it again (only changed files are read)', text: 'Refresh', onclick: () => S.repo && startIndex(S.repo.root) }));
    }
    buttons.push(h('button', { class: 'k-btn k-btn--primary', text: 'Index a folder…', onclick: async () => { const p = await kit.pickPath({ title: 'Choose a repository folder', start: S.repo ? S.repo.root : '' }); if (p) startIndex(p); } }));
    kit.actions(...buttons);
  }

  async function startIndex(path) {
    const got = await guard(() => api('api/index', { body: { path } }));
    if (got) follow(got.job, got.title);
  }

  const progress = h('div', { class: 'k-card ca-progress', hidden: true });
  async function follow(id, title) {
    const bar = h('i', { style: { width: '0%' } }); const msg = h('span', { class: 'k-muted k-small k-grow', text: 'Starting…' });
    progress.replaceChildren(h('div', { class: 'k-row' }, h('span', { class: 'k-spin' }), h('b', { text: title || 'Indexing' }), h('span', { class: 'k-grow' }), h('button', { class: 'k-btn k-btn--ghost', text: 'Stop', onclick: () => guard(() => api('api/_kit/jobs/' + id + '/cancel', { method: 'POST' })) })), h('div', { class: 'k-bar' }, bar), h('div', { class: 'k-row' }, msg));
    progress.hidden = false;
    if (!progress.isConnected) app.prepend(progress);
    const job = await kit.watchJob(id, (j) => { msg.textContent = j.message || j.state; bar.style.width = (j.total ? Math.round(100 * j.done / j.total) : 6) + '%'; }).catch((e) => { toast(e.message, 'error'); return null; });
    progress.hidden = true;
    if (!job) return;
    if (job.state === 'done') { toast((job.text || 'Indexed.').split('\n')[0], 'ok', 6000); const root = (job.text || '').match(/^Indexed ([^:]+):/); await loadRepos(); const r = root && S.repos.find((x) => x.name === root[1]); if (r) { setRepo(r); render(); } }
    else toast(job.text || 'Indexing ' + job.state, job.state === 'cancelled' ? 'info' : 'error', 8000);
  }

  function hero() {
    const input = h('input', { class: 'k-input', placeholder: 'C:\\code\\my-app  or  ~/src/project', 'aria-label': 'Repository folder' });
    const go = () => { if (input.value.trim()) startIndex(input.value.trim()); else input.focus(); };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
    return h('div', { class: 'ca-hero' },
      h('div', { class: 'ca-orbits' }, h('i'), h('i'), h('i')),
      h('h2', { text: 'Map a repository' }),
      h('p', { text: 'Code Atlas reads a code folder (12 languages), ranks its files by how much the rest depends on them, and draws it as a galaxy you can explore. Your agent gets a compact repo map, symbol search, references, cycles, hotspots and dead code. Nothing leaves this PC.' }),
      h('div', { class: 'k-row' }, input, h('button', { class: 'k-btn', text: 'Browse…', onclick: async () => { const p = await kit.pickPath({ title: 'Choose a repository folder' }); if (p) { input.value = p; go(); } } }), h('button', { class: 'k-btn k-btn--primary', text: 'Index it', onclick: go })),
      h('div', { class: 'ca-tips' }, ['Python', 'TypeScript', 'JavaScript', 'Go', 'Rust', 'Java', 'Kotlin', 'C#', 'C/C++', 'Ruby', 'PHP'].map((l) => kit.badge(l))));
  }

  let tabsShown = false;
  function render() {
    for (const el of [...app.children]) if (el !== progress) el.remove();
    if (!S.repo) { document.getElementById('k-tabs').hidden = true; tabsShown = false; app.append(hero()); return; }
    if (!tabsShown) { tabsShown = true; kit.tabs([['galaxy', 'Galaxy'], ['hotspots', 'Hotspots'], ['cycles', 'Cycles'], ['stats', 'Stats']], (id) => { S.tab = id; show(); }); }
    else show();
  }

  async function show() {
    for (const el of [...app.children]) if (el !== progress) el.remove();
    const repo = S.repo; if (!repo) return;
    const tab = S.tab;
    if (tab === 'galaxy') {
      if (!S.galaxy) S.galaxy = new Galaxy();
      app.append(S.galaxy.root);
      if (!S.galaxy.graph || S.galaxy.graph.repo.id !== repo.id || S.galaxy.graph.stamp !== repo.indexed_at) {
        const g = await guard(() => api('api/graph', { query: { repo: repo.id } }));
        if (!g || S.repo !== repo) return;
        g.stamp = repo.indexed_at;
        S.galaxy.resize(); S.galaxy.load(g);
      } else S.galaxy.resize();
      if (S.pending) {
        const p = S.pending; S.pending = null; const i = S.galaxy.byPath.get(p.path);
        const go = () => { if (p.cycle) S.galaxy.highlight(p.cycle); else if (i != null) { S.galaxy.flyTo(i); S.galaxy.choose(i); } };
        const settled = () => (S.galaxy.alpha > 0.01 ? setTimeout(settled, 250) : go());
        p.settle ? settled() : go();
      }
      return;
    }
    const spin = h('div', { class: 'k-empty' }, h('span', { class: 'k-spin' }));
    app.append(spin);
    const view = await ({ hotspots: hotspotsView, cycles: cyclesView, stats: statsView })[tab](repo);
    spin.remove();
    if (view && S.tab === tab && S.repo === repo) app.append(view);
  }

  function openInGalaxy(path, cycle) { S.pending = { path, cycle }; document.querySelector('#k-tabs [data-id="galaxy"]').click(); }
  const pathCell = (p) => h('span', { class: 'ca-path', title: 'Show in the galaxy', text: p, onclick: () => openInGalaxy(p) });

  async function hotspotsView(repo) {
    const got = await guard(() => api('api/hotspots', { query: { repo: repo.id } }));
    if (!got) return null;
    if (!got.files.length) return kit.empty('No files to rank yet.', 'Index the repository again.');
    const files = got.files.slice(0, 120);
    const plot = scatter(files, got.history);
    return h('div', { style: { display: 'grid', gap: '16px' } },
      h('div', { class: 'k-card' }, h('h2', null, got.history ? 'Where change meets complexity' : 'Where size meets complexity', h('span', { class: 'k-grow' }), kit.badge(got.history ? `git: last ${repo.churn_days} days` : 'no git history', got.history ? 'info' : 'warn')),
        h('p', { class: 'k-muted k-small', style: { margin: '0 0 8px' }, text: got.history ? 'Each dot is a file: right = more complex, up = changed more often, bigger = more lines. The top-right corner is where bugs and slow changes live.' : 'Each dot is a file: right = more complex, up = more code. Index a git repository to weigh in how often files change.' }), plot),
      h('div', { class: 'k-card' }, h('h2', { text: 'Ranked hotspots' }), kit.table(files, [
        { label: 'Score', render: (r) => h('div', { class: 'ca-score' }, h('b', { text: r.score }), kit.bar(r.score, 100)) },
        { label: 'File', render: (r) => pathCell(r.path) },
        ...(got.history ? [{ label: 'Commits', key: 'commits', num: true }, { label: 'Lines changed', render: (r) => fmt(r.churn), num: true }, { label: 'Authors', key: 'authors', num: true }] : []),
        { label: 'Lines', render: (r) => fmt(r.lines), num: true }, { label: 'Complexity', key: 'complexity', num: true }], { height: '520px' })));
  }

  function scatter(files, history) {
    const NS = 'http://www.w3.org/2000/svg'; const s = (tag, attrs, ...kids) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v); for (const kid of kids) el.append(kid); return el; };
    const W = 900, H = 340, L = 54, B = 34, T = 14, Rt = 16;
    const xs = files.map((f) => Math.log10(1 + f.cx)), ys = files.map((f) => history ? Math.log10(1 + f.commits) : Math.log10(1 + f.sloc));
    const x0 = Math.min(...xs) * 0.9, y0 = Math.min(...ys) * 0.85; const xmax = Math.max(...xs, x0 + 0.1) * 1.04, ymax = Math.max(...ys, y0 + 0.1) * 1.06; const lmax = Math.max(...files.map((f) => f.lines), 1);
    const px = (v) => L + (W - L - Rt) * (v - x0) / (xmax - x0), py = (v) => H - B - (H - B - T) * (v - y0) / (ymax - y0);
    const svg = s('svg', { class: 'ca-plot', viewBox: `0 0 ${W} ${H}` });
    svg.append(s('rect', { class: 'zone', x: px(x0 + (xmax - x0) * 0.6), y: T, width: W - Rt - px(x0 + (xmax - x0) * 0.6), height: py(y0 + (ymax - y0) * 0.6) - T }), s('text', { class: 'zone-label', x: px(x0 + (xmax - x0) * 0.6) + 8, y: T + 16 }, 'HOTSPOTS'));
    for (let k = 1; k <= 4; k++) { const gx = px(x0 + (xmax - x0) * k / 4), gy = py(y0 + (ymax - y0) * k / 4); svg.append(s('line', { class: 'grid', x1: gx, x2: gx, y1: T, y2: H - B }), s('line', { class: 'grid', x1: L, x2: W - Rt, y1: gy, y2: gy })); }
    svg.append(s('line', { class: 'axis', x1: L, x2: W - Rt, y1: H - B, y2: H - B }), s('line', { class: 'axis', x1: L, x2: L, y1: T, y2: H - B }));
    svg.append(s('text', { x: (L + W) / 2, y: H - 8, 'text-anchor': 'middle' }, 'complexity →'), s('text', { x: 14, y: (T + H - B) / 2, transform: `rotate(-90 14 ${(T + H - B) / 2})`, 'text-anchor': 'middle' }, history ? 'commits →' : 'code lines →'));
    files.slice().reverse().forEach((f) => {
      const i = files.indexOf(f); const t = 1 - i / Math.max(1, files.length - 1);
      const color = `hsl(${(48 - 48 * t).toFixed(0)} 95% ${dark() ? 58 : 46}%)`;
      const c = s('circle', { cx: px(xs[i]), cy: py(ys[i]), r: 3 + 13 * Math.sqrt(f.lines / lmax), fill: color, 'fill-opacity': 0.78 }, s('title', null, `${f.path}\nscore ${f.score} · ${f.commits} commits · ${fmt(f.lines)} lines · complexity ${f.complexity}`));
      c.addEventListener('click', () => openInGalaxy(f.path));
      svg.append(c);
    });
    return svg;
  }

  async function cyclesView(repo) {
    const got = await guard(() => api('api/cycles', { query: { repo: repo.id } }));
    if (!got) return null;
    if (!got.cycles.length) return h('div', { class: 'k-card ca-ok' }, h('div', { class: 'ring', text: '✓' }), h('h2', { text: 'No import cycles' }), h('p', { class: 'k-muted', style: { margin: 0 }, text: `Every import in ${repo.name} points one way. Nice and layered.` }));
    return h('div', { class: 'ca-cycles' },
      h('div', { class: 'k-card' }, h('h2', null, `${got.cycles.length} import cycle${got.cycles.length === 1 ? '' : 's'}`, kit.badge('fix these first', 'bad')), h('p', { class: 'k-muted k-small', style: { margin: '6px 0 0' }, text: 'Files in a cycle import each other, directly or through others: they can only be understood, tested and changed together. Break a loop by moving the shared part into its own file.' })),
      got.cycles.map((c, n) => h('div', { class: 'k-card ca-cycle' },
        h('div', { class: 'k-row' }, h('h3', { class: 'k-grow', text: `Cycle ${n + 1} · ${c.size} files` }), h('button', { class: 'k-btn', text: 'Show in galaxy', onclick: () => openInGalaxy(c.files[0], c.files) })),
        h('div', { class: 'ca-loop' }, c.cycle.flatMap((p, j) => [j ? h('span', { class: 'arrow', text: '→' }) : null, h('span', { class: 'ca-node', title: p, text: base(p), onclick: () => openInGalaxy(p) })])),
        c.size > c.cycle.length - 1 ? h('div', { class: 'k-muted k-small', text: 'Also in this group: ' + c.files.filter((f) => !c.cycle.includes(f)).slice(0, 12).join(', ') + (c.size > 13 ? ' …' : '') }) : null)));
  }

  async function statsView(repo) {
    const st = await guard(() => api('api/stats', { query: { repo: repo.id } }));
    if (!st) return null;
    const t = st.totals; const isDark = dark();
    const tile = (v, l) => h('div', { class: 'ca-tile' }, h('b', { text: v }), h('span', { text: l }));
    const total = Math.max(1, t.lines);
    return h('div', { style: { display: 'grid', gap: '16px' } },
      h('div', { class: 'ca-cards' }, tile(fmt(t.files), 'files'), tile(fmt(t.lines), 'lines'), tile(fmt(t.sloc), 'lines of code'), tile(fmt(t.symbols), 'symbols'), tile(fmt(st.languages.length), 'languages'), tile(fmt(repo.cycles), 'import cycles')),
      h('div', { class: 'k-card' }, h('h2', { text: 'Languages' }), h('div', { class: 'ca-langbar' }, st.languages.map((l) => h('i', { title: `${l.lang}: ${fmt(l.lines)} lines`, style: { width: (100 * (l.lines || 0) / total) + '%', background: langColor(l.lang, isDark) } }))),
        h('div', { class: 'ca-langs' }, st.languages.map((l) => h('span', null, h('i', { style: { background: langColor(l.lang, isDark) } }), `${l.lang} ${Math.round(100 * (l.lines || 0) / total)}%`))),
        h('div', { style: { marginTop: '12px' } }, kit.table(st.languages, [{ label: 'Language', key: 'lang' }, { label: 'Files', key: 'files', num: true }, { label: 'Lines', render: (r) => fmt(r.lines), num: true }, { label: 'Code', render: (r) => fmt(r.sloc), num: true }, { label: 'Symbols', render: (r) => fmt(r.symbols), num: true }, { label: 'Complexity', render: (r) => fmt(r.complexity), num: true }]))),
      h('div', { class: 'ca-two' },
        h('div', { class: 'k-card' }, h('h2', { text: 'Most central files' }), h('p', { class: 'k-muted k-small', style: { margin: '0 0 8px' }, text: 'PageRank over imports and name references: read these first.' }), kit.table(st.central, [{ label: 'File', render: (r) => pathCell(r.path) }, { label: 'Rank', render: (r) => (100 * r.rank / Math.max(1e-9, st.central[0].rank)).toFixed(0), num: true }, { label: 'Lines', render: (r) => fmt(r.lines), num: true }])),
        h('div', { class: 'k-card' }, h('h2', { text: 'Biggest files' }), h('p', { class: 'k-muted k-small', style: { margin: '0 0 8px' }, text: 'Candidates to split.' }), kit.table(st.biggest, [{ label: 'File', render: (r) => pathCell(r.path) }, { label: 'Lines', render: (r) => fmt(r.lines), num: true }, { label: 'Complexity', key: 'complexity', num: true }])),
        h('div', { class: 'k-card' }, h('h2', { text: 'Most imported' }), kit.table(st.imported, [{ label: 'File', render: (r) => pathCell(r.path) }, { label: 'Importers', key: 'importers', num: true }], { empty: 'No imports between files were found.' })),
        h('div', { class: 'k-card' }, h('h2', { text: 'Folders' }), kit.table(st.folders, [{ label: 'Folder', key: 'folder' }, { label: 'Files', key: 'files', num: true }, { label: 'Lines', render: (r) => fmt(r.lines), num: true }, { label: 'Share', render: (r) => kit.bar(r.lines, total) }]))));
  }

  const deep = /^#galaxy@(.+)$/.exec(location.hash); // #galaxy@app/main.py opens the galaxy on that file once the layout settles
  if (deep) { S.pending = { path: decodeURIComponent(deep[1]), settle: true }; history.replaceState(null, '', '#galaxy'); }
  loadRepos();
})();
