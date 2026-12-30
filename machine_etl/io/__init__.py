"""CSV ingestion layer."""

from machine_etl.io.column_resolver import ColumnResolver, ResolvedColumns
from machine_etl.io.metadata import FileIngestionReport, IngestionResult

__all__ = [
    "ColumnResolver",
    "FileIngestionReport",
    "IngestionResult",
    "ResolvedColumns",
]


def __getattr__(name: str):
    if name == "CSVProcessor":
        from machine_etl.io.csv_reader import CSVProcessor
        return CSVProcessor
    if name == "empty_normalized_dataframe":
        from machine_etl.io.csv_reader import empty_normalized_dataframe
        return empty_normalized_dataframe
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
