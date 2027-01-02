/*
 * pages/display.js -- the Display tab (templates/v3/partials/display.html):
 * the panel hardware, Vegas scroll mode, double-sided and multi-display
 * sync settings.
 *
 * The form itself stays plain htmx (hx-post with json-enc, and its hx-on
 * call to the shared showSaveResult, as the Rotation and General forms
 * keep). This module does what the partial's inline scripts did:
 *   - the brightness value next to its slider
 *   - the live "Your display: W x H pixels" readout, and the power supply for it
 *   - showing the Vegas and double-sided settings only while each is on
 *   - the scroll-speed hint (what the panel really does with a speed), asked
 *     of the server 150 ms after the slider stops; a newer answer wins
 *   - the Vegas plugin order (the shared plugin-order-list widget, as the
 *     Rotation tab uses; its plugin-list request carries ctx.signal)
 *   - the Advanced section's toggle button (data-action="toggle-section",
 *     calling the shared window.toggleSection the settings search also uses)
 *   - the multi-display sync role, and its status, polled every 5 s through
 *     ctx.visibility: only while the Display tab is on screen and the
 *     browser tab is visible, and never after the partial is swapped out
 *
 * The old global updateSyncUI is a deprecated alias made in core/boot.js; it
 * forwards to the export of the same name at the bottom of this file.
 */

const SYNC_POLL_MS = 5000;
const WLED_EVERY = 3;  // of those polls: it asks the displays themselves
const HINT_DELAY_MS = 150;
const RETRY_MS = 100;
const MAX_TRIES = 50;
const RESOLUTION_INPUTS = ['rows', 'cols', 'chain_length', 'parallel'];

// The mounted page, for the deprecated alias (boot.js).
let active = null;

function quiet(error) {
    return !!error && (error.name === 'AbortError' || error.loginRequired);
}

// ── the "Your display" readout ───────────────────────────────────────────────
// width = cols x chain_length, height = rows x parallel (the chain-length
// tooltip's math), swapped for a 90/270 orientation. A custom pixel mapper
// can change it further; src/display_geometry.py models those.
function showResolution(root) {
    const out = root.querySelector('#display-resolution-value');
    if (!out) return;
    const read = function(id) {
        const el = root.querySelector('#' + id);
        return el ? parseInt(el.value, 10) : NaN;
    };
    const rows = read('rows');
    const cols = read('cols');
    const chain = read('chain_length');
    const parallel = read('parallel');
    if ([rows, cols, chain, parallel].some(function(n) { return !Number.isFinite(n) || n <= 0; })) {
        out.textContent = '—';
        return;
    }
    let w = cols * chain;
    let h = rows * parallel;
    const orientation = root.querySelector('#orientation');
    if (orientation && (orientation.value === '90' || orientation.value === '270')) {
        [w, h] = [h, w];
    }
    out.textContent = w + ' × ' + h + ' pixels';
}

// ── the power supply ─────────────────────────────────────────────────────────
// docs/HARDWARE.md#power explains the numbers. A panel lights two rows at a
// time, so its width counts, not its height.
const PANEL_AMPS = 4;           // all white at full brightness, as makers state
const WIDEST_SINGLE_PANEL = 96; // a wider one counts as several of 64
const ORDINARY_PICTURE = 0.28;  // light of the brightest plugin pictures; 1 is all white
const SUPPLY_AMPS = [10, 15, 20, 30, 40, 60];

/** The amps that are always enough, and those ordinary screens use at most. */
export function powerNeeded({ cols, panels, brightness, board }) {
    const full = panels * PANEL_AMPS * (cols > WIDEST_SINGLE_PANEL ? Math.ceil(cols / 64) : 1);
    // As the panel library dims (CIE 1931). WLED has a brightness of its own.
    const light = board === 'esp32' ? 1 : Math.pow((brightness + 16) / 116, 3);
    return {
        always: full + (board === 'pi-5' ? 5 : 2),
        ordinary: full * light * ORDINARY_PICTURE + (board === 'pi-5' ? 2.5 : 1.25),
    };
}

function powerText(cols, panels, brightness, board) {
    if (![cols, panels, brightness].every(n => n > 0)) return '';
    const need = powerNeeded({ cols, panels, brightness, board });
    const supply = SUPPLY_AMPS.find(amps => amps >= need.always);
    return 'Power supply: ' + (supply ? '5 V, ' + supply + ' A' : 'several of 5 V, together ' + need.always + ' A,')
        + ' is always enough, even for an all white picture at full brightness. Ordinary screens at '
        + (board === 'esp32' ? 'full brightness' : 'this brightness') + ' use at most about '
        + need.ordinary.toFixed(1) + ' A, so a smaller one can do.';
}

/** For the panels here, and in the list for those of each network display. */
function showPower(root) {
    const out = root.querySelector('#power_hint');
    if (!out) return;
    const read = function(id) { return parseInt((root.querySelector('#' + id) || {}).value, 10); };
    const slowdown = root.querySelector('#slowdown_hint');  // only on a Pi
    out.textContent = powerText(read('cols'), read('chain_length') * read('parallel'), read('brightness'),
        slowdown && slowdown.dataset.board);
    rowsOf(root).forEach(function(row) {
        const d = displayOf(row);
        // Panels of another size may need less; 64x32 ones need the most.
        const [cols, rows] = d.panel || [64, d.height % 32 ? d.height : 32];
        // Not said which device it is? Count the one that needs most.
        const target = d.device || 'pi-5';
        const text = powerText(cols, Math.ceil(d.width / cols) * Math.ceil(d.height / rows), read('brightness'),
            target.startsWith('esp32') ? 'esp32' : target);
        row.querySelector('[data-out="power"]').textContent = text && !d.panel
            ? text + ' Counted for panels of ' + cols + 'x' + rows + ': enter the size of yours under More.' : text;
    });
}

