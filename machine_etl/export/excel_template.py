"""Optional Excel template population (legacy reporting path)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from machine_etl.config.models import AppConfig
from machine_etl.schemas.contracts import AggregatedSchema

LogFn = Callable[[str], None]


class ExcelTemplateWriter:
    """
    Fill an existing consolidated Excel template with aggregated results.

    This module preserves compatibility with the legacy workbook workflow
    while Power BI becomes the primary reporting surface.

    Responsibilities (future implementation):
      - open template workbook via openpyxl
      - write monthly OEE grids and summary sheets
      - safe save with permission-error fallback
    """

    def __init__(self, config: AppConfig) -> None:
        self._config = config

    def write(
        self,
        template_path: str | Path,
        aggregated: AggregatedSchema,
        *,
        log_fn: LogFn | None = None,
    ) -> tuple[Path, bool]:
        """
        Populate template and save workbook.

        Returns:
            (saved_path, used_alternate_name) — alternate when original is locked.
        """
        raise NotImplementedError
