"""The default CSV input format that users fill in."""

from __future__ import annotations

import csv
import io

TEMPLATE_FILENAME = "machine_data_template.csv"

#: (column, required, format, description)
TEMPLATE_COLUMNS: tuple[tuple[str, bool, str, str], ...] = (
    ("StartDateTime", True, "DD-MM-YYYY HH:MM:SS", "When the record started"),
    ("EndDateTime", False, "DD-MM-YYYY HH:MM:SS", "When it ended. If empty, start + WorkingTime is used"),
    ("WorkingTime", True, "HH:MM:SS", "Duration. Used when EndDateTime is empty"),
    ("MachineName", False, "Text", "Machine name. If the column is missing, the file name is used"),
    ("RecordType", False, "S", "Only rows marked S are counted. Without this column, all rows are"),
    ("Actual Quality", False, "Number", "1 marks a record that can earn the quality bonus"),
)

_EXAMPLE_ROWS: tuple[tuple[str, ...], ...] = (
    ("29-06-2026 06:10:00", "29-06-2026 07:00:00", "00:50:00", "MACHINE-1", "S", "1"),
    ("29-06-2026 07:05:00", "29-06-2026 07:45:00", "00:40:00", "MACHINE-1", "S", "0"),
    ("29-06-2026 14:45:00", "", "01:15:00", "MACHINE-1", "S", "1"),
)


def template_csv() -> str:
    """Return the template as CSV text: the header plus three example rows."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([column for column, *_ in TEMPLATE_COLUMNS])
    writer.writerows(_EXAMPLE_ROWS)
    return buffer.getvalue()