// ── the scroll-speed hint ────────────────────────────────────────────────────
// Only speeds that advance a whole number of pixels per refresh look smooth,
// and which those are depends on the panel, so the server works it out.
function refreshScrollSpeedHint(root, ctx) {
    const win = root.ownerDocument.defaultView;
    const slider = root.querySelector('#vegas_scroll_speed');
    win.clearTimeout(ctx.state.hintTimer);
    ctx.state.hintTimer = win.setTimeout(function() {
        ctx.state.hintTimer = null;
        const hint = root.querySelector('#vegas_scroll_speed_hint');
        if (!hint || !slider || ctx.signal.aborted) return;
        ctx.state.hintSeq = (ctx.state.hintSeq || 0) + 1;
        const seq = ctx.state.hintSeq;
        const q = new win.URLSearchParams({ speed: slider.value, min: slider.min, max: slider.max });
        ctx.api.get('/api/v3/config/scroll-speed-advice?' + q, { signal: ctx.signal })
            .then(function(body) {
                if (seq !== ctx.state.hintSeq || body.status !== 'success') return;
                renderScrollSpeedHint(root, hint, slider, body.data);
            })
            .catch(function(error) {
                // A refused request keeps the last hint, as before; a failed
                // or unreadable one clears it.
                if (quiet(error) || error.body) return;
                hint.textContent = '';
            });
    }, HINT_DELAY_MS);
}

// ── the refresh-cap hint ─────────────────────────────────────────────────────
// Scroll speeds are worked out against the cap, so a panel that cannot reach
// it runs every scroll slow. The display has measured a cap it can hold.
function showRefreshRateHint(root, ctx) {
    const hint = root.querySelector('#limit_refresh_rate_hz_hint');
    const input = root.querySelector('#limit_refresh_rate_hz');
    if (!hint || !input) return;
    const doc = root.ownerDocument;
    const win = doc.defaultView;
    ctx.api.get('/api/v3/config/refresh-rate', { signal: ctx.signal })
        .then(function(body) {
            const s = body.status === 'success' && body.data.shortfall;
            hint.textContent = '';
            if (!s) return;
            hint.appendChild(doc.createTextNode(
                'This panel refreshes at about ' + Math.round(s.measured_hz) +
                ' Hz, below this ' + Math.round(s.planned_hz) + ' Hz cap, so scrolls run about ' +
                s.slow_percent + '% slower than set.' + (s.suggested_cap_hz ? ' ' : '')));
            if (!s.suggested_cap_hz) return;
            const btn = doc.createElement('button');
            btn.type = 'button';
            btn.className = 'underline font-medium';
            btn.textContent = 'Use ' + s.suggested_cap_hz + ' Hz';
            btn.addEventListener('click', function() {
                input.value = s.suggested_cap_hz;
                input.dispatchEvent(new win.Event('input', { bubbles: true }));
                input.dispatchEvent(new win.Event('change', { bubbles: true }));
                hint.textContent = 'Save, then restart the display, to apply ' +
                    s.suggested_cap_hz + ' Hz.';
            });
            hint.appendChild(btn);
            hint.appendChild(doc.createTextNode(', a cap it can hold.'));
        })
        .catch(function(error) {
            if (quiet(error) || error.body) return;
            hint.textContent = '';
        });
}

function renderScrollSpeedHint(root, hint, slider, a) {
    const doc = root.ownerDocument;
    const win = doc.defaultView;
    const ap = a.applied;
    const motion = ap.pixels_per_frame + ' px every ' + ap.frame_hold +
        ' refresh' + (ap.frame_hold === 1 ? '' : 'es');
    hint.textContent = '';
    hint.className = 'mt-1 text-xs ' + (a.smooth && a.exact ? 'text-green-700' : 'text-amber-700');
    const line = doc.createElement('span');
    if (a.smooth && a.exact) {
        line.textContent = 'Smooth on this panel (' + motion + ', ' + a.refresh_hz + ' Hz).';
    } else {
        line.textContent = a.requested + ' px/s will run as ' + ap.pixels_per_second +
            ' px/s (' + motion + ', ' + ap.steppiness + ') on this ' + a.refresh_hz +
            ' Hz panel.' + (a.alternatives.length ? ' Smooth speeds: ' : '');
    }
    hint.appendChild(line);
    a.alternatives.forEach(function(alt, i) {
        if (i > 0) hint.appendChild(doc.createTextNode(' '));
        const value = Math.round(alt.pixels_per_second);
        const btn = doc.createElement('button');
        btn.type = 'button';
        btn.className = 'underline font-medium';
        btn.textContent = value + ' px/s';
        btn.addEventListener('click', function() {
            slider.value = value;
            slider.dispatchEvent(new win.Event('input', { bubbles: true }));
        });
        hint.appendChild(btn);
    });
}

