import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import fitz
import sheet_pipeline as sp
import library_ops as lib


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.png = self.root / "图.png"
        Image.new("RGB", (100, 140), "white").save(self.png)

    def test_output_unavailable(self):
        with self.assertRaises(ValueError):
            sp.run(str(self.png), self.root / "已移动", custom="图")
        with patch.object(sp.tempfile, "TemporaryDirectory", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                sp.run(str(self.png), self.root, custom="图")
        self.assertEqual(list(self.root.iterdir()), [self.png])

    def test_explicit_images_are_all_required(self):
        urls = ["https://example.org/1.png?a=b", "https://example.org/2.png"]
        data = self.png.read_bytes()
        with patch.object(sp, "download_bytes", side_effect=[data, data]) as download:
            out = sp.run(" ".join(urls), self.root, custom="双页")
            self.assertEqual([c.args[0] for c in download.call_args_list], urls)
            with fitz.open(out) as pdf:
                self.assertEqual(pdf.page_count, 2)
        with patch.object(sp, "download_bytes", side_effect=[data, OSError()]):
            with self.assertRaisesRegex(ValueError, "第 2"):
                sp.run(" ".join(urls), self.root, custom="双页")
        self.assertEqual(len(list(self.root.glob("*.pdf"))), 1)

    def test_web_filters_and_limits_after_selection(self):
        html = '<img class="avatar" src="https://example.org/bad.png">'
        html += '<img src="https://example.org/1.png?a=b&amp;c=d">'
        self.assertEqual(sp.extract_generic(html), ["https://example.org/1.png?a=b&c=d"])
        with patch.object(sp, "download_bytes", return_value=self.png.read_bytes()), \
             patch.object(sp, "is_score_candidate", side_effect=[False]*13 + [True, True, True]):
            self.assertEqual(len(sp.process_images(["u"]*14)), 1)
            with self.assertRaisesRegex(ValueError, "有效谱页"):
                sp.process_images(["u", "v"], max_pages=1)

    def test_fields_and_undo(self):
        src = self.root / "旧.pdf"
        with fitz.open() as doc:
            doc.new_page()
            doc.set_metadata({"author": "原作者"})
            doc.save(src)
        row = lib.inspect_library(str(self.root))[0]
        fields = dict(title="春日", artist="小林", album="晴空")
        pair = dict(root=row["root"], key=row["key"], old=src.name,
                    new="春日-小林-晴空.pdf", fields=fields)
        undo = lib.rename_items(str(self.root), [pair])["results"][0]["undo"]
        item = lib.get_library(str(self.root))[0]
        suggestion = lib.inspect_library(str(self.root))[0]
        for key, value in fields.items():
            self.assertEqual(item[key], value)
            self.assertEqual(suggestion["sug_" + key], value)
        self.assertFalse(suggestion["needs_rename"])
        src.write_bytes(b"conflict")
        self.assertFalse(lib.rename_items(str(self.root), [undo])["results"][0]["ok"])
        self.assertEqual(src.read_bytes(), b"conflict")
        src.unlink()
        self.assertTrue(lib.rename_items(str(self.root), [undo])["results"][0]["ok"])
        self.assertEqual(lib.read_pdf_metadata(str(src))["author"], "原作者")

    def test_installer_requires_digest_and_rechecks_cache(self):
        sha = hashlib.sha256(b"good").hexdigest()
        cache = self.root / ("ScoreStudio-" + sha + ".msi")
        cache.write_bytes(b"fake")
        with patch.object(sp.tempfile, "gettempdir", return_value=str(self.root)), \
             patch.object(sp, "_env_progress"), patch.object(sp, "_env_latest_musescore") as latest, \
             patch.object(sp, "_env_download_pkg", return_value="offline") as download, \
             patch.object(sp, "_env_run_elevated", return_value=0) as launch:
            latest.return_value = ("app.msi", "https://example.org", 4, "")
            self.assertFalse(sp._env_install_musescore(False)["ok"])
            download.assert_not_called()
            latest.return_value = ("app.msi", "https://example.org", 4, sha)
            self.assertFalse(sp._env_install_musescore(False)["ok"])
            download.assert_called_once()
            launch.assert_not_called()
            cache.write_bytes(b"good")
            self.assertTrue(sp._env_install_musescore(False)["ok"])
            launch.assert_called_once()
