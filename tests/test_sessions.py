"""Session restart, provenance, atomic persistence and web session restoration tests."""
import os
import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from config.settings import Settings
from media.groups import write_groups, save_job_state
from pipeline.document import PipelineDocument, SourceFile, Diagnostic
from pipeline.sessions import SessionError, SessionStore, document_to_dict, missing_artifacts
from tests.test_chapter_groups import document_for
from tests import test_youtube_pipeline as youtube_fixture
from tests.web_only_support import FakeTtsClients, WebWorkspaceMixin, make_mp3, tts_clients


class SessionTests(WebWorkspaceMixin, unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "library").mkdir()
        self.store = SessionStore(self.root / "library")
        self.settings = Settings(channel_intro_enabled=False)

    def ready_document(self):
        fixture = youtube_fixture.YouTubePipelineTests()
        fixture.root = self.root
        return fixture.ready_document()

    # Web sessions: the real application, JobManager, SessionStore and global config.
    def web(self):
        self.start_workspace()
        self.store = self.service.sessions

    def save(self, ui):
        response = self.client.post("/api/sessions", json={"ui": ui})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def open(self, session_id):
        return self.client.post(f"/api/sessions/{session_id}/open")

    def ready_groups(self):
        self.import_story()
        ids = [self.unit_story().group_id]
        self.video_ready()
        return ids

    def test_roundtrip_retains_text_types_and_validated_media(self):
        document = self.ready_document()
        document.source_bytes = b"\xff\x00source"
        document.source_files = [SourceFile("input.txt", text="Original full text")]
        document.diagnostics = [Diagnostic("fixture", message="Tiếng Việt")]
        session_id = self.store.save(document, {}, {"tab": 3}, "truyen/T01-02")
        restored, _, ui = self.store.load(session_id)
        self.assertEqual(document_to_dict(restored), document_to_dict(document))
        self.assertEqual(restored.source_files[0].text, "Original full text")
        self.assertEqual(restored.require_step5_outputs(), document.require_step5_outputs())
        self.assertEqual(ui["tab"], 3)
        Path(document.video_path).write_bytes(b"changed media")
        from pipeline.document import PipelineStateError
        with self.assertRaises(PipelineStateError):
            restored.require_step5_outputs()

    def test_atomic_failure_preserves_previous_session(self):
        document = PipelineDocument()
        document.original_input_text = "Saved text"
        session_id = self.store.save(document, {}, {"tab": 0}, "truyen/T01-02")
        document.original_input_text = "New text"
        with patch("media.artifacts.os.replace", side_effect=OSError("disk unavailable")):
            with self.assertRaises(SessionError):
                self.store.save(document, {}, {"tab": 1}, session_id)
        restored, _, _ = self.store.load(session_id)
        self.assertEqual(restored.original_input_text, "Saved text")
        self.assertFalse(list(self.store.root.rglob("*.tmp")))

    def test_corrupt_sessions_and_traversal_are_rejected(self):
        (self.store.root / "a" / "B01-02").mkdir(parents=True)
        (self.store.root / "a" / "B01-02" / "session.json").write_text("{")
        self.assertEqual(self.store.list_sessions(), [])
        for bad in ("../escape", "a/../B01-02", "0" * 32, "A/B01-02"):
            with self.subTest(bad=bad), self.assertRaises(SessionError):
                self.store.load(bad)
            with self.subTest(bad=bad), self.assertRaises(SessionError):
                self.store.save(PipelineDocument(), {}, {}, bad)
        document = PipelineDocument()
        session_id = self.store.save(document, {}, {"tab": 0}, "truyen/T01-02")
        path = self.store.root / "truyen" / "T01-02" / "session.json"
        payload = json.loads(path.read_text())
        payload["ui"]["tab"] = []
        path.write_text(json.dumps(payload))
        with self.assertRaises(SessionError):
            self.store.load(session_id)

    def test_group_snapshot_recovers_newer_completed_job_state(self):
        document = document_for("Chương 1\nA.\nChương 2\nB.", self.root)
        groups = write_groups(document, self.settings, document.job_title, 2)
        session_id = self.store.save(document, {}, {"tab": 2}, "truyen/T01-02")
        groups[0].state["tts_status"] = "Completed"
        save_job_state(groups[0])
        restored, _, _ = self.store.load(session_id)
        self.assertEqual(restored.chapter_groups[0].state["tts_status"], "Completed")
        self.assertEqual(restored.require_chapter_groups(), document.require_chapter_groups())

    def test_multi_group_snapshot_is_refused_with_clear_error(self):
        document = document_for("Chương 1\nA.\nChương 2\nB.", self.root)
        write_groups(document, self.settings, document.job_title, 1)
        session_id = self.store.save(document, {}, {}, "truyen/T01-02")
        with self.assertRaisesRegex(SessionError, "nhiều nhóm"):
            self.store.load(session_id)

    def test_listing_reports_name_status_and_folder(self):
        document = document_for("Chương 1\nA.\nChương 2\nB.", self.root)
        groups = write_groups(document, self.settings, document.job_title, 2)
        self.store.save(document, {}, {}, "truyen/T01-02")
        groups[0].state["tts_status"] = "TTS Incomplete"
        self.store.save(document, {}, {}, "khac/K03-04")
        rows = {row["id"]: row for row in self.store.list_sessions()}
        self.assertEqual(rows["truyen/T01-02"]["name"], "T01-02")
        self.assertEqual(rows["truyen/T01-02"]["status"], "ready")
        self.assertEqual(rows["khac/K03-04"]["status"], "tts_incomplete")
        self.assertEqual(rows["khac/K03-04"]["folder"], str(self.root / "library" / "khac" / "K03-04"))

    def test_missing_library_lists_nothing_and_refuses_saving(self):
        store = SessionStore(self.root / "unmounted")
        self.assertEqual(store.list_sessions(), [])
        with self.assertRaisesRegex(SessionError, "Ổ đĩa đã được gắn chưa"):
            store.save(PipelineDocument(), {}, {}, "truyen/T01-02")
        self.assertFalse((self.root / "unmounted").exists())


    def test_close_and_reopen_at_step4_without_repeating_previous_stages(self):
        self.web()
        default_rate = self.service.settings.tts_rate
        self.ready_groups()
        response = self.client.put("/api/settings", json={"tts_rate": 180})
        self.assertEqual(response.status_code, 200, response.text)
        draft = {"screen": "video", "metadata": {"title": "", "description": "Mô tả chưa upload", "contains_synthetic_media": True}}
        session_id = self.save({"tab": 3, "web_draft": draft})
        before = self.state()
        self.close_app()
        self.assertEqual(self.store.list_sessions()[0]["status"], "video_done")
        self.assertEqual(session_id, "bac_tong/BT01-03")
        # Global account configuration changes while the application is closed.
        settings = Settings.load()
        settings.tts_rate = default_rate
        settings.youtube_client_secrets_path = "current-global-client.json"
        settings.save(settings._loaded_config_path)
        self.open_app()
        response = self.open(session_id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/jobs").json(), [])
        restored = self.state()
        self.assertEqual(self.service.settings.tts_rate, 180)
        self.assertEqual(self.service.settings.youtube_client_secrets_path, "current-global-client.json")
        self.assertEqual((restored["normalized_text"], restored["stages"]), (before["normalized_text"], before["stages"]))
        self.assertEqual(restored["groups"], before["groups"])
        self.assertEqual(restored["missing_artifacts"], [])
        self.assertEqual(restored["ui_state"]["web_draft"], draft)
        audiobook = restored["groups"][0]["state"]["audiobook"]["path"]
        self.assertIn(audiobook, [row["path"] for row in restored["outputs"]])

    def test_multiple_sessions_restore_edited_text(self):
        self.web()
        self.import_story()
        self.run_job("edit", {"text": "Chương 1\nĐã sửa.\nChương 2\nB."})
        ids = [self.unit_story().group_id]
        first_id = self.save({"tab": 3, "web_draft": {"screen": "run"}})
        self.assertEqual(self.client.post("/api/sessions/new").status_code, 200)
        self.import_story("Chương 7\nMột câu chuyện khác hẳn, kể về một người lữ khách đi qua núi.\n", name="Khác.txt")
        self.unit_story(title="Truyện Khác")
        second_id = self.save({"tab": 0})
        response = self.open(first_id)
        self.assertEqual(response.status_code, 200, response.text)
        state = self.state()
        self.assertEqual(state["normalized_text"], "Chương 1\nĐã sửa.\nChương 2\nB.")
        self.assertEqual(state["ui_state"]["web_draft"]["screen"], "run")
        self.assertEqual([group["group_id"] for group in state["groups"]], ids)
        self.assertEqual((first_id, second_id), ("bac_tong/BT01-02", "truyen_khac/TK07-07"))
        self.assertEqual(len(self.client.get("/api/sessions").json()), 2)
        self.assertFalse((self.config_dir / "sessions").exists())

    def test_missing_media_keeps_text_and_reports_missing_files(self):
        self.web()
        self.ready_groups()
        session_id = self.save({"tab": 3})
        self.assertIsNotNone(session_id)
        before = self.state()
        audiobook = before["groups"][0]["state"]["audiobook"]["path"]
        self.close_app()
        Path(audiobook).unlink()
        self.open_app()
        response = self.open(session_id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/jobs").json(), [])
        state = self.state()
        self.assertEqual(state["original_text"], before["original_text"])
        self.assertIn(audiobook, state["missing_artifacts"])
        self.assertNotIn(audiobook, [row["path"] for row in state["outputs"]])

    def test_busy_session_cannot_be_replaced(self):
        self.web()
        self.import_story()
        ids = [self.unit_story().group_id]
        started, release = threading.Event(), threading.Event()

        async def gate(text):
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.01)

        with tts_clients(FakeTtsClients(make_mp3(self.root / "voice.mp3"), gate=gate)):
            job_id = self.submit("tts", {})
            self.assertTrue(started.wait(30))
            for request in (lambda: self.open("bac_tong/BT01-03"), lambda: self.client.post("/api/sessions/new")):
                response = request()
                self.assertEqual(response.status_code, 409, response.text)
            self.assertIn("Chương 1: Mưa", self.state()["original_text"])
            release.set()
            self.assertEqual(self.wait(job_id)["status"], "completed")

    def test_failed_save_retains_document_and_previous_session(self):
        self.web()
        self.import_story()
        self.unit_story()
        session_id = self.save({"tab": 1})
        path = self.store.root / session_id / "session.json"
        # The edit job autosaves; that saved session is what a failed save must not damage.
        self.run_job("edit", {"text": "Unsaved edits"})
        saved = path.read_bytes()
        with patch("media.artifacts.os.replace", side_effect=OSError("Disk full")):
            response = self.client.post("/api/sessions", json={"ui": {"tab": 2}})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("Disk full", response.json()["detail"])
        state = self.state()
        self.assertEqual((state["normalized_text"], state["session_id"]), ("Unsaved edits", session_id))
        self.assertEqual(path.read_bytes(), saved)
        self.assertFalse(list(self.store.root.rglob("*.tmp")))

    def test_empty_startup_does_not_create_sessions_and_autosave_updates_one_id(self):
        self.web()
        self.assertEqual(self.client.get("/api/sessions").json(), [])
        self.close_app()
        self.assertEqual(self.store.list_sessions(), [])
        self.open_app()
        self.store = self.service.sessions
        self.import_story()
        # Loading and editing alone never write a session; make_video names it.
        self.assertIsNone(self.state()["session_id"])
        self.assertEqual(self.store.list_sessions(), [])
        self.unit_story()
        session_id = self.state()["session_id"]
        self.assertEqual(session_id, "bac_tong/BT01-03")
        self.run_job("edit", {"text": "User edits"})
        restored, settings, _ = self.store.load(session_id)
        self.assertEqual(restored.normalized_text, "User edits")
        self.assertEqual(len(self.store.list_sessions()), 1)
        self.assertNotIn("youtube_client_secrets_path", settings)
        self.assertNotIn("youtube_title_tags", settings)

    def test_reopening_older_session_keeps_latest_uploaded_story_tags(self):
        self.web()
        self.import_story()
        self.unit_story()
        self.service.settings.remember_uploaded_title_tags("Truyện A", ["old"])
        session_id = self.save({"tab": 0})
        self.service.settings.remember_uploaded_title_tags("Truyện A", ["latest"])
        response = self.open(session_id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.service.settings.tags_for_uploaded_title("Truyện A"), ["latest"])
        self.assertEqual(self.state()["youtube_tags"]["history"]["Truyện A"], ["latest"])

    def test_reopening_youtube_page_preserves_unuploaded_tag_draft(self):
        self.web()
        self.import_story()
        self.unit_story()
        self.service.settings.remember_uploaded_title_tags("Bắc Tống", ["tag đã upload"])
        draft = {"screen": "youtube", "tagsText": "tag mới chưa upload", "tagsEdited": True,
                 "metadata": {"title": "", "tags": ["tag mới chưa upload"]}}
        session_id = self.save({"tab": 4, "web_draft": draft})
        self.close_app()
        self.open_app()
        response = self.open(session_id)
        self.assertEqual(response.status_code, 200, response.text)
        state = self.state()
        self.assertEqual(state["ui_state"]["web_draft"], draft)
        self.assertEqual(state["ui_state"]["tab"], 4)
        self.assertEqual(state["youtube_tags"]["current"], ["tag đã upload"])


if __name__ == "__main__":
    unittest.main()


class LibraryIsolationTests(unittest.TestCase):
    def test_tests_refuse_an_inherited_real_library(self):
        import tests
        with patch.dict(os.environ, {"NOVEL_PIPELINE_LIBRARY_DIR": "/mnt/Kingston/book/Novel/x"}):
            with self.assertRaises(RuntimeError):
                tests._isolate_library()
