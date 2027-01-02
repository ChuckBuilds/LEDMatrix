// The Display tab as a page module (static/v3/js/pages/display.js), in a
// real DOM (jsdom) with the real server-rendered partial, the real
// plugin-order-list widget, the real window.LEDVisibility (app-shell.js)
// behind ctx.visibility, and the real API's answer shapes. Built like
// test_cache_page.js:
//
//   * the partial ships no <script> and no inline handlers; its root is
//     data-page="display"
//   * after five swaps: one mounted page, the Vegas order drawn once, each
//     control acting once (brightness, resolution, Vegas and double-sided
//     toggles, the Advanced section toggle, one debounced scroll-speed hint
//     request)
//   * the sync status is polled only while the Display tab is on screen and
//     the browser tab visible: no interval runs while hidden, and none after
//     the partial is swapped out
//   * sync states drawn as text; a failed poll says "unavailable", a login
//     redirect draws nothing
//   * a widget that loads late is waited for, and a page swapped away while
//     waiting starts nothing
//   * window.updateSyncUI's entry point still works
const http = require('http');
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');
const { JSDOM, VirtualConsole } = require('jsdom');

const BASE = process.env.BASE || 'http://localhost:5000';
const JS = path.resolve(__dirname, '../../../web_interface/static/v3/js');
const get = p => new Promise((res, rej) =>
  http.get(BASE + p, r => { let d = ''; r.on('data', c => d += c); r.on('end', () => res(d)); }).on('error', rej));
const load = f => import(pathToFileURL(path.join(JS, f)).href);
const tick = ms => new Promise(r => setTimeout(r, ms || 0));

let pass = 0, fail = 0;
const ok = (l, c, x) => c ? (pass++, console.log('  ok   ' + l))
  : (fail++, console.log('  FAIL ' + l + (x !== undefined ? '  -> ' + JSON.stringify(x).slice(0, 300) : '')));

