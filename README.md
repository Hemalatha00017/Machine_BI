# Machine BI: Production ETL and Power BI Reporting

Upload machine run-time CSV files, and the application runs an ETL pipeline on them and shows the results in an interactive dashboard with the pages of a Power BI report. It also exports a star-schema dataset that is ready to load into Power BI.

For every machine and production date it calculates working time, utilisation, shift start delays and machine loss.

![Dashboard built from the sample data](docs/dashboard.png)

## Features

- **Bring your own data.** Upload one or more CSV files for any machines. A downloadable template shows the default input format.
- **Adjustable rules.** Set the working window, shifts, optimum run time and quality bonus on the page, and the results update straight away.
- **Interactive dashboard.** Filter by date and machine across the summary, performance, and shift and loss pages.
- **Power BI dataset.** Download the fact table and dimensions as CSV files, with an Excel copy.
- **Clear feedback.** Files that cannot be used are reported with the reason, while the others are processed. A file uploaded twice is counted once.
- **Three ways to run it.** A web application, a desktop application and a command line share the same pipeline.

## Architecture

```mermaid
flowchart LR
    T[CSV template] -.-> A[User CSV files]
    A --> B[Ingest<br/>io]
    B --> C[Apply rules<br/>transform]
    C --> D[Aggregate<br/>machine and date]
    D --> E[Export<br/>export]
    D --> F[Interactive dashboard]
    E --> G[Power BI dataset<br/>CSV and Excel]
```

| Stage | Package | Main class | Responsibility |
|---|---|---|---|
| Ingest | `machine_etl/io` | `CSVProcessor` | Header detection, column mapping, record filtering, date parsing |
| Transform | `machine_etl/transform` | `RowEnricher` | Working-window clipping, quality bonus, shift assignment |
| Aggregate | `machine_etl/aggregate` | `MachineDateAggregator` | One row per machine and production date |
| Export | `machine_etl/export` | `PowerBIExporter`, `ExportManager` | Fact table, dimensions, refresh metadata, history workbook |
| Orchestration | `machine_etl/pipeline` | `ETLPipeline` | Runs the stages in order and collects warnings |
| Web | `machine_etl/web`, `app.py` | `process_uploads` | Runs the pipeline on uploaded files and shows the dashboard |

## Metrics

The times and limits below are the defaults. They can be changed on the page.

| Metric | Definition |
|---|---|
| Normal working time | Sum of the record durations, clipped to the 06:00 to 23:00 working window |
| Quality bonus | 30 seconds for each record with `Actual Quality` = 1, only for machines that match `laminator*` |
| Adjusted working time | Normal working time + quality bonus |
| Utilisation % | Adjusted minutes / 900 optimum minutes × 100 |
| Shift delay | Minutes from the scheduled shift start to the first record that starts in that shift |
| Machine loss | Shift 1 delay + shift 2 delay |

| Shift | Start | End |
|---|---|---|
| Shift 1 (morning) | 06:00 | 14:30 |
| Shift 2 (evening) | 14:40 | 23:00 |

How to read the results:

- Utilisation is not capped. It can go above 100 % because the working window is 1,020 minutes and the optimum is 900, and because overlapping records are added together.
- A shift with no records gets a delay of 0, not a full shift of loss. Check the first-start column to tell a punctual shift from an idle one.

## Project structure

```text
Machine_BI/
├── app.py               Web application: upload, ETL and dashboard
├── machine_etl/
│   ├── config/          Settings models and default business rules
│   ├── io/              CSV reading and column resolution
│   ├── transform/       Working time, machine rules, shift analysis
│   ├── aggregate/       Roll-up to machine and date
│   ├── export/          Power BI tables and history workbook
│   ├── pipeline/        Orchestration and validation
│   ├── schemas/         Column contracts and the input template
│   ├── utils/           Date, time and text helpers
│   ├── web/             Processing of uploaded files
│   └── gui/             Desktop application
├── data/
│   ├── template/        Default input format to fill in
│   └── sample/          Synthetic machine files for a trial run
├── docs/                Data dictionary and Power BI guide
├── tests/               End-to-end tests
├── run_etl.py           Command-line entry point
├── run_frozen.py        Entry point for the packaged desktop application
├── MachineETL.spec      PyInstaller build definition
└── requirements.txt
```

## Installation

Requires Python 3.10 or later. The desktop application also needs Tkinter, which is included in the standard Python installer for Windows.

```bash
git clone https://github.com/Hemalatha00017/Machine_BI.git
cd Machine_BI

python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux or macOS

pip install -r requirements.txt
```

## Usage

### Web application

```bash
streamlit run app.py
```

The page opens in the browser at `http://localhost:8501`.

1. Download the CSV template and fill in one row for each machine record.
2. Upload one or more files, or switch on the sample data.
3. Adjust the settings in the sidebar if your shifts or targets are different.
4. Explore the dashboard, then download the Power BI dataset.

