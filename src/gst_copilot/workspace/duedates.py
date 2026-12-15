"""Suggested GST return due dates, to pre-fill a firm's compliance calendar.

These are the standing statutory dates for regular taxpayers:

- GSTR-1 (monthly): 11th of the next month (section 37, rule 59)
- GSTR-1 (quarterly, QRMP): 13th of the month after the quarter
- GSTR-3B (monthly): 20th of the next month (section 39, rule 61)
- GSTR-3B (quarterly, QRMP): 22nd of the month after the quarter in the states listed in
  QRMP_22ND_STATES, 24th in every other state and union territory (proviso to rule 61(5),
  Notification 76/2020-Central Tax). Unknown state: 22nd, the earlier, safer date.
- GSTR-9 (annual): 31 December after the financial year (section 44)

The government often extends dates by notification. A suggested date is a planning
aid: staff should confirm it against the latest notification before relying on it.
"""

from dataclasses import dataclass
from datetime import date

DISCLAIMER = (
    "Standard statutory due dates. The government often extends them by notification: "
    "confirm before relying on a date."
)


@dataclass(frozen=True)
class DueItem:
    kind: str
    period: str
    title: str
    due_date: date


# State codes (the first two digits of a GSTIN) whose quarterly GSTR-3B is due on the
# 22nd: Chhattisgarh, Madhya Pradesh, Gujarat, Dadra and Nagar Haveli and Daman and Diu
# (25 and 26), Maharashtra, Karnataka, Goa, Lakshadweep, Kerala, Tamil Nadu, Puducherry,
# Andaman and Nicobar Islands, Telangana, Andhra Pradesh. Everyone else: the 24th.
QRMP_22ND_STATES = frozenset(
    {"22", "23", "24", "25", "26", "27", "29", "30", "31", "32", "33", "34", "35", "36", "37"}
)
_KNOWN_STATES = frozenset(f"{n:02d}" for n in range(1, 39)) | {"97"}


def qrmp_3b_day(state_code: str | None) -> int:
    if state_code is None or state_code not in _KNOWN_STATES:
        return 22
    return 22 if state_code in QRMP_22ND_STATES else 24


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def quarter_of(month: int) -> int:
    """Indian GST quarters follow the financial year: Apr-Jun is Q1."""
    return ((month - 4) % 12) // 3 + 1


def monthly_items(
    year: int, month: int, frequency: str, state_code: str | None = None
) -> list[DueItem]:
    """Returns due for the tax period `year-month`."""
    ny, nm = _next_month(year, month)
    period = f"{year}-{month:02d}"
    label = date(year, month, 1).strftime("%b %Y")
    if frequency == "quarterly":
        # Only the last month of a quarter (Jun, Sep, Dec, Mar) has quarterly returns.
        if month not in (3, 6, 9, 12):
            return []
        fy_start = year if month >= 4 else year - 1
        q = quarter_of(month)
        qperiod = f"FY{fy_start}-{(fy_start + 1) % 100:02d}-Q{q}"
        return [
            DueItem(
                "gstr1",
                qperiod,
                f"GSTR-1 (QRMP) for Q{q} FY{fy_start}-{(fy_start + 1) % 100:02d}",
                date(ny, nm, 13),
            ),
            DueItem(
                "gstr3b",
                qperiod,
                f"GSTR-3B (QRMP) for Q{q} FY{fy_start}-{(fy_start + 1) % 100:02d}",
                date(ny, nm, qrmp_3b_day(state_code)),
            ),
        ]
    return [
        DueItem("gstr1", period, f"GSTR-1 for {label}", date(ny, nm, 11)),
        DueItem("gstr3b", period, f"GSTR-3B for {label}", date(ny, nm, 20)),
        DueItem("itc_recon", period, f"ITC reconciliation (GSTR-2B) for {label}", date(ny, nm, 18)),
    ]


def annual_item(fy_start: int) -> DueItem:
    fy = f"FY{fy_start}-{(fy_start + 1) % 100:02d}"
    return DueItem("gstr9", fy, f"GSTR-9 annual return for {fy}", date(fy_start + 1, 12, 31))
