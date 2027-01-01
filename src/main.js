// Score Studio · 前端逻辑
// 同时服务于两种运行时：
//   1. Tauri（无边框窗口）：调用 invoke('process_scores') / plugin-dialog
//   2. 本地 Python 服务器（run_local.py）：调用 /api/process、/api/library
// 通过 window.__TAURI_INTERNALS__ 自动判别，单一代码源。

const IS_TAURI = typeof window !== 'undefined' && !!window.__TAURI_INTERNALS__;
// Tauri 运行时铺满窗口；本地服务器模式以全屏 app 形态呈现
if (IS_TAURI) document.body.classList.add('tauri');
if (!IS_TAURI) document.body.classList.add('appmode');

const $ = (id) => document.getElementById(id);
// HTML 转义：凡拼入 innerHTML 的动态值（PDF 首页文字 / 网络返回的专辑/歌手等）必须先过 esc，
// 封堵恶意 PDF 或联网内容注入脚本（XSS）。
const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const crumbSub = $('crumbSub');
const queueEl = $('queue');
const dirBox = $('dirBox');
const statText = $('statText');
const logBox = $('logBox');

// ============ 目录持久化（排除「重启重置默认目录」的混淆源） ============
const DIR_KEY = 'scorestudio.dir';
try {
  const saved = localStorage.getItem(DIR_KEY);
  if (saved) dirBox.textContent = saved;
} catch (_) {}
function saveDir() {
  try { localStorage.setItem(DIR_KEY, dirBox.textContent); } catch (_) {}
}

// ============ 网站 Cookie（词曲网 ktvc8 云锁会话，可选；设置页 password 框，非明文） ============
const COOKIE_KEY = 'scorestudio.cookie';
const cookieInput = $('cookieInput');
if (cookieInput) {
  // Remove the old persistent setting. The password field lives only for this session.
  try { localStorage.removeItem(COOKIE_KEY); } catch (_) {}
  // 显示/隐藏切换（默认非明文，点击小眼睛可临时查看）
  const ct = $('cookieToggle');
  if (ct) {
    ct.onclick = () => {
      cookieInput.type = cookieInput.type === 'password' ? 'text' : 'password';
    };
  }
}

let themeOn = true;

// ============ 默认输出谱种（酷狗曲谱链接适用） ============
// 一个 opern 只承载一种谱面，故「要什么谱」= 「要哪个资源」。
// 软件侧按选定谱种自动定位对应资源，用户贴任意酷狗曲谱链接都能出想要的谱。
const KIND_KEY = 'scorestudio.sheetkind';
const KIND_META = {
  violin:  { name: '小提琴单行', note: '提取第一声部的上方谱表，保留旋律和歌词。使用 <b>MuseScore 4</b> 排版。跨谱表内容无法可靠分离时会提示。' },
  piano:   { name: '钢琴大谱表', note: '保留双手谱表，使用 <b>MuseScore 4</b> 排版。来源只有单谱表时，请改选小提琴单行。' },
  jianpu:  { name: '数字简谱', note: '按上方谱表分声部排版，叠音纵向排列，使用 <b>Microsoft Edge</b> 打印。跨谱表和复杂节奏请对照原谱复核。' },
  guitar:  { name: '吉他和弦谱', note: '使用 <b>MuseScore 4</b> 排版和弦与歌词。指法表需要 Edge 和匹配的六弦图（EADGBE）。缺图或不匹配时保留主谱并提示。' },
  ukulele: { name: '尤克里里和弦谱', note: '使用 <b>MuseScore 4</b> 排版和弦与歌词。指法表需要 Edge 和匹配的四弦图（GCEA）。缺图或不匹配时保留主谱并提示。' },
};
const KIND_ORDER = ['violin', 'piano', 'jianpu', 'guitar', 'ukulele'];
function getSheetKind() {
  let k = '';
  try { k = localStorage.getItem(KIND_KEY) || ''; } catch (_) {}
  return KIND_ORDER.includes(k) ? k : 'violin';
}
function syncKindUI() {
  const cur = getSheetKind();
  const grid = $('kindGrid');
  if (grid) {
    grid.querySelectorAll('.kind-opt').forEach((el) => {
      const inp = el.querySelector('input');
      const on = !!inp && inp.value === cur;
      if (inp) inp.checked = on;
      el.classList.toggle('on', on);
    });
  }
  const note = $('kindNote');
  if (note) note.innerHTML = (KIND_META[cur] || {}).note || '';
  const hint = $('kindHint');
  if (hint) hint.textContent = (KIND_META[cur] || {}).name || '小提琴单行';
}
(function initKindPicker() {
  const grid = $('kindGrid');
  if (!grid) return;
  grid.addEventListener('click', (e) => {
    const opt = e.target.closest('.kind-opt');
    if (!opt) return;
    const inp = opt.querySelector('input');
    if (!inp) return;
    try { localStorage.setItem(KIND_KEY, inp.value); } catch (_) {}
    syncKindUI();
  });
  syncKindUI();
})();

// ============ 视图切换 ============
document.querySelectorAll('.nav-item').forEach((n) => {
  n.addEventListener('click', () => {
    document.querySelectorAll('.nav-item').forEach((x) => x.classList.remove('active'));
    n.classList.add('active');
    const v = n.dataset.view;
    ['process', 'library', 'inspect', 'settings'].forEach((id) => {
      $('view-' + id).classList.toggle('hidden', id !== v);
    });
    const crumbMap = {
      process: '提取与标准',
      library: '已归档曲谱',
      inspect: '命名规范化',
      settings: '工坊形制',
    };
    crumbSub.textContent = crumbMap[v] || '工坊形制';
    if (v === 'library') loadLibrary();
  });
});

// ============ 窗口控制（仅 Tauri） ============
if (IS_TAURI) {
  import('@tauri-apps/api/window').then(({ getCurrentWindow }) => {
    const w = getCurrentWindow();
    document.querySelector('.btn.min').onclick = () => w.minimize();
    document.querySelector('.btn.max').onclick = () => w.toggleMaximize();
    document.querySelector('.btn.close').onclick = () => w.close();
  });
}

// ============== 队列（一项 = 一份 PDF，含 N 页可排序） ==============
let qid = 0;

function addItemAsNew(pages, theme, src) {
  // pages: [{name, path}] 至少 1 项；显式「新建一份 PDF」
  const t = pages.map((p) => p.name.replace(/\.[^.]+$/, '')).join('、');
  const el = document.createElement('div');
  el.className = 'q';
  el.draggable = true;
  el.dataset.input = pages.map((p) => p.path).join('\u001e');
  el.dataset.kind = 'multi';
  el.innerHTML = `
    <div class="q-handle" title="拖动调整本项顺序">⋮⋮</div>
    <div class="q-body">
      <div class="q-head">
        <div class="q-title">${esc(t) || '未命名'}</div>
        <div class="q-meta">${pages.length} 页 · 来源 ${esc(src)}${theme ? ` · <span class="q-tag">${esc(theme)}</span>` : ''}</div>
      </div>
      <div class="q-pages" data-pages-host>
        ${pages.map((p, i) => `
          <div class="q-page" draggable="true" data-path="${esc(p.path)}">
            <span class="q-page-num">${i + 1}</span>
            <span class="q-page-name" title="${esc(p.path)}">${esc(p.name)}</span>
            <button class="q-page-del" title="移除该页">✕</button>
          </div>
        `).join('')}
        <button class="q-add-page" title="继续添加文件到该项">+ 添加</button>
      </div>
      <input class="q-name" maxlength="80" placeholder="命名（留空 = 自动识别第一页标题）" />
    </div>
    <div class="q-side">
      <div class="st">待处理</div>
      <div class="bar"><i></i></div>
      <button class="q-del" title="移除整项">✕</button>
    </div>`;
  queueEl.appendChild(el);
  statText.textContent = `队列中 ${queueEl.children.length} 项`;
  return el;
}

// 主入口：拖入/选择/链接 → 默认追加到末项（一份 PDF 多页心智）；队列空才新建
function addPages(pages, theme, src) {
  if (!pages || !pages.length) return null;
  const last = queueEl.lastElementChild;
  if (last && last.classList.contains('q-new-stub')) {
    // 末项是「+ 新建曲谱」占位 → 替换为新项
    last.remove();
    return addItemAsNew(pages, theme, src);
  }
  if (last) {
    appendPagesToEl(last, pages);
    return last;
  }
  return addItemAsNew(pages, theme, src);
}

function appendPagesToEl(qEl, pages) {
  const host = qEl.querySelector('[data-pages-host]');
  const existing = (qEl.dataset.input || '').split('\u001e').filter(Boolean);
  const all = [...existing, ...pages.map((p) => p.path)];
  qEl.dataset.input = all.join('\u001e');
  for (let i = existing.length; i < all.length; i++) {
    const pp = all[i];
    const name = pp.split(/[\\/]/).pop();
    const page = document.createElement('div');
    page.className = 'q-page';
    page.draggable = true;
    page.dataset.path = pp;
    page.innerHTML = `<span class="q-page-num">${i + 1}</span><span class="q-page-name" title="${esc(pp)}">${esc(name)}</span><button class="q-page-del" title="移除该页">✕</button>`;
    host.insertBefore(page, host.querySelector('.q-add-page'));
  }
  renumberPages(qEl);
}

function renumberPages(qEl) {
  const nums = qEl.querySelectorAll('.q-page-num');
  nums.forEach((n, i) => { n.textContent = i + 1; });
  const meta = qEl.querySelector('.q-meta');
  if (meta) meta.firstChild.textContent = `${nums.length} 页 · `;
}

function getPages(qEl) {
  return [...qEl.querySelectorAll('.q-page')].map((p) => p.dataset.path);
}

function rebuildInputFromPages(qEl) {
  qEl.dataset.input = getPages(qEl).join('\u001e');
}

// 显式「+ 新建曲谱」按钮用的占位项：标记为 stub，下一次 addPages 会替换它
function pushNewStub() {
  const el = document.createElement('div');
  el.className = 'q q-new-stub';
  el.innerHTML = `<div class="q-stub-text">新曲谱 · 拖入文件或点「+ 添加」开始</div>`;
  queueEl.appendChild(el);
  statText.textContent = `队列中 ${queueEl.children.length} 项`;
  return el;
}

