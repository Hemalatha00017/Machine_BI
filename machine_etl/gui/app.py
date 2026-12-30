"""Tkinter GUI for the machine production ETL pipeline."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from machine_etl.config.defaults import default_config
from machine_etl.config.models import AppConfig
from machine_etl.exceptions import MachineETLError
from machine_etl.pipeline.etl_pipeline import ETLPipeline, PipelineOptions
from machine_etl.schemas.template import TEMPLATE_FILENAME, template_csv


def open_in_explorer(path: str | Path) -> None:
    """Open a file or folder in the system file manager."""
    target = Path(path)
    try:
        if sys.platform == "win32":
            if target.is_file():
                subprocess.run(
                    ["explorer", "/select,", os.path.normpath(str(target))],
                    check=False,
                )
            else:
                subprocess.run(
                    ["explorer", os.path.normpath(str(target))],
                    check=False,
                )
        elif sys.platform == "darwin":
            subprocess.run(["open", "-R", str(target)], check=False)
        else:
            subprocess.run(["xdg-open", str(target.parent if target.is_file() else target)], check=False)
    except Exception:
        pass


class MachineETLAppGUI(tk.Tk):
    """Desktop interface for running the machine production ETL pipeline."""

    def __init__(self, config: AppConfig | None = None) -> None:
        super().__init__()
        self._config = config or default_config()
        self._pipeline = ETLPipeline(self._config)
        self._csv_files: List[str] = []
        self._running = False
        self.title("Machine Production ETL")
        self.geometry("740x720")
        self.resizable(False, False)
        self._build_ui()

    def _build_ui(self) -> None:
        tk.Label(
            self,
            text="Machine Production ETL → Power BI",
            font=("Segoe UI", 14, "bold"),
        ).pack(pady=(16, 4))

        tk.Label(
            self,
            text="Process machine CSVs and export a Power BI-ready dataset.",
            fg="grey",
            font=("Segoe UI", 9),
        ).pack(pady=(0, 8))

        # Step 1 — CSV files
        frame_csv = tk.LabelFrame(
            self,
            text="Step 1 — Select machine CSV files",
            padx=8,
            pady=6,
        )
        frame_csv.pack(fill="x", padx=14, pady=5)

        list_frame = tk.Frame(frame_csv)
        list_frame.pack(side="left", fill="both", expand=True)
        scrollbar = tk.Scrollbar(list_frame, orient="vertical")
        self._csv_listbox = tk.Listbox(
            list_frame,
            height=5,
            width=64,
            yscrollcommand=scrollbar.set,
            selectmode="extended",
            font=("Segoe UI", 9),
        )
        scrollbar.config(command=self._csv_listbox.yview)
        self._csv_listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        btn_frame = tk.Frame(frame_csv)
        btn_frame.pack(side="left", padx=6)
        for label, command in (
            ("Add CSVs…", self._browse_csvs),
            ("Remove", self._remove_selected),
            ("Clear", self._clear_csvs),
            ("Save template…", self._save_template),
        ):
            tk.Button(btn_frame, text=label, width=14, command=command).pack(pady=2)

        # Step 2 — Output folder
        frame_out = tk.LabelFrame(
            self,
            text="Step 2 — Output folder (base folder for exports)",
            padx=8,
            pady=6,
        )
        frame_out.pack(fill="x", padx=14, pady=5)

        default_out = str(self._config.output.default_output_dir)
        self._output_var = tk.StringVar(value=default_out)
        tk.Entry(
            frame_out,
            textvariable=self._output_var,
            width=58,
            state="readonly",
        ).pack(side="left", padx=(0, 4))
        tk.Button(frame_out, text="Browse…", command=self._browse_output_dir).pack(
            side="left"
        )

        # Step 3 — Production date (optional)
        frame_date = tk.LabelFrame(
            self,
            text="Step 3 — Production date (optional)",
            padx=8,
            pady=6,
        )
        frame_date.pack(fill="x", padx=14, pady=5)

        tk.Label(frame_date, text="Date (DD-MM-YYYY):").pack(side="left")
        self._date_var = tk.StringVar(value="")
        tk.Entry(frame_date, textvariable=self._date_var, width=14).pack(
            side="left", padx=8
        )
        tk.Label(
            frame_date,
            text="Leave blank to process every date found in the CSV files.",
            fg="grey",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=(8, 0))

        # Step 4 — Power BI export output (history workbook + dataset folder)
        frame_data_output = tk.LabelFrame(
            self,
            text="Step 4 — Power BI export output",
            padx=8,
            pady=6,
        )
        frame_data_output.pack(fill="x", padx=14, pady=5)

        row_data_output = tk.Frame(frame_data_output)
        row_data_output.pack(fill="x")
        tk.Label(row_data_output, text="Data output folder:").pack(side="left")
        self._data_output_dir_var = tk.StringVar(value="")
        tk.Entry(row_data_output, textvariable=self._data_output_dir_var, width=44).pack(
            side="left", padx=8
        )
        tk.Button(
            row_data_output,
            text="Browse…",
            command=self._browse_data_output_dir,
        ).pack(side="left")

        tk.Label(
            frame_data_output,
            text=(
                "A 'data_output' subfolder is created here containing the fixed Power BI "
                "dataset (machine_fact_table.csv + support tables). Leave blank to use "
                "Step 2's output folder. Power BI should always read from this one folder."
            ),
            fg="grey",
            font=("Segoe UI", 8),
            justify="left",
        ).pack(fill="x", pady=(2, 4))

        self._write_history_workbook_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            frame_data_output,
            text="Also write optional reference workbook (machine_production_history.xlsx)",
            variable=self._write_history_workbook_var,
        ).pack(anchor="w")
        self._write_support_tables_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            frame_data_output,
            text="Export support tables (dim_date, dim_machine, refresh_metadata)",
            variable=self._write_support_tables_var,
        ).pack(anchor="w")

        # Progress
        self._progress = ttk.Progressbar(self, mode="indeterminate", length=680)
        self._progress.pack(padx=14, pady=(8, 0))

        # Run
        self._run_btn = tk.Button(
            self,
            text="Run ETL",
            font=("Segoe UI", 11, "bold"),
            bg="#2e7d32",
            fg="white",
            width=24,
            command=self._start_run,
        )
        self._run_btn.pack(pady=10)

        # Log
        log_frame = tk.Frame(self)
        log_frame.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        log_scroll = tk.Scrollbar(log_frame)
        log_scroll.pack(side="right", fill="y")
        self._log = tk.Text(
            log_frame,
            height=14,
            state="disabled",
            bg="#f5f5f5",
            font=("Consolas", 9),
            yscrollcommand=log_scroll.set,
        )
        self._log.pack(fill="both", expand=True)
        log_scroll.config(command=self._log.yview)

    def _browse_csvs(self) -> None:
        files = filedialog.askopenfilenames(
            title="Select machine CSV files",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        for filepath in files:
            if filepath not in self._csv_files:
                self._csv_files.append(filepath)
                self._csv_listbox.insert("end", os.path.basename(filepath))

    def _remove_selected(self) -> None:
        for index in reversed(self._csv_listbox.curselection()):
            self._csv_listbox.delete(index)
            del self._csv_files[index]

    def _clear_csvs(self) -> None:
        self._csv_files.clear()
        self._csv_listbox.delete(0, "end")

    def _save_template(self) -> None:
        target = filedialog.asksaveasfilename(
            title="Save the CSV template",
            defaultextension=".csv",
            initialfile=TEMPLATE_FILENAME,
            filetypes=[("CSV files", "*.csv")],
        )
        if target:
            Path(target).write_text(template_csv(), encoding="utf-8", newline="")

    def _browse_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="Select output folder")
        if folder:
            self._output_var.set(folder)

    def _browse_data_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="Select Power BI data output folder")
        if folder:
            self._data_output_dir_var.set(folder)

    def _log_msg(self, msg: str) -> None:
        def append() -> None:
            self._log.config(state="normal")
            self._log.insert("end", msg + "\n")
            self._log.see("end")
            self._log.config(state="disabled")

        self.after(0, append)

    def _set_running(self, running: bool) -> None:
        self._running = running
        if running:
            self._progress.start(12)
            self._run_btn.config(state="disabled", text="Running…")
        else:
            self._progress.stop()
            self._run_btn.config(state="normal", text="Run ETL")

    def _parse_selected_date(self) -> tuple[bool, Optional[date]]:
        """
        Parse the date field.

        Returns ``(is_valid, parsed_date)``. A blank field is valid and
        means "process every date found in the CSV files" (``parsed_date``
        is ``None``). Only an unparsable non-blank value is an error.
        """
        raw = self._date_var.get().strip()
        if not raw:
            return True, None
        for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
            try:
                return True, datetime.strptime(raw, fmt).date()
            except ValueError:
                continue
        messagebox.showerror(
            "Error",
            "Invalid date format.\n\n"
            "Use DD-MM-YYYY (e.g. 07-07-2025), or leave the field blank to "
            "process every date found in the CSV files.",
        )
        return False, None

    def _validate_inputs(self) -> Optional[PipelineOptions]:
        if not self._csv_files:
            messagebox.showerror("Error", "Please add at least one CSV file.")
            return None

        date_is_valid, selected_date = self._parse_selected_date()
        if not date_is_valid:
            return None

        output_dir = Path(self._output_var.get().strip())
        data_output_raw = self._data_output_dir_var.get().strip()

        return PipelineOptions(
            csv_files=list(self._csv_files),
            selected_date=selected_date,

            output_dir=output_dir,
            fact_table_output_dir=Path(data_output_raw) if data_output_raw else None,

            write_history_workbook=self._write_history_workbook_var.get(),
            write_support_tables=self._write_support_tables_var.get(),

            log_fn=self._log_msg, 
        )

    def _start_run(self) -> None:
        if self._running:
            return
        options = self._validate_inputs()
        if options is None:
            return

        self._log.config(state="normal")
        self._log.delete("1.0", "end")
        self._log.config(state="disabled")
        self._set_running(True)
        threading.Thread(target=self._run_worker, args=(options,), daemon=True).start()

    def _run_worker(self, options: PipelineOptions) -> None:
        t0 = time.perf_counter()
        selected = options.selected_date

        self._log_msg("=" * 56)
        self._log_msg("  ETL started")
        if selected is not None:
            self._log_msg(f"  Date       : {selected.strftime('%d-%b-%Y')}")
        else:
            self._log_msg("  Date       : (none — processing all dates in source CSVs)")
        self._log_msg(f"  CSV files  : {len(options.csv_files)}")
        self._log_msg(f"  Output dir : {options.output_dir}")
        data_output_preview = self._pipeline.export_manager.fact_table_csv_path(
            output_dir=options.fact_table_output_dir or options.output_dir
        ).parent
        self._log_msg(f"  Data output folder : {data_output_preview}")
        self._log_msg("=" * 56)

        try:
            options.output_dir.mkdir(parents=True, exist_ok=True)  # type: ignore[union-attr]
            result, outputs = self._pipeline.run_and_export(options)
        except MachineETLError as exc:
            self._log_msg(f"\nFAILED: {exc}")
            self.after(
                0,
                lambda: messagebox.showerror("ETL Failed", str(exc)),
            )
            self.after(0, lambda: self._set_running(False))
            return
        except Exception as exc:
            self._log_msg(f"\nUnexpected error: {exc}")
            self.after(
                0,
                lambda: messagebox.showerror("Error", str(exc)),
            )
            self.after(0, lambda: self._set_running(False))
            return

        elapsed = time.perf_counter() - t0
        row_count = len(result.powerbi)
        self._log_msg(f"\nETL completed in {elapsed:.1f}s — {row_count} machine row(s)")

        if outputs.history_workbook:
            self._log_msg(f"\nHistory workbook exported: {outputs.history_workbook}")
        elif options.write_history_workbook:
            self._log_msg("\nHistory workbook exported: none (empty result set)")
        else:
            self._log_msg("\nHistory workbook exported: skipped (disabled)")

        if outputs.fact_table_csv:
            self._log_msg(f"\nFact table exported: {outputs.fact_table_csv}")
        else:
            self._log_msg("\nFact table exported: none (empty result set)")

        support_rows = [
            ("Date dimension", outputs.dim_date_csv),
            ("Machine dimension", outputs.dim_machine_csv),
            ("Refresh metadata", outputs.refresh_metadata_csv),
        ]
        if any(csv_path for _, csv_path in support_rows):
            self._log_msg("\nSupport tables exported:")
            for label, csv_path in support_rows:
                if csv_path:
                    self._log_msg(f"  {label:<18}: {csv_path}")
        elif options.write_support_tables:
            self._log_msg("\nSupport tables exported: none (empty result set)")
        else:
            self._log_msg("\nSupport tables exported: skipped (disabled)")

        if result.warnings:
            self._log_msg("\nWarnings:")
            for warning in result.warnings:
                self._log_msg(f"  ! {warning}")

        if not result.powerbi.empty:
            self._log_msg("\nPreview:")
            for line in result.powerbi[
                ["MachineName", "AdjustedMinutes", "AdjustedUtilizationPercent", "MachineLossMinutes"]
            ].to_string(index=False).splitlines():
                self._log_msg(line)

        open_path = outputs.fact_table_csv or outputs.history_workbook
        if open_path:
            open_in_explorer(open_path)

        def done() -> None:
            self._set_running(False)
            messagebox.showinfo(
                "Done",
                f"ETL complete in {elapsed:.1f}s\n\n"
                f"Machine rows      : {row_count}\n"
                f"History workbook  : {outputs.history_workbook or '—'}\n"
                f"Fact table        : {outputs.fact_table_csv or '—'}",
            )

        self.after(0, done)