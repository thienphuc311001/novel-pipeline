"""Versioned, atomic session snapshots stored beside each story's media in the library."""
from __future__ import annotations

import base64
import json
import shutil
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from media.artifacts import atomic_write_json
from pipeline.library import SESSION_FILE, LibraryError, session_path, split_session_id
from pipeline.document import (
    Chapter, Chunk, Diagnostic, PipelineDocument, SourceFile, StageStatus,
    Step3ArtifactBundle,
)


class SessionError(RuntimeError):
    pass


def document_to_dict(document):
    result = {}
    for name in vars(PipelineDocument()):
        value = getattr(document, name)
        if name == "source_bytes":
            value = base64.b64encode(value).decode("ascii")
        elif name == "stage_status":
            value = {key: asdict(row) for key, row in value.items()}
        elif name == "step3_artifacts":
            value = asdict(value) if value else None
        elif name in {"source_files", "chapters", "chunks", "diagnostics", "chapter_groups", "deleted_chapter_groups"}:
            value = [asdict(row) for row in value]
        result[name] = value
    return result


def document_from_dict(data):
    from media.groups import ChapterGroup

    if not isinstance(data, dict):
        raise ValueError("Invalid document")
    document = PipelineDocument()
    classes = {"source_files": SourceFile, "chapters": Chapter, "chunks": Chunk,
               "diagnostics": Diagnostic, "chapter_groups": ChapterGroup,
               "deleted_chapter_groups": ChapterGroup}
    for name, default in vars(document).copy().items():
        if name not in data:
            continue
        value = data[name]
        if name == "source_bytes":
            value = base64.b64decode(value, validate=True)
        elif name in classes:
            value = [classes[name](**row) for row in value]
        elif name == "stage_status":
            value = {key: StageStatus(**row) for key, row in value.items()}
            value = {**document.stage_status, **value}
        elif name == "step3_artifacts":
            value = Step3ArtifactBundle(**value) if value is not None else None
        elif default is not None and not isinstance(value, type(default)):
            raise ValueError(f"Invalid document field: {name}")
        elif name in {"normalized_text", "cleaned_text", "filtered_output"} and value is not None and not isinstance(value, str):
            raise ValueError(f"Invalid text field: {name}")
        setattr(document, name, value)
    return document


def session_status(document):
    """ready → running → tts_incomplete / video_done, from the story unit's job state."""
    if len(document.chapter_groups) != 1:
        return "ready"
    state = document.chapter_groups[0].state or {}
    if isinstance(state.get("video"), dict):
        return "video_done"
    if state.get("failures") or state.get("tts_status") == "TTS Incomplete":
        return "tts_incomplete"
    if state.get("tts_status") or state.get("thumbnail") or state.get("tts_plan_id"):
        return "running"
    return "ready"