// ── the Vegas plugin order ───────────────────────────────────────────────────
// The widget is a classic deferred script and normally loads before this
// module runs; the short retry covers a page that arrives first anyway.
function startPluginOrder(root, ctx) {
    const container = root.querySelector('#vegas_plugin_order');
    if (!container) return;
    const win = root.ownerDocument.defaultView;
    let tries = 0;
    function attempt() {
        ctx.state.orderTimer = null;
        if (ctx.signal.aborted) return;
        const widget = win.PluginOrderList;
        if (!widget) {
            if (++tries < MAX_TRIES) {
                ctx.state.orderTimer = win.setTimeout(attempt, RETRY_MS);
            } else {
                container.textContent = 'Could not load the reorder widget — reload the page to try again.';
                container.className = 'text-sm text-red-500';
            }
            return;
        }
        widget.init({
            containerId: 'vegas_plugin_order',
            orderInputId: 'vegas_plugin_order_value',
            excludedInputId: 'vegas_excluded_plugins_value',
            showVegasModeBadge: true,
            signal: ctx.signal,
        });
    }
    attempt();
}

// ── multi-display sync ───────────────────────────────────────────────────────
function syncRole(root) {
    const select = root.querySelector('#sync_role');
    return select ? select.value : null;
}

/** Show the status bar and the follower's Position field for the chosen role. */
function showSyncRole(root) {
    const role = syncRole(root);
    const bar = root.querySelector('#sync_status_bar');
    const position = root.querySelector('#setting-display-sync_follower_position');
    const errorDetail = root.querySelector('#sync_error_detail');
    if (!bar || !position) return role;
    if (role === 'standalone') {
        bar.classList.add('hidden');
        if (errorDetail) errorDetail.classList.add('hidden');
        position.style.display = 'none';
    } else {
        bar.classList.remove('hidden');
        // Both devices read their own copy: the leader to cut the follower's
        // part of a scroll, the follower in Vegas mode.
        position.style.display = '';
    }
    return role;
}

function pollSyncStatus(root, ctx) {
    const role = syncRole(root);
    if (!role || role === 'standalone' || ctx.signal.aborted) return;
    ctx.api.get('/api/v3/sync/status', { signal: ctx.signal })
        .then(function(body) { renderSyncStatus(root, body.data || {}); })
        .catch(function(error) {
            if (!quiet(error)) renderSyncStatus(root, { state: 'unknown' });
        });
}

function renderSyncStatus(root, d) {
    const doc = root.ownerDocument;
    const content = root.querySelector('#sync_status_content');
    const errorDetail = root.querySelector('#sync_error_detail');
    const errorText = root.querySelector('#sync_error_text');
    if (!content) return;

    const state = d.state || 'unknown';
    const role = d.role || 'unknown';
    let icon, colorClass, text;

    if (state === 'connected' || state === 'follower') {
        icon = '●';
        colorClass = 'bg-green-50 border-green-200 text-green-800';
        const peer = d.peer_ip || d.leader_ip || 'peer';
        text = role === 'leader'
            ? 'Follower connected — ' + peer + ' (chain ' + (d.peer_chain || '?') + ')'
            : 'Receiving from leader — ' + peer;
        errorDetail.classList.add('hidden');
    } else if (state === 'incompatible') {
        icon = '⚠';
        colorClass = 'bg-yellow-50 border-yellow-200 text-yellow-800';
        text = 'Follower connected but incompatible panels';
        if (d.error) {
            errorText.textContent = d.error;
            errorDetail.classList.remove('hidden');
        }
    } else if (state === 'no_peer' || state === 'standalone') {
        icon = '○';
        colorClass = 'bg-gray-50 border-gray-200 text-gray-600';
        text = role === 'leader' ? 'No follower detected' : 'Searching for leader…';
        errorDetail.classList.add('hidden');
    } else if (state === 'starting') {
        icon = '○';
        colorClass = 'bg-gray-50 border-gray-200 text-gray-500';
        text = 'Display process starting…';
        errorDetail.classList.add('hidden');
    } else {
        icon = '✕';
        colorClass = 'bg-red-50 border-red-200 text-red-700';
        text = 'Sync status unavailable';
        errorDetail.classList.add('hidden');
    }

    content.className = 'flex items-start space-x-2 p-3 rounded-lg border text-sm ' + colorClass;
    content.textContent = '';
    const iconSpan = doc.createElement('span');
    iconSpan.className = 'font-bold text-lg leading-none';
    iconSpan.textContent = icon;
    const textSpan = doc.createElement('span');
    textSpan.textContent = text;
    content.appendChild(iconSpan);
    content.appendChild(textSpan);
}

/** The Role menu changed: show what goes with the new role, and ask for its status now. */
function changeSyncRole(root, ctx) {
    if (showSyncRole(root) !== 'standalone') pollSyncStatus(root, ctx);
}

// ── network display ──────────────────────────────────────────────────────────
const NETWORK_COLORS = { ok: 'text-green-600', waiting: 'text-yellow-700', problem: 'text-red-600' };

function showDisplayRole(root) {
    const select = root.querySelector('#display_role');
    if (!select) return;
    const both = 'panels_and_network';
    const shown = { network_output_settings: ['network', both], network_output_note: ['network'],
                    network_both_note: [both], network_receiver_settings: ['receiver'],
                    pi_zero_note: ['panels', 'network', both] };
    Object.entries(shown).forEach(function([id, roles]) {
        const el = root.querySelector('#' + id);
        if (el) el.style.display = roles.includes(select.value) ? '' : 'none';
    });
    // Without panels here, their settings are hidden (base.html), not disabled:
    // they are kept for when the panels are used again.
    root.toggleAttribute('data-no-panels', select.value === 'network');
    // Panels here set the pace of scrolling for the network displays too.
    root.toggleAttribute('data-own-pace', select.value === both);
}

