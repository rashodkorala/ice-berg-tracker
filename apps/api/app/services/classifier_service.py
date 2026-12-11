"""Loads the iceberg-or-ship ONNX model and its model card, and runs the model.

Both files come from ml/iceberg_ml/export.py. The card is committed; the .onnx file may not be
deployed, in which case the card is still served and classifying answers 503.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as ort
from pydantic import ValidationError

from app.models import ModelCard

logger = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).resolve().parents[2] / "models"
MODEL_NAME = "iceberg_cnn"
SIDE = 75


@dataclass(frozen=True)
class Classifier:
    card: ModelCard | None
    session: ort.InferenceSession | None

    def iceberg_probability(self, band_1: list[float], band_2: list[float]) -> float:
        if self.session is None:
            raise RuntimeError("model not loaded")
        chip = np.asarray([band_1, band_2], dtype=np.float32).reshape(1, 2, SIDE, SIDE)
        (probability,) = self.session.run(None, {"chips": chip})[0]
        return float(probability)


def load_classifier(model_dir: Path = MODEL_DIR) -> Classifier:
    card_path = model_dir / f"{MODEL_NAME}.json"
    onnx_path = model_dir / f"{MODEL_NAME}.onnx"
    try:
        card = ModelCard.model_validate_json(card_path.read_bytes())
    except (OSError, ValidationError) as exc:
        logger.error("Classifier model card %s unreadable: %s", card_path, exc)
        return Classifier(card=None, session=None)

    if not onnx_path.exists():
        logger.warning("Classifier model %s not found; classifying will answer 503", onnx_path)
        return Classifier(card=card, session=None)

    model_bytes = onnx_path.read_bytes()
    digest = hashlib.sha256(model_bytes).hexdigest()
    if digest != card.onnx_sha256:
        logger.error(
            "Classifier model %s has sha256 %s but its card says %s; not loading it",
            onnx_path,
            digest,
            card.onnx_sha256,
        )
        return Classifier(card=card, session=None)

    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    session = ort.InferenceSession(
        model_bytes, sess_options=options, providers=["CPUExecutionProvider"]
    )
    logger.info("Classifier %s loaded", card.model_version)
    return Classifier(card=card, session=session)
