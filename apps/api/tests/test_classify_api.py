"""API tests for the iceberg-or-ship classifier.

No competition chips here (Kaggle rule 7B): the only chip is a made-up oval built below.
"""

from __future__ import annotations

import shutil
from unittest.mock import AsyncMock

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.classifier_service import MODEL_DIR, MODEL_NAME, load_classifier

CARD = MODEL_DIR / f"{MODEL_NAME}.json"
ONNX = MODEL_DIR / f"{MODEL_NAME}.onnx"


def synthetic_chip() -> dict[str, list[float]]:
    """The same chip as ml/iceberg_ml/synthetic.py: a bright oval on a dark sea, in decibels."""
    yy, xx = np.mgrid[0:75, 0:75].astype(np.float64)
    blob = np.exp(-(((xx - 37) / 6) ** 2 + ((yy - 37) / 4) ** 2) / 2)
    hh = (-24 + 16 * blob).astype(np.float32)
    hv = (-30 + 10 * blob).astype(np.float32)
    return {"band_1": hh.ravel().tolist(), "band_2": hv.ravel().tolist()}


def make_client(monkeypatch, classifier=None):
    monkeypatch.setattr("app.main.ensure_indexes", AsyncMock(return_value=None))
    if classifier is not None:
        monkeypatch.setattr("app.main.load_classifier", lambda: classifier)
    return TestClient(create_app())


def test_wrong_length_is_422(monkeypatch):
    chip = synthetic_chip()
    chip["band_2"] = chip["band_2"][:-1]
    with make_client(monkeypatch) as client:
        r = client.post("/api/classify", json=chip)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "band_2"]


def test_incidence_angle_is_rejected(monkeypatch):
    with make_client(monkeypatch) as client:
        r = client.post("/api/classify", json={**synthetic_chip(), "inc_angle": 39.2})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "inc_angle"]


def test_model_card_is_served(monkeypatch):
    with make_client(monkeypatch) as client:
        r = client.get("/api/classify/model")
    assert r.status_code == 200
    card = r.json()
    assert card["chosen_variant"] in {v["name"] for v in card["variants"]}
    assert len(card["learning_curves"]) == card["n_folds"]


@pytest.mark.skipif(not ONNX.exists(), reason=f"{ONNX} is not committed; run ml export")
def test_synthetic_chip_matches_training_export(monkeypatch):
    with make_client(monkeypatch) as client:
        r = client.post("/api/classify", json=synthetic_chip())
        expected = client.get("/api/classify/model").json()["synthetic_check_probability"]
    assert r.status_code == 200
    body = r.json()
    assert body["iceberg_probability"] == pytest.approx(expected, abs=1e-4)
    assert body["label"] == ("iceberg" if expected >= 0.5 else "ship")


def test_classify_is_503_without_the_model_file(monkeypatch, tmp_path):
    shutil.copy(CARD, tmp_path / CARD.name)
    with make_client(monkeypatch, load_classifier(tmp_path)) as client:
        r = client.post("/api/classify", json=synthetic_chip())
        card = client.get("/api/classify/model")
    assert r.status_code == 503
    assert card.status_code == 200


def test_model_not_loaded_when_it_does_not_match_its_card(tmp_path):
    shutil.copy(CARD, tmp_path / CARD.name)
    (tmp_path / ONNX.name).write_bytes(b"not the model the card describes")
    classifier = load_classifier(tmp_path)
    assert classifier.card is not None
    assert classifier.session is None
