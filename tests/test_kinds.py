"""Offline structural fixtures. Set SCORE_RENDER_TESTS=1 for MuseScore + Edge."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import fitz
import chord_diagram as diagrams
import sheet_pipeline as sp
import jianpu_render as jp

URL = "https://h5.kugou.com/smartGuitar.html?opernid=12345_5_1&sheetType=1"
XML = """<score-partwise version="4.0"><work><work-title>测试</work-title></work>
<part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions>
<time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves>
<clef number="1"><sign>G</sign><line>2</line></clef>
<clef number="2"><sign>F</sign><line>4</line></clef></attributes>
<direction><direction-type><words>Upper</words></direction-type><staff>1</staff></direction>
<note><rest/><duration>4</duration><type>whole</type><staff>1</staff></note>
<backup><duration>4</duration></backup>
<direction><direction-type><words>Lower</words></direction-type><staff>2</staff></direction>
<note><rest/><duration>4</duration><type>whole</type><staff>2</staff></note>
</measure></part></score-partwise>"""
SOURCE = ("12345_5_1", {}, {"song_name": "排版测试"}, {
    "opern_level_file": {"1": "staff"}, "basis_opern_file": "isolated"
})
ISOLATED = json.dumps({"sheetMusic": [{"songTone": "C", "beatArray": [
    {"segment": 0, "beat": 0, "chord": "A:min"}]}]}).encode()


def diagram(strings):
    # An isolated Am shape, using the same grid primitives as the page.
    step = 36 / (strings - 1)
    lines = " ".join(f"M {10+i*step} 23 L {10+i*step} 59" for i in range(1, strings-1))
    frets = [-1, 0, 2, 2, 1, 0] if strings == 6 else [2, 0, 0, 0]
    dots = "".join(f'<circle cx="{10+i*step}" cy="{17+12*v}" r="2" fill="black"/>'
                   for i, v in enumerate(frets) if v > 0)
    svg = (f'<svg width="56" height="61"><text x="18" y="13">Am</text>'
           f'<path d="{lines} M 10 35 L 46 35 M 10 47 L 46 47" stroke="black" fill="none"/>'
           f'<rect x="10" y="23" width="36" height="36" fill="none" stroke="black"/>{dots}</svg>')
    return {"meta": {"instrument": "吉他" if strings == 6 else "尤克里里"},
            "chords": [{"label": "Am", "html": svg}]}


def render(kind, directory, table=None, xml=XML):
    def download(name):
        return ISOLATED if name == "isolated" else xml.encode()
    with patch.object(sp, "PULU_WANT_SHEET", kind), \
         patch.object(sp, "_pulu_resolve_opern", return_value=SOURCE), \
         patch.object(sp, "_pulu_download", side_effect=download), \
         patch.object(diagrams, "fetch_diagrams", return_value=table or {}) as fetch:
        path = sp.run(URL, directory)
        if kind in ("guitar", "ukulele"):
            assert fetch.call_args.kwargs["sheet_type"] == ("1" if kind == "guitar" else "2")
        return path


class KindTests(unittest.TestCase):
    def test_staff_selection(self):
        single, removed = sp._pulu_keep_first_part(XML)
        self.assertEqual(removed, 1)
        self.assertNotIn("Lower", single)
        self.assertNotIn("<backup", single)
        self.assertEqual(len(ET.fromstring(single).findall(".//note")), 1)
        self.assertEqual(len(jp.parse_musicxml(XML)["measures"][0]["notes"]), 1)
        title = "曲名 & <测试>"
        self.assertEqual(ET.fromstring(sp._pulu_set_title(XML, title)).findtext("work/work-title"), title)

    def test_no_wrong_kind_fallback(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(sp, "_pulu_page_musicxml", return_value=""), \
             patch.object(sp, "_pulu_auto_pdf") as fallback:
            for kind in ("piano", "jianpu"):
                with self.assertRaisesRegex(ValueError, "谱种"):
                    render(kind, folder, xml="KQPU")
            fallback.assert_not_called()
            single, _ = sp._pulu_keep_first_part(XML)
            with self.assertRaisesRegex(ValueError, "双谱表"):
                render("piano", folder, xml=single)
            self.assertFalse(list(Path(folder).iterdir()))

    def test_unavailable_components(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(sp, "find_musescore", return_value=""), \
             patch.object(sp, "_pulu_find_edge", return_value=""):
            for kind in sp.PULU_SHEET_KINDS:
                with self.subTest(kind=kind), self.assertRaisesRegex(
                        (ValueError, RuntimeError), "Edge" if kind == "jianpu" else "MuseScore"):
                    render(kind, folder)
            self.assertFalse(list(Path(folder).iterdir()))

    def test_diagram_mismatch(self):
        for count in (4, 6):
            table = diagram(count)
            self.assertTrue(diagrams.validate_table(table, count, {"Am"}))
            self.assertFalse(diagrams.validate_table(table, count, {"Em"}))
            table["meta"] = {}
            self.assertFalse(diagrams.validate_table(table, 10-count, {"Am"}))
            table["chords"][0]["html"] = "<svg></svg>"
            self.assertFalse(diagrams.validate_table(table, count, {"Am"}))

    @unittest.skipUnless(os.environ.get("SCORE_RENDER_TESTS") == "1", "requires MuseScore and Edge")
    def test_real_pdfs(self):
        with tempfile.TemporaryDirectory(prefix="排版验收 ") as folder:
            for kind, strings in (("violin", 0), ("piano", 0), ("jianpu", 0),
                                  ("guitar", 6), ("ukulele", 4)):
                with self.subTest(kind=kind):
                    out = render(kind, folder, diagram(strings) if strings else None)
                    with fitz.open(out) as doc:
                        self.assertEqual(doc.page_count, 2 if strings else 1)
                        text = "".join(doc[0].get_text().split())
                        self.assertIn("排版测试", text)
                        if strings:
                            page = doc[-1]
                            footer = "".join(page.get_text().split())
                            self.assertIn(f"{strings}弦", footer)
                            self.assertIn("EADGBE" if strings == 6 else "GCEA", footer)
                            self.assertIn("Am", footer)
                            self.assertGreater(len(page.get_drawings()), 2)
                        elif kind == "jianpu":
                            self.assertIn("0", text)
                            self.assertNotIn("Lower", text)
                        else:
                            self.assertIn("Upper", text)
                            self.assertEqual("Lower" in text, kind == "piano")
            log = io.StringIO()
            with redirect_stdout(log):
                out = render("ukulele", folder, diagram(6))
            self.assertIn("missing_chord_diagram", log.getvalue())
            with fitz.open(out) as doc:
                self.assertEqual(doc.page_count, 1)
