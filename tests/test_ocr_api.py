"""Tests for the OCR API router (/ocr)."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app

PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 128


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app()),
        base_url="http://testserver",
    ) as c:
        yield c


async def test_ocr_missing_file(client: AsyncClient) -> None:
    res = await client.post("/ocr")
    assert res.status_code == 422


async def test_ocr_wrong_type(client: AsyncClient) -> None:
    files = {"file": ("note.txt", b"hello world", "text/plain")}
    res = await client.post("/ocr", files=files)
    assert res.status_code == 415


async def test_ocr_valid_png(client: AsyncClient) -> None:
    files = {"file": ("invoice.png", PNG_MAGIC, "image/png")}
    res = await client.post("/ocr", files=files)
    assert res.status_code == 200
    body = res.json()
    assert body["mime"] == "image/png"
    assert "text" in body


async def test_ocr_oversize(client: AsyncClient) -> None:
    big = PNG_MAGIC + b"\x00" * (10 * 1024 * 1024 + 1)
    files = {"file": ("big.png", big, "image/png")}
    res = await client.post("/ocr", files=files)
    assert res.status_code == 413
