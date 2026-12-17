"""Look at one photo and say which injury family it looks like, and how sure we are.

Usage from the app:
    classifier = PhotoClassifier()        # slow (loads DINOv2): do it once
    result = classifier.check(photo)      # photo = a PIL image, already cropped by the user
"""

from dataclasses import dataclass, field
from pathlib import Path

import joblib
import numpy as np
from PIL import Image, ImageOps

from classifier.embedder import Embedder
from classifier.quality import brightness, sharpness

MODEL_FILE = Path(__file__).resolve().parent.parent / "models" / "photo_classifier.joblib"

# why: on test photos, answers at >= 80% (with both models agreeing) were right ~97% of the time
SURE_CUTOFF = 0.8


@dataclass
class PhotoResult:
    """What the photo check found. `status` decides what the app does next."""

    status: str  # "too_blurry" | "too_dark" | "not_recognised" | "sure" | "unsure"
    scores: dict[str, float] = field(default_factory=dict)  # injury family -> 0..1, adds up to 1
    top_two: list[str] = field(default_factory=list)  # the two most likely families, best first


def combine(svm, logistic, embeddings: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Average both models' scores. Also return, per photo, whether both picked the same top answer."""
    svm_scores = svm.predict_proba(embeddings)
    logistic_scores = logistic.predict_proba(embeddings)
    agree = svm_scores.argmax(axis=1) == logistic_scores.argmax(axis=1)
    return (svm_scores + logistic_scores) / 2, agree


def unit_rows(embeddings: np.ndarray) -> np.ndarray:
    """Scale each row to length 1, so a dot product between rows = how similar two photos are (max 1)."""
    return embeddings / np.linalg.norm(embeddings, axis=1, keepdims=True)


def closest_similarity(known: np.ndarray, embeddings: np.ndarray) -> np.ndarray:
    """For each photo, how similar it is to the most similar training photo. Both inputs: unit rows."""
    return (unit_rows(embeddings) @ known.T).max(axis=1)


class PhotoClassifier:
    """The trained models plus DINOv2, ready to check photos."""

    def __init__(self, model_file: Path = MODEL_FILE) -> None:
        if not model_file.exists():
            raise FileNotFoundError(f"{model_file} is missing: run `python -m classifier.train` first")
        saved = joblib.load(model_file)
        self.svm = saved["svm"]
        self.logistic = saved["logistic"]
        self.known = saved["known_embeddings"].astype(np.float32)
        self.min_similarity = saved["min_similarity"]
        self.min_sharpness = saved["min_sharpness"]
        self.min_brightness = saved["min_brightness"]
        self.embedder = Embedder()

    def check(self, photo: Image.Image) -> PhotoResult:
        """Quality checks first, then 'does it look like our photos at all?', then the injury scores."""
        # why: phones save portrait photos sideways plus a 'rotate me' note (EXIF); apply it first
        photo = ImageOps.exif_transpose(photo).convert("RGB")
        if brightness(photo) < self.min_brightness:
            return PhotoResult("too_dark")
        if sharpness(photo) < self.min_sharpness:
            return PhotoResult("too_blurry")

        embedding = self.embedder.embed([photo])
        if closest_similarity(self.known, embedding)[0] < self.min_similarity:
            return PhotoResult("not_recognised")

        scores, agree = combine(self.svm, self.logistic, embedding)
        scores, agree = scores[0], agree[0]
        families = self.svm.classes_
        best_first = scores.argsort()[::-1]
        status = "sure" if agree and scores.max() >= SURE_CUTOFF else "unsure"
        return PhotoResult(
            status=status,
            scores={str(family): round(float(score), 3) for family, score in zip(families, scores, strict=True)},
            top_two=[str(families[i]) for i in best_first[:2]],
        )
