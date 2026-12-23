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
  && wide.elements[0].x === 128 + 2 * 2 && wide.elements[0].y === 4 * 2 && wide.elements[1].font === 'press_start');
ok('and left alone on its own size or a smaller one', fit(TEMPLATES[0].elements, [128, 32]).elements === TEMPLATES[0].elements
  && fit(TEMPLATES[0].elements, [64, 32]).preset === '128×32');

for (const t of TEMPLATES) {
  const keys = new Set([...t.dataModel.configVars.map(v => v.key),
    ...t.dataModel.dataSources.flatMap(d => d.fields.map(f => f.key))]);
  const used = t.elements.flatMap(e => [e.binding?.key,
    ...[...(e.text || '').matchAll(/\{(\w+)\}/g)].map(m => m[1])]).filter(Boolean);
  ok(`template ${t.id}: every element shows something that exists`, used.every(k => keys.has(k)));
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

  process.exit(failures ? 1 : 0);
})();
