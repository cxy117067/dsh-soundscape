// Headless smoke test for client.js: verifies the client module registers,
// declares the right service dependencies, and applies against a mock ctx.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import vm from 'node:vm';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const source = readFileSync(join(root, 'client.js'), 'utf8');

let mod = null;
let moduleId = '';
const sandbox = {
  window: {
    __ModuleLoader__: {
      load(entry) {
        moduleId = entry.id;
        mod = entry.factory((name) => {
          if (name === 'react') return {};
          throw new Error(`unexpected require: ${name}`);
        });
      },
    },
  },
  console,
  setTimeout,
  clearTimeout,
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  Uint8Array,
  Map,
  Set,
  Object,
  JSON,
};
vm.runInNewContext(source, sandbox, { filename: 'client.js' });

if (!mod) throw new Error('module loader was not called');
if (moduleId !== '@local/dsh-soundscape') throw new Error(`wrong module id: ${moduleId}`);

const injected = [];
const registered = [];
let effectFn = null;
const ctx = {
  slots: {
    inject(name, callback) {
      injected.push(name);
      callback();
    },
    register(meta, component) {
      registered.push({ meta, component });
      return () => {};
    },
  },
  effect(fn) {
    effectFn = fn;
    return () => {};
  },
  logger: { error: (...args) => console.error('[logger]', ...args) },
};

mod.apply(ctx);

const checks = [
  ['module id', moduleId === '@local/dsh-soundscape'],
  ['composer dock injected', injected.includes('conversation.composer.dock')],
  ['composer dock registered', registered.some((r) => r.meta.id === 'dsh-soundscape' && typeof r.component === 'function')],
  ['slots service injected', mod.inject.includes('slots')],
  ['uiSession injected', mod.inject.includes('uiSession')],
  ['effect registered', typeof effectFn === 'function'],
];
let failed = 0;
for (const [name, ok] of checks) {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}`);
  if (!ok) failed += 1;
}
if (failed) process.exit(1);
console.log('smoke test passed');
