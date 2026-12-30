"""Sort scanned documents by type with CLIP, zero-shot (ADR 0061).

Clients send a pile of photos: invoices, e-way bills, bank statements, receipts, notices.
CLIP puts an image and a sentence in the same vector space, so the type is the label
whose descriptions sit closest to the image. No training: a new type is a new sentence.

Each type has several descriptions; their embeddings are averaged (prompt ensembling,
as in the CLIP paper), which is steadier than one sentence. Scores are a softmax over
cosine similarity times CLIP's logit scale (100).

The model (ViT-B/32 through fastembed, ONNX on CPU, about 600 MB on disk and in memory)
is loaded on first use. It is downloaded once from Hugging Face.
"""

import asyncio
import io
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

from gst_copilot.config import get_settings

log = logging.getLogger("gst_copilot.vision")
LOGIT_SCALE = 100.0  # CLIP ViT-B/32's learned temperature


@dataclass(frozen=True)
class DocType:
    key: str
    title: str
    prompts: tuple[str, ...]
    advice: str


DOC_TYPES: tuple[DocType, ...] = (
    DocType(
        "tax_invoice",
        "Tax invoice",
        (
            "a scanned GST tax invoice with a table of items, HSN codes and tax amounts",
            "a photo of a printed tax invoice from a supplier",
            "an invoice document with GSTIN, invoice number and total amount",
        ),
        "Check it in Invoice details, then book it for ITC.",
    ),
    DocType(
        "credit_debit_note",
        "Credit or debit note",
        (
            "a scanned credit note document",
            "a debit note issued against an earlier invoice",
        ),
        "Report it in GSTR-1 (CDNR) and adjust ITC.",
    ),
    DocType(
        "eway_bill",
        "E-way bill",
        (
            "an e-way bill printout with a QR code, vehicle number and transporter details",
            "a printed electronic way bill for moving goods by truck",
        ),
        "Match it to its invoice; keep it with the goods-movement file.",
    ),
    DocType(
        "bank_statement",
        "Bank statement",
        (
            "a bank account statement with rows of dates, debits, credits and balance",
            "a printed bank passbook page",
        ),
        "Use it for payment dates (180-day ITC rule) and reconciliation.",
    ),
    DocType(
        "receipt",
        "Shop receipt",
        (
            "a small thermal paper till receipt from a shop or restaurant",
            "a cash memo or bill of supply from a small shop",
        ),
        "Usually no ITC unless it is a tax invoice with the buyer's GSTIN.",
    ),
    DocType(
        "notice_letter",
        "Notice or letter",
        (
            "an official government notice letter on letterhead with a reference number",
            "a typed formal letter with a signature and stamp",
        ),
        "If it is a GST notice, add it under Notices to track the reply date.",
    ),
    DocType(
        "id_card",
        "PAN card or ID",
        (
            "a photo of an Indian PAN card",
            "an identity card with a photograph of a person",
        ),
        "Keep it in the client's KYC file, not with invoices.",
    ),
    DocType(
        "cheque",
        "Cheque",
        ("a photo of a bank cheque", "a cancelled cheque leaf with a bank name and IFSC"),
        "Keep it with bank details.",
    ),
    DocType(
        "not_document",
        "Not a document",
        (
            "a photo of a person",
            "a photo of a group of people working in an office",
            "a photo of a room, a street or an object",
            "a blurry photo of nothing in particular",
        ),
        "Ask the client for a clearer scan.",
    ),
)


class ImageEmbedder(Protocol):
    def embed(self, images: Sequence[bytes]) -> list[list[float]]: ...


class TextEmbedder(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Guess:
    key: str
    title: str
    confidence: float


@dataclass(frozen=True)
class Classification:
    key: str  # "unsure" when the best guess is below the threshold
    title: str
    confidence: float
    advice: str
    top: list[Guess]


def _unit(v: Sequence[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _mean(vectors: Sequence[Sequence[float]]) -> list[float]:
    return [sum(col) / len(vectors) for col in zip(*vectors, strict=True)]


def softmax(scores: Sequence[float]) -> list[float]:
    m = max(scores)
    e = [math.exp(s - m) for s in scores]
    t = sum(e)
    return [x / t for x in e]


class DocumentClassifier:
    def __init__(
        self,
        images: ImageEmbedder,
        texts: TextEmbedder,
        types: Sequence[DocType] = DOC_TYPES,
        min_confidence: float = 0.45,
    ) -> None:
        self._images, self._types, self._min = images, list(types), min_confidence
        self._class_vectors = [
            _unit(_mean([_unit(v) for v in texts.embed(t.prompts)])) for t in types
        ]

    def classify(self, images: Sequence[bytes]) -> list[Classification]:
        if not images:
            return []
        out = []
        for vec in self._images.embed(images):
            img = _unit(vec)
            sims = [sum(a * b for a, b in zip(img, c, strict=True)) for c in self._class_vectors]
            probs = softmax([LOGIT_SCALE * s for s in sims])
            ranked = sorted(zip(self._types, probs, strict=True), key=lambda p: -p[1])
            top = [Guess(t.key, t.title, round(p, 4)) for t, p in ranked[:3]]
            best, p = ranked[0]
            if p < self._min:
                out.append(
                    Classification(
                        "unsure",
                        "Unsure",
                        round(p, 4),
                        f"Could be a {best.title.lower()}; check it by eye.",
                        top,
                    )
                )
            else:
                out.append(Classification(best.key, best.title, round(p, 4), best.advice, top))
        return out

    async def aclassify(self, images: Sequence[bytes]) -> list[Classification]:
        return await asyncio.to_thread(self.classify, images)


class _FastEmbedImages:
    def __init__(self, model: Any) -> None:
        self._model = model

    def embed(self, images: Sequence[bytes]) -> list[list[float]]:
        from PIL import Image

        pics = [Image.open(io.BytesIO(b)).convert("RGB") for b in images]
        return [list(map(float, v)) for v in self._model.embed(pics)]


class _FastEmbedTexts:
    def __init__(self, model: Any) -> None:
        self._model = model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(map(float, v)) for v in self._model.embed(list(texts))]


def load_clip(model: str, cache_dir: str | None = None) -> DocumentClassifier:
    """fastembed's CLIP pair: '<model>-vision' and '<model>-text'."""
    from fastembed import ImageEmbedding, TextEmbedding

    images = ImageEmbedding(f"{model}-vision", cache_dir=cache_dir)
    texts = TextEmbedding(f"{model}-text", cache_dir=cache_dir)
    return DocumentClassifier(
        _FastEmbedImages(images),
        _FastEmbedTexts(texts),
        min_confidence=get_settings().doc_classifier_min_confidence,
    )


@lru_cache
def get_document_classifier() -> DocumentClassifier | None:
    s = get_settings()
    if s.doc_classifier != "clip":
        return None
    log.info("loading the document classifier %s", s.doc_classifier_model)
    return load_clip(s.doc_classifier_model, s.doc_classifier_cache_dir or None)


# Images a phone or scanner makes, by their first bytes.
def sniff_image(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    return None
