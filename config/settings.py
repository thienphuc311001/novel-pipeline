"""Local configuration for the unified novel pipeline application.

Everything is stored in a small JSON file under the user config directory.
No mandatory cloud dependency. Normalization and grouping work offline;
Edge-TTS and YouTube upload use network services when invoked.
"""

from __future__ import annotations

import json
import os
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

APP_DIR_NAME = "novel-pipeline-v2"
CONFIG_FILE_NAME = "config.json"
DEFAULT_TTS_VOICE = "vi-VN-HoaiMyNeural"
DEFAULT_CHANNEL_INTRO_TEXT = (
    "Chào mừng bạn đến với Ghiền Truyện Chữ. "
    "Đừng quên nhấn thích và đăng ký kênh để ủng hộ mình nhé."
)

# ---------------------------------------------------------------- constants

ENCODING_CHAIN: List[str] = [
    "utf-8-sig",
    "utf-8",
    "utf-16",
    "utf-32",
    "cp1258",  # Vietnamese
    "cp1252",
    "latin-1",
]

DEFAULT_SYMBOL_MAP: Dict[str, str] = {
    "&": " và ",
    "<": " nhỏ hơn ",
    ">": " lớn hơn ",
    "%": " phần trăm ",
    "+": " cộng ",
    "=": " bằng ",
    "*": " sao ",
    "@": " a còng ",
    "#": " thăng ",
    "$": " đô la ",
    "~": " xấp xỉ ",
    "^": " mũ ",
    "|": " sổ dọc ",
    "\\": " gạch chéo ngược ",
    "/": " trên ",
    "_": " gạch dưới ",
    "©": " bản quyền ",
    "®": " đã đăng ký ",
    "™": " thương hiệu ",
    "€": " euro ",
    "£": " bảng Anh ",
    "°": " độ ",
    "±": " cộng trừ ",
    "×": " nhân ",
    "÷": " chia ",
    "→": " đến ",
    "←": " từ ",
    "...": "chấm chấm chấm ",
    "?": "chấm hỏi ",
}

DEFAULT_BRACKET_PAIRS: List[str] = [
    "()",
    "[]",
    "{}",
    "（）",
    "【】",
    "「」",
    "『』",
    "《》",
    "〈〉",
    "〔〕",
    "[]",
    "“”",
    "‘’",
    "\"\"",
    "''",
]

# ---------------------------------------------------------------- helpers


