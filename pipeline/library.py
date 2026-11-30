"""Story library layout: ``<library>/<story_slug>/<session_name>/``.

``story_slug`` is the title in ASCII snake_case ("xich_tam_tuan_thien");
``session_name`` is the title's initials plus the file's chapter range
("XTTT01-10"). Together they form the session id ``story_slug/session_name``.
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from pipeline.document import PipelineStateError

LIBRARY_ENV = "NOVEL_PIPELINE_LIBRARY_DIR"
SESSION_FILE = "session.json"
SESSION_ID_RE = re.compile(r"^([a-z0-9_]{1,80})/([A-Z0-9]{0,40}[0-9]+-[0-9]+)$")
_WORD_RE = re.compile(r"[A-Za-z]+|[0-9]+")


class LibraryError(PipelineStateError):
    pass


def _ascii(title: str) -> str:
    text = str(title or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    return "".join(char for char in text if not unicodedata.combining(char))


def story_slug(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", _ascii(title).lower()).strip("_")
    return slug[:80].rstrip("_") or "truyen"


def abbreviation(title: str) -> str:
    words = _WORD_RE.findall(_ascii(title))
    value = "".join(word if word.isdigit() else word[0].upper() for word in words)
    return value[:40] or "TRUYEN"


def chapter_range(first: int, last: int) -> str:
    width = max(2, len(str(last)), len(str(first)))
    return f"{first:0{width}d}-{last:0{width}d}"


def session_name(title: str, first: int, last: int) -> str:
    return abbreviation(title) + chapter_range(first, last)


def session_id(title: str, first: int, last: int) -> str:
    return f"{story_slug(title)}/{session_name(title, first, last)}"


def split_session_id(value) -> tuple[str, str]:
    match = SESSION_ID_RE.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise LibraryError("Mã phiên làm việc không hợp lệ.")
    return match.group(1), match.group(2)


def library_root(settings) -> Path:
    override = os.environ.get(LIBRARY_ENV)
    value = str(override or getattr(settings, "library_dir", "") or "").strip()
    # An empty value must not become "." (the server's working directory).
    return Path(value).expanduser() if value else Path()


def require_library_dir(settings) -> Path:
    """Return the existing, writable library root; never create it.

    An unmounted drive leaves an empty mount point (or nothing); refusing here
    keeps media from silently filling the system disk.
    """
    root = library_root(settings)
    if not root.is_absolute() or not root.is_dir() or not os.access(root, os.W_OK | os.X_OK):
        raise LibraryError(f"Không tìm thấy thư mục thư viện `{root}`. Ổ đĩa đã được gắn chưa?")
    return root.resolve()


def session_dir(root: Path, title: str, first: int, last: int) -> Path:
    return Path(root) / story_slug(title) / session_name(title, first, last)


def session_path(root: Path, sid: str) -> Path:
    slug, name = split_session_id(sid)
    return Path(root) / slug / name / SESSION_FILE
