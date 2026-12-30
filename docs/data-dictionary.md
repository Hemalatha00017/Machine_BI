# Data dictionary

All files are UTF-8 CSV with a byte-order mark. Shift times, the working window and the optimum are described with their default values.

## machine_fact_table.csv

One row per `MachineKey` and `Date`. This pair is also the key used to merge new runs into the existing file.

| Column | Description |
|---|---|
| `MachineName` | Display name of the machine |
| `MachineKey` | Lower-case name without spaces, hyphens or underscores |
| `Date` | Production date |
| `Year`, `Month`, `MonthName`, `Day`, `ISOWeek` | Calendar attributes of the date |
| `NormalWorkingSeconds` | Working time inside the 06:00 to 23:00 window |
| `ActualQualityExtraSeconds` | Total quality bonus |
| `AdjustedWorkingSeconds` | Normal working time + quality bonus |
| `AdjustedWorkingHHMMSS` | Adjusted time as `HH:MM:SS` |
| `AdjustedMinutes` | Adjusted time in minutes |
| `AdjustedUtilizationPercent` | Adjusted minutes as a percentage of the optimum |
| `OptimumMinutes` | Optimum run time, 900 by default |
| `MorningShiftFirstStart` | First start in shift 1, empty when there is none |
| `MorningShiftDelayMinutes` | Minutes from 06:00 to that first start |
| `EveningShiftFirstStart` | First start in shift 2, empty when there is none |
| `EveningShiftDelayMinutes` | Minutes from 14:40 to that first start |
| `MachineLossMinutes` | Sum of the two shift delays |
| `SourceFileCount` | Number of CSV files behind the row |
| `RecordCount` | Number of records in the row |
| `ValidRecordCount` | Records with working time inside the window |
| `ActualQualityRowCount` | Records that earned the quality bonus |
| `SourceFiles` | Names of the source files, separated by a vertical bar |

## dim_date.csv

| Column | Description |
|---|---|
| `DateKey` | Integer key in `YYYYMMDD` form |
| `Date` | Calendar date |
| `Year`, `Month`, `MonthName`, `Day`, `ISOWeek`, `Quarter` | Calendar attributes |

## dim_machine.csv

| Column | Description |
|---|---|
| `MachineKey` | Key that joins to the fact table |
| `MachineNameDisplay` | Name shown in the report |

## refresh_metadata.csv

A single row that is replaced on every run.

| Column | Description |
|---|---|
| `RefreshTimestamp` | Local time of the export |
| `CSVFileCount` | Files processed in the latest run |
| `MachineCount` | Machines in the fact table |
| `FactRowCount` | Rows in the fact table |