class SessionStore:
    """Sessions live in the library: ``<root>/<story_slug>/<session_name>/session.json``."""

    def __init__(self, root):
        self.root = Path(root)

    def _path(self, session_id):
        try:
            return session_path(self.root, session_id)
        except LibraryError as error:
            raise SessionError(str(error)) from None

    def save(self, document, settings, ui, session_id):
        path = self._path(session_id)
        if not self.root.is_absolute() or not self.root.is_dir():
            raise SessionError(f"Không tìm thấy thư mục thư viện `{self.root}`. Ổ đĩa đã được gắn chưa?")
        try:
            payload = {
                "schema_version": 2, "id": session_id, "name": path.parent.name,
                "title": document.job_title or Path(document.source_path).stem or "Phiên chưa đặt tên",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "status": session_status(document),
                "document": document_to_dict(document), "settings": settings, "ui": ui,
            }
            atomic_write_json(path, payload)
        except (OSError, TypeError, ValueError) as error:
            raise SessionError(f"Không lưu được phiên làm việc: {error}") from error
        return session_id

    def load(self, session_id):
        try:
            payload = json.loads(self._path(session_id).read_text(encoding="utf-8"))
            if payload.get("schema_version") != 2 or payload.get("id") != session_id:
                raise ValueError("Unsupported session format")
            if not isinstance(payload.get("settings"), dict) or not isinstance(payload.get("ui"), dict):
                raise ValueError("Invalid settings or UI state")
            ui = payload["ui"]
            if "tab" in ui and not isinstance(ui["tab"], int):
                raise ValueError("Invalid saved page")
            for name in ("upload_metadata",):
                if name in ui and not isinstance(ui[name], dict):
                    raise ValueError("Invalid saved controls")
            for name in ("cover_image", "qr_image"):
                if name in ui and not isinstance(ui[name], str):
                    raise ValueError("Invalid image path")
            row = ui.get("upload_metadata", {})
            for name in ("title", "description", "category_id", "privacy"):
                if name in row and not isinstance(row[name], str):
                    raise ValueError("Invalid upload draft")
            for name in ("playlist_id", "publish_at"):
                if row.get(name) is not None and not isinstance(row[name], str):
                    raise ValueError("Invalid upload draft")
            if not isinstance(row.get("tags", []), list) or any(not isinstance(tag, str) for tag in row.get("tags", [])):
                raise ValueError("Invalid upload tags")
            document = document_from_dict(payload["document"])
            if len(document.chapter_groups) > 1 or document.deleted_chapter_groups:
                raise ValueError("phiên chia nhiều nhóm không còn được hỗ trợ")
            from media.groups import load_job_state
            saved_at = datetime.fromisoformat(payload["updated_at"]).timestamp()
            for group in document.chapter_groups:
                state_path = Path(group.output_dir) / "job_state.json"
                if state_path.is_file() and state_path.stat().st_mtime > saved_at:
                    latest = load_job_state(group)
                    if latest:
                        group.state = latest
            return document, payload["settings"], payload["ui"]
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            raise SessionError(f"Không mở được phiên làm việc: {error}") from error

    def source_sha256(self, session_id):
        """The stored story text hash, or ``None`` when no session exists there."""
        path = self._path(session_id)
        if not path.is_file():
            return None
        document, _, _ = self.load(session_id)
        if len(document.chapter_groups) != 1:
            return ""
        return document.chapter_groups[0].source_sha256

    def delete(self, session_id):
        """Remove ``<root>/<story>/<session>/`` entirely, then the story folder if it is empty.

        Only a real (non-symlink) folder inside the library that holds this session's own
        session.json is removed; the owner's original input file lives elsewhere and stays.
        """
        path = self._path(session_id)
        folder = path.parent
        try:
            root = self.root.resolve(strict=True)
            if (not self.root.is_absolute() or folder.is_symlink() or folder.parent.is_symlink()
                    or not path.is_file() or path.is_symlink()):
                raise SessionError("Không tìm thấy phiên làm việc này trong thư viện.")
            resolved = folder.resolve(strict=True)
            if resolved.parent.parent != root:
                raise SessionError("Thư mục phiên nằm ngoài thư viện; không xóa.")
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("id") != session_id:
                raise SessionError("Tệp session.json không thuộc phiên này; không xóa.")
            shutil.rmtree(resolved)
            try:
                resolved.parent.rmdir()  # the story folder, only when no other session remains
            except OSError:
                pass
        except SessionError:
            raise
        except (OSError, ValueError) as error:
            raise SessionError(f"Không xóa được phiên làm việc: {error}") from error
        return resolved

    def list_sessions(self):
        result = []
        if not self.root.is_absolute() or not self.root.is_dir():
            return result
        for path in self.root.glob(f"*/*/{SESSION_FILE}"):
            session_id = f"{path.parent.parent.name}/{path.parent.name}"
            try:
                split_session_id(session_id)
                payload = json.loads(path.read_text(encoding="utf-8"))
                if payload.get("schema_version") != 2 or payload.get("id") != session_id:
                    continue
                status = str(payload.get("status", "ready"))
                if status not in {"ready", "running", "tts_incomplete", "video_done"}:
                    status = "ready"
                result.append({"id": session_id, "name": path.parent.name, "title": str(payload["title"]),
                               "updated_at": str(payload["updated_at"]), "status": status,
                               "folder": str(path.parent)})
            except (OSError, ValueError, TypeError, KeyError, AttributeError, LibraryError):
                continue
        return sorted(result, key=lambda row: row["updated_at"], reverse=True)


def missing_artifacts(document):
    """Report missing references without trusting them as usable stage outputs."""
    paths = [document.group_manifest_path, document.thumbnail_path, document.audiobook_path,
             document.video_path, document.tts_manifest_path]
    if document.step3_artifacts:
        paths.extend([document.step3_artifacts.txt_path, document.step3_artifacts.json_path])
    for group in document.chapter_groups:
        paths.extend([group.txt_path, group.json_path])
        for name in ("thumbnail", "audiobook", "video", "cover", "qr"):
            row = group.state.get(name)
            if isinstance(row, dict):
                paths.append(row.get("path", ""))
    return [path for path in dict.fromkeys(paths) if path and not Path(path).is_file()]
