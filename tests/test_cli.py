"""Tests for GST Copilot 2.0 Command-Line Interface (CLI)."""

import json
from pathlib import Path

import pytest

from gst_copilot import cli


@pytest.fixture
def sample_csv_files(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Create sample books, GSTR-2B, and Form 26AS/AIS test files."""
    books_csv = tmp_path / "books.csv"
    books_csv.write_text(
        "row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,"
        "taxable_value,igst,cgst,sgst,books_period\n"
        "R001,29ABCDE1234F1Z5,Supplier Alpha,INV-001,2026-05-10,"
        "100000.00,18000.00,0.00,0.00,2026-05\n"
        "R002,29XYZAB5678C1Z2,Supplier Beta,INV-002,2026-05-12,"
        "6000000.00,0.00,540000.00,540000.00,2026-05\n",
        encoding="utf-8",
    )

    twob_csv = tmp_path / "gstr2b.csv"
    twob_csv.write_text(
        "row_id,supplier_gstin,trade_name,invoice_no,invoice_date,"
        "taxable_value,igst,cgst,sgst,return_period,itc_available\n"
        "B001,29ABCDE1234F1Z5,Supplier Alpha,INV-001,2026-05-10,"
        "100000.00,18000.00,0.00,0.00,2026-05,Y\n",
        encoding="utf-8",
    )

    ais_json = tmp_path / "ais.json"
    ais_json.write_text(
        json.dumps(
            {
                "aisDetails": [
                    {
                        "deductorPan": "ABCDE1234F",
                        "deductorName": "Supplier Alpha",
                        "section": "194Q",
                        "date": "2026-05-10",
                        "grossAmount": "100000.00",
                        "tdsDeposited": "100.00",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    return books_csv, twob_csv, ais_json


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify `gst-copilot version` output."""
    code = cli.main(["version"])
    assert code == 0
    captured = capsys.readouterr().out
    assert "GST Copilot v" in captured
    assert "Engine A (Probabilistic AI)" in captured


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify top-level and subcommand --help flags."""
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr().out
    assert "Enterprise Tax Intelligence" in captured

    with pytest.raises(SystemExit) as exc_sub:
        cli.main(["recon", "--help"])
    assert exc_sub.value.code == 0
    captured_sub = capsys.readouterr().out
    assert "--books" in captured_sub


def test_cli_server_parser() -> None:
    """Verify server argument parsing."""
    parser = cli.build_parser()
    args = parser.parse_args(["server", "--host", "127.0.0.1", "--port", "9000", "--reload"])
    assert args.subcommand == "server"
    assert args.host == "127.0.0.1"
    assert args.port == 9000
    assert args.reload is True


def test_cli_recon_subcommand(
    sample_csv_files: tuple[Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify `gst-copilot recon` 4-tier execution."""
    books, twob, _ = sample_csv_files
    out_csv = tmp_path / "recon_results.csv"

    code = cli.main(
        [
            "recon",
            "--books",
            str(books),
            "--gstr2b",
            str(twob),
            "--out",
            str(out_csv),
            "--tolerance",
            "1.0",
        ]
    )
    assert code == 0
    assert out_csv.exists()


def test_cli_notice_subcommand(
    sample_csv_files: tuple[Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify `gst-copilot notice` letterhead generation."""
    books, twob, _ = sample_csv_files
    out_dir = tmp_path / "notices"

    code = cli.main(
        [
            "notice",
            "--books",
            str(books),
            "--gstr2b",
            str(twob),
            "--out-dir",
            str(out_dir),
            "--recipient-gstin",
            "29TESTG1234F1Z5",
            "--recipient-name",
            "Acme Enterprises",
        ]
    )
    assert code == 0
    captured = capsys.readouterr().out
    assert "statutory demand notices" in captured.lower()
    # Ensure notice HTML file was written to disk
    html_files = list(out_dir.glob("*.html"))
    assert len(html_files) > 0


def test_cli_tds_subcommand(
    sample_csv_files: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify `gst-copilot tds` Section 194Q compliance analysis."""
    books, _, _ = sample_csv_files
    code = cli.main(["tds", "--books", str(books), "--turnover-exceeds-10cr"])
    assert code == 0
    captured = capsys.readouterr().out
    assert "Section 194Q Evaluation" in captured
    assert "Suppliers Breaching" in captured


def test_cli_ais_subcommand(
    sample_csv_files: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify `gst-copilot ais` Clause 44 cross-reconciliation."""
    books, _, ais = sample_csv_files
    code = cli.main(["ais", "--books", str(books), "--ais", str(ais)])
    assert code == 0
    captured = capsys.readouterr().out
    assert "Cross-Reconciliation" in captured
    assert "Matched Records" in captured


def test_cli_benchmark_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify `gst-copilot benchmark` execution."""
    code = cli.main(["benchmark", "--invoices", "200"])
    assert code == 0
    captured = capsys.readouterr().out
    assert "ENTERPRISE RECONCILIATION BENCHMARK" in captured
    assert "Performance & Throughput Summary Table" in captured


def test_cli_eval_ablations_subcommand(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify `gst-copilot eval-ablations` execution."""
    out_dir = tmp_path / "results"
    golden_file = Path("eval/golden/all_golden.jsonl")
    code = cli.main(["eval-ablations", "--golden", str(golden_file), "--out-dir", str(out_dir)])
    assert code == 0
    captured = capsys.readouterr().out
    assert "Retrieval & Quality Ablation Matrix" in captured
    assert "Systematic Ablation Results Table" in captured
    assert (out_dir / "ablation_summary.md").exists()
    assert (out_dir / "ablation_summary.json").exists()


def test_cli_no_args_raises_system_exit() -> None:
    """Verify calling without arguments exits non-zero."""
    with pytest.raises(SystemExit) as exc_info:
        cli.main([])
    assert exc_info.value.code != 0
