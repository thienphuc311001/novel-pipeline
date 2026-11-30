"""Test package for shared fixtures."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def _isolate_user_config() -> None:
    """Keep every test run out of the real application config.

    A test that saves settings must never rewrite the user's own
    ``config.json``; that is how a temporary output root once leaked into a
    real run.
    """
    if os.environ.get("NOVEL_PIPELINE_CONFIG_DIR"):
        return
    directory = Path(tempfile.gettempdir()) / "novel-pipeline-v2-tests"
    directory.mkdir(parents=True, exist_ok=True)
    os.environ["NOVEL_PIPELINE_CONFIG_DIR"] = str(directory)


def _isolate_library() -> None:
    """Keep every test run off the owner's real story library (``/mnt/Kingston/...``)."""
    inherited = os.environ.get("NOVEL_PIPELINE_LIBRARY_DIR")
    if inherited:
        real = Path("/mnt/Kingston/book/Novel").resolve()
        path = Path(inherited).expanduser().resolve()
        if path == real or real in path.parents:
            raise RuntimeError("NOVEL_PIPELINE_LIBRARY_DIR points at the real library; use a temporary directory for tests.")
        return
    directory = Path(tempfile.mkdtemp(prefix="novel-pipeline-v2-library-"))
    os.environ["NOVEL_PIPELINE_LIBRARY_DIR"] = str(directory)


_isolate_user_config()
_isolate_library()

