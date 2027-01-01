"""Offline regression cases with synthetic headers and isolated notes."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import fitz
import library_ops as lib
import jianpu_render as jp
import sheet_pipeline as sp
from test_notation import score, attrs
from test_polyphony import tone


def verses():
    first = tone('C', 1, 1, '甲').replace('</note>', '<lyric number="2"><text>乙</text></lyric></note>')
    second = tone('C', 1, 1, '丙').replace('<lyric>', '<lyric number="2">')
    return score(attrs(1, 0, 1, 4) + first, second)


class Release20(unittest.TestCase):
    def test_header_cache_and_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            title = 'Study -East- (Study -A-)'
            path = Path(tmp) / (title + '-Student-小提琴.pdf')
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((240, 30), 'Pulu', fontsize=24)
                page.insert_text((175, 65), title, fontsize=18)
                page.insert_text((210, 110), '1 2 3 4 5 6', fontsize=28)
                doc.save(path)
            original = path.read_bytes()
            old = lib.build_index(tmp)[0]
            old.pop('header_version')
            old.update(text_checked=True, text_excerpt='Pulu ' + chr(0xe0a4)*90)
            Path(lib._index_path(tmp)).write_text(json.dumps([old]), encoding='utf8')
            row = lib.inspect_library(tmp)[0]
            self.assertEqual((row['cur_title'],row['cur_artist'],row['det_title']), (title,'Student',title))
            self.assertFalse(row['needs_rename'])
            self.assertEqual(row['suggested'],path.name)
            self.assertEqual(lib.inspect_library(tmp), [row])
            pair = dict(old=path.name, new='bad.pdf', root=row['root'], key=row['key'],
                        fields=dict(title=chr(0xe0a4),artist='',album=''))
            self.assertFalse(lib.rename_items(tmp,[pair])['results'][0]['ok'])
            self.assertEqual(path.read_bytes(),original)

    def test_cross_bar_verses(self):
        self.assertEqual(jp.parse_musicxml(verses())['measures'][1]['notes'][0]['lyric_rows'], ['', '丙'])

    def test_explicit_tuplet_boundary(self):
        cells = [dict(tuplet=3, normal=2, written=.5, boundaries=[kind])
                 for kind in ('stop','start','','stop')]
        warnings = set()
        jp._annotate_voice(cells, warnings)
        self.assertEqual([n.get('tuplet_position') for n in cells], [None,0,1,2])
        self.assertTrue(warnings)

    @unittest.skipUnless(os.environ.get('SCORE_RENDER_TESTS')=='1','requires Edge')
    def test_pdf_verse_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = str(Path(tmp)/'歌词对齐.pdf')
            jp.musicxml_to_jianpu_pdf(verses(),dest,'歌词对齐',
                                       find_edge=sp._pulu_find_edge,cdp_ws_cls=sp._CdpWs)
            with fitz.open(dest) as doc:
                a,b,c = [doc[0].search_for(label)[0] for label in '甲乙丙']
                self.assertLess(a.y0,b.y0)
                self.assertAlmostEqual(b.y0,c.y0,delta=1)
