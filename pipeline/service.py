"""Shared local pipeline orchestration; neither CLI nor HTTP imports Qt."""
from __future__ import annotations

import json
import tempfile
import zipfile
from dataclasses import asdict
from pathlib import Path
from threading import Event
from typing import Callable

from chapters import NormalizeOptions, build_patterns, detect_headers_in_text, normalize_chapters
from config.settings import Settings
from media.artifacts import atomic_write_text, require_artifact_root, slugify_job_name
from media.artifacts import sha256_file, sha256_text
from media.groups import chapter_summary, check_single_unit, write_single_unit
from pipeline.document import PipelineDocument, PipelineStateError, StageKey
from pipeline.library import (
    LibraryError, library_root, require_library_dir, session_dir, session_id as story_session_id,
    session_name as story_session_name,
)
from pipeline.loader import insert_missing_headers, load_paths
from pipeline.sessions import SessionStore, missing_artifacts

# Match desktop sessions: account configuration and preferences stay global.
GLOBAL_SETTINGS = {
    "youtube_client_secrets_path", "title_history", "youtube_title_tags", "window_geometry",
    "font_size", "max_log_lines", "last_input_dir", "library_dir", "last_thumbnail_image", "last_cover_image",
    "qr_image_path",
}


def load_document(path: str, settings: Settings):
    """Load one TXT file or one ZIP archive (its entries in natural order)."""
    if not isinstance(path, str) or not path.strip():
        raise PipelineStateError("Select one TXT or ZIP input.")
    paths = [path]
    result = load_paths(paths, chain=settings.encoding_chain, sort_mode="natural")
    if settings.auto_insert_headers:
        patterns = build_patterns(settings)

        def header_numbers(text):
            return [item[1] for item in detect_headers_in_text(text, patterns)]

        result.files, inserted = insert_missing_headers(
            result.files, has_header=lambda text: bool(header_numbers(text)),
            prefix=settings.auto_insert_prefix, continuous=settings.continuous_numbering,
            detect_max_number=lambda text: max(header_numbers(text), default=None),
        )
        result.diagnostics.extend(inserted)
    document = PipelineDocument()
    first = Path(paths[0]).expanduser().resolve()
    document.load_original_input(
        result.text, source_path=str(first),
        input_directory=str(first if first.is_dir() else first.parent),
    )
    document.source_files = result.files
    document.source_encoding = ", ".join(result.encodings_used)
    document.entry_names = [source.name for source in result.files]
    document.merge_order = list(document.entry_names)
    document.diagnostics.extend(result.diagnostics)
    document.set_job_identity(first.stem or "Novel Title", "")
    return document, result


def normalize_document(document: PipelineDocument, settings: Settings):
    """Commit canonical normalization or withdraw a failed previous result."""
    if not document.original_input_text:
        raise PipelineStateError("No text loaded. Load files first.")
    try:
        chapters, report, diagnostics = normalize_chapters(
            document.original_input_text, build_patterns(settings),
            NormalizeOptions.from_settings(settings), source_name="merged",
        )
        document.set_normalized_output(chapters)
        document.diagnostics.extend(diagnostics)
        document.stage(StageKey.NORMALIZE).touch(
            f"{len(document.source_files)} sources", f"{len(chapters)} chapters", report.to_dict(),
        )
        return report
    except Exception as error:
        document.normalized_text = None
        document.cleaned_text = None
        document.filtered_output = None
        document.chunks = []
        document.stage(StageKey.NORMALIZE).fail(str(error))
        raise


