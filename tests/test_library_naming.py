"""Story/session naming and the library root (spec §2)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from config.settings import Settings
from pipeline.library import (
    LibraryError, abbreviation, chapter_range, require_library_dir, session_dir,
    session_id, session_name, split_session_id, story_slug,
)


class NamingTests(unittest.TestCase):
    def test_story_slug(self):
        cases = {
            "Xích Tâm Tuần Thiên": "xich_tam_tuan_thien",
            "Đấu Phá Thương Khung": "dau_pha_thuong_khung",
            "Võ Luyện Đỉnh Phong 2": "vo_luyen_dinh_phong_2",
            "  XTTT (Quyển 13) - Nguyên An ": "xttt_quyen_13_nguyen_an",
            "": "truyen",
            "!!!": "truyen",
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(story_slug(title), expected)

    def test_abbreviation(self):
        cases = {
            "Xích Tâm Tuần Thiên": "XTTT",
            "Đấu Phá": "DP",
            "Võ Luyện Đỉnh Phong 2": "VLDP2",
            "": "TRUYEN",
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(abbreviation(title), expected)

    def test_chapter_range_padding(self):
        self.assertEqual(chapter_range(1, 10), "01-10")
        self.assertEqual(chapter_range(29, 38), "29-38")
        self.assertEqual(chapter_range(95, 120), "095-120")
        self.assertEqual(chapter_range(101, 150), "101-150")
        self.assertEqual(chapter_range(3, 3), "03-03")

    def test_session_name_and_id(self):
        self.assertEqual(session_name("Xích Tâm Tuần Thiên", 1, 10), "XTTT01-10")
        sid = session_id("Xích Tâm Tuần Thiên", 1, 10)
        self.assertEqual(sid, "xich_tam_tuan_thien/XTTT01-10")
        self.assertEqual(split_session_id(sid), ("xich_tam_tuan_thien", "XTTT01-10"))

    def test_invalid_session_ids_rejected(self):
        for bad in ("", "XTTT01-10", "../etc/XTTT01-10", "xich/../XTTT01-10", "Xich/XTTT01-10",
                    "xich/xttt01-10", "xich/XTTT", "a" * 81 + "/XTTT01-10", "xich/XTTT01-10/x", 7):
            with self.subTest(bad=bad), self.assertRaises(LibraryError):
                split_session_id(bad)


class LibraryDirTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop("NOVEL_PIPELINE_LIBRARY_DIR", None)

    def test_env_override_and_session_dir(self):
        with mock.patch.dict(os.environ, {"NOVEL_PIPELINE_LIBRARY_DIR": self.tmp.name}):
            root = require_library_dir(Settings())
        self.assertEqual(root, Path(self.tmp.name).resolve())
        self.assertEqual(session_dir(root, "Xích Tâm Tuần Thiên", 1, 10),
                         root / "xich_tam_tuan_thien" / "XTTT01-10")

    def test_default_library_dir(self):
        self.assertEqual(Settings().library_dir, "/mnt/Kingston/book/Novel")

    def test_missing_library_is_refused_without_creating_it(self):
        missing = Path(self.tmp.name) / "Kingston" / "book"
        settings = Settings(library_dir=str(missing))
        with self.assertRaises(LibraryError) as caught:
            require_library_dir(settings)
        self.assertIn("Không tìm thấy thư mục thư viện", str(caught.exception))
        self.assertIn("Ổ đĩa đã được gắn chưa?", str(caught.exception))
        self.assertFalse(missing.exists())

    def test_file_instead_of_folder_is_refused(self):
        path = Path(self.tmp.name) / "file"
        path.write_text("x")
        with self.assertRaises(LibraryError):
            require_library_dir(Settings(library_dir=str(path)))


if __name__ == "__main__":
    unittest.main()
