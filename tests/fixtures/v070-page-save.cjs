const assert = require("node:assert/strict");
global.window = {};
require("../../integrations/dashboard/dashboard-pages.js");
const {pageLayoutCommand, defaultPagesDraft} = window.Cgdn1Pages;
const pages = defaultPagesDraft(true, true);
pages.order = [...Array(18).keys()].filter(id => id !== 8).concat(8);
pages.productivityMode = 3;
const changed = {...pages, productivityMode: 1};
assert.equal(pageLayoutCommand(pages, pages, true, true), null);
const command = pageLayoutCommand(changed, pages, true, true);
assert.equal(command.op, "smart_pages");
assert.equal(command.p_mode, 1);
assert.equal(command.visible, pages.visible);
assert.ok(Buffer.byteLength(JSON.stringify({...command, csrf: "0".repeat(32)})) <= 512);

const {customObject, importCustom} = window.Cgdn1Pages;
const config = customObject("dwell", 17, {seconds: 15, pinned: true});
assert.deepEqual(importCustom(JSON.stringify(config), "dwell", 17), config);
for (const patch of [{seconds: 14}, {seconds: 301}, {pinned: 1}, {schema: 2},
                     {key: 20}, {kind: "script"}, {secret: "unexpected"}]) {
  assert.throws(() => importCustom(JSON.stringify({...config, ...patch}), "dwell", 17));
}

const {parsePresetBundle} = window.Cgdn1Pages;
const bundle = {config_schema_version: 1, objects: [config]};
assert.deepEqual(parsePresetBundle(JSON.stringify(bundle)), [config]);
for (const patch of [{config_schema_version: 2}, {boot: 7}, {objects: [config, config]},
                     {objects: [{...config, seconds: 301}]}, {objects: Array(19).fill(config)}])
  assert.throws(() => parsePresetBundle(JSON.stringify({...bundle, ...patch})));
assert.throws(() => parsePresetBundle(" ".repeat(4097)));
