"""Offline upper-staff timeline and PDF checks with isolated chord exercises."""
import os
import tempfile
import unittest
from pathlib import Path

import fitz
import jianpu_render as jp
import sheet_pipeline as sp
from test_notation import score, attrs, rest


def tone(step, span, voice, label='', stacked=False, staff=1):
    chord = '<chord/>' if stacked else ''
    return (f'<note>{chord}<pitch><step>{step}</step><octave>4</octave></pitch>'
            f'<duration>{span}</duration><voice>{voice}</voice><staff>{staff}</staff>'
            f'<lyric><text>{label}</text></lyric></note>')


def example():
    return score(attrs(1, 0, 4, 4) + tone('C', 2, 1, '上') + tone('E', 2, 1, stacked=True)
                 + rest(2) + '<backup><duration>4</duration></backup>' + rest(1, 2)
                 + tone('G', 1, 2, '下') + rest(2, 2)
                 + '<backup><duration>4</duration></backup>' + tone('C', 4, 3, '低', staff=2))


class PolyphonyTests(unittest.TestCase):
    def test_voices_and_simultaneous_notes(self):
        doc = jp.parse_musicxml(example())
        m = doc['measures'][0]
        self.assertEqual(list(m['voices']), ['1', '2'])
        self.assertEqual([n['onset'] for n in m['voices']['1']], [0, 2])
        self.assertEqual([n['onset'] for n in m['voices']['2']], [0, 1, 2])
        self.assertEqual(m['notes'][0]['stack'][0]['deg'], 3)
        self.assertFalse(doc['beat_anomalies'])
        html = jp.build_html(doc)
        self.assertEqual(html.count('class="voice-row"'), 2)
        self.assertNotIn('低', html)

    def test_invalid_stacks_and_overlapping_voices(self):
        with self.assertRaisesRegex(ValueError, '叠音'):
            jp.parse_musicxml(score(tone('C', 2, 1) + tone('E', 1, 1, stacked=True)))
        with self.assertRaisesRegex(ValueError, '重叠'):
            jp.parse_musicxml(score(rest(2) + '<backup><duration>1</duration></backup>' + rest(2)))

    def test_independent_entrances(self):
        doc = jp.parse_musicxml(score(rest(4, 2) + '<backup><duration>3</duration></backup>' + rest(3, 1)))
        m = doc['measures'][0]
        self.assertEqual(m['voices']['1'][1]['onset'], 1)
        self.assertEqual(sum(n['beats'] for n in m['voices']['2']), 4)
        self.assertFalse(doc['beat_anomalies'])

    @unittest.skipUnless(os.getenv('SCORE_RENDER_TESTS') == '1', 'requires Edge')
    def test_pdf_alignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / '双声部.pdf')
            stats = jp.musicxml_to_jianpu_pdf(example(), out, '双声部练习',
                                               find_edge=sp._pulu_find_edge, cdp_ws_cls=sp._CdpWs)
            self.assertEqual((stats['notes'], stats['lyrics']), (3, 2))
            with fitz.open(out) as doc:
                page = doc[0]
                upper, lower = page.search_for('上')[0], page.search_for('下')[0]
                self.assertLess(upper.y0, lower.y0)
                self.assertLess(upper.x0, lower.x0)
                self.assertFalse(page.search_for('低'))
                self.assertEqual(len(page.search_for('声部')), 3)

    def test_rebase_after_removing_middle_staff(self):
        import xml.etree.ElementTree as ET
        xml = score(attrs(1,0,4,4) + rest(4) + '<backup><duration>4</duration></backup>'
                    + tone('C', 2, 3, '低', staff=2) + '<backup><duration>1</duration></backup>'
                    + tone('G', 3, 2, '上'))
        single, removed = sp._pulu_keep_first_part(xml)
        self.assertEqual(removed, 1)
        self.assertNotIn('低', single)
        self.assertEqual(ET.fromstring(single).findtext('.//backup/duration'), '3')
        lanes = jp.parse_musicxml(single)['measures'][0]['voices']
        self.assertEqual(lanes['2'][1]['onset'], 1)

    def test_only_lower_staff_does_not_invent_notes(self):
        with self.assertRaisesRegex(ValueError, '第一谱表'):
            sp._pulu_keep_first_part(score(tone('C', 4, 2, staff=2)))
