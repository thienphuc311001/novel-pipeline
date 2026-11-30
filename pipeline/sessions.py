"""Versioned, atomic session snapshots. Media stays in its existing job folder."""
from __future__ import annotations

import base64
import json
import re
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from config.settings import config_dir
from media.artifacts import atomic_write_json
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


class SessionStore:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else config_dir() / "sessions"

    def _path(self, session_id):
        if not isinstance(session_id, str) or not re.fullmatch(r"[a-f0-9]{32}", session_id):
            raise SessionError("Mã phiên làm việc không hợp lệ.")
        return self.root / f"{session_id}.json"

    def save(self, document, settings, ui, session_id=None):
        session_id = session_id or uuid.uuid4().hex
        try:
            payload = {
                "schema_version": 1, "id": session_id,
                "title": document.job_title or Path(document.source_path).stem or "Phiên chưa đặt tên",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "document": document_to_dict(document), "settings": settings, "ui": ui,
            }
            atomic_write_json(self._path(session_id), payload)
        except (OSError, TypeError, ValueError) as error:
            raise SessionError(f"Không lưu được phiên làm việc: {error}") from error
        return session_id

    def load(self, session_id):
        try:
            payload = json.loads(self._path(session_id).read_text(encoding="utf-8"))
            if payload.get("schema_version") != 1 or payload.get("id") != session_id:
                raise ValueError("Unsupported session format")
            if not isinstance(payload.get("settings"), dict) or not isinstance(payload.get("ui"), dict):
                raise ValueError("Invalid settings or UI state")
            ui = payload["ui"]
            for name in ("tab", "group_size", "custom_size"):
                if name in ui and not isinstance(ui[name], int):
                    raise ValueError("Invalid saved page")
            for name in ("panels", "upload_titles", "upload_metadata", "group_upload_metadata"):
                if name in ui and not isinstance(ui[name], dict):
                    raise ValueError("Invalid saved controls")
            for name in ("cover_image", "qr_image"):
                if name in ui and not isinstance(ui[name], str):
                    raise ValueError("Invalid image path")
            for key in ("upload_metadata", "group_upload_metadata"):
                row = ui.get(key, {})
                for name in ("title", "description", "category_id", "privacy"):
                    if name in row and not isinstance(row[name], str):
                        raise ValueError("Invalid upload draft")
                for name in ("playlist_id", "publish_at"):
                    if row.get(name) is not None and not isinstance(row[name], str):
                        raise ValueError("Invalid upload draft")
                if not isinstance(row.get("tags", []), list) or any(not isinstance(tag, str) for tag in row.get("tags", [])):
                    raise ValueError("Invalid upload tags")
            for row in ui.get("panels", {}).values():
                if not isinstance(row, dict) or not isinstance(row.get("checked", []), list):
                    raise ValueError("Invalid group selection")
            document = document_from_dict(payload["document"])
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

    def list_sessions(self):
        result = []
        for path in self.root.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if payload.get("schema_version") != 1 or payload.get("id") != path.stem:
                    continue
                self._path(path.stem)
                result.append({"id": path.stem, "title": str(payload["title"]),
                               "updated_at": str(payload["updated_at"]),
                               "step": max(1, min(5, int(payload["ui"].get("tab", 0)) + 1))})
            except (OSError, ValueError, TypeError, KeyError, AttributeError, SessionError):
                continue
        return sorted(result, key=lambda row: row["updated_at"], reverse=True)

    def _raw_documents(self, exclude=None):
        """Yield the stored document dict of every readable session except ``exclude``."""
        for path in self.root.glob("*.json"):
            if path.stem == exclude:
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                document = payload.get("document")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(document, dict):
                yield document

    def delete(self, session_id, *, delete_media=False, protected_documents=()):
        """Delete one session file and, optionally, the media folders it created.

        Media deletion is deliberately narrow: only chapter-group folders that
        carry the group marker file, sit two levels below the session's input
        folder and are not referenced by any other session (or by any
        ``protected_documents``) are removed. Source inputs are never touched.
        When a folder cannot be removed the session file is kept so the user
        can retry.
        """
        path = self._path(session_id)
        if not path.is_file():
            raise SessionError("Không tìm thấy phiên làm việc.")
        deleted, skipped, errors = [], [], []
        if delete_media:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                document = payload["document"]
                if not isinstance(document, dict):
                    raise ValueError("Invalid document")
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise SessionError(f"Không đọc được phiên để xóa media: {error}") from error
            protected = [*self._raw_documents(exclude=session_id), *protected_documents]
            plan = media_deletion_plan(document, protected)
            skipped.extend(plan["skipped"])
            import shutil
            for folder in plan["folders"]:
                try:
                    shutil.rmtree(folder)
                    deleted.append(str(folder))
                except OSError as error:
                    errors.append(f"{folder}: {error}")
            for file in plan["files"]:
                try:
                    file.unlink(missing_ok=True)
                    deleted.append(str(file))
                except OSError as error:
                    errors.append(f"{file}: {error}")
            for folder in plan["remove_if_empty"]:
                try:
                    folder.rmdir()
                    deleted.append(str(folder))
                except OSError:
                    pass  # Not empty: unknown files are left in place.
        if errors:
            raise SessionError("Không xóa được một số tệp media; phiên được giữ lại để thử lại: " + "; ".join(errors))
        try:
            path.unlink()
        except OSError as error:
            raise SessionError(f"Không xóa được phiên làm việc: {error}") from error
        return {"deleted": deleted, "skipped": skipped}


