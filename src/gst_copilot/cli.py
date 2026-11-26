"""Command-line interface for GST Copilot 2.0.

Provides subcommands for server hosting, reconciliation, statutory notice generation,
Section 194Q TDS evaluation, and Income Tax AIS/26AS cross-reconciliation.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from decimal import Decimal
from pathlib import Path

from gst_copilot import __version__
from gst_copilot.config import get_settings


def _cmd_version(_args: argparse.Namespace) -> int:
    """Print version and platform diagnostics."""
    print(f"GST Copilot v{__version__} — Enterprise Tax Intelligence Platform")
    print(f"Python Runtime: {sys.version.split()[0]} on {sys.platform}")
    print("Engines: Engine A (Probabilistic AI) + Engine B (Deterministic Financial Core)")
    return 0


def _cmd_server(args: argparse.Namespace) -> int:
    """Start the FastAPI application server via Uvicorn."""
    import uvicorn

    print(f"Starting GST Copilot API on http://{args.host}:{args.port} (reload={args.reload})...")
    uvicorn.run(
        "gst_copilot.api.main:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level.lower(),
    )
    return 0


def _cmd_recon(args: argparse.Namespace) -> int:
    """Execute GSTR-2B vs. Books 4-Tier Reconciliation."""
    from gst_copilot.recon.__main__ import main as recon_main

    argv = []
    if args.books:
        argv.extend(["--books", str(args.books)])
    if args.gstr2b:
        argv.extend(["--gstr2b", str(args.gstr2b)])
    if args.folder:
        argv.append(str(args.folder))
    if args.out:
        argv.extend(["--out", str(args.out)])
    if args.tolerance:
        argv.extend(["--tolerance", str(args.tolerance)])
    if args.explain:
        argv.append("--explain")
    if args.gstr3b:
        argv.append("--gstr3b")
    return recon_main(argv)


def _cmd_notice(args: argparse.Namespace) -> int:
    """Generate statutory legal demand notices for discrepant vendors."""
    from gst_copilot.recon.csvio import read_invoices
    from gst_copilot.recon.matcher import reconcile
    from gst_copilot.recon.notices import generate_vendor_notices

    if not args.books or not args.gstr2b:
        print(
            "Error: --books and --gstr2b are required to generate vendor notices.",
            file=sys.stderr,
        )
        return 1

    books = read_invoices(args.books, "books")
    twob = read_invoices(args.gstr2b, "gstr2b")
    tolerance = Decimal(args.tolerance or str(get_settings().recon_tolerance_rupees))

    results = reconcile(books, twob, tolerance)
    notices = generate_vendor_notices(
        results=results,
        books=books,
        gstr2b=twob,
        recipient_gstin=args.recipient_gstin,
        recipient_name=args.recipient_name,
    )

    print(f"Generated {len(notices)} statutory demand notices.")
    for n in notices:
        print(
            f"  - [{n.urgency_level}] {n.supplier_name} ({n.supplier_gstin}): "
            f"{n.total_invoices_affected} invoices at risk, "
            f"Tax: INR {n.total_tax_at_risk:,.2f}"
        )
        if args.out_dir:
            out_dir = Path(args.out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            safe_gstin = n.supplier_gstin.replace("/", "_")
            html_file = out_dir / f"Notice_{safe_gstin}.html"
            html_file.write_text(n.notice_html, encoding="utf-8")
            print(f"    Written A4 Letterhead: {html_file}")
    return 0


def _cmd_tds(args: argparse.Namespace) -> int:
    """Evaluate inward purchase register for Section 194Q TDS threshold compliance."""
    from gst_copilot.recon.csvio import read_invoices
    from gst_copilot.recon.tds_tcs import analyze_section_194q_compliance

    if not args.books:
        print("Error: --books is required for Section 194Q evaluation.", file=sys.stderr)
        return 1

    invoices = read_invoices(args.books, "books")
    report = analyze_section_194q_compliance(
        invoices=invoices,
        buyer_turnover_exceeds_10cr=args.turnover_exceeds_10cr,
        target_fy=args.fy,
    )

    print(f"Section 194Q Evaluation (FY: {report.financial_year}):")
    print(f"  Total Suppliers Analyzed:      {report.total_suppliers_analyzed}")
    print(f"  Suppliers Breaching ₹50L Cap:  {report.suppliers_breaching_threshold}")
    print(f"  Total Consideration > ₹50L:    INR {report.total_excess_subject_to_tds:,.2f}")
    print(f"  Mandatory TDS Liability (0.1%): INR {report.total_mandatory_tds_liability:,.2f}")
    return 0


def _cmd_ais(args: argparse.Namespace) -> int:
    """Cross-reconcile GST outward/books with Income Tax AIS/Form 26AS (Form 3CD Clause 44)."""
    from gst_copilot.recon.ais_26as import parse_ais_data, reconcile_gst_with_ais
    from gst_copilot.recon.csvio import read_invoices

    if not args.books or not args.ais:
        print(
            "Error: --books and --ais are required for Clause 44 cross-reconciliation.",
            file=sys.stderr,
        )
        return 1

    books = read_invoices(args.books, "books")
    ais_bytes = Path(args.ais).read_bytes()
    ais_txs = parse_ais_data(ais_bytes, Path(args.ais).name)

    report = reconcile_gst_with_ais(books, ais_txs, target_fy=args.fy)
    print(f"Income Tax AIS / Form 26AS Cross-Reconciliation (FY: {report.financial_year}):")
    print(f"  Total PANs Analyzed:           {report.total_customers_analyzed}")
    print(f"  Matched Records:               {report.matched_customers_count}")
    print(f"  Variance Discrepancies:        {report.variance_customers_count}")
    print(f"  Total GST Turnover:            INR {report.total_gst_turnover:,.2f}")
    print(f"  Total AIS Turnover:            INR {report.total_ais_turnover:,.2f}")
    print(f"  Net Variance:                  INR {report.net_variance:,.2f}")
    return 0


def _cmd_verify(_args: argparse.Namespace) -> int:
    """Run full 9-phase statutory production pipeline verification."""
    workspace_root = Path(__file__).resolve().parent.parent.parent
    if str(workspace_root) not in sys.path:
        sys.path.insert(0, str(workspace_root))
    from scripts.verify_production_pipeline import run_pipeline

    asyncio.run(run_pipeline())
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    """Execute enterprise reconciliation capacity and stress benchmark suite."""
    workspace_root = Path(__file__).resolve().parent.parent.parent
    if str(workspace_root) not in sys.path:
        sys.path.insert(0, str(workspace_root))
    from scripts.benchmark_reconciliation_stress import run_benchmark_suite

    return run_benchmark_suite(volumes=args.invoices, hard=args.hard)


def _cmd_eval_ablations(args: argparse.Namespace) -> int:
    """Run Engine A retrieval ablation matrix across golden dataset."""
    workspace_root = Path(__file__).resolve().parent.parent.parent
    if str(workspace_root) not in sys.path:
        sys.path.insert(0, str(workspace_root))
    from eval.runners.run_retrieval_ablations import main as ablations_main

    argv = ["--golden", str(args.golden), "--out-dir", str(args.out_dir)]
    return ablations_main(argv)


def build_parser() -> argparse.ArgumentParser:
    """Construct argument parser for the gst-copilot CLI."""
    parser = argparse.ArgumentParser(
        prog="gst-copilot",
        description="GST Copilot 2.0 — Enterprise Tax Intelligence & Reconciliation CLI",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    # 1. version
    p_ver = sub.add_parser("version", help="Print version and environment diagnostics")
    p_ver.set_defaults(func=_cmd_version)

    # 2. server
    p_srv = sub.add_parser("server", help="Start FastAPI uvicorn production server")
    p_srv.add_argument(
        "--host",
        default="0.0.0.0",  # noqa: S104
        help="Binding host address (default: 0.0.0.0)",
    )
    p_srv.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    p_srv.add_argument("--reload", action="store_true", help="Enable live code auto-reloading")
    p_srv.add_argument("--log-level", default="info", help="Log level (default: info)")
    p_srv.set_defaults(func=_cmd_server)

    # 3. recon
    p_rec = sub.add_parser("recon", help="Execute GSTR-2B vs. Books 4-Tier Reconciliation")
    p_rec.add_argument("folder", nargs="?", type=Path, help="Directory containing invoices")
    p_rec.add_argument("--books", type=Path, help="Path to Purchase Register CSV/Excel")
    p_rec.add_argument("--gstr2b", type=Path, help="Path to GSTR-2B Statement CSV/Excel/JSON")
    p_rec.add_argument("--out", type=Path, help="Output reconciliation CSV path")
    p_rec.add_argument(
        "--tolerance", default="1.0", help="Paise tolerance in Rupees (default: 1.0)"
    )
    p_rec.add_argument("--explain", action="store_true", help="Print statutory placement notes")
    p_rec.add_argument("--gstr3b", action="store_true", help="Print draft Form GSTR-3B Table 4")
    p_rec.set_defaults(func=_cmd_recon)

    # 4. notice
    p_not = sub.add_parser(
        "notice", help="Generate statutory demand notices for discrepant vendors"
    )
    p_not.add_argument("--books", required=True, type=Path, help="Path to Purchase Register CSV")
    p_not.add_argument("--gstr2b", required=True, type=Path, help="Path to GSTR-2B Statement CSV")
    p_not.add_argument("--recipient-gstin", default="29TESTG1234F1Z5", help="Recipient GSTIN")
    p_not.add_argument(
        "--recipient-name", default="Corporate Enterprise Ltd", help="Recipient Name"
    )
    p_not.add_argument("--tolerance", default="1.0", help="Tolerance in Rupees (default: 1.0)")
    p_not.add_argument("--out-dir", type=Path, help="Directory to save generated A4 HTML letters")
    p_not.set_defaults(func=_cmd_notice)

    # 5. tds
    p_tds = sub.add_parser("tds", help="Analyze Section 194Q TDS threshold compliance")
    p_tds.add_argument("--books", required=True, type=Path, help="Path to Purchase Register CSV")
    p_tds.add_argument(
        "--turnover-exceeds-10cr",
        action="store_true",
        default=True,
        help="Buyer turnover in preceding FY exceeded INR 10 Cr (default: True)",
    )
    p_tds.add_argument("--fy", help="Specific target financial year (e.g., '2026-27')")
    p_tds.set_defaults(func=_cmd_tds)

    # 6. ais
    p_ais = sub.add_parser("ais", help="Cross-reconcile GST with Income Tax Form 26AS / AIS")
    p_ais.add_argument("--books", required=True, type=Path, help="Path to GST outward invoices CSV")
    p_ais.add_argument("--ais", required=True, type=Path, help="Path to AIS JSON or 26AS CSV")
    p_ais.add_argument("--fy", help="Specific target financial year (e.g., '2026-27')")
    p_ais.set_defaults(func=_cmd_ais)

    # 7. verify-pipeline
    p_ver_pipe = sub.add_parser(
        "verify-pipeline", help="Execute 9-phase end-to-end production verification"
    )
    p_ver_pipe.set_defaults(func=_cmd_verify)

    # 8. benchmark
    p_bm = sub.add_parser(
        "benchmark", help="Execute enterprise reconciliation stress & capacity benchmark"
    )
    p_bm.add_argument(
        "--invoices",
        type=int,
        nargs="+",
        default=[500, 1000],
        help="One or more invoice counts to test (default: 500 1000)",
    )
    p_bm.add_argument(
        "--hard",
        action="store_true",
        default=True,
        help="Apply hard planted mismatch noise profile (default: True)",
    )
    p_bm.set_defaults(func=_cmd_benchmark)

    # 9. eval-ablations
    p_eval = sub.add_parser(
        "eval-ablations", help="Run Engine A retrieval ablation matrix on golden dataset"
    )
    p_eval.add_argument(
        "--golden",
        type=Path,
        default=Path("eval/golden/all_golden.jsonl"),
        help="Path to golden questions JSONL (default: eval/golden/all_golden.jsonl)",
    )
    p_eval.add_argument(
        "--out-dir",
        type=Path,
        default=Path("eval/results"),
        help="Output directory for reports (default: eval/results)",
    )
    p_eval.set_defaults(func=_cmd_eval_ablations)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    res = args.func(args)
    return int(res) if res is not None else 0


if __name__ == "__main__":
    raise SystemExit(main())
