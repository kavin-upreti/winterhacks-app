"""Connects the web app to the photo classifier. The photo is read in memory and never saved."""

from functools import cache

from PIL import Image, UnidentifiedImageError

MAX_PHOTO_BYTES = 15 * 1024 * 1024  # 15 MB, bigger than any normal phone photo


@cache
def classifier():
    """Load the classifier (and DINOv2) once, the first time someone sends a photo."""
    # why: imported here, not at the top, so the site starts fast and torch only loads when needed
    from classifier.predict import PhotoClassifier

    return PhotoClassifier()


def check_upload(upload):
    """Run the photo check on an uploaded file. Returns a PhotoResult, or None if it isn't a readable image."""
    if upload.size > MAX_PHOTO_BYTES:
        return None
    try:
        with Image.open(upload) as photo:
            return classifier().check(photo)
    except (UnidentifiedImageError, OSError):
        return None