const SUPPORT = { tested: 'Tested by LEDMatrix\'s developers.',
                  expected: 'Should work, but nobody has reported trying it yet.' };

function setField(el, value) {
    const win = el.ownerDocument.defaultView;
    el.value = value;
    el.dispatchEvent(new win.Event('input', { bubbles: true }));
    el.dispatchEvent(new win.Event('change', { bubbles: true }));
}

// ── the list of network displays ─────────────────────────────────────────────
// The rows are the state. collectDisplays() writes them to the one hidden field
// the form posts; the server gives a new display its id.
function make(doc, tag, className, text) {
    const el = doc.createElement(tag);
    el.className = className || '';
    if (text) el.textContent = text;
    return el;
}

function linkButton(doc, text, act) {
    const button = make(doc, 'button', 'underline font-medium', text);
    button.type = 'button';
    button.addEventListener('click', act);
    return button;
}

function rowsOf(root) {
    return Array.from(root.querySelectorAll('#display_list > li'));
}

function fieldOf(row, name) {
    return row.querySelector('[data-field="' + name + '"]');
}

const NUMERIC = ['port', 'fps', 'width', 'height', 'brightness', 'pitch_mm'];

function displayOf(row) {
    const found = row.dataset.id ? [['id', row.dataset.id]] : [];
    row.querySelectorAll('[data-field]').forEach(function(el) {
        const name = el.dataset.field, value = el.value.trim();
        if (!value) return;
        if (name === 'panel') {
            const sides = value.split(/\D+/).map(Number);
            if (sides.length === 2 && sides[0] && sides[1]) found.push([name, sides]);
        } else {
            found.push([name, NUMERIC.includes(name) ? Number(value) : value]);
        }
    });
    return Object.fromEntries(found);
}

function collectDisplays(root) {
    const field = root.querySelector('#network_displays');
    const rows = rowsOf(root);
    if (field) field.value = JSON.stringify(rows.map(displayOf));
    showPower(root);
    rows.forEach(function(row, index) {
        row.querySelector('[data-title]').textContent = (index + 1) + '. ' +
            (fieldOf(row, 'name').value.trim() || fieldOf(row, 'address').value.trim() || 'New display');
        row.querySelector('[data-move="up"]').disabled = index === 0;
        row.querySelector('[data-move="down"]').disabled = index === rows.length - 1;
    });
}

/** What is known about a row's device, and an offer when a setting doesn't suit it. */
function showDevice(root, row) {
    const select = fieldOf(row, 'device');
    const out = row.querySelector('[data-out="note"]');
    const fps = fieldOf(row, 'fps');
    const step = root.querySelector('#network_scroll_step');
    const doc = root.ownerDocument;
    out.textContent = '';
    if (!select.value) {
        offerDevice(row, select, out);
        return;
    }
    const d = select.selectedOptions[0].dataset;
    const line = make(doc, 'p', '', [SUPPORT[d.support] || '', d.note].filter(Boolean).join(' ') + ' ');
    const guide = make(doc, 'a', 'underline', 'Setup guide');
    Object.assign(guide, { target: '_blank', rel: 'noopener',
                           href: 'https://github.com/ChuckBuilds/LEDMatrix/blob/main/docs/' + encodeURIComponent(d.guide) });
    line.appendChild(guide);
    out.appendChild(line);
    // How far text moves is one setting for all: only a single display decides it.
    const alone = rowsOf(root).length === 1;
    const tooFast = Number(fps.value) > Number(d.maxFps);
    if (fps.value === d.fps && (!alone || !step || step.value === d.step)) return;
    const offer = make(doc, 'p', 'mt-1 ' + (tooFast ? 'text-yellow-700' : ''),
        tooFast ? 'More than ' + d.maxFps + ' frames per second is too fast for this device. '
            : 'You have changed the suggested settings. ');
    offer.appendChild(linkButton(doc, 'Use the suggested ones (' + d.fps + ' frames per second)',
        function() { useDevice(root, row); }));
    out.appendChild(offer);
}

function showDevices(root) {
    rowsOf(root).forEach(function(row) { showDevice(root, row); });
}

/** A device that said what it is, before anyone has chosen one. */
function offerDevice(row, select, out) {
    const option = Array.from(select.options).find(function(one) {
        return one.value && one.value === row.dataset.found; });
    if (option) {
        out.appendChild(linkButton(row.ownerDocument, 'Use the settings for ' + option.textContent,
            function() { setField(select, option.value); }));
    }
}

function rowAt(root, address) {
    return rowsOf(root).find(function(row) { return fieldOf(row, 'address').value.trim() === address; });
}

/** What the display at an address runs on. */
function deviceFound(root, id, address) {
    const row = id && address ? rowAt(root, address) : null;
    if (!row || row.dataset.found === id) return;
    row.dataset.found = id;
    showDevice(root, row);
}

function useDevice(root, row) {
    const chosen = fieldOf(row, 'device').selectedOptions[0];
    if (chosen && chosen.value) {
        setField(fieldOf(row, 'fps'), chosen.dataset.fps);
        const step = root.querySelector('#network_scroll_step');
        if (step && rowsOf(root).length === 1) setField(step, chosen.dataset.step);
    }
    showDevice(root, row);
}

function portOf(row) {
    return Number(fieldOf(row, 'port').value) || 4048;
}

