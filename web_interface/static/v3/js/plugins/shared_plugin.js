/*
 * Plugin Manager > "Install a Shared Plugin": a ZIP exported from the Plugin
 * Composer. Choosing a file shows what it is and asks; nothing is installed
 * before that. The server uses only the design in the file, never its code.
 *
 * One listener on the document, since the Plugins tab is swapped in and out.
 */
(function () {
    'use strict';

    async function send(file, fields) {
        const form = new FormData();
        form.append('file', file);
        for (const [name, value] of Object.entries(fields || {})) form.append(name, value);
        const response = await fetch('/composer/api/shared', { method: 'POST', body: form });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.message || `HTTP ${response.status}`);
        return data;
    }

    /** The question asked before installing. */
    function describe(plugin) {
        const version = plugin.version ? ` v${plugin.version}` : '';
        const lines = [`Install "${plugin.name}"${version} by ${plugin.author || 'an unknown author'}?`];
        if (plugin.description) lines.push('', plugin.description);
        lines.push('', plugin.contacts.length
            ? `It gets data from: ${plugin.contacts.join(', ')}`
            : 'It does not use the internet.');
        if (plugin.installed) {
            lines.push('', `You already have a plugin with the id "${plugin.id}". Installing REPLACES it.`);
        }
        return lines.join('\n');
    }

    /** Returns the message to show, or null if the user said no. */
    async function install(file, ask) {
        const { plugin } = await send(file);
        if (!ask(describe(plugin))) return null;
        const done = await send(file, plugin.installed ? { install: '1', overwrite: '1' } : { install: '1' });
        if (done.restart_required && typeof window.showRestartPending === 'function') {
            window.showRestartPending(done.restart_message);
        }
        if (done.key_removed) {
            return `Installed "${plugin.name}". It uses a different address, so the API key saved before was removed. `
                + 'Enter one in its settings.';
        }
        return plugin.installed
            ? `Replaced "${plugin.name}".${done.reloaded ? ' The display is running the new version.' : ''}`
            : `Installed "${plugin.name}". Turn it on above, and check its settings.`;
    }

    function show(status, text, color) {
        status.className = `mt-2 text-sm ${color}`;
        status.textContent = text;
    }

    async function onChoose(input) {
        const file = input.files && input.files[0];
        const status = document.getElementById('shared-plugin-status');
        if (!file || !status) return;
        input.disabled = true;
        show(status, 'Reading the file…', 'text-gray-600');
        try {
            const done = await install(file, text => window.confirm(text));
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

    window.SharedPlugin = { describe, install };
    document.addEventListener('change', event => {
        if (event.target && event.target.id === 'shared-plugin-file') onChoose(event.target);
    });
})();