(async () => {
  const partial = await get('/partials/display');
  const realSync = JSON.parse(await get('/api/v3/sync/status'));
  const smooth = JSON.parse(await get('/api/v3/config/scroll-speed-advice?speed=50&min=1&max=200'));
  const rough = JSON.parse(await get('/api/v3/config/scroll-speed-advice?speed=37&min=1&max=200'));
  const { createRegistry } = await load('core/registry.js');
  const { createApi } = await load('core/api.js');
  const { createVisibility } = await load('core/visibility.js');
  const displayPage = await load('pages/display.js');

  console.log('\n── Display tab: page module (real DOM) ──');
  ok('the partial ships no inline script', !/<script/i.test(partial));
  ok('the partial has no inline handlers', !/\son(click|change|input)=/i.test(partial));
  ok('the partial root is data-page="display"', /data-page="display"/.test(partial));
  ok('the Advanced toggle names its action',
     /data-action="toggle-section"\s+data-section="display-section-advanced-hardware"/.test(partial));
  ok('the real sync status answers in the shape the page reads',
     realSync.status === 'success' && realSync.data && typeof realSync.data.state === 'string', realSync);
  ok('the real scroll-speed advice answers in the shape the page reads',
     smooth.status === 'success' && smooth.data.applied && Array.isArray(rough.data.alternatives)
       && rough.data.alternatives.length > 0, rough);

  const errs = [];
  const logged = [];
  const vc = new VirtualConsole();
  vc.on('jsdomError', e => errs.push(String(e.message || e).split('\n')[0]));
  vc.on('error', (...a) => logged.push(a.join(' ')));
  const dom = new JSDOM(`<!doctype html><html><body><div id="display-content">${partial}</div></body></html>`,
    { url: BASE + '/', virtualConsole: vc, runScripts: 'outside-only' });
  const { window } = dom;
  const doc = window.document;
  const panel = doc.getElementById('display-content');

  // The browser tab's visibility and the app's active tab, under test control.
  let hidden = false;
  Object.defineProperty(doc, 'hidden', { get: () => hidden, configurable: true });
  const setHidden = v => { hidden = v; doc.dispatchEvent(new window.Event('visibilitychange')); };
  const setTab = tab => doc.dispatchEvent(new window.CustomEvent('ledmatrix:tab-changed', { detail: { tab } }));
  // Intervals, counted. Timeouts (the hint's debounce, the widget retry) are real.
  const intervals = new Map();
  let nextInterval = 1;
  window.setInterval = (fn, ms) => { const id = nextInterval++; intervals.set(id, { fn, ms }); return id; };
  window.clearInterval = id => { intervals.delete(id); };
  const fireIntervals = () => [...intervals.values()].forEach(i => i.fn());

  const HOSTILE = '<img src=x onerror="window.pwned=1">';
  const plugins = [
    { id: 'clock', name: 'Clock', enabled: true },
    { id: 'weather', name: HOSTILE, enabled: true },
  ];
  let syncAnswer = { status: 'success', data: { role: 'leader', state: 'no_peer' } };
  let syncMode = 'ok';
  let networkAnswer = { status: 'success', data: { role: 'network', state: 'problem', message: HOSTILE } };
  let wledDisplays = [];
  const posted = [];
  const asked = [];
  let foundDisplays = null;
  let slowNetwork = null;  // a list: hold the answers back in it
  let advice = smooth;
  const shortfall = { measured_hz: 110.4, planned_hz: 120, suggested_cap_hz: 100, slow_percent: 8 };
  let refreshAnswer = { status: 'success', data: { planned_hz: 120, measured_hz: 110.4, shortfall } };
  const requests = [];
  function fakeFetch(url, init = {}) {
    requests.push(url);
    const respond = (status, body, headers) => Promise.resolve({
      status, ok: status >= 200 && status < 300,
      headers: { get: h => (headers || {})[h] || null },
      json: () => Promise.resolve(body),
      text: () => Promise.resolve(JSON.stringify(body)),
    });
    if (url === '/api/v3/plugins/installed') return respond(200, { status: 'success', data: { plugins } });
    if (url.startsWith('/api/v3/config/scroll-speed-advice?')) return respond(200, advice);
    if (url === '/api/v3/config/refresh-rate') return respond(200, refreshAnswer);
    if (url === '/api/v3/display/network/brightness') {
      posted.push(JSON.parse(init.body));
      return new Promise(done => setTimeout(done, 30)).then(() => respond(200, { status: 'success' }));
    }
    if (url === '/api/v3/display/wled') {
      if (init.method === 'POST') { posted.push(JSON.parse(init.body)); return respond(200, { status: 'success', message: 'done' }); }
      return respond(200, { status: 'success', data: { displays: wledDisplays } });
    }
    if (url === '/api/v3/display/find') {
      asked.push(JSON.parse(init.body));
      return foundDisplays ? respond(200, { status: 'success', data: { searched: '1 to 254', displays: foundDisplays } })
        : respond(400, { status: 'error', message: 'type an address' });
    }
    if (url === '/api/v3/display/network') {
      if (!slowNetwork) return respond(200, networkAnswer);
      return new Promise(done => slowNetwork.push(answer => respond(200, answer).then(done)));
    }
    if (url === '/api/v3/sync/status') {
      if (syncMode === 'network') return Promise.reject(new TypeError('Failed to fetch'));
      if (syncMode === 'login') return respond(401, { status: 'error' }, { 'X-LEDMatrix-Login': '/login' });
      return respond(200, syncAnswer);
    }
    return respond(404, { status: 'error', message: 'unexpected ' + url });
  }
  window.fetch = fakeFetch;

  // The shell: LEDVisibility (no Alpine here, so the active tab is the last
  // ledmatrix:tab-changed; the SSE streams open stand-in EventSources), and
  // the shared toggleSection the Advanced button calls.
  window.getApp = () => null;
  window.EventSource = class { addEventListener() {} removeEventListener() {} close() {} };
  window.eval(fs.readFileSync(path.join(JS, 'app-shell.js'), 'utf8'));
  const toggled = [];
  window.toggleSection = id => toggled.push(id);
  window.eval(fs.readFileSync(path.join(JS, 'widgets/plugin-order-list.js'), 'utf8'));
  const widget = window.PluginOrderList;
  ok('the widget script defines PluginOrderList', !!(widget && widget.init));

  const visibility = createVisibility({ window });
  const registry = createRegistry({
    document: doc,
    context: { api: createApi({ fetch: fakeFetch }), notify: () => {} },
    mountContext: ctx => ({ visibility: visibility.forPage(ctx) }),
  });
  registry.register('display', displayPage);

  const $ = id => doc.getElementById(id);
  const root = () => doc.querySelector('[data-page="display"]');
  const count = prefix => requests.filter(u => u.startsWith(prefix)).length;
  const syncPolls = () => count('/api/v3/sync/status');
  async function swap(html) {
    panel.dispatchEvent(new window.CustomEvent('htmx:beforeSwap', { bubbles: true, detail: { target: panel, shouldSwap: true } }));
    panel.innerHTML = html === undefined ? partial : html;
    panel.dispatchEvent(new window.CustomEvent('htmx:afterSwap', { bubbles: true, detail: { target: panel } }));
    await tick(20);
  }
  function fire(el, type) { el.dispatchEvent(new window.Event(type, { bubbles: true })); }
  function setRole(role) { $('sync_role').value = role; fire($('sync_role'), 'change'); }

  setTab('display');
  await registry.start();
  await tick(200);

  // ── first load ──────────────────────────────────────────────────────────
  ok('one plugin-list request on start', count('/api/v3/plugins/installed') === 1, requests);
  ok('one scroll-speed hint request on start (after the debounce)', count('/api/v3/config/scroll-speed-advice') === 1, requests);
  const refreshHint = $('limit_refresh_rate_hz_hint');
  ok('a panel short of its cap says so, as text, with a button for a cap it can hold',
     /about 110 Hz, below this 120 Hz cap.*8% slower/.test(refreshHint.textContent)
     && refreshHint.querySelector('button').textContent === 'Use 100 Hz', refreshHint.textContent);
  refreshHint.querySelector('button').click();
  ok('the button fills the field and says to save and restart',
     $('limit_refresh_rate_hz').value === '100' && /Save, then restart/.test(refreshHint.textContent),
     [$('limit_refresh_rate_hz').value, refreshHint.textContent]);
  ok('the saved role is standalone: no sync request, no interval work',
     $('sync_role').value === 'standalone' && syncPolls() === 0, [$('sync_role').value, syncPolls()]);
  ok('the sync poll interval runs while the tab is on screen', intervals.size === 1
     && [...intervals.values()][0].ms === 5000, intervals.size);
  ok('the status bar is hidden for standalone', $('sync_status_bar').classList.contains('hidden'));

  // ── five swaps ──────────────────────────────────────────────────────────
  for (let i = 0; i < 5; i++) await swap();
  await tick(200);
  ok('one mounted page after five swaps', registry.list().length === 1, registry.list().length);
  ok('one sync interval, not six', intervals.size === 1, intervals.size);
  ok('one plugin-list request per swap', count('/api/v3/plugins/installed') === 6, count('/api/v3/plugins/installed'));
  ok('the Vegas order drawn once, not stacked', doc.querySelectorAll('#vegas_plugin_order .plugin-order-item').length === 2,
     doc.querySelectorAll('#vegas_plugin_order .plugin-order-item').length);
  ok('a hostile plugin name is shown as text', $('vegas_plugin_order').textContent.includes(HOSTILE)
     && !doc.querySelector('#vegas_plugin_order img') && !window.pwned);

  // ── the controls ────────────────────────────────────────────────────────
  $('brightness').value = '42';
  fire($('brightness'), 'input');
  ok('the brightness value follows the slider', $('brightness-value').textContent === '42', $('brightness-value').textContent);

  // ── the power supply ────────────────────────────────────────────────────
  const role0 = $('display_role') && $('display_role').value;
  const ownBoard = $('slowdown_hint');  // only when the server is a Pi: count as a Pi 4
  const board0 = ownBoard && ownBoard.dataset.board;
  if (ownBoard) ownBoard.dataset.board = 'pi-4';
  const power = (cols, chain, parallel, brightness) => {
    if ($('display_role')) $('display_role').value = 'panels';
    Object.entries({ cols, chain_length: chain, parallel, brightness })
      .forEach(([id, value]) => { $(id).value = String(value); });
    fire($('brightness'), 'input');
    return $('power_hint').textContent;
  };
  ok('two panels get 10 A, and what ordinary screens use',
     /5 V, 10 A is always enough/.test(power(64, 2, 1, 100)) && /about 3\.5 A/.test($('power_hint').textContent), $('power_hint').textContent);
  ok('...less at a lower brightness, but the same supply',
     /5 V, 10 A/.test(power(64, 2, 1, 80)) && /about 2\.5 A/.test($('power_hint').textContent), $('power_hint').textContent);
  ok('...rows of panels count', /5 V, 20 A/.test(power(64, 2, 2, 90)), $('power_hint').textContent);
  ok('...a panel 128 wide counts as two', power(128, 1, 1, 100) === power(64, 2, 1, 100));
  ok('...and one 256 wide as four', power(256, 1, 1, 100) === power(64, 4, 1, 100));
  ok('...a very big display needs several supplies', /several of 5 V, together 74 A/.test(power(64, 6, 3, 100)), $('power_hint').textContent);
  ok('...and nothing is said while a field is empty', power('', 2, 1, 100) === '');
  const watts = board => displayPage.powerNeeded({ cols: 64, panels: 2, brightness: 50, board });
  ok('...a Pi 5 needs more itself', watts('pi-5').always === 13 && watts('pi-4').always === 10);
  ok('...and WLED has a brightness of its own', watts('esp32').ordinary > watts('pi-4').ordinary);
  if (ownBoard) ownBoard.dataset.board = board0;
  if ($('display_role')) { $('display_role').value = role0; fire($('display_role'), 'change'); }

  $('rows').value = '32'; $('cols').value = '64'; $('chain_length').value = '3'; $('parallel').value = '2';
  fire($('parallel'), 'input');
  ok('the resolution readout is cols x chain by rows x parallel',
     $('display-resolution-value').textContent === '192 × 64 pixels', $('display-resolution-value').textContent);
  $('orientation').value = '90';
  fire($('orientation'), 'change');
  ok('...swapped for a 90-degree orientation', $('display-resolution-value').textContent === '64 × 192 pixels',
     $('display-resolution-value').textContent);
  $('rows').value = '';
  fire($('rows'), 'input');
  ok('...and a dash while a field is empty', $('display-resolution-value').textContent === '—');

  for (const [box, settings, shown] of [['vegas_scroll_enabled', 'vegas_scroll_settings', 'block'],
                                         ['double_sided_enabled', 'double_sided_settings', 'grid']]) {
    $(box).checked = true; fire($(box), 'change');
    const on = $(settings).style.display;
    $(box).checked = false; fire($(box), 'change');
    ok(`${box} shows and hides its settings`, on === shown && $(settings).style.display === 'none',
       [on, $(settings).style.display]);
  }

  // ── the network display ─────────────────────────────────────────────────
  let filtered = 0;
  root().querySelector('.settings-filter').addEventListener('input', () => { filtered++; });
  for (const [role, output, receiver] of [['network', '', 'none'], ['receiver', 'none', ''],
                                          ['panels_and_network', '', 'none'],
                                          ['panels', 'none', 'none']]) {
    $('display_role').value = role;
    fire($('display_role'), 'change');
    ok(`"${role}" shows its own settings only`,
       $('network_output_settings').style.display === output
         && $('network_output_note').style.display === (role === 'network' ? '' : 'none')
         && $('network_both_note').style.display === (role === 'panels_and_network' ? '' : 'none')
         && $('network_receiver_settings').style.display === receiver);
    ok(`"${role}" ${role === 'network' ? 'hides' : 'shows'} the settings of panels here`,
       root().hasAttribute('data-no-panels') === (role === 'network')
         && root().hasAttribute('data-own-pace') === (role === 'panels_and_network'));
  }
  ok('a new role applies the filter box again', filtered > 0, filtered);
  ok('its status is drawn as text', $('network_display_status').textContent === HOSTILE
     && !$('network_display_status').children.length, $('network_display_status').innerHTML);
  slowNetwork = [];
  fireIntervals(); fireIntervals();
  const say = message => ({ status: 'success', data: { state: 'ok', message } });
  await slowNetwork[1](say('newer'));
  await slowNetwork[0](say('older'));
  await tick(20);
  ok('a slow answer does not replace a newer one', $('network_display_status').textContent === 'newer',
     $('network_display_status').textContent);
  slowNetwork = null;
  // ── the list of displays ────────────────────────────────────────────────
  const rows = () => [...$('display_list').children];
  const cell = (row, name) => row.querySelector(`[data-field="${name}"]`);
  const set = (row, name, value) => { cell(row, name).value = value; fire(cell(row, name), 'input'); fire(cell(row, name), 'change'); };
  const listed = () => JSON.parse($('network_displays').value);
  const titles = () => rows().map(r => r.querySelector('[data-title]').textContent).join('|');
  const remove = row => row.querySelectorAll('button')[2].click();
  rows().forEach(remove);
  ok('an empty list is posted as one', $('network_displays').value === '[]' && !rows().length);
  $('add_display').click(); $('add_display').click();
  rows()[0].dataset.id = 'kept';
  set(rows()[0], 'name', HOSTILE); set(rows()[0], 'address', ' pi '); set(rows()[0], 'width', '128');
  set(rows()[0], 'height', '32'); set(rows()[0], 'panel', '64 x 32'); set(rows()[1], 'address', 'two');
  const [one, two] = listed();
  ok('what is typed is posted', one.id === 'kept' && one.name === HOSTILE && one.address === 'pi'
     && one.width === 128 && one.height === 32 && String(one.panel) === '64,32'
     && !('id' in two) && two.address === 'two', $('network_displays').value);
  ok('...and drawn as text', !$('display_list').querySelector('img') && titles() === '1. ' + HOSTILE + '|2. two', titles());
  const powerOf = row => row.querySelector('[data-out="power"]').textContent;
  $('brightness').value = '100'; fire($('brightness'), 'input');
  ok('each display has its own power supply, one of an unknown kind that of the hungriest',
     /5 V, 15 A/.test(powerOf(rows()[0])) && powerOf(rows()[1]) === '' && !/Counted for/.test(powerOf(rows()[0])), powerOf(rows()[0]));
  set(rows()[0], 'panel', '');
  ok('...counted for small panels until their size is known', /panels of 64x32/.test(powerOf(rows()[0])));
  set(rows()[0], 'height', '64');
  const guessed = powerOf(rows()[0]);
  set(rows()[0], 'panel', '64x64');
  ok('...which can need less', /30 A/.test(guessed) && /5 V, 15 A/.test(powerOf(rows()[0])), guessed);
  set(rows()[0], 'height', '32'); set(rows()[0], 'panel', '64x32');
  ok('its own fields are not posted besides', ![...$('display_list').querySelectorAll('input, select')].some(el => el.name));
  const before = posted.length;
  set(rows()[1], 'brightness', '60');
  ok('a new display keeps its brightness for the save', posted.length === before && listed()[1].brightness === 60);
  set(rows()[0], 'brightness', '40');
  await tick(20);
  ok('a saved one takes it over at once', JSON.stringify(posted.slice(before)) === '[{"id":"kept","brightness":40}]'
     && listed()[0].brightness === 40 && /40%/.test(rows()[0].textContent), posted.slice(before));
  set(rows()[0], 'brightness', '50'); set(rows()[0], 'brightness', '60');
  const meanwhile = posted.length - before;
  await tick(100);
  ok('...one value at a time, the newest last', meanwhile === 1
     && posted.slice(before).map(p => p.brightness).join() === '40,60', posted.slice(before));
  posted.length = before;
  const arrow = (row, way) => row.querySelector(`[data-move="${way}"]`);
  ok('the ends of the list go no further', arrow(rows()[0], 'up').disabled && arrow(rows()[1], 'down').disabled
     && !arrow(rows()[0], 'down').disabled);
  arrow(rows()[1], 'up').click();
  ok('a display moves', listed().map(d => d.address).join() === 'two,pi' && titles().startsWith('1. two'), titles());
  ok('...and the keyboard goes with it', window.document.activeElement === arrow(rows()[0], 'down'));
  arrow(rows()[0], 'down').click();
  ok('...and back', listed().map(d => d.address).join() === 'pi,two');

  networkAnswer = { status: 'success', data: { role: 'network', state: 'problem', message: 'differs',
    sizes: [{ address: 'pi', port: 4049, width: 1, height: 1 }, { address: 'pi', port: 4048, width: 192, height: 48 }] } };
  fireIntervals(); await tick(20);
  const matchOf = row => row.querySelector('[data-out="match"]');
  const copy = matchOf(rows()[0]).querySelector('button');
  fireIntervals(); await tick(20);
  ok('a size that differs is offered where it belongs, and the offer stays', copy
     && matchOf(rows()[0]).querySelector('button') === copy && !matchOf(rows()[1]).textContent);
  copy.click();
  ok('...it is filled in', listed()[0].width === 192 && listed()[0].height === 48);
  fireIntervals(); await tick(20);
  ok('...and says to save', /Save, then restart/.test(matchOf(rows()[0]).textContent), matchOf(rows()[0]).textContent);
  set(rows()[0], 'address', 'elsewhere');
  ok('...not for another address', matchOf(rows()[0]).textContent === '');
  set(rows()[0], 'address', 'pi');

  // Saving: numbers corrected on submit are sent, and new rows get their ids.
  const form = $('network_displays').form;
  const htmxEvent = (type, detail) => form.dispatchEvent(new window.CustomEvent(type, { bubbles: true, detail }));
  cell(rows()[0], 'fps').value = '120';
  const parameters = {};
  htmxEvent('htmx:configRequest', { parameters });
  ok('a number corrected on saving is sent', JSON.parse(parameters.network_displays)[0].fps === 120, parameters);
  htmxEvent('htmx:afterRequest', { successful: true, xhr: { responseText: '{"display_ids":["kept","new-id"]}' } });
  ok('a new display gets its id once saved', listed()[1].id === 'new-id' && listed()[0].id === 'kept', listed());
  htmxEvent('htmx:afterRequest', { successful: false, xhr: { responseText: '{"display_ids":["x","y"]}' } });
  ok('...not from a refused save', listed()[0].id === 'kept');
  networkAnswer = { status: 'success', data: { role: 'network', state: 'ok', message: 'fine' } };
  fireIntervals(); await tick(20);
  ok('the offer goes once they match', matchOf(rows()[0]).textContent === '');

  // ── the device with the panels ──────────────────────────────────────────
  const noteOf = row => row.querySelector('[data-out="note"]');
  const step = $('network_scroll_step');
  step.value = ''; fire(step, 'change');
  set(rows()[0], 'device', 'pi-zero');
  ok('a device fills in what suits it', cell(rows()[0], 'fps').value === '30' && listed()[0].fps === 30);
  ok('...and its note is under the row, not in the list of devices', /Tested by/.test(noteOf(rows()[0]).textContent)
     && noteOf(rows()[0]).tagName === 'DIV' && /Waveshare/.test(cell(rows()[0], 'device').options[1].textContent));
  ok('...but how far text moves is not one display\'s to choose', step.value === '' && !noteOf(rows()[0]).querySelector('button'));
  remove(rows()[1]);
  ok('a display can be removed', rows().length === 1 && listed().length === 1);
  const row = rows()[0], note = noteOf(row);
  note.querySelector('button').click();
  ok('a single display does choose it', step.value === '1' && !note.querySelector('button'), note.textContent);
  ok('...and says how well it is known', /Tested by/.test(note.textContent)
     && /docs\/NETWORK_DISPLAY.md$/.test(note.querySelector('a').href), note.textContent);
  set(row, 'fps', '60');
  ok('...too many frames for it are pointed out', /too fast/.test(note.textContent), note.textContent);
  note.querySelector('button').click();
  ok('...and can be put back', cell(row, 'fps').value === '30' && !note.querySelector('button'));
  set(row, 'device', '');
  networkAnswer.data.device = 'pi-4'; networkAnswer.data.address = 'other'; fireIntervals(); await tick(20);
  ok('what another display runs on is not offered', !note.querySelector('button'), note.textContent);
  networkAnswer.data.address = 'pi'; fireIntervals(); await tick(20);
  const offered = note.querySelector('button');
  ok('a display that says what it is offers its settings', offered && /Raspberry Pi 4/.test(offered.textContent), note.textContent);
  offered.click();
  ok('...which are filled in', cell(row, 'device').value === 'pi-4' && cell(row, 'fps').value === '100');
  set(row, 'device', '');
  ok('...again when it is not chosen', !!note.querySelector('button'));
  delete networkAnswer.data.device;
  set(row, 'address', 'new'); fireIntervals(); await tick(20);
  ok('...but not for another address', !note.querySelector('button'), note.textContent);

  // ── the note for a first Pi Zero ────────────────────────────────────────
  const zero = doc.createElement('p');  // the server draws it only there
  zero.id = 'pi_zero_note';
  $('display_role').after(zero);
  const roleBefore = $('display_role').value;
  const noteFor = role => { $('display_role').value = role; fire($('display_role'), 'change'); return zero.style.display; };
  ok('a Pi Zero that only shows a picture gets no advice to do so',
     noteFor('receiver') === 'none' && noteFor('panels') === '' && noteFor('network') === '');
  noteFor(roleBefore); zero.remove();

  // ── the board's usual GPIO slowdown ─────────────────────────────────────
  const slowdown = $('gpio_slowdown'), rio = $('rp1_rio'), rioBefore = rio.value;
  rio.value = '0';
  const hint = doc.createElement('p');  // the server draws it only on a Pi
  hint.id = 'slowdown_hint';
  Object.assign(hint.dataset, { board: 'pi-5', model: HOSTILE, low: '1', high: '3' });
  slowdown.after(hint);
  const slow = value => { slowdown.value = value; fire(slowdown, 'input'); return hint.textContent; };
  ok('the usual GPIO slowdown is said', /: 1 to 3 is usual\.$/.test(slow('2')) && !hint.querySelector('img'), hint.innerHTML);
  ok('...0 is 1 on a Pi 5', /usual\.$/.test(slow('0')) && !/yellow/.test(hint.className));
  hint.dataset.board = 'pi-3';
  ok('...lower is warned about', /garbage/.test(slow('0')) && /yellow/.test(hint.className));
  hint.dataset.board = 'pi-5';
  ok('...higher is fine', /Higher is fine/.test(slow('8')) && !/yellow/.test(hint.className));
  ok('...nothing typed is no warning', /usual\.$/.test(slow('')));
  rio.value = '1'; fire(rio, 'input');
  ok('...and RIO mode, which reverses it, says nothing', hint.textContent === '');
  rio.value = rioBefore; hint.remove();

  // ── finding displays ────────────────────────────────────────────────────
  const search = $('find_displays'), results = $('found_displays');
  set(row, 'address', ' 10.0.0.1 ');
  search.click();
  ok('one search at a time', search.disabled && /Searching/.test(results.textContent));
  await tick(20);
  ok('...asks near the address typed', asked[0].address === '10.0.0.1' && asked[0].port === 4048, asked);
  ok('...a problem is said', !search.disabled && results.textContent === 'type an address', results.textContent);
  foundDisplays = []; search.click(); await tick(20);
  ok('...nothing found says where it looked', /None found in 1 to 254/.test(results.textContent), results.textContent);
  foundDisplays = [{ address: '10.0.0.7', name: HOSTILE, device: 'pi-zero', width: 128, height: 32, other_server: true },
                   { address: '10.0.0.9', name: 'WLED', kind: 'WLED', device: '' }];
  search.click(); await tick(20);
  ok('...displays are drawn as text', results.children.length === 2 && !results.querySelector('img')
     && /10.0.0.7, 128x32/.test(results.textContent), results.innerHTML);
  results.querySelector('button').click();
  const added = rows()[1];
  ok('...and one is added', rows().length === 2 && listed()[1].address === '10.0.0.7' && listed()[1].width === 128
     && listed()[1].fps === 30 && cell(added, 'device').value === 'pi-zero' && /another LEDMatrix/.test(results.textContent), results.textContent);
  set(added, 'name', 'Mine'); set(added, 'width', '1');
  search.click(); await tick(20);
  ok('...once', results.querySelector('button').textContent === 'Update it in the list');
  results.querySelector('button').click();
  ok('...a second time only corrects it', rows().length === 2 && listed()[1].name === 'Mine' && listed()[1].width === 128);
  $('add_display').click();
  results.querySelector('button').click();
  ok('...an empty row is used first', rows().length === 3 && listed()[2].address === '10.0.0.9' && listed()[2].port === 4048);
  rows().slice(1).forEach(remove);

  // ── displays that run WLED ──────────────────────────────────────────────
  wledDisplays = [{ address: 'a', name: HOSTILE, version: '16.1.0', width: 128, height: 32, signal: 98,
                    free_memory: 180676, uptime: 7200, receiving: true, brightness: 60, can_set_up: true, device: 'esp32-s3-waveshare',
                    problems: [HOSTILE, 'two'] }, { address: 'b', error: 'b is off' }];
  for (let i = 0; i < 3; i++) { fireIntervals(); await tick(20); }
  const cards = $('wled_displays').children;
  ok('a card for each WLED display', cards.length === 2 && /98%.*176 KB.*2 h/.test(cards[0].textContent)
     && /b is off/.test(cards[1].textContent), $('wled_displays').textContent);
  ok('...drawn as text', !$('wled_displays').querySelector('img'));
  cards[0].querySelector('button').click();
  const slider = cards[0].querySelector('input[type="range"]');
  ok('...its slider is not part of the form', !slider.name && slider.value === '60');
  slider.value = '90'; fire(slider, 'change'); await tick(20);
  ok('...the button and the slider say what to change', JSON.stringify(posted)
     === '[{"address":"a","action":"set_up"},{"address":"a","brightness":90}]', posted);
  slider.focus();
  wledDisplays = [{ address: 'c', error: 'c is off' }, Object.assign({}, wledDisplays[0], { signal: 55, problems: [] }),
                  { address: 'b', error: 'b is back' }];
  for (let i = 0; i < 3; i++) { fireIntervals(); await tick(20); }
  ok('...a slider in use stays while the rest is updated', window.document.activeElement === slider && slider.value === '90'
     && cards.length === 3 && /c is off/.test(cards[0].textContent) && cards[1].contains(slider)
     && /55%/.test(cards[1].textContent) && !cards[1].querySelector('ul') && /b is back/.test(cards[2].textContent),
     $('wled_displays').textContent);
  slider.blur();
  set(row, 'address', 'a');
  wledDisplays = [{ address: 'a', device: 'esp32-s3-waveshare', problems: [] }];
  for (let i = 0; i < 3; i++) { fireIntervals(); await tick(20); }
  ok('...and so does WLED', /Waveshare/.test(note.textContent), note.textContent);
  wledDisplays = [];
  for (let i = 0; i < 3; i++) { fireIntervals(); await tick(20); }
  ok('...and no card without one', !$('wled_displays').children.length);

  root().querySelector('[data-action="toggle-section"]').click();
  ok('the Advanced button toggles its section once', toggled.join() === 'display-section-advanced-hardware', toggled);

  // ── the scroll-speed hint ───────────────────────────────────────────────
  const hints = count('/api/v3/config/scroll-speed-advice');
  advice = rough;
  for (const v of ['36', '37', '38']) { $('vegas_scroll_speed').value = v; fire($('vegas_scroll_speed'), 'input'); }
  ok('the speed value follows the slider', $('vegas_scroll_speed_value').textContent === '38');
  await tick(250);
  ok('three quick moves make one hint request', count('/api/v3/config/scroll-speed-advice') === hints + 1,
     count('/api/v3/config/scroll-speed-advice') - hints);
  ok('...for the last speed', requests.filter(u => u.includes('advice')).pop().includes('speed=38'));
  const buttons = $('vegas_scroll_speed_hint').querySelectorAll('button');
  ok('a rough speed offers the smooth ones', buttons.length === rough.data.alternatives.length
     && /will run as/.test($('vegas_scroll_speed_hint').textContent), $('vegas_scroll_speed_hint').textContent);
  buttons[0].click();
  ok('picking one sets the slider', $('vegas_scroll_speed').value === String(Math.round(rough.data.alternatives[0].pixels_per_second))
     && $('vegas_scroll_speed_value').textContent === $('vegas_scroll_speed').value, $('vegas_scroll_speed').value);
  advice = smooth;
  await tick(250);
  ok('...and asks again', count('/api/v3/config/scroll-speed-advice') === hints + 2);
  ok('a smooth speed says so', /^Smooth on this panel/.test($('vegas_scroll_speed_hint').textContent),
     $('vegas_scroll_speed_hint').textContent);

  // ── sync: the role ──────────────────────────────────────────────────────
  setRole('leader');
  await tick(20);
  ok('choosing Leader shows the status bar', !$('sync_status_bar').classList.contains('hidden'));
  ok('...shows Position', $('setting-display-sync_follower_position').style.display === '');
  ok('...and asks for the status once', syncPolls() === 1, syncPolls());
  ok('...drawn as text', $('sync_status_content').textContent.includes('No follower detected'),
     $('sync_status_content').textContent);
  setRole('follower');
  await tick(20);
  ok('choosing Follower shows Position', $('setting-display-sync_follower_position').style.display === '');

  // ── sync: the poll runs only while on screen ────────────────────────────
  let polls = syncPolls();
  fireIntervals();
  await tick(20);
  ok('each interval tick polls once', syncPolls() === polls + 1, syncPolls() - polls);
  setTab('logs');
  ok('switching to another tab clears the interval', intervals.size === 0, intervals.size);
  polls = syncPolls();
  setTab('display');
  await tick(20);
  ok('switching back polls at once', syncPolls() === polls + 1 && intervals.size === 1, [syncPolls() - polls, intervals.size]);
  setHidden(true);
  ok('hiding the browser tab clears the interval', intervals.size === 0, intervals.size);
  polls = syncPolls();
  setHidden(false);
  await tick(20);
  ok('showing it polls at once', syncPolls() === polls + 1 && intervals.size === 1, [syncPolls() - polls, intervals.size]);

  // ── sync: states ────────────────────────────────────────────────────────
  async function poll() { fireIntervals(); await tick(20); return $('sync_status_content').textContent; }
  syncAnswer = { status: 'success', data: { role: 'leader', state: 'connected', peer_ip: HOSTILE, peer_chain: 2 } };
  ok('a connected follower, its address as text', (await poll()).includes('Follower connected — ' + HOSTILE)
     && !$('sync_status_content').querySelector('img'), $('sync_status_content').textContent);
  syncAnswer = { status: 'success', data: { role: 'leader', state: 'incompatible', error: 'rows differ ' + HOSTILE } };
  ok('incompatible panels show the reason as text', (await poll()).includes('incompatible')
     && !$('sync_error_detail').classList.contains('hidden') && $('sync_error_text').textContent === 'rows differ ' + HOSTILE
     && !$('sync_error_detail').querySelector('img'));
  syncAnswer = { status: 'success', data: realSync.data };
  ok('the real server\'s answer is drawn', (await poll()).length > 0, $('sync_status_content').textContent);
  syncMode = 'network';
  ok('a failed poll says unavailable', (await poll()).includes('Sync status unavailable'));
  syncAnswer = { status: 'success', data: { role: 'follower', state: 'follower', leader_ip: '10.0.0.2' } };
  syncMode = 'ok';
  ok('receiving from a leader', (await poll()).includes('Receiving from leader — 10.0.0.2'));
  syncMode = 'login';
  ok('a login redirect draws nothing', (await poll()).includes('Receiving from leader'));
  syncMode = 'ok';

  // ── standalone stops asking ─────────────────────────────────────────────
  setRole('standalone');
  polls = syncPolls();
  fireIntervals();
  await tick(20);
  ok('standalone hides the bar and the poll asks nothing',
     $('sync_status_bar').classList.contains('hidden') && syncPolls() === polls, syncPolls() - polls);

  // ── window.updateSyncUI ─────────────────────────────────────────────────
  $('sync_role').value = 'leader';
  polls = syncPolls();
  displayPage.updateSyncUI();
  await tick(20);
  ok('updateSyncUI() applies the role and asks once',
     !$('sync_status_bar').classList.contains('hidden') && syncPolls() === polls + 1, syncPolls() - polls);

  // ── swapped out ─────────────────────────────────────────────────────────
  if (!rows().length) $('add_display').click();
  rows()[0].dataset.id = 'left';
  const beforeLeaving = posted.length;
  set(rows()[0], 'brightness', '30'); set(rows()[0], 'brightness', '70');
  await swap('<p>another tab</p>');
  await tick(100);
  ok('the newest brightness is saved also when the page is left meanwhile',
     posted.slice(beforeLeaving).map(p => p.brightness).join() === '30,70', posted.slice(beforeLeaving));
  ok('nothing left mounted', registry.list().length === 0, registry.list().length);
  ok('no interval left running', intervals.size === 0, intervals.size);
  polls = syncPolls();
  setTab('overview');
  setTab('display');
  setHidden(true);
  setHidden(false);
  await tick(20);
  ok('a swapped-out page never polls again', syncPolls() === polls && intervals.size === 0, syncPolls() - polls);
  const hintsGone = count('/api/v3/config/scroll-speed-advice');
  await swap();
  $('vegas_scroll_speed').value = '40';
  fire($('vegas_scroll_speed'), 'input');
  await swap('<p>another tab</p>');
  await tick(250);
  ok('a hint still waiting out its debounce at the swap is never asked for',
     count('/api/v3/config/scroll-speed-advice') === hintsGone, count('/api/v3/config/scroll-speed-advice') - hintsGone);

  // ── the widget loads late ───────────────────────────────────────────────
  delete window.PluginOrderList;
  const beforeLate = count('/api/v3/plugins/installed');
  await swap();
  ok('no list request while the widget is missing', count('/api/v3/plugins/installed') === beforeLate);
  window.PluginOrderList = widget;
  await tick(150);
  ok('the list starts once the widget arrives', count('/api/v3/plugins/installed') === beforeLate + 1);
  delete window.PluginOrderList;
  await swap();
  const beforeGone = count('/api/v3/plugins/installed');
  await swap('<p>another tab</p>');
  window.PluginOrderList = widget;
  await tick(250);
  ok('a page swapped away while waiting starts nothing', count('/api/v3/plugins/installed') === beforeGone);

  ok('no console errors', logged.length === 0, logged);
  ok('no DOM errors', errs.length === 0, errs);

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
