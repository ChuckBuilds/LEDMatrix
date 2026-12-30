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

function showPower(root) {
    const out = root.querySelector('#power_hint');
    if (!out) return;
    const read = function(id) { return parseInt((root.querySelector('#' + id) || {}).value, 10); };
    const cols = read('cols'), panels = read('chain_length') * read('parallel');
    const brightness = read('brightness');
    if (![cols, panels, brightness].every(n => n > 0)) {
        out.textContent = '';
        return;
    }
    const role = root.querySelector('#display_role'), device = root.querySelector('#network_device');
    const slowdown = root.querySelector('#slowdown_hint');  // only on a Pi
    const sends = role && role.value === 'network';
    // Not said which device has the panels? Count the one that needs most.
    const target = (device && device.value) || 'pi-5';
    const board = sends ? (target.startsWith('esp32') ? 'esp32' : target)
        : slowdown && slowdown.dataset.board;
    const need = powerNeeded({ cols, panels, brightness, board });
    const supply = SUPPLY_AMPS.find(amps => amps >= need.always);
    out.textContent = 'Power supply: ' + (supply ? '5 V, ' + supply + ' A' : 'several of 5 V, together ' + need.always + ' A,')
        + ' is always enough, even for an all white picture at full brightness. Ordinary screens at '
        + (board === 'esp32' ? 'full brightness' : 'this brightness') + ' use at most about '
        + need.ordinary.toFixed(1) + ' A, so a smaller one can do.';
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
    const shown = { network_output_settings: ['network', both], network_device_note: ['network', both], network_output_note: ['network'],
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

/** What is known about the chosen device, and an offer when a setting doesn't suit it. */
function showDevice(root) {
    const select = root.querySelector('#network_device');
    const out = root.querySelector('#network_device_note');
    const fps = root.querySelector('#network_fps');
    const step = root.querySelector('#network_scroll_step');
    if (!select || !out || !fps || !step) return;
    out.textContent = '';
    if (!select.value) {
        offerDevice(root, select, out);
        return;
    }
    const d = select.selectedOptions[0].dataset;
    const doc = root.ownerDocument;
    const line = doc.createElement('p');
    line.textContent = [SUPPORT[d.support] || '', d.note].filter(Boolean).join(' ') + ' ';
    const guide = doc.createElement('a');
    Object.assign(guide, { target: '_blank', rel: 'noopener', className: 'underline', textContent: 'Setup guide',
                           href: 'https://github.com/ChuckBuilds/LEDMatrix/blob/main/docs/' + encodeURIComponent(d.guide) });
    line.appendChild(guide);
    out.appendChild(line);
    const tooFast = Number(fps.value) > Number(d.maxFps);
    if (fps.value === d.fps && step.value === d.step) return;
    const offer = doc.createElement('p');
    offer.className = 'mt-1 ' + (tooFast ? 'text-yellow-700' : '');
    offer.textContent = (tooFast ? 'More than ' + d.maxFps + ' frames per second is too fast for this device. '
        : 'You have changed the suggested settings. ');
    const button = doc.createElement('button');
    button.type = 'button';
    button.className = 'underline font-medium';
    button.textContent = 'Use the suggested ones (' + d.fps + ' frames per second)';
    button.addEventListener('click', function() { useDevice(root); });
    offer.appendChild(button);
    out.appendChild(offer);
}

/** A device that said what it is, before anyone has chosen one. */
function offerDevice(root, select, out) {
    const option = Array.from(select.options || []).find(function(one) {
        return one.value && one.value === select.dataset.found; });
    if (!option) return;
    const button = root.ownerDocument.createElement('button');
    button.type = 'button';
    button.className = 'underline font-medium';
    button.textContent = 'Use the settings for ' + option.textContent;
    button.addEventListener('click', function() { setField(select, option.value); });
    out.appendChild(button);
}

/** What the display at an address runs on; only of use while it is the one chosen. */
function deviceFound(root, id, address) {
    const select = root.querySelector('#network_device');
    const field = root.querySelector('#network_address');
    if (!select || !id || !field || field.value.trim() !== address || select.dataset.found === id) return;
    select.dataset.found = id;
    showDevice(root);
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

function forgetDevice(root) {
    const select = root.querySelector('#network_device');
    if (!select || !select.dataset.found) return;
    delete select.dataset.found;
    showDevice(root);
}

function useDevice(root) {
    const chosen = root.querySelector('#network_device').selectedOptions[0];
    if (chosen && chosen.value) {
        setField(root.querySelector('#network_fps'), chosen.dataset.fps);
        setField(root.querySelector('#network_scroll_step'), chosen.dataset.step);
    }
    showDevice(root);
}

/** Offer the display's own panel settings when the ones here don't match. */
function offerPanels(root, panels) {
    const out = root.querySelector('#network_display_match');
    if (!out) return;
    // Drawn once per offer: the poll must not take the button, or what it said
    // when it was used, away every few seconds.
    const offer = panels ? JSON.stringify(panels) : '';
    if (out.dataset.offer === offer) return;
    out.dataset.offer = offer;
    out.textContent = '';
    if (!panels) return;
    const doc = root.ownerDocument;
    const win = doc.defaultView;
    const button = doc.createElement('button');
    button.type = 'button';
    button.className = 'underline font-medium';
    button.textContent = 'Use the display\'s panel settings';
    button.addEventListener('click', function() {
        Object.entries(panels).forEach(function([id, value]) {
            const el = root.querySelector('#' + id);
            if (!el) return;
            el.value = value;
            el.dispatchEvent(new win.Event('input', { bubbles: true }));
            el.dispatchEvent(new win.Event('change', { bubbles: true }));
        });
        out.textContent = 'Copied below. Save, then restart the display.';
    });
    out.appendChild(button);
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
            offerPanels(root, d.panels);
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
function foundLine(root, out, d) {
    const doc = root.ownerDocument;
    const line = doc.createElement('p');
    line.className = 'mt-1 text-gray-700';
    const size = d.width && d.height ? ', ' + d.width + 'x' + d.height : '';
    line.textContent = d.name + ' (' + d.address + size + ') ';
    const button = doc.createElement('button');
    button.type = 'button';
    button.className = 'underline font-medium';
    button.textContent = 'Use this one';
    button.addEventListener('click', function() {
        setField(root.querySelector('#network_address'), d.address);
        // WLED always listens there; a LEDMatrix answered on the port searched.
        if (d.kind === 'WLED') setField(root.querySelector('#network_port'), 4048);
        const device = root.querySelector('#network_device');
        if (device && d.device) setField(device, d.device);
        out.textContent = 'Filled in. Save, then restart the display.'
            + (d.other_server ? ' This display shows the picture of another LEDMatrix: also set it to this one.' : '');
    });
    line.appendChild(button);
    return line;
}

function findDisplays(root, ctx, button) {
    const out = root.querySelector('#found_displays');
    button.disabled = true;
    out.textContent = 'Searching, a few seconds...';
    ctx.api.post('/api/v3/display/find', {
        address: root.querySelector('#network_address').value.trim(),
        port: Number(root.querySelector('#network_port').value),
    }, { signal: ctx.signal }).then(function(body) {
        const found = body.data.displays;
        out.textContent = found.length ? '' : 'None found in ' + body.data.searched
            + '. Is it on? If it is on another network, type any address of that network above and search again.';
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
    ['cols', 'chain_length', 'parallel', 'brightness', 'display_role', 'network_device'].forEach(function(id) {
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
    const device = $('network_device');
    if (device) device.addEventListener('change', function() { useDevice(root); }, on);
    const target = $('network_address');
    if (target) target.addEventListener('input', function() { forgetDevice(root); }, on);
    ['network_fps', 'network_scroll_step'].forEach(function(id) {
        const el = $(id);
        if (el) el.addEventListener('change', function() { showDevice(root); }, on);
    });
    showDevice(root);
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
