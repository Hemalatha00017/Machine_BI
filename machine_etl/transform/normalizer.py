"""Machine name detection and normalization."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pandas as pd

from machine_etl.config.models import MachineNameConfig
from machine_etl.io.column_resolver import ResolvedColumns
from machine_etl.utils.text_utils import normalize_machine_key, normalize_machine_name


class MachineNameResolver:
    """
    Resolve a canonical machine name from CSV column values or filename.

    Priority:
      1. Most frequent non-trivial value in ActualMachineName
      2. Most frequent non-trivial value in MachineName
      3. Filename stem with configurable suffix stripping
    """

    def __init__(self, config: MachineNameConfig) -> None:
        self._config = config

    def _mode_from_column(self, df: pd.DataFrame, column: str) -> str | None:
        """Return the most common valid machine name value in a column."""
        if column not in df.columns:
            return None
        counts = (
            df[column]
            .dropna()
            .astype(str)
            .str.strip()
            .loc[lambda s: s.str.len() > 1]
            .loc[lambda s: ~s.str.match(r"^\d+$")]
            .value_counts()
        )
        if counts.empty:
            return None
        return str(counts.index[0])

    def from_dataframe(
        self,
        df: pd.DataFrame,
        resolved: ResolvedColumns,
    ) -> str | None:
        """Resolve machine name using configured column priority."""
        column_order: list[str | None] = []
        for prefer_key in self._config.prefer_columns:
            if prefer_key == "actualmachinename":
                column_order.append(resolved.actual_machine_name)
            elif prefer_key == "machinename":
                column_order.append(resolved.machine_name)

        for column in column_order:
            if column:
                name = self._mode_from_column(df, column)
                if name:
                    return normalize_machine_name(
                        name,
                        normalize_whitespace=self._config.normalize_whitespace,
                    )
        return None

    def from_filename(self, filepath: str | Path) -> str:
        """Derive machine name from CSV filename when columns are absent."""
        base = os.path.splitext(os.path.basename(str(filepath)))[0]
        name = re.sub(
            self._config.strip_filename_suffix_pattern,
            "",
            base,
            flags=re.IGNORECASE,
        )
        name = name.strip() or base
        return normalize_machine_name(
            name,
            normalize_whitespace=self._config.normalize_whitespace,
        )

    def resolve(
        self,
        df: pd.DataFrame,
        resolved: ResolvedColumns,
        filepath: str | Path,
    ) -> str:
        """Try column-based resolution, then fall back to filename."""
        name = self.from_dataframe(df, resolved)
        if name:
            return name
        return self.from_filename(filepath)

    def machine_key(self, machine_name: str) -> str:
        """Return normalized machine key for grouping."""
        return normalize_machine_key(machine_name)

    def row_level_raw_names(self, df: pd.DataFrame, resolved: ResolvedColumns) -> pd.Series:
        """
        Per-row machine name from ActualMachineName, else MachineName, else empty.

        This preserves row-level source values separate from the file-level
        resolved ``machine_name``.
        """
        if resolved.actual_machine_name and resolved.actual_machine_name in df.columns:
            return df[resolved.actual_machine_name].astype(str).str.strip()
        if resolved.machine_name and resolved.machine_name in df.columns:
            return df[resolved.machine_name].astype(str).str.strip()
        return pd.Series("", index=df.index, dtype="object")
