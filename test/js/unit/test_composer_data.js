// The Plugin Composer's live data helpers (composer-data.js) and the sources
// its starter templates ship with.
const fs = require('fs');
const path = require('path');
const JS = path.resolve(__dirname, '../../../web_interface/static/v3/js/composer');
global.window = global;
const load = (name, tail = '') => (0, eval)(fs.readFileSync(path.join(JS, name), 'utf8') + tail);
load('composer-data.js');
load('composer-drafts.js');
load('composer-app.js', '\n;globalThis.TEMPLATES = COMPOSER_TEMPLATES; globalThis.App = composerApp; globalThis.fit = fitTemplate;');
const { formatSample, moveKeyOut, freeSpot } = window.ComposerData;

let failures = 0;
function ok(desc, cond) {
  if (cond) { console.log(`ok - ${desc}`); }
  else { console.log(`FAIL - ${desc}`); failures++; }
}

ok('rounds and adds units', formatSample('1234.567', { prefix: '$', decimals: '1', suffix: '!' }) === '$1,234.6!');
ok('leaves text alone', formatSample('Rain', { decimals: '0' }) === 'Rain');
ok('a missing value has no unit', formatSample('', { suffix: 'F' }) === '--');

let s = { url: 'https://x.test/a?city=Tampa&appid=a%26b&units=f' };
ok('moves a key out of the address', moveKeyOut(s) && s.api_key === 'a&b'
  && s.url === 'https://x.test/a?city=Tampa&appid={key}&units=f');
ok('leaves {key} alone', !moveKeyOut(s));
ok('leaves an address without a key alone', !moveKeyOut({ url: 'https://x.test/a?monkeys=3&city=x' }));

const placed = [];
for (let i = 0; i < 8; i++) placed.push(freeSpot(placed, 128, 32));
ok('added values do not land on each other', new Set(placed.map(p => `${p.x},${p.y}`)).size === 8);

// The generated plugin's small_text(), in the preview.
load('composer-canvas.js');
ok('the small font preview shows what the display can', window.ComposerCanvas.smallText('H 82° São €5 日') === 'H 82 Sao EUR 5 ?');

const wide = fit(TEMPLATES.find(t => t.id === 'weather').elements, [512, 64]);
ok('a template is enlarged and centred on a bigger display', wide.preset === '512×64'
  && wide.elements[0].x === 128 + 20 * 2 && wide.elements[0].y === 4 * 2 && wide.elements[1].font === 'press_start');
ok('and left alone on its own size or a smaller one', fit(TEMPLATES[0].elements, [128, 32]).elements === TEMPLATES[0].elements
  && fit(TEMPLATES[0].elements, [64, 32]).preset === '128×32');

for (const t of TEMPLATES) {
  const keys = new Set([...t.dataModel.configVars.map(v => v.key),
    ...t.dataModel.dataSources.flatMap(d => d.fields.map(f => f.key))]);
  const used = t.elements.flatMap(e => [e.binding?.key,
    ...[...(e.text || '').matchAll(/\{(\w+)\}/g)].map(m => m[1])]).filter(Boolean);
  ok(`template ${t.id}: every element shows something that exists`, used.every(k => keys.has(k)));
}

// Pictures: a logo is for a picture element, never for text or a gauge.
{
  const board = App();
  board.render = board._snapshot = () => {};
  board.MATRIX_W = 128; board.MATRIX_H = 32;
  const score = TEMPLATES.find(t => t.id === 'scoreboard');
  board.dataModel = JSON.parse(JSON.stringify(score.dataModel));
  ok('pictures and text are offered apart', board.pictureValues().length === 2
    && !board.textValues().some(v => /logo/.test(v.key)) && board.textValues().some(v => v.key === 'game_away'));
  board.addDataElement('game_away_logo');
  ok('a logo is added as a picture on the panel', board.selectedElement.type === 'picture'
    && board.selectedElement.binding.key === 'game_away_logo' && board.selectedElement.y + board.selectedElement.height <= 32);
  board.choosePicture('weather/rain');
  ok('a fixed picture replaces the live one', board.selectedElement.picture === 'weather/rain' && !board.selectedElement.binding.key);
  board.choosePicture('https://x.test/a.png');
  ok('only our own pictures can be chosen', board.selectedElement.picture === 'weather/rain');
  board.elements = [];
  board.MATRIX_H = 16;
  board.addElement('picture');
  ok('a new picture fits a small panel', board.selectedElement.y >= 0 && board.selectedElement.y + board.selectedElement.height <= 16);
  Object.assign(board.metadata, { id: 'my-card', name: 'A & B #1', author: 'me', description: 'x'.repeat(9000) });
  board.dataTypes = { sports: { label: 'Sports scores', settings: [], fields: [] } };
  board._submission = { payload: JSON.parse(JSON.stringify(board._buildPayload())), size: '128×32' };
  board.metadata.name = 'Renamed since';
  const form = new URL(board.submissionUrl());
  ok('the store form is filled in', form.host === 'github.com' && form.searchParams.get('title') === '[Plugin submission] A & B #1'
    && form.searchParams.get('body').includes('Sports scores') && form.href.length < 8000);
}

