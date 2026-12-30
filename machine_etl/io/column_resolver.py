"""Resolve raw CSV column headers to canonical field names."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from machine_etl.config.models import ColumnMappingConfig
from machine_etl.exceptions import CsvProcessingError
from machine_etl.schemas.contracts import RAW_OPTIONAL_COLUMNS, RAW_REQUIRED_COLUMNS
from machine_etl.utils.text_utils import normalize_column_name

# Normalized keys we attempt to resolve (values are norm_map lookup keys).
_REQUIRED_FIELD_KEYS: tuple[str, ...] = ("startdatetime", "workingtime")
_OPTIONAL_FIELD_KEYS: tuple[str, ...] = (
    "enddatetime",
    "actualmachinename",
    "machinename",
    "recordtype",
    "actualquality",
)


@dataclass(frozen=True)
class ResolvedColumns:
    """Mapping from canonical field names to actual CSV header strings."""

    start_datetime: str
    working_time: str
    end_datetime: str | None = None
    actual_machine_name: str | None = None
    machine_name: str | None = None
    record_type: str | None = None
    actual_quality: str | None = None

    def usecols(self) -> list[str]:
        """Return deduplicated list of source columns to load from CSV."""
        cols = [
            self.start_datetime,
            self.working_time,
            self.end_datetime,
            self.actual_machine_name,
            self.machine_name,
            self.record_type,
            self.actual_quality,
        ]
        return list(dict.fromkeys(c for c in cols if c))

    def as_dict(self) -> dict[str, str | None]:
        """Canonical field name → source header (for metadata/logging)."""
        return {
            "start_datetime": self.start_datetime,
            "working_time": self.working_time,
            "end_datetime": self.end_datetime,
            "actual_machine_name": self.actual_machine_name,
            "machine_name": self.machine_name,
            "record_type": self.record_type,
            "actual_quality": self.actual_quality,
        }


class ColumnResolver:
    """Build a normalized header map and resolve required/optional columns."""

    def __init__(self, mapping: ColumnMappingConfig) -> None:
        self._mapping = mapping
        self._alias_index = self._build_alias_index(mapping)

    @staticmethod
    def _build_alias_index(mapping: ColumnMappingConfig) -> dict[str, str]:
        """
        Map normalized header aliases to canonical field keys.

        Includes both logical keys (``startdatetime``) and normalized forms of
        configured display names (e.g. ``StartDateTime`` → ``startdatetime``).
        """
        field_sources: dict[str, tuple[str, ...]] = {
            "startdatetime": (mapping.start_datetime,),
            "workingtime": (mapping.working_time,),
            "enddatetime": (mapping.end_datetime,),
            "actualmachinename": (mapping.actual_machine_name,),
            "machinename": (mapping.machine_name,),
            "recordtype": (mapping.record_type,),
            "actualquality": (mapping.actual_quality,),
        }
        alias_index: dict[str, str] = {}
        for field_key, labels in field_sources.items():
            alias_index[field_key] = field_key
            for label in labels:
                alias_index[normalize_column_name(label)] = field_key
        return alias_index

    def build_norm_map(self, columns: list[str]) -> dict[str, str]:
        """Map normalized header keys to original CSV column names."""
        norm_map: dict[str, str] = {}
        for col in columns:
            key = normalize_column_name(col)
            if key and key not in norm_map:
                norm_map[key] = col
        return norm_map

    def _lookup(self, norm_map: Mapping[str, str], field_key: str) -> str | None:
        """Return the original CSV header for a canonical field key."""
        if field_key in norm_map:
            return norm_map[field_key]
        for norm_key, original in norm_map.items():
            if self._alias_index.get(norm_key) == field_key:
                return original
        return None

    def try_resolve(self, norm_map: Mapping[str, str]) -> ResolvedColumns | None:
        """Return ResolvedColumns when required fields are present, else None."""
        start_col = self._lookup(norm_map, "startdatetime")
        working_col = self._lookup(norm_map, "workingtime")
        if not start_col or not working_col:
            return None
        return ResolvedColumns(
            start_datetime=start_col,
            working_time=working_col,
            end_datetime=self._lookup(norm_map, "enddatetime"),
            actual_machine_name=self._lookup(norm_map, "actualmachinename"),
            machine_name=self._lookup(norm_map, "machinename"),
            record_type=self._lookup(norm_map, "recordtype"),
            actual_quality=self._lookup(norm_map, "actualquality"),
        )

    def resolve(self, norm_map: Mapping[str, str]) -> ResolvedColumns:
        """
        Resolve canonical fields from a normalized header map.

        Raises CsvProcessingError when required columns are missing.
        """
        resolved = self.try_resolve(norm_map)
        if resolved is not None:
            return resolved
        detected = sorted(norm_map.values())
        missing = sorted(
            key
            for key in RAW_REQUIRED_COLUMNS
            if self._lookup(norm_map, key) is None
        )
        raise CsvProcessingError(
            "Required columns missing. "
            f"Need normalized keys: {sorted(RAW_REQUIRED_COLUMNS)}. "
            f"Missing: {missing}. "
            f"Columns detected: {detected[:20]}"
            f"{'…' if len(detected) > 20 else ''}"
        )

    def score_header_match(self, norm_map: Mapping[str, str]) -> int:
        """
        Score how well a header row matches expected machine CSV columns.

        Required columns must be present for a non-zero score.
        """
        resolved = self.try_resolve(norm_map)
        if resolved is None:
            return 0
        score = len(RAW_REQUIRED_COLUMNS) * 10
        for key in RAW_OPTIONAL_COLUMNS:
            if self._lookup(norm_map, key) is not None:
                score += 2
        return score
