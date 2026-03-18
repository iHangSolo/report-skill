# Findings & Decisions

## Requirements
- Build an agent-readable schema catalog for the reporting MVP.
- Keep the first reporting scope focused on current stores and monthly progress "截至上周".
- Prefer `D_GSL` over `iv_gsl_byday_sum` as the sales source.
- Record table relationships, metric definitions, date logic, and a reusable SQL pattern.
- Deliver both a structured format for agents and a readable format for humans.

## Research Findings
- `D_GSL` is the core sales fact table. It contains `FSCL_DATE`, `WAREH_ID`, `SA`, `SQTY`, `TAG_SA`, product attributes, and document-level identifiers.
- `iv_gsl_byday_sum` is only a daily aggregate over `D_GSL` grouped by `WAREH_ID` and `FSCL_DATE`.
- `STORE_INFO` provides current store attributes and can filter current stores with `STORE_STATE = N'现有店铺'`.
- `STORE_KPI` stores daily KPI values at store-day grain and can be rolled up to month-to-date and monthly total KPI.
- `DIM_DATE` already defines natural weeks with `NATURAL_WEEK_START` and `NATURAL_WEEK_END` using Monday-Sunday logic.
- For `DATE_ID = '2026-03-17'`, `DIM_DATE` maps the previous natural week to `2026-03-09` through `2026-03-15`.

## Technical Decisions
| Decision | Rationale |
|----------|-----------|
| Treat `D_GSL` metrics as net sales metrics | Negative values exist in the base table, so sums represent net sales / net quantity |
| Do not use `iv_gsl_byday_sum.cnt` as order count | It counts detail rows, not distinct documents |
| Model "all stores" as current stores only | This matches the user-defined business rule for the current report |
| Standardize date recipes around `DIM_DATE` | This makes "截至上周", "自然周", and monthly boundaries deterministic and reusable |
| Split the catalog into schema/dimension/metric/time/synonym files | Improves reuse and lets the planner validate each part independently |
| Map 区经 to `STORE_INFO.STORE_MANAGER` | Confirmed by the user |
| Allow product dimensions only on sales-based metrics | KPI-based metrics do not exist at product grain |
| Add `scripts/reporting_runtime.py` and `scripts/run_report.py` | Provides a deterministic runtime for the reporting skill |
| Prefer MCP over local DB drivers for execution | The user wants database operations to run through the MSSQL MCP tool |

## Issues Encountered
| Issue | Resolution |
|-------|------------|
| Existing views mixed hard-coded date ranges and business filters | Moved the recommended pattern into explicit catalog rules and an example query |

## Resources
- `dbo.D_GSL`
- `dbo.STORE_INFO`
- `dbo.STORE_KPI`
- `dbo.DIM_DATE`
- `catalog/agent_data_catalog.yaml`
- `catalog/schema_catalog.yaml`
- `catalog/dimension_catalog.yaml`
- `catalog/metric_catalog.yaml`
- `catalog/time_scope_catalog.yaml`
- `catalog/synonym_catalog.yaml`
- `docs/agent-data-catalog.md`
- `sql/examples/current_store_month_progress_to_last_week.sql`
- `skills/reporting-agent/SKILL.md`
- `skills/reporting-agent/agents/openai.yaml`
- `skills/reporting-agent/scripts/reporting_runtime.py`
- `skills/reporting-agent/scripts/run_report.py`
- `tests/test_reporting_runtime.py`

## Visual/Browser Findings
- No browser or image content used for this task.

## Session: 2026-03-18 Skill Analysis

### Inventory Findings
- `E:\date_agent\skills` contains one active skill package: `reporting-agent`.
- `reporting-agent1版本.zip` is an archive copy rather than a second execution path.
- The archive entry list and file sizes match the live `reporting-agent` folder exactly.

### Runtime Findings
- `skills/reporting-agent/SKILL.md` defines the behavioral contract: parse intent, normalize to catalog IDs, validate, resolve dates, then execute through the MSSQL MCP read path.
- `agents/openai.yaml` contains display metadata only.
- The YAML files under `references/catalog` are the rule base for supported metrics, dimensions, synonyms, table roles, and time scopes.
- `scripts/reporting_runtime.py` is the actual deterministic runtime that performs parsing, validation, SQL generation, and markdown rendering.
- `scripts/run_report.py` is only a thin CLI wrapper that forwards to `reporting_runtime.cli()`.

### Design Observations
- The skill is semi-open: natural language is flexible, but executable intent is restricted to a closed catalog.
- `month_progress_rate` and `completion_rate` are treated as distinct business meanings with explicit disambiguation heuristics.
- Week logic is forced onto natural weeks through `DIM_DATE`; the implementation avoids silently substituting rolling 7-day windows.