function clearOffer(row) {
    const out = row.querySelector('[data-out="match"]');
    delete out.dataset.offer;
    out.textContent = '';
}

/** Offer the size a display says it has when another one is entered. */
function offerSizes(root, sizes) {
    rowsOf(root).forEach(function(row) {
        const out = row.querySelector('[data-out="match"]');
        const size = (sizes || []).find(function(one) {
            return one.address === fieldOf(row, 'address').value.trim() && one.port === portOf(row); });
        // Drawn once per offer: the poll must not take the button, or what it said
        // when it was used, away every few seconds.
        const offer = size ? size.width + 'x' + size.height : '';
        if ((out.dataset.offer || '') === offer) return;
        out.dataset.offer = offer;
        out.textContent = '';
        if (!size) return;
        out.appendChild(linkButton(root.ownerDocument, 'Use the size it says it has (' + offer + ')', function() {
            setField(fieldOf(row, 'width'), size.width);
            setField(fieldOf(row, 'height'), size.height);
            out.textContent = 'Filled in. Save, then restart the display.';
        }));
    });
}

function moveDisplay(root, row, up) {
    const other = up ? row.previousElementSibling : row.nextElementSibling;
    if (!other) return;
    if (up) other.before(row); else other.after(row);
    changedDisplays(root);
    // The button may be off now, at the end of the list; the keyboard stays with the row.
    const button = row.querySelector('[data-move="' + (up ? 'up' : 'down') + '"]');
    (button.disabled ? row.querySelector('[data-move]:not([disabled])') : button).focus();
}

function changedDisplays(root) {
    collectDisplays(root);
    showDevices(root);
}

function displayRow(root, d) {
    const doc = root.ownerDocument;
    const row = make(doc, 'li', 'border border-gray-300 rounded-lg p-3');
    if (d.id) row.dataset.id = d.id;
    const head = make(doc, 'div', 'flex items-center gap-3 mb-2 text-sm');
    const title = make(doc, 'span', 'font-medium text-gray-900 flex-1');
    title.dataset.title = '';
    head.appendChild(title);
    [['up', '↑', 'Move left in the picture'], ['down', '↓', 'Move right in the picture']].forEach(function([way, sign, label]) {
        const button = make(doc, 'button', 'px-2 py-1 border border-gray-300 rounded disabled:opacity-50', sign);
        button.type = 'button';
        button.dataset.move = way;
        button.title = label;
        button.setAttribute('aria-label', label);
        button.addEventListener('click', function() { moveDisplay(root, row, way === 'up'); });
        head.appendChild(button);
    });
    head.appendChild(linkButton(doc, 'Remove', function() {
        row.remove();
        changedDisplays(root);
        root.querySelector('#add_display').focus();
    }));
    row.appendChild(head);

    const given = new Map(Object.entries(d));
    const field = function(parent, name, label, attributes) {
        const wrap = make(doc, 'label', 'block text-sm font-medium text-gray-700', label);
        const input = make(doc, attributes.options ? 'select' : 'input', 'form-control mt-1');
        input.dataset.field = name;
        if (attributes.options) input.appendChild(attributes.options.cloneNode(true));
        else Object.assign(input, { type: 'text', autocomplete: 'off' }, attributes);
        const value = name === 'panel' ? (Array.isArray(d.panel) ? d.panel.join('x') : '') : given.get(name);
        if (value != null) input.value = value;
        wrap.appendChild(input);
        parent.appendChild(wrap);
        return input;
    };
    const grid = make(doc, 'div', 'grid grid-cols-2 md:grid-cols-3 gap-3');
    field(grid, 'name', 'Name', { placeholder: 'Living room', maxLength: 60 });
    const device = field(grid, 'device', 'Device with the panels',
        { options: root.querySelector('#network_device_options').content });
    const address = field(grid, 'address', 'Address', { placeholder: '192.168.1.50' });
    field(grid, 'width', 'Width in pixels', { type: 'number', min: 1, max: 4096, placeholder: '128' });
    field(grid, 'height', 'Height in pixels', { type: 'number', min: 1, max: 1024, placeholder: '32' });
    field(grid, 'fps', 'Frames per second', { type: 'number', min: 1, max: 120, placeholder: '100' });
    field(grid, 'pitch_mm', 'LED spacing in mm (P4 = 4)', { type: 'number', min: 1, max: 20, step: 'any', placeholder: '2.5' });
    row.appendChild(grid);

    const bright = make(doc, 'label', 'flex items-center gap-2 mt-3 text-sm font-medium text-gray-700', 'Brightness');
    const slider = make(doc, 'input', 'flex-1');
    Object.assign(slider, { type: 'range', min: 1, max: 100, value: d.brightness || 100 });
    slider.dataset.field = 'brightness';
    const level = make(doc, 'span', 'w-12 text-right', slider.value + '%');
    slider.addEventListener('input', function() { level.textContent = slider.value + '%'; });
    bright.appendChild(slider);
    bright.appendChild(level);
    row.appendChild(bright);

    const more = make(doc, 'details', 'mt-2 text-sm');
    more.appendChild(make(doc, 'summary', 'cursor-pointer text-gray-600', 'More'));
    const extra = make(doc, 'div', 'grid grid-cols-2 md:grid-cols-3 gap-3 mt-2');
    field(extra, 'panel', 'Size of one panel', { placeholder: '64x32' });
    field(extra, 'port', 'Port', { type: 'number', min: 1, max: 65535, placeholder: '4048' });
    more.appendChild(extra);
    row.appendChild(more);
    ['note', 'match', 'power'].forEach(function(name) {
        const out = make(doc, 'div', 'text-sm text-gray-600 mt-2');
        out.dataset.out = name;
        if (name !== 'power') out.setAttribute('aria-live', 'polite');
        row.appendChild(out);
    });

    fieldOf(row, 'port').addEventListener('input', function() { clearOffer(row); });
    address.addEventListener('input', function() {
        delete row.dataset.found;
        clearOffer(row);
        showDevice(root, row);
    });
    device.addEventListener('change', function() { useDevice(root, row); });
    fieldOf(row, 'fps').addEventListener('change', function() { showDevice(root, row); });
    return row;
}

