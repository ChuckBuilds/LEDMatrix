// The Plugin Composer's live data helpers (composer-data.js) and the sources
// its starter templates ship with.
const fs = require('fs');
const path = require('path');
const JS = path.resolve(__dirname, '../../../web_interface/static/v3/js/composer');
global.window = global;
const load = (name, tail = '') => (0, eval)(fs.readFileSync(path.join(JS, name), 'utf8') + tail);
load('composer-data.js');
load('composer-app.js', '\n;globalThis.TEMPLATES = COMPOSER_TEMPLATES; globalThis.App = composerApp;');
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

process.exit(failures ? 1 : 0);