// 整段分享文本 → 链接列表。手机 App 的「分享」会带上中文前缀与尾随符号，
// 中文/全角标点一律不纳入链接（后端 extract_url 同规则）。
const URL_IN_TEXT = /https?:\/\/[^\s\u4e00-\u9fff\u3000-\u303f\uff01-\uff5e<>"'）】》]+/g;

// 从分享文本里给队列项取个可读名：取链接前那段中文，剥掉「分享曲谱」壳与歌手，留曲名
function shareLabel(raw, url) {
  const head = raw.slice(0, raw.indexOf(url)).trim().replace(/[，,。;；、\s]+$/, '');
  if (!head) return '来自链接的曲谱';
  const tail = head.split(/[·•]/).pop().trim();   // 「分享曲谱-萧敬腾、HOYO-MiX·天生鬼才」→ 天生鬼才
  return (tail || head).replace(/^分享(曲谱|乐谱|链接)?[-—–\s]*/, '').slice(0, 40) || '来自链接的曲谱';
}

$('addBtn').onclick = () => {
  const raw = $('linkInput').value.trim();
  if (!raw) return;
  // 支持多图片直链：空格/换行/逗号分隔的若干图片 URL → 合并为一组处理（词曲网被云锁拦时的通道）
  const parts = raw.split(/[\s,，]+/).filter(Boolean);
  const imgUrls = parts.filter((p) => /^https?:\/\/\S+\.(png|jpe?g|webp)(?:\?\S*)?$/i.test(p));
  if (imgUrls.length > 1 && imgUrls.length === parts.length) {
    addPages(imgUrls.map((u) => ({ name: u.split('/').pop(), path: u })), '', '链接');
    $('linkInput').value = '';
    statText.textContent = `已收入 ${imgUrls.length} 条图片直链，已并入当前曲谱`;
    return;
  }
  // 整段分享文本（如「分享曲谱-萧敬腾、HOYO-MiX·天生鬼才 https://h5.kugou.com/...」）→ 自动只取链接
  const links = (raw.match(URL_IN_TEXT) || []).map((u) => u.replace(/[.,;]+$/, ''));
  if (links.length) {
    if (links.length > 1) {
      statText.textContent = '请逐份添加网页链接，或仅粘贴多张图片直链';
      return;
    }
    addPages([{ name: shareLabel(raw, links[0]), path: links.join(' ') }], '', '链接');
    $('linkInput').value = '';
    statText.textContent = `已识别链接，已并入当前曲谱：${shareLabel(raw, links[0])}`;
    return;
  }
  addPages([{ name: '来自链接的曲谱', path: parts.join(' ') }], '', '链接');
  $('linkInput').value = '';
};
$('clearBtn').onclick = () => {
  if (!queueEl.children.length) return;
  queueEl.innerHTML = '';
  statText.textContent = '队列已清空';
};
// 「+ 新建曲谱」—— 用户想分多份 PDF 时主动开新项
const newItemBtn = $('newItemBtn');
if (newItemBtn) newItemBtn.onclick = () => {
  pushNewStub();
  statText.textContent = '已新建一份曲谱占位，拖入文件即可填充';
};

// 拖拽
const drop = $('drop');
['dragover', 'dragenter'].forEach((e) =>
  drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add('hover'); }));
drop.addEventListener('dragleave', (ev) => {
  ev.preventDefault();
  // 只有真正离开 drop 元素本身（而非子元素）才移除高亮，避免子元素边界抖动
  if (!drop.contains(ev.relatedTarget)) drop.classList.remove('hover');
});
drop.addEventListener('drop', (ev) => {
  ev.preventDefault();
  drop.classList.remove('hover');
});
// ============ 本地文件上传（本地模式无真实路径 → b64 上传到服务器临时目录） ============
const filePicker = document.createElement('input');
filePicker.type = 'file';
filePicker.multiple = true;
filePicker.accept = 'image/*,application/pdf';
filePicker.style.display = 'none';
document.body.appendChild(filePicker);

async function readB64(f) {
  return await new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result);
    r.onerror = () => rej(r.error);
    r.readAsDataURL(f);
  });
}

async function uploadOne(f) {
  if (IS_TAURI) {
    // Tauri 模式：原生对话框直接拿真实路径，无需上传
    return null;
  }
  const b64 = await readB64(f);
  const r = await fetch('/api/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ filename: f.name, data: b64 }),
  });
  const j = await r.json();
  if (!j.ok) throw new Error(j.error || '上传失败');
  return j.path;
}

async function pickFiles() {
  if (IS_TAURI) {
    const { open } = await import('@tauri-apps/plugin-dialog');
    const p = await open({
      multiple: true,
      filters: [{ name: '曲谱', extensions: ['png', 'jpg', 'jpeg', 'pdf', 'webp', 'bmp'] }],
    });
    if (p) {
      const paths = Array.isArray(p) ? p : [p];
      addPages(paths.map((pp) => ({ name: pp.split(/[\\/]/).pop(), path: pp })), '', '点选');
    }
    return;
  }
  filePicker.click();
}

filePicker.addEventListener('change', async () => {
  const files = [...filePicker.files];
  filePicker.value = '';
  if (!files.length) return;
  try {
    statText.textContent = '上传中… ' + files.map((f) => f.name).join('、');
    const pages = [];
    for (const f of files) {
      const path = await uploadOne(f);
      pages.push({ name: f.name, path });
    }
    addPages(pages, '', '点选/拖入');
    statText.textContent = '已收入：' + files.map((f) => f.name).join('、');
  } catch (e) {
    statText.textContent = '上传失败：' + e;
  }
});

function fileName(p) { return String(p).split(/[\\/]/).pop().replace(/\.[^.]+$/, ''); }

function addDroppedPaths(paths) {
  // 兼容旧调用：转给新 addPages（自动追加到末项或新建）
  addPages(paths.map((p) => ({ name: p.split(/[\\/]/).pop(), path: p })), '', '拖入');
}

async function tryGetDroppedPaths(ev) {
  const out = [];
  // 1) 标准 FileList：仅收集带真实路径的 File（Tauri 会注入 path）
  const files = [...ev.dataTransfer.files];
  for (const f of files) {
    if (f.path) out.push(f.path);
  }
  if (out.length) return out;

  // 2) dataTransfer.items（WeChat 部分场景会走这里）
  if (ev.dataTransfer.items && ev.dataTransfer.items.length) {
    const items = [...ev.dataTransfer.items];
    const strings = [];
    for (const item of items) {
      if (item.kind === 'file') {
        const file = item.getAsFile();
        if (file && file.path) out.push(file.path);
      } else if (item.kind === 'string') {
        strings.push(new Promise((res) => item.getAsString((s) => res(s))));
      }
    }
    if (out.length) return out;
    const resolved = (await Promise.all(strings)).filter(Boolean);
    for (const s of resolved) {
      const path = uriOrTextToPath(s);
      if (path) out.push(path);
    }
    if (out.length) return out;
  }

  // 3) text/uri-list（file:///C:/...）
  const uriList = ev.dataTransfer.getData('text/uri-list');
  if (uriList) {
    for (let line of uriList.split(/\r?\n/)) {
      line = line.trim();
      if (!line || line.startsWith('#')) continue;
      const path = uriOrTextToPath(line);
      if (path) out.push(path);
    }
    if (out.length) return out;
  }

  // 4) text/plain（可能是路径或 URL）
  const plain = ev.dataTransfer.getData('text/plain');
  if (plain) {
    for (let line of plain.split(/\r?\n/)) {
      line = line.trim();
      if (!line) continue;
      const path = uriOrTextToPath(line);
      if (path) out.push(path);
    }
  }
  return out;
}

