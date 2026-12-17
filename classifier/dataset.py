"""Find the training photos and their labels in the two datasets we use."""

import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

# Folder names / box names in the datasets -> our label names. Anything not listed is ignored.
LABELS = {
    "abrasions": "abrasion",
    "Abrasions": "abrasion",
    "bruise": "bruise",
    "Bruise": "bruise",
    "burn": "burn",
    "Burn": "burn",
    "cut": "cut",
    "Cut": "cut",
    "insect_bites": "insect_bite",
    "no abnormality": "not_injury",
}

# This dataset sorts photos into one folder per label.
FOLDER_DATASET = "external-injury-final"
# This dataset draws boxes around each injury (COCO format), so we can crop to the injury.
BOX_DATASET = "wound-no-blister-2-io4ki-8t2sh"
COCO_FILE = "_annotations.coco.json"

# why: a little skin around the box gives the model context, like a user's rough crop would
BOX_MARGIN = 0.1


@dataclass(frozen=True)
class Sample:
    """One training example: a photo (or a box inside a photo) and its label."""

    path: Path
    label: str
    # why: Roboflow saves copies as "<name>.rf.<random>.jpg"; the same source = the same original photo
    source: str
    box: tuple[float, float, float, float] | None = None  # x, y, width, height in pixels

    def open(self) -> Image.Image:
        """Load the photo as RGB, cropped to the box (plus a margin) if there is one."""
        with Image.open(self.path) as photo:
            rgb = photo.convert("RGB")
        if self.box is None:
            return rgb
        x, y, width, height = self.box
        pad_x, pad_y = width * BOX_MARGIN, height * BOX_MARGIN
        return rgb.crop((
            max(0, x - pad_x),
            max(0, y - pad_y),
            min(rgb.width, x + width + pad_x),
            min(rgb.height, y + height + pad_y),
        ))


def source_name(path: Path) -> str:
    """'102_jpg.rf.c890.jpg' -> '102_jpg'."""
    return path.name.split(".rf.")[0]


def folder_samples(dataset_dir: Path) -> list[Sample]:
    """Photos sorted as <split>/<label folder>/<photo>.jpg."""
    samples = []
    for path in sorted(dataset_dir.glob("*/*/*.jpg")):
        label = LABELS.get(path.parent.name)
        if label:
            # why: names like "0_jpg" repeat across label folders but are different photos
            source = f"{dataset_dir.name}/{path.parent.name}/{source_name(path)}"
            samples.append(Sample(path, label, source))
    return samples


def box_samples(dataset_dir: Path) -> list[Sample]:
    """One sample per labelled box, read from each split's COCO file."""
    samples = []
    for coco_path in sorted(dataset_dir.glob(f"*/{COCO_FILE}")):
        coco = json.loads(coco_path.read_text())
        category_names = {category["id"]: category["name"] for category in coco["categories"]}
        files = {image["id"]: coco_path.parent / image["file_name"] for image in coco["images"]}
        for annotation in coco["annotations"]:
            label = LABELS.get(category_names[annotation["category_id"]])
            if label:
                path = files[annotation["image_id"]]
                # why: this dataset was merged from several that each count from 0, so the same
                # name can be different photos; only boxes from the same file are surely the same photo
                source = str(path)
                samples.append(Sample(path, label, source, tuple(annotation["bbox"])))
    return samples


def load_samples(data_dir: Path) -> list[Sample]:
    """Every training sample from both datasets."""
    samples = folder_samples(data_dir / FOLDER_DATASET) + box_samples(data_dir / BOX_DATASET)
    if not samples:
        raise FileNotFoundError(f"No training photos found under {data_dir}")
    return samples
