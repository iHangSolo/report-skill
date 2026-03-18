# Task Plan: Agent Data Catalog MVP

## Goal
Create an agent-readable data catalog and a human-readable guide for the weekly/monthly performance reporting MVP, centered on `D_GSL`, `STORE_INFO`, `STORE_KPI`, and `DIM_DATE`.

## Current Phase
Phase 5 complete

## Phases

### Phase 1: Requirements & Discovery
- [x] Understand user intent
- [x] Identify constraints and requirements
- [x] Document findings in findings.md
- **Status:** complete

### Phase 2: Planning & Structure
- [x] Define technical approach
- [x] Create project structure if needed
- [x] Document decisions with rationale
- **Status:** complete

### Phase 3: Implementation
- [x] Create planning files
- [x] Write YAML schema catalog
- [x] Write Markdown guide
- [x] Write example SQL
- **Status:** complete

### Phase 4: Testing & Verification
- [x] Verify the catalog matches actual table structures and current reporting logic
- [x] Confirm example SQL uses `DIM_DATE` correctly for "截至上周"
- [x] Fix any issues found
- **Status:** complete

### Phase 5: Delivery
- [x] Review all output files
- [x] Ensure deliverables are complete
- [x] Deliver to user
- **Status:** complete

## Key Questions
1. Which tables should be the MVP reporting backbone?
2. How should table relationships and time logic be exposed so an agent can use them safely?

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| Use `D_GSL` as the sales fact table | More flexible than `iv_gsl_byday_sum`; supports future drill-down by product and other dimensions |
| Use `STORE_INFO` to define "all stores" as current stores | Matches the user's business definition of "所有门店" for this report |
| Use `STORE_KPI` as the KPI fact table | Daily KPI can roll up to both "截至上周累计指标" and "月总指标" |
| Use `DIM_DATE` for all relative-date logic | Avoids hard-coded weekday math and standardizes natural week boundaries |
| Deliver both YAML and Markdown | YAML is agent-friendly; Markdown is easier for humans to review and maintain |
| Split catalogs by concern | Separating schema, dimensions, metrics, time scopes, and synonyms makes the skill more maintainable and safer |
| Restrict KPI-derived metrics to store dimensions | KPI exists at store grain, so product-split KPI or progress metrics would be semantically wrong |
| Create `agents/openai.yaml` for the skill | Aligns the skill with the `skill-creator` structure and UI metadata requirements |
| Add a Python runtime under the skill | Stabilizes parsing, validation, execution, and markdown table output beyond prompt-only behavior |
| Test parsing, validation, and rendering first | Keeps the runtime behavior pinned before expanding database execution paths |
| Use MCP as the primary database execution layer | Matches the available environment and avoids coupling the skill to local DB connection setup |

## Errors Encountered
| Error | Attempt | Resolution |
|-------|---------|------------|
| SQL alias starting with a number caused syntax error | 1 | Wrapped alias in brackets, e.g. `[3月月总指标]` |

## Session: 2026-03-18 Skill Analysis

### Goal
Read every file under `skills/`, confirm the live skill package and archived copy, and explain the reporting skill's end-to-end working logic.

### Phases

#### Phase A: Inventory
- [x] Inspect `skills/` top-level contents
- [x] Compare zip archive against live folder
- **Status:** complete

#### Phase B: Source Reading
- [x] Read `SKILL.md`
- [x] Read metadata, catalogs, SQL example, and runtime scripts
- **Status:** complete

#### Phase C: Explanation
- [x] Summarize file responsibilities and execution flow
- [x] Describe constraints, heuristics, and current limitations
- **Status:** complete

## Session: 2026-03-18 Reporting Demo 2

### Goal
Run a second fully transparent reporting-agent demonstration for the request about current-month progress through last completed week by region manager and store, then explain every external source, decision, and query step.

### Phases

#### Phase A: Read Rules
- [x] Re-read the reporting skill instructions
- [x] Re-read planning files for continuity
- [x] Read the minimal catalogs needed for this request
- **Status:** complete

