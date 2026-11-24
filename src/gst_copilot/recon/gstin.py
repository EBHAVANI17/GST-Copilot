"""GSTIN format and check-character verification.

A GSTIN (Goods and Services Tax Identification Number) has 15 characters:
- Characters 1-2: 2-digit State/UT Code. The official GST e-Invoice master list
  (einvoice1.gst.gov.in/Others/MasterCodes) contains 01-27, 29-38, 96, 97 and 99.
  There is no 00, 28, 39-95 or 98.
- Characters 3-12: 10-character Permanent Account Number (PAN) of taxpayer
- Character 13: Entity code (1-9, A-Z) indicating number of registrations within state
- Character 14: Default character 'Z' (standard)
- Character 15: Check digit/character computed over the first 14 characters.

STATE CODE ENFORCEMENT:
STATE_CODES below is the verified official list and is enforced by is_valid().
Prefixes 00, 28, 39-95 and 98 are rejected. Source: GST e-Invoice master list,
einvoice1.gst.gov.in/Others/MasterCodes (40 codes: 01-27, 29-38, 96, 97, 99).
96/99 are "Other Countries" and 97 is "Other Territory"; they are valid prefixes.

ALGORITHM PROVENANCE & TECHNICAL DETAILS:
The check character is computed using the commonly documented weighted modulo-36
algorithm (alternating weights 1 and 2 over radix 36 with quotient and remainder sum).
It is often nicknamed 'Luhn mod-36' in developer tooling, but it is a base-36
weighted Luhn-variant, not the ISO/IEC 7064 MOD 37,36 pure system.
No official CBIC/GSTN primary source specifying this algorithm or its test vectors
was located; provenance remains LEGAL_VERIFICATION_PENDING and must be confirmed
independently. It must not be presented as an official GSTN or ISO standard.

LEGAL & OPERATIONAL BOUNDARY:
- A mathematically valid checksum confirms only formatting and character integrity;
- It detects single-character typographical errors and adjacent character transpositions;
- IT DOES NOT VERIFY that the GSTIN is active, registered, compliant, or non-cancelled
  on the official GST Portal. Live taxpayer verification requires an authorized GSTN API call.
"""

import re

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_SHAPE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")

# Verified against einvoice1.gst.gov.in/Others/MasterCodes. 28 was Andhra Pradesh
# before bifurcation; 37 now carries Andhra Pradesh and 38 Ladakh.
STATE_CODES = frozenset(
    [f"{n:02d}" for n in range(1, 28)] + [f"{n:02d}" for n in range(29, 39)] + ["96", "97", "99"]
)


def is_state_code(code: str) -> bool:
    """True for a code on the official state/UT master list (also used for place of supply)."""
    return code.strip() in STATE_CODES


def check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = ALPHABET.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return ALPHABET[(36 - total % 36) % 36]


def is_valid(gstin: str) -> bool:
    """Official state code, right shape and right check character.

    Says nothing about registration: see the legal boundary above.
    """
    g = gstin.strip().upper()
    return bool(_SHAPE.match(g)) and g[:2] in STATE_CODES and check_char(g[:14]) == g[14]


def state_code(gstin: str) -> str:
    return gstin[:2]


def pan_from_gstin(gstin: str) -> str:
    """Extract the 10-character PAN (characters 3-12) from a 15-character GSTIN."""
    clean = gstin.strip().upper()
    if len(clean) >= 12:
        return clean[2:12]
    return ""
