// Plugin Manager > Install a Plugin from a ZIP File (js/plugins/zip_plugin.js):
// nothing is installed before a yes, and the question says the code will run.
const path = require('path');
global.window = {};
global.document = { addEventListener() {} };
require(path.resolve(__dirname, '../../../web_interface/static/v3/js/plugins/zip_plugin.js'));
const { describe, install } = window.ZipPlugin;

let failures = 0;
function ok(desc, cond) {
  console.log(`${cond ? 'ok' : 'FAIL'} - ${desc}`);
  if (!cond) failures++;
}

const plugin = { id: 'a', name: 'A', author: 'Ann', version: '1.0.0', description: '', installed: false, packages: [] };
const sent = [];
let answer = async () => ({ ok: true, status: 200, json: async () => ({ plugin }) });
global.fetch = async (url, options) => {
  sent.push({ url, ...Object.fromEntries([...options.body.entries()].filter(([name]) => name !== 'file')) });
  return answer();
};
const file = new Blob(['x']);

(async () => {
  ok('says who made it', /by Ann/.test(describe(plugin)));
  ok('says its code runs here', /code will run on this device/.test(describe(plugin)));
  ok('names the packages', /installs: requests, pillow/.test(describe({ ...plugin, packages: ['requests', 'pillow'] })));
  ok('warns before replacing', /REPLACES/.test(describe({ ...plugin, installed: true })));

  ok('no means nothing is installed', await install(file, () => false) === null
    && sent.length === 1 && !sent[0].install);
  await install(file, () => true);
  ok('yes installs without overwriting', sent[2].install === '1' && !sent[2].overwrite);
  plugin.installed = true;
  await install(file, () => true);
  ok('replacing overwrites', sent[4].overwrite === '1');

  answer = async () => ({ ok: false, status: 422, json: async () => ({ message: 'no manifest' }) });
  ok('a refusal is shown', await install(file, () => true).catch(e => e.message) === 'no manifest');
  process.exit(failures ? 1 : 0);
})();
