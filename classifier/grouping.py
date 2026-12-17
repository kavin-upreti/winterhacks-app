"""Find copies of the same photo, so a test never contains a photo the model studied.

Two kinds of copies:
  1. Roboflow copies share a source name ("102_jpg.rf.<random>.jpg").
  2. The same photo in both datasets, maybe flipped or rotated: caught by a perceptual hash
     (a 64-bit fingerprint of how the photo looks), compared in all 8 orientations.
Copies of copies are joined too (A~B and B~C puts A, B and C in one group).
"""

from pathlib import Path

import imagehash
import numpy as np
from PIL import Image, ImageOps
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from classifier.dataset import Sample

# why: fingerprints that differ in at most this many of 64 bits are treated as the same photo
MAX_HASH_DIFFERENCE = 5


def orientation_hashes(path: Path) -> list[int]:
    """The photo's fingerprint in all 8 orientations (4 rotations, each also mirrored)."""
    with Image.open(path) as photo:
        rgb = photo.convert("RGB")
    hashes = []
    for turned in (rgb, ImageOps.mirror(rgb)):
        for angle in (0, 90, 180, 270):
            hashes.append(int(str(imagehash.phash(turned.rotate(angle, expand=True))), 16))
    return hashes


def matching_files(hashes: np.ndarray) -> list[tuple[int, int]]:
    """Pairs of files whose fingerprints match in some orientation. hashes: (files, 8) uint64."""
    pairs = []
    for i in range(len(hashes)):
        # compare file i's normal fingerprint with every file's 8 fingerprints
        differences = np.bitwise_count(hashes ^ hashes[i, 0]).min(axis=1)
        pairs += [(i, j) for j in np.flatnonzero(differences <= MAX_HASH_DIFFERENCE) if j != i]
    return pairs


def group_ids(samples: list[Sample]) -> np.ndarray:
    """One group number per sample. Same number = the same original photo."""
    files = sorted({sample.path for sample in samples})
    sources = sorted({sample.source for sample in samples})
    file_index = {path: i for i, path in enumerate(files)}
    source_index = {source: len(files) + i for i, source in enumerate(sources)}

    hashes = np.array([orientation_hashes(path) for path in files], dtype=np.uint64)

    # why: a graph whose dots are files and source names; anything connected is one photo
    links = matching_files(hashes)
    links += [(file_index[s.path], source_index[s.source]) for s in samples]
    rows, cols = zip(*links, strict=True)
    size = len(files) + len(sources)
    graph = coo_matrix((np.ones(len(links)), (rows, cols)), shape=(size, size))
    _, component = connected_components(graph, directed=False)
    return np.array([component[file_index[sample.path]] for sample in samples])
