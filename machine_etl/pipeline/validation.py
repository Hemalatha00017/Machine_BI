"""Pipeline input and output validation helpers."""

from __future__ import annotations

from datetime import date

import pandas as pd

from machine_etl.schemas.contracts import EnrichedSchema, NormalizedSchema


def detect_conflicting_machine_names(
    normalized: NormalizedSchema,
) -> list[str]:
    """
    Return human-readable warnings when one machine_key maps to multiple names.

    This can indicate duplicate or inconsistent CSV naming across files.
    """
    if normalized.empty:
        return []

    warnings: list[str] = []
    grouped = normalized.groupby("machine_key")["machine_name"].nunique(dropna=False)
    for machine_key, name_count in grouped.items():
        if name_count <= 1:
            continue
        names = sorted(
            normalized.loc[normalized["machine_key"] == machine_key, "machine_name"]
            .astype(str)
            .unique()
        )
        warnings.append(
            f"Machine key {machine_key!r} maps to multiple names: {', '.join(names)}"
        )
    return warnings


def unify_machine_names(normalized: NormalizedSchema) -> NormalizedSchema:
    """
    Give every machine_key one display name: its most frequent spelling.

    Without this, spellings such as ``PRESS-1`` and ``Press 1`` would produce
    two rows with the same key and date, and the export would keep only one.
    """
    if normalized.empty:
        return normalized
    names = normalized.groupby("machine_key")["machine_name"].agg(
        lambda values: values.value_counts().index[0]
    )
    return normalized.assign(machine_name=normalized["machine_key"].map(names))


def count_rows_for_date(
    frame: pd.DataFrame,
    selected_date: date | None,
    *,
    date_column: str = "target_date",
) -> int:
    """Count rows matching a selected production date."""
    if frame.empty:
        return 0
    if selected_date is None:
        return len(frame)
    return int((frame[date_column] == selected_date).sum())
