"""GSTR-3B engine: set-off order, interest, late fee and the portal JSON (ADR 0040)."""

from datetime import date
from decimal import Decimal as D

import pytest

from gst_copilot.returns.gstr3b import Tax, build_json, compute, interest, late_fee, set_off


def t(i: str = "0", c: str = "0", s: str = "0", x: str = "0") -> Tax:
    return Tax(D(i), D(c), D(s), D(x))


def test_igst_credit_goes_to_igst_first_then_cgst_sgst_before_their_own_credit() -> None:
    so = set_off(liability=t("100", "100", "100"), credit=t("250", "80", "80"))
    # The IGST credit is used up before any CGST or SGST credit.
    assert so.used["igst"] == {"igst": D("100"), "cgst": D("100"), "sgst": D("50"), "cess": D("0")}
    assert so.used["cgst"]["cgst"] == 0
    assert so.used["sgst"]["sgst"] == D("50")
    assert so.cash.total == 0
    assert so.closing_credit == t("0", "80", "30")


def test_igst_credit_covers_the_short_head_first() -> None:
    # CGST credit covers CGST, SGST credit is short: leftover IGST goes to SGST first.
    so = set_off(liability=t("0", "100", "100"), credit=t("60", "100", "20"))
    assert so.used["igst"]["sgst"] == D("60")
    assert so.used["cgst"]["cgst"] == D("100")
    assert so.used["sgst"]["sgst"] == D("20")
    assert so.cash == t("0", "0", "20")


def test_cgst_never_pays_sgst_and_cess_pays_only_cess() -> None:
    so = set_off(liability=t("0", "0", "100", "10"), credit=t("0", "500", "0", "0"))
    assert so.used["cgst"]["sgst"] == 0
    assert so.cash == t("0", "0", "100", "10")
    so = set_off(liability=t("50"), credit=t("0", "0", "0", "100"))
    assert so.cash == t("50")


def test_cgst_then_sgst_credit_pays_remaining_igst() -> None:
    so = set_off(liability=t("100", "10", "10"), credit=t("0", "50", "100"))
    assert so.used["cgst"] == {"igst": D("40"), "cgst": D("10"), "sgst": D("0"), "cess": D("0")}
    assert so.used["sgst"]["igst"] == D("60")
    assert so.cash.total == 0


def test_negative_inputs_are_refused() -> None:
    with pytest.raises(ValueError):
        set_off(t("-1"), t())


def test_interest_and_late_fee() -> None:
    days, amount = interest(D("10000"), date(2026, 12, 20), date(2027, 1, 19))
    assert days == 30
    assert amount == D("147.95")  # 10000 x 18% x 30 / 365
    assert interest(D("10000"), date(2026, 12, 20), date(2026, 12, 20)) == (0, D("0.00"))
    days, fee = late_fee(date(2026, 12, 20), date(2026, 12, 30), "upto_1_5cr", nil_return=False)
    assert (days, fee.cgst, fee.sgst) == (10, D("250.00"), D("250.00"))
    _, fee = late_fee(date(2026, 1, 20), date(2026, 12, 30), "upto_1_5cr", nil_return=False)
    assert fee.total == D("2000")
    _, fee = late_fee(date(2026, 1, 20), date(2026, 12, 30), "above_5cr", nil_return=False)
    assert fee.total == D("10000")
    _, fee = late_fee(date(2026, 1, 20), date(2026, 12, 30), "above_5cr", nil_return=True)
    assert fee.total == D("500")


Z = {"taxable_value": "0", "igst": "0", "cgst": "0", "sgst": "0", "cess": "0"}
T31 = {
    "a_outward_taxable": {**Z, "taxable_value": "100000", "igst": "9000",
                          "cgst": "4500", "sgst": "4500"},
    "b_zero_rated": Z,
    "c_nil_exempt": {**Z, "taxable_value": "5000"},
    "d_inward_reverse_charge": Z,
    "e_non_gst": Z,
}  # fmt: skip


def test_compute_and_json() -> None:
    r = compute(
        period="2026-11",
        due=date(2026, 12, 20),
        filed_on=date(2026, 12, 25),
        table_3_1=T31,
        table4={"4(A)(5)": t("3000", "1000", "1000"), "4(B)(2)": t("0", "100", "100")},
        rcm=t("0", "900", "900"),
        opening_credit=t("500"),
        turnover_band="upto_1_5cr",
    )
    assert r.itc["4(C)"] == t("3000", "1800", "1800")
    # Credit: IGST 3500 -> IGST 9000 leaves 5500; CGST 1800 -> CGST; SGST 1800 -> SGST.
    assert r.setoff.cash == t("5500", "2700", "2700")
    assert r.cash_total == t("5500", "3600", "3600")  # reverse charge in cash
    assert r.days_late == 5
    assert r.late_fee == t("0", "125", "125")
    s = r.summary()
    assert s["payable"]["igst"] == f"{D('5500') + r.interest.igst:.2f}"
    assert any("after the due date" in w for w in r.warnings)
    j = build_json(
        r,
        "29ABCDE1234F1Z5",
        T31,
        [{"place_of_supply": "27", "taxable_value": "1000", "igst": "180"}],
    )
    assert j["ret_period"] == "112026"
    assert j["sup_details"]["osup_det"]["iamt"] == 9000.0
    assert j["sup_details"]["osup_nil_exmp"]["txval"] == 5000.0
    assert j["sup_details"]["isup_rev"]["camt"] == 900.0
    avl = {x["ty"]: x for x in j["itc_elg"]["itc_avl"]}
    assert avl["ISRC"]["camt"] == 900.0 and avl["OTH"]["iamt"] == 3000.0
    assert j["itc_elg"]["itc_net"]["camt"] == 1800.0
    assert j["inter_sup"]["unreg_details"] == [{"pos": "27", "txval": 1000.0, "iamt": 180.0}]
    assert j["intr_ltfee"]["intr_details"]["iamt"] == float(r.interest.igst)


def test_nil_return_on_time() -> None:
    zero = {
        k: {"taxable_value": "0", "igst": "0", "cgst": "0", "sgst": "0", "cess": "0"} for k in T31
    }
    r = compute(
        period="2026-11",
        due=date(2026, 12, 20),
        filed_on=date(2026, 12, 30),
        table_3_1=zero,
        table4={},
        rcm=Tax(),
        opening_credit=Tax(),
        turnover_band="above_5cr",
    )
    assert r.late_fee.total == D("200")  # Rs 20 a day for a nil return
    assert r.interest.total == 0