## Session: 2026-03-18 Reporting Demo 2

### Early Findings
- The request contains `本月截至上周末` and `达成情况`, which strongly points toward `month_progress_rate` rather than generic `completion_rate`.
- The request contains two store-grain dimensions: `区经` and `店铺`, both defined in `dimension_catalog.yaml` and both compatible with KPI-derived progress metrics.
- The requested layout `按区经展示，一个区经一个表` is a presentation requirement; the current runtime SQL builder returns one flat result set and does not natively split output into multiple markdown tables by parent dimension.
- The current Python runtime did not normalize this request to `month_progress_rate`; it normalized to `sales_amount + kpi_amount` with `month_to_last_completed_week`.
- Because the parser missed `month_progress_rate`, the generated SQL would have queried only `2026-03-09` to `2026-03-15` and returned weekly `业绩/指标`, not month-to-date progress through last completed week.
- The corrected execution path reused the skill's business rules but followed the example month-progress SQL pattern: month-to-date sales through `prev_week_end` divided by the full-month KPI.

## Session: 2026-03-18 Hybrid Semantic Parsing

### Architecture Findings
- The current rule parser is best treated as a fallback path, not as the primary semantic engine.
- The clean split is: LLM owns intent understanding; Python owns catalog normalization, validation, date resolution, SQL generation, and rendering.
- Preserving `presentation` metadata in the intent lets an LLM carry non-executable layout requirements without giving it control over SQL generation.

### Implementation Findings
- `parse_request(...)` now accepts an optional `semantic_plan` object. When present, it bypasses the rule parser and normalizes the external plan into canonical metric and dimension IDs.
- `build_request_plan(...)` now records whether semantics came from `external` or `rules`.
- The CLI now accepts `--semantic-plan` and `--semantic-plan-file`, allowing an external orchestrator to inject LLM-produced intent without modifying the SQL compiler path.

## Session: 2026-03-18 Agent-First Semantic Runtime

### Architecture Corrections
- The correct semantic producer is the current skill-running agent, not a second external LLM component.
- Public runtime semantics are now framed around `agent_semantic_plan`, while the previous `semantic_plan` naming is retained only as a compatibility alias inside Python.
- `semantic_source` is now `agent` when the current agent supplies a structured plan, and `rules_fallback` when the built-in parser handles the request.

### Implementation Corrections
- The CLI now exposes `--agent-semantic-plan` and `--agent-semantic-plan-file` as the primary flags.
- `SKILL.md` now tells the agent to produce a structured semantic plan first and only rely on the built-in rule parser as a fallback.

## Session: 2026-03-18 Fixed Agent Semantic Schema

### Schema Findings
- The runtime now requires `schema_version: 1` for agent-produced semantic plans.
- The required top-level keys are `schema_version`, `metrics`, `dimensions`, `time_scope`, and `time_grain`.
- The allowed `presentation` keys are currently fixed to `split_by`, `table_per_group`, and `show_columns`.
- `show_columns` is normalized against canonical metric and dimension IDs so the renderer contract no longer depends on free-form labels.

## Session: 2026-03-18 Inventory MVP Routing

### Inventory Source Findings
- `STK` should be treated as the current real-time inventory fact table.
- `D_STK` should be treated as the historical daily inventory snapshot fact table.
- The default inventory business metric is `STK_QTY_CMTD`; `STK_ON_HAND` is secondary and only used when explicitly requested.
- Historical inventory queries are single-day only in the first version.

### Turnover Findings
- First-version `weekly_turnover` is defined as natural-week `D_GSL.SQTY / D_STK.STK_QTY_CMTD`.
- The denominator must be the natural-week end snapshot in `D_STK`; missing week-end snapshots should error instead of falling back.
- Aggregated turnover should always be `SUM(销量) / SUM(期末可用库存)`, not the average of precomputed item or store turnovers.

### Implementation Findings
- The dimension catalog now supports `prod_no`, `std_prod_no`, and `skc`.
- The metric catalog now supports current inventory, historical inventory, ending inventory, and weekly turnover.
- The dimension-value catalog now supports concrete member resolution for `geographic_area` and `region_manager`.
- The runtime now routes:
  - current inventory metrics to `dbo.STK`
  - single-day inventory metrics to `dbo.D_STK`
  - `weekly_turnover` to a mixed `dbo.D_GSL + dbo.D_STK` query path
- Product-level `TOPN款` semantics are now explicit: default `TOPN` means top by `sales_qty`, while inventory ranking must be stated explicitly as `库存TOPN`.
- `weekly_turnover` was corrected from `sales / inventory` to `ending_inventory / sales`.
- The runtime now carries explicit `ranking` semantics so TopN selection can be compiled separately from the final display metric and sort order.
