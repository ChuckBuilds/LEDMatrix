// The header search asks for its index again after settings were saved: which
// settings exist can depend on them (settings-search.js).
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const tick = () => new Promise(r => setTimeout(r, 5));
let pass = 0, fail = 0;
const ok = (l, c, x) => c ? (pass++, console.log('  ok   ' + l))
  : (fail++, console.log('  FAIL ' + l + (x !== undefined ? '  -> ' + JSON.stringify(x) : '')));

(async () => {
  const { window } = new JSDOM('<input id="settings-search"><div id="settings-search-results"></div>',
    { runScripts: 'outside-only' });
  const doc = window.document;
  const waiting = [];
  window.fetch = () => new Promise(done => waiting.push(label => done({
    ok: true, json: () => Promise.resolve({ fields: [{ label }] }) })));
  window.debugLog = () => {};
  window.eval(fs.readFileSync(path.resolve(__dirname,
    '../../../web_interface/static/v3/js/settings-search.js'), 'utf8'));
  if (doc.readyState === 'loading') await new Promise(r => doc.addEventListener('DOMContentLoaded', r));
  await tick();
  const focus = () => doc.getElementById('settings-search').dispatchEvent(new window.Event('focus'));
  const saved = detail => doc.body.dispatchEvent(new window.CustomEvent('htmx:afterRequest', { bubbles: true, detail }));
  const main = { path: '/api/v3/config/main' };
  const label = () => window._settingsIndex && window._settingsIndex[0].label;

  focus(); waiting.at(-1)('first'); await tick();
  ok('the index is fetched and kept', label() === 'first' && waiting.length === 1, waiting.length);
  saved({ successful: false, requestConfig: main });
  saved({ successful: true, requestConfig: { path: '/partials/display' } });
  saved({});
  ok('...also after other requests and a failed save', label() === 'first');
  saved({ successful: true, requestConfig: main });
  focus();
  ok('a save makes the next search fetch it again', waiting.length === 2, waiting.length);
  saved({ successful: true, requestConfig: main });
  focus(); waiting[2]('newest'); await tick(); waiting[1]('old'); await tick();
  ok('...and a late older answer does not replace it', label() === 'newest', label());

  console.log(`\n${pass} passed, ${fail} failed`);
  window.close();
  process.exit(fail ? 1 : 0);
})().catch(e => { console.error('HARNESS ERROR:', e); process.exit(2); });
