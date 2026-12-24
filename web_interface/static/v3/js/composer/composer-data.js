/**
 * Live data for the Plugin Composer: choosing a source, testing it, and
 * putting its values on the canvas. Mixed into composerApp().
 *
 * A source in dataModel.dataSources is
 *   { id, type, settings, refresh, fields: [{key, path, label, prefix, suffix, decimals}],
 *     samples: {key: raw value} }
 * The server side is src/common/plugin_data.py; the catalog of types comes
 * from there. An API key is kept in _dataSecrets, in memory only: designs,
 * drafts, undo history and ZIPs never hold one.
 */
/* eslint-disable security/detect-object-injection --
   Lookups are on objects keyed by catalog types, setting names and value
   names that the server has validated as identifiers. */
window.ComposerData = (() => {
  'use strict';

  const MISSING = '--';
  // As _KEY_PARAM_RE in plugin_data.py.
  const KEY_NAME = /(^|[_-])(api_?key|app_?id|key|token|secret|password|auth)$/i;

  // Alpine's proxies cannot go through structuredClone; this is plain JSON data.
  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function without(object, key) {
    return Object.fromEntries(Object.entries(object).filter(([name]) => name !== key));
  }

  // As format_value() in plugin_data.py, for a value that was tested raw.
  function formatSample(raw, field) {
    if (raw === undefined || raw === null || raw === '' || raw === MISSING) return MISSING;
    let text = String(raw);
    const places = field.decimals;
    if (places !== undefined && places !== null && places !== '' && Number.isFinite(Number(text))) {
      text = Number(text).toLocaleString('en-US',
        { minimumFractionDigits: Number(places), maximumFractionDigits: Number(places) });
    }
    return `${field.prefix || ''}${text}${field.suffix || ''}`;
  }

  // The address with each value that looks like a key replaced by change(value).
  function replaceKeys(address, change) {
    const start = address.indexOf('?') + 1;
    if (!start) return address;
    const hash = address.indexOf('#', start);
    const end = hash < 0 ? address.length : hash;
    const query = address.slice(start, end).split('&').map(part => {
      const at = part.indexOf('=');
      const value = part.slice(at + 1);
      if (at < 0 || !value || value.includes('{key}') || !KEY_NAME.test(part.slice(0, at))) return part;
      return `${part.slice(0, at)}=${change(value)}`;
    });
    return address.slice(0, start) + query.join('&') + address.slice(end);
  }

  // "…?appid=abc" -> the key goes to its own box, so it is not shared.
  function moveKeyOut(settings) {
    const address = settings.url || '';
    if (address.includes('{key}')) return false;
    let key = null;
    settings.url = replaceKeys(address, value => {
      if (key !== null) return value;
      key = value;
      return '{key}';
    });
    if (key === null) return false;
    try { key = decodeURIComponent(key); } catch { /* not encoded */ }
    settings.api_key = key;
    return true;
  }

  // An address has one place for a key. Anything else secret in it (a second
  // key, or user:password@) is cut, so that it is never stored or shared.
  function cutOtherKeys(settings) {
    const before = settings.url || '';
    settings.url = replaceKeys(before.replace(/^([a-z]+:\/\/)[^/?#]*@/i, '$1'), () => '');
    return settings.url !== before;
  }

  // What a key belongs to. Null for a source that has no address yet.
  function siteOf(source) {
    try { return new URL(source.settings.url || source.settings.address).origin; } catch { return null; }
  }

  // The first gap in a grid of small-text lines, so added values do not pile up.
  function freeSpot(elements, width, height) {
    const rowH = 8, colW = Math.max(32, Math.floor(width / 2));
    for (let x = 2; x + 24 <= width; x += colW) {
      for (let y = 1; y + 6 <= height; y += rowH) {
        const taken = elements.some(e => e.type !== 'section' &&
          Math.abs((e.y ?? e.y0 ?? 0) - y) < rowH && (e.x ?? e.x0 ?? 0) > x - colW && (e.x ?? e.x0 ?? 0) < x + colW);
        if (!taken) return { x, y };
      }
    }
    return { x: 2, y: 1 };
  }

  function state() {
    return {
      dataTypes: {},
      dataTypeOrder: [],
      showDataModal: false,
      dataDraft: null,        // the source being set up; a copy until a value is added
      dataRows: [],
      dataFilter: '',
      dataStatus: 'idle',     // idle | working | ok | error
      dataMessage: '',
      dataTeams: [],
      pictureIcons: [],
      pictureFilter: '',
      pictureLeague: 'nfl',
      pictureTeams: [],
      _dataSecrets: {},
      _dataRequest: 0,
    };
  }

  const methods = {
    async _loadDataTypes() {
      if (Object.keys(this.dataTypes).length) return;
      try {
        const resp = await fetch('/composer/api/data/catalog');
        const data = await resp.json();
        this.dataTypes = data.types || {};
        this.dataTypeOrder = data.order || Object.keys(this.dataTypes);
      } catch (e) {
        this._setStatus('Could not load the list of data sources: ' + e.message, 'error');
      }
    },

    // ── Values an element can show ────────────────────────────────────
    dataFields() {
      return (this.dataModel?.dataSources || []).flatMap(s => s.fields || []);
    },
    // Settings and live values alike: an element is bound to a name.
    bindable() {
      return [
        ...this.dataFields().map(f => ({ key: f.key, type: 'live' })),
        ...(this.dataModel?.configVars || []),
      ];
    },
    // What text, bars and gauges can show, and what a picture can.
    textValues() {
      const pictures = this.pictureValues().map(f => f.key);
      return this.bindable().filter(v => !pictures.includes(v.key));
    },
    pictureValues() {
      return (this.dataModel?.dataSources || []).flatMap(
        s => (s.fields || []).filter(f => this._isPictureField(s.type, f)));
    },
    _isPictureField(type, field) {
      const known = (this.dataTypes[type]?.fields || []).find(f => f.key === field.path?.[0]);
      return Boolean(known ? known.picture : field.picture);
    },
    // A source's own settings become plugin settings, named after it.
    _sourceSettingNames(source) {
      const spec = this.dataTypes[source.type];
      const names = spec ? spec.settings.map(s => s.key) : [...Object.keys(source.settings || {}), 'api_key'];
      return names.map(name => `${source.id}_${name}`);
    },
    // Whether a new setting of the design would share its name with something.
    nameTaken(key) {
      return this.bindable().some(v => v.key === key)
        || this.dataModel.dataSources.some(s => this._sourceSettingNames(s).includes(key));
    },
    // Undo can bring back a source with another address, even another design's.
    // It must not come with the key typed for this one.
    _dropKeysForOtherSites(before) {
      for (const old of before) {
        const now = this.dataModel.dataSources.find(s => s.id === old.id);
        if (now && siteOf(now) !== siteOf(old)) this._dataSecrets = without(this._dataSecrets, old.id);
      }
    },
    dataSamples() {
      const out = {};
      for (const s of this.dataModel?.dataSources || []) {
        for (const f of s.fields || []) out[f.key] = formatSample(s.samples?.[f.key], f);
      }
      return out;
    },
    dataSummary(source) {
      const s = source.settings || {};
      return s.team || s.symbol || s.location || s.url || s.address ||
        (source.type === 'weather' ? "The display's location" : 'Not set up yet');
    },
    // The first setting still to be filled in, if any. A missing key is not
    // one: it may be saved with the installed plugin already.
    dataMissing(source) {
      const spec = this.dataTypes[source.type];
      return (spec?.settings || []).find(
        s => s.required && s.type !== 'secret' && !String(source.settings?.[s.key] ?? '').trim());
    },

    // ── Setting one up ────────────────────────────────────────────────
    async openDataModal(source = null) {
      await this._loadDataTypes();
      this.dataDraft = null;
      this._resetDataTest();
      this.showDataModal = true;
      if (source) this._editData(clone(source));
    },
    closeDataModal() {
      this.showDataModal = false;
      this._dataRequest++;  // an answer still on its way is no longer wanted
    },
    _resetDataTest() {
      this._dataRequest++;
      this.dataRows = [];
      this.dataFilter = '';
      this.dataStatus = 'idle';
      this.dataMessage = '';
    },
    chooseDataType(type) {
      const spec = this.dataTypes[type];
      const ids = this.dataModel.dataSources.map(s => s.id);
      let id = spec.id;
      const vars = this.dataModel.configVars.map(v => v.key);
      for (let n = 2; ids.includes(id) || this._sourceSettingNames({ id, type }).some(k => vars.includes(k)); n++) id = `${spec.id}${n}`;
      const settings = {};
      for (const s of spec.settings) if (s.type !== 'secret') settings[s.key] = s.default ?? '';
      this._editData({ id, type, settings, refresh: spec.refresh, fields: [], samples: {} });
    },
    _editData(draft) {
      draft.settings = { ...draft.settings, ...(this._dataSecrets[draft.id] || {}) };
      this.dataDraft = draft;
      this._resetDataTest();
      this.dataRows = this._dataOffer(draft);
      if (draft.type === 'sports') this.loadDataTeams();
    },
    // Ready-made types can offer their values before the first test.
    _dataOffer(draft) {
      return (this.dataTypes[draft.type]?.fields || []).map(
        f => ({ ...f, value: draft.samples[this._dataKeyOf(draft, f)] ?? f.sample }));
    },
    async loadDataTeams() {
      const league = this.dataDraft?.settings.league;
      this.dataTeams = [];
      if (!league) return;
      try {
        const resp = await fetch(`/composer/api/data/teams/${encodeURIComponent(league)}`);
        const data = await resp.json();
        // The league may have been changed again while this was loading.
        if (resp.ok && this.dataDraft?.settings.league === league) this.dataTeams = data.teams;
      } catch { /* the box still takes a typed abbreviation */ }
    },
    // What was fetched is about the settings as they were.
    onDataEdited() {
      this.dataDraft.samples = {};
      this._resetDataTest();
      this.dataRows = this._dataOffer(this.dataDraft);
    },
    onDataSetting(setting) {
      this.onDataEdited();
      if (setting.key === 'league') { this.dataDraft.settings.team = ''; this.loadDataTeams(); }
      if (setting.key === 'team' && this.dataDraft.settings.team) this.testData();
    },

    async testData() {
      const draft = this.dataDraft;
      if (!draft) return;
      let note = '';
      if (draft.type === 'url') {
        draft.settings.url = (draft.settings.url || '').trim();
        if (draft.settings.url && !/^[a-z]+:\/\//i.test(draft.settings.url)) {
          draft.settings.url = `https://${draft.settings.url}`;
        }
        if (moveKeyOut(draft.settings)) note = 'The key was moved out of the address, so it is not shared.';
      }
      const request = ++this._dataRequest;
      this.dataStatus = 'working';
      this.dataMessage = '';
      try {
        const resp = await fetch('/composer/api/data/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ type: draft.type, settings: draft.settings }),
        });
        const data = await resp.json().catch(() => ({}));
        if (request !== this._dataRequest) return;
        if (!resp.ok) throw new Error(data.message || `HTTP ${resp.status}`);
        this.dataRows = data.values;
        this.dataStatus = 'ok';
        this.dataMessage = data.values.length ? note : 'It answered, but with no values.';
        for (const row of data.values) {
          const field = this._dataFieldFor(draft, row);
          if (field) draft.samples[field.key] = row.value;
        }
        this._saveDataDraft();
      } catch (e) {
        if (request !== this._dataRequest) return;
        this.dataStatus = 'error';
        this.dataMessage = e.message;
      }
    },

    visibleDataRows() {
      const words = this.dataFilter.trim().toLowerCase();
      const rows = words
        ? this.dataRows.filter(r => `${r.label} ${r.value}`.toLowerCase().includes(words))
        : this.dataRows;
      return rows.slice(0, 120);
    },
    _dataFieldFor(draft, row) {
      const path = JSON.stringify(row.path);
      return draft.fields.find(f => JSON.stringify(f.path) === path);
    },
    isDataRowUsed(row) {
      return Boolean(this.dataDraft && this._dataFieldFor(this.dataDraft, row));
    },
    _dataKeyOf(draft, row) {
      return this._dataFieldFor(draft, row)?.key || `${draft.id}_${row.key}`;
    },

    // Click a value: it becomes part of the source and goes on the canvas.
    toggleDataRow(row) {
      const draft = this.dataDraft;
      const existing = this._dataFieldFor(draft, row);
      if (existing) {
        this.removeDataField(draft.id, existing.key);
        return;
      }
      const taken = new Set([...this.bindable(), ...draft.fields].map(v => v.key));
      const base = `${draft.id}_${row.key}`;
      let key = base;
      for (let n = 2; taken.has(key); n++) key = `${base}_${n}`;
      draft.fields.push({ key, path: row.path, label: row.label, ...(row.picture ? { picture: true } : {}) });
      draft.samples[key] = row.value;
      this._saveDataDraft({ always: true });
      this.addDataElement(key);
    },
    removeDataField(sourceId, key) {
      const used = this.elements.filter(e => this._elementUses(e, key));
      if (used.length > 1 && !confirm(`${used.length} elements show this value. Remove it and them?`)) return;
      this.elements = this.elements.filter(e => !(e.binding?.key === key));
      for (const e of this.elements) {
        for (const part of ['text', 'text2']) {
          if (typeof e[part] === 'string') e[part] = e[part].split(`{${key}}`).join('');
        }
      }
      if (!this.selectedElement) this.selectedId = null;
      for (const s of [this.dataDraft, ...this.dataModel.dataSources]) {
        if (s?.id !== sourceId) continue;
        s.fields = s.fields.filter(f => f.key !== key);
        s.samples = without(s.samples, key);
      }
      this._dataChanged();
    },
    _elementUses(e, key) {
      return e.binding?.key === key || [e.text, e.text2].some(t => typeof t === 'string' && t.includes(`{${key}}`));
    },
    removeDataSource(source) {
      const keys = source.fields.map(f => f.key);
      const used = this.elements.filter(e => keys.some(k => this._elementUses(e, k)));
      if (used.length && !confirm(`Remove this data source and the ${used.length} element(s) showing it?`)) return;
      this.elements = this.elements.filter(e => !used.includes(e));
      if (!this.selectedElement) this.selectedId = null;
      this.dataModel.dataSources = this.dataModel.dataSources.filter(s => s.id !== source.id);
      this._dataSecrets = without(this._dataSecrets, source.id);
      this._dataChanged();
    },

    // Copy the draft into the design, without any key.
    _saveDataDraft({ always = false } = {}) {
      const draft = this.dataDraft;
      if (draft.type === 'url') {
        moveKeyOut(draft.settings);  // Done can be clicked without Get data
        if (cutOtherKeys(draft.settings)) {
          this._setStatus('An address can hold one key. The other was removed from it.', 'warning');
        }
      }
      const list = this.dataModel.dataSources;
      const index = list.findIndex(s => s.id === draft.id);
      if (index < 0 && !always) return;
      const saved = clone(draft);
      const secrets = {};
      for (const s of this.dataTypes[draft.type].settings) {
        if (s.type !== 'secret') continue;
        if (saved.settings[s.key]) secrets[s.key] = saved.settings[s.key];
        saved.settings = without(saved.settings, s.key);
      }
      this._dataSecrets[draft.id] = secrets;
      if (index < 0) list.push(saved); else list.splice(index, 1, saved);
      this._dataChanged();
    },
    _dataChanged() {
      this.isDirty = true;
      this._snapshot();
      this.render();
    },
    finishData() {
      if (this.dataDraft) this._saveDataDraft();
      this.closeDataModal();
    },

    addDataElement(key, at = null) {
      const spot = at || freeSpot(this.elements, this.MATRIX_W, this.MATRIX_H);
      const picture = this.pictureValues().some(f => f.key === key);
      this.addElement(picture ? 'picture' : 'dynamic_text');
      const el = this.selectedElement;
      el.binding.key = key;
      if (picture) {
        spot.y = Math.max(0, Math.min(spot.y, this.MATRIX_H - el.height));
      } else {
        el.font = 'four_by_six';
      }
      el.label = this.dataFields().find(f => f.key === key)?.label || key;
      this._setStoredPos(el, spot);
      this._dataChanged();
    },
    // ── Pictures that stay the same ───────────────────────────────────
    pictureUrl(name) { return window.ComposerCanvas.pictureUrl(name); },
    isPictureName(value) { return /^(weather|team)\//.test(value || ''); },
    async loadPictureChoices() {
      await this._loadDataTypes();
      if (!this.pictureIcons.length) {
        try {
          const data = await (await fetch('/composer/api/pictures')).json();
          this.pictureIcons = data.icons || [];
        } catch { /* the live choices still work */ }
      }
      if (!this.pictureTeams.length) await this.loadPictureTeams();
    },
    async loadPictureTeams() {
      const league = this.pictureLeague;
      this.pictureTeams = [];
      try {
        const resp = await fetch(`/composer/api/data/teams/${encodeURIComponent(league)}`);
        const data = await resp.json();
        if (resp.ok && league === this.pictureLeague) this.pictureTeams = data.teams.filter(t => t.picture);
      } catch { /* offline */ }
    },
    visibleIcons() {
      const words = this.pictureFilter.trim().toLowerCase().replace(/\s+/g, '-');
      return this.pictureIcons.filter(name => name.includes(words)).slice(0, 48);
    },
    choosePicture(name) {
      const el = this.selectedElement;
      if (!el || !this.isPictureName(name)) return;
      el.picture = name;
      el.binding.key = '';
      this._dataChanged();
    },
    choosePictureValue(key) {
      const el = this.selectedElement;
      el.picture = '';
      el.binding.key = key;
      this._dataChanged();
    },

    // Dragging a value from the panel onto the canvas.
    onDataDragStart(event, key) {
      event.dataTransfer.setData('application/x-composer-value', key);
      event.dataTransfer.effectAllowed = 'copy';
    },
    onCanvasDrop(event) {
      const key = event.dataTransfer.getData('application/x-composer-value');
      if (!this.dataFields().some(f => f.key === key)) return;
      const { lx, ly } = this._canvasToLed(event);
      this.addDataElement(key, { x: lx, y: ly });
    },

    // ── Finishing ─────────────────────────────────────────────────────
    // Returns the source that still needs a setting, opening it.
    _firstUnfinishedSource() {
      const source = this.dataModel.dataSources.find(s => this.dataMissing(s));
      if (!source) return null;
      this._setStatus(`${this.dataTypes[source.type].label}: fill in "${this.dataMissing(source).label}"`, 'warning');
      this.openDataModal(source);
      return source;
    },
    // Settings go to the installed plugin: keys because the design never holds
    // them, the rest because values saved by an earlier install would win over
    // the design's (a changed team would not change).
    async _saveDataSettings(pluginId, sources, secrets, isNew) {
      const config = {};
      for (const s of sources) {
        for (const [name, value] of Object.entries({ ...s.settings, ...(secrets[s.id] || {}) })) {
          config[`${s.id}_${name}`] = value;
        }
      }
      if (!Object.keys(config).length) return true;
      // Saving fills in the defaults, and "enabled" defaults to on. Installing
      // leaves a new plugin off until it is enabled in the Plugin Manager.
      if (isNew) config.enabled = false;
      try {
        const resp = await fetch('/api/v3/plugins/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ plugin_id: pluginId, config }),
        });
        return resp.ok && (await resp.json()).status === 'success';
      } catch {
        return false;
      }
    },
  };

  return { state, methods, clone, formatSample, moveKeyOut, freeSpot };
})();
