"""DINOv2: turns photos into 768 numbers that describe what they look like."""

import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

MODEL_NAME = "facebook/dinov2-base"


class Embedder:
    """Loads DINOv2 once, then describes any number of photos."""

    def __init__(self) -> None:
        # why: Apple Silicon GPU ("mps") is much faster for training; servers fall back to the CPU
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
        self.model = AutoModel.from_pretrained(MODEL_NAME).to(self.device).eval()

    def embed(self, images: list[Image.Image]) -> np.ndarray:
        """Photos in, one row of 768 numbers per photo out."""
        inputs = self.processor(images=images, return_tensors="pt").to(self.device)
        with torch.no_grad():
            return self.model(**inputs).pooler_output.cpu().numpy()
