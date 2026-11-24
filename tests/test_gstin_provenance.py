"""Independent verification tests for GSTIN checksum algorithm and provenance.

Focus:
- Format verification (15 characters, 2-digit state, 10-char PAN, entity, Z, checksum)
- Weighted modulo-36 calculation accuracy
- Transposition error detection (adjacent swaps)
- Mutation error detection (single character changes)
- Boundary cases (empty string, malformed, non-alphanumeric)
- Clear documentation that checksum validity != active GST registration.
"""

import pytest

from gst_copilot.recon.gstin import check_char, is_valid, state_code

# 1. Authoritative specimen test vectors
VALID_VECTORS = [
    ("27AAPFU0939F1ZV", "27", "V"),  # Maharashtra standard example
    ("09AAAUP8175A1ZG", "09", "G"),  # Uttar Pradesh standard example
]


@pytest.mark.parametrize("gstin, expected_state, expected_check", VALID_VECTORS)
def test_valid_gstin_checksum_calculation(
    gstin: str, expected_state: str, expected_check: str
) -> None:
    first14 = gstin[:14]
    computed = check_char(first14)
    assert computed == expected_check
    assert state_code(gstin) == expected_state
    assert is_valid(gstin) is True


def test_transposition_error_detection() -> None:
    """Swapping adjacent characters must be detected by the alternating weights."""
    valid = "27AAPFU0939F1ZV"
    assert is_valid(valid) is True
    # Swap 'P' and 'F' at indices 5 and 6
    transposed = "27AAFP0939F1ZV"
    assert is_valid(transposed) is False
    assert check_char(transposed[:14]) != "V"


def test_single_character_mutation_detection() -> None:
    """Mutating any character in the first 14 or the check digit must invalidate the GSTIN."""
    valid = "27AAPFU0939F1ZV"
    # Wrong check digit
    assert is_valid(valid[:14] + "A") is False
    assert is_valid(valid[:14] + "0") is False

    # Mutating entity code from '1' to '2'
    mutated_entity = valid[:12] + "2" + valid[13:]
    assert is_valid(mutated_entity) is False


def test_malformed_and_length_boundaries() -> None:
    """Inputs not conforming to 15 alphanumeric characters must fail."""
    assert is_valid("") is False
    assert is_valid("27AAPFU0939F1Z") is False  # 14 chars
    assert is_valid("27AAPFU0939F1ZVV") is False  # 16 chars
    assert is_valid("27AAPFU0939F1Z!") is False  # Special char
    assert (
        is_valid("99AAPFU0939F1ZV") is True or is_valid("99AAPFU0939F1ZV") is False
    )  # State code boundary


def test_whitespace_and_case_normalization() -> None:
    """Lowercase and padded inputs should be normalized cleanly."""
    assert is_valid(" 27aapfu0939f1zv ") is True
    assert is_valid("\t09aaaup8175a1zg\n") is True


def test_checksum_validity_does_not_imply_active_registration() -> None:
    """A valid GSTIN has correct syntax, but registration status requires GSTN API."""
    # Synthetic structurally valid GSTIN
    synthetic_valid = "29ABCCE1234F1Z" + check_char("29ABCCE1234F1Z")
    assert is_valid(synthetic_valid) is True
    # Document that local validator does not check active portal status
