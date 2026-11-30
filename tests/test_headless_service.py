"""Consumer-visible workspace invariants shared by CLI and web."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from config.settings import Settings
from pipeline.document import PipelineStateError
from pipeline.service import PipelineService


class HeadlessWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "library").mkdir()
        environment = patch.dict("os.environ", {"NOVEL_PIPELINE_CONFIG_DIR": str(self.root / "config"),
                                                "NOVEL_PIPELINE_LIBRARY_DIR": str(self.root / "library")})
        environment.start()
        self.addCleanup(environment.stop)
        self.service = PipelineService(Settings.load())
        self.input = self.root / "story.txt"
        self.input.write_text("Chương 1: Mưa\nTrời mưa.\n\nChương 2\nTa là ai?\n\nChương 3\nNàng đi rồi.\n", encoding="utf-8")

    def perform(self, action, **options):
        return self.service.perform(action, options, cancel_event=Event(), progress=lambda *_: None)

    def load_normalized(self):
        self.perform("import", paths=[str(self.input)])
        self.perform("normalize")

    def unit(self, fingerprint=""):
        return self.service._prepare_unit("Truyện", fingerprint)[0]

    def test_failed_import_retains_editable_workspace_and_reports_missing_path(self):
        self.load_normalized()
        original = self.service.document
        with self.assertRaisesRegex(PipelineStateError, "missing.txt"):
            self.perform("import", paths=[str(self.root / "missing.txt")])
        self.assertIs(self.service.document, original)
        self.assertIn("Trời mưa", self.service.document.require_grouping_input())

    def test_edits_invalidate_authority_without_deleting_previous_outputs(self):
        self.load_normalized()
        files = [Path(self.unit().txt_path)]
        edited = self.service.document.normalized_text.replace("Trời mưa", "Mây tan")
        self.perform("edit", text=edited)
        self.assertEqual(self.service.document.require_grouping_input(), edited)
        with self.assertRaisesRegex(PipelineStateError, "Create chapter group"):
            self.service.document.require_chapter_groups()
        self.assertTrue(all(path.is_file() for path in files))
        with self.assertRaisesRegex(PipelineStateError, "nội dung khác"):
            self.unit()
        self.assertTrue(all(path.is_file() for path in files))

    def test_numeric_confirmation_belongs_to_exact_selected_size(self):
        self.input.write_text("Chương 1\nMột.\nChương 3\nBa.\nChương 5\nNăm.\n", encoding="utf-8")
        self.load_normalized()
        chapters = self.service.chapters()
        self.assertTrue(chapters["requires_confirmation"])
        self.assertEqual((chapters["first"], chapters["last"], chapters["missing"]), (1, 5, [2, 4]))
        for wrong in ("", "stale"):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(PipelineStateError, "xác nhận"):
                self.unit(wrong)
        self.assertFalse(any((self.root / "library").iterdir()))
        unit = self.unit(chapters["fingerprint"])
        self.assertEqual([group.range_label for group in self.service.document.chapter_groups], ["1-5"])
        self.assertEqual(Path(unit.output_dir), self.root / "library" / "truyen" / "T01-05")

    def test_session_restores_story_settings_not_global_account_configuration(self):
        self.load_normalized()
        self.assertIsNone(self.service.save_session({"tab": 2}))
        self.unit()
        self.service.settings.chapter_prefix = "Hồi {n}"
        self.service.settings.youtube_client_secrets_path = "/previous/account.json"
        session_id = self.service.save_session({"tab": 2, "cover_image": "/x/cover.png"})
        self.service.settings.chapter_prefix = "Chương {n}"
        self.service.settings.youtube_client_secrets_path = "/current/account.json"
        state = self.service.open_session(session_id)
        self.assertEqual(self.service.settings.chapter_prefix, "Hồi {n}")
        self.assertEqual(self.service.settings.youtube_client_secrets_path, "/current/account.json")
        self.assertEqual(session_id, "truyen/T01-03")
        self.assertEqual(state["ui_state"]["cover_image"], "/x/cover.png")
        self.assertEqual(state["normalized_text"], self.service.document.normalized_text)

    def test_downloads_exclude_unrelated_and_symlinked_job_files(self):
        self.load_normalized()
        group = self.unit()
        secret = self.root / "secret.json"
        secret.write_text('{"secret":"private"}', encoding="utf-8")
        folder = Path(group.output_dir)
        (folder / "unrelated.json").write_text("{}", encoding="utf-8")
        (folder / "tts_overrides.json").symlink_to(secret)
        paths = {row["path"] for row in self.service.output_files()}
        self.assertIn(str(Path(group.txt_path).resolve()), paths)
        self.assertNotIn(str(secret.resolve()), paths)
        self.assertNotIn(str((folder / "unrelated.json").resolve()), paths)

    def test_export_respects_encoding_filename_and_archive_layout_settings(self):
        import json
        import zipfile
        self.load_normalized()
        self.unit()
        self.service.settings.filename_template = "reader_{tag}.json"
        self.service.settings.export_encoding = "utf-16"
        text = self.service.document.require_grouping_input()
        txt = Path(self.perform("export", format="txt")["path"])
        self.assertEqual(txt.name, "reader_export.txt")
        self.assertEqual(txt.read_text(encoding="utf-16"), text)
        exported = Path(self.perform("export", format="json")["path"])
        self.assertEqual(json.loads(exported.read_text(encoding="utf-16"))["text"], text)
        zipped = self.perform("export", format="zip")["path"]
        with zipfile.ZipFile(zipped) as archive:
            for group in self.service.document.chapter_groups:
                self.assertEqual(archive.read(f"{group.slug}.txt"), Path(group.txt_path).read_bytes())

    def test_invalid_settings_leave_persisted_configuration_untouched(self):
        self.service.settings.save()
        path = self.root / "config" / "config.json"
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            self.service.update_settings({"min_chunk_chars": 1000, "max_chunk_chars": 700})
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaises(ValueError):
            self.service.update_settings({"dictionary_enabled": True})


if __name__ == "__main__":
    unittest.main()
