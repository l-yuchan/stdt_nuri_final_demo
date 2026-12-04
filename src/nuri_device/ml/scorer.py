"""Area scoring: the nuri-mvp artifact, used as-is.

The scorer returns the whole contract dict from the bundled Predictor so the
UI and the loop log can show exactly what the model said, including its
confidence fields. No re-ranking happens here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from nuri_mvp.pipeline import Predictor


class AreaScorer:
    """Load the shipped calibrated SVM once and score descriptions."""

    def __init__(self, model_dir: Path) -> None:
        """Load the artifact and its metadata from ``model_dir``."""
        self._predictor = Predictor.from_dir(model_dir)
        self._model_dir = model_dir
        metadata = json.loads((model_dir / "metadata.json").read_text(encoding="utf-8"))
        self._name = str(metadata.get("model_name", "nuri-mvp"))

    @property
    def name(self) -> str:
        """Model identifier recorded in the artifact metadata."""
        return self._name

    @property
    def model_dir(self) -> Path:
        """Directory the artifact was loaded from."""
        return self._model_dir

    def score(self, text: str) -> dict[str, Any]:
        """Return the schema-1.0 payload for one description."""
        return self._predictor.predict(text)
