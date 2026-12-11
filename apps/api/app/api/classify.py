"""/api/classify: is a radar chip an iceberg or a ship?

This classifies 75 by 75 Sentinel-1 chips. It does not classify the bergs on the map: Copernicus
gives the tracker points, not images.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.config import get_settings
from app.models import ClassifyRequest, ClassifyResponse, ModelCard
from app.rate_limit import limiter
from app.services.classifier_service import Classifier

router = APIRouter(prefix="/api/classify", tags=["classify"])

_RATE = get_settings().classify_rate_limit


def _classifier(request: Request) -> Classifier:
    return request.app.state.classifier


@router.get("/model", response_model=ModelCard)
def get_model_card(request: Request) -> ModelCard:
    card = _classifier(request).card
    if card is None:
        raise HTTPException(status_code=503, detail="The classifier's model card is missing.")
    return card


@router.post("", response_model=ClassifyResponse)
@limiter.limit(_RATE)
def classify(request: Request, chip: ClassifyRequest) -> ClassifyResponse:
    classifier = _classifier(request)
    if classifier.session is None or classifier.card is None:
        raise HTTPException(
            status_code=503, detail="The classifier is not deployed on this server."
        )
    probability = classifier.iceberg_probability(chip.band_1, chip.band_2)
    return ClassifyResponse(
        iceberg_probability=probability,
        label="iceberg" if probability >= 0.5 else "ship",
        model_version=classifier.card.model_version,
    )
