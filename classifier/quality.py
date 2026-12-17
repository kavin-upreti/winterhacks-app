"""Simple photo checks without AI: is it sharp enough and bright enough?"""

import numpy as np
from PIL import Image

# why: measure every photo at the same size, so a big photo isn't judged differently from a small one
CHECK_SIZE = (256, 256)


def sharpness(image: Image.Image) -> float:
    """How much the brightness jumps between neighbouring pixels. Blurry photos have small jumps."""
    gray = np.asarray(image.convert("L").resize(CHECK_SIZE), dtype=float)
    # Laplacian: up + down + left + right - 4 x centre, for every pixel at once
    edges = gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:] - 4 * gray[1:-1, 1:-1]
    return float(edges.var())


def brightness(image: Image.Image) -> float:
    """Average brightness from 0 (black) to 255 (white)."""
    return float(np.asarray(image.convert("L").resize(CHECK_SIZE)).mean())
