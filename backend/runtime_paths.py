"""Resolve application and writable runtime paths in source and frozen installs."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def resolve_runtime_directories() -> tuple[Path, Path, Path]:
    if hasattr(sys, '_MEIPASS'):
        source_root = Path(sys.executable).resolve().parent
        resource_root = Path(sys._MEIPASS)
    else:
        source_root = resource_root = Path(__file__).resolve().parent.parent
    runtime_root = Path(os.environ.get('LEGAL_KB_RUNTIME_DIR', str(source_root))).expanduser().resolve()
    return source_root, resource_root, runtime_root
