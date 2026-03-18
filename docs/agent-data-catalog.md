# Agent Data Catalog

## Purpose

This catalog defines the minimum data model for an agent that answers store performance questions such as:

- 截至上周，现有门店的月指标达成进度是多少？
- 某个门店本月截至上周的累计业绩是多少？
- 某组门店按店长或分组的月达成率如何？

The goal is to keep the first MVP safe and deterministic. The agent should not guess table relationships or business time boundaries.

## Core Tables

### `dbo.D_GSL`

This is the primary sales fact table and should be the default sales source. It is more flexible than `iv_gsl_byday_sum` because it keeps product-level and document-level detail.

- Recommended use: sales amount, sales quantity, category breakdown, product drill-down
- Join keys:
  - `WAREH_ID` -> `dbo.STORE_INFO.WAREH_ID`
  - `FSCL_DATE` -> `dbo.DIM_DATE.DATE_ID`
- Core metrics:
  - `SA`: net sales amount
  - `SQTY`: net sales quantity
  - `TAG_SA`: tag-price amount

Important:

- `D_GSL` includes negative rows. Therefore `SUM(SA)` and `SUM(SQTY)` are net metrics.
- If the business needs gross sales instead of net sales, define a separate metric rule. Do not silently reuse the net logic.

### `dbo.STORE_INFO`

This is the store dimension table.

- Recommended use: define reporting scope and expose store attributes
- Current MVP store filter:
  - `STORE_STATE = N'现有店铺'`

Useful columns:

- `WAREH_ID`
- `WAREH_NAME`
- `STORE_MANAGER`
- `STORE_GROUPS`
- `STORE_TYPE`
- `OPEN_DATE`

### `dbo.STORE_KPI`

This is the daily KPI fact table for stores.

- Grain: one store-day row
- Key fields:
  - `WAREH_ID`
  - `KPI_DATE`
  - `KPI_VAL`

Important:

- Monthly KPI is not a single row. It must be computed by summing daily KPI rows within the target month.
- "截至上周累计指标" should sum from month start through the previous natural week end.

### `dbo.DIM_DATE`

This is the date dimension and should be used for all relative-date logic.

Useful fields:

- `DATE_ID`
- `DAY_OF_WEEK` where `1 = Monday` and `7 = Sunday`
- `NATURAL_WEEK_NUM`
- `NATURAL_WEEK_START`
- `NATURAL_WEEK_END`
- `MONTH_NAME`
- `ACCOUNT_PERIOD`

Important:

- Natural week is already standardized as Monday to Sunday.
- The agent should use `DIM_DATE` instead of handwritten date math whenever the task says "本周", "上周", "截至上周", or similar.

## Relationships

Use these relationships explicitly.

| From | To | Type | Notes |
|------|----|------|-------|
| `D_GSL.WAREH_ID` | `STORE_INFO.WAREH_ID` | many-to-one | Sales to store |
| `STORE_KPI.WAREH_ID` | `STORE_INFO.WAREH_ID` | many-to-one | KPI to store |
| `D_GSL.FSCL_DATE` | `DIM_DATE.DATE_ID` | many-to-one | Sales to calendar |
| `STORE_KPI.KPI_DATE` | `DIM_DATE.DATE_ID` | many-to-one | KPI to calendar |

## Recommended Date Logic

For a request like "截至上周":

1. Find the `DIM_DATE` row for the report's `as_of_date`.
2. Read its `NATURAL_WEEK_NUM`.
3. Find the previous natural week by `NATURAL_WEEK_NUM - 1`.
4. Use that week's `NATURAL_WEEK_END` as the reporting cutoff date.
5. Use the first day of that cutoff month as the month start.

Example:

- `as_of_date = 2026-03-17`
- current week = `2026-03-16` to `2026-03-22`
- previous week = `2026-03-09` to `2026-03-15`
- report cutoff = `2026-03-15`
- report month start = `2026-03-01`

## Recommended Metric Definitions

| Metric | Definition |
|--------|------------|
| `sales_to_last_week` | `SUM(D_GSL.SA)` from month start through previous natural week end |
| `kpi_to_last_week` | `SUM(STORE_KPI.KPI_VAL)` from month start through previous natural week end |
| `month_total_kpi` | `SUM(STORE_KPI.KPI_VAL)` for the full month of the reporting cutoff date |
| `month_progress_rate` | `sales_to_last_week / month_total_kpi` |

## Why Not Use `iv_gsl_byday_sum` as the Main Source

`iv_gsl_byday_sum` is only a daily aggregate over `D_GSL`:

- Grouping level: `WAREH_ID + FSCL_DATE`
- Good for quick daily summaries
- Not good as the long-term core source for an agent

Reasons to keep `D_GSL` as the main sales fact:

- More dimensions are available for later drill-down
- Product/category analysis remains possible
- Net sales logic stays transparent
- The agent can still aggregate to daily or monthly levels when needed

## Cautions

- Do not treat `iv_gsl_byday_sum.cnt` as order count. It is detail-row count.
- Do not silently switch between net and gross sales logic.
- Do not hard-code "today minus X days" when `DIM_DATE` already defines natural week boundaries.
- Do not mix current-store and historical-store logic unless the report explicitly asks for it.

## Example SQL

See:

- `sql/examples/current_store_month_progress_to_last_week.sql`

## Split Catalog Files

The detailed semi-open reporting design is split into:

- `catalog/schema_catalog.yaml`
- `catalog/dimension_catalog.yaml`
- `catalog/metric_catalog.yaml`
- `catalog/time_scope_catalog.yaml`
- `catalog/synonym_catalog.yaml`
- `skills/reporting-agent/SKILL.md`
- `skills/reporting-agent/scripts/reporting_runtime.py`
- `skills/reporting-agent/scripts/run_report.py`

This split is intentional:

- schema catalog answers how tables join
- dimension catalog answers which fields can be grouped or filtered
- metric catalog answers how metrics are calculated and what dimensions they support
- time scope catalog answers how relative dates are resolved
- synonym catalog answers how natural language maps to the structured model

## Execution Model

The primary execution path should be:

1. The skill reads the catalogs.
2. The skill resolves the user request into metrics, dimensions, filters, and time scope.
3. The skill validates compatibility.
4. The skill generates SQL internally.
5. The skill executes the SQL through the MSSQL MCP read tool.
6. The skill returns markdown table output.

Important:

- The skill should not expose SQL in the final answer by default.
- The skill should not depend on local database drivers when MCP access is available.
- The local Python runtime files are optional helpers and should not be treated as the main database access layer.