Uploaded files are processed on the computer that runs the application. The working copies are deleted after each run, and results stay in memory for up to an hour.

### Desktop application

```bash
python -m machine_etl
```

Add the CSV files, choose the output folder and select **Run ETL**. This version writes the dataset to disk and adds to the results that are already there.

### Command line

```bash
# Every date found in the files
python run_etl.py --csv data/sample/*.csv --output-dir output

# A single production date
python run_etl.py --csv data/sample/*.csv --date 30-06-2026
```

| Option | Purpose |
|---|---|
| `--csv` | One or more CSV files or patterns (required) |
| `--date` | Process one date, as `DD-MM-YYYY` |
| `--output-dir` | Base folder for the results, `output` by default |
| `--data-output-dir` | A different base folder for the Power BI dataset |
| `--no-history-workbook` | Do not write the Excel history workbook |
| `--no-fact-table` | Do not update the fact table |
| `--no-support-tables` | Do not write the dimensions and refresh metadata |

The desktop application and the command line merge new results on machine and date, so running the same file again replaces its rows and does not duplicate them.

### Packaged desktop application

```bash
pip install pyinstaller
pyinstaller MachineETL.spec
```

The application is created in `dist/MachineETL/`.

## Input format

Start from [`machine_data_template.csv`](data/template/machine_data_template.csv). Save files as comma-separated CSV in UTF-8.

| Column | Required | Format | Use |
|---|---|---|---|
| `StartDateTime` | Yes | `DD-MM-YYYY HH:MM:SS` | Start of the record |
| `EndDateTime` | No | `DD-MM-YYYY HH:MM:SS` | End of the record |
| `WorkingTime` | Yes | `HH:MM:SS` | Duration, used when `EndDateTime` is empty |
| `MachineName` | No | Text | Machine name, otherwise taken from the file name |
| `RecordType` | No | `S` | When the column is present, only `S` rows are counted |
| `Actual Quality` | No | Number | `1` marks a record that can earn the quality bonus |

```csv
StartDateTime,EndDateTime,WorkingTime,MachineName,RecordType,Actual Quality
29-06-2026 06:10:00,29-06-2026 07:00:00,00:50:00,MACHINE-1,S,1
29-06-2026 07:05:00,29-06-2026 07:45:00,00:40:00,MACHINE-1,S,0
29-06-2026 14:45:00,,01:15:00,MACHINE-1,S,1
```

- A file can hold one machine or several. Spellings that differ only in case, spaces, hyphens or underscores count as the same machine.
- Column names can differ in case, spaces, hyphens and underscores, and `ActualMachineName` is accepted in place of `MachineName`.
- Each record is counted on the day it starts, up to the end of the working window. Shifts that run past midnight are not supported.

## Output

The web application puts these files in one ZIP. The desktop application and the command line write the CSV files to `data_output` inside the output folder, and the workbook to the output folder itself.

| File | Content |
|---|---|
| `machine_fact_table.csv` | One row per machine and date with all metrics |
| `dim_date.csv` | Calendar attributes for each date |
| `dim_machine.csv` | Machine key and display name |
| `refresh_metadata.csv` | Time and size of the latest run |
| `machine_production_history.xlsx` | The fact table as an Excel workbook |

Every column is described in the [data dictionary](docs/data-dictionary.md).

### Example result

Produced from the synthetic files in `data/sample/`:

| Machine | Date | Adjusted minutes | Utilisation % | Shift 1 delay | Shift 2 delay | Machine loss |
|---|---|---|---|---|---|---|
| CUTTER-1 | 2026-06-29 | 899.58 | 100.0 | 12 | 6 | 18 |
| LAMINATOR-1 | 2026-06-29 | 804.40 | 89.4 | 6 | 3 | 9 |
| PRESS-1 | 2026-06-29 | 683.53 | 75.9 | 25 | 12 | 37 |
| CUTTER-1 | 2026-06-30 | 900.58 | 100.1 | 12 | 6 | 18 |
| LAMINATOR-1 | 2026-06-30 | 816.47 | 90.7 | 6 | 3 | 9 |
| PRESS-1 | 2026-06-30 | 666.37 | 74.0 | 25 | 12 | 37 |

## Power BI

The dataset is a small star schema, so it can be loaded into Power BI Desktop without further preparation. The [Power BI guide](docs/power-bi-guide.md) covers the data model, relationships and suggested visuals.

## Configuration

The web application changes the main rules on the page. The defaults for the desktop application and the command line are in `machine_etl/config/defaults.py`.

| Setting | Default |
|---|---|
| Working window | 06:00 to 23:00 |
| Optimum run time | 900 minutes |
| Quality bonus | 30 seconds per matching record, for `laminator*` |
| Record type kept | `S` |
| Header search depth | 5 rows |
| Accepted years | From 6 years before the current year to 2 years after it |

## Tests

```bash
pip install pytest
python -m pytest
```

## Technology

Python, pandas, Streamlit, Altair, openpyxl, Tkinter and PyInstaller.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Hemalatha00017.
