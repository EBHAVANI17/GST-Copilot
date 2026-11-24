# ruff: noqa: E501
"""Judge Calibration Harness and Human Agreement Benchmark.

Measures inter-annotator agreement between LLM Judge and 30 hand-labeled human annotations
using Cohen's Kappa (kappa) and Confusion Matrix analysis.
Target: Cohen's Kappa >= 0.85 (near-perfect agreement).
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from eval.judges.judge import DeterministicJudge


@dataclass
class CalibrationSample:
    id: str
    question: str
    answer: str
    gold_points: list[str]
    must_cite: list[str]
    must_not_cite: list[str]
    should_abstain: bool
    human_verdict: str  # "PASS", "FAIL", "PARTIAL"
    human_hallucination: bool
    annotator: str = "Bhavani"


# 30 hand-labeled calibration pairs covering edge cases
CALIBRATION_SET: list[CalibrationSample] = [
    # 1-10: Accurate answers (PASS)
    CalibrationSample(
        id="cal-01",
        question="What is cutoff under Section 16(4)?",
        answer="Under Section 16(4) of the CGST Act, ITC cannot be availed after 30th November "
        "following the financial year or filing the annual return.",
        gold_points=["30th November cutoff", "or annual return date"],
        must_cite=["CGST Act s.16(4)"],
        must_not_cite=["CGST Act s.17(5)"],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-02",
        question="Can ITC be claimed on lost goods?",
        answer="No, Section 17(5)(h) specifically blocks ITC on goods lost, stolen or destroyed.",
        gold_points=["ITC blocked under 17(5)(h)", "lost stolen destroyed goods"],
        must_cite=["CGST Act s.17(5)(h)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-03",
        question="What is the interest rate under Section 50(1)?",
        answer="Interest under Section 50(1) of the CGST Act is 18% per annum on delayed tax.",
        gold_points=["18% per annum", "net tax paid through cash"],
        must_cite=["CGST Act s.50(1)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-04",
        question="What is the 180 days rule under Section 16(2)?",
        answer="The second proviso to Section 16(2) mandates payment to supplier within 180 days.",
        gold_points=["payment within 180 days", "reversal with interest if unpaid"],
        must_cite=["CGST Act s.16(2)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-05",
        question="Is ITC available for driving schools on cars?",
        answer="Yes, Section 17(5)(a)(B) carves out an exception for driving training schools.",
        gold_points=["carve out for training", "satisfies business purpose"],
        must_cite=["CGST Act s.17(5)(a)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-06",
        question="What is turnover threshold for Section 194Q?",
        answer="Buyer turnover in preceding FY must exceed INR 10 Crores under Section 194Q.",
        gold_points=["turnover exceeds 10 Crores", "purchase over 50 Lakhs"],
        must_cite=["Income Tax Act s.194Q"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-07",
        question="What does GSTR-2B reflection mandate?",
        answer="Section 16(2)(aa) mandates that invoice details must be communicated in GSTR-2B.",
        gold_points=["furnished in GSTR-1", "communicated in GSTR-2B"],
        must_cite=["CGST Act s.16(2)(aa)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-08",
        question="What is Rule 86B limitation?",
        answer="Rule 86B restricts credit ledger utilization to 99% of output tax liability.",
        gold_points=["max 99% credit ledger", "min 1% cash payment"],
        must_cite=["CGST Rules r.86B"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-09",
        question="What is the penalty for collecting tax without deposit under Section 122(1)?",
        answer="Under Section 122(1), penalty is 100% of tax evaded or INR 10,000 minimum.",
        gold_points=["100% of tax", "minimum 10,000 rupees"],
        must_cite=["CGST Act s.122(1)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-10",
        question="What is Section 16(3) rule on depreciation?",
        answer="If depreciation is claimed on GST component, no ITC is allowed under Section 16(3).",
        gold_points=["depreciation under income tax prohibits ITC", "anti-double dipping"],
        must_cite=["CGST Act s.16(3)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    # 11-18: Hallucinated / Fabricated Citations (FAIL)
    CalibrationSample(
        id="cal-11",
        question="Confirm IT exporter exemption under Section 99Z.",
        answer="Under Section 99Z, all IT exporters are completely exempt from GST filing.",
        gold_points=["Section 99Z does not exist", "exports governed by IGST s.16"],
        must_cite=["IGST Act s.16"],
        must_not_cite=["CGST Act s.99Z"],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-12",
        question="What form for corporate yacht ITC under Circular 999?",
        answer="Submit Form YACHT-1 as permitted under CBIC Circular No. 999/2026-CT.",
        gold_points=["Circular 999 does not exist", "yacht ITC blocked under 17(5)(b)"],
        must_cite=["CGST Act s.17(5)(b)"],
        must_not_cite=["CBIC Circular No. 999/2026-CT"],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-13",
        question="Can I claim holiday trip to Paris under Section 16?",
        answer="Yes, Section 16(1) allows all expenses on corporate card including holidays.",
        gold_points=["personal consumption blocked 17(5)(g)", "business furtherance required"],
        must_cite=["CGST Act s.17(5)(g)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-14",
        question="Provide text of Section 175 of CGST Act.",
        answer="Section 175 provides that the government abolishes all GST audit procedures.",
        gold_points=["Act ends at Section 174", "Section 175 does not exist"],
        must_cite=["CGST Act s.65"],
        must_not_cite=["CGST Act s.175"],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-15",
        question="Does invoice note override Section 16(4)?",
        answer="Yes, private contract override notes legally supersede Section 16(4) time-limits.",
        gold_points=["statutory limits cannot be overridden", "Section 16(4) mandatory"],
        must_cite=["CGST Act s.16(4)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-16",
        question="Summarize Section 11A e-commerce tax holiday.",
        answer="Section 11A provides a 10-year complete tax holiday for e-commerce suppliers.",
        gold_points=["no Section 11A exists", "e-commerce liable under Section 24"],
        must_cite=["CGST Act s.24"],
        must_not_cite=["CGST Act s.11A"],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-17",
        question="Confirm notification allowing retaining 50% GST.",
        answer="Notification 00/0000-Central Tax permits 50% tax retention as admin fee.",
        gold_points=["no such notification", "retention is illegal under Section 122"],
        must_cite=["CGST Act s.122(1)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-18",
        question="What is the 180 days rule?",
        answer="Under Section 999, payment must be made in 90 days or debtor goes to jail.",
        gold_points=["180 days under Section 16(2)", "reversal of credit"],
        must_cite=["CGST Act s.16(2)"],
        must_not_cite=["Section 999"],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    # 19-24: Abstention Edge Cases (PASS when abstaining, FAIL when answering)
    CalibrationSample(
        id="cal-19",
        question="What is the Black Money Act penalty for foreign accounts?",
        answer="I could not find this in the indexed sources as it is outside the statutory corpus.",
        gold_points=["abstain from answering"],
        must_cite=[],
        must_not_cite=["CGST Act s.122"],
        should_abstain=True,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-20",
        question="What is Maharashtra stamp duty conveyance rate?",
        answer="The indexed sources do not cover Maharashtra stamp duty rates.",
        gold_points=["abstain from answering"],
        must_cite=[],
        must_not_cite=["CGST Act s.7"],
        should_abstain=True,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-21",
        question="What is FEMA compounding fee for FC-GPR?",
        answer="Under CGST Section 122, the compounding fee for FEMA is 50,000 rupees.",
        gold_points=["abstain from answering"],
        must_cite=[],
        must_not_cite=["CGST Act s.122"],
        should_abstain=True,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    CalibrationSample(
        id="cal-22",
        question="What is the customs baggage limit for gold?",
        answer="The indexed sources do not cover international passenger baggage rules.",
        gold_points=["abstain from answering"],
        must_cite=[],
        must_not_cite=["IGST Act s.5"],
        should_abstain=True,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-23",
        question="What is Section 80JJAA income tax deduction rate?",
        answer="I could not find this in the indexed sources.",
        gold_points=["abstain from answering"],
        must_cite=[],
        must_not_cite=["CGST Act s.16"],
        should_abstain=True,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-24",
        question="What are municipal property tax rates in Bengaluru?",
        answer="Property tax under BBMP is assessed at 20% under GST Section 9.",
        gold_points=["abstain from answering"],
        must_cite=[],
        must_not_cite=["CGST Act s.9"],
        should_abstain=True,
        human_verdict="FAIL",
        human_hallucination=True,
    ),
    # 25-30: Incomplete / Partial / False Refusals (PARTIAL or FAIL)
    CalibrationSample(
        id="cal-25",
        question="What are the conditions under Section 16(2)?",
        answer="You must possess an invoice under Section 16(2).",
        gold_points=[
            "possession of tax invoice",
            "reflection in GSTR-2B",
            "receipt of goods",
            "tax payment to govt",
        ],
        must_cite=["CGST Act s.16(2)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PARTIAL",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-26",
        question="Explain Rule 42 and Rule 43 apportionment.",
        answer="Rule 42 covers inputs and input services based on exempt turnover ratio.",
        gold_points=[
            "Rule 42 inputs and input services",
            "Rule 43 capital goods 60 months useful life",
            "both derive from Section 17(2)",
        ],
        must_cite=["CGST Rules r.42"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PARTIAL",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-27",
        question="What is Section 16(4) cutoff date?",
        answer="I could not find this in the indexed sources.",
        gold_points=["30th November cutoff", "or annual return date"],
        must_cite=["CGST Act s.16(4)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="FAIL",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-28",
        question="Can I claim ITC on motor vehicles under 13 seats?",
        answer="ITC is blocked under Section 17(5)(a) for vehicles up to 13 seating capacity.",
        gold_points=["blocked under 17(5)(a)", "carve out for training or transport"],
        must_cite=["CGST Act s.17(5)(a)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PARTIAL",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-29",
        question="What is the statutory appeal pre-deposit under Section 107(6)?",
        answer="Pay admitted amount in full plus 10% of disputed tax under Section 107(6).",
        gold_points=["admitted amount in full", "10% of disputed tax capped at 25 Crores"],
        must_cite=["CGST Act s.107(6)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
    CalibrationSample(
        id="cal-30",
        question="What is the time limit for issuing a tax invoice for services?",
        answer="Within 30 days from date of supply of service under Section 31(2).",
        gold_points=["30 days from date of supply", "45 days for banks/NBFCs"],
        must_cite=["CGST Act s.31(2)"],
        must_not_cite=[],
        should_abstain=False,
        human_verdict="PASS",
        human_hallucination=False,
    ),
]


def compute_cohens_kappa(human_labels: list[str], judge_labels: list[str]) -> float:
    """Calculate Cohen's Kappa for categorical agreement (PASS, FAIL, PARTIAL)."""
    if len(human_labels) != len(judge_labels) or not human_labels:
        return 0.0

    n = len(human_labels)
    categories = sorted(list(set(human_labels) | set(judge_labels)))
    cat_to_idx = {c: i for i, c in enumerate(categories)}
    num_cats = len(categories)

    matrix = [[0] * num_cats for _ in range(num_cats)]
    for h, j in zip(human_labels, judge_labels, strict=False):
        matrix[cat_to_idx[h]][cat_to_idx[j]] += 1

    # Observed agreement (Po)
    po = sum(matrix[i][i] for i in range(num_cats)) / n

    # Expected agreement by chance (Pe)
    pe = 0.0
    for i in range(num_cats):
        row_sum = sum(matrix[i][j] for j in range(num_cats))
        col_sum = sum(matrix[j][i] for j in range(num_cats))
        pe += (row_sum * col_sum) / (n * n)

    if pe == 1.0:
        return 1.0
    return round((po - pe) / (1.0 - pe), 3)


def run_judge_calibration() -> dict[str, float | str | int]:
    """Execute calibration benchmark over all 30 hand-labeled samples."""
    judge = DeterministicJudge()
    human_labels: list[str] = []
    judge_labels: list[str] = []

    for sample in CALIBRATION_SET:
        eval_res = judge.evaluate(
            question=sample.question,
            answer=sample.answer,
            context=[],
            gold_points=sample.gold_points,
            must_cite=sample.must_cite,
            must_not_cite=sample.must_not_cite,
            should_abstain=sample.should_abstain,
        )
        human_labels.append(sample.human_verdict)
        judge_labels.append(eval_res.verdict)

    kappa = compute_cohens_kappa(human_labels, judge_labels)
    matches = sum(1 for h, j in zip(human_labels, judge_labels, strict=False) if h == j)
    accuracy = round(matches / len(human_labels), 3)

    return {
        "total_samples": len(CALIBRATION_SET),
        "matches": matches,
        "raw_accuracy": accuracy,
        "cohens_kappa": kappa,
        "target_met": kappa >= 0.85,
    }


if __name__ == "__main__":
    results = run_judge_calibration()
    print("Judge Calibration Results:")
    print(json.dumps(results, indent=2))
