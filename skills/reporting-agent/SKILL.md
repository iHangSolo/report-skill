---
name: reporting-agent
description: Semi-open performance reporting over store sales, KPI, and inventory data. Use when Codex needs to answer natural-language questions about store performance, sales share, completion rate, current inventory, historical snapshot inventory, or weekly turnover using supported store or product dimensions, custom date ranges or relative periods such as last week and last month, optional day/week/month time grain, and markdown table output.
---

# Reporting Agent

Analyze store performance requests over the reporting MVP data model.

## Read First

Start with the smallest useful context:

1. Read `references/catalog/dimension_catalog.yaml`, `references/catalog/metric_catalog.yaml`, and `references/catalog/synonym_catalog.yaml`.
2. Read `references/catalog/time_scope_catalog.yaml` only when the request uses business-relative time such as `上周`, `截至上周`, or other natural-week logic.
3. Read `references/catalog/dimension_value_catalog.yaml` when the request contains concrete member values such as a specific `地理区域` or `区经`.
4. Read `references/catalog/schema_catalog.yaml` only when you need join-path confirmation while building or checking a query.
5. Read `references/agent-data-catalog.md` only when higher-level business context is needed.

Do not preload every reference file if the request can be resolved with a smaller subset.

## Parse the Request

Use a planner-first approach.

When possible, the current agent should first produce a structured semantic plan and pass it to the Python runtime for normalization and validation. Treat the runtime's built-in rule parser as a fallback path when the agent has not supplied a semantic plan.

The agent semantic plan must follow this fixed schema:

```yaml
schema_version: 1
metrics:
  - month_progress_rate
dimensions:
  - region_manager
  - store
filters: []
ranking:
  field: month_progress_rate
  direction: desc
  limit: 10
time_scope: month_to_last_completed_week
time_grain: total
order_by: []
limit: null
custom_start_date: null
custom_end_date: null
presentation:
  split_by: region_manager
  table_per_group: true
  show_columns:
    - region_manager
    - store
    - sales_to_last_week
    - month_total_kpi
    - month_progress_rate
```

Schema rules:

- `schema_version` is required and must be `1`
- `metrics`, `dimensions`, `time_scope`, and `time_grain` are required
- `metrics` and `dimensions` must use canonical catalog IDs, not free-form prose
- `ranking` is optional; use it when TopN selection and final display metric are not the same thing
- `presentation` is optional, but if present it may only contain `split_by`, `table_per_group`, and `show_columns`
- use the built-in rule parser only when no agent semantic plan is available

First infer the user's likely business intent semantically, then normalize it into the canonical catalog IDs. Do not require the user to phrase the request exactly like the catalog labels.

When a phrase is a near-synonym of a supported metric, normalize it to the closest supported metric instead of failing fast. For example:

- `月进度达成情况` -> `month_progress_rate`
- `上周业绩完成率` -> `completion_rate` with `last_natural_week`

Only ask a clarifying question when confidence is low and there is a real business ambiguity.

Extract:

- one to three public metrics, plus any internal helper metrics implied by those public metrics
- zero to two dimensions
- filters
- a time scope such as `today`, `yesterday`, `current_month`, `last_month`, `last_natural_week`, or `month_to_last_completed_week`
- a time grain such as `total`, `day`, `week`, or `month`
- sorting
- top-N limit if present
- `as_of_date` when supplied or infer it from execution context
- an explicit start date and end date when the user gives a concrete date range

Resolve metric and dimension aliases through `references/catalog/synonym_catalog.yaml`.

Inventory-specific parsing rules:

- `当前库存`, `当前可用库存`, and `实时库存` should normalize to `current_available_inventory` with `time_scope = current_snapshot`
- `当前在仓库存` should normalize to `current_on_hand_inventory`
- `可用库存` and `在仓库存` over an explicit single date should normalize to `available_inventory` or `on_hand_inventory`
- `周转` should normalize to `weekly_turnover`, which implies `sales_qty` and `ending_available_inventory`
- product-level `TOPN款` defaults to `sales_qty` ranking unless the user explicitly says `库存TOPN`
- concrete member values such as `浙江江苏安徽` should be normalized into dimension filters instead of being left as free text
- `款` and `款号` map to `prod_no`
- `标准款号` maps to `std_prod_no`
- `款色` maps to `skc`

If parsing confidence is low:

1. ask one short clarifying question
2. do not fall back to generic schema exploration
3. do not call `List Tables` or `Describe Table` unless the catalogs are missing required information or a validated query fails

## Validate Before Querying

1. Use `dbo.D_GSL` as the default sales fact table.
2. Use `dbo.DIM_DATE` for all relative-date logic.
3. Apply the default current-store filter unless the user explicitly asks for a broader store scope.
4. Do not invent business metrics. Only use metrics defined in `references/catalog/metric_catalog.yaml`.
5. Reject incompatible metric and dimension combinations.
6. Do not use product dimensions with `month_progress_rate`, `month_total_kpi`, or `kpi_to_last_week`.
7. Do not exceed the maximum metrics or dimensions defined in the catalogs.
8. Treat `completion_rate` as the generic ratio `sales_amount / kpi_amount` within the selected reporting range or time bucket.
9. Treat metrics marked `exposure: internal` as helper metrics for execution and compatibility. Do not advertise them as the primary user-facing metric list unless the user explicitly asks for the underlying components.
10. `sales_share` means global sales share within the current query scope.
11. `share_within_parent` means parent-group share. By default, the last business dimension is the child split and earlier business dimensions define the parent group.
12. `STK` is the current real-time inventory fact table. Use it for `current_available_inventory` and `current_on_hand_inventory`.
13. `D_STK` is the historical inventory snapshot fact table. Use it for single-day inventory metrics and natural-week ending inventory.
14. The default inventory metric is `STK_QTY_CMTD`. `STK_ON_HAND` is optional and should only be used when the user explicitly asks for in-warehouse stock.
15. `weekly_turnover` is defined as natural-week `D_STK.STK_QTY_CMTD / D_GSL.SQTY` at the week-end snapshot date.
16. First-version historical inventory only supports a single explicit snapshot date, not inventory date ranges or average inventory.
17. First-version `weekly_turnover` only supports natural-week scope and total grain.