function uriOrTextToPath(s) {
  if (!s) return '';
  // file:///C:/Users/... 或 file://C:/...
  if (s.startsWith('file://')) {
    let p = s.slice('file://'.length);
    if (p.startsWith('/')) p = p.slice(1);
    try { p = decodeURIComponent(p); } catch (_) {}
    return p.replace(/\//g, '\\');
  }
  // 普通 URL：先尝试解码，若是本地路径则返回
  if (/^https?:\/\//.test(s)) {
    try {
      const u = new URL(s);
      if (u.protocol === 'file:' || u.pathname) {
        const p = decodeURIComponent(u.pathname).replace(/^\//, '').replace(/\//g, '\\');
        if (/^[A-Za-z]:\\/.test(p)) return p;
      }
    } catch (_) {}
    return s;
  }
  // 已经是 Windows 路径
  if (/^[A-Za-z]:[\\/]/.test(s)) return s.replace(/\//g, '\\');
  // UNC 路径
  if (s.startsWith('\\\\')) return s;
  // 相对路径：若拖拽自微信临时目录，尝试当相对路径补全当前目录（少见）
  return s;
}

drop.addEventListener('drop', async (ev) => {
  ev.preventDefault();
  drop.classList.remove('hover');
  const dt = ev.dataTransfer;
  const fileObjs = [...(dt ? dt.files : [])];
  // 优先真实路径（Tauri 注入 path / 微信 uri-list / 纯文本路径）
  const paths = await tryGetDroppedPaths(ev);
  if (paths.length && IS_TAURI) {
    addPages(paths.map((p) => ({ name: p.split(/[\\/]/).pop(), path: p })), '', '拖入');
    return;
  }
  // 兜底：File 对象（本地服务器/浏览器模式走 b64 上传）
  if (fileObjs.length) {
    if (IS_TAURI) {
      statText.textContent = '未取得文件真实路径，请点「添加文件」选择，或将图片先保存到本地再拖入';
      return;
    }
    try {
      statText.textContent = '上传中… ' + fileObjs.map((f) => f.name).join('、');
      const pages = [];
      for (const f of fileObjs) {
        const path = await uploadOne(f);
        pages.push({ name: f.name, path });
      }
      addPages(pages, '', '拖入');
      statText.textContent = '已收入：' + fileObjs.map((f) => f.name).join('、');
    } catch (e) {
      statText.textContent = '上传失败：' + e;
    }
    return;
  }
  statText.textContent = '未识别到可处理的文件或路径；微信图片若仍失败，请先保存到桌面再拖入';
});
drop.addEventListener('click', pickFiles);
const addFilesBtn = $('addFilesBtn');
if (addFilesBtn) addFilesBtn.addEventListener('click', (ev) => { ev.stopPropagation(); pickFiles(); });

// ============== 队列事件委托（删除/添加页） ==============
queueEl.addEventListener('click', async (ev) => {
  const btn = ev.target.closest('.q-del');
  if (btn) {
    const item = btn.closest('.q');
    if (item) { item.remove(); statText.textContent = queueEl.children.length ? `队列中 ${queueEl.children.length} 项` : '队列已清空'; }
    return;
  }
  const pageDel = ev.target.closest('.q-page-del');
  if (pageDel) {
    const page = pageDel.closest('.q-page');
    const item = pageDel.closest('.q');
    if (item && page) {
      page.remove();
      rebuildInputFromPages(item);
      renumberPages(item);
      if (!item.querySelectorAll('.q-page').length) item.remove();
      statText.textContent = queueEl.children.length ? `队列中 ${queueEl.children.length} 项` : '队列已清空';
    }
    return;
  }
  const addBtn = ev.target.closest('.q-add-page');
  if (addBtn) {
    // 「+ 添加」→ 拉起系统文件选择，新增页追加到本项（不追加到末项）
    if (!IS_TAURI) { statText.textContent = '本地模式请直接拖入文件到本项'; return; }
    const item = addBtn.closest('.q');
    const { open } = await import('@tauri-apps/plugin-dialog');
    const p = await open({ multiple: true, filters: [{ name: '曲谱', extensions: ['png','jpg','jpeg','pdf','webp','bmp'] }] });
    if (p) {
      const paths = Array.isArray(p) ? p : [p];
      appendPagesToEl(item, paths.map((pp) => ({ name: pp.split(/[\\/]/).pop(), path: pp })));
    }
  }
});

// ============== 拖拽排序（队列项 + 子页） ==============
// 队列项整体 draggable，dataTransfer.type='item'；子页 draggable，type='page'
queueEl.addEventListener('dragstart', (ev) => {
  const item = ev.target.closest('.q');
  const page = ev.target.closest('.q-page');
  if (page && item && item.contains(page)) {
    ev.dataTransfer.setData('text/plain', 'page');
    ev.dataTransfer.effectAllowed = 'move';
    page.classList.add('dragging');
    ev.dataTransfer.setData('text/page-idx', [...item.querySelectorAll('.q-page')].indexOf(page).toString());
    ev.dataTransfer.setData('text/parent', [...queueEl.children].indexOf(item).toString());
  } else if (item) {
    ev.dataTransfer.setData('text/plain', 'item');
    ev.dataTransfer.effectAllowed = 'move';
    item.classList.add('dragging');
  }
});
queueEl.addEventListener('dragend', (ev) => {
  const el = ev.target.closest('.dragging');
  if (el) el.classList.remove('dragging');
  queueEl.querySelectorAll('.drop-before, .drop-after').forEach((n) => n.classList.remove('drop-before', 'drop-after'));
});

function getDragInsertPoint(ev, container, childSelector) {
  // 返回 {node, before: bool} —— 鼠标上方 1/3 放前面，下方 2/3 放后面
  const children = [...container.querySelectorAll(childSelector)];
  for (const c of children) {
    if (c.classList.contains('dragging')) continue;
    const r = c.getBoundingClientRect();
    const mid = r.top + r.height / 2;
    if (ev.clientY < mid) return { node: c, before: true };
  }
  return { node: null, before: false };
}

queueEl.addEventListener('dragover', (ev) => {
  const type = ev.dataTransfer.types.includes('text/plain') ? 'text/plain' : null;
  if (!type) return;
  ev.preventDefault();
  ev.dataTransfer.dropEffect = 'move';
  const pageOver = ev.target.closest('.q-page');
  const itemOver = ev.target.closest('.q');
  queueEl.querySelectorAll('.drop-before, .drop-after').forEach((n) => n.classList.remove('drop-before', 'drop-after'));
  if (pageOver) {
    const r = pageOver.getBoundingClientRect();
    const before = ev.clientY < r.top + r.height / 2;
    pageOver.classList.add(before ? 'drop-before' : 'drop-after');
  } else if (itemOver) {
    const r = itemOver.getBoundingClientRect();
    const before = ev.clientY < r.top + r.height / 2;
    itemOver.classList.add(before ? 'drop-before' : 'drop-after');
  }
});

queueEl.addEventListener('drop', (ev) => {
  ev.preventDefault();
  ev.stopPropagation();
  const kind = ev.dataTransfer.getData('text/plain');
  queueEl.querySelectorAll('.drop-before, .drop-after').forEach((n) => n.classList.remove('drop-before', 'drop-after'));

  if (kind === 'item') {
    const dragging = queueEl.querySelector('.q.dragging');
    if (!dragging) return;
    // 决定插入位置：找最近的 .q（非自身）
    const target = ev.target.closest('.q');
    if (!target || target === dragging) {
      // 放到队尾
      queueEl.appendChild(dragging);
      return;
    }
    const r = target.getBoundingClientRect();
    const before = ev.clientY < r.top + r.height / 2;
    queueEl.insertBefore(dragging, before ? target : target.nextSibling);
  } else if (kind === 'page') {
    const parentIdx = Number(ev.dataTransfer.getData('text/parent'));
    const pageIdx = Number(ev.dataTransfer.getData('text/page-idx'));
    const fromItem = queueEl.children[parentIdx];
    if (!fromItem) return;
    const fromPage = fromItem.querySelectorAll('.q-page')[pageIdx];
    if (!fromPage) return;
    // 目标：鼠标下的 .q-page 或 .q（落到其项的末尾）
    const pageTarget = ev.target.closest('.q-page');
    const itemTarget = ev.target.closest('.q');
    if (pageTarget && pageTarget !== fromPage) {
      const r = pageTarget.getBoundingClientRect();
      const before = ev.clientY < r.top + r.height / 2;
      pageTarget.parentNode.insertBefore(fromPage, before ? pageTarget : pageTarget.nextSibling);
    } else if (itemTarget && itemTarget !== fromItem) {
      const host = itemTarget.querySelector('[data-pages-host]');
      const addBtn = host.querySelector('.q-add-page');
      host.insertBefore(fromPage, addBtn);
    } else if (itemTarget === fromItem) {
      // 自身内排序：放到末尾
      const host = fromItem.querySelector('[data-pages-host]');
      const addBtn = host.querySelector('.q-add-page');
      host.insertBefore(fromPage, addBtn);
    }
    // 同步：原项若空了要移除；新项 input 重算
    if (!fromItem.querySelectorAll('.q-page').length) fromItem.remove();
    const newParent = fromPage.closest('.q');
    if (newParent) { rebuildInputFromPages(newParent); renumberPages(newParent); }
  }
});

// Tauri 原生拖拽：从微信等拿不到 dataTransfer.files 的 Shell 拖拽，走官方 tauri://drag-drop 事件
// （Tauri 会把 OS 层拖入的真实文件路径注入该事件；preventDefault 阻止其默认导航行为）
if (IS_TAURI) {
  import('@tauri-apps/api/event').then(({ listen }) => {
    listen('tauri://drag-drop', (ev) => {
      try { ev.preventDefault(); } catch (_) {}
      const payload = ev?.payload || {};
      const paths = Array.isArray(payload) ? payload : (payload.paths || []);
      const real = paths.filter((p) => typeof p === 'string' && /^[A-Za-z]:[\\/]/.test(p) && !/^https?:\/\//.test(p));
      if (real.length) addDroppedPaths(real);
    });
    // 拖入悬停时高亮拖拽区（OS 层事件，HTML5 dragover 不一定触发）
    listen('tauri://drag-enter', () => drop.classList.add('hover'));
    listen('tauri://drag-leave', () => drop.classList.remove('hover'));
  }).catch((e) => {
    console.error('tauri drag-drop listener failed', e);
  });
}

// 队列命名（每项 .q-name 输入框）— runBtn 直接读取 .q-name.value
// 旧的 ttl 双击编辑已弃用（结构改为多页子项后不再需要）

// ============ 目录选择 ============
async function chooseDirectory(current) {
  if (!IS_TAURI) return window.prompt('输入曲谱目录的绝对路径', current)?.trim();
  const { open } = await import('@tauri-apps/plugin-dialog');
  const { invoke } = await import('@tauri-apps/api/core');
  const usable = current && await invoke('directory_available', { dir: current });
  return open({ directory: true, ...(usable ? { defaultPath: current } : {}) });
}
$('dirBtn').onclick = async () => {
  const chosen = await chooseDirectory(dirBox.textContent);
  if (!chosen) return;
  dirBox.textContent = chosen;
  saveDir();
  if (inspDir !== dirBox.textContent) invalidateInspection();
  libraryRequest++;
  libraryView = 'all';
  $('libSearch').value = '';
  libItems = [];
  thumbQueue.clear();
  THUMB_CACHE.clear();
  undoBatch = [];
  $('undoBtn').hidden = true;
  statText.textContent = '输出目录：' + dirBox.textContent;
  // 正在曲库/巡检视图时，切换目录后立即按新目录刷新
  if (!$('view-library').classList.contains('hidden')) loadLibrary();
  if (!$('view-inspect').classList.contains('hidden')) loadInspect();
};

// ============ 首次启动引导（选择曲谱目录，仅第一次） ============
// 无 localStorage 记录 = 首次启动 → 弹出引导层强制选目录；选完存 localStorage，此后不再弹。
const directoryReady = (async function initFirstRun() {
  const overlay = $('setupOverlay');
  if (!overlay) return;
  let hasDir = false;
  try { hasDir = !!localStorage.getItem(DIR_KEY); } catch (_) {}
  if (hasDir) {
    if (!IS_TAURI) return;
    const saved = dirBox.textContent;
    const { invoke } = await import('@tauri-apps/api/core');
    const available = await invoke('directory_available', { dir: saved }).catch(() => false);
    if (available || saved !== dirBox.textContent) return;
    statText.textContent = '上次的曲库目录已不可用，请重新选择';
    dirBox.textContent = '';
  }

  overlay.classList.remove('hidden');
  const setupDirBox = $('setupDirBox');
  const setupDirBtn = $('setupDirBtn');
  const setupConfirm = $('setupConfirm');

  const pickSetupDir = async () => {
    const chosen = await chooseDirectory(setupDirBox.textContent);
    if (!chosen) return;
    setupDirBox.textContent = chosen;
    setupConfirm.disabled = false;
  };
  setupDirBtn.onclick = pickSetupDir;
  setupDirBox.onclick = pickSetupDir;

  setupConfirm.onclick = () => {
    const chosen = setupDirBox.textContent.trim();
    if (!chosen) return;
    dirBox.textContent = chosen;
    saveDir();
    overlay.classList.add('hidden');
    statText.textContent = '输出目录：' + chosen;
  };
})();

// ============ 后端调用 ============
// 让出渲染循环：长 await 任务前调用，使「扫描中/补全中」等状态能及时绘制，避免 UI 假死感
const yieldToUI = () => new Promise((resolve) => setTimeout(resolve, 0));
// 安全解析：后端异常时可能返回空串，直接 JSON.parse 会崩；此处兜底返回 null。
function safeParse(s) {
  if (typeof s !== 'string') return s;
  const t = s.trim();
  if (!t) return null;
  return JSON.parse(t);
}

// 词曲网云锁验证码弹窗 A（两阶段重跑版）：返回 Promise<答案|null>
//   用于非 @ask 环境：自动失败抛 KTVC8_CAPTCHA=<path> → 本弹窗 → 用户输入 → 携答案重跑。
function showCaptchaDialogAsk(capPath) {
  const overlay = document.getElementById('captchaOverlay');
  const img = document.getElementById('captchaImg');
  const input = document.getElementById('captchaInput');
  if (!overlay || !img) return null;
  const rawUrl = capPath.replace(/\\/g, '/');
  if (IS_TAURI) {
    import('@tauri-apps/api/core').then(async ({ invoke }) => {
      try {
        const uri = await invoke('read_captcha_image', { path: capPath });
        img.src = (typeof uri === 'string' && uri.startsWith('data:')) ? uri : rawUrl;
      } catch (_) { img.src = rawUrl; }
    }).catch(() => { img.src = rawUrl; });
  } else {
    img.src = rawUrl;
  }
  input.value = '';
  overlay.classList.remove('hidden');
  setTimeout(() => input.focus(), 50);
  return new Promise((resolve) => {
    const done = (val) => {
      overlay.classList.add('hidden');
      const c = document.getElementById('captchaConfirm');
      const x = document.getElementById('captchaCancel');
      if (c) c.onclick = null;
      if (x) x.onclick = null;
      input.onkeydown = null;
      resolve(val);
    };
    document.getElementById('captchaConfirm').onclick = () => {
      const v = input.value.trim();
      if (!v) { input.focus(); return; }
      done(v);
    };
    document.getElementById('captchaCancel').onclick = () => done(null);
    input.onkeydown = (e) => {
      if (e.key === 'Enter') { const v = input.value.trim(); if (v) done(v); }
    };
  });
}

// 词曲网云锁验证码弹窗 B（同会话 @ask 模式）：
//   Python 挂起等答案文件 → 打印 __KTVC8_CAPTCHA_SHOW__ 标记 → Tauri emit 'ktvc8-captcha'
//   → 本弹窗显示验证码图 → 用户输入 → 写答案文件 → Python 同会话提交 → 子进程结束。
let captchaRequest = 0;
let captchaOverlay = null;
let captchaImg = null;
let captchaInput = null;

async function writeCaptchaAnswer(val) {
  try {
    const { invoke } = await import('@tauri-apps/api/core');
    // 答案文件路径由 Rust 侧统一计算（系统 TEMP/score_ktvc8_answer.txt），
    // 与 Python tempfile.gettempdir() 对齐——前端只传答案文本，避免路径不一致。
    return !!(await invoke('write_text_file', { text: val || '' }));
  } catch (_) { return false; }
}

function showCaptchaDialog(capPath) {
  if (!captchaOverlay) {
    captchaOverlay = document.getElementById('captchaOverlay');
    captchaImg = document.getElementById('captchaImg');
    captchaInput = document.getElementById('captchaInput');
  }
  if (!captchaOverlay || !captchaImg) return;
  const request = ++captchaRequest;
  captchaImg.removeAttribute('src');
  const hintEl = document.getElementById('captchaHint');
  if (hintEl) hintEl.textContent = '';
  // Tauri：后端读图转 base64；浏览器直接 file 路径
  const rawUrl = capPath.replace(/\\/g, '/');
  if (IS_TAURI) {
    import('@tauri-apps/api/core').then(async ({ invoke }) => {
      try {
        const uri = await invoke('read_captcha_image', { path: capPath });
        if (request !== captchaRequest) return;
        captchaImg.src = (typeof uri === 'string' && uri.startsWith('data:')) ? uri : rawUrl;
      } catch (_) { if (request === captchaRequest) captchaImg.src = rawUrl; }
    }).catch(() => { if (request === captchaRequest) captchaImg.src = rawUrl; });
  } else {
    captchaImg.src = rawUrl;
  }
  captchaImg.onclick = () => { window.open(captchaImg.src, '_blank'); };
  captchaInput.value = '';
  captchaOverlay.classList.remove('hidden');
  setTimeout(() => captchaInput.focus(), 50);

  // 绑定确认/取消/回车 → 写答案文件（await 成功才关窗；失败提示并保留弹窗重试）
  const submitAnswer = async (val) => {
    if (!val) { captchaInput.focus(); return; }
    const ok = await writeCaptchaAnswer(val);
    if (request !== captchaRequest) return;
    if (ok) {
      captchaOverlay.classList.add('hidden');
    } else {
      captchaInput.value = '';
      captchaOverlay.classList.remove('hidden');
      const hint = document.getElementById('captchaHint');
      if (hint) hint.textContent = '✗ 答案写入失败，请重试';
    }
  };
  document.getElementById('captchaConfirm').onclick = () => {
    submitAnswer(captchaInput.value.trim());
  };
  document.getElementById('captchaCancel').onclick = () => {
    writeCaptchaAnswer('__CANCEL__');
    captchaOverlay.classList.add('hidden');
  };
  captchaInput.onkeydown = (e) => {
    if (e.key === 'Enter') submitAnswer(captchaInput.value.trim());
  };
}

// 监听后端验证码事件（同会话 @ask 模式）
if (IS_TAURI) {
  import('@tauri-apps/api/event').then(({ listen }) => {
    listen('ktvc8-captcha', (ev) => {
      const path = (ev && ev.payload) || '';
      if (!path) return;
      showCaptchaDialog(path);
    }).catch(() => {});
  }).catch(() => {});
}

async function callProcess(payload) {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    try { return await invoke('process_scores', payload); }
    finally { captchaRequest++; captchaOverlay?.classList.add('hidden'); }
  }
  const r = await fetch('/api/process', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return await r.json();
}

async function callLibraryMeta(dir) {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    const r = await invoke('get_library', { dir });
    // 新契约：{ok, out, error, code, stderr}——失败/空结果时前端可见 stderr 诊断，杜绝静默空
    if (r && r.ok === false) {
      throw new Error((r.error || '后端异常') + (r.code != null ? '（退出码 ' + r.code + '）' : ''));
    }
    const items = safeParse(r && r.out != null ? r.out : r);
    return { items: Array.isArray(items) ? items : [], stderr: (r && r.stderr) || '' };
  }
  const res = await (await fetch('/api/library_meta?dir=' + encodeURIComponent(dir))).json();
  const parsed = safeParse(res);
  return { items: Array.isArray(parsed) ? parsed : [], stderr: '' };
}

// 按需获取单张缩略图（懒加载）：Tauri 走 get_thumb（返回 base64 串），本地走 /api/thumb（纯文本 base64）。
async function callThumb(dir, name) {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    const res = await invoke('get_thumb', { dir, name });
    return typeof res === 'string' ? res : '';
  }
  const r = await fetch('/api/thumb?dir=' + encodeURIComponent(dir) + '&name=' + encodeURIComponent(name));
  const t = await r.text();
  return t.trim();
}

// 批量缩略图：一次后端进程渲染多张（滚动加载性能关键，杜绝逐张启 Python 子进程闪窗口）。
// Tauri 走 get_thumbs_batch（返回 {ok,out:{rel:b64},...}），本地走 POST /api/thumb_batch。
async function callThumbsBatch(dir, relsArr) {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    const r = await invoke('get_thumbs_batch', { dir, rels: JSON.stringify(relsArr) });
    if (r && r.ok === false) throw new Error((r.error || '后端异常') + (r.code != null ? '（退出码 ' + r.code + '）' : ''));
    const items = safeParse(r && r.out != null ? r.out : r);
    return (items && typeof items === 'object') ? items : {};
  }
  const r = await fetch('/api/thumb_batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dir, rels: relsArr }),
  });
  const j = await r.json();
  return (j && typeof j === 'object') ? j : {};
}

