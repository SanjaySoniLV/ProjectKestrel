// Loaded into every Node process the tests start (NODE_OPTIONS --require, set
// in conftest.py) so frontend modules find the global T from js/i18n.js, as
// they do in the app. It runs i18n.js in its own context with no language
// file, so T returns the English text.
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ctx = vm.createContext({ window: {}, URLSearchParams, URL, Intl, console });
vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'js', 'i18n.js'), 'utf8'), ctx);
globalThis.T = ctx.window.T;
