# Agent Data Catalog

## Purpose

This file is a high-level business reference for the reporting skill. Use it only when the YAML catalogs are not enough and you need quick context on the reporting model.

The detailed source of truth remains:

- `references/catalog/schema_catalog.yaml`
- `references/catalog/dimension_catalog.yaml`
- `references/catalog/metric_catalog.yaml`
- `references/catalog/time_scope_catalog.yaml`
- `references/catalog/synonym_catalog.yaml`

## Minimal Business Model

The skill is built around four core tables:

- `dbo.D_GSL`
  - default sales fact
  - net metrics come from `SA`, `SQTY`, and `TAG_SA`
- `dbo.STORE_INFO`
  - store dimension and default store-scope filter source
  - current default scope is `STORE_STATE = N'现有店铺'`
- `dbo.STORE_KPI`
  - daily KPI fact at store-day grain
- `dbo.DIM_DATE`
  - date dimension for natural-week logic

## Key Business Rules

- Sales should default to `D_GSL`, not `iv_gsl_byday_sum`.
- `D_GSL` is net sales logic. Negative rows already affect `SUM(SA)` and `SUM(SQTY)`.
- Relative week logic must use natural weeks from `DIM_DATE`, not handwritten rolling 7-day windows.
- If execution-context date and database date disagree, prefer `SELECT CAST(GETDATE() AS date)`.
- Apply the reporting date range first, then bucket by day, week, or month.
- Cross-month natural weeks should only count rows that fall inside the selected reporting range.

## Important Public Metrics

- `sales_amount`
- `sales_qty`
- `tag_sales_amount`
- `kpi_amount`
- `completion_rate`
- `sales_share`
- `share_within_parent`
- `month_progress_rate`

Internal helper metrics such as `sales_to_last_week`, `kpi_to_last_week`, and `month_total_kpi` exist to support `month_progress_rate`, but they are not the primary user-facing metric list.

Important distinction:

- `sales_share`: global sales share within the full query scope
- `share_within_parent`: parent-group share for structural analysis, such as region-by-wave or manager-by-store

## Common Public Dimensions

Store dimensions:

- `门店`
- `区经`
- `店铺级别`
- `店铺销售组`
- `地理区域`
- `店铺业态`
- `新老店`

Product dimensions:

- `年季`
- `品类`
- `波段`

## Use This File For

- understanding the high-level reporting model
- checking the intended business meaning of the core tables
- recalling why natural-week logic is mandatory

Do not use this file as the primary source for exact field mappings or compatibility rules. Use the YAML catalogs for that.
