"""Connects the web app to the photo classifier. The photo is read in memory and never saved."""

import logging
from functools import cache

from django.conf import settings
from PIL import Image, UnidentifiedImageError

log = logging.getLogger(__name__)


@cache
def classifier():
    """Load the classifier (and DINOv2) once, the first time someone sends a photo."""
    # why: imported here, not at the top, so the site starts fast and torch only loads when needed
    from classifier.predict import PhotoClassifier

    return PhotoClassifier()


def check_upload(upload):
    """Run the photo check on an uploaded file. Returns a PhotoResult, or None if it isn't a readable image."""
    if upload.size > settings.FILE_UPLOAD_MAX_MEMORY_SIZE:
        return None
    photo_classifier = classifier()  # why: outside the try, so a missing model file is a loud error, not "bad photo"
    try:
        with Image.open(upload) as photo:
            return photo_classifier.check(photo)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        log.info("unreadable photo upload")
        return None
