"""Inference-only estimator wrapper for the bundled area model."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast

import joblib

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import numpy as np
    import numpy.typing as npt
    from scipy.sparse import csr_matrix
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.feature_extraction.text import TfidfVectorizer

MODEL_FILE: Final[str] = "area_model.joblib"
METADATA_FILE: Final[str] = "metadata.json"


@dataclass(frozen=True, slots=True)
class AreaModel:
    """A fitted vectorizer plus calibrated classifier with training metadata."""

    vectorizer: TfidfVectorizer
    classifier: CalibratedClassifierCV
    metadata: dict[str, Any]

    @property
    def areas(self) -> tuple[str, ...]:
        """Class order of the classifier, which fixes probability column order."""
        return tuple(str(label) for label in self.classifier.classes_)

    def predict_proba(self, texts: Sequence[str]) -> npt.NDArray[np.float64]:
        """Return one probability row per text, columns ordered by :attr:`areas`."""
        matrix = cast("csr_matrix", self.vectorizer.transform(list(texts)))
        proba: npt.NDArray[np.float64] = self.classifier.predict_proba(matrix)
        return proba

    @classmethod
    def load(cls, model_dir: Path) -> AreaModel:
        """Load the trusted estimator bundle and metadata from disk."""
        path = model_dir / MODEL_FILE
        meta_path = model_dir / METADATA_FILE
        if not path.exists() or not meta_path.exists():
            message = f"no trained model in {model_dir}"
            raise FileNotFoundError(message)
        bundle = cast("dict[str, Any]", joblib.load(path))
        metadata = cast("dict[str, Any]", json.loads(meta_path.read_text(encoding="utf-8")))
        return cls(
            vectorizer=cast("TfidfVectorizer", bundle["vectorizer"]),
            classifier=cast("CalibratedClassifierCV", bundle["classifier"]),
            metadata=metadata,
        )