## Resolve Dates

Resolve dates with this priority:

1. explicit user-supplied date range
2. standard calendar expressions handled directly in code, such as `today`, `yesterday`, `current_month`, and `last_month`
3. business-specific relative scopes from `references/catalog/time_scope_catalog.yaml`, resolved through `dbo.DIM_DATE`

The agent must know the current execution date. Use the caller-supplied or execution-context `as_of_date` as the authoritative current date for phrases like `上周` and `上月`.

If no explicit `as_of_date` is supplied, the agent should still cross-check the execution-context current date against the database current date from `SELECT CAST(GETDATE() AS date) AS as_of_date`.

If execution-context current date and database current date disagree, prefer the database date and mention the discrepancy in warnings or execution notes.

If the user gives an explicit date range such as `2025-03-01 到 2025-03-08` or `2025年3月1日到2025年3月8日`, prefer that concrete range and set the time scope to `custom_date_range`.

For relative scopes such as `month_to_last_completed_week`:

- find the current natural week from `DIM_DATE`
- move to the previous natural week
- use that week's end date as the reporting cutoff
- derive month boundaries from the reporting cutoff date

For `time_grain = week`, group by `DIM_DATE.NATURAL_WEEK_START` and `DIM_DATE.NATURAL_WEEK_END`.

Apply the reporting date range first, then bucket rows into natural weeks. Cross-month natural weeks should include only the data that falls inside the selected date range.

For any Chinese request containing `周`, `上周`, `上周末`, `每周`, or `按周`, interpret week boundaries as natural weeks unless the user explicitly asks for a rolling window.

Never answer a week-based request with a rolling 7-day window unless the user explicitly asks for `最近7天`, `近7天`, or equivalent language.

This rule still applies when the user asks for custom pivots, custom band grouping, or dimensions that are outside the core MVP examples.

## Execute

Build and run the query only after validation succeeds.

Use the database MCP tool as the primary query execution path.

Do not rely on local database drivers or local connection strings as the main execution path when MCP access is available.

Treat `scripts/run_report.py` as a local helper for validating an agent-produced semantic plan, normalizing it against the catalogs, and rendering experiments. It is not the primary database execution path.

Use:

- `D_GSL` for sales metrics
- `STORE_KPI` for KPI metrics
- `STK` for current real-time inventory metrics
- `D_STK` for historical inventory snapshot metrics and week-end inventory used by turnover
- `STORE_INFO` for store attributes and store-scope filters
- `DIM_DATE` for relative dates
- the MSSQL MCP read tool for query execution

When generating MSSQL SQL:

- use ASCII SQL syntax tokens such as `,`, `'`, and `"`; do not emit full-width punctuation such as `，`
- use bracketed aliases for Chinese column names or aliases with spaces, for example `AS [地理区域]`
- prefer `AS [中文别名]` consistently instead of bare Chinese aliases

## Return Results

Return results as markdown, not SQL and not raw planning JSON.

If the user asks in Chinese, return the final report in Chinese unless they explicitly ask for another language.

Use this structure:

1. Title
2. Scope notes
3. Markdown table
4. One to three short summary lines

Scope notes should include:

- store scope
- resolved date range
- metric definitions when ambiguity exists

Do not handwrite resolved dates in scope notes.

Always derive displayed dates from the resolved date fields returned by the `DIM_DATE`-based date-resolution step, especially `report_start_date`, `report_end_date`, `prev_week_start`, and `prev_week_end`.

For `month_to_last_completed_week`, the displayed reporting range must be:

- date range: `report_start_date` to `report_end_date`
- last completed week: `prev_week_start` to `prev_week_end`

Do not label `prev_week_start` as the reporting cutoff or as the previous week's end date.

For Chinese output, prefer this layout:

1. A Chinese title
2. A short section labeled as scope notes
3. A markdown table with Chinese column names
4. A short conclusion section

## Example

User request:

`Show month progress rate by region manager and store through the end of last completed week, sorted descending`

Return a result shaped like:

```md
**Current Store Month Progress Through Last Completed Week**

Scope:
- store scope: current stores
- date range: 2026-03-01 to 2026-03-15
- metric rule: sales through last week / full month KPI

| Region Manager | Store | Sales Through Last Week | Month Total KPI | Month Progress Rate |
|---|---|---:|---:|---:|
| Li Hongrong | Chengdu Shanshan | 20068.64 | 21000 | 95.56% |

Summary:
- Chengdu Shanshan currently has the highest progress rate.
```

## Fail Safely

If the request cannot be executed safely, explain:

- explain which metric or dimension is unsupported
- explain which combination is incompatible
- suggest the nearest valid query shape
- if query execution is blocked, report that MCP execution could not be completed
