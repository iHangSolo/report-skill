# Hybrid Semantic Parsing Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Allow the current skill-running agent to supply structured reporting intent while keeping Python responsible for catalog validation, date compilation, SQL generation, and rendering.

**Architecture:** Keep the current rule-based parser as a fallback path. Add an optional agent-semantic-plan ingestion layer that accepts a structured plan from the current agent, normalizes it into canonical catalog IDs, expands derived-metric dependencies, preserves presentation metadata, and then runs the existing validation and SQL compilation flow.

**Tech Stack:** Python, `unittest`, YAML catalogs, MSSQL SQL generation

---

### Task 1: Add Failing Tests For External Semantic Plans

**Files:**
- Modify: `E:\date_agent\tests\test_reporting_runtime.py`

**Step 1: Write the failing test**

Add tests asserting that:
- `parse_request(..., agent_semantic_plan=...)` prefers agent semantic intent over the fallback rule parser.
- `build_request_plan(..., agent_semantic_plan=...)` marks the semantic source as `agent` and preserves presentation metadata.

**Step 2: Run test to verify it fails**

Run:

```powershell
python -m unittest tests.test_reporting_runtime.ReportingRuntimeTests.test_parse_request_prefers_external_semantic_plan tests.test_reporting_runtime.ReportingRuntimeTests.test_build_request_plan_marks_external_semantic_source
```

Expected: `TypeError` because the runtime does not yet accept `agent_semantic_plan`.

### Task 2: Add Semantic-Plan Normalization

**Files:**
- Modify: `E:\date_agent\skills\reporting-agent\scripts\reporting_runtime.py`

**Step 1: Add helper functions**

Add helpers to:
- parse an agent semantic plan from Python dict or CLI string/file
- validate a versioned agent semantic schema
- resolve metric and dimension references to canonical catalog IDs
- expand derived metric dependencies
- merge default filters
- preserve non-executable presentation metadata

**Step 2: Wire helpers into public APIs**

Update:
- `parse_request(...)`
- `build_request_plan(...)`
- `cli(...)`

So they optionally accept an agent semantic plan and set `semantic_source` to either `agent` or `rules_fallback`.

The agent semantic plan contract should be versioned. Start with:

```yaml
schema_version: 1
metrics: [month_progress_rate]
dimensions: [region_manager, store]
filters: []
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

### Task 3: Verify Targeted Behavior

**Files:**
- Modify: `E:\date_agent\tests\test_reporting_runtime.py` if assertions need tightening

**Step 1: Run targeted tests**

```powershell
python -m unittest tests.test_reporting_runtime.ReportingRuntimeTests.test_parse_request_prefers_external_semantic_plan tests.test_reporting_runtime.ReportingRuntimeTests.test_build_request_plan_marks_external_semantic_source
```

Expected: both pass.

### Task 4: Run Full Runtime Test Suite

**Files:**
- No additional code changes expected

**Step 1: Run all reporting runtime tests**

```powershell
python -m unittest tests.test_reporting_runtime
```

Expected: all tests pass.

### Task 5: Summarize Tradeoffs

**Files:**
- No code changes required

**Step 1: Document the outcome**

Explain that:
- The current agent now owns semantic interpretation when available.
- Python still owns guardrails and execution compilation.
- The old rule parser remains as a fallback, not the primary semantic engine.
