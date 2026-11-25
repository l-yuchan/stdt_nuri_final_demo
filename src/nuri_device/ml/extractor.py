"""Rank the indicator definitions an observation sentence is evidence for.

This is the extraction role nuri-share studied: 59 Korean indicator definitions
as candidates, one sentence as the query. The best validated condition there
was zero-shot multilingual E5 (Recall@1 24.2% on indicator-disjoint
validation), so E5 is the default; a character TF-IDF cosine ranker is the
fallback for machines where torch is too heavy. Both are retrieval, not
judgement: the score is shown as "근거 후보" and never as a decision.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from nuri_device.ml.bank import IndicatorBank

if TYPE_CHECKING:
    from collections.abc import Sequence

LOGGER = logging.getLogger(__name__)

E5_MODEL: Final[str] = "intfloat/multilingual-e5-small"
MIN_SCORE: Final[dict[str, float]] = {"e5": 0.78, "tfidf": 0.12}


@dataclass(frozen=True, slots=True)
class Link:
    """One sentence-to-indicator candidate with its retrieval score."""

    sentence: str
    key: str
    area: str
    definition: str
    score: float


class IndicatorExtractor:
    """Rank indicator definitions per sentence with a fixed backend."""

    def __init__(
        self,
        bank: IndicatorBank,
        *,
        backend: str = "e5",
        top_k: int = 3,
        min_score: float | None = None,
        model_name: str = E5_MODEL,
    ) -> None:
        """Bind one backend to the bank; nothing is encoded until first use."""
        if backend not in {"e5", "tfidf"}:
            message = f"unknown extractor backend {backend!r}"
            raise ValueError(message)
        self._bank = bank
        self._backend = backend
        self._top_k = top_k
        self._min_score = MIN_SCORE[backend] if min_score is None else min_score
        self._model_name = model_name
        self._encoder: Any = None
        self._matrix: Any = None
        self._ready = False

    @property
    def name(self) -> str:
        """Backend actually in use, after any fallback."""
        if self._backend == "e5":
            return f"e5:{self._model_name}"
        return "tfidf:char_wb-2-5"

    @property
    def min_score(self) -> float:
        """Similarity below which a candidate is not shown as evidence."""
        return self._min_score

    def warm_up(self) -> None:
        """Encode the definitions once, before the first user session."""
        self._ensure()

    def link(self, sentences: Sequence[str]) -> list[Link]:
        """Return up to ``top_k`` candidates per sentence, best first."""
        self._ensure()
        if not sentences:
            return []
        if self._backend == "e5":
            scores = self._score_e5(sentences)
        else:
            scores = self._score_tfidf(sentences)
        links: list[Link] = []
        indicators = self._bank.indicators
        for row, sentence in enumerate(sentences):
            order = scores[row].argsort()[::-1][: self._top_k]
            for index in order:
                score = float(scores[row][index])
                if score < self._min_score:
                    continue
                indicator = indicators[int(index)]
                links.append(
                    Link(
                        sentence=sentence,
                        key=indicator.key,
                        area=indicator.area,
                        definition=indicator.definition,
                        score=round(score, 4),
                    )
                )
        return links

    def _ensure(self) -> None:
        if self._ready:
            return
        if self._backend == "e5":
            try:
                self._build_e5()
                self._ready = True
                return
            except Exception as error:
                LOGGER.warning("E5 unavailable (%s); falling back to tfidf", error)
                self._backend = "tfidf"
                self._min_score = MIN_SCORE["tfidf"]
        self._build_tfidf()
        self._ready = True

    def _build_e5(self) -> None:
        import numpy as np
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(self._model_name)
        passages = [f"passage: {text}" for text in self._bank.definitions]
        self._matrix = np.asarray(
            model.encode(passages, normalize_embeddings=True, convert_to_numpy=True)
        )
        self._encoder = model

    def _score_e5(self, sentences: Sequence[str]) -> Any:  # noqa: ANN401
        import numpy as np

        queries = [f"query: {sentence}" for sentence in sentences]
        vectors = np.asarray(
            self._encoder.encode(queries, normalize_embeddings=True, convert_to_numpy=True)
        )
        return vectors @ self._matrix.T

    def _build_tfidf(self) -> None:
        from sklearn.feature_extraction.text import TfidfVectorizer

        self._vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(2, 5),
            sublinear_tf=True,
            min_df=1,
            norm="l2",
        )
        self._matrix = self._vectorizer.fit_transform(self._bank.definitions)

    def _score_tfidf(self, sentences: Sequence[str]) -> Any:  # noqa: ANN401
        queries = self._vectorizer.transform(list(sentences))
        return (queries @ self._matrix.T).toarray()