async function callInspectLibrary(dir) {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    const r = await invoke('inspect_library', { dir });
    if (r && r.ok === false) {
      throw new Error((r.error || '后端异常') + (r.code != null ? '（退出码 ' + r.code + '）' : ''));
    }
    const items = safeParse(r && r.out != null ? r.out : r);
    return { items: Array.isArray(items) ? items : [], stderr: (r && r.stderr) || '' };
  }
  const res = await (await fetch('/api/inspect?dir=' + encodeURIComponent(dir))).json();
  const parsed = safeParse(res);
  return { items: Array.isArray(parsed) ? parsed : [], stderr: '' };
}

async function callRenameItems(dir, pairs) {
  let res;
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    res = await invoke('rename_items', { dir, payload: JSON.stringify(pairs) });
  } else {
    const r = await fetch('/api/rename', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dir, pairs }),
    });
    res = await r.json();
  }
  const parsed = safeParse(res);
  if (!Array.isArray(parsed?.results)) throw new Error(parsed?.error || '未收到改名结果，请重新扫描');
  remapLibraryEntries(dir, parsed.results);
  return parsed;
}

async function callAlbumTag(title, artist) {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    const res = await invoke('album_tag', { title, artist });
    const p = safeParse(res);
    if (p && p.ok === false) throw new Error((p.error || '') + (p.stderr ? '\n' + p.stderr : ''));
    return p && p.ok === true ? safeParse(p.out) : p;
  }
  const r = await fetch('/api/albumtag?title=' + encodeURIComponent(title) + '&artist=' + encodeURIComponent(artist));
  return safeParse(await r.text());
}

// 批量并发补全专辑：一次请求后端并发处理（本地兜底 + 联网 iTunes），彻底消除逐行卡顿
// Tauri 模式返回 PyResult{ok,out,error,code,stderr}——失败时携带真实 stderr，前端显形
async function callAlbumTagBatch(items) {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    const res = await invoke('album_tag_batch', { items: JSON.stringify(items) });
    const p = safeParse(res);
    if (p && p.ok === false) {
      const msg = (p.error || 'CLI 执行失败') + (p.stderr ? ' — ' + p.stderr : '');
      throw new Error(msg);
    }
    if (p && p.ok === true) {
      if (typeof p.out === 'string') {
        const arr = safeParse(p.out);
        if (Array.isArray(arr)) return { tags: arr, stderr: p.stderr || '' };
        throw new Error('后端出参解析失败，out=' + String(p.out).slice(0, 200) + (p.stderr ? ' stderr=' + p.stderr : ''));
      }
      return { tags: Array.isArray(p.out) ? p.out : [], stderr: p.stderr || '' };
    }
    return Array.isArray(p) ? { tags: p, stderr: '' } : { tags: [], stderr: '' };
  } else {
    try {
      const r = await fetch('/api/albumbatch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items }),
      });
      const j = await r.json();
      return { tags: (j && j.albums) || [], stderr: (j && j.error) || '' };
    } catch (_) {
      return { tags: [], stderr: '本地模式调用失败' };
    }
  }
}

async function openOutputDir() {
  if (IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    try { await invoke('open_path', { path: dirBox.textContent }); } catch (e) { statText.textContent = String(e); }
  } else {
    statText.textContent = '本地模式请用文件管理器打开：' + dirBox.textContent;
  }
}
$('openOutBtn').onclick = openOutputDir;

