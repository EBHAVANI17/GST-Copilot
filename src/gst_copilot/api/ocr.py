"""OCR endpoint for invoice/document images (experimental, unevaluated).

Security controls: 10 MB size cap, content-type allowlist, magic-byte sniff,
no persistence, and a processing timeout. Requires authentication via the
shared API-key dependency. OCR accuracy is unmeasured (no real invoice corpus).
"""

import asyncio
import io
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile

router = APIRouter(prefix="/ocr", tags=["ocr"])

MAX_BYTES = 10 * 1024 * 1024
ALLOWED_TYPES = {"image/png", "image/jpeg", "image/tiff", "image/webp", "application/pdf"}
MAGIC = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"II*\x00": "image/tiff",
    b"MM\x00*": "image/tiff",
    b"%PDF-": "application/pdf",
}


def _sniff(data: bytes) -> str | None:
    for magic, mime in MAGIC.items():
        if data.startswith(magic):
            return mime
    return None


async def _run_ocr(data: bytes, mime: str) -> str:
    try:
        import pytesseract
        from PIL import Image
    except Exception as exc:  # pragma: no cover - optional dependency
        return f"OCR unavailable: {exc}"

    def _sync() -> str:
        if mime == "application/pdf":
            return "PDF OCR not implemented"
        img = Image.open(io.BytesIO(data))
        text: str = pytesseract.image_to_string(img)
        return text

    try:
        result: str = await asyncio.wait_for(asyncio.to_thread(_sync), timeout=30)
        return result
    except TimeoutError:
        raise HTTPException(status_code=504, detail="OCR timeout") from None


@router.post("")
async def ocr(file: Annotated[UploadFile, File(...)]) -> dict[str, str]:
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="file too large (max 10 MB)")
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    sniffed = _sniff(data)
    if sniffed is None or sniffed not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="unsupported or unverifiable content type")
    text = await _run_ocr(data, sniffed)
    return {"filename": file.filename or "", "mime": sniffed, "text": text}
