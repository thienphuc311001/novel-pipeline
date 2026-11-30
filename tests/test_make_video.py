"""One file, one click, one MP4 (plan §5, spec §3–§5).

Every case runs the real PipelineService, JobManager and HTTP app with real
FFmpeg; only the Edge-TTS client is fake. The library is a temporary folder.
"""
from __future__ import annotations

import json
import os
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.web_only_support import STORY, FakeTtsClients, WebWorkspaceMixin, make_mp3, tts_clients, write_image

NAME = "bac_tong/BT01-03"


class MakeVideoTests(WebWorkspaceMixin, unittest.TestCase):
    def setUp(self):
        self.start_workspace()
        self.folder = self.library / "bac_tong" / "BT01-03"

    def load(self, text=STORY, name="Bắc Tống.txt"):
        folder = self.root / "input"
        folder.mkdir(exist_ok=True)
        source = folder / name
        source.write_text(text, encoding="utf-8")
        job = self.run_job("load", {"path": str(source)})
        return source, job["result"]

    def make_video(self, clients, *, expect="completed", **options):
        with tts_clients(clients):
            return self.run_job("make_video", self.make_video_options(**options), expect=expect, timeout=240)

    def fake_tts(self, **kwargs):
        return FakeTtsClients(make_mp3(self.root / "voice.mp3"), **kwargs)

    def test_load_reports_chapters_and_suggested_title_without_naming_a_session(self):
        _, result = self.load()
        chapters = result["chapters"]
        self.assertEqual((chapters["first"], chapters["last"], chapters["requires_confirmation"]), (1, 3, False))
        self.assertEqual(result["suggested_title"], "Bắc Tống")
        self.assertIsNone(self.state()["session_id"])
        self.assertEqual(list(self.library.iterdir()), [])

    def test_full_flow_writes_one_mp4_session_and_source_in_the_library(self):
        source, _ = self.load()
        clients = self.fake_tts()
        job = self.make_video(clients)
        result = job["result"]
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["session_id"], NAME)
        video = self.folder / "BT01-03.mp4"
        self.assertEqual(Path(result["video_path"]).resolve(), video.resolve())
        self.assertGreater(video.stat().st_size, 0)
        self.assertEqual((self.folder / "source" / source.name).read_bytes(), source.read_bytes())
        saved = json.loads((self.folder / "session.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["id"], saved["name"], saved["status"]), (NAME, "BT01-03", "video_done"))
        # Every voice is the fixed one (spec §6).
        self.assertTrue(clients.calls)
        self.assertTrue(all(voice == "vi-VN-HoaiMyNeural" for _, voice in clients.calls))
        # Progress is reported per step, and nothing lands next to the input.
        messages = [row["message"] for row in self.logs(job["id"])]
        for step in ("1/4", "2/4", "3/4", "4/4"):
            self.assertTrue(any(message.startswith(step) for message in messages), (step, messages))
        self.assertEqual(sorted(path.name for path in source.parent.iterdir()), [source.name])
        listed = self.client.get("/api/sessions").json()
        self.assertEqual([(row["id"], row["status"]) for row in listed], [(NAME, "video_done")])

    def test_missing_library_is_reported_and_nothing_is_created(self):
        self.load()
        missing = self.root / "Kingston" / "book" / "Novel"
        with patch.dict(os.environ, {"NOVEL_PIPELINE_LIBRARY_DIR": str(missing)}):
            job = self.make_video(self.fake_tts(), expect="failed")
        self.assertIn("Không tìm thấy thư mục thư viện", job["error"])
        self.assertIn("Ổ đĩa đã được gắn chưa?", job["error"])
        self.assertFalse((self.root / "Kingston").exists())
        self.assertEqual(list(self.library.iterdir()), [])

    def test_failed_chunk_pauses_then_fix_and_continue_regenerates_only_that_chunk(self):
        self.load()
        self.assertEqual(self.put_retry(), 200)
        clients = self.fake_tts(fail=lambda text: RuntimeError("service error") if "Trời mưa" in text else None)
        job = self.make_video(clients, expect="failed")
        result = job["result"]
        self.assertEqual(result["status"], "tts_incomplete", result)
        self.assertTrue(result["failures"])
        self.assertFalse((self.folder / "BT01-03.mp4").exists())
        saved = json.loads((self.folder / "session.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "tts_incomplete")

        order = result["failures"][0]["chunk_number"]
        count = len(clients.calls)
        with tts_clients(clients):
            self.run_job("edit_chunk", {"order": order, "text": "Đoạn đã sửa."})
        # "Chạy tiếp": the same options again; finished chunks are never synthesized again.
        job = self.make_video(clients)
        self.assertEqual(job["result"]["status"], "completed", job)
        self.assertEqual([text for text, _ in clients.calls[count:]], ["Đoạn đã sửa."])
        self.assertTrue((self.folder / "BT01-03.mp4").is_file())

    def test_transient_tts_failure_is_retried_and_the_video_is_made_without_a_click(self):
        self.load()
        self.assertEqual(self.put_retry(), 200)
        attempts = []

        def flaky(text):
            if "Trời mưa" in text:
                attempts.append(text)
                if len(attempts) <= 2:  # the first run and the first automatic round fail
                    return RuntimeError("service error")
            return None

        job = self.make_video(self.fake_tts(fail=flaky))
        self.assertEqual(job["result"]["status"], "completed", job)
        self.assertTrue((self.folder / "BT01-03.mp4").is_file())
        messages = [row["message"] for row in self.logs(job["id"])]
        self.assertTrue(any("tự thử lại lần 1/3" in message for message in messages), messages)

    def test_persistent_tts_failure_stops_after_the_automatic_rounds(self):
        self.load()
        self.assertEqual(self.put_retry(), 200)
        clients = self.fake_tts(fail=lambda text: RuntimeError("service error") if "Trời mưa" in text else None)
        job = self.make_video(clients, expect="failed")
        self.assertEqual(job["result"]["status"], "tts_incomplete")
        failing = [text for text, _ in clients.calls if "Trời mưa" in text]
        # The first run plus 3 automatic rounds; finished chunks are never requested again.
        self.assertEqual(len(failing), 1 + 3, failing)
        self.assertEqual(len(clients.calls) - len(failing), len({text for text, _ in clients.calls}) - 1)

    def test_delete_session_removes_its_library_folder_and_resets_the_open_workspace(self):
        source, _ = self.load()
        self.make_video(self.fake_tts())
        other = self.library / "bac_tong" / "keep.txt"
        other.write_text("x", encoding="utf-8")
        response = self.client.delete(f"/api/sessions/{NAME}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["current"], True)
        self.assertFalse(self.folder.exists())
        self.assertTrue(other.is_file())
        self.assertTrue(source.is_file())
        self.assertEqual(self.client.get("/api/sessions").json(), [])
        state = self.state()
        self.assertIsNone(state["session_id"])
        self.assertEqual(state["groups"], [])
        self.assertEqual(self.client.delete(f"/api/sessions/{NAME}").status_code, 422)
        self.assertEqual(self.client.delete("/api/sessions/not-valid").status_code, 422)

    def test_delete_session_leaves_the_story_folder_empty_removed_and_others_untouched(self):
        self.load()
        self.make_video(self.fake_tts())
        self.assertEqual(self.client.post("/api/sessions/new").status_code, 200)
        response = self.client.delete(f"/api/sessions/{NAME}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["current"])
        self.assertFalse((self.library / "bac_tong").exists())
        self.assertTrue(self.library.is_dir())

    def put_retry(self):
        return self.client.put("/api/settings", json={"tts_retry_count": 1, "tts_fallback_retry_count": 1}).status_code

    def test_rerun_of_a_finished_session_is_skipped(self):
        self.load()
        clients = self.fake_tts()
        self.make_video(clients)
        video = self.folder / "BT01-03.mp4"
        before = video.stat().st_mtime_ns
        count = len(clients.calls)
        job = self.make_video(clients)
        self.assertEqual(job["result"]["status"], "skipped", job)
        self.assertEqual(len(clients.calls), count)
        self.assertEqual(video.stat().st_mtime_ns, before)

    def test_new_images_are_used_instead_of_skipping_the_old_video(self):
        self.load()
        clients = self.fake_tts()
        self.make_video(clients)
        thumbnail = (self.folder / "thumbnail.jpg").read_bytes()
        visuals = (self.folder / "visuals.json").read_text(encoding="utf-8")
        count = len(clients.calls)
        other = write_image(self.root / "other-thumb.png", (1600, 900), (200, 40, 40))
        cover = write_image(self.root / "other-cover.png", (800, 800), (20, 160, 60))
        job = self.make_video(clients, thumbnail_image=other, cover_image=cover)
        self.assertEqual(job["result"]["status"], "completed", job)
        self.assertNotEqual((self.folder / "thumbnail.jpg").read_bytes(), thumbnail)
        self.assertNotEqual((self.folder / "visuals.json").read_text(encoding="utf-8"), visuals)
        self.assertEqual(len(clients.calls), count)  # audio is reused

    def test_changed_tts_plan_reruns_tts_instead_of_failing_forever(self):
        long = " ".join(f"Câu thứ {n} kể chuyện nàng đi qua cầu trong mưa." for n in range(1, 25))
        self.load(f"Chương 1\n{long}\n\nChương 2\n{long}\n\nChương 3\n{long}\n")
        clients = self.fake_tts()
        self.make_video(clients)
        plan = (self.folder / "tts_chunks.json").read_text(encoding="utf-8")
        count = len(clients.calls)
        response = self.client.put("/api/settings", json={"min_chunk_chars": 50, "max_chunk_chars": 200})
        self.assertEqual(response.status_code, 200, response.text)
        job = self.make_video(clients)
        self.assertEqual(job["result"]["status"], "completed", job)
        self.assertNotEqual((self.folder / "tts_chunks.json").read_text(encoding="utf-8"), plan)
        # Step 3 ran against the new plan (reusing unchanged audio) instead of being skipped.
        messages = [row["message"] for row in self.logs(job["id"])]
        self.assertIn("3/4 Âm thanh…", messages)
        self.assertEqual(len(clients.calls), count)

    def test_empty_library_setting_never_means_the_working_directory(self):
        self.load()
        with patch.dict(os.environ, {"NOVEL_PIPELINE_LIBRARY_DIR": ""}):
            self.assertEqual(self.client.put("/api/settings", json={"library_dir": ""}).status_code, 200)
            self.assertFalse(self.state()["story"]["library"]["ok"])
            job = self.make_video(self.fake_tts(), expect="failed")
            self.assertIn("Không tìm thấy thư mục thư viện", job["error"])
            self.assertEqual(self.client.get("/api/sessions").json(), [])
        self.assertFalse((Path.cwd() / "bac_tong").exists())

    def test_gaps_with_a_repeated_number_can_still_be_confirmed(self):
        # Load normalizes duplicates away; an edit can still leave 1, 2, 1, 5.
        self.load()
        bodies = ["Nàng đi qua cầu.", "Hắn trở về núi.", "Mưa rơi cả đêm.", "Gió thổi qua rừng."]
        text = "".join(f"Chương {n}\n{body}\n\n" for n, body in zip((1, 2, 1, 5), bodies))
        self.run_job("edit", {"text": text})
        chapters = self.state()["story"]["chapters"]
        self.assertTrue(chapters["requires_confirmation"], chapters)
        self.assertTrue(chapters["fingerprint"], chapters)
        self.assertFalse(chapters["error"], chapters)
        refused = self.make_video(self.fake_tts(), expect="failed")
        self.assertIn("Số chương bị hổng", refused["error"])
        self.assertEqual(list(self.library.iterdir()), [])
        job = self.make_video(self.fake_tts(), confirmation_fingerprint=chapters["fingerprint"])
        self.assertEqual(job["result"]["session_id"], "bac_tong/BT01-05")
        final = (self.library / "bac_tong" / "BT01-05" / "final.txt").read_text(encoding="utf-8")
        self.assertEqual(final, text)

    def test_chapter_gap_needs_the_shown_fingerprint(self):
        text = "".join(f"Chương {n}\nNàng đi qua cây cầu thứ {n} trong mưa.\n\n" for n in (1, 3, 5))
        _, result = self.load(text, "Thiếu chương.txt")
        chapters = result["chapters"]
        self.assertTrue(chapters["requires_confirmation"])
        refused = self.make_video(self.fake_tts(), expect="failed")
        self.assertIn("Số chương bị hổng", refused["error"])
        self.assertEqual(list(self.library.iterdir()), [])
        wrong = self.make_video(self.fake_tts(), expect="failed", confirmation_fingerprint="0" * 64)
        self.assertIn("Số chương bị hổng", wrong["error"])
        job = self.make_video(self.fake_tts(), confirmation_fingerprint=chapters["fingerprint"])
        self.assertEqual(job["result"]["session_id"], "bac_tong/BT01-05")
        self.assertTrue((self.library / "bac_tong" / "BT01-05" / "BT01-05.mp4").is_file())

    def test_same_name_resumes_same_content_and_refuses_different_content(self):
        self.load()
        clients = self.fake_tts()
        self.make_video(clients)
        video = self.folder / "BT01-03.mp4"
        before = video.read_bytes()
        # The same file opened again resumes the same session.
        self.load()
        self.assertEqual(self.make_video(clients)["result"]["status"], "skipped")
        # Different text with the same chapter range is refused; the old files stay.
        self.load(STORY.replace("rất to", "lất phất"), "Bắc Tống khác.txt")
        job = self.make_video(clients, expect="failed")
        self.assertIn("Đã có phiên BT01-03 với nội dung khác", job["error"])
        self.assertEqual(video.read_bytes(), before)
        self.assertEqual(sorted(path.name for path in (self.folder / "source").iterdir()), ["Bắc Tống.txt"])

    def test_cancel_during_tts_then_rerun_resumes(self):
        self.load()
        started, release = threading.Event(), threading.Event()

        async def gate(text):
            import asyncio
            if "Nàng đi rồi" in text:  # the last chapter's chunk
                started.set()
                while not release.is_set():
                    await asyncio.sleep(0.01)

        clients = FakeTtsClients(make_mp3(self.root / "voice.mp3"), gate=gate)
        with tts_clients(clients):
            job_id = self.submit("make_video", self.make_video_options())
            self.assertTrue(started.wait(60))
            self.stop(job_id)
            release.set()
            cancelled = self.wait(job_id, 120)
        self.assertEqual(cancelled["status"], "cancelled", cancelled)
        self.assertFalse((self.folder / "BT01-03.mp4").exists())
        planned = len(self.state()["groups"][0]["state"]["tts_plan"]["chunks"])

        resumed = self.fake_tts()
        job = self.make_video(resumed)
        self.assertEqual(job["result"]["status"], "completed", job)
        self.assertTrue((self.folder / "BT01-03.mp4").is_file())
        # Only what was unfinished at the cancel is synthesized again.
        self.assertTrue(any("Nàng đi rồi" in text for text, _ in resumed.calls), resumed.calls)
        self.assertLess(len(resumed.calls), planned)

    def test_the_three_images_and_title_are_remembered(self):
        self.load()
        options = self.make_video_options()
        with tts_clients(self.fake_tts()):
            job = self.run_job("make_video", options, timeout=240)
        # The images are kept with the session, not at the (staged) upload paths.
        expected = {key: Path(path) for key, path in job["result"]["images"].items()}
        for key, role in (("thumbnail_image", "thumbnail"), ("cover_image", "cover"), ("qr_image", "qr")):
            path = expected[key]
            self.assertEqual(path.parent, (self.folder / "images").resolve())
            self.assertTrue(path.name.startswith(f"{role}-") and path.suffix == ".png", path)
            self.assertEqual(path.read_bytes(), Path(options[key]).read_bytes(), key)
        self.assertEqual(job["result"]["images"], {key: str(path.resolve()) for key, path in expected.items()})
        settings = self.client.get("/api/settings").json()
        self.assertEqual(settings["last_thumbnail_image"], str(expected["thumbnail_image"].resolve()))
        self.assertEqual(settings["last_cover_image"], str(expected["cover_image"].resolve()))
        self.assertEqual(settings["qr_image_path"], str(expected["qr_image"].resolve()))
        self.assertEqual(settings["title_history"][0], "Bắc Tống")

    def test_session_images_survive_the_staged_uploads_disappearing(self):
        self.load()
        options = self.make_video_options()
        with tts_clients(self.fake_tts()):
            first = self.run_job("make_video", options, timeout=240)
        for key in ("thumbnail_image", "cover_image", "qr_image"):
            Path(options[key]).unlink()
        # "Chạy tiếp" with the remembered library copies still works and skips finished steps.
        with tts_clients(self.fake_tts()):
            again = self.run_job("make_video", {"title": "Bắc Tống", **first["result"]["images"]}, timeout=240)
        self.assertIn(again["result"]["status"], {"completed", "skipped"}, again)
        self.assertEqual(again["result"]["images"], first["result"]["images"])

    def test_invalid_options_are_rejected_before_a_job_starts(self):
        self.load()
        options = self.make_video_options()
        for broken in ({k: v for k, v in options.items() if k != "qr_image"},
                       {**options, "group_ids": ["x"]}, {**options, "title": 7}):
            with self.subTest(broken=sorted(broken)):
                response = self.client.post("/api/jobs", json={"action": "make_video", "options": broken})
                self.assertEqual(response.status_code, 422, response.text)
        missing = self.run_job("make_video", {**options, "cover_image": str(self.root / "missing.png")},
                               expect="failed")
        self.assertIn("ảnh bìa", missing["error"])


class RemovedActionsTests(WebWorkspaceMixin, unittest.TestCase):
    def setUp(self):
        self.start_workspace()

    def test_grouping_actions_and_multi_file_import_are_gone(self):
        source = self.root / "a.txt"
        source.write_text(STORY, encoding="utf-8")
        for action, options in (("group", {"title": "Bắc Tống", "size": 1}), ("delete_group", {"group_id": "x"}),
                                ("import", {"paths": [str(source), str(source)]}), ("load", {"path": ""}),
                                ("load", {"paths": [str(source)]})):
            with self.subTest(action=action, options=options):
                response = self.client.post("/api/jobs", json={"action": action, "options": options})
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get("/api/grouping", params={"size": 10}).status_code, 404)

    def test_a_folder_without_session_json_is_not_listed(self):
        folder = self.library / "xich_tam_tuan_thien" / "XTTT29-38"
        folder.mkdir(parents=True)
        self.assertEqual(self.client.get("/api/sessions").json(), [])


if __name__ == "__main__":
    unittest.main()
