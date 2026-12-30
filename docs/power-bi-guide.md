# Power BI guide

The pipeline does the calculations, so Power BI only needs to load the four CSV files, relate them and draw the visuals.

## Load the dataset

1. Run the pipeline, or download the dataset from the web application and extract the ZIP.
2. In Power BI Desktop, select **Get data**, then **Text/CSV**, and load each file.
3. In **Transform data**, check that `Date` has the Date type in both tables, and that the metric columns are numbers.
4. In the model view, create the relationships below.
5. After a later run, replace the files in the same folder and select **Refresh**.

## Data model

```mermaid
erDiagram
    dim_date ||--o{ machine_fact_table : Date
    dim_machine ||--o{ machine_fact_table : MachineKey
```

| From | To | Column | Type |
|---|---|---|---|
| `dim_date` | `machine_fact_table` | `Date` | One to many, single direction |
| `dim_machine` | `machine_fact_table` | `MachineKey` | One to many, single direction |

`refresh_metadata` is not related to the other tables. It supplies the last refresh time.

## Suggested pages

| Page | Visuals |
|---|---|
| Executive Summary | Cards for average utilisation, working time, machine loss and number of machines. Bar charts of each metric by machine. Date and machine slicers |
| Machine Performance | Matrix of working minutes by machine and date. Line charts of utilisation and working minutes over time |
| Shift and Loss | Cards for each shift delay. Stacked bar chart of delay by machine and shift. Scatter chart of loss against working time |

## Aggregation

- Use **Average** for `AdjustedUtilizationPercent`. Adding percentages across dates gives a meaningless total.
- Use **Sum** for minutes, delays and machine loss.
