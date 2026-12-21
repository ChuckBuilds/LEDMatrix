/**
 * layoutEditor() — Alpine component for /composer/layout/.
 *
 * Move and restyle the elements of an installed plugin by pointing at them.
 *
 * Every edit is a value under the plugin's `customization` config block --
 * the same keys the style-editor widget writes, documented in
 * docs/PLUGIN_ELEMENT_STYLING.md -- so the plugin's code is never changed and
 * saving goes through the ordinary POST /api/v3/plugins/config.
 *
 * The picture is the plugin's real output, rendered on the server by
 * src/plugin_system/layout_preview.py. Element boxes come from the same
 * module: it re-renders with one element changed at a time and diffs.
 *
 * `changes` holds only what the user touched, shaped like the customization
 * block. It is sent as an overlay for every preview and is the whole body of
 * the save, so untouched settings are never rewritten.
 */
/* eslint-disable security/detect-object-injection --
   Keys here are element and field names out of the plugin's own schema,
   walked through getPath/setPath, which refuse __proto__/constructor. */

(function () {
  'use strict';

  const UNSAFE_KEYS = new Set(['__proto__', 'constructor', 'prototype']);
  const PRESET_SIZES = [[64, 32], [128, 32], [128, 64], [192, 48], [256, 64]];

  function getPath(obj, path) {
    let cur = obj;
    for (const k of path) {
      if (cur === null || typeof cur !== 'object' || UNSAFE_KEYS.has(k)) return undefined;
      if (!Object.hasOwn(cur, k)) return undefined;
      // nosemgrep: javascript.lang.security.audit.prototype-pollution.prototype-pollution-loop.prototype-pollution-loop -- a read, own properties only, and __proto__/constructor/prototype are refused above.
      cur = cur[k];
    }
    return cur;
  }

  function setPath(obj, path, value) {
    let cur = obj;
    for (let i = 0; i < path.length - 1; i++) {
      const k = path[i];
      if (UNSAFE_KEYS.has(k)) return;
      if (cur[k] === null || typeof cur[k] !== 'object' || Array.isArray(cur[k])) cur[k] = {};
      // nosemgrep: javascript.lang.security.audit.prototype-pollution.prototype-pollution-loop.prototype-pollution-loop -- __proto__/constructor/prototype are refused above, so every step is an own data property.
      cur = cur[k];
    }
    const last = path[path.length - 1];
    if (!UNSAFE_KEYS.has(last)) cur[last] = value;
  }

  function deepMerge(base, over) {
    const out = JSON.parse(JSON.stringify(base || {}));
    for (const [k, v] of Object.entries(over || {})) {
      if (UNSAFE_KEYS.has(k)) continue;
      if (v && typeof v === 'object' && !Array.isArray(v) && out[k] && typeof out[k] === 'object' && !Array.isArray(out[k])) {
        out[k] = deepMerge(out[k], v);
      } else {
        out[k] = JSON.parse(JSON.stringify(v));
      }
    }
    return out;
  }

  function area(b) { return b ? Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]) : 0; }
  function intersect(a, b) {
    if (!a || !b) return 0;
    return area([Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.min(a[2], b[2]), Math.min(a[3], b[3])]);
  }
  function iou(a, b) {
    const i = intersect(a, b);
    return i ? i / (area(a) + area(b) - i) : 0;
  }
  function humanize(key) {
    return String(key).replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
  }

  window.layoutEditor = function layoutEditor(initialPluginId) {
    return {
      plugins: [],
      panel: { width: 128, height: 32 },
      pluginId: initialPluginId || '',
      modes: [],
      mode: '',
      sizes: [],
      sizeKey: '',
      width: 128,
      height: 32,
      scale: 6,
      image: null,
      elements: { style: {}, layout: {}, modes: [] },
      styleModes: [],
      styleMode: null,
      saved: {},
      changes: {},
      items: [],
      links: {},
      located: {},
      layouts: [],
      layoutId: 'default/default',
      activeLayout: '',
      layoutNotes: [],
      saveAsOpen: false,
      saveAsName: '',
      saveAsDescription: '',
      saveAsExists: false,
      confirmDelete: false,
      selectedId: null,
      hoverId: null,
      scope: 'all',
      fonts: [],
      loading: false,
      loadingText: '',
      busy: false,
      status: '',
      statusClass: 'text-gray-400',
      error: '',
      hasFixtures: false,
      _drag: null,
      _seq: 0,
      _timer: null,
      _pendingProbe: false,

      get dirty() { return Object.keys(this.changes).length > 0; },
      get selected() { return this.items.find((i) => i.id === this.selectedId) || null; },
      get currentLayout() { return this.layouts.find((l) => l.id === this.layoutId) || null; },

      // ── Setup ────────────────────────────────────────────────────────
      async init() {
        window.addEventListener('keydown', (e) => this.onKey(e));
        window.addEventListener('beforeunload', (e) => {
          if (this.dirty) { e.preventDefault(); e.returnValue = ''; }
        });
        window.addEventListener('resize', () => { this.fitScale(); this.draw(); });
        this.loadFonts();
        try {
          const res = await fetch('/composer/api/layout/plugins');
          const data = await res.json();
          this.panel = data.panel || this.panel;
          // Re-set the id once the options exist, or the <select> shows blank.
          const id = this.pluginId;
          this.plugins = data.plugins || [];
          this.pluginId = '';
          await this.$nextTick();
          this.pluginId = id;
        } catch {
          this.setStatus('Could not list plugins', 'error');
        }
        this.buildSizes();
        if (this.pluginId) this.selectPlugin();
      },

      buildSizes() {
        const seen = new Set();
        const out = [];
        // biome-ignore lint/correctness/useQwikValidLexicalScope: not Qwik -- this is an Alpine.js component, and the rule is about Qwik's $() serialization boundary, which does not exist here.
        const add = (w, h, label) => {
          const key = w + 'x' + h;
          if (seen.has(key)) return;
          seen.add(key);
          out.push({ key, w, h, label });
        };
        add(this.panel.width, this.panel.height, this.panel.width + '×' + this.panel.height + ' (your panel)');
        for (const [w, h] of PRESET_SIZES) add(w, h, w + '×' + h);
        this.sizes = out;
        this.sizeKey = out[0].key;
      },

      async loadFonts() {
        try {
          const res = await fetch('/api/v3/fonts/catalog');
          const payload = await res.json();
          const catalog = (payload && payload.data && payload.data.catalog) || {};
          this.fonts = Object.values(catalog).map((e) => ({
            filename: e.filename,
            label: e.display_name || e.filename,
            scalable: e.scalable !== false,
            nativeSize: e.native_size || null,
          })).filter((f) => f.filename).sort((a, b) => a.label.localeCompare(b.label));
        } catch {
          this.fonts = [];
        }
      },

      selectPlugin() {
        if (this.dirty && !window.confirm('Discard unsaved changes to this plugin?')) return;
        this.changes = {};
        this.items = [];
        this.located = {};
        this.selectedId = null;
        this.mode = '';
        this.modes = [];
        this.scope = 'all';
        this.image = null;
        const url = this.pluginId ? '/composer/layout/' + encodeURIComponent(this.pluginId) : '/composer/layout/';
        window.history.replaceState(null, '', url);
        this.layoutNotes = [];
        this.layoutId = '';
        if (this.pluginId) {
          this.loadScreen(true);
          this.loadLayouts();
        }
      },

      // ── Rendering ────────────────────────────────────────────────────
      scheduleRender(probe) {
        this._pendingProbe = this._pendingProbe || probe;
        clearTimeout(this._timer);
        this._timer = setTimeout(() => {
          const p = this._pendingProbe;
          this._pendingProbe = false;
          this.loadScreen(p);
        }, probe ? 500 : 250);
      },

      async loadScreen(probe) {
        if (!this.pluginId) return;
        const size = this.sizes.find((s) => s.key === this.sizeKey) || { w: this.panel.width, h: this.panel.height };
        const seq = ++this._seq;
        this.loading = true;
        this.loadingText = probe ? 'Finding elements…' : 'Rendering…';
        this.error = '';
        let data;
        try {
          const res = await fetch('/composer/api/layout/' + encodeURIComponent(this.pluginId) + '/render', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              mode: this.mode || null,
              width: size.w,
              height: size.h,
              customization: this.changes,
              probe: !!probe,
            }),
          });
          data = await res.json();
          if (!res.ok || data.status !== 'success') throw new Error(data.message || ('HTTP ' + res.status));
        } catch (e) {
          if (seq === this._seq) {
            this.loading = false;
            this.error = 'Preview failed: ' + e.message;
          }
          return;
        }
        if (seq !== this._seq) return;  // a newer request superseded this one

        this.width = data.width;
        this.height = data.height;
        this.modes = data.modes || [];
        this.mode = data.mode;
        this.styleModes = data.style_modes || [];
        this.styleMode = data.style_mode || null;
        if (!this.styleMode) this.scope = 'all';
        this.hasFixtures = !!data.has_fixtures;
        this.saved = data.saved_customization || {};
        if (probe) {
          this.elements = data.elements || { style: {}, layout: {}, modes: [] };
          this.links = data.links || {};
          this.buildItems(data.boxes || { style: {}, layout: {} });
        }
        const img = new Image();
        img.onload = () => {
          if (seq !== this._seq) return;
          this.image = img;
          this.loading = false;
          this.fitScale();
          this.draw();
        };
        img.src = 'data:image/png;base64,' + data.image;
      },

      /**
       * One selectable item per layout element, with the style element of
       * the same name (or the same footprint) folded into it; style elements
       * that match nothing become items of their own.
       */
      buildItems(boxes) {
        const items = [];
        for (const key of Object.keys(this.elements.layout || {})) {
          items.push({ id: 'L:' + key, label: humanize(key), layoutKey: key, styleKey: null,
                       box: (boxes.layout || {})[key] || null });
        }
        for (const key of Object.keys(this.elements.style || {})) {
          const box = (boxes.style || {})[key] || null;
          // Fold a style into the one element it draws, or its namesake.
          const drawn = this.links[key] || [];
          const twin = items.find((it) => !it.styleKey && (
            it.layoutKey === key
            || (drawn.length === 1 && drawn[0] === it.layoutKey)
            || (box && it.box && iou(box, it.box) > 0.8)));
          if (twin) {
            twin.styleKey = key;
            if (!twin.box) twin.box = box;
            twin.styleBox = box;
          } else {
            items.push({ id: 'S:' + key, label: humanize(key), layoutKey: null, styleKey: key, box, styleBox: box });
          }
        }
        this.items = items;
        if (this.selectedId && !this.selected) this.selectedId = null;
      },

      // ── Values ───────────────────────────────────────────────────────
      _basePath(kind, key, field) {
        return kind === 'layout' ? ['layout', key, field] : [key, field];
      },
      _writePath(kind, key, field) {
        const base = this._basePath(kind, key, field);
        return (this.scope === 'mode' && this.styleMode) ? ['modes', this.styleMode, ...base] : base;
      },
      _effective(kind, key, field, fallback) {
        const base = this._basePath(kind, key, field);
        if (this.styleMode) {
          const modePath = ['modes', this.styleMode, ...base];
          const mv = getPath(this.changes, modePath) ?? getPath(this.saved, modePath);
          if (mv !== undefined && mv !== null) return mv;
        }
        const v = getPath(this.changes, base) ?? getPath(this.saved, base);
        if (v !== undefined && v !== null) return v;
        return fallback;
      },

      styleProp(sk, f) { return getPath(this.elements.style, [sk, f]) || null; },
      layoutProp(lk, f) { return getPath(this.elements.layout, [lk, f]) || {}; },
      layoutFieldNames(lk) { return Object.keys(getPath(this.elements.layout, [lk]) || {}); },
      styleValue(sk, f) {
        const prop = this.styleProp(sk, f) || {};
        return this._effective('style', sk, f, prop.default ?? null);
      },
      layoutValue(lk, f) {
        const prop = this.layoutProp(lk, f);
        return this._effective('layout', lk, f, prop.default ?? (f === 'scale' ? 1 : 0));
      },

      setStyle(sk, f, value, reprobe) {
        this.layoutId = '';
        if (value === undefined || (typeof value === 'number' && !Number.isFinite(value))) return;
        setPath(this.changes, this._writePath('style', sk, f), value);
        this.changes = { ...this.changes };
        this.scheduleRender(reprobe);
      },

      setLayout(lk, f, value, reprobe) {
        this.layoutId = '';
        if (typeof value !== 'number' || !Number.isFinite(value)) return;
        const before = this.layoutValue(lk, f);
        setPath(this.changes, this._writePath('layout', lk, f), value);
        this.changes = { ...this.changes };
        // Move the boxes now; the server render that follows confirms it.
        const delta = value - before;
        if (delta && f.endsWith('_offset')) {
          const vertical = f.startsWith('y');
          for (const it of this.items) {
            if (it.layoutKey === lk && it.box && (f === 'x_offset' || f === 'y_offset')) {
              it.box = vertical
                ? [it.box[0], it.box[1] + delta, it.box[2], it.box[3] + delta]
                : [it.box[0] + delta, it.box[1], it.box[2] + delta, it.box[3]];
            }
          }
        }
        this.draw();
        this.scheduleRender(reprobe);
      },

      resetItem(it) {
        if (it.layoutKey) {
          for (const f of this.layoutFieldNames(it.layoutKey)) {
            const def = this.layoutProp(it.layoutKey, f).default;
            setPath(this.changes, this._writePath('layout', it.layoutKey, f),
              this.scope === 'mode' ? null : (def ?? (f === 'scale' ? 1 : 0)));
          }
        }
        for (const sk of this.styleKeysFor(it)) {
          for (const f of Object.keys(getPath(this.elements.style, [sk]) || {})) {
            const def = (this.styleProp(sk, f) || {}).default;
            setPath(this.changes, this._writePath('style', sk, f), this.scope === 'mode' ? null : (def ?? null));
          }
        }
        this.changes = { ...this.changes };
        this.scheduleRender(true);
      },

      itemChanged(it) {
        if (it.layoutKey && (getPath(this.changes, ['layout', it.layoutKey]) || this._modeChanged(['layout', it.layoutKey]))) return true;
        return !!(it.styleKey && (getPath(this.changes, [it.styleKey]) || this._modeChanged([it.styleKey])));
      },
      _modeChanged(sub) {
        const modes = this.changes.modes || {};
        return Object.keys(modes).some((m) => getPath(modes, [m, ...sub]) !== undefined);
      },

      /** Style elements that draw inside this item: its own first, then any
       *  whose detected area covers most of it (e.g. one text style shared by
       *  the status line and the date). */
      styleKeysFor(it) {
        if (!it) return [];
        const keys = it.styleKey ? [it.styleKey] : [];
        if (it.layoutKey) {
          for (const [sk, drawn] of Object.entries(this.links || {})) {
            if (!keys.includes(sk) && (drawn || []).includes(it.layoutKey)) keys.push(sk);
          }
        }
        return keys;
      },

      /** Other elements a text style also draws, by pixel (see links). */
      sharedWith(sk, it) {
        return (this.links[sk] || [])
          .filter((lk) => !it || lk !== it.layoutKey)
          .map((lk) => humanize(lk));
      },

      fontsWith(current) {
        if (!current || this.fonts.some((f) => f.filename === current)) return this.fonts;
        return [{ filename: current, label: current, scalable: true }, ...this.fonts];
      },
      fixedSize(sk) {
        const f = this.fonts.find((x) => x.filename === this.styleValue(sk, 'font'));
        return f && !f.scalable ? f.nativeSize : null;
      },

      fieldLabel(f) {
        return { x_offset: 'Move right', y_offset: 'Move down', scale: 'Scale' }[f] || humanize(f.replace(/_offset$/, ' offset'));
      },
      humanize,
      toHex(rgb) {
        if (!Array.isArray(rgb) || rgb.length < 3) return '#ffffff';
        return '#' + rgb.slice(0, 3).map((c) => Math.max(0, Math.min(255, c | 0)).toString(16).padStart(2, '0')).join('');
      },
      fromHex(hex) {
        const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || '');
        return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : undefined;
      },

      // ── Drawing ──────────────────────────────────────────────────────
      fitScale() {
        const main = this.$refs.main;
        const avail = main ? main.clientWidth - 48 : 800;
        this.scale = Math.max(2, Math.min(12, Math.floor(avail / Math.max(1, this.width)), Math.floor(420 / Math.max(1, this.height))));
      },

      draw() {
        const c = this.$refs.canvas;
        const o = this.$refs.overlay;
        if (!c || !o) return;
        const s = this.scale;
        const W = this.width * s;
        const H = this.height * s;
        for (const cv of [c, o]) {
          if (cv.width !== W) cv.width = W;
          if (cv.height !== H) cv.height = H;
        }
        const ctx = c.getContext('2d');
        ctx.imageSmoothingEnabled = false;
        ctx.fillStyle = '#000';
        ctx.fillRect(0, 0, W, H);
        if (this.image) {
          ctx.drawImage(this.image, 0, 0, W, H);
          const d = this._drag;
          if (d && d.box && (d.dx || d.dy)) {
            // Lift the element's pixels and draw them at the drag position.
            const [x0, y0, x1, y1] = d.box;
            ctx.fillStyle = '#000';
            ctx.fillRect(x0 * s, y0 * s, (x1 - x0) * s, (y1 - y0) * s);
            ctx.drawImage(this.image, x0, y0, x1 - x0, y1 - y0, (x0 + d.dx) * s, (y0 + d.dy) * s, (x1 - x0) * s, (y1 - y0) * s);
          }
        }
        if (s >= 6) {
          ctx.strokeStyle = 'rgba(255,255,255,0.05)';
          ctx.lineWidth = 1;
          ctx.beginPath();
          for (let x = 0; x <= this.width; x++) { ctx.moveTo(x * s + 0.5, 0); ctx.lineTo(x * s + 0.5, H); }
          for (let y = 0; y <= this.height; y++) { ctx.moveTo(0, y * s + 0.5); ctx.lineTo(W, y * s + 0.5); }
          ctx.stroke();
        }

        const g = o.getContext('2d');
        g.clearRect(0, 0, W, H);
        for (const it of this.items) {
          if (!it.box) continue;
          let [x0, y0, x1, y1] = it.box;
          if (this._drag && this._drag.item === it) { x0 += this._drag.dx; x1 += this._drag.dx; y0 += this._drag.dy; y1 += this._drag.dy; }
          const sel = it.id === this.selectedId;
          const hov = it.id === this.hoverId;
          if (!sel && !hov) {
            g.strokeStyle = 'rgba(96,165,250,0.25)';
            g.setLineDash([3, 3]);
            g.lineWidth = 1;
          } else {
            g.strokeStyle = sel ? '#3b82f6' : 'rgba(147,197,253,0.9)';
            g.setLineDash(sel ? [] : [5, 3]);
            g.lineWidth = 2;
          }
          g.strokeRect(x0 * s + 1, y0 * s + 1, (x1 - x0) * s - 2, (y1 - y0) * s - 2);
          if (sel || hov) {
            g.setLineDash([]);
            g.font = '11px sans-serif';
            const label = it.label;
            const tw = g.measureText(label).width + 8;
            const ly = y0 * s > 16 ? y0 * s - 16 : y1 * s;
            g.fillStyle = sel ? '#3b82f6' : 'rgba(30,58,138,0.9)';
            g.fillRect(x0 * s, ly, tw, 16);
            g.fillStyle = '#fff';
            g.fillText(label, x0 * s + 4, ly + 12);
          }
        }
        g.setLineDash([]);
      },

      // ── Pointer ──────────────────────────────────────────────────────
      _pixel(e) {
        const r = this.$refs.overlay.getBoundingClientRect();
        return [(e.clientX - r.left) / this.scale, (e.clientY - r.top) / this.scale];
      },
      _hit(px, py) {
        let best = null;
        for (const it of this.items) {
          const b = it.box;
          if (!b || px < b[0] || px >= b[2] || py < b[1] || py >= b[3]) continue;
          if (!best || area(b) < area(best.box)) best = it;
        }
        return best;
      },
      _draggable(it) {
        const f = this.layoutFieldNames(it.layoutKey || '');
        return f.includes('x_offset') || f.includes('y_offset');
      },

      onPointerDown(e) {
        const [px, py] = this._pixel(e);
        const it = this._hit(px, py);
        this.selectedId = it ? it.id : null;
        if (it && it.layoutKey && this._draggable(it)) {
          this._drag = { item: it, box: it.box.slice(), sx: px, sy: py, dx: 0, dy: 0 };
          this.$refs.overlay.setPointerCapture(e.pointerId);
        }
        this.draw();
      },
      onPointerMove(e) {
        const [px, py] = this._pixel(e);
        const d = this._drag;
        if (d) {
          const fields = this.layoutFieldNames(d.item.layoutKey);
          d.dx = fields.includes('x_offset') ? Math.round(px - d.sx) : 0;
          d.dy = fields.includes('y_offset') ? Math.round(py - d.sy) : 0;
          this.draw();
          return;
        }
        const it = this._hit(px, py);
        const id = it ? it.id : null;
        this.$refs.overlay.style.cursor = it ? (this._draggable(it) ? 'move' : 'pointer') : 'default';
        if (id !== this.hoverId) { this.hoverId = id; this.draw(); }
      },
      onPointerUp() {
        const d = this._drag;
        this._drag = null;
        if (d && (d.dx || d.dy)) this.nudge(d.item, d.dx, d.dy);
        else this.draw();
      },
      onPointerLeave() {
        if (!this._drag && this.hoverId) { this.hoverId = null; this.draw(); }
      },

      nudge(it, dx, dy) {
        if (!it || !it.layoutKey) return;
        const fields = this.layoutFieldNames(it.layoutKey);
        if (dx && fields.includes('x_offset')) this.setLayout(it.layoutKey, 'x_offset', this.layoutValue(it.layoutKey, 'x_offset') + dx, false);
        if (dy && fields.includes('y_offset')) this.setLayout(it.layoutKey, 'y_offset', this.layoutValue(it.layoutKey, 'y_offset') + dy, false);
      },

      onKey(e) {
        const tag = (e.target && e.target.tagName) || '';
        if (['INPUT', 'SELECT', 'TEXTAREA'].includes(tag)) return;
        const it = this.selected;
        if (!it) return;
        const step = e.shiftKey ? 5 : 1;
        const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
        if (moves[e.key]) {
          e.preventDefault();
          this.nudge(it, moves[e.key][0], moves[e.key][1]);
        } else if (e.key === 'Escape') {
          this.selectedId = null;
          this.draw();
        }
      },

      select(id) {
        this.selectedId = id;
        this.draw();
        const it = this.selected;
        if (it && !it.box) this.locate(it);
      },

      /** Where an element the probe could not see on this screen does show
       *  up, so the panel can say "on these screens" or "not used". */
      async locate(it) {
        if (this.located[it.id]) return;
        this.located = { ...this.located, [it.id]: { loading: true } };
        const targets = [];
        if (it.layoutKey) targets.push(['layout', it.layoutKey]);
        if (it.styleKey) targets.push(['style', it.styleKey]);
        const size = this.sizes.find((s) => s.key === this.sizeKey) || { w: this.width, h: this.height };
        try {
          const res = await fetch('/composer/api/layout/' + encodeURIComponent(this.pluginId) + '/render', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ width: size.w, height: size.h, customization: this.changes, locate: targets }),
          });
          const data = await res.json();
          if (!res.ok || data.status !== 'success') throw new Error(data.message || ('HTTP ' + res.status));
          const modes = new Set();
          for (const [kind, key] of targets) {
            for (const m of getPath(data.found, [kind, key]) || []) modes.add(m);
          }
          this.located = { ...this.located, [it.id]: { modes: [...modes] } };
        } catch (e) {
          this.located = { ...this.located, [it.id]: { error: e.message } };
        }
      },

      async showOn(mode, it) {
        this.mode = mode;
        await this.loadScreen(true);
        const again = this.items.find((x) => x.id === it.id);
        if (again) this.select(again.id);
      },

      // ── Layout library ───────────────────────────────────────────────
      _layoutsUrl(rest) {
        return '/composer/api/layout/' + encodeURIComponent(this.pluginId) + '/layouts' + (rest || '');
      },

      async loadLayouts() {
        try {
          const res = await fetch(this._layoutsUrl());
          const data = await res.json();
          this.layouts = data.layouts || [];
          this.activeLayout = data.active || '';
          if (!this.dirty) this.layoutId = this.activeLayout;
        } catch {
          this.layouts = [];
        }
      },

      /** The layout the display is using now ('' = custom edits). */
      _matchSaved() { return this.activeLayout; },

      /** Everything the display would use if saved now. */
      currentCustomization() { return deepMerge(this.saved, this.changes); },

      async applyLayout(id) {
        if (!id) return;
        this.confirmDelete = false;
        const [source, slug] = id.split('/');
        this.busy = true;
        try {
          const res = await fetch(this._layoutsUrl('/' + encodeURIComponent(source) + '/' + encodeURIComponent(slug)));
          const data = await res.json();
          if (!res.ok || data.status !== 'success') throw new Error(data.message || ('HTTP ' + res.status));
          this._useLayout(data, id);
        } catch (e) {
          this.setStatus('Could not load layout: ' + e.message, 'error');
        } finally {
          this.busy = false;
        }
      },

      _useLayout(data, id) {
        // The layout's full block replaces any unsaved edits; Discard undoes it.
        // Only what differs from the display, so the change dots and Save
        // reflect real changes (re-applying the current layout changes nothing).
        this.changes = data.changes || {};
        this.layoutId = id || '';
        this.layoutNotes = data.notes || [];
        this.scope = 'all';
        this.located = {};
        this.setStatus('Loaded "' + ((data.layout && data.layout.name) || 'layout') + '". Press Save to put it on the display.', 'info');
        this.loadScreen(true);
      },

      openSaveAs() {
        const cur = this.currentLayout;
        this.saveAsName = cur && cur.source === 'user' ? cur.name : '';
        this.saveAsDescription = '';
        this.saveAsExists = false;
        this.saveAsOpen = true;
        // x-show reveals the panel after this tick; focus once it is visible.
        setTimeout(() => this.$refs.saveAsInput && this.$refs.saveAsInput.focus(), 30);
      },

      async saveAs(overwrite) {
        const name = this.saveAsName.trim();
        if (!name) return;
        this.busy = true;
        try {
          const res = await fetch(this._layoutsUrl(), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, description: this.saveAsDescription,
                                   customization: this.currentCustomization(), overwrite: !!overwrite }),
          });
          const data = await res.json();
          if (res.status === 409) { this.saveAsExists = true; return; }
          if (!res.ok || data.status !== 'success') throw new Error(data.message || ('HTTP ' + res.status));
          this.saveAsOpen = false;
          await this.loadLayouts();
          this.layoutId = data.id;
          this.setStatus('Saved layout "' + data.name + '"' + (this.dirty ? '. Press Save to put it on the display.' : '.'), 'ok');
        } catch (e) {
          this.setStatus('Could not save layout: ' + e.message, 'error');
        } finally {
          this.busy = false;
        }
      },

      async exportLayout() {
        const cur = this.currentLayout;
        const name = (cur && cur.source !== 'default' ? cur.name : '') || (this.pluginId + ' layout');
        try {
          const res = await fetch(this._layoutsUrl(), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, customization: this.currentCustomization(), export: true }),
          });
          const data = await res.json();
          if (!res.ok || data.status !== 'success') throw new Error(data.message || ('HTTP ' + res.status));
          const blob = new Blob([JSON.stringify(data.document, null, 2) + '\n'], { type: 'application/json' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = this.pluginId + '--' + name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '.json';
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(a.href), 1000);
          this.setStatus('Exported. Anyone with this plugin can import the file.', 'ok');
        } catch (e) {
          this.setStatus('Could not export: ' + e.message, 'error');
        }
      },

      async importLayout(event) {
        const file = event.target.files && event.target.files[0];
        event.target.value = '';
        if (!file) return;
        if (file.size > 64 * 1024) { this.setStatus('That file is too large to be a layout.', 'error'); return; }
        this.busy = true;
        try {
          const text = await file.text();
          const res = await fetch(this._layoutsUrl('/import'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ document: text }),
          });
          const data = await res.json();
          if (!res.ok || data.status !== 'success') throw new Error(data.message || ('HTTP ' + res.status));
          this._useLayout(data, '');
          // Offer to keep it in the list under its own name.
          this.saveAsName = (data.layout && data.layout.name) || '';
          this.saveAsDescription = (data.layout && data.layout.description) || '';
          this.saveAsExists = false;
          this.saveAsOpen = true;
        } catch (e) {
          this.setStatus('Could not import: ' + e.message, 'error');
        } finally {
          this.busy = false;
        }
      },

      async deleteLayout() {
        const cur = this.currentLayout;
        this.confirmDelete = false;
        if (!cur || cur.source !== 'user') return;
        try {
          const res = await fetch(this._layoutsUrl('/user/' + encodeURIComponent(cur.slug)), { method: 'DELETE' });
          if (!res.ok) throw new Error('HTTP ' + res.status);
          this.layoutId = '';
          await this.loadLayouts();
          this.setStatus('Deleted layout "' + cur.name + '". The display keeps its current look.', 'info');
        } catch (e) {
          this.setStatus('Could not delete: ' + e.message, 'error');
        }
      },

      // ── Save ─────────────────────────────────────────────────────────
      async save() {
        if (!this.dirty) return;
        this.busy = true;
        this.setStatus('Saving…', 'info');
        try {
          const res = await fetch('/api/v3/plugins/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ plugin_id: this.pluginId, config: { customization: this.changes } }),
          });
          let data = {};
          try { data = await res.json(); } catch (_) { /* empty body */ }
          if (!res.ok || (data.status && data.status !== 'success')) {
            throw new Error((data && data.message) || ('HTTP ' + res.status));
          }
          this.saved = deepMerge(this.saved, this.changes);
          this.changes = {};
          this.layoutNotes = [];
          this.setStatus('Saved. The display picks it up on its next refresh.', 'ok');
          this.loadLayouts();
        } catch (e) {
          this.setStatus('Save failed: ' + e.message, 'error');
        } finally {
          this.busy = false;
        }
      },

      discard() {
        if (!this.dirty) return;
        this.changes = {};
        this.layoutNotes = [];
        this.layoutId = this._matchSaved();
        this.setStatus('Changes discarded', 'info');
        this.loadScreen(true);
      },

      setStatus(text, kind) {
        this.status = text;
        this.statusClass = { ok: 'text-green-400', error: 'text-red-400', info: 'text-gray-400' }[kind] || 'text-gray-400';
      },
    };
  };
})();
