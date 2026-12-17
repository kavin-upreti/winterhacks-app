"""Try the photo check on any image from the terminal.

Run:  python -m classifier.try_photo path/to/photo.jpg [more photos...]
"""

import sys
from pathlib import Path

from PIL import Image

from classifier.predict import PhotoClassifier


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: python -m classifier.try_photo PHOTO [PHOTO ...]")
    classifier = PhotoClassifier()
    for name in sys.argv[1:]:
        try:
            with Image.open(Path(name)) as photo:
                result = classifier.check(photo)
        except OSError as error:
            print(f"{name}: can't open it ({error})")
            continue
        print(f"{name}: {result.status}  top two: {result.top_two}  scores: {result.scores}")


if __name__ == "__main__":
    main()
