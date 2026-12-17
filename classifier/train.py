"""Train the photo classifier: grade it honestly, then train on everything and save it.

Run:  python -m classifier.train
Needs DATA_DIR in .env: the folder that holds the two downloaded Roboflow datasets.
The slow parts (describing ~5,000 photos, fingerprinting them) are cached in models/cache/.
"""

import logging
import os
from pathlib import Path

import joblib
import numpy as np
from dotenv import load_dotenv
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from classifier.dataset import BOX_MARGIN, Sample, load_samples
from classifier.embedder import MODEL_NAME, Embedder
from classifier.grouping import MAX_HASH_DIFFERENCE, group_ids
from classifier.predict import (
    MODEL_FILE,
    SURE_CUTOFF,
    closest_similarity,
    combine,
    unit_rows,
)
from classifier.quality import CHECK_SIZE, brightness, sharpness

log = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
cache = joblib.Memory(PROJECT_ROOT / "models" / "cache", verbose=0)

BATCH_SIZE = 32
TEST_SHARE = 0.2
SPLIT_SEEDS = (0, 1, 2)  # why: grade on 3 different splits so one lucky split can't fool us
# why: reject only the worst ~1% of photos like our training ones (darkest, blurriest, least familiar)
REJECT_PERCENTILE = 1
# A folder of photos that are NOT skin (microscope pictures of metal), used to test "not_recognised"
NOT_SKIN_FOLDER = "abrasion"


def new_models() -> tuple:
    """A fresh, untrained SVM and logistic regression (both scale the numbers first)."""
    # why: a plain SVM only gives a distance from its 'road'; calibration turns that into percentages
    svm = make_pipeline(StandardScaler(), CalibratedClassifierCV(SVC(), ensemble=False))
    logistic = make_pipeline(StandardScaler(), LogisticRegression(alpha=10, max_iter=3000))
    return svm, logistic


# why: the cache only notices changed arguments, so the settings that change the results are passed in
DESCRIBE_SETTINGS = (MODEL_NAME, BOX_MARGIN, CHECK_SIZE)


@cache.cache
def describe(samples: list[Sample], settings: tuple = DESCRIBE_SETTINGS) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """DINOv2 numbers, sharpness and brightness for every sample. `settings` only keys the cache."""
    embedder = Embedder()
    embeddings, sharp, bright = [], [], []
    for start in range(0, len(samples), BATCH_SIZE):
        photos = [sample.open() for sample in samples[start : start + BATCH_SIZE]]
        embeddings.append(embedder.embed(photos))
        sharp += [sharpness(photo) for photo in photos]
        bright += [brightness(photo) for photo in photos]
        log.info("described %d/%d", start + len(photos), len(samples))
    return np.vstack(embeddings), np.array(sharp), np.array(bright)


@cache.cache
def cached_group_ids(samples: list[Sample], max_difference: int = MAX_HASH_DIFFERENCE) -> np.ndarray:
    """group_ids, but only computed once. `max_difference` only keys the cache."""
    return group_ids(samples)


def clean_rows(samples: list[Sample], groups: np.ndarray) -> np.ndarray:
    """True for samples we keep. Drops photos whose copies disagree on the label (we can't grade those)."""
    labels_per_group: dict[int, set[str]] = {}
    for sample, group in zip(samples, groups, strict=True):
        labels_per_group.setdefault(group, set()).add(sample.label)
    return np.array([len(labels_per_group[group]) == 1 for group in groups])


def evaluate(embeddings: np.ndarray, labels: np.ndarray, groups: np.ndarray) -> float:
    """Grade on held-out photos (all copies of a photo stay on one side). Returns the similarity cut-off."""
    test_similarities = []
    for seed in SPLIT_SEEDS:
        splitter = GroupShuffleSplit(n_splits=1, test_size=TEST_SHARE, random_state=seed)
        train, test = next(splitter.split(embeddings, labels, groups))
        svm, logistic = new_models()
        svm.fit(embeddings[train], labels[train])
        logistic.fit(embeddings[train], labels[train])

        scores, agree = combine(svm, logistic, embeddings[test])
        right = svm.classes_[scores.argmax(axis=1)] == labels[test]
        sure = agree & (scores.max(axis=1) >= SURE_CUTOFF)
        log.info(
            "split %d: %.1f%% right overall | sure on %.0f%% of photos, %.1f%% of those right, %d sure-but-wrong",
            seed, 100 * right.mean(), 100 * sure.mean(), 100 * right[sure].mean(), (sure & ~right).sum(),
        )
        test_similarities.append(closest_similarity(unit_rows(embeddings[train]), embeddings[test]))
    # why: real injury photos the model never saw are this similar to the training photos (or more) 99% of the time
    return float(np.percentile(np.concatenate(test_similarities), REJECT_PERCENTILE))


def check_not_skin(data_dir: Path, known: np.ndarray, min_similarity: float) -> None:
    """Sanity check: how many non-skin photos does the 'not_recognised' check catch?"""
    paths = sorted((data_dir / NOT_SKIN_FOLDER).glob("*/*/*.jpg"))
    if not paths:
        log.info("no not-skin test photos found, skipping that check")
        return
    samples = [Sample(path, "none", str(path)) for path in paths]
    embeddings, _, _ = describe(samples)
    caught = closest_similarity(known, embeddings) < min_similarity
    log.info("not-skin check: caught %d of %d non-skin photos (%.0f%%)", caught.sum(), len(caught), 100 * caught.mean())


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv(PROJECT_ROOT / ".env")
    data_dir = Path(os.environ["DATA_DIR"])

    samples = load_samples(data_dir)
    log.info("%d training samples found", len(samples))
    embeddings, sharp, bright = describe(samples)
    groups = cached_group_ids(samples)

    keep = clean_rows(samples, groups)
    embeddings, sharp, bright, groups = embeddings[keep], sharp[keep], bright[keep], groups[keep]
    labels = np.array([sample.label for sample in samples])[keep]
    whole_photos = np.array([sample.box is None for sample in samples])[keep]
    log.info("kept %d samples (%d distinct photos) after dropping disagreeing labels", len(labels), len(set(groups)))

    min_similarity = evaluate(embeddings, labels, groups)

    svm, logistic = new_models()
    svm.fit(embeddings, labels)
    logistic.fit(embeddings, labels)
    known = unit_rows(embeddings)
    check_not_skin(data_dir, known, min_similarity)

    MODEL_FILE.parent.mkdir(exist_ok=True)
    joblib.dump(
        {
            "svm": svm,
            "logistic": logistic,
            "known_embeddings": known.astype(np.float16),  # why: half the file size, precise enough here
            "min_similarity": min_similarity,
            # why: tiny box crops look blurry once enlarged; judge sharpness against full photos only,
            # since users send full-size (or roughly cropped) phone photos
            "min_sharpness": float(np.percentile(sharp[whole_photos], REJECT_PERCENTILE)),
            "min_brightness": float(np.percentile(bright, REJECT_PERCENTILE)),
        },
        MODEL_FILE,
    )
    log.info("saved %s (%.1f MB)", MODEL_FILE.relative_to(PROJECT_ROOT), MODEL_FILE.stat().st_size / 1e6)


if __name__ == "__main__":
    main()
