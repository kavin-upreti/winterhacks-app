"""Grade the photo classifier and save the numbers the "How Patti knows" page shows.

Run:  python -m classifier.report   (after classifier.train; reuses its cached photo descriptions)
Writes triage/data/model_report.json.
"""

import json
import logging
import os
from collections import Counter
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import GroupShuffleSplit

from classifier.dataset import load_samples
from classifier.predict import SURE_CUTOFF, combine
from classifier.train import (
    PROJECT_ROOT,
    SPLIT_SEEDS,
    TEST_SHARE,
    cached_group_ids,
    clean_rows,
    describe,
    new_models,
)

log = logging.getLogger(__name__)
REPORT_FILE = PROJECT_ROOT / "triage" / "data" / "model_report.json"


def grade(embeddings: np.ndarray, labels: np.ndarray, groups: np.ndarray, classes: list[str]) -> dict:
    """Per-split results plus one confusion matrix summed over every held-out split."""
    splits = []
    matrix = np.zeros((len(classes), len(classes)), dtype=int)
    for seed in SPLIT_SEEDS:
        # why: every copy of a photo stays on one side, so the test never contains a photo the model studied
        splitter = GroupShuffleSplit(n_splits=1, test_size=TEST_SHARE, random_state=seed)
        train, test = next(splitter.split(embeddings, labels, groups))
        svm, logistic = new_models()
        svm.fit(embeddings[train], labels[train])
        logistic.fit(embeddings[train], labels[train])
        scores, agree = combine(svm, logistic, embeddings[test])
        guessed = svm.classes_[scores.argmax(axis=1)]
        right = guessed == labels[test]
        sure = agree & (scores.max(axis=1) >= SURE_CUTOFF)
        splits.append({
            "test_photos": len(test),
            "accuracy": float(right.mean()),
            "sure_share": float(sure.mean()),
            "sure_accuracy": float(right[sure].mean()) if sure.any() else 0.0,
        })
        matrix += confusion_matrix(labels[test], guessed, labels=classes)
        log.info("split %d: %.1f%% right", seed, 100 * right.mean())
    return {"splits": splits, "confusion": matrix.tolist()}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv(PROJECT_ROOT / ".env")
    samples = load_samples(Path(os.environ["DATA_DIR"]))
    embeddings, _, _ = describe(samples)
    groups = cached_group_ids(samples)
    keep = clean_rows(samples, groups)
    embeddings, groups = embeddings[keep], groups[keep]
    labels = np.array([sample.label for sample in samples])[keep]
    classes = sorted(set(labels))

    distinct_per_label = Counter(labels[np.unique(groups, return_index=True)[1]])
    report = {
        "samples": len(labels),
        "distinct_photos": len(set(groups)),
        "classes": classes,
        "distinct_per_class": {label: int(distinct_per_label[label]) for label in classes},
        "test_share": TEST_SHARE,
        **grade(embeddings, labels, groups, classes),
    }
    REPORT_FILE.write_text(json.dumps(report, indent=1))
    log.info("wrote %s", REPORT_FILE.relative_to(PROJECT_ROOT))


if __name__ == "__main__":
    main()
