"""Offline timing, structure and layout tests, using rests and isolated notes."""
import os
import tempfile
import unittest
from pathlib import Path

import fitz
import jianpu_render as jp
import sheet_pipeline as sp


def rest(span, voice=1):
    return f'<note><rest/><duration>{span}</duration><voice>{voice}</voice></note>'


def score(*bars):
    return '<score-partwise><part id="a">' + ''.join(
        f'<measure number="{i}">{bar}</measure>' for i, bar in enumerate(bars, 1)
    ) + '</part></score-partwise>'


def attrs(divisions, fifths, meter, unit):
    return (f'<attributes><divisions>{divisions}</divisions><key><fifths>{fifths}</fifths></key>'
            f'<time><beats>{meter}</beats><beat-type>{unit}</beat-type></time></attributes>')


def changing_meter():
    return score(attrs(2, 0, 4, 4) + rest(2), attrs(4, 1, 6, 8) + rest(2)*6,
                 attrs(2, -1, 3, 4) + rest(6))


class NotationTests(unittest.TestCase):
    def test_compound_meter_and_pickup(self):
        doc = jp.parse_musicxml(changing_meter())
        self.assertEqual(doc['beat_anomalies'], [])
        first, second, third = doc['measures']
        self.assertEqual(first['notes'][0]['beats'], 1)
        self.assertEqual(second['expected'], 3)
        self.assertTrue(all(n['under'] == 1 for n in second['notes']))
        self.assertEqual(third['notes'][0]['right'], 2)
        html = jp.build_html(doc)
        self.assertIn('1=G · 6/8', html)
        self.assertIn('1=F · 3/4', html)

    def test_voice_backup_forward_and_namespaces(self):
        xml = score(rest(4, 2) + '<backup><duration>4</duration></backup>'
                    + '<forward><duration>1</duration></forward>' + rest(3))
        doc = jp.parse_musicxml(xml.replace('<score-partwise>', '<score-partwise xmlns="urn:test">'))
        bar = doc['measures'][0]
        self.assertEqual(bar['voice'], '1')
        self.assertEqual([n['beats'] for n in bar['notes']], [1, 3])
        self.assertTrue(doc['warnings'])

    def test_cross_bar_tie_and_key(self):
        note = '<note><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration>'
        start = note + '<tie type="start"/><lyric><text>甲&amp;乙</text></lyric></note>'
        stop = note + '<notations><tied number="1" type="stop"/></notations></note>'
        doc = jp.parse_musicxml(score(start, attrs(1,1,4,4) + stop))
        a, b = [bar['notes'][0] for bar in doc['measures']]
        self.assertEqual((a['deg'], b['deg']), (5, 1))
        self.assertTrue(a['tie_start'] and b['tie_stop'])
        self.assertEqual(a['lyric'], '甲&乙')
        self.assertIn('甲&amp;乙', jp.build_html(doc))

    def test_triplet_and_double_dot(self):
        triplet = ('<note><rest/><duration>1</duration><time-modification>'
                   '<actual-notes>3</actual-notes><normal-notes>2</normal-notes>'
                   '</time-modification></note>')
        doc = jp.parse_musicxml(score(attrs(3,0,1,4) + triplet*3))
        self.assertFalse(doc['beat_anomalies'])
        self.assertTrue(all(n['under'] == 1 and n['tuplet'] == 3 for n in doc['measures'][0]['notes']))
        dotted = jp.parse_musicxml(score('<note><rest/><type>quarter</type><dot/><dot/></note>'))
        self.assertEqual(dotted['measures'][0]['notes'][0]['dots'], 2)

    def test_density_and_invalid_input(self):
        dense = attrs(4,0,4,4) + rest(1)*16
        html = jp.build_html(jp.parse_musicxml(score(dense,dense,dense)), measures_per_system=3)
        self.assertEqual(html.count('class="sys"'), 3)
        with self.assertRaisesRegex(ValueError, '过密'):
            jp.build_html(jp.parse_musicxml(score(rest(1)*40)))
        with self.assertRaisesRegex(ValueError, '小节内'):
            jp.parse_musicxml(score(rest(1)+attrs(1,1,3,4)+rest(3)))

    @unittest.skipUnless(os.environ.get('SCORE_RENDER_TESTS') == '1', 'requires Edge')
    def test_print_meter_changes(self):
        with tempfile.TemporaryDirectory(prefix='换拍 # ') as folder:
            out = str(Path(folder) / '节奏.pdf')
            jp.musicxml_to_jianpu_pdf(changing_meter(), out, '节奏检查',
                                      find_edge=sp._pulu_find_edge, cdp_ws_cls=sp._CdpWs)
            with fitz.open(out) as pdf:
                text = ''.join(pdf[0].get_text().split())
                self.assertIn('1=G', text)
                self.assertIn('6/8', text)
                self.assertIn('1=F', text)
                self.assertIn('3/4', text)
