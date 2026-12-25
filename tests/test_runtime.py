"""Offline component detection and notation checks, with optional PDF rendering."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import fitz
import jianpu_render as jp
import sheet_pipeline as sp
from test_kinds import XML, render


class RuntimeTests(unittest.TestCase):
    def test_embedded_python_and_optional_dependencies(self):
        with patch.object(sys, 'executable', str(Path("便携 版/python_dist/python.exe").absolute())), \
             patch.object(sp, 'find_musescore', return_value=''), \
             patch.object(sp, '_pulu_find_edge', return_value=''):
            result = sp.env_doctor()
            rows = {i['id']: i for i in result['items']}
            self.assertIn('内置', rows['python']['detail'])
            self.assertNotIn('qt_offscreen', rows)
            self.assertEqual(rows['edge']['status'], 'bad')
            self.assertTrue(rows['musescore']['installable'])

    def test_registry_fallback(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.dict(os.environ, {k: folder for k in ('ProgramFiles', 'ProgramFiles(x86)',
                                                        'LOCALAPPDATA', 'SCORE_MUSESCORE')}), \
             patch.object(sp, '_env_registry_musescore', return_value=[folder]):
            exe = Path(folder) / "bin/MuseScore4.exe"
            exe.parent.mkdir()
            exe.touch()
            self.assertEqual(Path(sp.find_musescore()), exe)

    def test_chord_during_rest(self):
        xml, info = sp._pulu_chord_musicxml(
            {'beatArray': [{'segment': 0, 'beat': 2, 'chord': 'A:min'}]}, '检查')
        self.assertEqual(info['used_chords'], ['A:min'])
        root = ET.fromstring(xml)
        self.assertEqual(root.findtext('.//harmony/offset'), '8')
        self.assertEqual(root.findtext('.//harmony/kind'), 'minor')

    def test_chord_spacing_and_division_change(self):
        pitch = '<pitch><step>C</step><octave>4</octave></pitch>'
        first = f'<note>{pitch}<duration>4</duration></note>'
        stacked = first.replace('<note>', '<note><chord />')
        body = (f'<measure number="1"><attributes><divisions>1</divisions></attributes>{first}{stacked}</measure>'
                f'<measure number="2"><attributes><divisions>2</divisions></attributes>{first}</measure>')
        parsed = jp.parse_musicxml(f"<score-partwise><part id='A'>{body}</part></score-partwise>")
        notes = [n for m in parsed['measures'] for n in m['notes']]
        self.assertEqual([n['beats'] for n in notes], [4, 2])

    @unittest.skipUnless(os.environ.get('SCORE_RENDER_TESTS') == '1', 'requires Edge')
    def test_numbered_exercise(self):
        exercise = ''.join(f'<note><pitch><step>{step}</step><octave>4</octave></pitch>'
                           '<duration>1</duration><type>quarter</type><staff>1</staff></note>'
                           for step in 'CDEF')
        xml = XML[:XML.index('<note>')] + exercise + XML[XML.index('<backup>'):]
        with tempfile.TemporaryDirectory(prefix='简谱 # ') as folder:
            path = render('jianpu', folder, xml=xml)
            with fitz.open(path) as pdf:
                self.assertEqual(len(pdf), 1)
                text = ''.join(pdf[0].get_text().split())
                self.assertIn('1234', text)
