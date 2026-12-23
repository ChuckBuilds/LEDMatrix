// Plugin Manager > Install a Shared Plugin (js/plugins/shared_plugin.js):
// nothing is installed before a yes, and replacing a plugin says so.
const path = require('path');
global.window = {};
global.document = { addEventListener() {} };
require(path.resolve(__dirname, '../../../web_interface/static/v3/js/plugins/shared_plugin.js'));
const { describe, install } = window.SharedPlugin;

let failures = 0;
function ok(desc, cond) {
  console.log(`${cond ? 'ok' : 'FAIL'} - ${desc}`);
  if (!cond) failures++;
}

const plugin = { id: 'a', name: 'A', author: 'Ann', version: '1.0.0', description: '', installed: false, contacts: [] };
const sent = [];
global.fetch = async (url, options) => {
  sent.push(Object.fromEntries([...options.body.entries()].filter(([name]) => name !== 'file')));
  return { ok: true, status: 200, json: async () => ({ plugin }) };
};
const file = new Blob(['x']);

(async () => {
  ok('says who made it', /by Ann/.test(describe(plugin)));
  ok('says what it contacts', /Weather, Any web address \(evil\.test\)/.test(
    describe({ ...plugin, contacts: ['Weather', 'Any web address (evil.test)'] })));
  ok('warns before replacing', /REPLACES/.test(describe({ ...plugin, installed: true })));

  ok('no means nothing is installed', await install(file, () => false) === null
    && sent.length === 1 && !sent[0].install);
  await install(file, () => true);
  ok('yes installs without overwriting', sent[2].install === '1' && !sent[2].overwrite);
  plugin.installed = true;
  await install(file, () => true);
  ok('replacing overwrites', sent[4].overwrite === '1');
  process.exit(failures ? 1 : 0);
})();