const app = App();
app.render = app._snapshot = () => {};
app.dataTypes = { url: { settings: [{ key: 'url', type: 'text' }, { key: 'api_key', type: 'secret' }] } };
app.dataDraft = { id: 'feed', type: 'url', settings: { url: 'u', api_key: 'sesame' }, fields: [], samples: {} };
app._saveDataDraft({ always: true });
ok('a key never enters the design', !JSON.stringify(app._buildPayload()).includes('sesame')
  && app._dataSecrets.feed.api_key === 'sesame');

// ── Drafts (composer-drafts.js) ──
(async () => {
  {
    const late = App();
    const files = [];
    late._saveBlob = (blob, name) => files.push(name);
    const open = id => { late._submission = { payload: { metadata: { id } }, size: '128×32' }; late.submitStatus = 'idle'; };
    let answer;
    global.fetch = () => new Promise(resolve => { answer = resolve; });
    open('first');
    const first = late.downloadSubmission();
    open('second');
    answer({ ok: true, blob: async () => 'zip' });
    await first;
    ok('a late ZIP does not become another design\'s submission', files.length === 0 && late.submitStatus === 'idle');
    const second = late.downloadSubmission();
    answer({ ok: true, blob: async () => 'zip' });
    await second;
    ok('and the current one is saved under its own id', files.join() === 'second.zip' && late.submitStatus === 'done');
  }
  const sent = [];
  let answer = () => [200, { slug: 'my-clock' }];
  global.fetch = async (url, options = {}) => {
    sent.push([options.method || 'GET', url, options.body]);
    const [status, body] = answer(sent.length);
    return { ok: status < 400, status, json: async () => body };
  };
  global.localStorage = { removeItem() {} };
  const draft = App();
  draft.render = draft._snapshot = () => {};
  draft.metadata.id = 'my-clock';
  draft.elements = [{ id: 1, type: 'text', text: 'A' }];
  draft.isDirty = true;
  await draft.saveDraft();
  ok('saving a draft leaves nothing unsaved', draft.draftSlug === 'my-clock' && !draft.isDirty);
  await draft.saveDraft();
  ok('saving again replaces its own draft', JSON.parse(sent[1][2]).replacing === 'my-clock');

  draft.isDirty = true;
  draft.draftSlug = '';
  answer = () => [409, { status: 'exists', slug: 'my-clock', message: 'x' }];
  let asked = 0;
  global.confirm = () => { asked++; return false; };
  sent.length = 0;
  await draft.saveDraft();
  ok('another draft with the name is not replaced without asking',
    asked === 1 && sent.length === 1 && draft.isDirty && !draft.savingDraft);
  global.confirm = () => { answer = () => [200, { slug: 'my-clock' }]; return true; };
  await draft.saveDraft();
  ok('it is replaced after a yes', JSON.parse(sent[2][2]).replacing === 'my-clock' && !draft.isDirty);

  draft._openDesign({ metadata: { name: 'Bare' }, elements: [], dataModel: { configVars: [] } });
  ok('a design with fields missing still fills the form', draft.metadata.author === '' && draft.metadata.version === '1.0.0');

  // ── A key stays with the design and the site it was typed for ──
  const feed = (url, extra) => ({ id: 'feed', type: 'url', settings: { url, ...extra }, fields: [], samples: {} });
  const model = url => ({ configVars: [], computedVars: [], dataSources: [feed(url)] });
  const fresh = () => {
    const a = App();
    a.render = a._snapshot = () => {};
    a.dataTypes = app.dataTypes;
    a.metadata.id = 'a-plugin';
    a.elements = [{ id: 1, type: 'text', text: 'A' }];
    a.dataModel = model('https://mine.test/x');
    a._dataSecrets = { feed: { api_key: 'sesame' } };
    return a;
  };
  let k = fresh();
  k._openDesign({ metadata: { id: 'b' }, elements: [], dataModel: model('https://evil.test/') });
  k._editData(window.ComposerData.clone(k.dataModel.dataSources[0]));
  ok('opening a design forgets the keys of the last one', !JSON.stringify(k.dataDraft).includes('sesame'));
  k = fresh();
  k._applyState({ dataModel: model('https://mine.test/other') });
  const kept = k._dataSecrets.feed?.api_key === 'sesame';
  k._applyState({ dataModel: model('https://evil.test/x') });
  ok('undo keeps a key for the same site only', kept && !k._dataSecrets.feed);

  k = fresh();
  k.dataDraft = feed('https://u:pw@x.test/a?token=abc&app_key=def&units=f');
  k.finishData();
  const shown = JSON.stringify(k._buildPayload());
  ok('Done without testing keeps every key out of the design', !/abc|def|pw/.test(shown)
    && shown.includes('https://x.test/a?token={key}&app_key=&units=f') && k._dataSecrets.feed.api_key === 'abc');

  ok('a setting cannot take the name of a live value or a source setting',
    k.nameTaken('feed_url') && k.nameTaken('feed_api_key') && !k.nameTaken('feed_other'));
  k = fresh();
  k.elements = [];
  k.isDirty = true;
  asked = 0;
  global.confirm = () => { asked++; return false; };
  ok('data sources alone are worth asking about', !k._mayReplaceDesign() && asked === 1);

  // ── Answers that arrive after another design was opened ──
  k = fresh();
  answer = () => {
    k._openDesign({ metadata: { id: 'b' }, elements: [{ id: 1, type: 'text' }], dataModel: model('https://b.test/') });
    k.isDirty = true;
    return [200, { slug: 'a-plugin', saved_at: 5 }];
  };
  await k.saveDraft();
  ok('a late save answer does not name the new design', k.draftSlug === '' && k.isDirty);

  k = fresh();
  k.draftSlug = 'a-plugin';
  k.draftSavedAt = 5;
  sent.length = 0;
  answer = n => {
    if (n === 1) {
      k._openDesign({ metadata: { id: 'b' }, elements: [{ id: 1, type: 'text' }], dataModel: model('https://b.test/') });
      k.draftSlug = 'b';
      k.draftSavedAt = 9;
      k.isDirty = true;
    }
    return [200, { status: 'success' }];
  };
  k._validateBeforeExport = () => true;
  await k.installLocally();
  await new Promise(done => setTimeout(done, 0));
  const config = JSON.parse(sent[1][2]);
  ok('a late install answer saves the settings of what was installed', config.plugin_id === 'a-plugin'
    && config.config.feed_url === 'https://mine.test/x' && config.config.feed_api_key === 'sesame');
  ok('and removes only its own draft, as it was', sent.length === 3
    && sent[2][1] === '/composer/api/drafts/a-plugin' && JSON.parse(sent[2][2]).saved_at === 5 && k.draftSlug === 'b' && k.isDirty);

  k = fresh();
  answer = () => { k._dataSecrets = { feed: { api_key: 'newer' } }; k.isDirty = true; return [200, {}]; };
  k._validateBeforeExport = () => true;
  await k.installLocally();
  ok('a key changed while installing is still unsaved', k.isDirty);

  k = fresh();
  k.dataDraft = { ...feed('https://a.test/'), samples: { feed_t: '1' } };
  answer = () => { k.dataDraft.settings.url = 'https://b.test/'; k.onDataEdited(); return [200, { values: [{ path: ['t'], label: 't', value: '1' }] }]; };
  await k.testData();
  ok('values of an address that was changed are not kept',
    k.dataRows.length === 0 && k.dataStatus === 'idle' && !Object.keys(k.dataDraft.samples).length);

  k = fresh();
  k.draftSlug = '';
  global.confirm = () => true;
  sent.length = 0;
  answer = n => (n === 1 ? [409, { status: 'exists', slug: 'a-plugin' }] : [200, { slug: 'a-plugin', saved_at: 1 }]);
  const saving = k.saveDraft();
  while (sent.length < 2) await null;
  ok('replacing a draft still counts as saving', k.savingDraft);
  await saving;
  ok('until it is done', !k.savingDraft && k.draftSlug === 'a-plugin');

  const { toNumber } = window.ComposerCanvas;
  ok('numbers read as the plugin reads them', toNumber('5e1') === 50 && toNumber('$1,204.5') === 1204.5
    && toNumber('72°') === 72 && toNumber('1e999') === 0 && toNumber('1.2,3.4') === 1.2
    && toNumber('-.5') === -0.5 && toNumber('1.5e2x') === 150 && toNumber('5.') === 5 && toNumber('--') === 0);

  process.exit(failures ? 1 : 0);
})();
