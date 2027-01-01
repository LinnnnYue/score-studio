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

const saved = new Map();
ctx.localStorage.setItem = (key, value) => saved.set(key, value);
ctx.localStorage.getItem = key => saved.get(key);
run("dirBox.textContent = 'B'; libraryMemory.clear()");
ctx.window.open = () => ({});
const files = [
  { name: '晨光.pdf', rel: '甲/晨光.pdf', title: '晨光', artist: '小林', album: '春天' },
  { name: '晨光.pdf', rel: '乙/晨光.pdf', title: '晨光', artist: 'Ｌｉｎ', album: '秋天' },
];
ctx.files = files;
run("libraryState('B').pinned = ['乙/晨光.pdf']");
assert.equal(run("visibleScores(files,libraryState('B'),'all','')[0].rel"), '乙/晨光.pdf');
assert.equal(run("visibleScores(files,libraryState('B'),'all','秋天 lin 晨光')[0].rel"), '乙/晨光.pdf');
assert.equal(run("visibleScores(files,libraryState('B'),'pinned','甲').length"), 0);
await run("openPdf('乙/晨光.pdf')");
ctx.window.open = () => null;
await run("openPdf('甲/晨光.pdf')");
assert.equal(run("libraryState('B').recent.length"), 1);
run("remapLibraryEntries('B',[{old:'乙/晨光.pdf',new:'乙/改名.pdf',ok:true}]);libraryMemory.clear()");
assert.equal(run("libraryState('B').pinned[0]"), '乙/改名.pdf');
assert.equal(run("libraryState('B').recent[0]"), '乙/改名.pdf');
assert.equal(run("libraryState('A').pinned.length"), 0);
run("remapLibraryEntries('B',[{old:'乙/改名.pdf',new:'乙/晨光.pdf',ok:true}])");
assert.equal(run("libraryState('B').pinned[0]"), '乙/晨光.pdf');
console.log('Library history, namespace, rename and search passed');

run("const sortable = [10,2,3].map(n=>({name:String(n), title:'练习'+n, pages:12-n}))");
assert.equal(run("visibleScores(sortable,{pinned:['3']},'all','','title').map(i=>i.name).join()"),'3,2,10');
assert.equal(run("visibleScores(sortable,{pinned:[]},'all','','pages')[0].name"),'10');
assert.equal(run("renamePair({needs_rename:true,review_reason:'保留编配版本',name:'A.pdf',suggested:'B.pdf'})"),null);