function addDisplay(root, d) {
    const row = displayRow(root, d);
    root.querySelector('#display_list').appendChild(row);
    changedDisplays(root);
    return row;
}

// By the id of the display: the newest value to save, while another is on its way. One
// at a time, or an older one could be saved last. Kept when the page is left.
const nextBrightness = new Map();

/** A saved display takes over its brightness at once, to compare it with the one beside it. */
function sendBrightness(slider, ctx) {
    const id = slider.closest('li').dataset.id;
    if (!id) return;  // new: saved with the rest
    const busy = nextBrightness.has(id);
    nextBrightness.set(id, Number(slider.value));
    if (busy) return;
    const send = function() {
        const brightness = nextBrightness.get(id);
        ctx.api.post('/api/v3/display/network/brightness', { id: id, brightness: brightness })
            .catch(function(error) {
                if (!ctx.signal.aborted && !quiet(error)) ctx.notify(error.message, 'error');
            })
            .then(function() {
                if (nextBrightness.get(id) === brightness) nextBrightness.delete(id);
                else send();
            });
    };
    send();
}

function startDisplayList(root, ctx, on) {
    const list = root.querySelector('#display_list');
    const field = root.querySelector('#network_displays');
    if (!list || !field) return;
    let displays = [];
    try { displays = JSON.parse(field.value || '[]'); } catch { /* an empty list, then */ }
    displays.forEach(function(d) { list.appendChild(displayRow(root, d)); });
    changedDisplays(root);
    ['input', 'change'].forEach(function(name) {
        list.addEventListener(name, function() { collectDisplays(root); }, on);
    });
    list.addEventListener('change', function(event) {
        if (event.target.dataset.field === 'brightness') sendBrightness(event.target, ctx);
    }, on);
    root.querySelector('#add_display').addEventListener('click', function() {
        fieldOf(addDisplay(root, {}), 'name').focus();
    }, on);
    const form = field.form;
    let sent = [];
    // Saving first corrects numbers out of range, without an event for each.
    form.addEventListener('htmx:configRequest', function(event) {
        if (event.target !== form) return;
        collectDisplays(root);
        event.detail.parameters.network_displays = field.value;
        sent = rowsOf(root);
    }, on);
    form.addEventListener('htmx:afterRequest', function(event) {
        if (event.target !== form || !event.detail.successful) return;
        let ids;
        try { ids = JSON.parse(event.detail.xhr.responseText).display_ids; } catch { return; }
        if (!Array.isArray(ids) || ids.length !== sent.length) return;
        sent.forEach(function(row, index) { row.dataset.id = ids.at(index); });
        collectDisplays(root);
    }, on);
}

/** What GPIO slowdown is usual on this board. RIO mode (Pi 5) turns it around. */
function showSlowdownHint(root) {
    const out = root.querySelector('#slowdown_hint');
    const field = root.querySelector('#gpio_slowdown');
    if (!out || !field) return;
    const rio = root.querySelector('#rp1_rio');
    const low = Number(out.dataset.low), high = Number(out.dataset.high);
    const pi5 = out.dataset.board === 'pi-5';
    let value = field.value === '' ? NaN : Number(field.value);
    if (pi5 && value === 0) value = 1;  // the library does the same
    if (pi5 && rio && rio.value === '1') {
        out.textContent = '';
        return;
    }
    const range = out.dataset.model + ': ' + low + ' to ' + high + ' is usual.';
    out.className = 'text-sm mt-1 ' + (value < low ? 'text-yellow-700' : 'text-gray-600');
    out.textContent = range + (value < low ? ' Lower can show garbage or flicker.'
        : value > high ? ' Higher is fine if your panels need it, but refreshes them less often.' : '');
}

let networkPolls = 0;  // a slow answer must not replace a newer one

function pollNetworkDisplay(root, ctx) {
    const out = root.querySelector('#network_display_status');
    if (!out || ctx.signal.aborted) return;
    const poll = ++networkPolls;
    ctx.api.get('/api/v3/display/network', { signal: ctx.signal })
        .then(function(body) {
            if (poll !== networkPolls) return;
            const d = body.data || {};
            out.textContent = d.message || '';
            out.className = 'text-sm mt-3 ' + (NETWORK_COLORS[d.state] || 'text-gray-600');
            offerSizes(root, d.sizes);
            deviceFound(root, d.device, d.address);
        })
        .catch(function(error) {
            if (poll === networkPolls && !quiet(error)) out.textContent = '';
        });
}

// ── displays that run WLED ───────────────────────────────────────────────────
function wledFacts(d) {
    const minutes = Math.floor((d.uptime || 0) / 60);
    const facts = ['WLED ' + d.version, d.board, d.width ? d.width + 'x' + d.height : '',
                   d.signal == null ? '' : 'Wi-Fi ' + d.signal + '%',
                   d.free_memory == null ? '' : Math.round(d.free_memory / 1024) + ' KB memory free',
                   'on for ' + (minutes < 60 ? minutes + ' min' : Math.floor(minutes / 60) + ' h'),
                   d.receiving ? 'receiving the picture' : 'not receiving a picture'];
    return facts.filter(Boolean).join(' · ');
}

