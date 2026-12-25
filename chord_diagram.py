# -*- coding: utf-8 -*-
"""酷狗「全曲和弦」指法图 → PDF 附件页（2026-12-05）

为什么需要这个模块
------------------
吉他与尤克里里两档在数据层是**同一份** `_1_` 弹唱谱（`noteArray` 恒空），
所以两档排出的 lead sheet 逐项一致（实测同为 90687 字节、104 小节、115 和弦、
355 歌词）。两档唯一的真实差异，在酷狗页面上就摆着：

    sheetType=1 → 「全曲和弦」是 6 弦吉他指法图
    sheetType=2 → 「全曲和弦」是 4 弦尤克里里指法图

页面把这 10 个指法图各做成一个 56x61 的**纯矢量 SVG**（竖线 = 弦、圆点 = 按弦、
叉 = 空弦不弹、数字 = 品位/横按）。抓 outerHTML 即可无损复用 —— 这是官方编配，
不是我们按 CAGED 推的猜测。

于是：吉他档附 6 弦指法表，尤克里里档附 4 弦指法表，两档产物才真正不同。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request

# 抓取脚本：返回指法图 SVG 原文 + 谱头参数（乐器/调式/变调夹/原调/节拍/BPM）
_JS = r"""
(function(){
  var out={chords:[], text:'', title:'', singer:''};
  var all=document.querySelectorAll('svg');
  for(var i=0;i<all.length;i++){
    var s=all[i], r=s.getBoundingClientRect();
    if(r.width>38 && r.width<95 && r.height>42 && r.height<95 && r.y<340){
      var t=s.querySelector('text');
      var lb=t?(t.textContent||'').trim():'';
      if(!lb) continue;
      out.chords.push({label:lb, html:s.outerHTML});
    }
  }
  out.text=(document.body.innerText||'').replace(/\u00a0/g,' ').slice(0,4000);
  return JSON.stringify(out);
})()
"""


def _launch(edge: str, url: str, user_agent: str, port_base: int):
    """起无头 Edge 并返回 (child, ws, cleanup)。CDP 就绪后返回。"""
    port = port_base + (os.getpid() % 300)
    profile = tempfile.mkdtemp(prefix='kg_diag_')
    args = [edge, '--headless=new', '--disable-gpu', '--no-sandbox',
            '--disable-dev-shm-usage', '--no-proxy-server', '--no-first-run',
            '--no-default-browser-check', '--remote-allow-origins=*',
            f'--user-agent={user_agent}', '--window-size=900,1600',
            f'--remote-debugging-port={port}', f'--user-data-dir={profile}', url]
    child = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def cleanup(ws=None):
        if ws:
            try:
                ws.close()
            except Exception:
                pass
        try:
            child.terminate()
            child.wait(timeout=6)
        except Exception:
            try:
                child.kill()
            except Exception:
                pass
        shutil.rmtree(profile, ignore_errors=True)

    return child, port, cleanup


def fetch_diagrams(url: str, find_edge, cdp_ws_cls, user_agent: str,
                   sheet_type: str = '', wait: int = 26) -> dict:
    """打开曲谱页面，抓「全曲和弦」指法图与谱头参数。

    返回 {chords:[{label,html}], meta:{instrument,key,capo,original,bpm,beats}}
    失败返回空 dict（调用方跳过附件页，绝不阻塞出谱）。

    ⚠️ 乐器名不能靠「文本里出现过尤克里里」判断 —— 页面顶部导航固定写着
    「海量吉他谱 钢琴 尤克里里 简谱」，会给吉他档误判成尤克里里（实测踩坑）。
    故优先用 `乐器` 标签前的那个词，其次用调用方已知的 sheet_type 兜底。
    """
    edge = find_edge() if callable(find_edge) else ''
    if not edge:
        return {}
    child, port, cleanup = _launch(edge, url, user_agent, 54600)
    ws = None
    try:
        target = None
        for _ in range(60):
            time.sleep(0.5)
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list', timeout=2) as r:
                    lst = json.loads(r.read().decode('utf-8', 'ignore'))
            except Exception:
                continue
            pages = [t for t in lst if t.get('type') == 'page' and t.get('webSocketDebuggerUrl')]
            if pages:
                target = pages[0]
                break
        if not target:
            print('[和弦图] CDP 未就绪，跳过指法表')
            return {}
        ws = cdp_ws_cls(target['webSocketDebuggerUrl'], timeout=90)
        ws.call('Page.enable')
        data = None
        for _ in range(max(1, wait)):
            time.sleep(1)
            try:
                res = ws.call('Runtime.evaluate', {'expression': _JS, 'returnByValue': True})
                val = (res.get('result') or {}).get('value') or ''
            except Exception:
                continue
            if not val:
                continue
            try:
                data = json.loads(val)
            except Exception:
                continue
            if data.get('chords'):
                break
        if not data or not data.get('chords'):
            print('[和弦图] 页面未给出指法图，跳过')
            return {}
        meta = parse_meta(data.get('text') or '')
        if not meta.get('instrument'):
            meta['instrument'] = '尤克里里' if str(sheet_type) == '2' else '吉他'
        return {'chords': data['chords'], 'meta': meta}
    except Exception as e:
        print(f'[和弦图] 抓取失败：{str(e)[:100]}')
        return {}
    finally:
        cleanup(ws)


_NOTE_FIFTHS = {'C': 0, 'G': 1, 'D': 2, 'A': 3, 'E': 4, 'B': 5,
                'F': -1, 'Bb': -2, 'Eb': -3, 'Ab': -4, 'Db': -5, 'Gb': -6}


def parse_meta(text: str) -> dict:
    """从页面 innerText 里抠谱头参数。"""
    meta = {'instrument': '', 'key': '', 'capo': '', 'original': '',
            'bpm': '', 'beats': ''}
    t = text or ''
    # 乐器：只认紧贴「乐器」标签的那一个词（避开顶部导航的品牌文案）
    m = re.search(r'(吉他|尤克里里|钢琴|简谱)\s*\n+\s*乐器', t)
    if m:
        meta['instrument'] = m.group(1)
    m = re.search(r'\b([A-G][b#]?)调', t)
    if m:
        meta['key'] = m.group(1)
    m = re.search(r'变调夹[:：]\s*(\d+)\s*品', t)
    if m:
        meta['capo'] = m.group(1)
    m = re.search(r'原调[:：]\s*([A-G][b#]?)', t)
    if m:
        meta['original'] = m.group(1)
    m = re.search(r'节拍[:：]\s*(\d+/\d+)', t)
    if m:
        meta['beats'] = m.group(1)
    nums = re.findall(r'\b(\d{2,3})\b', t[:400])
    if nums:
        meta['bpm'] = nums[0]
    return meta


_CSS = """
@page { size: A4 portrait; margin: 14mm 12mm; }
* { box-sizing: border-box; }
body { margin:0; font-family: "Noto Sans SC","Microsoft YaHei","PingFang SC",sans-serif;
       color:#111; background:#fff; }
h1 { font-size: 20pt; text-align:center; margin:0 0 2mm; font-weight:600; letter-spacing:1px; }
.sub { text-align:center; font-size:10pt; color:#555; margin-bottom:1.5mm; }
.meta { text-align:center; font-size:9.5pt; color:#333; margin-bottom:5mm;
        border-bottom:0.6pt solid #d8d8d8; padding-bottom:3mm; }
.meta span { margin:0 3mm; }
.sec { font-size:11pt; font-weight:600; margin:0 0 3mm; color:#2b3a67; }
.grid { display:flex; flex-wrap:wrap; gap:4mm 4mm; }
.cell { width:34mm; text-align:center; page-break-inside:avoid; }
.cell svg { width:100%; height:auto; }
.note { margin-top:6mm; font-size:8.5pt; color:#777; line-height:1.5;
        border-top:0.5pt dashed #ddd; padding-top:3mm; }
"""


def _chord_key(name):
    name = name.strip().replace('♯', '#').replace('♭', 'b')
    return re.sub(r':(maj|min)?', lambda m: 'm' if m[1] == 'min' else
                  ('maj' if m[1] == 'maj' and m.end() < len(name) else ''), name)


def _grid_svg(raw, label, strings):
    """Only accept a labelled, static grid with the expected number of strings."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(raw)
    for el in root.iter():
        el.tag = el.tag.removeprefix('{http://www.w3.org/2000/svg}')
        if el.tag not in {'svg', 'circle', 'path', 'line', 'rect', 'text', 'g', 'tspan'}:
            raise ValueError('未知指法图元素')
        for key in list(el.attrib):
            if key not in {'x','y','x1','y1','x2','y2','width','height','viewBox','d','cx','cy',
                           'r','rx','ry','transform','font-family','font-size','font-weight',
                           'stroke-width','text-anchor','stroke','fill','stroke-linecap','opacity'}:
                del el.attrib[key]
            elif 'url' in el.attrib[key].lower() or '\\' in el.attrib[key]:
                raise ValueError('指法图引用外部资源')
    if root.tag != 'svg' or not label or root.find('rect') is None:
        raise ValueError('缺少指法图边框')
    if label not in {''.join(t.itertext()).strip() for t in root.iter('text')}:
        raise ValueError('和弦名不一致')
    # The source uses a rectangle for the outside strings + path segments inside.
    for path in root.iter('path'):
        segments = re.findall(r'M\s*([\d.]+)[,\s]+([\d.]+)\s*L\s*([\d.]+)[,\s]+([\d.]+)', path.get('d', ''))
        vertical = {float(x) for x,y,u,v in segments if float(x)==float(u) and float(y)!=float(v)}
        if len(vertical) + 2 == strings:
            if 'viewBox' not in root.attrib:
                w, h = float(root.get('width', 0)), float(root.get('height', 0))
                if not (0 < w < 1000 and 0 < h < 1000):
                    raise ValueError('指法图尺寸无效')
                root.set('viewBox', f'0 0 {w} {h}')
            return ET.tostring(root, encoding='unicode')
    raise ValueError('指法图弦数不符')


def validate_table(table, strings, required=()):
    instrument = '尤克里里' if strings == 4 else '吉他'
    if (table.get('meta') or {}).get('instrument') not in ('', None, instrument):
        return False
    try:
        names = set()
        for item in table.get('chords') or []:
            label = item['label'].strip()
            _grid_svg(item['html'], label, strings)
            names.add(_chord_key(label))
        return bool(names) and all(_chord_key(ch) in names for ch in required)
    except (KeyError, TypeError, ValueError, AttributeError, SyntaxError):
        return False


def build_html(chords: list, title: str, subtitle: str, meta: dict) -> str:
    """指法表页 HTML。chords = [{label, html}]，html 为酷狗原始 SVG 源。"""
    inst = meta.get('instrument') or ''
    strings = '4' if inst == '尤克里里' else '6'
    parts = []
    for c in chords:
        svg = _grid_svg(c['html'], c['label'].strip(), int(strings))
        parts.append(f'<div class="cell">{svg}</div>')
    bits = []
    if inst:
        bits.append(f'<span>{_esc(inst)}谱</span>')
    if meta.get('key'):
        bits.append(f'<span>{_esc(meta["key"])}调</span>')
    if meta.get('capo'):
        bits.append(f'<span>变调夹 {_esc(meta["capo"])} 品</span>')
    if meta.get('original'):
        bits.append(f'<span>原调 {_esc(meta["original"])}</span>')
    if meta.get('beats'):
        bits.append(f'<span>{_esc(meta["beats"])}</span>')
    if meta.get('bpm'):
        bits.append(f'<span>♩={_esc(meta["bpm"])}</span>')

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>{_CSS}</style></head>
<body>
  <h1>{_esc(title)}</h1>
  <div class="sub">{_esc(subtitle)}</div>
  <div class="meta">{''.join(bits) or '&nbsp;'}</div>
  <div class="sec">全曲和弦指法（{strings} 弦 · {len(chords)} 个）</div>
  <div class="grid">{''.join(parts)}</div>
  <div class="note">
    指法图取自酷狗曲谱页面「全曲和弦」原始矢量图元，为标准调弦按法：
    {'标准尤克里里定弦 GCEA' if strings == '4' else '标准吉他定弦 EADGBE'}。
    本附件不表示原曲的具体演奏把位。
  </div>
</body></html>"""


def _esc(s) -> str:
    return (str(s or '').replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


def render_diagram_pdf(chords: list, title: str, subtitle: str, meta: dict,
                       out_pdf: str, find_edge, cdp_ws_cls) -> bool:
    """指法表 → PDF（复用 jianpu_render 的无头 Edge 打印链路）。"""
    import jianpu_render as _jp
    html = build_html(chords, title, subtitle, meta)
    tmpdir = tempfile.mkdtemp(prefix='kg_diagpdf_')
    try:
        hp = os.path.join(tmpdir, 'chords.html')
        with open(hp, 'w', encoding='utf-8', newline='') as f:
            f.write(html)
        if not _jp.html_to_pdf(hp, out_pdf, find_edge, cdp_ws_cls):
            return False
        import fitz
        with fitz.open(out_pdf) as doc:
            text = ''.join(''.join(p.get_text().split()) for p in doc)
            tuning = 'GCEA' if meta.get('instrument') == '尤克里里' else 'EADGBE'
            return (tuning in text and all(c['label'].strip() in text for c in chords)
                    and any(p.get_drawings() for p in doc))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def merge_pdf_front(main_pdf: str, extra_pdf: str, out_pdf: str) -> bool:
    """把 extra_pdf 插到 main_pdf 末尾（返回合并后路径）。fitz 缺失时返回 False。"""
    try:
        import fitz
    except Exception:
        print('[和弦图] 未安装 PyMuPDF，指法表不合并')
        return False
    try:
        with fitz.open(main_pdf) as a, fitz.open(extra_pdf) as b:
            if a.is_repaired or b.is_repaired or not len(a) or not len(b):
                return False
            expected = len(a) + len(b)
            a.insert_pdf(b)
            a.save(out_pdf, garbage=3, deflate=True)
        with fitz.open(out_pdf) as result:
            return not result.is_repaired and len(result) == expected
    except Exception as e:
        print(f'[和弦图] 合并失败：{str(e)[:100]}')
        return False
