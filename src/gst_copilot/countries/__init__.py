"""Country packs (ADR 0041): what changes from one tax system to the next.

Each pack says what the tax and the taxpayer number are called, how the number is
checked, the currency, which returns a client files and when they are due. The firm
workspace (clients, tasks, maker-checker, audit) is shared by every pack.

Packs: India GST (IN) and UAE VAT (AE).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from gst_copilot.recon.gstin import is_valid as gstin_is_valid
from gst_copilot.workspace.duedates import DueItem, monthly_items

TRN_RE = re.compile(r"^100\d{12}$")


@dataclass(frozen=True)
class Pack:
    code: str
    name: str
    tax: str  # "GST", "VAT"
    tax_id: str  # what the registration number is called
    tax_id_example: str
    currency: str
    returns: tuple[str, ...]  # filing forms this pack prepares
    check_id: Callable[[str], bool]

    def as_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "name": self.name,
            "tax": self.tax,
            "tax_id": self.tax_id,
            "tax_id_example": self.tax_id_example,
            "currency": self.currency,
            "returns": list(self.returns),
        }


PACKS: dict[str, Pack] = {
    "IN": Pack("IN", "India", "GST", "GSTIN", "29ABCCE1234F1ZY", "INR",
               ("GSTR1", "GSTR3B", "TDS140", "TDS144", "TCS143"), gstin_is_valid),
    "AE": Pack("AE", "United Arab Emirates", "VAT", "TRN", "100123456700003", "AED",
               ("VAT201",), lambda v: bool(TRN_RE.match(v))),
}  # fmt: skip


def get_pack(code: str) -> Pack:
    try:
        return PACKS[code]
    except KeyError:
        raise ValueError(f"No country pack for {code!r}.") from None


def normalise_tax_id(country: str, value: str) -> str:
    pack = get_pack(country)
    v = re.sub(r"[\s-]", "", value).upper() if country == "AE" else value.strip().upper()
    if not pack.check_id(v):
        if country == "AE":
            raise ValueError("not a valid UAE TRN (15 digits starting with 100)")
        raise ValueError("not a valid GSTIN (format or check character)")
    return v


def region_of(country: str, tax_id: str) -> str:
    """The state code for India (first two digits of the GSTIN); the country code otherwise."""
    return tax_id[:2] if country == "IN" else country


def _month_end(year: int, month: int) -> date:
    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return nxt - timedelta(days=1)


def uae_vat_item(year: int, month: int, frequency: str) -> DueItem | None:
    """VAT 201 is due on the 28th day after the tax period ends. Quarterly periods are taken
    to end in Mar, Jun, Sep and Dec (the FTA assigns each business its own stagger)."""
    if frequency == "quarterly" and month not in (3, 6, 9, 12):
        return None
    end = _month_end(year, month)
    label = end.strftime("%b %Y")
    if frequency == "quarterly":
        start = date(year, month - 2, 1).strftime("%b")
        label = f"{start}-{label}"
    return DueItem(
        "vat201", f"{year}-{month:02d}", f"VAT 201 for {label}", end + timedelta(days=28)
    )


def tds_items(year: int, month: int) -> list[DueItem]:
    """TDS deposit by the 7th of the next month (30 April for March), and the quarterly
    statement (Form 140) after a quarter's last month: 31 Jul, 31 Oct, 31 Jan, 31 May."""
    label = date(year, month, 1).strftime("%b %Y")
    period = f"{year}-{month:02d}"
    if month == 3:
        deposit = date(year, 4, 30)
    else:
        deposit = date(year + 1, 1, 7) if month == 12 else date(year, month + 1, 7)
    items = [DueItem("tds_deposit", period, f"TDS deposit for {label}", deposit)]
    stmt_due = {6: date(year, 7, 31), 9: date(year, 10, 31), 12: date(year + 1, 1, 31),
                3: date(year, 5, 31)}.get(month)  # fmt: skip
    if stmt_due:
        q = ((month - 4) % 12) // 3 + 1
        fy = year if month >= 4 else year - 1
        items.append(
            DueItem("tds", period, f"TDS statement (Form 140) Q{q} FY{fy}-{(fy + 1) % 100:02d}",
                    stmt_due)
        )  # fmt: skip
    return items


def due_items(
    country: str,
    year: int,
    month: int,
    frequency: str,
    region: str | None,
    tds: bool = False,
) -> list[DueItem]:
    if country == "AE":
        item = uae_vat_item(year, month, frequency)
        return [item] if item else []
    return monthly_items(year, month, frequency, region) + (tds_items(year, month) if tds else [])