// ============ 开始处理 ============
$('runBtn').onclick = async () => {
  const items = [...queueEl.children].filter(el => !el.classList.contains('q-new-stub'));
  if (!items.length) { statText.textContent = '队列为空，请先收入链接或文件'; return; }
  if ($('runBtn').disabled) return;
  const outputDir = dirBox.textContent;
  const sheetKind = getSheetKind();
  const controls = [$('runBtn'), $('clearBtn'), $('dirBtn'), $('addBtn'), $('newItemBtn'), $('addFilesBtn')];
  controls.forEach(button => button.disabled = true);
  queueEl.inert = true;
  try {
  logBox.classList.remove('hidden');
  logBox.textContent = '';
  let done = 0, succeeded = 0;
  for (const el of items) {
    const input = el.dataset.input;
    const nameInput = el.querySelector('.q-name');
    const customName = nameInput ? nameInput.value.trim() : '';
    const st = el.querySelector('.st');
    const bar = el.querySelector('.bar i');
    st.classList.remove('done', 'err');
    st.textContent = '处理中';
    bar.style.width = '0%';
    const cookie = IS_TAURI && /https:\/\/(?:www\.)?ktvc8\.com(?::443)?\//i.test(input)
      ? (cookieInput?.value.trim() || '') : '';
    try {
      if (!input) throw new Error('请先为这份曲谱添加文件或链接');
      let res = await callProcess({
        input,
        outputDir,
        theme: '',
        name: customName,
        cookie,
        captcha: '',
        sheetKind,
      });
      if (res && res.ok) {
        st.textContent = '已完成'; st.classList.add('done'); st.classList.remove('err');
        bar.style.width = '100%';
        logBox.textContent += `✓ ${res.path}\n${res.log || ''}\n`;
      } else {
        // 词曲网验证码两阶段兜底（仅非 @ask 环境）：
        //   弹窗 → 用户输入 → 携答案重跑（最多 3 次）
        const errText = ((res && res.error) || (res && res.log) || '').trim();
        let capMatch = errText.match(/KTVC8_CAPTCHA=([^\r\n]+)/);
        if (capMatch && IS_TAURI) {
          let answered = false;
          for (let i = 0; i < 3; i++) {
            const ans = await showCaptchaDialogAsk(capMatch[1]);
            if (!ans) break; // 用户放弃
            logBox.textContent += `⏳ 验证码已输入，重新提交…\n`;
            await yieldToUI();
            res = await callProcess({
              input,
              outputDir,
              theme: '',
              name: customName,
              cookie,
              captcha: ans,
              sheetKind,
            });
            if (res && res.ok) {
              st.textContent = '已完成'; st.classList.add('done'); st.classList.remove('err');
              bar.style.width = '100%';
              logBox.textContent += `✓ ${res.path}\n${res.log || ''}\n`;
              answered = true;
              break;
            }
            const e2 = ((res && res.error) || (res && res.log) || '').trim();
            const m2 = e2.match(/KTVC8_CAPTCHA=([^\r\n]+)/);
            if (m2) { capMatch = m2; continue; } // 验证码输入错误，换新图重弹
            st.textContent = '失败'; st.classList.add('err');
            logBox.textContent += `✗ ${e2}\n`;
            answered = true;
            break;
          }
          if (!answered) {
            st.textContent = '失败'; st.classList.add('err'); st.classList.remove('done');
            logBox.textContent += `✗ ${errText}\n`;
          }
        } else {
          st.textContent = '失败'; st.classList.add('err'); st.classList.remove('done');
          const errMsg = capMatch ? '浏览器模式不支持人工验证，请使用桌面版。' : errText || '未知错误（无后端诊断）';
          logBox.textContent += `✗ ${errMsg}\n`;
          if (res && res.error && res.error.includes('无法自动命名')) {
            statText.textContent = '页面无标题，请在该项命名输入框补名后重试';
          }
        }
      }
      if (res?.ok && res.log?.includes('[warning] notation_review')) {
        st.textContent = '已完成 · 请核对简谱';
      }
      if (res?.ok && res.log?.includes('[warning] missing_chord_diagram')) {
        st.textContent = '已完成 · 缺指法表';
        logBox.textContent += '⚠ 本份仅含谱面，请核对指法。\n';
      }
    } catch (e) {
      st.textContent = '失败'; st.classList.add('err');
      logBox.textContent += `✗ 调用异常：${e}\n`;
    }
    done++;
    if (st.classList.contains('done')) succeeded++;
    statText.textContent = `已处理 ${done}/${items.length} · 成功 ${succeeded} · 失败 ${done - succeeded}`;
  }
  } finally {
    controls.forEach(button => button.disabled = false);
    queueEl.inert = false;
  }
};

// ============ 曲库 ============
let libraryRequest = 0;
let libItems = [];
function fmtBytes(b) {
  if (b < 1024) return b + ' B';
  if (b < 1024 * 1024) return (b / 1024).toFixed(1) + ' KB';
  return (b / (1024 * 1024)).toFixed(2) + ' MB';
}

// rel 为相对目录的路径（'/' 分隔，可能含子目录）；拼成本机完整路径
function fullPath(rel) {
  const d = dirBox.textContent.replace(/[\\/]+$/, '');
  const sep = d.includes('/') ? '/' : '\\';
  return d + sep + rel.replace(/\//g, sep);
}

let libraryView = 'all';
const libraryMemory = new Map();

function libraryState(dir) {
  const key = 'scorestudio.library.v1.' + dir.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase();
  if (!libraryMemory.has(key)) {
    let stored;
    try { stored = JSON.parse(localStorage.getItem(key)); } catch (_) {}
    const paths = value => Array.isArray(value) ? [...new Set(value.filter(x => typeof x === 'string'))] : [];
    libraryMemory.set(key, { key, pinned: paths(stored?.pinned), recent: paths(stored?.recent).slice(0, 50) });
  }
  return libraryMemory.get(key);
}

function saveLibraryState(state) {
  try {
    localStorage.setItem(state.key, JSON.stringify({ pinned: state.pinned, recent: state.recent }));
  } catch (_) {
    statText.textContent = '无法写入本地设置，本次标记仅在当前窗口有效';
  }
}

function remapLibraryEntries(dir, results) {
  const state = libraryState(dir);
  const changes = new Map(results.filter(r => r.ok && r.new).map(r => [r.old, r.new]));
  if (!changes.size) return;
  for (const list of ['pinned', 'recent']) {
    state[list] = [...new Set(state[list].map(rel => changes.get(rel) || rel))];
  }
  saveLibraryState(state);
}

function visibleScores(items, state, view, query, sort = "default") {
  const normalize = s => String(s || '').normalize('NFKC').toLowerCase().replace(/\\/g, '/');
  const words = normalize(query).trim().split(/\s+/).filter(Boolean);
  const matches = items.filter(it => {
    if (!words.length) return true;
    const text = normalize([it.title, it.artist, it.album, it.name, it.rel].join(' '));
    return words.every(word => text.includes(word));
  });
  const byPath = new Map(matches.map(it => [it.rel || it.name, it]));
  const sorted = (view === 'recent' ? state.recent : state.pinned)
    .map(rel => byPath.get(rel)).filter(Boolean);
  if (view !== 'all') return sorted;
  const pinned = new Set(sorted);
  const rest = matches.filter(it => !pinned.has(it));
  if (['title', 'artist', 'pages'].includes(sort)) {
    const collator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' });
    rest.sort((a, b) => {
      const order = sort === 'pages' ? (a.pages || Infinity) - (b.pages || Infinity)
        : collator.compare(a[sort] || '\uffff', b[sort] || '\uffff');
      return order || collator.compare(a.title || a.name, b.title || b.name);
    });
  }
  return [...sorted, ...rest];
}

function togglePinned(rel) {
  const state = libraryState(dirBox.textContent);
  state.pinned = state.pinned.includes(rel) ? state.pinned.filter(x => x !== rel) : [rel, ...state.pinned];
  saveLibraryState(state);
  filterLibrary();
  const target = [...$('libGrid').children].find(el => el.dataset.name === rel);
  (target?.querySelector('.lib-pin') || $('libSearch')).focus({ preventScroll: true });
}

async function openPdf(rel) {
  const dir = dirBox.textContent;
  const p = fullPath(rel);
  try {
    if (IS_TAURI) {
      const { invoke } = await import('@tauri-apps/api/core');
      await invoke('open_path', { path: p });
    } else if (!window.open('/api/file?path=' + encodeURIComponent(p), '_blank')) {
      throw new Error('请允许浏览器打开新窗口');
    }
    const state = libraryState(dir);
    state.recent = [rel, ...state.recent.filter(x => x !== rel)].slice(0, 50);
    saveLibraryState(state);
    if (dir === dirBox.textContent && libraryView === 'recent') filterLibrary();
  } catch (e) {
    if (dir === dirBox.textContent) statText.textContent = '打开失败 · ' + String(e);
  }
}

// ============ 懒加载缩略图（批次 + 节流 + 内存缓存） ============
// 性能关键：旧实现逐张 callThumb（每张 = 1 次 Python 子进程启动 → 疯狂闪窗口 + 卡顿）。
// 新实现：进入视口并入队，150ms 节流合并为一次批请求（20 张/批分片，单进程渲染），
// 命中内存缓存直接填充，滚回不再重取。
const THUMB_BATCH = 20;
const THUMB_CACHE = new Map(); // rel -> b64
let thumbObserver = null;
let thumbQueue = new Set(); // 待加载的 cover-wrap 元素
let thumbTimer = null;

function ensureThumbObserver() {
  if (thumbObserver) return thumbObserver;
  thumbObserver = new IntersectionObserver((entries, obs) => {
    entries.forEach((en) => {
      if (!en.isIntersecting || !en.target.isConnected) return;
      const wrap = en.target;
      obs.unobserve(wrap);
      queueThumb(wrap);
    });
  }, { root: $('libGrid'), rootMargin: '320px 0px' });
  return thumbObserver;
}

function fillThumb(wrap, b64) {
  const img = document.createElement('img');
  img.className = 'cover-img';
  img.loading = 'lazy';
  img.alt = '';
  img.src = 'data:image/jpeg;base64,' + b64;
  const ph = wrap.querySelector('.cover');
  if (ph) wrap.replaceChild(img, ph);
}

function queueThumb(wrap) {
  const rel = wrap.dataset.name;
  if (!rel || wrap.dataset.loaded) return;
  if (THUMB_CACHE.has(rel)) {
    wrap.dataset.loaded = '1';
    fillThumb(wrap, THUMB_CACHE.get(rel));
    return;
  }
  wrap.dataset.loaded = '1'; // 防重复入队
  thumbQueue.add(wrap);
  if (thumbTimer) return;
  thumbTimer = setTimeout(flushThumbs, 150);
}

async function flushThumbs() {
  const id = libraryRequest, dir = dirBox.textContent;
  thumbTimer = null;
  const wraps = [...thumbQueue];
  thumbQueue.clear();
  if (!wraps.length) return;
  const rels = [...new Set(wraps.map((w) => w.dataset.name))];
  // 按 20 张分片串行请求，滚动到底也渐进填充
  for (let i = 0; i < rels.length; i += THUMB_BATCH) {
    const slice = rels.slice(i, i + THUMB_BATCH);
    let map = {};
    try {
      map = await callThumbsBatch(dir, slice);
    } catch (_) {
      map = {};
    }
    if (id !== libraryRequest || dir !== dirBox.textContent) return;
    wraps.forEach((w) => {
      const rel = w.dataset.name;
      if (w.isConnected === false || !slice.includes(rel) || !map[rel]) return;
      THUMB_CACHE.set(rel, map[rel]);
      fillThumb(w, map[rel]);
    });
  }
}

// Keep the same score in view when density or display scaling changes.
const coverSizes = { standard: '标准封面', large: '大封面', compact: '紧凑封面' };
const coverSizeKey = 'scorestudio.coverSize';
const coverGrid = $('libGrid');
let scrollAnchor = null;
let coverSize = 'standard';
try {
  const value = localStorage.getItem(coverSizeKey);
  if (Object.hasOwn(coverSizes, value)) coverSize = value;
} catch (_) {}

let restoringCover = false;
function rememberCover() {
  if (restoringCover || !coverGrid.clientWidth) return;
  const children = coverGrid.children;
  if (!children[0]?.classList.contains('card')) return;
  // Row heights can differ for long metadata. Locate the first visible row by geometry.
  let lo = 0, hi = children.length;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    const card = children[mid];
    if (card.offsetTop + card.offsetHeight <= coverGrid.scrollTop) lo = mid + 1;
    else hi = mid;
  }
  const focused = document.activeElement?.closest?.('.card');
  const visible = focused && coverGrid.contains(focused) &&
    focused.offsetTop + focused.offsetHeight > coverGrid.scrollTop &&
    focused.offsetTop < coverGrid.scrollTop + coverGrid.clientHeight;
  const card = visible ? focused : children[lo];
  if (card) scrollAnchor = { card, offset: (coverGrid.scrollTop - card.offsetTop) / card.offsetHeight };
}

