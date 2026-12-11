"""/api/classify: is a radar chip an iceberg or a ship?

This classifies 75 by 75 Sentinel-1 chips. It does not classify the bergs on the map: Copernicus
gives the tracker points, not images.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from app.config import get_settings
from app.models import ClassifyRequest, ClassifyResponse, ModelCard
from app.rate_limit import limiter
from app.services.classifier_service import Classifier

router = APIRouter(prefix="/api/classify", tags=["classify"])

_RATE = get_settings().classify_rate_limit

# A valid chip is about 250 KB of JSON; anything far bigger is not a chip.
MAX_BODY_BYTES = 512 * 1024


def _classifier(request: Request) -> Classifier:
    return request.app.state.classifier


async def _read_capped(request: Request) -> bytes:
    if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail=f"Body over {MAX_BODY_BYTES} bytes.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail=f"Body over {MAX_BODY_BYTES} bytes.")
    return bytes(body)


def _parse(body: bytes) -> ClassifyRequest:
    """Validate here, not in FastAPI, so bad requests count toward the rate limit
    and the 422 does not echo a quarter-megabyte of input back."""
    try:
        return ClassifyRequest.model_validate_json(body)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False, include_context=False)
        for error in errors:
            error["loc"] = ("body", *error["loc"])
        raise HTTPException(status_code=422, detail=errors) from exc


@router.get("/model", response_model=ModelCard)
def get_model_card(request: Request) -> ModelCard:
    card = _classifier(request).card
    if card is None:
        raise HTTPException(status_code=503, detail="The classifier's model card is missing.")
    return card


@router.post(
    "",
    response_model=ClassifyResponse,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": ClassifyRequest.model_json_schema()}},
        }
    },
)
@limiter.limit(_RATE)
async def classify(request: Request) -> ClassifyResponse:
    chip = _parse(await _read_capped(request))
    classifier = _classifier(request)
    if classifier.session is None or classifier.card is None:
        raise HTTPException(
            status_code=503, detail="The classifier is not deployed on this server."
        )
    probability = await run_in_threadpool(
        classifier.iceberg_probability, chip.band_1, chip.band_2
    )
    return ClassifyResponse(
        iceberg_probability=probability,
        label="iceberg" if probability >= 0.5 else "ship",
        model_version=classifier.card.model_version,
    )
