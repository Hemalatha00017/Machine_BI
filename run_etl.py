#!/usr/bin/env python3
"""
Run the machine production ETL pipeline from the command line.

Every run writes at most two things:
  1. The reference workbook  - machine_production_history.xlsx (Excel only)
  2. The Power BI dataset folder - machine_fact_table.csv, plus dim_date.csv /
     dim_machine.csv / refresh_metadata.csv (CSV only)

No timestamped snapshot files (machine_production_YYYYMMDD_HHMMSS.*) are
written. Point Power BI at the dataset folder only.

Examples:
  python run_etl.py --date 07-07-2025 --csv machine1.csv machine2.csv

  # Omit --date to process every date found across the CSVs in one run,
  # upserting one row per machine per date into the fact table and workbook.
  python run_etl.py --csv data\\*.csv --output-dir output

  # Route the Power BI dataset folder to a specific location:
  python run_etl.py --csv data\\*.csv --data-output-dir "C:\\PowerBI\\Data"
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from machine_etl.config.defaults import default_config
from machine_etl.exceptions import MachineETLError
from machine_etl.pipeline import ETLPipeline, PipelineOptions


def parse_date(value: str) -> date:
    """Parse DD-MM-YYYY or YYYY-MM-DD."""
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(
        f"Invalid date {value!r}. Use DD-MM-YYYY (e.g. 07-07-2025)."
    )


def collect_csv_paths(patterns: list[str]) -> list[Path]:
    """Expand file paths and globs into a deduplicated CSV file list."""
    files: list[Path] = []
    for pattern in patterns:
        path = Path(pattern)
        if path.is_file():
            files.append(path.resolve())
            continue
        matches = sorted(Path(path.parent if path.parent != Path(".") else Path.cwd()).glob(path.name))
        if not matches and "*" in pattern:
            matches = sorted(Path.cwd().glob(pattern))
        for match in matches:
            if match.is_file() and match.suffix.lower() == ".csv":
                files.append(match.resolve())
    unique = list(dict.fromkeys(files))
    if not unique:
        raise argparse.ArgumentTypeError(f"No CSV files found for: {patterns}")
    return unique


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Machine production ETL - Power BI dataset export.",
    )
    parser.add_argument(
        "--date",
        required=False,
        default=None,
        type=parse_date,
        help=(
            "Production date to process (DD-MM-YYYY). Optional: omit it (or "
            "leave blank) to process every date found across the CSVs."
        ),
    )
    parser.add_argument(
        "--csv",
        nargs="+",
        required=True,
        help="One or more CSV file paths (globs allowed, e.g. data\\*.csv).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="Base folder for exported files (default: ./output).",
    )
    parser.add_argument(
        "--no-history-workbook",
        action="store_true",
        help=(
            "Skip writing the reference workbook "
            "(machine_production_history.xlsx). On by default."
        ),
    )
    parser.add_argument(
        "--no-fact-table",
        action="store_true",
        help=(
            "Skip updating the Power BI dataset folder's fact table "
            "(data_output/machine_fact_table.csv). On by default."
        ),
    )
    parser.add_argument(
        "--data-output-dir",
        type=Path,
        default=None,
        help=(
            "Base folder for the Power BI dataset; a 'data_output' subfolder "
            "is created inside it. Defaults to --output-dir when omitted. "
            "Power BI should always read from this one folder."
        ),
    )
    parser.add_argument(
        "--no-support-tables",
        action="store_true",
        help=(
            "Skip the Power BI support tables (dim_date, dim_machine, "
            "refresh_metadata). Written by default alongside the fact table."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        csv_files = collect_csv_paths(args.csv)
    except argparse.ArgumentTypeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pipeline = ETLPipeline(default_config())

    if args.date is not None:
        print(f"Date       : {args.date.strftime('%d-%b-%Y')}")
    else:
        print("Date       : (none — processing all dates in source CSVs)")
    print(f"CSV files  : {len(csv_files)}")
    print(f"Output dir : {args.output_dir.resolve()}")
    print("-" * 50)

    try:
        result, outputs = pipeline.run_and_export(
            PipelineOptions(
                csv_files=csv_files,
                selected_date=args.date,
                output_dir=args.output_dir,
                write_history_workbook=not args.no_history_workbook,
                write_fact_table=not args.no_fact_table,
                fact_table_output_dir=args.data_output_dir,
                write_support_tables=not args.no_support_tables,
                log_fn=print,
            )
        )
    except MachineETLError as exc:
        print(f"\nETL failed: {exc}", file=sys.stderr)
        return 1

    print("\n--- Power BI preview ---")
    if result.powerbi.empty:
        print("(no rows)")
    else:
        print(result.powerbi.to_string(index=False))

    print("\n--- History workbook ---")
    if outputs.history_workbook:
        print(f"Excel: {outputs.history_workbook}")
    elif args.no_history_workbook:
        print("(skipped — disabled via --no-history-workbook)")
    else:
        print("(none — empty result set)")

    print("\n--- Fact table exported ---")
    if outputs.fact_table_csv:
        print(f"CSV: {outputs.fact_table_csv}")
    elif args.no_fact_table:
        print("(skipped — disabled via --no-fact-table)")
    else:
        print("(none — empty result set)")

    support_rows = [
        ("Date dimension", outputs.dim_date_csv),
        ("Machine dimension", outputs.dim_machine_csv),
        ("Refresh metadata", outputs.refresh_metadata_csv),
    ]
    print("\n--- Support tables exported ---")
    if any(csv_path for _, csv_path in support_rows):
        for label, csv_path in support_rows:
            if csv_path:
                print(f"{label:<18}: {csv_path}")
    elif args.no_support_tables:
        print("(skipped — disabled via --no-support-tables)")
    else:
        print("(none — empty result set)")

    if result.warnings:
        print("\n--- Warnings ---")
        for warning in result.warnings:
            print(f" - {warning}")

    print(f"\nDone — {len(result.powerbi)} machine row(s) exported.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())