class PipelineService:
    """One workspace. Callers serialize mutation and publish completed snapshots."""

    # make_video re-runs TTS for chunks that still failed (network/service errors are
    # usually transient) before pausing for a manual fix; finished chunks are reused.
    TTS_AUTO_RETRIES = 3
    TTS_RETRY_DELAY_SECONDS = 5.0

    def __init__(self, settings=None, document=None):
        self.settings = settings if settings is not None else Settings.load()
        self.document = document if document is not None else PipelineDocument()
        self.session_id = None
        self.ui_state = {}
        self._chapter_cache = (None, None)

    @property
    def sessions(self):
        # Follows library_dir edits; an unmounted drive simply lists nothing.
        return SessionStore(library_root(self.settings))

    def chapters(self):
        """Chapter range and confirmation facts for the loaded story, cached per text."""
        text, _ = self.document.grouping_input_text()
        if not text:
            return None
        key = (self.document.normalized_revision, len(text), hash(text))
        if self._chapter_cache[0] != key:
            try:
                value = chapter_summary(text, self.settings)
            except (PipelineStateError, ValueError) as error:
                value = {"error": str(error), "first": None, "last": None, "count": 0, "expected_count": 0,
                         "requires_confirmation": False, "missing": [], "gap_detail": "", "warnings": [],
                         "fingerprint": ""}
            self._chapter_cache = (key, value)
        return dict(self._chapter_cache[1])

    def library_status(self):
        root = library_root(self.settings)
        try:
            return {"path": str(require_library_dir(self.settings)), "ok": True, "error": ""}
        except LibraryError as error:
            return {"path": str(root), "ok": False, "error": str(error)}

    def suggested_title(self):
        if self.document.job_title and self.session_id:
            return self.document.job_title
        return self.settings.title_history[0] if self.settings.title_history else self.document.job_title

    def snapshot(self):
        document = self.document
        text, _ = document.grouping_input_text()
        groups = []
        for group in document.chapter_groups:
            row = asdict(group)
            folder = Path(group.output_dir)
            try:
                plan = json.loads((folder / "tts_chunks.json").read_text(encoding="utf-8"))
                if isinstance(plan, dict) and plan.get("group_id") == group.group_id:
                    row["state"]["tts_plan"] = plan
            except (OSError, ValueError):
                pass
            from media.youtube import load_upload_state
            try:
                row["state"]["youtube"] = load_upload_state(folder)
            except (RuntimeError, ValueError):
                # Invalid saved recovery state is visible, never implicitly trusted.
                row["state"]["youtube"] = {"status": "Invalid", "error": "Invalid saved upload state."}
            groups.append(row)
        chapters = self.chapters()
        return {
            "title": document.job_title, "source_path": document.source_path,
            "input_directory": document.input_directory,
            "original_text": document.original_input_text, "normalized_text": document.normalized_text,
            "youtube_tags": {
                "current": self.settings.tags_for_uploaded_title(document.job_title),
                "history": dict(self.settings.youtube_title_tags),
            },
            "text": text, "chapters": [row.to_dict() for row in document.chapters],
            "sources": [row.to_dict() for row in document.source_files], "groups": groups,
            "stages": {key: value.to_dict() for key, value in document.stage_status.items()},
            "diagnostics": [row.to_dict() for row in document.diagnostics],
            "story": {"chapters": chapters, "suggested_title": self.suggested_title(),
                      "library": self.library_status(),
                      "session_name": self.session_id.split("/", 1)[1] if self.session_id else None},
            "outputs": self.output_files(),
            "session_id": self.session_id, "ui_state": dict(self.ui_state),
            "missing_artifacts": missing_artifacts(document),
        }

    def output_files(self):
        """Only explicitly registered job/preview/export files are downloadable."""
        document = self.document
        candidates = set()

        def add(path, root=None):
            path = Path(path)
            actual = path.resolve()
            if (root is None or actual.is_relative_to(Path(root).resolve())) and actual.is_file():
                candidates.add(actual)

        if document.group_manifest_path:
            path = Path(document.group_manifest_path)
            add(path, path.parent)
        for group in document.chapter_groups:
            root = Path(group.output_dir)
            for name in ("final.txt", "final.json", "tts_chunks.json", "tts_overrides.json", "job_state.json",
                         "youtube_upload.json", "thumbnail.jpg", "audiobook.mp3", "video_timeline.json",
                         "visuals.json", f"{group.slug}.mp4"):
                add(root / name, root)
            for directory, suffixes in (("audio_chunks", {".mp3", ".json"}),
                                        ("render_pages", {".png", ".json"}),
                                        ("visuals", {".png", ".jpg", ".jpeg", ".webp", ".bmp"})):
                for path in (root / directory).glob("*"):
                    if path.suffix.lower() in suffixes and not path.name.startswith("."):
                        add(path, root)
        if document.step3_artifacts:
            bundle = document.step3_artifacts
            for path in (bundle.txt_path, bundle.json_path, document.thumbnail_path, document.audiobook_path,
                         document.video_path):
                if path:
                    add(path, bundle.output_dir)
        for value in document.metadata.get("web_outputs", []):
            add(value)
        outputs = []
        for path in sorted(candidates):
            try:
                outputs.append({"path": str(path), "name": path.name, "size": path.stat().st_size})
            except OSError:
                continue
        return outputs

    def update_settings(self, data):
        from config.validation import validate_settings
        settings = validate_settings({**self.settings.to_dict(), **data})
        path = getattr(self.settings, "_loaded_config_path", None)
        settings.save(path)
        if path is not None:
            settings._loaded_config_path = path
        self.settings = settings
        self._chapter_cache = (None, None)  # chapter patterns may have changed
        return settings.to_dict()

    def save_session(self, ui=None):
        if ui is not None:
            self.ui_state = dict(ui)
        if self.session_id is None:
            # A session exists on disk only once make_video names it (spec §2.4).
            return None
        values = {key: value for key, value in self.settings.to_dict().items() if key not in GLOBAL_SETTINGS}
        self.session_id = self.sessions.save(self.document, values, self.ui_state, self.session_id)
        return self.session_id

    def open_session(self, session_id):
        document, values, ui = self.sessions.load(session_id)
        if self.document.original_input_text or self.document.chapter_groups:
            self.save_session()
        merged = self.settings.to_dict()
        merged.update({key: value for key, value in values.items() if key not in GLOBAL_SETTINGS})
        path = getattr(self.settings, "_loaded_config_path", None)
        self.settings = Settings.from_dict(merged)
        if path is not None:
            self.settings._loaded_config_path = path
        self.document, self.ui_state, self.session_id = document, ui, session_id
        self._chapter_cache = (None, None)
        return self.snapshot()

    def delete_session(self, session_id):
        """Delete a session and its whole library folder (media, source copy, session.json)."""
        current = session_id == self.session_id
        folder = self.sessions.delete(session_id)
        if current:
            # Never save the deleted session back: start a blank workspace instead.
            self.document, self.ui_state, self.session_id = PipelineDocument(), {}, None
            self._chapter_cache = (None, None)
        return {"deleted": str(folder), "current": current}

    def new_session(self):
        if self.document.original_input_text or self.document.chapter_groups:
            self.save_session()
        self.document, self.ui_state, self.session_id = PipelineDocument(), {}, None
        return self.snapshot()

    def perform(self, action: str, options: dict, *, cancel_event: Event, progress: Callable):
        if cancel_event.is_set():
            return {"cancelled": True}
        progress(0, 1, action)
        if action in {"import", "load"}:
            paths = [options["path"]] if action == "load" else options.get("paths", [])
            if not isinstance(paths, list) or len(paths) != 1:
                raise PipelineStateError("Chỉ chọn đúng một file bản thảo (TXT hoặc ZIP).")
            document, loaded = load_document(paths[0], self.settings)
            if not document.original_input_text:
                details = "; ".join(row.message for row in loaded.diagnostics)
                raise PipelineStateError("No readable text in selected inputs." + (" " + details if details else ""))
            if cancel_event.is_set():
                return {"cancelled": True}
            if self.document.original_input_text or self.document.chapter_groups:
                self.save_session()
            self.document, self.session_id, self.ui_state = document, None, {}
            self.settings.last_input_dir = document.input_directory
            self.settings.save(getattr(self.settings, "_loaded_config_path", None))
            result = {"summary": loaded.summary()}
            if action == "load":
                if cancel_event.is_set():
                    return {"cancelled": True}
                progress(0, 1, "Đang chuẩn hóa và nhận diện chương…")
                normalize_document(self.document, self.settings)
                chapters = self.chapters()
                if chapters is None:
                    raise PipelineStateError("File không có nội dung đọc được sau khi chuẩn hóa.")
                if chapters.get("error") and chapters.get("first") is None:
                    raise PipelineStateError(chapters["error"])
                result.update(chapters=chapters, suggested_title=self.suggested_title())
        elif action == "make_video":
            result = self._make_video(options, cancel_event, progress)
        elif action == "normalize":
            report = normalize_document(self.document, self.settings)
            result = {"report": report.to_dict()}
        elif action == "edit":
            if self.document.normalized_text is None:
                raise PipelineStateError("Normalize input before editing its output.")
            text = options.get("text")
            if not isinstance(text, str):
                raise ValueError("Edited text must be a string.")
            self.document.set_normalized_edit(text)
            from pipeline.document import derive_chapters_from_text
            self.document.chapters = derive_chapters_from_text(text, build_patterns(self.settings))
            result = {"revision": self.document.normalized_revision}
        elif action == "export":
            result = self._export(options.get("format", "txt"))
        else:
            from pipeline.media_service import MEDIA_ACTIONS, execute_media
            if action not in MEDIA_ACTIONS:
                raise ValueError(f"Unknown pipeline action: {action}")
            result = execute_media(action, self.document, self.settings, options,
                                   cancel_event=cancel_event, progress=progress)
            if action == "preview" and result.get("path"):
                outputs = self.document.metadata.setdefault("web_outputs", [])
                path = str(Path(result["path"]).resolve())
                if path not in outputs:
                    outputs.append(path)
        if not result.get("cancelled"):
            status = result.get("status")
            progress(1, 1, "Còn đoạn TTS lỗi" if status in {"partial", "tts_incomplete"}
                     else "Chưa xong" if status == "failed" else "Đã hoàn thành")
        return result

    def _remember(self, title, options):
        self.settings.title_history = [title, *[item for item in self.settings.title_history if item != title]]
        if not options:
            self.settings.save(getattr(self.settings, "_loaded_config_path", None))
            return
        self.settings.last_thumbnail_image = options["thumbnail_image"]
        self.settings.last_cover_image = options["cover_image"]
        self.settings.qr_image_path = options["qr_image"]
        self.settings.save(getattr(self.settings, "_loaded_config_path", None))

    def _make_video(self, options, cancel_event, progress):
        """Whole story → one MP4 in the library; every step resumes (spec §3)."""
        title = str(options.get("title", "")).strip()
        if not title:
            raise PipelineStateError("Nhập tên truyện.")
        images = {}
        for name, label in (("thumbnail_image", "thumbnail"), ("cover_image", "ảnh bìa"), ("qr_image", "ảnh QR")):
            value = str(options.get(name, "")).strip()
            if not value or not Path(value).expanduser().is_file():
                raise PipelineStateError(f"Chọn {label} (không tìm thấy file `{value}`).")
            images[name] = str(Path(value).expanduser().resolve())
        unit, folder, sid = self._prepare_unit(title, options.get("confirmation_fingerprint", ""), images)
        result = self._run_media(unit, folder, sid, images, cancel_event, progress)
        # The library copies the session now uses; the UI adopts them in its draft.
        return {**result, "images": dict(images)}

    def _prepare_unit(self, title, confirmation_fingerprint="", images=None):
        """Name the session, check the library and write the story's one media unit."""
        text = self.document.require_grouping_input()
        chapters = chapter_summary(text, self.settings)
        if chapters["requires_confirmation"] and confirmation_fingerprint != chapters["fingerprint"]:
            raise PipelineStateError(
                "Số chương bị hổng; hãy kiểm tra và xác nhận chia theo số chương trước khi tạo video.")
        # 1. Library and naming: nothing is written before the drive is confirmed.
        root = require_library_dir(self.settings)
        sid = story_session_id(title, chapters["first"], chapters["last"])
        name = story_session_name(title, chapters["first"], chapters["last"])
        folder = session_dir(root, title, chapters["first"], chapters["last"])
        store = SessionStore(root)
        stored = store.source_sha256(sid)
        if stored is not None and stored != sha256_text(text):
            raise PipelineStateError(f"Đã có phiên {name} với nội dung khác. Muốn tạo lại thì xóa thư mục `{folder}`.")
        # Refuse an unsplittable story before anything is written to the library.
        check_single_unit(text, self.settings, confirmation_fingerprint)
        # 2–3. The one internal media unit lives directly in the session folder.
        folder.mkdir(parents=True, exist_ok=True)
        self._copy_source(folder)
        if images:
            # Browser uploads are only staged in the config folder; keep the images
            # with the session so they survive that folder being cleaned or lost.
            images.update(self._copy_images(folder, images))
        self._remember(title, images)
        unit = write_single_unit(self.document, self.settings, title, folder, name,
                                 confirmation_fingerprint=confirmation_fingerprint)
        self.document.stage(StageKey.CLEAN_CHUNK).touch("Current text", "1 video")
        self.session_id = sid
        self.save_session()
        return unit, folder, sid

    def _run_media(self, unit, folder, sid, images, cancel_event, progress):
        from pipeline.media_service import execute_media, story_unit

        def finished(status, **extra):
            self.save_session()
            return {"status": status, "session_id": sid, "folder": str(folder), **extra}

        def run(step, label, action, extra=None):
            if cancel_event.is_set():
                return {"cancelled": True}
            def report(done, total, message):
                message = str(message).split(": ", 1)[-1]
                progress(done, total, f"{step}/4 {label}: {message}")
            progress(0, 1, f"{step}/4 {label}…")
            outcome = execute_media(action, self.document, self.settings, dict(extra or {}),
                                    cancel_event=cancel_event, progress=report)
            self.save_session()
            return outcome

        def error_of(outcome):
            row = (outcome.get("groups") or [{}])[0]
            return row.get("error") or outcome.get("error") or "Bước này chưa hoàn thành."

        video = Path(unit.output_dir) / f"{unit.slug}.mp4"
        # No early "video exists" exit: the thumbnail and video steps each check
        # their own inputs (images, audio) and skip only when those are current.
        steps = [(1, "Chuẩn bị TTS", "prepare", None, False),
                 (2, "Thumbnail", "thumbnail", {"image_path": images["thumbnail_image"]},
                  self._recorded(unit, "thumbnail") and unit.state.get("thumbnail_source") == images["thumbnail_image"]),
                 (3, "Âm thanh", "tts", None, None),
                 (4, "Video", "video", {"cover_image": images["cover_image"], "qr_image": images["qr_image"]}, False)]
        for step, label, action, extra, done in steps:
            if action == "tts":
                # Judged after step 1, which may have rewritten the TTS plan.
                done = (unit.state.get("tts_status") == "Completed" and self._recorded(unit, "audiobook")
                        and self._tts_current(unit))
            if done:
                progress(1, 1, f"{step}/4 {label}: đã có, bỏ qua")
                continue
            outcome = run(step, label, action, extra)
            attempt = 0
            while (action == "tts" and not outcome.get("cancelled") and outcome.get("status") != "completed"
                   and attempt < self.TTS_AUTO_RETRIES and story_unit(self.document).state.get("failures")):
                attempt += 1
                count = len(story_unit(self.document).state.get("failures") or [])
                delay = max(0.0, float(self.TTS_RETRY_DELAY_SECONDS))
                progress(0, 1, f"{step}/4 {label}: còn {count} đoạn lỗi, tự thử lại lần "
                               f"{attempt}/{self.TTS_AUTO_RETRIES} sau {delay:g} giây…")
                if cancel_event.wait(delay):
                    outcome = {"cancelled": True}
                    break
                outcome = run(step, label, action, extra)
            if outcome.get("cancelled"):
                self.save_session()
                return {"cancelled": True, "session_id": sid}
            if outcome.get("status") != "completed":
                unit = story_unit(self.document)
                if action == "tts":
                    return finished("tts_incomplete", error=error_of(outcome),
                                    failures=unit.state.get("failures", []))
                return finished("failed", error=f"{label}: {error_of(outcome)}")
            unit = story_unit(self.document)
            if action == "video" and (outcome.get("groups") or [{}])[0].get("status") == "skipped":
                # The recorded MP4 was verified against the current audio and images.
                return finished("skipped", video_path=str(video))
        return finished("completed", video_path=str(video))

    @staticmethod
    def _tts_current(unit):
        """The finished audio was made from the plan and overrides on disk now."""
        provenance = unit.state.get("tts_provenance") or {}
        folder = Path(unit.output_dir)
        for filename, key in (("tts_chunks.json", "plan_sha256"), ("tts_overrides.json", "overrides_sha256")):
            path = folder / filename
            try:
                current = sha256_file(path) if path.exists() else ""
            except OSError:
                return False
            if current != provenance.get(key):
                return False
        return True

    @staticmethod
    def _recorded(unit, kind):
        row = unit.state.get(kind)
        if not isinstance(row, dict) or not row.get("path"):
            return False
        current = PipelineDocument._fingerprint_file(row["path"])
        return bool(current) and current == row.get("fingerprint")

    def _copy_source(self, folder):
        """Keep the owner's original file with the session (uploads are only staged)."""
        import shutil
        source = Path(self.document.source_path or "")
        if not source.is_file():
            return
        target = Path(folder) / "source" / source.name
        if target.is_file() and sha256_file(target) == sha256_file(source):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(f".{target.name}.part")
        shutil.copyfile(source, partial)
        partial.replace(target)

    _IMAGE_NAMES = {"thumbnail_image": "thumbnail", "cover_image": "cover", "qr_image": "qr"}

    def _copy_images(self, folder, images):
        """Copy the chosen images to ``<session>/images/<role>-<sha>.<ext>``; return their paths.

        The content hash in the name keeps "new image → new thumbnail/video" detection,
        which compares recorded source paths, working for library copies too.
        """
        import shutil
        copied = {}
        directory = Path(folder) / "images"
        for key, role in self._IMAGE_NAMES.items():
            source = Path(images[key])
            try:
                digest = sha256_file(source)[:12]
                target = directory / f"{role}-{digest}{source.suffix.lower()}"
                if source.resolve() != target.resolve() and not target.is_file():
                    directory.mkdir(parents=True, exist_ok=True)
                    partial = target.with_name(f".{target.name}.part")
                    shutil.copyfile(source, partial)
                    partial.replace(target)
                # An image chosen earlier for this role is no longer used by the session.
                for stale in directory.glob(f"{role}-*"):
                    if stale.resolve() not in {target.resolve(), source.resolve()}:
                        stale.unlink()
            except OSError as error:
                raise PipelineStateError(f"Không chép được ảnh `{source}` vào thư mục phiên: {error}") from error
            copied[key] = str(target.resolve())
        return copied

    def _export(self, format):
        text = self.document.require_grouping_input()
        if format not in {"txt", "json", "zip"}:
            raise ValueError("Export format must be txt, json or zip.")
        root = require_artifact_root(self.settings, self.document.input_directory)
        folder = root / slugify_job_name(self.document.job_title or "Novel", "").rstrip("_") / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            filename = self.settings.filename_template.format(tag="export").strip() or "novel_export"
        except (KeyError, IndexError, ValueError):
            filename = "novel_export"
        if Path(filename).suffix.lower() in {".txt", ".json", ".zip"}:
            filename = str(Path(filename).with_suffix(""))
        filename = slugify_job_name(filename, "").rstrip("_")
        path = folder / f"{filename}.{format}"
        if format == "txt":
            atomic_write_text(path, text, encoding=self.settings.export_encoding)
        elif format == "json":
            payload = {
                "text": text, "chapters": [c.to_dict() for c in self.document.chapters],
                "chunks": [c.to_dict() for c in self.document.chunks],
                "summary": self.document.summary(),
                "diagnostics": [d.to_dict() for d in self.document.diagnostics],
            }
            atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2),
                              encoding=self.settings.export_encoding)
        else:
            self.document.require_chapter_groups()
            with tempfile.NamedTemporaryFile(prefix=f".{filename}-", suffix=".zip", dir=folder, delete=False) as handle:
                temporary = Path(handle.name)
            try:
                with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
                    for group in self.document.chapter_groups:
                        archive.write(group.txt_path, f"{group.slug}.txt")
                        archive.write(group.json_path, f"{group.slug}.json")
                    if self.settings.zip_include_manifest:
                        archive.write(self.document.group_manifest_path, "chapter_groups.json")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        outputs = self.document.metadata.setdefault("web_outputs", [])
        if str(path.resolve()) not in outputs:
            outputs.append(str(path.resolve()))
        return {"path": str(path.resolve())}