function restoreCover() {
  if (!scrollAnchor || !coverGrid.contains(scrollAnchor.card) || !coverGrid.clientWidth) return;
  const { card, offset } = scrollAnchor;
  restoringCover = true;
  coverGrid.scrollTop = card.offsetTop + Math.round(offset * card.offsetHeight);
  if (card.contains(document.activeElement)) {
    document.activeElement.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  requestAnimationFrame(() => { restoringCover = false; });
}

function sizeCovers() {
  coverGrid.dataset.density = coverSize;
  $('libDensity').textContent = coverSizes[coverSize];
  $('libDensity').title = '切换封面尺寸 · 当前为' + coverSizes[coverSize];
  $('libDensity').setAttribute?.('aria-label', $('libDensity').title);
}

sizeCovers();
$('libDensity').onclick = () => {
  rememberCover();
  const choices = Object.keys(coverSizes);
  coverSize = choices[(choices.indexOf(coverSize) + 1) % choices.length];
  try { localStorage.setItem(coverSizeKey, coverSize); } catch (_) {}
  sizeCovers();
  restoreCover();
};
coverGrid.addEventListener('scroll', rememberCover, { passive: true });
if (typeof ResizeObserver !== 'undefined') {
  new ResizeObserver(() => {
    if (coverGrid.clientWidth) restoreCover();
  }).observe(coverGrid);
  coverGrid.addEventListener('focusin', rememberCover);
  window.addEventListener('resize', restoreCover);
}
coverGrid.addEventListener('keydown', e => {
  if (!e.target.classList.contains('lib-open')) return;
  const columns = getComputedStyle(coverGrid).gridTemplateColumns.split(' ').length;
  const move = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns }[e.key];
  if (!move) return;
  e.preventDefault();
  const index = Array.prototype.indexOf.call(coverGrid.children, e.target.closest('.card'));
  const next = coverGrid.children[index + move];
  if (next) {
    next.querySelector('.lib-open').focus({ preventScroll: true });
    next.scrollIntoView({ block: 'nearest' });
  }
});

function renderLibrary(items) {
  scrollAnchor = null;
  const lib = $('libGrid');
  thumbObserver?.disconnect();
  thumbQueue.clear();
  const pinned = new Set(libraryState(dirBox.textContent).pinned);
  if (!items.length) {
    const hint = $('libSearch').value.trim() ? '没有匹配的曲谱，试试更短的关键词。'
      : libraryView === 'pinned' ? '点击封面右上角的星标，将曲谱置顶。'
      : libraryView === 'recent' ? '这里会列出本曲库最近打开的 50 份曲谱。' : '当前曲库没有可显示的 PDF。';
    lib.innerHTML = '<div class="hero-p">' + hint + '</div>';
    return;
  }
  lib.innerHTML = '';
  const obs = ensureThumbObserver();
  items.forEach((it) => {
    const rel = it.rel || it.name; // 兼容旧索引缺 rel 的场景
    const c = document.createElement('div');
    c.className = 'card';
    c.title = rel;
    c.dataset.name = rel;
    const star = pinned.has(rel);
    const folder = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : '';
    const pinLabel = star ? '取消置顶' : '排练置顶';
    // 占位封面（真实缩略图由懒加载填充）
    const cover = '<div class="cover">谱</div>';
    const themeChip = it.album ? `<span class="theme-chip">${esc(it.album)}</span>` : '';
    const meta = `<div class="meta-row"><span>${it.pages || '?'} 页</span><span>${fmtBytes(it.size)}</span></div>`;
    c.innerHTML = `
      <div class="cover-wrap" data-name="${esc(rel)}">${cover}<div class="cover-overlay"><span class="open-hint">打开 PDF</span></div></div>
      <div class="cap">
        <div class="n">${esc(it.title || it.name.replace(/\.pdf$/i, ''))}</div>
        <div class="a">${esc(it.artist) || '作者待确认'} ${themeChip}</div>
        <div class="lib-folder">${esc(folder)}</div>
        ${meta}
      </div>
      <button type="button" class="lib-open" aria-label="打开 ${esc(rel)}"></button>
      <button type="button" class="lib-pin" aria-pressed="${star}" aria-label="${pinLabel} ${esc(rel)}"
        title="${pinLabel}">${star ? '★' : '☆'}</button>`;
    c.querySelector('.lib-open').onclick = () => openPdf(rel);
    c.querySelector('.lib-pin').onclick = () => togglePinned(rel);
    lib.appendChild(c);
    obs.observe(c.querySelector('.cover-wrap'));
  });
}

function filterLibrary() {
  const state = libraryState(dirBox.textContent);
  const items = visibleScores(libItems, state, libraryView, $('libSearch').value, $('libSort').value);
  $('libSort').hidden = libraryView !== 'all';
  $('libCount').textContent = items.length + ' / ' + libItems.length + ' 份';
  $('libForget').hidden = libraryView !== 'recent' || !state.recent.length;
  document.querySelectorAll('[data-library]').forEach(btn => {
    btn.setAttribute('aria-pressed', String(libraryView === btn.dataset.library));
  });
  renderLibrary(items);
}

document.querySelectorAll('[data-library]').forEach(btn => {
  btn.onclick = () => {
    libraryView = btn.dataset.library;
    filterLibrary();
    $('libGrid').scrollTop = 0;
  };
});
$('libForget').onclick = () => {
  if (!confirm('清空本曲库的最近打开记录？PDF 和置顶标记会保留。')) return;
  const state = libraryState(dirBox.textContent);
  state.recent = [];
  saveLibraryState(state);
  filterLibrary();
};
$('libRefresh').onclick = () => loadLibrary();
$('libSearch').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.isComposing) $('libGrid').querySelector('.lib-open')?.focus();
});
document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f' && !$('view-library').classList.contains('hidden')) {
    e.preventDefault();
    $('libSearch').focus();
    $('libSearch').select();
  }
});

async function loadLibrary() {
  const id = ++libraryRequest;
  const previous = new Map(libItems.map(it => [it.rel || it.name, it.key]));
  libItems = [];
  $('libCount').textContent = '';
  $('libForget').hidden = true;
  thumbQueue.clear();
  const lib = $('libGrid');
  lib.innerHTML = '<div class="hero-p">读取中…</div>';
  const dir = dirBox.textContent;
  try {
    const raw = await callLibraryMeta(dir);
    if (id !== libraryRequest || dir !== dirBox.textContent) return;
    libItems = raw.items;
    const fresh = new Map(libItems.map(it => [it.rel || it.name, it.key]));
    for (const rel of THUMB_CACHE.keys()) {
      if (!fresh.has(rel) || !fresh.get(rel) || previous.get(rel) !== fresh.get(rel)) THUMB_CACHE.delete(rel);
    }
    if (!libItems.length) {
      filterLibrary();
      // 诊断显形：显示后端 stderr 三态诊断（isdir / pdf_recursive）而非静默占位
      const diag = raw.stderr
        ? `<br><span class="muted">后端诊断：<br>${String(raw.stderr).replace(/</g, '&lt;')}</span>`
        : '';
      lib.innerHTML = `<div class="hero-p">「${esc(dir)}」暂无 PDF。<br><span class="muted">已启用递归扫描（子目录内 PDF 也会列出）。请检查目录权限，或重新选择曲库。${diag}</span></div>`;
      statText.textContent = '曲库为空：' + dir;
      return;
    }
    filterLibrary();
  } catch (e) {
    if (id !== libraryRequest || dir !== dirBox.textContent) return;
    lib.innerHTML = `<div class="hero-p">曲库读取失败（后端异常已显形）：<br>${esc(e && e.message ? e.message : e)}<br><span class="muted">目录：${esc(dir)}<br>若反复失败请截图本诊断回传。</span></div>`;
    statText.textContent = '曲库读取失败：' + (e && e.message ? e.message : e);
  }
}

$('libSort').addEventListener('change', () => { coverGrid.scrollTop = 0; filterLibrary(); });
$('libSearch').addEventListener('input', () => { $('libGrid').scrollTop = 0; filterLibrary(); });

// ============ 巡检 ============
let inspRows = [];
let inspDir = '';
let scanId = 0;
function invalidateInspection() {
  scanId++;
  inspDir = '';
  inspRows = [];
  inspSelected.clear();
  inspUpdated.clear();
  renderInspect();
  updateApplyButton();
}
let inspSelected = new Set();
let inspUpdated = new Set(); // 本次「联网补全专辑」实际新增的行索引 → 表格高亮反馈

