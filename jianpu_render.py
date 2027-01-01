#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MusicXML → 数字简谱（Numbered Musical Notation）渲染器。

为什么需要这个模块
------------------
酷狗的「简谱」资源（`_7_*`）其实不是数字简谱：数据层是 `osmdScoreType="functional"`
的五线谱 MusicXML（`work-title` 直写 "Piano Function Score (Simplified)"，双谱表 G2+F4，
零 `unpitched`、零数字谱标记）。交给 MuseScore 排版只会得到五线谱，
所以「选简谱出简谱」这件事无法靠换参数实现，只能自己从五线谱数据翻译成简谱。

实现要点（中国标准简谱记法）
--------------------------
· 首调唱名 1-7，调号由 `<fifths>` 推出（如 fifths=2 → 1=D）
· 时值：四分未修饰；二分右侧加一条横线；全音符右侧加三条；
        八分下加一横、十六分下加两横；附点写在数字右侧
· 八度：高八度在数字上方加点，低八度在下方加点（几个八度几个点）
· 休止符记 0；延音线保留起止位置，不跨小节合并
· 变音记号（# / b）写在数字左上
· 歌词按音符对齐排在下方，段落标记（前奏/副歌A…）标在小节起始

渲染路径
--------
生成 HTML（CSS 精确控制减时线 / 八度点 / 附点位置）→ 复用管线已有的无头 Edge
CDP `Page.printToPDF` 输出矢量 PDF。不引入任何新依赖。
"""

from __future__ import annotations

import os
import re
import json
import time
import base64
import shutil
import tempfile
import subprocess

# ---------------------------------------------------------------------------
# 乐理常量
# ---------------------------------------------------------------------------

_SEMI = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}

# fifths → 大调主音 pitch class（-7=Cb … 0=C … 7=C#）
_FIFTHS_TONIC = {
    -7: 11, -6: 6, -5: 10, -4: 3, -3: 8, -2: 1, -1: 5,
    0: 0, 1: 7, 2: 2, 3: 9, 4: 4, 5: 11, 6: 6, 7: 1,
}

# fifths → 简谱调号字符串（1=X）
_FIFTHS_NAME = {
    -7: 'bC', -6: 'bG', -5: 'bD', -4: 'bA', -3: 'bE', -2: 'bB', -1: 'F',
    0: 'C', 1: 'G', 2: 'D', 3: 'A', 4: 'E', 5: 'B', 6: '#F', 7: '#C',
}

# 相对主音的半音数 → (级数, 默认变音)。自然音阶优先，调外音再按 alter 方向定 #/b
_PC_NATURAL = {0: (1, ''), 2: (2, ''), 4: (3, ''), 5: (4, ''),
               7: (5, ''), 9: (6, ''), 11: (7, '')}
_PC_ALTERED = {1: (1, '#'), 3: (2, '#'), 6: (4, '#'), 8: (5, '#'), 10: (7, 'b')}
_PC_ALTERED_FLAT = {1: (2, 'b'), 3: (3, 'b'), 6: (5, 'b'), 8: (6, 'b'), 10: (7, 'b')}

# <type> → 以四分音符为 1 的拍数
_TYPE_BEATS = {
    'breve': 8.0, 'whole': 4.0, 'half': 2.0, 'quarter': 1.0,
    'eighth': 0.5, '16th': 0.25, '32nd': 0.125, '64th': 0.0625,
}

_EPS = 1e-6


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _esc(s: str) -> str:
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def strip_lyric_prefix(s: str) -> str:
    """剥离酷狗歌词里的段落前缀：`s1:曾` → `曾`。"""
    if not s:
        return ''
    return re.sub(r'^s\d+:\s*', '', s).strip()


def fifths_to_key_name(fifths: int) -> str:
    return _FIFTHS_NAME.get(int(fifths), 'C')


# ---------------------------------------------------------------------------
# 时值 → 简谱记法
# ---------------------------------------------------------------------------

def beats_to_jp(beats: float):
    """拍数 → (右侧横线数, 下方减时线数, 附点数)。

    标准简谱：右侧每条短横线延长一个四分音符时值；
    下方横线数表示减时（1 条=八分，2 条=十六分，3 条=三十二分）。
    """
    b = round(float(beats), 4)
    if b <= 0:
        return (0, 0, 0)

    if b >= 2 and abs(b - round(b)) < _EPS:
        return (int(round(b)) - 1, 0, 0)
    for under in range(5):
        for dots in (0, 1, 2):
            if abs(b - (2 - 2 ** -dots) / (2 ** under)) < 0.00006:
                return (0, under, dots)
    # 非常规时值：按最接近的、能用「右侧横线 + 减时线」表达的写法降级
    if b > 4:
        return (int(b) - 1, 0, 0)
    if b > 2:
        return (1, 0, 1)
    if b > 1:
        return (0, 0, 1)
    if b > 0.5:
        return (0, 1, 1)
    if b > 0.25:
        return (0, 2, 1)
    return (0, 3, 0)


# ---------------------------------------------------------------------------
# 音高 → 简谱级数
# ---------------------------------------------------------------------------

def pitch_to_degree(step: str, alter: float, octave: int, fifths: int):
    """绝对音高 → (级数 1-7, 变音记号 '', 八度偏移 int)。

    八度偏移以「主音落在 MIDI 60-71 区间」的那个 do 为 0 基准。
    """
    # Derive the degree from the written letter before comparing semitones.
    # This keeps e.g. a lowered second distinct from a raised first.
    letters = 'CDEFGAB'
    tonic = fifths_to_key_name(fifths)[-1]
    tonic_pc = _FIFTHS_TONIC[int(fifths)]
    tonic_octave = 5 if fifths == -7 else 4  # C-flat 5 sounds as B4.
    written = 7 * (octave - tonic_octave) + letters.index(step.upper()) - letters.index(tonic)
    shift, degree = divmod(written, 7)
    relative = 12 * (octave - 4) + _SEMI[step.upper()] + alter - tonic_pc
    delta = relative - (12 * shift + _SEMI[letters[degree]])
    accidental = {-2: '♭♭', -1: 'b', 0: '', 1: '#', 2: '♯♯'}.get(delta)
    if accidental is None:
        raise ValueError('变音超出简谱可准确表示的范围，请用五线谱核对。')
    return degree + 1, accidental, shift


# ---------------------------------------------------------------------------
# MusicXML 解析
# ---------------------------------------------------------------------------

def _first_part(body: str) -> str:
    """取第一个 <part> 内部（简谱只排主旋律，伴奏声部不参与）。"""
    m = re.search(r'<part\s+id="[^"]*"\s*>(.*?)</part>', body, re.S)
    return m.group(1) if m else body


def _measure_blocks(part_xml: str):
    """按出现顺序返回 [(number, inner_xml), ...]。"""
    return re.findall(r'<measure\b[^>]*number="([^"]*)"[^>]*>(.*?)</measure>',
                      part_xml, re.S)


def _split_measures(part_xml: str):
    """无 number 属性的兜底切分。"""
    out = []
    for i, m in enumerate(re.finditer(r'<measure\b[^>]*>(.*?)</measure>', part_xml, re.S)):
        out.append((str(i + 1), m.group(1)))
    return out


def _duration_marks(value):
    """Exact quarter-note units. Avoid silently rounding unsupported durations."""
    if value <= 0 or value > 64:
        raise ValueError('简谱时值超出可排版范围')
    marks = beats_to_jp(value)
    right, under, dots = marks
    if abs((1 + right) * (2 - 2 ** -dots) / 2 ** under - value) > 0.0001:
        raise ValueError('简谱遇到无法准确表示的时值，请使用五线谱核对。')
    return marks


def _timed_cells(note):
    """Split unusual sustained durations without losing the second half of a tie."""
    value = note['beats']
    written = note.get('written', value)
    try:
        marks = _duration_marks(written)
    except ValueError:
        if note.get('tuplet') or value <= 0 or value > 64 or abs(value*16-round(value*16)) > 0.001:
            raise
        split = int(value) if value >= 1 else 2 ** (int((value * 16)).bit_length() - 1) / 16
        if split <= 0 or split >= value:
            raise
        first = dict(note, beats=split, written=split, tie_start=not note['is_rest'])
        second = dict(note, beats=value-split, written=value-split, lyric='', verses={}, tie_stop=not note['is_rest'])
        return _timed_cells(first) + _timed_cells(second)
    return [dict(note, right=marks[0], under=marks[1], dots=marks[2])]


def _voice_cells(entries, number):
    """Retain each independent timeline and its exact onset, including gaps."""
    from fractions import Fraction
    cells, end = [], Fraction()
    for start, span, note in entries:
        if start < end or span <= 0:
            raise ValueError(f'第 {number} 小节同声部事件重叠或时值无效，请核对五线谱。')
        if start > end:
            cells.extend(_timed_cells(dict(is_rest=True, beats=float(start-end), lyric='')))
        cells.extend(_timed_cells(note))
        end = start + span
    cursor = 0.0
    for cell in cells:
        cell['onset'] = round(cursor, 8)
        cursor += cell['beats']
    return cells, end


def _annotate_voice(cells, warnings, verse_keys=None):
    """Keep the same lyric row for each verse and label complete tuplets just once."""
    keys = verse_keys or {key for n in cells for key in n.get('verses', {})}
    order = sorted(keys, key=lambda key: (not key.isdecimal(), int(key) if key.isdecimal() else key))
    for n in cells:
        if order:
            n['lyric_rows'] = [n.get('verses', {}).get(key, '') for key in order]
    i = 0
    while i < len(cells):
        n = cells[i]
        count = n.get('tuplet', 0)
        if not count:
            i += 1
            continue
        group = cells[i:i+count]
        if len(group) == count and all(
                x.get('tuplet') == count and x.get('normal') == n.get('normal')
                and x.get('written') == n.get('written')
                and (j == 0 or 'start' not in x.get('boundaries', ()))
                and (j == count - 1 or 'stop' not in x.get('boundaries', ()))
                for j, x in enumerate(group)):
            for index, cell in enumerate(group):
                cell['tuplet_position'] = index
            i += count
        else:
            warnings.add('不完整或混合时值连音组已逐音标注，请对照原谱')
            i += 1


def _cell_width(n):
    pitches = [n, *n.get('stack', [])]
    return max(19 + 13*p.get('right', 0) + 6*len(p.get('acc', '')) +
               4*p.get('dots', 0) + 4*bool(p.get('tuplet')) for p in pitches)


def _aligned_measure(measure):
    """Lay out voices on shared onset columns, without respacing each row separately."""
    lanes = measure.get('voices') or {measure.get('voice', '1'): measure['notes']}
    if len(lanes) == 1 and not any(n.get('stack') for n in measure['notes']):
        return None
    if len(lanes) > 6:
        raise ValueError(f"第 {measure['number']} 小节含超过六个独立声部，请使用钢琴大谱表。")
    times = sorted({n['onset'] for notes in lanes.values() for n in notes})
    widths = {t: 20 for t in times}
    for notes in lanes.values():
        for n in notes:
            widths[n['onset']] = max(widths[n['onset']], _cell_width(n))
    if sum(widths.values()) > 595:
        raise ValueError(f"第 {measure['number']} 小节多声部过密，无法清晰对齐，请使用五线谱。")
    end = max(round(n['onset'] + n['beats'], 8) for notes in lanes.values() for n in notes)
    cols = ' '.join(f'minmax({widths[t]}px,{max(0.1, (u-t)**0.5):.4f}fr)'
                    for t, u in zip(times, times[1:]+[end]))
    rows = []
    for voice, notes in lanes.items():
        cells = []
        for n in notes:
            col = times.index(n['onset']) + 1
            pitches = list(reversed(n.get('stack', []))) + [n]
            content = ''.join(_note_html(p) for p in pitches)
            cells.append(f'<div class="onset" style="grid-column:{col}">{content}</div>')
        rows.append(f'<div class="voice-row"><span class="voice-label">{_esc(str(voice))}</span>'
                    f'<div class="voice-grid" style="grid-template-columns:{cols}">{"".join(cells)}</div></div>')
    return '<div class="voices">' + ''.join(rows) + '</div>'


def parse_musicxml(xml: str) -> dict:
    """Read all voices on the upper staff of the first part, in quarter-note units."""
    import xml.etree.ElementTree as ET
    from fractions import Fraction
    root = ET.fromstring(xml)
    for element in root.iter():
        element.tag = element.tag.split('}')[-1]
    part = root.find('part')
    if part is None:
        part = root
    title = root.findtext('work/work-title', '').strip()
    tempo = re.search(r'\d+(?:\.\d+)?', part.findtext('.//per-minute', ''))
    bpm = float(tempo[0]) if tempo else 0.0
    fifths, beats, unit, divisions = 0, 4, 4, 1
    measures, bad = [], []
    warnings = set()
    previous = None
    for index, measure in enumerate(part.findall('measure')):
        number = measure.get('number') or str(index + 1)
        cursor = Fraction()
        voices = {}
        chord_base = None
        for item in measure:
            if item.tag == 'attributes':
                if cursor and (item.find('key') is not None or item.find('time') is not None):
                    raise ValueError(f'第 {number} 小节在小节内变调或变拍，请用五线谱核对。')
                divisions = int(item.findtext('divisions', str(divisions)))
                fifths = int(item.findtext('key/fifths', str(fifths)))
                beats = int(item.findtext('time/beats', str(beats)))
                unit = int(item.findtext('time/beat-type', str(unit)))
                if min(divisions, unit, beats) <= 0 or fifths not in _FIFTHS_NAME:
                    raise ValueError(f'第 {number} 小节调号、拍号或时值单位不支持')
                continue
            if item.tag in ('forward', 'backup'):
                chord_base = None
                span = Fraction(item.findtext('duration', '0')) / divisions
                cursor += span if item.tag == 'forward' else -span
                if cursor < 0:
                    raise ValueError(f'第 {number} 小节声部时间位置无效')
                continue
            if item.tag != 'note':
                continue
            if item.find('grace') is not None:
                chord_base = None
                warnings.add('略过装饰音')
                continue
            actual = int(item.findtext('time-modification/actual-notes', '1'))
            normal = int(item.findtext('time-modification/normal-notes', '1'))
            if not 0 < actual <= 32 or not 0 < normal <= 32:
                raise ValueError(f'第 {number} 小节连音比例无效')
            duration = item.findtext('duration')
            if duration is not None:
                span = Fraction(duration) / divisions
            elif item.find('rest') is not None and item.find('type') is None:
                span = Fraction(4 * beats, unit)
            else:
                base = _TYPE_BEATS.get(item.findtext('type', 'quarter'))
                if not base:
                    raise ValueError(f'第 {number} 小节音符类型不支持')
                span = Fraction(base) * (2 - Fraction(1, 2**len(item.findall('dot')))) * normal / actual
            stacked = item.find('chord') is not None
            if not stacked:
                chord_base = None
            staff = item.findtext('staff', '1').strip()
            voice = item.findtext('voice', chord_base[0] if chord_base else '1').strip()
            start = cursor
            if not stacked:
                cursor += span
            if staff != '1':
                continue
            rest = item.find('rest') is not None
            if rest:
                pitch = (0, '', 0)
            else:
                step = item.findtext('pitch/step', '').strip()
                alter = float(item.findtext('pitch/alter', '0'))
                if step not in _SEMI or not alter.is_integer():
                    raise ValueError(f'第 {number} 小节含非标准音高，请使用五线谱。')
                pitch = pitch_to_degree(step, alter, int(item.findtext('pitch/octave')), fifths)
            ties = {t.get('type') for t in item.findall('tie') + item.findall('notations/tied')}
            verses = {}
            for idx, verse in enumerate(item.findall('lyric'), 1):
                value = strip_lyric_prefix(''.join(t.text or '' for t in verse.findall('text')))
                if value:
                    key = verse.get('number') or str(idx)
                    verses[key] = verses.get(key, '') + value
            lyric = next(iter(verses.values()), '')
            note = dict(deg=pitch[0], acc=pitch[1], oct=pitch[2], is_rest=rest,
                        beats=float(span), written=float(span * actual / normal),
                        tuplet=actual if actual != normal else 0,
                        tie_start=bool(ties & {'start','continue'}), tie_stop=bool(ties & {'stop','continue'}),
                        boundaries=[t.get('type') for t in item.findall('notations/tuplet')],
                        lyric=lyric, verses=verses, normal=normal)
            if stacked:
                if not chord_base or chord_base[0] != voice or chord_base[1] != span or rest or chord_base[2]['is_rest']:
                    raise ValueError(f'第 {number} 小节的叠音跨声部或时值不一致，请使用五线谱。')
                cells = _timed_cells(note)
                if len(cells) != 1 or len(_timed_cells(chord_base[2])) != 1:
                    raise ValueError(f'第 {number} 小节叠音需要拆分，请使用五线谱。')
                chord_base[2]['boundaries'].extend(note['boundaries'])
                chord_base[2].setdefault('stack', []).append(cells[0])
                continue
            chord_base = (voice, span, note)
            voices.setdefault(voice, []).append((start, span, note))

        if not voices:
            raise ValueError(f'第 {number} 小节没有可排版的上方谱表，请核对来源。')
        expected = Fraction(4 * beats, unit)
        order = sorted(voices, key=lambda v: (not v.isdecimal(), int(v) if v.isdecimal() else v))
        lanes, lengths = {}, []
        for v in order:
            lanes[v], length = _voice_cells(voices[v], number)
            lengths.append(length)
        pitched = [v for v in order if any(not n['is_rest'] for n in lanes[v])]
        voice = next(iter(pitched or order))
        notes = lanes[voice]
        if len(voices) > 1:
            warnings.add('多声部已按声部分行，请核对声部与歌词')
        end = max(lengths)
        if end != expected and not (end < expected and (index == 0 or measure.get('implicit') == 'yes')):
            bad.append((number, float(end), sum(map(len, lanes.values()))))
        changes = []
        if previous:
            if previous[0] != fifths:
                changes.append('1=' + fifths_to_key_name(fifths))
            if previous[1:] != (beats, unit):
                changes.append(f'{beats}/{unit}')
        previous = (fifths, beats, unit)
        measures.append(dict(number=number, notes=notes, voices=lanes, fifths=fifths, beats=beats, beat_type=unit,
                             change=' · '.join(changes), expected=float(expected), voice=voice,
                             rehearsal=measure.findtext('.//rehearsal', '').strip()))
    # A verse can be silent for an entire measure. Keep its slot in that voice.
    verse_keys = {}
    for bar in measures:
        for v, cells in bar['voices'].items():
            for n in cells:
                verse_keys.setdefault(v, set()).update(n.get('verses', {}))
    for bar in measures:
        for v, cells in bar['voices'].items():
            _annotate_voice(cells, warnings, verse_keys.get(v))
    first = measures[0] if measures else dict(fifths=0, beats=4, beat_type=4)
    if bad:
        warnings.add('请复核小节时值 ' + '、'.join(n for n, _, _ in bad[:6]))
    if warnings:
        print('[warning] notation_review · ' + ' · '.join(sorted(warnings)))
    return dict(beat_anomalies=bad, key_fifths=first['fifths'], key_name=fifths_to_key_name(first['fifths']),
                beats=first['beats'], beat_type=first['beat_type'], bpm=bpm, title=title,
                measures=measures, warnings=sorted(warnings))


# ---------------------------------------------------------------------------
# HTML 渲染
# ---------------------------------------------------------------------------

_CSS = """
@page { size: A4; margin: 14mm 12mm 12mm 12mm; }
* { box-sizing: border-box; }
body {
  font-family: "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", sans-serif;
  color: #111; margin: 0;
}
.hd { text-align: center; margin-bottom: 10px; }
.hd .t  { font-size: 19px; font-weight: 700; letter-spacing: 1px; }
.hd .st { font-size: 11px; color: #444; margin-top: 4px; }
.hd .st b { font-weight: 700; color: #111; }

.sys { margin-bottom: 15px; page-break-inside: avoid; }
.seg { font-size: 10.5px; color: #333; margin: 0 0 3px 2px;
       border-left: 3px solid #999; padding-left: 6px; }

/* 一行 = 若干小节横向平分整行宽度 */
.bar { display: flex; align-items: flex-start; width: 100%;
       margin-bottom: 10px; page-break-inside: avoid; }
.bar .no { flex: 0 0 20px; font-size: 9px; color: #888; padding-top: 13px;
           text-align: right; padding-right: 4px; }

/* 单小节：撑满分配给它的宽度，内部音符按拍数比例分配 */
.meas { flex: 1 1 0; display: flex; align-items: flex-start;
        border-left: 1.6px solid #111; padding-left: 4px;
        margin-right: 14px; min-width: 0; }
.meas.last { border-right: 1.6px solid #111; padding-right: 4px; }

.cell { position: relative; display: flex; flex-direction: column;
        align-items: center; justify-content: flex-start;
        min-width: 15px; padding: 0 1px; }
.cell .top { height: 9px; }      /* 高八度点占位 */
.cell .mid { display: flex; align-items: flex-start; height: 26px; }
.cell .lyr { font-size: 10px; color: #111; height: 14px; line-height: 14px;
             white-space: nowrap; }

/* 数字主体 */
.num { position: relative; font-size: 15.5px; line-height: 21px; font-weight: 600;
       display: inline-block; min-width: 12px; text-align: center;
       padding-bottom: 1px; }
/* 减时线（下加横线）：绝对定位到数字正下方，逐条下移 */
.num .under { position: absolute; left: -2px; right: -2px; top: 100%; }
.num .under u { display: block; height: 0; border-top: 1.5px solid #111;
                margin-top: 1.6px; }
/* 右侧延长线（二分 / 全音符） */
.num .right { display: inline-block; margin-left: 4px; font-size: 15.5px;
              letter-spacing: 4px; }
/* 八度点 */
.odot { width: 3.2px; height: 3.2px; border-radius: 50%; background: #111;
        margin: 0 auto; }
.odot.up { margin-bottom: 1.8px; }
.odot.dn { margin-top: 1.8px; }
.dots-up { display: flex; flex-direction: column; align-items: center;
           justify-content: flex-end; height: 9px; }
.dots-dn { display: flex; flex-direction: column; align-items: center;
           height: 7px; }
/* 变音记号 */
.acc { font-size: 11px; position: absolute; left: -5px; top: -4px; font-weight: 700; }
/* 附点 */
.dotr { font-size: 13px; margin-left: 1px; font-weight: 700; }

.cell .tie-out, .cell .tie-in { position:absolute; top:-1px; height:8px; width:50%; border-top:1px solid; }
.tie-out { left:50%; border-radius:100% 0 0 0; }
.tie-in { right:50%; border-radius:0 100% 0 0; }
.cell .tuplet-line { position:absolute; top:-6px; left:0; right:0; height:4px; border-top:1px solid; }
.cell .tuplet-line.first { left:20%; border-left:1px solid; }
.cell .tuplet-line.last { right:20%; border-right:1px solid; }
.cell .tuplet { position:absolute; top:-12px; left:50%; transform:translateX(-50%);
  font-size:9px; background:white; padding:0 2px; }
.cell .tuplet.even { left:0; }
.sys { padding-top:8px; }
.cell .lyr { height:auto; min-height:14px; white-space:normal; overflow-wrap:anywhere; max-width:100%; text-align:center; }
.cell .mid { height:32px; }
.voices { width:100%; min-width:0; }
.voice-row { display:flex; align-items:flex-start; padding:6px 0; }
.voice-row + .voice-row { border-top:1px dotted #bbb; padding-top:12px; }
.voice-label { flex:0 0 38px; font-size:10px; color:#555; padding:13px 2px 0; overflow-wrap:anywhere; }
.voice-label::before { content:"声部 "; }
.voice-grid { flex:1; display:grid; align-items:end; min-width:0; }
.onset { min-width:0; display:flex; flex-direction:column; justify-content:flex-end; }
.onset .cell { flex:none !important; width:100%; }
.onset .lyr:empty { min-height:0; }
.onset .cell:last-child .lyr { min-height:14px; }
.ft { text-align: center; font-size: 9px; color: #888; margin-top: 10px; }
"""


def _note_html(n: dict) -> str:
    """单个音符 → 一个 cell 的 HTML。"""
    up = max(0, int(n.get('oct') or 0))
    dn = max(0, -int(n.get('oct') or 0))
    dots_up = ''.join('<div class="odot up"></div>' for _ in range(up))
    dots_dn = ''.join('<div class="odot dn"></div>' for _ in range(dn))

    body = '0' if n.get('is_rest') else str(n.get('deg') or 1)
    acc = '' if n.get('is_rest') else (n.get('acc') or '')
    # 用正规乐谱符号而非字母 b / #（字母 b 会被误读成音名 si）
    acc = {'#': '♯', 'b': '♭'}.get(acc, acc)

    right_lines = int(n.get('right') or 0)
    right = ''.join('<span>-</span>' for _ in range(right_lines))
    # 简谱惯用：延长线写成「-」字符并以空格分隔
    right_html = ''
    if right_lines > 0:
        right_html = ('<span class="right">' +
                      ' '.join('-' for _ in range(right_lines)) + '</span>')

    under_n = int(n.get('under') or 0)
    under_html = ''
    if under_n > 0:
        under_html = ('<span class="under">' +
                      ''.join('<u></u>' for _ in range(under_n)) + '</span>')

    dot_html = '<span class="dotr">.</span>' * int(n.get('dots', 0))
    marks = ''
    if n.get('tie_start'):
        marks += '<i class="tie-out"></i>'
    if n.get('tie_stop'):
        marks += '<i class="tie-in"></i>'
    if n.get('tuplet'):
        count, pos = int(n['tuplet']), n.get('tuplet_position')
        if pos is None:
            marks += f'<small class="tuplet">{count}</small>'
        else:
            edge = ' first' if pos == 0 else ' last' if pos == count - 1 else ''
            marks += f'<i class="tuplet-line{edge}"></i>'
            if pos == count // 2:
                center = ' even' if count % 2 == 0 else ''
                marks += f'<small class="tuplet{center}">{count}</small>'
    lines = n.get('lyric_rows') or list(n.get('verses', {}).values()) or [n.get('lyric') or '']
    lyric_html = '<br>'.join(_esc(t) or ('&nbsp;' if len(lines) > 1 else '') for t in lines)

    acc_html = f'<span class="acc">{_esc(acc)}</span>' if acc else ''

    # 宽度：按拍数开方压缩后分配（严格按拍数会让十六分音符窄到看不清，
    # 按 0.5 次方压缩后 十六分:四分 ≈ 1:2，既区分时值又保证可读）
    beats = float(n.get('beats') or 1.0)
    grow = max(0.45, beats ** 0.5)
    minimum = _cell_width(n)

    return (f'<div class="cell" style="flex:{grow:.2f} 1 0;min-width:{minimum}px">'
            f'{marks}<div class="dots-up">{dots_up}</div>'
            f'<div class="mid"><span class="num">{acc_html}{body}'
            f'{dot_html}{under_html}{right_html}</span></div>'
            f'<div class="dots-dn">{dots_dn}</div>'
            f'<div class="lyr">{lyric_html}</div>'
            f'</div>')


def build_html(doc: dict, title: str = '', subtitle: str = '',
               measures_per_system: int = 2) -> str:
    """简谱数据模型 → 可打印 HTML。"""
    mlist = doc.get('measures') or []
    key_name = doc.get('key_name') or 'C'
    bps, btype = doc.get('beats') or 4, doc.get('beat_type') or 4
    bpm = doc.get('bpm') or 0

    head = [f'<div class="hd"><div class="t">{_esc(title or doc.get("title") or "")}</div>']
    meta = [f'1={_esc(key_name)}', f'{bps}/{btype}']
    if bpm:
        meta.append(f'♩={int(round(bpm))}')
    if subtitle:
        meta.append(_esc(subtitle))
    head.append('<div class="st"><b>' + '</b> &nbsp;·&nbsp; <b>'.join(meta) + '</b></div>')
    head.append('</div>')

    systems = []
    rows, chunk, widest = [], [], 0
    aligned = {}
    for m in mlist:
        poly = _aligned_measure(m)
        if poly:
            if chunk:
                rows.append(chunk)
                chunk, widest = [], 0
            aligned[id(m)] = poly
            rows.append([m])
            continue
        # A4 has about 703 CSS pixels inside the margins. Keep room for measure numbers.
        width = sum(_cell_width(n) for n in m['notes'])
        if width > 650:
            raise ValueError(f"第 {m['number']} 小节过密，无法在一行内清晰显示，请改用五线谱。")
        if chunk and (m.get('change') or m.get('rehearsal') or len(chunk) >= measures_per_system
                      or (len(chunk)+1)*(max(widest, width)+44) > 695):
            rows.append(chunk)
            chunk, widest = [], 0
        chunk.append(m)
        widest = max(widest, width)
    if chunk:
        rows.append(chunk)
    for chunk in rows:
        seg = ' · '.join(filter(None, [chunk[0].get('rehearsal'), chunk[0].get('change')]))
        head_html = f'<div class="seg">{_esc(seg)}</div>' if seg else ''
        # 一行 = 一个 .bar，内含多个（小节号 + 小节内容），各小节平分行宽
        inner = []
        for k, m in enumerate(chunk):
            cells = aligned.get(id(m)) or ''.join(_note_html(n) for n in m.get('notes') or [])
            if not cells:
                cells = '<div class="cell" style="flex:1 1 0;">&nbsp;</div>'
            cls = 'meas last' if k == len(chunk) - 1 else 'meas'
            inner.append(f'<div class="no">{_esc(m.get("number") or "")}</div>'
                         f'<div class="{cls}">{cells}</div>')
        systems.append('<div class="sys">' + head_html +
                       '<div class="bar">' + ''.join(inner) + '</div></div>')

    foot = '<div class="ft">Score Studio · 数字简谱</div>'
    return ('<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<style>{_CSS}</style></head><body>'
            + ''.join(head) + ''.join(systems) + foot +
            '</body></html>')


# ---------------------------------------------------------------------------
# HTML → PDF（复用无头 Edge CDP，不引入新依赖）
# ---------------------------------------------------------------------------

def html_to_pdf(html_path: str, pdf_path: str, find_edge, cdp_ws_cls,
                timeout: float = 90.0) -> bool:
    """用系统 Edge 无头模式把本地 HTML 打印成 PDF。

    find_edge: 返回浏览器可执行文件路径的 callable
    cdp_ws_cls: 已有的 _CdpWs 类（手写 RFC6455 WebSocket）
    """
    edge = find_edge()
    if not edge:
        raise RuntimeError("未找到可用于渲染的浏览器（需要 Microsoft Edge 或 Chrome）")

    port = 56300 + (os.getpid() % 400)
    profile = tempfile.mkdtemp(prefix="jp_pdf_")
    abs_html = os.path.abspath(html_path)
    abs_pdf = os.path.abspath(pdf_path)
    os.makedirs(os.path.dirname(abs_pdf) or '.', exist_ok=True)

    from pathlib import Path
    args = [edge, "--headless=new", "--disable-gpu",
            "--no-proxy-server", "--no-first-run", "--remote-allow-origins=*",
            "--disable-extensions", "--window-size=900,1400",
            "--remote-debugging-port=%d" % port,
            "--user-data-dir=" + profile,
            Path(abs_html).as_uri()]

    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    import urllib.request as _ur
    try:
        target = None
        for _ in range(80):
            time.sleep(0.5)
            try:
                with _ur.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=2) as rr:
                    lst = json.loads(rr.read().decode("utf-8", "ignore"))
                pages = [t for t in lst if t.get("type") == "page"
                         and t.get("webSocketDebuggerUrl")]
                if pages:
                    target = pages[0]
                    break
            except Exception:
                continue
        if not target:
            return False

        ws = cdp_ws_cls(target["webSocketDebuggerUrl"], timeout=timeout)
        try:
            ws.call("Page.enable")
            time.sleep(1.2)                      # 等字体与布局稳定
            res = ws.call("Page.printToPDF", {
                "printBackground": True,
                "preferCSSPageSize": True,
                "marginTop": 0.0, "marginBottom": 0.0,
                "marginLeft": 0.0, "marginRight": 0.0,
            })
            # 注意：_CdpWs.call() 返回的已经是 result 本体，不要再套一层 ["result"]
            data_b64 = (res or {}).get("data") or ""
            if not data_b64:
                return False
            raw = base64.b64decode(data_b64)
            if len(raw) < 1000:
                return False
            with open(abs_pdf, "wb") as f:
                f.write(raw)
            return True
        finally:
            try:
                ws.close()
            except Exception:
                pass
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        except OSError:
            pass
        shutil.rmtree(profile, ignore_errors=True)


# ---------------------------------------------------------------------------
# 高层入口
# ---------------------------------------------------------------------------

def musicxml_to_jianpu_pdf(xml: str, pdf_path: str, title: str,
                           subtitle: str = '', find_edge=None,
                           cdp_ws_cls=None, keep_html: str = '',
                           measures_per_system: int = 2) -> dict:
    """MusicXML 文本 → 数字简谱 PDF。返回统计 dict；失败抛异常。"""
    doc = parse_musicxml(xml)
    n_meas = len(doc.get('measures') or [])
    if n_meas == 0:
        raise ValueError("简谱渲染失败：MusicXML 中未解析到任何小节")
    html = build_html(doc, title=title, subtitle=subtitle,
                      measures_per_system=measures_per_system)

    tmpdir = tempfile.mkdtemp(prefix="jp_html_")
    try:
        hp = os.path.join(tmpdir, "jianpu.html")
        with open(hp, "w", encoding="utf-8", newline="") as f:
            f.write(html)
        if keep_html:
            try:
                os.makedirs(os.path.dirname(os.path.abspath(keep_html)), exist_ok=True)
                shutil.copyfile(hp, keep_html)
            except Exception:
                pass
        ok = html_to_pdf(hp, pdf_path, find_edge, cdp_ws_cls)
        if not ok:
            raise ValueError("简谱 PDF 渲染失败（浏览器打印未产出文件）")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    events = [p for m in doc['measures'] for lane in m['voices'].values()
              for n in lane for p in (n, *n.get('stack', []))]
    n_note = sum(not n.get('is_rest') for n in events)
    n_lyr = sum(len(n.get('verses', {})) for n in events)
    return {
        'measures': n_meas,
        'notes': n_note,
        'lyrics': n_lyr,
        'key': doc.get('key_name'),
        'beats': f"{doc.get('beats')}/{doc.get('beat_type')}",
        'bpm': doc.get('bpm'),
        'size': os.path.getsize(pdf_path) if os.path.exists(pdf_path) else 0,
    }


# ---------------------------------------------------------------------------
# 自测
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print("用法：python jianpu_render.py <path/to/score.musicxml>")
        print("  解析 MusicXML 并在终端打印各小节的首调唱名，用于核对换算是否正确。")
        raise SystemExit(2)
    p = sys.argv[1]
    if not os.path.exists(p):
        print(f"找不到测试文件：{p}")
        raise SystemExit(1)
    xml = open(p, encoding='utf-8').read()
    doc = parse_musicxml(xml)
    print(f"调号 1={doc['key_name']}  拍号 {doc['beats']}/{doc['beat_type']}  BPM {doc['bpm']}")
    print(f"小节 {len(doc['measures'])}")
    for m in doc['measures'][:3]:
        line = []
        for n in m['notes']:
            deg = '0' if n['is_rest'] else str(n['deg'])
            line.append(f"{n['acc']}{deg}"
                        f"{'^' * max(0, n['oct'])}{'v' * max(0, -n['oct'])}"
                        f"[r{n['right']}u{n['under']}d{n['dots']}]"
                        f"{('/' + n['lyric']) if n['lyric'] else ''}")
        print(f"  小节{m['number']} seg={m['rehearsal']!r}: " + ' '.join(line))
    total = sum(1 for m in doc['measures'] for n in m['notes'])
    lyr = sum(1 for m in doc['measures'] for n in m['notes'] if n['lyric'])
    print(f"总音符 {total} / 歌词 {lyr}")
