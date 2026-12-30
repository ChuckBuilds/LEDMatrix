/*
 * Plugin Manager > "Install a Plugin from a ZIP File": a plugin with its own
 * code, unlike "Install a Shared Plugin" (shared_plugin.js), which only takes
 * the design out of a Plugin Composer ZIP. Choosing a file shows what it is and
 * asks; nothing is installed before that.
 */
(function () {
    'use strict';

    async function send(file, fields) {
        const form = new FormData();
        form.append('file', file);
        for (const [name, value] of Object.entries(fields || {})) form.append(name, value);
        const response = await fetch('/api/v3/plugins/install-from-zip', { method: 'POST', body: form });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.message || `HTTP ${response.status}`);
        return data;
    }

    /** The question asked before installing. */
    function describe(plugin) {
        const lines = [`Install "${plugin.name}" v${plugin.version} by ${plugin.author || 'an unknown author'}?`];
        if (plugin.description) lines.push('', plugin.description);
        if (plugin.packages.length) lines.push('', `It also installs: ${plugin.packages.join(', ')}`);
        lines.push('', 'Its code will run on this device and can read your saved keys and passwords. '
            + 'Only go on if you trust whoever made it.');
        if (plugin.installed) {
            lines.push('', `You already have a plugin with the id "${plugin.id}". Installing REPLACES it. `
                + 'Your settings are kept.');
        }
        return lines.join('\n');
    }

    /** Returns the message to show, or null if the user said no. */
    async function install(file, ask, progress) {
        const { plugin } = await send(file);
        if (!ask(describe(plugin))) return null;
        if (progress) progress('Installing…');
        const done = await send(file, plugin.installed ? { install: '1', overwrite: '1' } : { install: '1' });
        if (done.restart_required && typeof window.showRestartPending === 'function') {
            window.showRestartPending(done.restart_message);
        }
        return plugin.installed
            ? `Replaced "${plugin.name}".${done.reloaded ? ' The display is running the new version.' : ''}`
            : `Installed "${plugin.name}". Turn it on above, and check its settings. `
                + 'Keep the ZIP: backups do not include this plugin.';
    }

    function show(status, text, color) {
        status.className = `mt-2 text-sm ${color}`;
        status.textContent = text;
    }

    async function onChoose(input) {
        const file = input.files && input.files[0];
        const status = document.getElementById('zip-plugin-status');
        if (!file || !status) return;
        input.disabled = true;
        show(status, 'Reading the file…', 'text-gray-600');
        try {
            const done = await install(file, text => window.confirm(text), text => show(status, text, 'text-gray-600'));
            show(status, done || 'Not installed.', done ? 'text-green-600' : 'text-gray-600');
            if (done && window.pluginManager && window.pluginManager.loadInstalledPlugins) {
                await window.pluginManager.loadInstalledPlugins(true);
            }
        } catch (error) {
            show(status, error.message, 'text-red-600');
        } finally {
            input.disabled = false;
            input.value = ''; // so the same file can be chosen again
        }
    }

    window.ZipPlugin = { describe, install };
    document.addEventListener('change', event => {
        if (event.target && event.target.id === 'zip-plugin-file') onChoose(event.target);
    });
})();