// 专辑改动后按「曲名 - 歌手 - 专辑」规则实时重算建议名
function recalcSuggested(r) {
  const segs = [r.sug_title, r.sug_artist, r.sug_album].filter((s) => s && s.trim());
  r.suggested = segs.join('-') + '.pdf';
  r.needs_rename = !r.review_reason && r.suggested !== r.name;
}

// 专辑列内联编辑：双击进入输入框，回车/失焦提交并实时重算建议名
function startAlbumEdit(cell) {
  if (cell.querySelector('.album-input')) return; // 已在编辑中
  const idx = Number(cell.dataset.albumIdx);
  const r = inspRows[idx];
  if (!r || r.review_reason) return;
  cell.innerHTML = `<input class="album-input" maxlength="80" value="${esc(r.sug_album || '')}">`;
  const inp = cell.querySelector('.album-input');
  inp.dataset.idx = idx;
  inp.focus();
  inp.select();
  inp.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') { ev.preventDefault(); commitAlbumEdit(inp); }
    else if (ev.key === 'Escape') { ev.preventDefault(); renderInspect(); }
  });
  inp.addEventListener('blur', () => commitAlbumEdit(inp));
  inp.addEventListener('click', (ev) => ev.stopPropagation());
}

function commitAlbumEdit(inp) {
  if (!inp || inp._done) return;
  inp._done = true;
  const idx = Number(inp.dataset.idx);
  const r = inspRows[idx];
  const text = inp.value.replace(/\s+/g, ' ').trim();
  if (r && text !== (r.sug_album || '')) {
    r.sug_album = text;
    recalcSuggested(r);
    inspUpdated.delete(idx);
    inspSelected.delete(idx); // 清掉旧采纳态，避免带着旧名误改
    statText.textContent = '专辑已改「' + (text || '已清空') + '」→ 建议名已同步更新';
  }
  renderInspect();
}

// rel 可能含子目录前缀；改名必须保留原目录，否则会把文件挪到根目录
function renamePair(r) {
  if (!r || r.review_reason || !r.needs_rename || !r.suggested) return null;
  const rel = r.rel || r.name;
  if (!rel || r.suggested === rel) return null;
  const i = rel.lastIndexOf('/');
  const newRel = i >= 0 ? rel.slice(0, i + 1) + r.suggested : r.suggested;
  return { old: rel, new: newRel, root: r.root, key: r.key,
    fields: { title: r.sug_title || '', artist: r.sug_artist || '', album: r.sug_album || '' } };
}

function updateApplyButton() {
  const pairs = [];
  inspSelected.forEach((idx) => {
    const p = renamePair(inspRows[idx]);
    if (p) pairs.push(p);
  });
  $('applyCount').textContent = pairs.length;
  $('applyBtn').disabled = pairs.length === 0 || $('undoBtn').disabled;
}

function renderInspect() {
  const wrap = $('inspWrap');
  if (!inspRows.length) {
    wrap.innerHTML = '<div class="hero-p">点击「扫描曲库」开始巡检。</div>';
    return;
  }
  let html = '<div class="insp-head"><span>当前文件名</span><span>解析结果</span><span>建议新名</span><span>专辑（双击改）</span><span>采纳</span></div>';
  html += '<div class="insp-list">';
  inspRows.forEach((r, i) => {
    const checked = inspSelected.has(i) ? 'checked' : '';
    const curParts = [];
    if (r.cur_album) curParts.push('专·' + esc(r.cur_album));
    const cur = `<b>${esc(r.cur_title) || '?'}</b><br><span class="sub">${esc(r.cur_artist) || '未知歌手'}${curParts.length ? ' · ' + curParts.join(' · ') : ''}</span>`;
    const det = r.det_title
      ? '<span class="ok">页眉</span> ' + esc(r.det_title)
      : '<span class="muted">未识别到页眉</span>';
    const reason = r.review_reason ? '<span class="warn">' + esc(r.review_reason) + '</span>' : '';
    const albumInner = r.sug_album
      ? `<span class="theme-chip" title="来源：${r.meta_album ? 'PDF元数据' : (r.cur_album ? '文件名' : '识别')}">${esc(r.sug_album)}</span>${r.sug_category ? `<span class="cat-chip">${esc(r.sug_category)}</span>` : ''}`
      : '<span class="muted">未定</span>';
    const updTag = inspUpdated.has(i) ? '<span class="updated-tag" title="本次联网补全新增">新增</span>' : '';
    const album = r.review_reason ? albumInner : `${albumInner}${updTag}<span class="album-edit" title="双击修改专辑">✎</span>`;
    const rowClass = `${r.needs_rename ? 'needs' : 'ok'}${inspUpdated.has(i) ? ' updated' : ''}`;
    html += `
      <div class="insp-row ${rowClass}" data-idx="${i}">
        <div class="cell-name" title="${esc(r.name)}">${esc(r.name)}</div>
        <div class="cell-cur" title="${esc([r.cur_title, r.cur_artist, r.det_title, r.review_reason].filter(Boolean).join(' · '))}">${cur}<div>${det}</div>${reason}</div>
        <div class="cell-sug" title="${esc(r.suggested)}">${esc(r.suggested)}</div>
        <div class="cell-album" data-album-idx="${i}">${album}</div>
        <div class="cell-check"><input type="checkbox" ${checked} ${!r.needs_rename ? 'disabled' : ''}></div>
      </div>`;
  });
  html += '</div>';
  wrap.innerHTML = html;
  updateApplyButton();

  wrap.querySelectorAll('.insp-row input[type="checkbox"]').forEach((cb) => {
    cb.addEventListener('change', (ev) => {
      const idx = Number(ev.target.closest('.insp-row').dataset.idx);
      if (ev.target.checked) inspSelected.add(idx);
      else inspSelected.delete(idx);
      updateApplyButton();
    });
  });
}

// 专辑列双击编辑（委托到容器，仅绑定一次）
$('inspWrap').addEventListener('dblclick', (ev) => {
  const cell = ev.target.closest('.cell-album');
  if (cell) startAlbumEdit(cell);
});

async function loadInspect() {
  invalidateInspection();
  const id = scanId;
  const dir = inspDir = dirBox.textContent;
  const wrap = $('inspWrap');
  wrap.innerHTML = '<div class="hero-p">扫描中…</div>';
  inspSelected.clear();
  inspUpdated.clear();
  updateApplyButton();
  // 关键：让渲染循环先画「扫描中…」，避免长 await 期间假死
  await yieldToUI();
  try {
    const raw = await callInspectLibrary(dir);
    if (id !== scanId || dir !== dirBox.textContent) return;
    inspRows = raw.items;
    if (!inspRows.length && raw.stderr) {
      wrap.innerHTML = `<div class="hero-p">该目录无可巡检条目。<br><span class="muted">后端诊断：<br>${String(raw.stderr).replace(/</g, '&lt;')}</span></div>`;
      statText.textContent = '巡检为空：' + dirBox.textContent;
      return;
    }
    renderInspect();
    statText.textContent = `巡检完成：${inspRows.length} 份，待改名 ${inspRows.filter((r) => r.needs_rename).length} 份`;
  } catch (e) {
    if (id !== scanId) return;
    wrap.innerHTML = `<div class="hero-p">巡检失败：${esc(e && e.message ? e.message : e)}</div>`;
    statText.textContent = '巡检失败';
  }
}

$('scanBtn').addEventListener('click', loadInspect);

$('selAllBtn').addEventListener('click', () => {
  inspRows.forEach((r, i) => { if (r.needs_rename) inspSelected.add(i); });
  renderInspect();
  updateApplyButton();
});
$('selNoneBtn').addEventListener('click', () => {
  inspSelected.clear();
  renderInspect();
  updateApplyButton();
});

$('albumAllBtn').addEventListener('click', async () => {
  const id = scanId;
  // 保留原始行号，便于「本次新增」高亮
  const targets = inspRows.map((r, i) => ({ r, i })).filter((x) => !x.r.review_reason && x.r.sug_title && !x.r.sug_album);
  if (!targets.length) {
    statText.textContent = '没有待补全的空白专辑';
    return;
  }
  inspUpdated.clear();
  if (!confirm('将使用曲名和歌手向 iTunes 或维基百科查询空白专辑。继续吗？')) return;
  statText.textContent = `正在联网补全专辑（共 ${targets.length} 项，实时更新进度）…`;
  const total = targets.length;
  const BATCH = 30; // 收紧批大小，每批网络往返更短，UI 喘息更频繁（根治「多次未响应卡顿」）
  let changed = 0;
  let localHit = 0;
  for (let off = 0; off < total; off += BATCH) {
    const chunk = targets.slice(off, off + BATCH);
    const items = chunk.map((c) => ({ title: c.r.sug_title, artist: c.r.sug_artist || '' }));
    await yieldToUI();
    if (id !== scanId) return;
    const pct = Math.round((Math.min(off + BATCH, total) / total) * 100);
    statText.textContent = `正在联网补全专辑 ${Math.min(off + BATCH, total)}/${total}（${pct}%）…`;
    let r = null;
    try {
      r = await callAlbumTagBatch(items);
    } catch (e) {
      statText.textContent = '专辑服务失败（真实原因）：' + (e && e.message ? e.message : e);
      renderInspect();
      return;
    }
    await yieldToUI();
    if (id !== scanId) return;
    const tags = r ? r.tags : [];
    const backendStderr = r ? r.stderr || '' : '';
    if (!tags || !Array.isArray(tags)) {
      statText.textContent = '专辑服务暂不可用（网络与本地兜底均失败）' + (backendStderr ? ' stderr:' + backendStderr : '');
      renderInspect();
      return;
    }
    if (tags.length === 0) {
      statText.textContent = `⚠ 后端返回空数组（收到 items=${items.length} 条）。后端诊断：${backendStderr || '无'}`;
      renderInspect();
      return;
    }
    chunk.forEach((c, i) => {
      const tag = tags[i];
      if (tag && tag.album && !c.r.sug_album) {
        const prev = c.r.sug_album;
        c.r.sug_album = tag.album;
        if (tag.category && !c.r.sug_category) c.r.sug_category = tag.category;
        recalcSuggested(c.r);
        if (prev !== tag.album) inspUpdated.add(c.i); // 本行专辑本次新补到 → 高亮
        changed++;
        if (tag.source === 'local') localHit++;
      }
    });
  }
  renderInspect();
  const extra = localHit ? `（其中本地词库兜底 ${localHit} 项，未联网）` : '';
  statText.textContent = `专辑补全完成：${changed}/${total} 份更新专辑${extra}`;
});