function wledCard(root, ctx, d) {
    const doc = root.ownerDocument;
    const make = function(tag, className, text) {
        const el = doc.createElement(tag);
        el.className = className;
        if (text) el.textContent = text;
        return el;
    };
    const card = make('div', 'border border-gray-300 rounded-lg p-3 text-sm');
    card.dataset.address = d.address;
    card.appendChild(make('p', 'font-medium text-gray-900', (d.name || 'Display') + ' (' + d.address + ')'));
    if (d.error) {
        card.appendChild(make('p', 'text-yellow-700', d.error));
        return card;
    }
    card.appendChild(make('p', 'text-gray-600', wledFacts(d)));

    const send = function(body) {
        return ctx.api.post('/api/v3/display/wled', Object.assign({ address: d.address }, body), { signal: ctx.signal })
            .then(function(answer) { if (body.action) ctx.notify(answer.message, 'success'); })
            .catch(function(error) { if (!quiet(error)) ctx.notify(error.message, 'error'); });
    };
    const label = make('label', 'flex items-center gap-2 mt-2 text-gray-700', 'WLED brightness');
    const slider = make('input', 'flex-1');
    Object.assign(slider, { type: 'range', min: 1, max: 255, value: d.brightness || 1 });
    slider.addEventListener('change', function(event) {
        event.stopPropagation();  // not a field of the form around it
        send({ brightness: Number(slider.value) });
    });
    label.appendChild(slider);
    card.appendChild(label);

    if (d.problems.length) {
        const list = make('ul', 'list-disc ml-5 mt-2 text-red-600');
        d.problems.forEach(function(problem) { list.appendChild(make('li', '', problem)); });
        card.appendChild(list);
        if (d.can_set_up) {
            const button = make('button', 'underline font-medium mt-2', 'Correct these in WLED');
            button.type = 'button';
            button.addEventListener('click', function() {
                button.disabled = true;
                send({ action: 'set_up' }).then(function() { button.disabled = false; });
            });
            card.appendChild(button);
        } else {
            card.appendChild(make('p', 'mt-2 text-gray-600',
                'First choose the HUB75 type once in WLED, under Config > LED Preferences.'));
        }
    }
    return card;
}

/** Give ``parent`` new children, but leave ``kept`` where it is, for the one at ``index``. */
function replaceAround(parent, children, kept, index) {
    Array.from(parent.childNodes).forEach(function(node) { if (node !== kept) node.remove(); });
    kept.before(...children.slice(0, index));
    kept.after(...children.slice(index + 1));
}

/** Show new cards. A slider in use stays: replacing it would take the focus away. */
function showWledCards(out, cards) {
    const slider = out.ownerDocument.activeElement;
    const inUse = slider && slider.type === 'range' && out.contains(slider) ? slider : null;
    const old = inUse && Array.from(out.children).find(function(card) { return card.contains(inUse); });
    const at = old ? cards.findIndex(function(card) {
        return card.dataset.address === old.dataset.address && card.querySelector('input'); }) : -1;
    if (at < 0) {
        out.replaceChildren(...cards);
        return;
    }
    const card = cards.at(at);
    const parts = Array.from(card.children);
    const label = parts.findIndex(function(part) { return part.contains(card.querySelector('input')); });
    replaceAround(old, parts, inUse.parentElement, label);
    replaceAround(out, cards, old, at);
}

let wledPolls = 0;

function pollWled(root, ctx) {
    const out = root.querySelector('#wled_displays');
    if (!out || ctx.signal.aborted) return;
    const poll = ++wledPolls;
    ctx.api.get('/api/v3/display/wled', { signal: ctx.signal })
        .then(function(body) {
            if (poll !== wledPolls) return;
            const displays = (body.data || {}).displays || [];
            displays.forEach(function(d) { deviceFound(root, d.device, d.address); });
            showWledCards(out, displays.map(function(d) { return wledCard(root, ctx, d); }));
        })
        .catch(function() {});  // the status line above says when the service is down
}

// ── finding displays ─────────────────────────────────────────────────────────
function useFound(root, d) {
    const known = rowAt(root, d.address);
    const empty = rowsOf(root).find(function(row) { return !fieldOf(row, 'address').value.trim(); });
    const row = known || empty || addDisplay(root, {});
    const fill = function(name, value) { if (value) setField(fieldOf(row, name), value); };
    fill('address', d.address);
    if (!fieldOf(row, 'name').value.trim()) fill('name', d.name);
    fill('width', d.width);
    fill('height', d.height);
    // WLED always listens there; a LEDMatrix answered on the usual port searched.
    if (d.kind === 'WLED') fill('port', 4048);
    if (!fieldOf(row, 'device').value) fill('device', d.device);
}

function foundLine(root, out, d) {
    const doc = root.ownerDocument;
    const size = d.width && d.height ? ', ' + d.width + 'x' + d.height : '';
    const line = make(doc, 'p', 'mt-1 text-gray-700', d.name + ' (' + d.address + size + ') ');
    const known = rowAt(root, d.address);
    line.appendChild(linkButton(doc, known ? 'Update it in the list' : 'Add it', function() {
        useFound(root, d);
        line.textContent = d.name + ' is in the list. Save, then restart the display.'
            + (d.other_server ? ' It shows the picture of another LEDMatrix: also set it to this one.' : '');
    }));
    return line;
}

