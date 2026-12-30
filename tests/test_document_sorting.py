# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""ADR 0061: sorting scanned documents with CLIP, zero-shot. The model is replaced by
small hand-made vectors so the maths and the API are tested without a download."""

import io
from collections.abc import Sequence

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from PIL import Image
from test_workspace import app, auth, client, signup  # noqa: F401

from gst_copilot.api.documents import _classifier
from gst_copilot.vision.doctype import DOC_TYPES, DocType, DocumentClassifier, sniff_image, softmax

TYPES = (
    DocType("tax_invoice", "Tax invoice", ("invoice a", "invoice b"), "Book it."),
    DocType("eway_bill", "E-way bill", ("eway",), "Match it."),
    DocType("receipt", "Shop receipt", ("receipt",), "No ITC."),
)
AXIS = {
    "invoice a": [1, 0.2, 0],
    "invoice b": [1, -0.2, 0],
    "eway": [0, 1, 0],
    "receipt": [0, 0, 1],
}


class FakeTexts:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[float(x) for x in AXIS[t]] for t in texts]


def _png(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, "PNG")
    return buf.getvalue()


class FakeImages:
    """Red reads as an invoice, green as an e-way bill, grey as halfway between."""

    def embed(self, images: Sequence[bytes]) -> list[list[float]]:
        out = []
        for b in images:
            r, g, _ = Image.open(io.BytesIO(b)).convert("RGB").getpixel((0, 0))
            out.append([r / 255, g / 255, 0.0])
        return out


def test_zero_shot_picks_the_nearest_description_set() -> None:
    texts = FakeTexts()
    clf = DocumentClassifier(FakeImages(), texts, TYPES, min_confidence=0.6)
    # Descriptions are embedded once, when the classifier is built.
    assert texts.calls == [["invoice a", "invoice b"], ["eway"], ["receipt"]]
    red, green, grey = clf.classify([_png((255, 0, 0)), _png((0, 255, 0)), _png((128, 128, 0))])
    assert (red.key, red.title, red.advice) == ("tax_invoice", "Tax invoice", "Book it.")
    assert red.confidence > 0.99 and [g.key for g in red.top] == [
        "tax_invoice",
        "eway_bill",
        "receipt",
    ]
    assert green.key == "eway_bill"
    # Equally near two types: not guessed, flagged for a person.
    assert grey.key == "unsure" and grey.title == "Unsure"
    assert grey.advice.startswith("Could be a")
    assert {g.key for g in grey.top[:2]} == {"tax_invoice", "eway_bill"}
    assert clf.classify([]) == []


def test_softmax_is_stable_with_clip_scale_logits() -> None:
    p = softmax([100 * 0.31, 100 * 0.29, 100 * 0.05])
    assert abs(sum(p) - 1) < 1e-9 and p[0] > p[1] > p[2]
    assert softmax([1000.0, 0.0])[0] == pytest.approx(1.0)


def test_built_in_types_are_complete() -> None:
    keys = [t.key for t in DOC_TYPES]
    assert len(keys) == len(set(keys))
    assert {"tax_invoice", "eway_bill", "bank_statement", "not_document"} <= set(keys)
    assert all(t.prompts and t.advice for t in DOC_TYPES)


def test_images_are_recognised_by_their_first_bytes() -> None:
    assert sniff_image(_png((0, 0, 0))[:16]) == "image/png"
    assert sniff_image(b"\xff\xd8\xff\xe0\x00\x10JFIF") == "image/jpeg"
    assert sniff_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert sniff_image(b"%PDF-1.7") is None and sniff_image(b"<svg") is None


async def test_classify_endpoint(app: FastAPI, client: AsyncClient) -> None:
    h = auth(await signup(client))
    r = await client.get("/documents/types", headers=h)
    assert r.json()["enabled"] is False and len(r.json()["types"]) == len(DOC_TYPES)
    one = [("files", ("a.png", _png((255, 0, 0)), "image/png"))]
    assert (await client.post("/documents/classify", headers=h, files=one)).status_code == 501

    clf = DocumentClassifier(FakeImages(), FakeTexts(), TYPES, min_confidence=0.6)
    app.dependency_overrides[_classifier] = lambda: clf
    files = [
        ("files", ("invoice.png", _png((255, 0, 0)), "image/png")),
        ("files", ("ewb.png", _png((0, 255, 0)), "image/png")),
    ]
    r = await client.post("/documents/classify", headers=h, files=files)
    assert r.status_code == 200, r.text
    got = r.json()["results"]
    assert [(x["filename"], x["key"]) for x in got] == [
        ("invoice.png", "tax_invoice"),
        ("ewb.png", "eway_bill"),
    ]
    assert len(got[0]["top"]) == 3

    pdf = [("files", ("x.png", b"%PDF-1.7" + b"\x00" * 100, "image/png"))]
    assert (await client.post("/documents/classify", headers=h, files=pdf)).status_code == 415
    broken = [("files", ("x.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, "image/png"))]
    assert (await client.post("/documents/classify", headers=h, files=broken)).status_code == 422
    many = [("files", (f"{i}.png", _png((255, 0, 0)), "image/png")) for i in range(21)]
    assert (await client.post("/documents/classify", headers=h, files=many)).status_code == 422
    huge = [("files", ("big.png", _png((1, 1, 1)) + b"\x00" * (10 * 1024 * 1024), "image/png"))]
    assert (await client.post("/documents/classify", headers=h, files=huge)).status_code == 413

    client.cookies.clear()
    assert (await client.post("/documents/classify", files=files)).status_code == 401
