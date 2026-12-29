"""Keep installed user data separate from replaceable program files."""

import os
from pathlib import Path


PROGRAM_DIR = Path(__file__).resolve().parents[1]
BUNDLED_INTERPRETER = Path("runtime/python.exe")


def interpreter_path(program_dir: Path) -> Path:
    """Relative Windows interpreter used by both the launcher and the setup guide."""
    if (program_dir / BUNDLED_INTERPRETER).is_file():
        return BUNDLED_INTERPRETER
    return Path(".venv/Scripts/python.exe")


def data_directory(program_dir: Path) -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data and (program_dir / BUNDLED_INTERPRETER).is_file():
        return Path(local_app_data) / "LazyRefHybrid"
    return program_dir
