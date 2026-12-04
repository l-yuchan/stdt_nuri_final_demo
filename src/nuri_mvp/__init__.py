"""Bundled inference code; the serialized model refers to this namespace."""

from pathlib import Path
from typing import Final

MODEL_DIR: Final[Path] = Path(__file__).resolve().with_name("models")
