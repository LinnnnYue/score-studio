import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

import fitz
from PIL import Image

import library_ops as lib
import sheet_pipeline as sp


class ExportSafety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = self.root / "图.png"
        Image.new("RGB", (200, 260), "white").save(self.image)
        self.pdf = self.root / "原件.pdf"
        with fitz.open() as doc:
            doc.new_page().insert_text((40, 40), "original text")
            doc.set_toc([[1, "chapter", 1]])
            doc.save(self.pdf)
        self.original = self.pdf.read_bytes()

    def test_same_name_keeps_source_and_previous_result(self):
        out = Path(sp.run(str(self.pdf), self.root, custom="原件"))
        before = out.read_bytes()
        second = Path(sp.run(str(self.image), self.root, custom="原件"))
        self.assertEqual(len({self.pdf, out, second}), 3)
        self.assertEqual(self.pdf.read_bytes(), self.original)
        self.assertEqual(out.read_bytes(), before)

    def test_bad_page_does_not_publish(self):
        bad = self.root / "bad.png"
        bad.write_bytes(b"bad")
        for item in [str(bad), "", str(self.root / "missing.pdf")]:
            with self.assertRaisesRegex(ValueError, "2/2"):
                sp.run(str(self.image) + chr(30) + item, self.root, custom="原件")
        self.assertEqual(list(self.root.glob("*.pdf")), [self.pdf])
        self.assertEqual(self.pdf.read_bytes(), self.original)
        self.assertFalse(list(self.root.glob(".score-stage-*")))

    def test_failed_renderer_keeps_pdf(self):
        self.assertFalse(sp.mxl2pdf("missing.exe", "empty.xml", str(self.pdf), 1))
        self.assertEqual(self.pdf.read_bytes(), self.original)

    def test_invalid_draft(self):
        with tempfile.TemporaryDirectory(dir=self.root) as stage:
            bad = Path(stage) / "原件.pdf"
            bad.write_bytes(b"invalid PDF")
            with self.assertRaises((ValueError, RuntimeError, fitz.FileDataError)):
                sp._publish_pdf(bad, self.root)
        self.assertEqual(self.pdf.read_bytes(), self.original)

    def test_cookie_is_not_forwarded(self):
        with patch("urllib.request.build_opener") as factory:
            open_url = factory.return_value.open
            open_url.return_value.__enter__.return_value.read.return_value = b"ok"
            open_url.return_value.__enter__.return_value.headers = {}
            for url in ("https://example.org/?ktvc8.com", "https://ktvc8.com.example.org",
                        "http://ktvc8.com", "https://ktvc8.com:8443"):
                sp.fetch_html(url, cookie="test=value")
                self.assertFalse(open_url.call_args.args[0].has_header("Cookie"))
            sp.fetch_html("https://www.ktvc8.com/", cookie="test=value")
            req = open_url.call_args.args[0]
            self.assertEqual(req.get_header("Cookie"), "test=value")
            redirected = urllib.request.HTTPRedirectHandler().redirect_request(
                req, None, 302, "redirect", {}, "https://example.org/")
            self.assertFalse(redirected.has_header("Cookie"))

    def test_cli_final_path(self):
        cmd = [sys.executable, "sheet_pipeline.py", "--input",
               str(self.image) + chr(30) + str(self.pdf), "--output-dir", str(self.root),
               "--name", "合并"]
        result = subprocess.run(cmd, capture_output=True, check=True)
        line = result.stdout.splitlines()[-1].decode()
        self.assertTrue(line.startswith("SCORE_RESULT="))
        path = Path(json.loads(line.split("=", 1)[1])["path"])
        with fitz.open(path) as doc:
            self.assertEqual(doc.page_count, 2)

    def test_inspection_bound_to_directory_and_version(self):
        other = self.root / "other"
        other.mkdir()
        peer = other / self.pdf.name
        peer.write_bytes(self.original)
        row = next(r for r in lib.inspect_library(str(self.root)) if r["rel"] == self.pdf.name)
        pair = dict(old=row["rel"], new="新.pdf", root=row["root"], key=row["key"])
        for directory, new in [(other, "新.pdf"), (self.root, "../越界.pdf"),
                               (self.root, "other/new.pdf"), (self.root, "new.txt")]:
            result = lib.rename_items(str(directory), [dict(pair, new=new)])
            self.assertFalse(result["results"][0]["ok"])
        self.assertEqual(peer.read_bytes(), self.original)
        self.pdf.write_bytes(self.original + b"\n")
        self.assertFalse(lib.rename_items(str(self.root), [pair])["results"][0]["ok"])
        self.assertTrue(self.pdf.exists())

    def test_batch_stdin_and_metadata(self):
        row = lib.inspect_library(str(self.root))[0]
        pair = dict(old=row["rel"], new="春日-小林-晴空.pdf", root=row["root"], key=row["key"],
                    fields=dict(title="春日", artist="小林", album="晴空"))
        data = json.dumps([pair] * 888, ensure_ascii=False).encode()
        result = subprocess.run([sys.executable, "library_ops.py", "rename", "--dir", str(self.root)],
                                input=data, capture_output=True, check=True)
        entries = json.loads(result.stdout)["results"]
        self.assertEqual(len(entries), 888)
        self.assertEqual(sum(x["ok"] for x in entries), 1)
        meta = lib.read_pdf_metadata(str(self.root / pair["new"]))
        self.assertEqual((meta["author"], meta["subject"]), ("小林", "晴空"))

    def test_warm_nested_image_index(self):
        folder = self.root / "nested"
        folder.mkdir()
        with fitz.open() as doc:
            doc.new_page()
            doc.save(folder / self.pdf.name)
        lib.build_index(str(self.root), with_text=True)
        with patch.object(lib, "_entry_for", wraps=lib._entry_for) as read:
            lib.build_index(str(self.root), with_text=True)
            read.assert_not_called()