#### Phase B: Parse And Validate
- [x] Resolve current date against database date
- [x] Run the Python runtime to obtain the normalized intent
- [x] Explain why the parser maps this request to specific metric and dimension IDs
- **Status:** complete

#### Phase C: Execute And Explain
- [x] Resolve the actual reporting date range through `DIM_DATE`
- [x] Execute the final SQL
- [x] Present the result and explain any mismatch between runtime output shape and requested display shape
- **Status:** complete

## Session: 2026-03-18 Hybrid Semantic Parsing

### Goal
Implement option 2 from the design discussion: let an external LLM provide structured reporting intent while Python remains responsible for catalog validation, date compilation, SQL generation, and rendering.

### Phases

#### Phase A: Design
- [x] Inspect the runtime and existing tests
- [x] Define the minimal hybrid architecture
- [x] Save the design in `docs/plans/2026-03-18-hybrid-semantic-parsing-design.md`
- **Status:** complete

#### Phase B: TDD
- [x] Add failing tests for external semantic-plan ingestion
- [x] Verify the tests fail for the expected reason
- [x] Implement the minimal runtime changes
- **Status:** complete

#### Phase C: Verification
- [x] Re-run the targeted tests
- [x] Re-run the full runtime test suite
- [x] Verify the CLI can ingest an external semantic plan
- **Status:** complete

## Session: 2026-03-18 Agent-First Semantic Runtime

### Goal
Rename and reshape the hybrid semantic interface so it matches the actual architecture: the current skill-running agent is the primary semantic layer, and the old rule parser is only a fallback.

### Phases

#### Phase A: Reframe Interfaces
- [x] Replace `external`-style semantics with `agent`-style semantics
- [x] Rename public API entry points toward `agent_semantic_plan`
- [x] Make fallback source naming explicit as `rules_fallback`
- **Status:** complete

#### Phase B: Documentation Alignment
- [x] Update `SKILL.md` to describe agent-first semantics
- [x] Update the implementation plan wording to match the real architecture
- **Status:** complete

#### Phase C: Verification
- [x] Run targeted unit tests for the renamed interface
- [x] Run the full runtime test suite
- [x] Verify both `agent` and `rules_fallback` CLI paths
- **Status:** complete

## Session: 2026-03-18 Fixed Agent Semantic Schema

### Goal
Turn `agent_semantic_plan` from a loose structured dict into a fixed, versioned schema so the interface between the skill-running agent and Python runtime is stable and testable.

### Phases

#### Phase A: Schema Design
- [x] Define the minimal versioned schema
- [x] Decide which top-level keys are required
- [x] Decide which `presentation` keys are allowed
- **Status:** complete

#### Phase B: TDD
- [x] Add a failing test for missing `schema_version`
- [x] Update happy-path tests to use the versioned schema
- [x] Implement the schema validator and normalizer
- **Status:** complete

#### Phase C: Verification
- [x] Run targeted schema tests
- [x] Run the full runtime test suite
- [x] Verify agent-path and fallback-path CLI behavior
- **Status:** complete

## Session: 2026-03-18 Inventory MVP Routing

### Goal
Extend the reporting skill so it can answer first-version inventory requests using `STK` for current inventory, `D_STK` for historical single-day inventory, and `D_GSL + D_STK` for natural-week turnover.

### Phases

#### Phase A: Inventory Semantics
- [x] Confirm the roles of `STK` and `D_STK`
- [x] Confirm the default inventory metric and turnover definition
- [x] Confirm supported dimensions and item grains
- **Status:** complete

#### Phase B: TDD
- [x] Add failing parser and SQL-builder tests for current inventory, single-day inventory, and weekly turnover
- [x] Extend the catalogs with inventory metrics, synonyms, and dimensions
- [x] Implement the runtime routes for the new inventory requests
- **Status:** complete

#### Phase C: Verification
- [x] Run the targeted inventory tests
- [x] Run the full runtime test suite
- [x] Update the skill instructions to document the new routing rules
- **Status:** complete
