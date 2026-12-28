"""Sort scanned documents by type (ADR 0061).

GET  /documents/types     the types the sorter knows, and whether it is on
POST /documents/classify  up to 20 images (JPEG, PNG, WebP; 10 MB each) -> a type each

Images are classified in memory and dropped; nothing is stored.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel

from gst_copilot.vision.doctype import (
    DOC_TYPES,
    DocumentClassifier,
    get_document_classifier,
    sniff_image,
)
from gst_copilot.workspace.deps import ToolUser

router = APIRouter(prefix="/documents", tags=["documents"])
MAX_FILES = 20
MAX_BYTES = 10 * 1024 * 1024


class TypeOut(BaseModel):
    key: str
    title: str
    advice: str


class TypesOut(BaseModel):
    enabled: bool
    types: list[TypeOut]


class GuessOut(BaseModel):
    key: str
    title: str
    confidence: float


class ResultOut(BaseModel):
    filename: str
    key: str
    title: str
    confidence: float
    advice: str
    top: list[GuessOut]


class ClassifyOut(BaseModel):
    results: list[ResultOut]


def _classifier() -> DocumentClassifier | None:
    try:
        return get_document_classifier()
    except Exception as exc:  # the model could not be downloaded or loaded
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"The document sorter could not load its model ({type(exc).__name__}).",
        ) from exc


@router.get("/types", response_model=TypesOut)
async def document_types(principal: ToolUser) -> TypesOut:
    from gst_copilot.config import get_settings

    return TypesOut(
        enabled=get_settings().doc_classifier == "clip",
        types=[TypeOut(key=t.key, title=t.title, advice=t.advice) for t in DOC_TYPES],
    )


@router.post("/classify", response_model=ClassifyOut)
async def classify_documents(
    files: Annotated[list[UploadFile], File(description="Scans or photos")],
    principal: ToolUser,
    classifier: Annotated[DocumentClassifier | None, Depends(_classifier)],
) -> ClassifyOut:
    if classifier is None:
        raise HTTPException(
            status.HTTP_501_NOT_IMPLEMENTED,
            "Document sorting is off on this server (DOC_CLASSIFIER=clip turns it on).",
        )
    if not files or len(files) > MAX_FILES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Send 1 to {MAX_FILES} images.")
    blobs: list[bytes] = []
    names: list[str] = []
    for f in files:
        data = await f.read(MAX_BYTES + 1)
        name = (f.filename or "image")[:200]
        if len(data) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{name}: over 10 MB.")
        if sniff_image(data[:16]) is None:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"{name}: send JPEG, PNG or WebP images."
            )
        blobs.append(data)
        names.append(name)
    try:
        found = await classifier.aclassify(blobs)
    except (OSError, ValueError) as exc:  # Pillow could not decode an image
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "An image could not be read."
        ) from exc
    return ClassifyOut(
        results=[
            ResultOut(
                filename=n,
                key=c.key,
                title=c.title,
                confidence=c.confidence,
                advice=c.advice,
                top=[GuessOut(key=g.key, title=g.title, confidence=g.confidence) for g in c.top],
            )
            for n, c in zip(names, found, strict=True)
        ]
    )
