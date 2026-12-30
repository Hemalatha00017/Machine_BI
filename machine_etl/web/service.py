"""Run the ETL pipeline on uploaded files, independent of the web framework."""

from __future__ import annotations

import io
import tempfile
import zipfile
from dataclasses import dataclass, replace
from datetime import time
from pathlib import Path
from typing import Sequence

import pandas as pd

from machine_etl.config.defaults import default_config
from machine_etl.config.models import (
    AppConfig,
    MachineRuleConfig,
    ShiftConfig,
    TimeWindowConfig,
    WorkingTimeConfig,
)
from machine_etl.exceptions import ConfigurationError
from machine_etl.pipeline import ETLPipeline, PipelineOptions


@dataclass(frozen=True)
class RunSettings:
    """Business rules a user can change for one run."""

    window_start: time = time(6, 0)
    window_end: time = time(23, 0)
    shift_1_start: time = time(6, 0)
    shift_1_end: time = time(14, 30)
    shift_2_start: time = time(14, 40)
    shift_2_end: time = time(23, 0)
    optimum_minutes: float = 900.0
    bonus_machines: str = "laminator*"
    bonus_seconds: float = 30.0

    def problems(self) -> list[str]:
        """Return the reasons these settings cannot be used, if any."""
        found = [
            f"{label}: the end time must be after the start time."
            for label, start, end in (
                ("Working window", self.window_start, self.window_end),
                ("Shift 1", self.shift_1_start, self.shift_1_end),
                ("Shift 2", self.shift_2_start, self.shift_2_end),
            )
            if end <= start
        ]
        if self.shift_2_start < self.shift_1_end:
            found.append("Shift 2 must start after shift 1 ends.")
        if self.optimum_minutes <= 0:
            found.append("Optimum run time must be more than 0 minutes.")
        return found

    def to_config(self) -> AppConfig:
        """Apply the settings on top of the default configuration."""
        problems = self.problems()
        if problems:
            raise ConfigurationError(" ".join(problems))
        patterns = tuple(p.strip() for p in self.bonus_machines.split(",") if p.strip())
        rules = (
            (
                MachineRuleConfig(
                    name="quality_bonus",
                    machine_patterns=patterns,
                    use_actual_quality_bonus=True,
                    actual_quality_value=1,
                    multiplier_seconds=self.bonus_seconds,
                ),
            )
            if patterns
            else ()
        )
        return replace(
            default_config(),
            workday_window=TimeWindowConfig(self.window_start, self.window_end),
            shifts=(
                ShiftConfig("shift_1", "Shift 1", self.shift_1_start, self.shift_1_end),
                ShiftConfig("shift_2", "Shift 2", self.shift_2_start, self.shift_2_end),
            ),
            working_time=WorkingTimeConfig(
                optimum_runtime_minutes=self.optimum_minutes,
                actual_quality_seconds_per_count=self.bonus_seconds,
            ),
            machine_rules=rules,
        )


@dataclass(frozen=True)
class UploadResult:
    """Everything the page needs to show one run."""

    fact_table: pd.DataFrame
    file_summary: pd.DataFrame
    warnings: tuple[str, ...]
    dataset_zip: bytes


def process_uploads(
    files: Sequence[tuple[str, bytes]],
    settings: RunSettings = RunSettings(),
) -> UploadResult:
    """
    Run the ETL on ``(file name, content)`` pairs.

    Files are held in a temporary folder that is deleted before returning.
    A file uploaded twice is counted once.
    """
    config = settings.to_config()
    warnings: list[str] = []

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        paths: list[Path] = []
        seen: dict[bytes, str] = {}
        for index, (name, content) in enumerate(files):
            safe_name = name.replace("\\", "/").rsplit("/", 1)[-1] or f"file_{index}.csv"
            if content in seen:
                warnings.append(
                    f"{safe_name} has the same content as {seen[content]} and was ignored."
                )
                continue
            seen[content] = safe_name
            # One folder per file, so equal names cannot overwrite each other.
            path = root / "input" / str(index) / safe_name
            path.parent.mkdir(parents=True)
            path.write_bytes(content)
            paths.append(path)

        output = root / "export"
        result, _ = ETLPipeline(config).run_and_export(
            PipelineOptions(csv_files=paths, output_dir=output)
        )

        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for path in sorted(output.rglob("*")):
                if path.is_file():
                    bundle.write(path, path.name)

    machines = result.normalized.groupby("source_file")["machine_name"].unique()
    summary = pd.DataFrame(
        [
            {
                "File": Path(report.source_file).name,
                "Machine": ", ".join(machines.get(report.source_file, []))
                or "Unknown",
                "Rows read": report.rows_read,
                "Rows used": report.rows_kept,
                "Status": "Processed" if report.success else "Skipped",
            }
            for report in result.file_reports
        ]
    )
    return UploadResult(
        fact_table=result.powerbi,
        file_summary=summary,
        warnings=(*warnings, *result.warnings),
        dataset_zip=archive.getvalue(),
    )
