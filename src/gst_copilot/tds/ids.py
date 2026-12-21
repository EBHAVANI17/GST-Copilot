"""PAN and TAN: the format checks the Income-tax Department's numbers follow."""

import re

PAN_RE = re.compile(r"^[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]$")
TAN_RE = re.compile(r"^[A-Z]{4}\d{5}[A-Z]$")
PAN_HOLDER = {
    "P": "individual",
    "C": "company",
    "H": "HUF",
    "F": "firm or LLP",
    "A": "association of persons",
    "T": "trust",
    "B": "body of individuals",
    "L": "local authority",
    "J": "artificial juridical person",
    "G": "government",
}


def clean(v: str | None) -> str:
    return re.sub(r"\s", "", v or "").upper()


def is_pan(v: str | None) -> bool:
    return bool(PAN_RE.match(clean(v)))


def is_tan(v: str | None) -> bool:
    return bool(TAN_RE.match(clean(v)))


def pan_holder(pan: str) -> str:
    """The kind of holder, from the PAN's fourth character."""
    return PAN_HOLDER.get(clean(pan)[3:4], "unknown")


def pan_from_gstin(gstin: str) -> str | None:
    """Characters 3 to 12 of a GSTIN are the holder's PAN."""
    pan = clean(gstin)[2:12]
    return pan if is_pan(pan) else None