def _document_media_refs(document):
    """Return (group folders, manifest paths) referenced by a stored or live document."""
    if isinstance(document, PipelineDocument):
        groups = [group.output_dir for group in document.chapter_groups + document.deleted_chapter_groups]
        manifest = document.group_manifest_path
    else:
        groups = []
        for name in ("chapter_groups", "deleted_chapter_groups"):
            rows = document.get(name) or []
            if isinstance(rows, list):
                groups.extend(row.get("output_dir", "") for row in rows if isinstance(row, dict))
        manifest = document.get("group_manifest_path") or ""
    folders = {Path(value).expanduser().resolve() for value in groups if isinstance(value, str) and value}
    manifests = {Path(manifest).expanduser().resolve()} if isinstance(manifest, str) and manifest else set()
    return folders, manifests


def media_deletion_plan(document, protected_documents=()):
    """Decide which media paths of one stored session may safely be deleted."""
    folders, manifests = _document_media_refs(document)
    shared_folders, shared_manifests = set(), set()
    for other in protected_documents:
        other_folders, other_manifests = _document_media_refs(other)
        shared_folders |= other_folders
        shared_manifests |= other_manifests
    input_dir = document.get("input_directory") if isinstance(document, dict) else document.input_directory
    root = Path(input_dir).expanduser().resolve() if isinstance(input_dir, str) and input_dir else None
    plan = {"folders": [], "files": [], "remove_if_empty": [], "skipped": []}
    if root is None:
        plan["skipped"].extend(str(folder) for folder in sorted(folders))
        return plan

    def inside_root(path, depth):
        try:
            relative = path.relative_to(root)
        except ValueError:
            return False
        return len(relative.parts) == depth

    parents = set()
    for folder in sorted(folders):
        if folder in shared_folders:
            plan["skipped"].append(f"{folder} (phiên khác đang dùng)")
            continue
        if (not inside_root(folder, 2) or folder.is_symlink() or not folder.is_dir()
                or not (folder / "final.json").is_file()):
            if folder.exists():
                plan["skipped"].append(f"{folder} (không phải thư mục nhóm hợp lệ)")
            continue
        plan["folders"].append(folder)
        parents.add(folder.parent)
    for manifest in manifests:
        parents.add(manifest.parent)
        if manifest in shared_manifests:
            continue
        if inside_root(manifest, 2) and manifest.name == "chapter_groups.json" and manifest.is_file():
            plan["files"].append(manifest)
            exports = manifest.parent / "exports"
            if exports.is_dir() and not exports.is_symlink():
                plan["folders"].append(exports)
    plan["remove_if_empty"] = [folder for folder in sorted(parents)
                               if inside_root(folder, 1) and not folder.is_symlink()]
    return plan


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