let undoBatch = [];
$('undoBtn').onclick = async () => {
  if (!undoBatch.length || !confirm(`恢复上次改名的 ${undoBatch.length} 份文件名和原有曲名、歌手、专辑？已变化或重名的文件将跳过。`)) return;
  const id = scanId;
  const pending = undoBatch;
  $('undoBtn').disabled = $('applyBtn').disabled = true;
  try {
    const { results } = await callRenameItems(dirBox.textContent, pending);
    if (id !== scanId) return;
    undoBatch = pending.filter((_, i) => !results[i]?.ok);
    $('undoBtn').hidden = !undoBatch.length;
    const issues = results.filter(x => !x.ok || x.warning);
    if (issues.length) alert(issues.map(x => x.old + ' · ' + (x.error || x.warning)).join('\n'));
    THUMB_CACHE.clear();
    await loadInspect();
    statText.textContent = `已恢复 ${pending.length - undoBatch.length} 份，跳过 ${undoBatch.length} 份`;
  } catch (e) {
    if (id === scanId) statText.textContent = '恢复失败：' + e;
  } finally {
    $('undoBtn').disabled = false;
    updateApplyButton();
  }
};
$('applyBtn').addEventListener('click', async () => {
  const pairs = [];
  inspSelected.forEach((idx) => {
    const p = renamePair(inspRows[idx]);
    if (p) pairs.push(p);
  });
  if (!pairs.length || !inspDir || inspDir !== dirBox.textContent) return;
  const id = scanId;
  if (!confirm(`目录：${inspDir}\n确认重命名 ${pairs.length} 份 PDF？本次会话仅能撤销最近一批，切换目录后失效。\n\n${pairs.map(p => p.old + ' → ' + p.new).join('\n')}`)) return;

  $('undoBtn').disabled = $('applyBtn').disabled = true;
  statText.textContent = '正在重命名…';
  try {
    const res = await callRenameItems(inspDir, pairs);
    if (id !== scanId) return;
    const okCount = res.results.filter((x) => x.ok).length;
    const failCount = res.results.length - okCount;
    if (okCount) {
      undoBatch = res.results.filter(x => x.ok && x.undo).map(x => x.undo).reverse();
      $('undoBtn').hidden = !undoBatch.length;
      THUMB_CACHE.clear();
    }
    const issues = res.results.filter(x => !x.ok || x.warning);
    if (issues.length) alert(issues.map(x => x.old + ' · ' + (x.error || x.warning)).join('\n'));
    await loadInspect();
    statText.textContent = `重命名完成：成功 ${okCount}，失败 ${failCount}`;
  } catch (e) {
    if (id === scanId) statText.textContent = '重命名失败：' + e;
  } finally {
    $('undoBtn').disabled = false;
    updateApplyButton();
  }
});

// ===================== 运行环境体检（环境医生：自检 + 自助修复） =====================
// 设计意图：小白一条龙 —— 缺什么软件自己查出来，能补的当场补好
// （如插件装错位置就搬正），补不了的给下载入口，绝不让用户面对术语。

function envRowHtml(it) {
  const timing = it.id === 'ccmz_engine' && it.attempts
    ? ' · ' + it.attempts + ' 次检测，共 ' + (it.elapsed_ms / 1000).toFixed(1) + ' 秒' : '';
  const cls = it.status === 'ok' ? 'ok' : (it.status === 'warn' ? 'warn' : 'bad');
  let act = '';
  if (it.fixable) {
    act = `<button class="btn-ghost" data-envfix="${esc(it.id)}">${esc(it.fixLabel || '修复')}</button>`;
  } else if (it.installable) {
    // 主通道：软件自己下载并装好，用户只需在系统提示里点一次「是」
    act = `<button class="btn-gold" style="font-size:11px;padding:5px 12px;" data-envinstall="${esc(it.id)}">${esc(it.fixLabel || '帮我装好')}</button>`;
  } else if (it.url) {
    act = `<button class="btn-ghost" data-envurl="${esc(it.url)}">手动下载</button>`;
  }
  return `<div class="env-row">
      <span class="env-dot ${cls}"></span>
      <span class="env-name">${esc(it.name)}</span>
      <span class="env-note" title="${esc(it.detail + timing)}">${esc(it.detail + timing)}</span>
      <span class="env-act">${act}</span>
    </div>`;
}

// 自动安装期间轮询进度：下载 100+MB 必须让用户看到动静
let envTimer = null;
function envStopPoll() {
  if (envTimer) { clearInterval(envTimer); envTimer = null; }
}
function envStartPoll() {
  envStopPoll();
  envTimer = setInterval(async () => {
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const p = JSON.parse((await invoke('env_progress')) || '{}');
      if (!p || !p.msg) return;
      const pct = (p.stage === 'download' && typeof p.pct === 'number') ? ` ${p.pct}%` : '';
      const line = p.msg + pct;
      statText.textContent = line;
      const h = $('envGuideHint');
      if (h && !$('envOverlay').classList.contains('hidden')) h.textContent = line;
    } catch (e) { /* 轮询失败忽略 */ }
  }, 1000);
}

async function envAutoInstall(itemId) {
  const { invoke } = await import('@tauri-apps/api/core');
  const sub = $('envGuideSub');
  if (sub && !$('envOverlay').classList.contains('hidden')) {
    sub.textContent = '正在自动安装，请稍候……（中途若出现系统提示，请点「是」）';
  }
  statText.textContent = '正在准备…';
  envStartPoll();
  try {
    const r = JSON.parse((await invoke('env_autoinstall', { itemId })) || '{}');
    statText.textContent = r.message || (r.ok ? '已完成' : '未成功');
    if (sub && !$('envOverlay').classList.contains('hidden')) sub.textContent = r.message || '';
  } catch (e) {
    statText.textContent = '安装失败：' + e;
  }
  envStopPoll();
  await envCheck(false);
  if (envData && envData.ok) {
    // 装好了：引导层收工，给个明确的正反馈
    setTimeout(() => $('envOverlay').classList.add('hidden'), 900);
  }
}

let envData = null;

async function envCheck(showGuide) {
  const list = $('envList');
  if (list && IS_TAURI) list.innerHTML = '<div class="env-empty">正在验证本地导出和网页依赖，首次加载可能需要一些时间…</div>';
  if (!IS_TAURI) {
    if (list) list.innerHTML = '<div class="env-empty">浏览器预览模式不做环境检测</div>';
    return null;
  }
  const { invoke } = await import('@tauri-apps/api/core');
  try {
    envData = JSON.parse((await invoke('env_doctor')) || '{}');
  } catch (e) {
    envData = { ok: false, need: 0, items: [], error: String(e) };
  }
  const items = envData.items || [];
  if (list) {
    list.innerHTML = items.length ? items.map(envRowHtml).join('')
      : `<div class="env-empty">检测未返回数据${envData.error ? '：' + esc(envData.error) : ''}</div>`;
  }
  if (showGuide && (!items.length || !envData.ok)) {
    const issues = items.filter(i => i.status !== 'ok').map(i => i.code || i.id).sort().join(',');
    if (!items.length || localStorage.getItem('ss_env_checked') !== issues) renderEnvGuide();
    if (items.length) localStorage.setItem('ss_env_checked', issues);
  } else if (envData.ok) {
    localStorage.removeItem('ss_env_checked');
  }
  return envData;
}

function renderEnvGuide() {
  if (!envData?.items?.length) {
    $('envGuideSub').textContent = '环境检测未完成';
    $('envGuideList').textContent = envData?.error || '无法启动检测程序，请检查安装是否完整。';
    $('envGuideHint').textContent = '可在设置中重新检测。';
    $('envFixAll').style.display = 'none';
    $('envOverlay').classList.remove('hidden');
    return;
  }
  const need = (envData.items || []).filter((i) => i.status !== 'ok');
  $('envGuideSub').textContent = need.length
    ? `发现 ${need.length} 项需要检查。可以稍后在设置中处理。`
    : '一切正常，无需处理。';
  $('envGuideList').innerHTML = need.length ? need.map(envRowHtml).join('')
    : '<div class="env-empty">全部就绪 ✓</div>';
  const n = need.filter((i) => i.fixable || i.installable).length;
  $('envGuideHint').textContent = (need.length && !n)
    ? '这些项需要手动处理，详见「设置 → 运行环境」。'
    : '安装组件时，Windows 可能会请求管理员权限。';
  $('envFixAll').style.display = n ? '' : 'none';
  $('envOverlay').classList.remove('hidden');
}

async function envDoFix(itemId) {
  const { invoke } = await import('@tauri-apps/api/core');
  statText.textContent = '正在修复…';
  try {
    const r = JSON.parse((await invoke('env_fix', { itemId })) || '{}');
    statText.textContent = r.message || (r.ok ? '已修复' : '修复失败');
  } catch (e) {
    statText.textContent = '修复失败：' + e;
  }
  await envCheck(false);
}

if ($('envRecheck')) {
  $('envRecheck').onclick = async () => {
    statText.textContent = '正在检测环境…';
    const d = await envCheck(false);
    if (d) statText.textContent = d.ok ? '环境检测：全部就绪' : d.error || `环境检测：${d.need} 项待处理`;
  };
}
if ($('envLater')) $('envLater').onclick = () => $('envOverlay').classList.add('hidden');
if ($('envFixAll')) {
  $('envFixAll').onclick = async () => {
    const todo = (envData?.items || []).filter((i) => i.status !== 'ok');
    for (const it of todo) {
      if (it.fixable) await envDoFix(it.id);
      else if (it.installable) await envAutoInstall(it.id);
    }
    envStopPoll();
    await envCheck(false);
    $('envOverlay').classList.add('hidden');
  };
}

document.addEventListener('click', async (ev) => {
  const fx = ev.target.closest('[data-envfix]');
  if (fx) { await envDoFix(fx.dataset.envfix); return; }
  const ins = ev.target.closest('[data-envinstall]');
  if (ins) { await envAutoInstall(ins.dataset.envinstall); return; }
  const ur = ev.target.closest('[data-envurl]');
  if (ur && IS_TAURI) {
    const { invoke } = await import('@tauri-apps/api/core');
    const ok = await invoke('open_url', { url: ur.dataset.envurl });
    if (!ok) statText.textContent = '无法直接打开，请手动访问 musescore.org';
  }
});

// 首次启动静默自检：有问题才弹引导（结果记在本地，之后不再打扰）
if (IS_TAURI) directoryReady.then(() => {
  const check = () => setTimeout(() => { envCheck(true).catch(() => {}); }, 1500);
  if ($('setupOverlay').classList.contains('hidden')) check();
  else $('setupConfirm').addEventListener('click', check, { once: true });
}).catch(() => { statText.textContent = '请重新选择曲库，并在设置中检查运行环境'; });
