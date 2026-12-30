"""Domain-specific exceptions for the machine ETL pipeline."""


class MachineETLError(Exception):
    """Base exception for all pipeline errors."""


class CsvProcessingError(MachineETLError):
    """Raised when a CSV cannot be read or parsed."""


class MachineNameMissingError(CsvProcessingError):
    """Raised when machine name cannot be resolved from CSV or filename."""


class ConfigurationError(MachineETLError):
    """Raised when configuration is invalid or incomplete."""


class TemplateMissingError(MachineETLError):
    """Raised when the Excel template workbook is missing or invalid."""


class InvalidWorkbookError(MachineETLError):
    """Raised when an Excel workbook cannot be opened or written."""


class EmptyPipelineResultError(MachineETLError):
    """Raised when the pipeline produces no machine-date rows after filtering."""


class NoRecordsForDateError(MachineETLError):
    """Raised when no records overlap the selected production date."""


class AllFilesSkippedError(MachineETLError):
    """Raised when every input CSV fails ingestion."""