function findDisplays(root, ctx, button) {
    const out = root.querySelector('#found_displays');
    // The last one: a display added by hand to say which network to search is there.
    const near = rowsOf(root).map(function(row) { return fieldOf(row, 'address').value.trim(); })
        .filter(Boolean).pop();
    button.disabled = true;
    out.textContent = 'Searching, a few seconds...';
    ctx.api.post('/api/v3/display/find', { address: near || '', port: 4048 }, { signal: ctx.signal }).then(function(body) {
        const found = body.data.displays;
        out.textContent = found.length ? '' : 'None found in ' + body.data.searched
            + '. Is it on? If it is on another network, add a display by hand with any address of that network, then search again.';
        found.forEach(function(d) { out.appendChild(foundLine(root, out, d)); });
    }).catch(function(error) {
        if (!quiet(error)) out.textContent = error.message;
    }).then(function() { button.disabled = false; });
}

// ── lifecycle ────────────────────────────────────────────────────────────────
export function init(root, ctx) {
    const win = root.ownerDocument.defaultView;
    const on = { signal: ctx.signal };
    const $ = function(id) { return root.querySelector('#' + id); };

    const brightness = $('brightness');
    const brightnessValue = $('brightness-value');
    if (brightness && brightnessValue) {
        brightness.addEventListener('input', function() { brightnessValue.textContent = brightness.value; }, on);
    }

    RESOLUTION_INPUTS.forEach(function(id) {
        const el = $(id);
        if (el) el.addEventListener('input', function() { showResolution(root); }, on);
    });
    const orientation = $('orientation');
    if (orientation) orientation.addEventListener('change', function() { showResolution(root); }, on);
    showResolution(root);
    ['cols', 'chain_length', 'parallel', 'brightness'].forEach(function(id) {
        const el = $(id);
        if (!el) return;
        ['input', 'change'].forEach(function(kind) {
            el.addEventListener(kind, function() { showPower(root); }, on);
        });
    });
    showPower(root);

    // Hidden rather than disabled, so the fields keep submitting and the
    // server still sees an "off" state to persist.
    [['vegas_scroll_enabled', 'vegas_scroll_settings', 'block'],
     ['double_sided_enabled', 'double_sided_settings', 'grid']].forEach(function(spec) {
        const box = $(spec[0]);
        const settings = $(spec[1]);
        if (!box || !settings) return;
        box.addEventListener('change', function() { settings.style.display = box.checked ? spec[2] : 'none'; }, on);
    });

    const speed = $('vegas_scroll_speed');
    const speedValue = $('vegas_scroll_speed_value');
    if (speed && speedValue) {
        speed.addEventListener('input', function() {
            speedValue.textContent = speed.value;
            refreshScrollSpeedHint(root, ctx);
        }, on);
        refreshScrollSpeedHint(root, ctx);
    }

    root.addEventListener('click', function(event) {
        const button = event.target && event.target.closest ? event.target.closest('[data-action="toggle-section"]') : null;
        if (!button || !root.contains(button)) return;
        if (typeof win.toggleSection === 'function') win.toggleSection(button.getAttribute('data-section'));
    }, on);

    const displayRole = $('display_role');
    if (displayRole) displayRole.addEventListener('change', function() {
        showDisplayRole(root);
        // The filter box hides fields too: let it decide again.
        const filter = root.querySelector('.settings-filter');
        if (filter) filter.dispatchEvent(new win.Event('input', { bubbles: true }));
    }, on);
    showDisplayRole(root);
    const find = $('find_displays');
    if (find) find.addEventListener('click', function() { findDisplays(root, ctx, find); }, on);
    startDisplayList(root, ctx, on);
    const step = $('network_scroll_step');
    if (step) step.addEventListener('change', function() { showDevices(root); }, on);
    ['gpio_slowdown', 'rp1_rio'].forEach(function(id) {
        const el = $(id);
        if (el) el.addEventListener('input', function() { showSlowdownHint(root); }, on);
    });
    showSlowdownHint(root);

    const role = $('sync_role');
    if (role) role.addEventListener('change', function() { changeSyncRole(root, ctx); }, on);
    showSyncRole(root);
    // The first request goes out as soon as the tab is on screen (at once,
    // when it already is), then every 5 s while it stays there.
    let polls = 0;
    ctx.visibility.every(SYNC_POLL_MS, function() {
        if (polls++ % WLED_EVERY === 0) pollWled(root, ctx);
        pollSyncStatus(root, ctx);
        pollNetworkDisplay(root, ctx);
    });


    showRefreshRateHint(root, ctx);
    startPluginOrder(root, ctx);
    active = ctx;
}

export function destroy(root, ctx) {
    const win = root.ownerDocument.defaultView;
    win.clearTimeout(ctx.state.hintTimer);
    win.clearTimeout(ctx.state.orderTimer);
    ctx.state.hintTimer = null;
    ctx.state.orderTimer = null;
    // The sync poll is ctx.visibility's: it stops when ctx.signal aborts.
    if (active === ctx) active = null;
}

// ── the old global, kept as a deprecated alias (boot.js) ─────────────────────
/** window.updateSyncUI(): the Role menu's old onchange handler. */
export function updateSyncUI() {
    if (active) changeSyncRole(active.root, active);
}
