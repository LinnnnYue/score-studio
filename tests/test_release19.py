"""Synthetic offline checks for the v0.3.19 runtime and score renderer."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
import sheet_pipeline as sp
import jianpu_render as jp
from test_notation import attrs, score, rest
from test_polyphony import tone


class WebProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.script = self.root / 'ccmz2pdf.mjs'
        for name in ('ccmz2pdf.mjs','ktvc8_fetch.mjs','node.exe','node_modules/puppeteer-core/package.json'):
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()

    def check(self, code, status, attempts):
        result = sp._web_runtime_check(self.script)
        self.assertEqual((result['code'], result['status'], result['attempts']), (code, status, attempts))
        self.assertGreaterEqual(result['elapsed_ms'], 0)

    def test_cold_start_and_clean_environment(self):
        with patch.dict(os.environ, {'NODE_PATH':'stale','NODE_OPTIONS':'--invalid','SCORE_KTVC8_COOKIE':'private'}), \
             patch.object(sp.subprocess, 'run', side_effect=[
                subprocess.TimeoutExpired('probe',20),
                subprocess.CompletedProcess([],0,b'SCORE_WEB_OK',b'')]) as run:
            self.check('ready','ok',2)
            self.assertEqual([c.kwargs['timeout'] for c in run.call_args_list],[20,60])
            self.assertIn('--input-type=module',run.call_args.args[0])
            self.assertEqual(Path(run.call_args.args[0][0]),self.root/'node.exe')
            env=run.call_args.kwargs['env']
            self.assertFalse({'NODE_PATH','NODE_OPTIONS','SCORE_KTVC8_COOKIE'} & set(env))

    def test_timeout_is_not_a_broken_install(self):
        with patch.object(sp.subprocess,'run',side_effect=subprocess.TimeoutExpired('probe',20)):
            self.check('probe_timeout','warn',2)

    def test_failures_are_distinct(self):
        with patch.object(sp.subprocess,'run',side_effect=PermissionError):
            self.check('node_denied','bad',1)
        for rc, err, code in [(1,b'ERR_MODULE_NOT_FOUND', 'dependency_missing'),
                              (42,b'', 'api_mismatch'),(0,b'', 'probe_failed')]:
            with patch.object(sp.subprocess,'run',return_value=subprocess.CompletedProcess([],rc,b'',err)):
                self.check(code,'bad',1)

    def test_incomplete_bundle(self):
        with patch.object(sp.subprocess,'run') as run:
            for name, code in [('node_modules/puppeteer-core/package.json','package_missing'),
                               ('ktvc8_fetch.mjs','helper_missing'),('node.exe','node_missing'),
                               ('ccmz2pdf.mjs','engine_missing')]:
                (self.root/name).unlink()
                self.check(code,'bad',0)
            run.assert_not_called()


def rhythm():
    group = ('<note><rest/><duration>1</duration><time-modification>'
             '<actual-notes>3</actual-notes><normal-notes>2</normal-notes>'
             '</time-modification></note>')*3
    chord = tone('C',3,1,'甲').replace('</note>','<lyric number="2"><text>乙</text></lyric></note>')
    return score(attrs(3,0,2,4) + group + chord + tone('E',3,1,stacked=True),
                 attrs(2,1,3,4) + rest(6))


class ScoreLayout(unittest.TestCase):
    def test_enharmonics_preserve_letter(self):
        self.assertEqual(jp.pitch_to_degree('C',1,4,0),(1,'#',0))
        self.assertEqual(jp.pitch_to_degree('D',-1,4,0),(2,'b',0))
        self.assertEqual(jp.pitch_to_degree('F',0,4,1),(7,'b',-1))
        self.assertEqual(jp.pitch_to_degree('C',-1,5,-7),(1,'',0))
        self.assertEqual(jp.pitch_to_degree('B',1,4,0),(7,'#',0))

    def test_verses_and_tuplet(self):
        doc = jp.parse_musicxml(rhythm())
        self.assertFalse(doc['beat_anomalies'])
        self.assertEqual(doc['measures'][0]['notes'][-1]['lyric_rows'],['甲','乙'])
        html = jp.build_html(doc)
        self.assertEqual(html.count('class="tuplet"'),1)
        self.assertEqual(html.count('class="tuplet-line'),3)
        self.assertIn('甲<br>乙',html)

    def test_short_group_is_flagged(self):
        data=jp.parse_musicxml(rhythm()
             .replace('<note><rest/><duration>1</duration><time-modification><actual-notes>3</actual-notes>'
                      '<normal-notes>2</normal-notes></time-modification></note>','',1))
        self.assertTrue(any('连音' in w for w in data['warnings']))

    @unittest.skipUnless(os.environ.get('SCORE_RENDER_TESTS')=='1', 'requires Edge')
    def test_print_two_verses(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=str(Path(tmp)/'排版检查.pdf')
            stats=jp.musicxml_to_jianpu_pdf(rhythm(),dest,'排版检查',
                                            find_edge=sp._pulu_find_edge,cdp_ws_cls=sp._CdpWs)
            self.assertEqual(stats['lyrics'],2)
            with fitz.open(dest) as doc:
                first=doc[0].search_for('甲')[0]
                second=doc[0].search_for('乙')[0]
                self.assertLess(first.y0,second.y0)
                self.assertAlmostEqual(first.x0,second.x0,delta=1)
