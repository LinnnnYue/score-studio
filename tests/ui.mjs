import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

function element() {
  const classes = new Set();
  return {
    value: '', textContent: '', dataset: {}, style: {}, children: [],
    classList: { add: x => classes.add(x), remove: x => classes.delete(x),
      contains: x => classes.has(x), toggle() {} },
    appendChild(x) { this.children.push(x); },
    querySelectorAll: () => [], addEventListener() {}, focus() {}, removeAttribute() {},
  };
}
const nodes = new Map();
const get = id => {
  if (!nodes.has(id)) nodes.set(id, element());
  return nodes.get(id);
};
const ctx = vm.createContext({
  window: {}, document: { ...element(), getElementById: get, body: element(), createElement: element },
  console, clearTimeout, setTimeout, localStorage: { getItem: () => null, removeItem() {} }
});
const run = code => vm.runInContext(code, ctx);
run(readFileSync('src/main.js', 'utf8'));
get('dirBox').textContent = 'A';
run('let resolveOld; callLibraryMeta = () => new Promise(r => resolveOld = r)');
const old = run('loadLibrary()');
get('dirBox').textContent = 'B';
await run('callLibraryMeta = async () => ({items: []}); loadLibrary()');
run("resolveOld({items: [{name:'old.pdf'}]})");
await old;
assert.equal(run('libItems.length'), 0);
assert.match(get('libGrid').innerHTML, /「B」/);
run("let resolveThumb; callThumbsBatch = () => new Promise(r => resolveThumb = r); thumbQueue.add({dataset:{name:'x.pdf'}})");
const thumb = run('flushThumbs()');
run("libraryRequest++; resolveThumb({'x.pdf':'stale'})");
await thumb;
assert.equal(run('THUMB_CACHE.size'), 0);
run("showCaptchaDialog('first.png'); showCaptchaDialog('second.png')");
assert.equal(get('captchaImg').src, 'second.png');
get('linkInput').value = 'https://example.org/1.png?a=b https://example.org/2.png';
get('addBtn').onclick();
assert.equal(get('queue').children[0].dataset.input.split('\u001e').length, 2);
console.log('UI state checks passed');