def config_dir() -> Path:
    """Return the directory used to persist application settings."""
    override = os.environ.get("NOVEL_PIPELINE_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg).expanduser() / APP_DIR_NAME
    home = Path.home()
    if os.access(str(home), os.W_OK):
        return home / ".config" / APP_DIR_NAME
    return Path(tempfile.gettempdir()) / APP_DIR_NAME


def config_path() -> Path:
    return config_dir() / CONFIG_FILE_NAME


# ---------------------------------------------------------------- settings


@dataclass
class Settings:
    """Shared settings for every stage of the pipeline."""

    # --- input / encoding -------------------------------------------------
    encoding_chain: List[str] = field(default_factory=lambda: list(ENCODING_CHAIN))
    last_input_dir: str = ""
    auto_insert_headers: bool = False
    auto_insert_prefix: str = "Chương {n}"
    continuous_numbering: bool = True
    merge_order_notes: bool = True

    # --- chapter normalization -------------------------------------------
    chapter_prefix: str = "Chương {n}"
    zero_pad: int = 0
    header_separator: str = ": "
    keep_original_headers: bool = False
    detect_vietnamese: bool = True
    detect_english: bool = True
    detect_chinese: bool = True
    detect_plain_numbered: bool = False
    use_custom_chapter_regex: bool = False
    custom_chapter_regex: str = ""
    dedupe_chapters: bool = True
    prefer_vietnamese: bool = True
    enforce_period: bool = True
    normalize_spacing: bool = True

    # --- text cleaning for TTS -------------------------------------------
    remove_control_chars: bool = True
    remove_html: bool = True
    unescape_html_entities: bool = True
    quote_mode: str = "strip"  # "keep" | "strip" | "remove"
    bracket_mode: str = "strip"
    bracket_pairs: List[str] = field(default_factory=lambda: list(DEFAULT_BRACKET_PAIRS))
    custom_quote_chars: str = ""
    symbol_map_enabled: bool = True
    symbol_map: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_SYMBOL_MAP))
    custom_rules: List[Dict[str, Any]] = field(default_factory=list)
    drop_empty_lines: bool = False

    # --- chunking ---------------------------------------------------------
    max_chunk_chars: int = 700
    min_chunk_chars: int = 200
    chunk_by_chapters: bool = True

    # --- export -----------------------------------------------------------
    export_encoding: str = "utf-8"
    filename_template: str = "novel_{tag}"
    zip_include_manifest: bool = True

    # --- story library ----------------------------------------------------
    # Every story gets <library_dir>/<story_slug>/<session_name>/; the folder
    # must already exist (an unmounted drive is refused, never created).
    library_dir: str = "/mnt/Kingston/book/Novel"
    last_thumbnail_image: str = ""
    last_cover_image: str = ""

    # --- tts --------------------------------------------------------------
    tts_preprocessing: Dict[str, Any] = field(default_factory=dict)
    tts_engine: str = "edge-tts"
    tts_voice: str = DEFAULT_TTS_VOICE
    tts_rate: int = 175
    tts_max_concurrency: int = 60
    tts_timeout_seconds: int = 120
    tts_retry_count: int = 5
    tts_fallback_retry_count: int = 3  # Legacy config compatibility; full-chunk retries only.

    # --- fixed channel intro (reused at the start of every audiobook/video) --
    channel_intro_enabled: bool = True
    channel_intro_text: str = DEFAULT_CHANNEL_INTRO_TEXT
    # Empty means "follow tts_voice" so the intro matches the story voice.
    channel_intro_voice: str = ""

    # --- thumbnail / video pages ------------------------------------------
    thumbnail_jpeg_quality: int = 95
    # Suggested picture for the Create Video step's "Add QR image" dialog.  The
    # picture itself is always copied into the job folder when it is added.
    qr_image_path: str = ""

    # OAuth desktop client configuration only; tokens live in the OS keyring.
    youtube_client_secrets_path: str = ""

    # --- ui ---------------------------------------------------------------
    font_size: int = 10
    max_log_lines: int = 2000
    title_history: List[str] = field(default_factory=list)
    youtube_title_tags: Dict[str, List[str]] = field(default_factory=dict)
    window_geometry: str = ""

    # ---------------------------------------------------------------- io
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Settings":
        known = {f for f in cls.__dataclass_fields__}
        kwargs = {k: v for k, v in (data or {}).items() if k in known}
        settings = cls(**kwargs)
        if not isinstance(settings.symbol_map, dict):
            settings.symbol_map = dict(DEFAULT_SYMBOL_MAP)
        if not isinstance(settings.bracket_pairs, list):
            settings.bracket_pairs = list(DEFAULT_BRACKET_PAIRS)
        if not isinstance(settings.custom_rules, list):
            settings.custom_rules = []
        if not isinstance(settings.encoding_chain, list) or not settings.encoding_chain:
            settings.encoding_chain = list(ENCODING_CHAIN)
        if not isinstance(settings.title_history, list):
            settings.title_history = []
        settings.title_history = list(dict.fromkeys(
            str(title).strip() for title in settings.title_history if str(title).strip()
        ))
        if not isinstance(settings.youtube_title_tags, dict):
            settings.youtube_title_tags = {}
        settings.youtube_title_tags = {
            title: list(tags) for title, tags in settings.youtube_title_tags.items()
            if isinstance(title, str) and title.strip() and isinstance(tags, list)
            and all(isinstance(tag, str) for tag in tags)
        }
        if not isinstance(settings.tts_preprocessing, dict):
            settings.tts_preprocessing = {}
        settings.tts_voice = str(settings.tts_voice or "").strip() or DEFAULT_TTS_VOICE
        if not isinstance(getattr(settings, "channel_intro_text", ""), str) or not settings.channel_intro_text.strip():
            settings.channel_intro_text = DEFAULT_CHANNEL_INTRO_TEXT
        settings.channel_intro_enabled = bool(getattr(settings, "channel_intro_enabled", True))
        settings.channel_intro_voice = str(getattr(settings, "channel_intro_voice", "") or "").strip()
        return settings

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or config_path()
        try:
            with open(path, "r", encoding="utf-8") as handle:
                settings = cls.from_dict(json.load(handle))
        except (OSError, ValueError):
            settings = cls()
        settings._loaded_config_path = Path(path)
        return settings

    @staticmethod
    def _story_key(title: str) -> str:
        return " ".join(unicodedata.normalize("NFKC", title).casefold().split())

    def tags_for_uploaded_title(self, title: str) -> List[str] | None:
        key = self._story_key(str(title or ""))
        for saved_title, tags in self.youtube_title_tags.items():
            if self._story_key(saved_title) == key:
                return list(tags)
        return None

    def remember_uploaded_title_tags(self, title: str, tags: List[str], *, only_if_missing=False) -> bool:
        """Record tags after a confirmed upload; never persist an upload draft."""
        title = str(title or "").strip()
        if not title or not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
            return False
        if only_if_missing and self.tags_for_uploaded_title(title) is not None:
            return False
        key = self._story_key(title)
        previous = self.youtube_title_tags
        updated = {name: values for name, values in previous.items() if self._story_key(name) != key}
        updated[title] = list(tags)
        if updated == previous:
            return False
        self.youtube_title_tags = updated
        try:
            if hasattr(self, "_loaded_config_path"):
                self.save(self._loaded_config_path)
        except OSError:
            self.youtube_title_tags = previous
            raise
        return True

    def to_dict(self) -> Dict[str, Any]:
        data = {name: getattr(self, name) for name in self.__dataclass_fields__}
        data["tts_voice"] = str(data.get("tts_voice") or "").strip() or DEFAULT_TTS_VOICE
        return data

    def save(self, path: Path | None = None) -> Path:
        path = path or config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp, path)
        try:  # the file holds an API key
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path

    def clone(self) -> "Settings":
        return Settings.from_dict(json.loads(json.dumps(self.to_dict(), ensure_ascii=False)))

    # ------------------------------------------------------------ helpers
    def resolved_output_dir(self, input_dir: str | Path | None = None) -> Path:
        """Return the folder beside the Step 1 input that owns every artifact.

        Generated files always stay next to the loaded input.  There is no
        output-folder override any more, so a temporary or unrelated location
        can never silently collect a job.  The home-directory fallback only
        serves callers that have not loaded an input yet, such as a save-dialog
        default; every job-creating call site uses :meth:`require_output_dir`.
        """
        if input_dir:
            candidate = Path(input_dir).expanduser()
            # Callers normally pass Step 1's parent directory. Accepting a
            # file path as well keeps the resolver correct for folder/file
            # input providers and avoids placing generated jobs beside the
            # selected file's parent-of-parent.
            return candidate.parent if candidate.is_file() else candidate
        return Path.home() / "novel-pipeline-output"

    def require_output_dir(self, input_dir: str | Path | None = None) -> Path:
        """Return the input-relative artifact root or refuse to guess."""
        if not input_dir:
            raise ValueError("Load input files in Step 1 so generated files stay beside them.")
        return self.resolved_output_dir(input_dir)

    def resolved_input_dir(self) -> str:
        """Return the last usable input folder for a file picker."""
        if not self.last_input_dir:
            return ""
        path = Path(self.last_input_dir).expanduser()
        return str(path) if path.is_dir() else ""

    def clamp_chunk_size(self) -> int:
        minimum = max(50, int(self.min_chunk_chars or 200))
        size = int(self.max_chunk_chars or 3000)
        return max(minimum, min(size, 20000))
