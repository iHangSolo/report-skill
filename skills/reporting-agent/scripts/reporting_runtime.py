from __future__ import annotations

import argparse
import dataclasses
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml


class ReportingError(Exception):
    pass


GENERIC_TIME_SCOPES = {
    "current_snapshot",
    "today",
    "yesterday",
    "current_month",
    "last_month",
    "custom_date_range",
}

SUPPORTED_TIME_GRAINS = {
    "total",
    "day",
    "week",
    "month",
}

AGENT_SEMANTIC_PLAN_SCHEMA_VERSION = 1
AGENT_SEMANTIC_PLAN_ALLOWED_KEYS = {
    "schema_version",
    "metrics",
    "dimensions",
    "filters",
    "ranking",
    "time_scope",
    "time_grain",
    "order_by",
    "limit",
    "custom_start_date",
    "custom_end_date",
    "presentation",
}
AGENT_SEMANTIC_PLAN_REQUIRED_KEYS = {
    "schema_version",
    "metrics",
    "dimensions",
    "time_scope",
    "time_grain",
}
AGENT_PRESENTATION_ALLOWED_KEYS = {
    "split_by",
    "table_per_group",
    "show_columns",
}
AGENT_RANKING_ALLOWED_KEYS = {
    "field",
    "direction",
    "limit",
}

MONTH_PROGRESS_PATTERNS = (
    r"(月进度|月达成|月完成)(情况|率)?",
    r"(月度|本月).{0,6}(达成|完成)(情况|率)?",
    r"截至上周末?.{0,8}(月进度|月达成|月完成|月指标达成)(情况|率)?",
)

COMPLETION_PATTERNS = (
    r"(业绩)?完成率",
    r"(业绩)?达成率",
    r"完成情况",
)


@dataclasses.dataclass
class CatalogBundle:
    schema: dict[str, Any]
    dimensions: dict[str, Any]
    dimension_values: dict[str, list[str]]
    metrics: dict[str, Any]
    time_scopes: dict[str, Any]
    synonyms: dict[str, Any]
    catalog_dir: Path
    root: Path
    max_metrics: int
    max_group_dimensions: int


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_catalogs(catalog_dir: Path) -> CatalogBundle:
    catalog_dir = Path(catalog_dir)
    dimension_doc = _load_yaml(catalog_dir / "dimension_catalog.yaml")
    metric_doc = _load_yaml(catalog_dir / "metric_catalog.yaml")
    time_doc = _load_yaml(catalog_dir / "time_scope_catalog.yaml")
    synonym_doc = _load_yaml(catalog_dir / "synonym_catalog.yaml")
    schema_doc = _load_yaml(catalog_dir / "schema_catalog.yaml")
    dimension_value_doc = _load_yaml(catalog_dir / "dimension_value_catalog.yaml")

    return CatalogBundle(
        schema=schema_doc,
        dimensions={item["id"]: item for item in dimension_doc["dimensions"]},
        dimension_values={
            item["dimension_id"]: item.get("values", [])
            for item in dimension_value_doc.get("dimension_values", [])
        },
        metrics={item["id"]: item for item in metric_doc["metrics"]},
        time_scopes={item["id"]: item for item in time_doc["time_scopes"]},
        synonyms=synonym_doc,
        catalog_dir=catalog_dir,
        root=catalog_dir.parents[1],
        max_metrics=metric_doc.get("defaults", {}).get("max_metrics", 3),
        max_group_dimensions=dimension_doc.get("defaults", {}).get("max_group_dimensions", 2),
    )


def _find_matches(text: str, mapping: dict[str, Any]) -> list[Any]:
    raw_matches: list[tuple[int, int, Any]] = []
    for phrase, value in mapping.items():
        start = text.find(phrase)
        while start != -1:
            end = start + len(phrase)
            raw_matches.append((start, end, value))
            start = text.find(phrase, start + 1)

    raw_matches.sort(key=lambda item: (-(item[1] - item[0]), item[0]))
    accepted_ranges: list[tuple[int, int]] = []
    accepted_values: list[Any] = []

    for start, end, value in raw_matches:
        overlaps = any(not (end <= existing_start or start >= existing_end) for existing_start, existing_end in accepted_ranges)
        if overlaps:
            continue
        accepted_ranges.append((start, end))
        accepted_values.append(value)

    return accepted_values


def _normalize_catalog_reference(
    raw_value: str,
    catalog_items: dict[str, dict[str, Any]],
    synonym_mapping: dict[str, Any] | None,
    item_kind: str,
) -> str:
    value = raw_value.strip()
    if value in catalog_items:
        return value

    for item_id, item in catalog_items.items():
        if value == item.get("label"):
            return item_id

    if synonym_mapping and value in synonym_mapping:
        normalized = synonym_mapping[value]
        if normalized in catalog_items:
            return normalized

    raise ReportingError(f"Unsupported {item_kind}: {raw_value}")


def _expand_metric_ids(metric_ids: list[str], catalogs: CatalogBundle) -> tuple[list[str], list[str]]:
    requested_metrics: list[str] = []
    expanded_metrics: list[str] = []

    for metric_id in metric_ids:
        if metric_id not in requested_metrics:
            requested_metrics.append(metric_id)

        metric = catalogs.metrics.get(metric_id)
        if metric and metric.get("type") == "derived":
            for dependency in metric.get("depends_on", []):
                if dependency not in expanded_metrics:
                    expanded_metrics.append(dependency)

        if metric_id not in expanded_metrics:
            expanded_metrics.append(metric_id)

    return requested_metrics, expanded_metrics


def _normalize_filter_defs(
    raw_filters: list[Any] | None,
    catalogs: CatalogBundle,
) -> list[dict[str, Any]]:
    filters = list(catalogs.synonyms.get("default_filters", []))

    if not raw_filters:
        return filters

    for raw_filter in raw_filters:
        if isinstance(raw_filter, str):
            filter_def = catalogs.synonyms.get("filter_synonyms", {}).get(raw_filter)
            if not filter_def:
                raise ReportingError(f"Unsupported filter alias: {raw_filter}")
        elif isinstance(raw_filter, dict):
            if not {"field", "op", "value"}.issubset(raw_filter):
                raise ReportingError("Filter definitions must include field, op, and value.")
            filter_def = {
                "field": raw_filter["field"],
                "op": raw_filter["op"],
                "value": raw_filter["value"],
            }
        else:
            raise ReportingError("Unsupported filter definition.")

        if filter_def not in filters:
            filters.append(filter_def)

    return filters


def _normalize_presentation_spec(
    presentation: dict[str, Any],
    catalogs: CatalogBundle,
) -> dict[str, Any]:
    if not isinstance(presentation, dict):
        raise ReportingError("presentation must be an object.")

    unknown_keys = set(presentation) - AGENT_PRESENTATION_ALLOWED_KEYS
    if unknown_keys:
        raise ReportingError(
            f"Unsupported presentation keys: {', '.join(sorted(unknown_keys))}"
        )

    normalized: dict[str, Any] = {}

    if "split_by" in presentation and presentation["split_by"] is not None:
        normalized["split_by"] = _normalize_catalog_reference(
            raw_value=str(presentation["split_by"]),
            catalog_items=catalogs.dimensions,
            synonym_mapping=catalogs.synonyms.get("dimension_synonyms", {}),
            item_kind="dimension",
        )

    if "table_per_group" in presentation:
        if not isinstance(presentation["table_per_group"], bool):
            raise ReportingError("presentation.table_per_group must be a boolean.")
        normalized["table_per_group"] = presentation["table_per_group"]

    if "show_columns" in presentation:
        raw_show_columns = presentation["show_columns"]
        if not isinstance(raw_show_columns, list) or any(
            not isinstance(column, str) for column in raw_show_columns
        ):
            raise ReportingError("presentation.show_columns must be a list of strings.")

        normalized_show_columns: list[str] = []
        for raw_column in raw_show_columns:
            try:
                normalized_column = _normalize_catalog_reference(
                    raw_value=raw_column,
                    catalog_items=catalogs.dimensions,
                    synonym_mapping=catalogs.synonyms.get("dimension_synonyms", {}),
                    item_kind="dimension",
                )
            except ReportingError:
                normalized_column = _normalize_catalog_reference(
                    raw_value=raw_column,
                    catalog_items=catalogs.metrics,
                    synonym_mapping=catalogs.synonyms.get("metric_synonyms", {}),
                    item_kind="metric",
                )
            normalized_show_columns.append(normalized_column)

        normalized["show_columns"] = normalized_show_columns

    return normalized


def _normalize_ranking_spec(
    ranking: dict[str, Any],
    catalogs: CatalogBundle,
) -> dict[str, Any]:
    if not isinstance(ranking, dict):
        raise ReportingError("ranking must be an object.")

    unknown_keys = set(ranking) - AGENT_RANKING_ALLOWED_KEYS
    if unknown_keys:
        raise ReportingError(
            f"Unsupported ranking keys: {', '.join(sorted(unknown_keys))}"
        )

    raw_field = str(ranking.get("field", "")).strip()
    if not raw_field:
        raise ReportingError("ranking.field is required.")

    normalized_field = _normalize_catalog_reference(
        raw_value=raw_field,
        catalog_items=catalogs.metrics,
        synonym_mapping=catalogs.synonyms.get("metric_synonyms", {}),
        item_kind="metric",
    )
    direction = str(ranking.get("direction", "desc")).lower()
    if direction not in {"asc", "desc"}:
        raise ReportingError("ranking.direction must be asc or desc.")
    limit = ranking.get("limit")
    if limit is not None and (not isinstance(limit, int) or limit <= 0):
        raise ReportingError("ranking.limit must be a positive integer when provided.")

    return {
        "field": normalized_field,
        "direction": direction,
        "limit": limit,
    }


def normalize_agent_semantic_plan(
    semantic_plan: dict[str, Any],
    catalogs: CatalogBundle,
    as_of_date: str | None = None,
) -> dict[str, Any]:
    if not isinstance(semantic_plan, dict):
        raise ReportingError("Semantic plan must be a mapping.")

    unknown_keys = set(semantic_plan) - AGENT_SEMANTIC_PLAN_ALLOWED_KEYS
    if unknown_keys:
        raise ReportingError(
            f"Unsupported agent semantic plan keys: {', '.join(sorted(unknown_keys))}"
        )

    missing_keys = AGENT_SEMANTIC_PLAN_REQUIRED_KEYS - set(semantic_plan)
    if missing_keys:
        raise ReportingError(
            f"Agent semantic plan is missing required keys: {', '.join(sorted(missing_keys))}"
        )

    schema_version = semantic_plan.get("schema_version")
    if schema_version != AGENT_SEMANTIC_PLAN_SCHEMA_VERSION:
        raise ReportingError(
            f"Unsupported schema_version: {schema_version}. Expected {AGENT_SEMANTIC_PLAN_SCHEMA_VERSION}."
        )

    raw_metric_ids = semantic_plan.get("requested_metrics") or semantic_plan.get("metrics")
    if not raw_metric_ids:
        raise ReportingError("Semantic plan must include requested_metrics or metrics.")
    if not isinstance(raw_metric_ids, list):
        raise ReportingError("metrics must be a list.")

    normalized_metric_ids = [
        _normalize_catalog_reference(
            raw_value=str(metric_id),
            catalog_items=catalogs.metrics,
            synonym_mapping=catalogs.synonyms.get("metric_synonyms", {}),
            item_kind="metric",
        )
        for metric_id in raw_metric_ids
    ]
    requested_metrics, expanded_metrics = _expand_metric_ids(normalized_metric_ids, catalogs)

    raw_dimension_ids = semantic_plan.get("dimensions", [])
    if not isinstance(raw_dimension_ids, list):
        raise ReportingError("dimensions must be a list.")
    normalized_dimensions = [
        _normalize_catalog_reference(
            raw_value=str(dimension_id),
            catalog_items=catalogs.dimensions,
            synonym_mapping=catalogs.synonyms.get("dimension_synonyms", {}),
            item_kind="dimension",
        )
        for dimension_id in raw_dimension_ids
    ]

    raw_time_scope = str(semantic_plan.get("time_scope", "current_month"))
    if raw_time_scope in GENERIC_TIME_SCOPES:
        normalized_time_scope = raw_time_scope
    else:
        normalized_time_scope = _normalize_catalog_reference(
            raw_value=raw_time_scope,
            catalog_items=catalogs.time_scopes,
            synonym_mapping=catalogs.synonyms.get("time_scope_synonyms", {}),
            item_kind="time scope",
        )

    time_grain = str(semantic_plan.get("time_grain", "total"))
    if time_grain not in SUPPORTED_TIME_GRAINS:
        raise ReportingError(f"Unsupported time grain: {time_grain}")

    normalized_order_by = []
    for raw_item in semantic_plan.get("order_by", []):
        if not isinstance(raw_item, dict):
            raise ReportingError("Order-by entries must be objects.")
        raw_field = str(raw_item.get("field", "")).strip()
        if not raw_field:
            raise ReportingError("Order-by entries must include a field.")
        try:
            normalized_field = _normalize_catalog_reference(
                raw_value=raw_field,
                catalog_items=catalogs.metrics,
                synonym_mapping=catalogs.synonyms.get("metric_synonyms", {}),
                item_kind="metric",
            )
        except ReportingError:
            normalized_field = raw_field
        normalized_order_by.append(
            {
                "field": normalized_field,
                "direction": str(raw_item.get("direction", "asc")),
            }
        )

    intent = {
        "metrics": expanded_metrics,
        "requested_metrics": requested_metrics,
        "dimensions": normalized_dimensions,
        "filters": _normalize_filter_defs(semantic_plan.get("filters"), catalogs),
        "time_scope": normalized_time_scope,
        "time_grain": time_grain,
        "as_of_date": as_of_date or semantic_plan.get("as_of_date"),
        "custom_start_date": semantic_plan.get("custom_start_date"),
        "custom_end_date": semantic_plan.get("custom_end_date"),
        "order_by": normalized_order_by,
        "limit": semantic_plan.get("limit"),
    }

    if "ranking" in semantic_plan:
        intent["ranking"] = _normalize_ranking_spec(
            semantic_plan["ranking"],
            catalogs,
        )

    if "presentation" in semantic_plan:
        intent["presentation"] = _normalize_presentation_spec(
            semantic_plan["presentation"],
            catalogs,
        )

    return intent


def _resolve_agent_semantic_plan(
    agent_semantic_plan: dict[str, Any] | None = None,
    semantic_plan: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if agent_semantic_plan is not None and semantic_plan is not None:
        raise ReportingError("Specify either agent_semantic_plan or semantic_plan, not both.")
    return agent_semantic_plan if agent_semantic_plan is not None else semantic_plan


def _load_semantic_plan(raw_plan: str | None = None, raw_plan_file: str | None = None) -> dict[str, Any] | None:
    if raw_plan and raw_plan_file:
        raise ReportingError("Specify either semantic plan text or semantic plan file, not both.")

    if raw_plan_file:
        raw_plan = Path(raw_plan_file).read_text(encoding="utf-8")

    if not raw_plan:
        return None

    parsed = yaml.safe_load(raw_plan)
    if not isinstance(parsed, dict):
        raise ReportingError("Semantic plan input must deserialize to a mapping.")
    return parsed


def parse_request(
    request: str,
    catalogs: CatalogBundle,
    as_of_date: str | None = None,
    agent_semantic_plan: dict[str, Any] | None = None,
    semantic_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    resolved_semantic_plan = _resolve_agent_semantic_plan(agent_semantic_plan, semantic_plan)
    if resolved_semantic_plan is not None:
        return normalize_agent_semantic_plan(resolved_semantic_plan, catalogs, as_of_date)

    semantic_plan = plan_request_semantics(request, catalogs, as_of_date)
    if semantic_plan.get("clarification_question"):
        raise ReportingError(semantic_plan["clarification_question"])
    return normalize_plan_to_intent(semantic_plan, catalogs, as_of_date)


def plan_request_semantics(request: str, catalogs: CatalogBundle, as_of_date: str | None = None) -> dict[str, Any]:
    filters = list(catalogs.synonyms.get("default_filters", []))
    order_by: list[dict[str, str]] = []
    limit = _parse_limit(request)
    custom_start_date, custom_end_date = _parse_custom_date_range(request)
    single_date = _parse_single_date(request) if not (custom_start_date and custom_end_date) else None
    generic_time_scope = _parse_generic_time_scope(request)
    time_grain = _parse_time_grain(request)
    time_scope_matches = _find_matches(request, catalogs.synonyms.get("time_scope_synonyms", {}))

    if custom_start_date and custom_end_date:
        time_scope = "custom_date_range"
    elif single_date:
        custom_start_date = single_date
        custom_end_date = single_date
        time_scope = "custom_date_range"
    elif time_scope_matches:
        time_scope = time_scope_matches[0]
    elif generic_time_scope:
        time_scope = generic_time_scope
    else:
        time_scope = "current_month"

    dimensions: list[str] = []
    for dimension_id in _find_matches(request, catalogs.synonyms.get("dimension_synonyms", {})):
        if dimension_id not in dimensions:
            dimensions.append(dimension_id)

    value_filters, implied_dimensions = _resolve_dimension_value_filters(request, catalogs)
    for implied_dimension in implied_dimensions:
        if implied_dimension in dimensions:
            dimensions = [dimension_id for dimension_id in dimensions if dimension_id != implied_dimension]

    for phrase, filter_def in catalogs.synonyms.get("filter_synonyms", {}).items():
        if phrase in request and filter_def not in filters:
            filters.append(filter_def)
    for filter_def in value_filters:
        if filter_def not in filters:
            filters.append(filter_def)

    direct_metric_matches = []
    for metric_id in _find_matches(request, catalogs.synonyms.get("metric_synonyms", {})):
        if metric_id not in direct_metric_matches:
            direct_metric_matches.append(metric_id)

    planned_metrics, confidence, ambiguities, clarification_question = _infer_metric_candidates(
        request=request,
        direct_metric_matches=direct_metric_matches,
        time_scope=time_scope,
        time_grain=time_grain,
        business_dimension_count=len(dimensions),
    )

    if not planned_metrics:
        raise ReportingError("No supported metrics were detected in the request.")

    requested_metrics = list(planned_metrics)
    expanded_metrics: list[str] = []
    for metric_id in planned_metrics:
        metric = catalogs.metrics.get(metric_id)
        if metric and metric.get("type") == "derived":
            for dependency in metric.get("depends_on", []):
                if dependency not in expanded_metrics:
                    expanded_metrics.append(dependency)
        if metric_id not in expanded_metrics:
            expanded_metrics.append(metric_id)

    sort_desc = any(token in request for token in ("倒序", "降序", "desc", "descending"))
    ranking = None
    if sort_desc:
        sort_metric = _preferred_sort_metric(requested_metrics)
        order_by.append({"field": sort_metric, "direction": "desc"})
    elif limit:
        top_sort_metric = _infer_top_sort_metric(request, requested_metrics)
        if top_sort_metric:
            order_by.append({"field": top_sort_metric, "direction": "desc"})
    if limit:
        ranking_field = order_by[0]["field"] if order_by else _infer_top_sort_metric(request, requested_metrics)
        if ranking_field:
            ranking = {
                "field": ranking_field,
                "direction": order_by[0]["direction"] if order_by else "desc",
                "limit": limit,
            }

    return {
        "requested_metrics": requested_metrics,
        "metrics": expanded_metrics,
        "dimensions": dimensions,
        "filters": filters,
        "time_scope": time_scope,
        "time_grain": time_grain,
        "as_of_date": as_of_date,
        "custom_start_date": custom_start_date,
        "custom_end_date": custom_end_date,
        "order_by": order_by,
        "limit": limit,
        "ranking": ranking,
        "confidence": confidence,
        "ambiguities": ambiguities,
        "clarification_question": clarification_question,
    }


def normalize_plan_to_intent(plan: dict[str, Any], catalogs: CatalogBundle, as_of_date: str | None = None) -> dict[str, Any]:
    del catalogs
    metrics: list[str] = []
    for metric_id in plan["metrics"]:
        if metric_id not in metrics:
            metrics.append(metric_id)

    return {
        "metrics": metrics,
        "dimensions": plan["dimensions"],
        "filters": plan["filters"],
        "time_scope": plan["time_scope"],
        "time_grain": plan["time_grain"],
        "as_of_date": as_of_date,
        "custom_start_date": plan["custom_start_date"],
        "custom_end_date": plan["custom_end_date"],
        "order_by": plan["order_by"],
        "limit": plan["limit"],
        "ranking": plan.get("ranking"),
    }


def _infer_metric_candidates(
    request: str,
    direct_metric_matches: list[str],
    time_scope: str,
    time_grain: str,
    business_dimension_count: int,
) -> tuple[list[str], float, list[str], str | None]:
    metrics = list(direct_metric_matches)
    ambiguities: list[str] = []
    clarification_question: str | None = None
    confidence = 0.95 if direct_metric_matches else 0.0

    has_month_progress_language = any(re.search(pattern, request) for pattern in MONTH_PROGRESS_PATTERNS)
    has_completion_language = any(re.search(pattern, request) for pattern in COMPLETION_PATTERNS)
    has_share_language = "占比" in request
    has_inventory_language = "库存" in request
    has_month_scope_context = any(
        token in request for token in ("本月", "月度", "截至上周", "截至上周末", "月进度", "月指标", "月目标", "月总指标")
    )
    has_explicit_period_context = time_scope != "current_month" or time_grain != "total"

    if has_month_progress_language and "month_progress_rate" not in metrics:
        metrics.append("month_progress_rate")
        confidence = max(confidence, 0.9)

    if has_inventory_language and not any(
        metric_id in metrics
        for metric_id in (
            "current_available_inventory",
            "current_on_hand_inventory",
            "available_inventory",
            "on_hand_inventory",
            "ending_available_inventory",
            "weekly_turnover",
        )
    ):
        if time_scope == "current_snapshot":
            metrics.append("current_available_inventory")
        else:
            metrics.append("available_inventory")
        confidence = max(confidence, 0.8)

    if (
        "sales_share" in metrics
        and "share_within_parent" not in metrics
        and has_share_language
        and (business_dimension_count >= 2 or any(token in request for token in ("横向", "纵向", "结构")))
    ):
        metrics = [metric for metric in metrics if metric != "sales_share"]
        metrics.append("share_within_parent")
        confidence = max(confidence, 0.85)

    if has_share_language and "sales_share" not in metrics and "share_within_parent" not in metrics:
        if any(token in request for token in ("销售", "业绩", "门店", "品类", "波段", "区经", "区域")):
            if business_dimension_count >= 2 or any(token in request for token in ("横向", "纵向", "结构")):
                metrics.append("share_within_parent")
            else:
                metrics.append("sales_share")
            confidence = max(confidence, 0.8)
        else:
            ambiguities.append("“占比”默认按销售占比解释，但未明确分母范围。")
            clarification_question = "你说的“占比”是指全局销售占比，还是父级内占比？"
            confidence = min(confidence or 0.5, 0.45)

    if has_completion_language and "month_progress_rate" not in metrics and "completion_rate" not in metrics:
        if has_month_scope_context and any(token in request for token in ("进度", "月度", "截至上周", "上周末", "月")):
            metrics.append("month_progress_rate")
            confidence = max(confidence, 0.85)
        elif has_explicit_period_context or any(token in request for token in ("上周", "每周", "按周", "上月", "昨天", "今天")):
            metrics.append("completion_rate")
            confidence = max(confidence, 0.8)
        else:
            ambiguities.append("“完成率”可能指通用完成率，也可能指月进度达成率。")
            clarification_question = "你这里的“完成率”是指所选时间范围内的完成率，还是截至上周的月进度达成率？"
            confidence = min(confidence or 0.5, 0.4)

    if (
        "completion_rate" in metrics
        and not has_month_progress_language
        and has_completion_language
        and not has_explicit_period_context
        and not any(token in request for token in ("上周", "每周", "按周", "上月", "昨天", "今天"))
        and not has_month_scope_context
    ):
        ambiguities.append("“完成率”缺少明确的时间与业务口径。")
        clarification_question = "你这里的“完成率”是指所选时间范围内的完成率，还是截至上周的月进度达成率？"
        confidence = min(confidence, 0.4)

    if "month_progress_rate" in metrics and "completion_rate" in metrics:
        metrics = [metric for metric in metrics if metric != "completion_rate"]

    deduped_metrics: list[str] = []
    for metric_id in metrics:
        if metric_id not in deduped_metrics:
            deduped_metrics.append(metric_id)

    return deduped_metrics, confidence, ambiguities, clarification_question


def _parse_limit(request: str) -> int | None:
    patterns = [
        r"top\s*(\d+)",
        r"前\s*(\d+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, request, re.IGNORECASE)
        if match:
            return int(match.group(1))
    return None


def _parse_generic_time_scope(request: str) -> str | None:
    current_snapshot_phrases = (
        "当前库存",
        "当前可用库存",
        "当前在仓库存",
        "实时库存",
        "实时可用库存",
    )
    if any(phrase in request for phrase in current_snapshot_phrases):
        return "current_snapshot"

    generic_patterns = [
        ("昨天", "yesterday"),
        ("今天", "today"),
        ("上月", "last_month"),
        ("本月", "current_month"),
    ]
    for phrase, scope in generic_patterns:
        if phrase in request:
            return scope
    return None


def _parse_time_grain(request: str) -> str:
    grain_patterns = [
        (r"每周", "week"),
        (r"按周(?!转)", "week"),
        (r"每个周", "week"),
        (r"各周", "week"),
        (r"每天", "day"),
        (r"按天", "day"),
        (r"每月", "month"),
        (r"按月", "month"),
    ]
    for pattern, grain in grain_patterns:
        if re.search(pattern, request):
            return grain
    return "total"


def _resolve_dimension_value_filters(
    request: str,
    catalogs: CatalogBundle,
) -> tuple[list[dict[str, Any]], list[str]]:
    resolved_filters: list[dict[str, Any]] = []
    implied_dimensions: list[str] = []

    for dimension_id, values in catalogs.dimension_values.items():
        dimension = catalogs.dimensions.get(dimension_id)
        if not dimension:
            continue
        matched_values = [value for value in values if value and value in request]
        matched_values.sort(key=len, reverse=True)
        if not matched_values:
            continue
        value = matched_values[0]
        resolved_filters.append(
            {
                "field": f"STORE_INFO.{dimension['field']}",
                "op": "=",
                "value": value,
            }
        )
        implied_dimensions.append(dimension_id)

    return resolved_filters, implied_dimensions


def _parse_custom_date_range(request: str) -> tuple[str | None, str | None]:
    iso_range = re.search(
        r"(?P<start>\d{4}-\d{1,2}-\d{1,2})\s*(?:到|至)\s*(?P<end>\d{4}-\d{1,2}-\d{1,2})",
        request,
    )
    if iso_range:
        return _normalize_date(iso_range.group("start")), _normalize_date(iso_range.group("end"))

    cn_range = re.search(
        r"(?P<start>\d{4}年\d{1,2}月\d{1,2}日)\s*(?:到|至)\s*(?P<end>\d{4}年\d{1,2}月\d{1,2}日)",
        request,
    )
    if cn_range:
        return _normalize_date(cn_range.group("start")), _normalize_date(cn_range.group("end"))

    return None, None


def _parse_single_date(request: str) -> str | None:
    if re.search(r"(?:到|至)", request):
        return None

    iso_match = re.search(r"(?P<date>\d{4}-\d{1,2}-\d{1,2})", request)
    if iso_match:
        return _normalize_date(iso_match.group("date"))

    cn_match = re.search(r"(?P<date>\d{4}年\d{1,2}月\d{1,2}日)", request)
    if cn_match:
        return _normalize_date(cn_match.group("date"))

    return None


def _preferred_sort_metric(requested_metrics: list[str]) -> str:
    priority = (
        "month_progress_rate",
        "weekly_turnover",
        "sales_share",
        "share_within_parent",
        "completion_rate",
        "sales_amount",
        "sales_qty",
        "current_available_inventory",
        "available_inventory",
    )
    for metric_id in priority:
        if metric_id in requested_metrics:
            return metric_id
    return requested_metrics[0]


def _infer_top_sort_metric(request: str, requested_metrics: list[str]) -> str | None:
    has_explicit_inventory_top = bool(
        re.search(r"库存\s*(?:top|前)\s*\d+", request, re.IGNORECASE)
        or re.search(r"(?:top|前)\s*\d+\s*库存", request, re.IGNORECASE)
    )
    if has_explicit_inventory_top:
        if "weekly_turnover" in requested_metrics:
            return "ending_available_inventory"
        inventory_priority = (
            "current_available_inventory",
            "available_inventory",
            "ending_available_inventory",
            "current_on_hand_inventory",
            "on_hand_inventory",
        )
        for metric_id in inventory_priority:
            if metric_id in requested_metrics:
                return metric_id

    if "weekly_turnover" in requested_metrics:
        return "sales_qty"

    default_inventory_priority = (
        "current_available_inventory",
        "available_inventory",
        "current_on_hand_inventory",
        "on_hand_inventory",
        "ending_available_inventory",
    )
    for metric_id in default_inventory_priority:
        if metric_id in requested_metrics:
            return metric_id

    return None


def _normalize_date(raw: str) -> str:
    if "-" in raw:
        year, month, day = raw.split("-")
        return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"

    match = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日", raw)
    if not match:
        raise ReportingError(f"Unsupported date format: {raw}")
    year, month, day = match.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def resolve_as_of_date(
    explicit_as_of_date: str | None = None,
    context_current_date: str | None = None,
    db_current_date: str | None = None,
    local_current_date: str | None = None,
) -> tuple[str, list[str]]:
    warnings: list[str] = []

    if explicit_as_of_date:
        return _normalize_date(explicit_as_of_date), warnings

    normalized_context = _normalize_date(context_current_date) if context_current_date else None
    normalized_db = _normalize_date(db_current_date) if db_current_date else None

    if normalized_context and normalized_db:
        if normalized_context != normalized_db:
            warnings.append(
                f"Execution-context date {normalized_context} does not match database date {normalized_db}; using database date."
            )
            return normalized_db, warnings
        return normalized_context, warnings

    if normalized_context:
        return normalized_context, warnings

    if normalized_db:
        return normalized_db, warnings

    if local_current_date:
        return _normalize_date(local_current_date), warnings

    return datetime.now().strftime("%Y-%m-%d"), warnings


def validate_intent(intent: dict[str, Any], catalogs: CatalogBundle) -> None:
    max_metrics = catalogs.max_metrics
    max_dimensions = catalogs.max_group_dimensions

    if len(intent["metrics"]) > max_metrics:
        raise ReportingError(f"Too many metrics requested: {len(intent['metrics'])} > {max_metrics}")
    if len(intent["dimensions"]) > max_dimensions:
        raise ReportingError(f"Too many dimensions requested: {len(intent['dimensions'])} > {max_dimensions}")

    for metric_id in intent["metrics"]:
        if metric_id not in catalogs.metrics:
            raise ReportingError(f"Unsupported metric: {metric_id}")

    for dimension_id in intent["dimensions"]:
        if dimension_id not in catalogs.dimensions:
            raise ReportingError(f"Unsupported dimension: {dimension_id}")

    for metric_id in intent["metrics"]:
        metric = catalogs.metrics[metric_id]
        compatible_dimensions = metric.get("compatible_dimensions", [])
        for dimension_id in intent["dimensions"]:
            if compatible_dimensions and dimension_id not in compatible_dimensions:
                raise ReportingError(
                    f"Metric '{metric_id}' is not compatible with dimension '{dimension_id}'."
                )
        if metric_id == "share_within_parent" and len(intent["dimensions"]) < 2:
            raise ReportingError("Metric 'share_within_parent' requires at least two business dimensions.")

    time_scope = intent["time_scope"]
    if time_scope not in catalogs.time_scopes and time_scope not in GENERIC_TIME_SCOPES:
        raise ReportingError(f"Unsupported time scope: {time_scope}")
    time_grain = intent.get("time_grain", "total")
    if time_grain not in SUPPORTED_TIME_GRAINS:
        raise ReportingError(f"Unsupported time grain: {time_grain}")
    if time_scope == "custom_date_range":
        start_date = intent.get("custom_start_date")
        end_date = intent.get("custom_end_date")
        if not start_date or not end_date:
            raise ReportingError("Custom date range requests must include both start and end dates.")
        if start_date > end_date:
            raise ReportingError("Custom date range start date must be less than or equal to end date.")

    inventory_metrics = {
        "available_inventory",
        "on_hand_inventory",
    }
    if any(metric_id in inventory_metrics for metric_id in intent["metrics"]):
        if time_scope != "custom_date_range":
            raise ReportingError("Historical inventory metrics currently require a single explicit snapshot date.")
        if intent.get("custom_start_date") != intent.get("custom_end_date"):
            raise ReportingError("Historical inventory metrics currently support only a single snapshot date.")

    current_inventory_metrics = {
        "current_available_inventory",
        "current_on_hand_inventory",
    }
    if any(metric_id in current_inventory_metrics for metric_id in intent["metrics"]):
        if time_scope != "current_snapshot":
            raise ReportingError("Current inventory metrics must use current_snapshot time scope.")

    if "weekly_turnover" in intent["metrics"]:
        if time_scope != "last_natural_week":
            raise ReportingError("weekly_turnover currently only supports last_natural_week.")
        if time_grain != "total":
            raise ReportingError("weekly_turnover currently only supports total grain.")
        if "sales_qty" not in intent["metrics"] or "ending_available_inventory" not in intent["metrics"]:
            raise ReportingError("weekly_turnover requires sales_qty and ending_available_inventory.")

    ranking = intent.get("ranking")
    if ranking:
        ranking_field = ranking.get("field")
        if ranking_field not in catalogs.metrics:
            raise ReportingError(f"Unsupported ranking metric: {ranking_field}")
        if ranking_field not in intent["metrics"]:
            raise ReportingError(f"Ranking metric '{ranking_field}' must be part of the selected metrics.")

def _build_date_resolution_sql(
    as_of_date: str,
    time_scope: str,
    custom_start_date: str | None = None,
    custom_end_date: str | None = None,
) -> str:
    if time_scope == "current_snapshot":
        return f"""
SELECT
    '{as_of_date}' AS as_of_date,
    CAST('{as_of_date}' AS date) AS report_start_date,
    CAST('{as_of_date}' AS date) AS report_end_date,
    DATEFROMPARTS(YEAR('{as_of_date}'), MONTH('{as_of_date}'), 1) AS report_month_start,
    EOMONTH('{as_of_date}') AS report_month_end;
"""
    if time_scope == "month_to_last_completed_week":
        return f"""
WITH current_day AS (
    SELECT DATE_ID, NATURAL_WEEK_NUM
    FROM dbo.DIM_DATE
    WHERE DATE_ID = '{as_of_date}'
),
previous_week AS (
    SELECT DISTINCT d.NATURAL_WEEK_START, d.NATURAL_WEEK_END
    FROM dbo.DIM_DATE d
    INNER JOIN current_day c
        ON d.NATURAL_WEEK_NUM = c.NATURAL_WEEK_NUM - 1
)
SELECT
    '{as_of_date}' AS as_of_date,
    NATURAL_WEEK_START AS report_start_date,
    NATURAL_WEEK_END AS report_end_date,
    DATEFROMPARTS(YEAR(NATURAL_WEEK_END), MONTH(NATURAL_WEEK_END), 1) AS report_month_start,
    EOMONTH(NATURAL_WEEK_END) AS report_month_end,
    NATURAL_WEEK_START AS prev_week_start,
    NATURAL_WEEK_END AS prev_week_end
FROM previous_week;
"""
    if time_scope == "current_month":
        return f"""
SELECT
    '{as_of_date}' AS as_of_date,
    DATEFROMPARTS(YEAR('{as_of_date}'), MONTH('{as_of_date}'), 1) AS report_start_date,
    CAST('{as_of_date}' AS date) AS report_end_date,
    DATEFROMPARTS(YEAR('{as_of_date}'), MONTH('{as_of_date}'), 1) AS report_month_start,
    EOMONTH('{as_of_date}') AS report_month_end;
"""
    if time_scope == "last_month":
        return f"""
SELECT
    '{as_of_date}' AS as_of_date,
    CAST(DATEFROMPARTS(YEAR(DATEADD(month, -1, CAST('{as_of_date}' AS date))), MONTH(DATEADD(month, -1, CAST('{as_of_date}' AS date))), 1) AS date) AS report_start_date,
    CAST(EOMONTH(DATEADD(month, -1, CAST('{as_of_date}' AS date))) AS date) AS report_end_date,
    CAST(DATEFROMPARTS(YEAR(DATEADD(month, -1, CAST('{as_of_date}' AS date))), MONTH(DATEADD(month, -1, CAST('{as_of_date}' AS date))), 1) AS date) AS report_month_start,
    EOMONTH(DATEADD(month, -1, CAST('{as_of_date}' AS date))) AS report_month_end;
"""
    if time_scope == "last_natural_week":
        return f"""
WITH current_day AS (
    SELECT DATE_ID, NATURAL_WEEK_NUM
    FROM dbo.DIM_DATE
    WHERE DATE_ID = '{as_of_date}'
),
previous_week AS (
    SELECT DISTINCT d.NATURAL_WEEK_START, d.NATURAL_WEEK_END
    FROM dbo.DIM_DATE d
    INNER JOIN current_day c
        ON d.NATURAL_WEEK_NUM = c.NATURAL_WEEK_NUM - 1
)
SELECT
    '{as_of_date}' AS as_of_date,
    NATURAL_WEEK_START AS report_start_date,
    NATURAL_WEEK_END AS report_end_date,
    DATEFROMPARTS(YEAR(NATURAL_WEEK_END), MONTH(NATURAL_WEEK_END), 1) AS report_month_start,
    EOMONTH(NATURAL_WEEK_END) AS report_month_end,
    NATURAL_WEEK_START AS prev_week_start,
    NATURAL_WEEK_END AS prev_week_end
FROM previous_week;
"""
    if time_scope == "today":
        return f"""
SELECT
    '{as_of_date}' AS as_of_date,
    CAST('{as_of_date}' AS date) AS report_start_date,
    CAST('{as_of_date}' AS date) AS report_end_date,
    DATEFROMPARTS(YEAR('{as_of_date}'), MONTH('{as_of_date}'), 1) AS report_month_start,
    EOMONTH('{as_of_date}') AS report_month_end;
"""
    if time_scope == "yesterday":
        return f"""
SELECT
    '{as_of_date}' AS as_of_date,
    DATEADD(day, -1, CAST('{as_of_date}' AS date)) AS report_start_date,
    DATEADD(day, -1, CAST('{as_of_date}' AS date)) AS report_end_date,
    DATEFROMPARTS(YEAR(DATEADD(day, -1, CAST('{as_of_date}' AS date))), MONTH(DATEADD(day, -1, CAST('{as_of_date}' AS date))), 1) AS report_month_start,
    EOMONTH(DATEADD(day, -1, CAST('{as_of_date}' AS date))) AS report_month_end;
"""
    if time_scope == "custom_date_range":
        if not custom_start_date or not custom_end_date:
            raise ReportingError("Custom date range resolution requires explicit start and end dates.")
        return f"""
SELECT
    '{as_of_date}' AS as_of_date,
    CAST('{custom_start_date}' AS date) AS report_start_date,
    CAST('{custom_end_date}' AS date) AS report_end_date,
    DATEFROMPARTS(YEAR('{custom_end_date}'), MONTH('{custom_end_date}'), 1) AS report_month_start,
    EOMONTH('{custom_end_date}') AS report_month_end;
"""
    raise ReportingError(f"Date resolution for time scope '{time_scope}' is not implemented.")


def build_date_resolution_sql(
    as_of_date: str,
    time_scope: str,
    custom_start_date: str | None = None,
    custom_end_date: str | None = None,
) -> str:
    return _build_date_resolution_sql(as_of_date, time_scope, custom_start_date, custom_end_date)


def build_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    metrics = intent["metrics"]
    has_sales = any(catalogs.metrics[metric_id].get("source_table") == "dbo.D_GSL" for metric_id in metrics if metric_id in catalogs.metrics)
    has_kpi = any(catalogs.metrics[metric_id].get("source_table") == "dbo.STORE_KPI" for metric_id in metrics if metric_id in catalogs.metrics)
    has_current_inventory = any(catalogs.metrics[metric_id].get("source_table") == "dbo.STK" for metric_id in metrics if metric_id in catalogs.metrics)
    has_snapshot_inventory = any(catalogs.metrics[metric_id].get("source_table") == "dbo.D_STK" for metric_id in metrics if metric_id in catalogs.metrics)

    if "weekly_turnover" in metrics:
        return _build_weekly_turnover_sql(intent, catalogs, resolved_dates)
    if has_current_inventory and not has_sales and not has_kpi and not has_snapshot_inventory:
        return _build_current_inventory_sql(intent, catalogs)
    if has_snapshot_inventory and not has_sales and not has_kpi:
        return _build_snapshot_inventory_sql(intent, catalogs, resolved_dates)

    if has_sales and has_kpi:
        generic_mixed_metrics = {"sales_amount", "kpi_amount", "completion_rate"}
        legacy_mixed_metrics = {"sales_to_last_week", "kpi_to_last_week", "month_total_kpi", "month_progress_rate"}
        if any(metric_id in generic_mixed_metrics for metric_id in metrics) and not any(
            metric_id in legacy_mixed_metrics for metric_id in metrics
        ):
            return _build_generic_mixed_sql(intent, catalogs, resolved_dates)
        return _build_legacy_mixed_sql(intent, catalogs, resolved_dates)
    if has_sales:
        return _build_sales_only_sql(intent, catalogs, resolved_dates)
    if has_kpi:
        return _build_kpi_only_sql(intent, catalogs, resolved_dates)
    raise ReportingError("No executable metric source was found.")


def _dimension_projection(dimensions: list[str], catalogs: CatalogBundle, source: str) -> list[tuple[str, str]]:
    projection = []
    for dimension_id in dimensions:
        dim = catalogs.dimensions[dimension_id]
        table_alias = _dimension_table_alias(dim, source)
        if source == "kpi" and dim["category"] == "product":
            raise ReportingError(f"Dimension '{dimension_id}' is not available for KPI-only queries.")
        projection.append((f"{table_alias}.{dim['field']}", dim["label"]))
    return projection


def _dimension_table_alias(dim: dict[str, Any], source: str) -> str:
    if dim["table"] == "dbo.STORE_INFO":
        return "s"
    if source == "kpi":
        return "k"
    if source in {"inventory", "current_inventory", "turnover_inventory"}:
        return "i"
    return "g"


def _time_projection(time_grain: str, source: str) -> tuple[list[tuple[str, str]], str]:
    if source == "sales":
        date_expr = "g.FSCL_DATE"
    elif source in {"inventory", "turnover_inventory"}:
        date_expr = "i.STK_UPDATE_DATE"
    else:
        date_expr = "k.KPI_DATE"

    if time_grain == "week":
        return [
            ("d.NATURAL_WEEK_START", "自然周开始"),
            ("d.NATURAL_WEEK_END", "自然周结束"),
        ], f"INNER JOIN dbo.DIM_DATE d ON d.DATE_ID = {date_expr}"
    if time_grain == "day":
        return [(date_expr, "日期")], ""
    if time_grain == "month":
        return [(f"DATEFROMPARTS(YEAR({date_expr}), MONTH({date_expr}), 1)", "月份开始")], ""
    return [], ""


def _build_sales_only_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    if "sales_share" in intent["metrics"] or "share_within_parent" in intent["metrics"]:
        return _build_sales_share_sql(intent, catalogs, resolved_dates)

    projections = _dimension_projection(intent["dimensions"], catalogs, "sales")
    time_projections, time_join = _time_projection(intent.get("time_grain", "total"), "sales")
    projections = projections + time_projections
    metric_sql = []
    for metric_id in intent["metrics"]:
        metric = catalogs.metrics[metric_id]
        if metric.get("source_table") != "dbo.D_GSL":
            continue
        metric_sql.append(f"{metric['formula_sql']} AS [{metric['label']}]")

    select_dims = ",\n    ".join([f"{expr} AS [{label}]" for expr, label in projections])
    group_dims = ",\n        ".join([expr for expr, _ in projections])
    select_parts = [part for part in [select_dims, ",\n    ".join(metric_sql)] if part]
    order_clause = _build_order_clause(intent, catalogs)
    limit_clause = f"TOP {intent['limit']} " if intent.get("limit") else ""
    where_clause = _build_filter_sql(intent, "sales")

    join_dim_date = f"\n{time_join}" if time_join else ""

    return f"""
SELECT {limit_clause}
    {",\n    ".join(select_parts)}
FROM dbo.D_GSL g
INNER JOIN dbo.STORE_INFO s
    ON s.WAREH_ID = g.WAREH_ID
{join_dim_date}
WHERE g.FSCL_DATE >= '{resolved_dates['report_start_date']}'
  AND g.FSCL_DATE <= '{resolved_dates['report_end_date']}'
  AND {where_clause}
GROUP BY
        {group_dims if group_dims else "g.WAREH_ID"}
{order_clause};
"""


def _build_sales_share_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    projections = _dimension_projection(intent["dimensions"], catalogs, "sales")
    time_projections, time_join = _time_projection(intent.get("time_grain", "total"), "sales")
    projections = projections + time_projections
    select_dims = ",\n        ".join([f"{expr} AS [{label}]" for expr, label in projections])
    group_dims = ",\n        ".join([expr for expr, _ in projections]) or "g.WAREH_ID"
    order_clause = _build_order_clause(intent, catalogs)
    limit_clause = f"TOP {intent['limit']} " if intent.get("limit") else ""
    where_clause = _build_filter_sql(intent, "sales")

    base_select_parts = []
    if select_dims:
        base_select_parts.append(select_dims)
    base_select_parts.append("SUM(COALESCE(g.SA, 0)) AS [业绩]")

    final_select_parts = []
    if projections:
        final_select_parts.extend([f"base.[{label}]" for _, label in projections])
    if "sales_amount" in intent["metrics"]:
        final_select_parts.append("base.[业绩]")
    time_partition_labels = [label for _, label in time_projections]
    if "share_within_parent" in intent["metrics"]:
        business_partition_labels = [label for _, label in projections[: max(len(intent["dimensions"]) - 1, 0)]]
        partition_labels = business_partition_labels + time_partition_labels
        denominator = f"SUM([业绩]) OVER ({'PARTITION BY ' + ', '.join([f'base.[{label}]' for label in partition_labels])})"
        final_select_parts.append(
            f"CAST(CASE WHEN {denominator} = 0 THEN NULL ELSE base.[业绩] * 1.0 / {denominator} END AS decimal(18,4)) AS [组内销售占比]"
        )
    elif time_partition_labels:
        partition_expr = "PARTITION BY " + ", ".join([f"base.[{label}]" for label in time_partition_labels])
        denominator = f"SUM([业绩]) OVER ({partition_expr})"
        final_select_parts.append(
            f"CAST(CASE WHEN {denominator} = 0 THEN NULL ELSE base.[业绩] * 1.0 / {denominator} END AS decimal(18,4)) AS [销售占比]"
        )
    else:
        denominator = "SUM([业绩]) OVER ()"
        final_select_parts.append(
            f"CAST(CASE WHEN {denominator} = 0 THEN NULL ELSE base.[业绩] * 1.0 / {denominator} END AS decimal(18,4)) AS [销售占比]"
        )

    join_dim_date = f"\n{time_join}" if time_join else ""

    return f"""
WITH base AS (
    SELECT
        {",\n        ".join(base_select_parts)}
    FROM dbo.D_GSL g
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = g.WAREH_ID
    {join_dim_date}
    WHERE g.FSCL_DATE >= '{resolved_dates['report_start_date']}'
      AND g.FSCL_DATE <= '{resolved_dates['report_end_date']}'
      AND {where_clause}
    GROUP BY
        {group_dims}
)
SELECT {limit_clause}
    {",\n    ".join(final_select_parts)}
FROM base
{order_clause};
"""


def _build_kpi_only_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    projections = _dimension_projection(intent["dimensions"], catalogs, "kpi")
    time_projections, time_join = _time_projection(intent.get("time_grain", "total"), "kpi")
    projections = projections + time_projections
    metric_sql = []
    for metric_id in intent["metrics"]:
        metric = catalogs.metrics[metric_id]
        if metric.get("source_table") != "dbo.STORE_KPI":
            continue
        metric_sql.append(f"{metric['formula_sql']} AS [{metric['label']}]")

    select_dims = ",\n    ".join([f"{expr} AS [{label}]" for expr, label in projections])
    group_dims = ",\n        ".join([expr for expr, _ in projections])
    select_parts = [part for part in [select_dims, ",\n    ".join(metric_sql)] if part]
    order_clause = _build_order_clause(intent, catalogs)
    limit_clause = f"TOP {intent['limit']} " if intent.get("limit") else ""
    where_clause = _build_filter_sql(intent, "kpi")

    join_dim_date = f"\n{time_join}" if time_join else ""

    return f"""
SELECT {limit_clause}
    {",\n    ".join(select_parts)}
FROM dbo.STORE_KPI k
INNER JOIN dbo.STORE_INFO s
    ON s.WAREH_ID = k.WAREH_ID
{join_dim_date}
WHERE k.KPI_DATE >= '{resolved_dates['report_start_date']}'
  AND k.KPI_DATE <= '{resolved_dates['report_end_date']}'
  AND {where_clause}
GROUP BY
        {group_dims if group_dims else "k.WAREH_ID"}
{order_clause};
"""


def _build_generic_mixed_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    sales_projections = _dimension_projection(intent["dimensions"], catalogs, "sales")
    sales_time_projections, sales_time_join = _time_projection(intent.get("time_grain", "total"), "sales")
    kpi_time_projections, kpi_time_join = _time_projection(intent.get("time_grain", "total"), "kpi")
    sales_projections = sales_projections + sales_time_projections
    kpi_labels = [label for _, label in sales_projections]
    join_keys = kpi_labels

    sales_metric_parts = []
    if "sales_amount" in intent["metrics"] or "completion_rate" in intent["metrics"]:
        sales_metric_parts.append("SUM(COALESCE(g.SA, 0)) AS [业绩]")

    kpi_metric_parts = []
    if "kpi_amount" in intent["metrics"] or "completion_rate" in intent["metrics"]:
        kpi_metric_parts.append("SUM(COALESCE(k.KPI_VAL, 0)) AS [指标]")

    sales_group = ",\n        ".join([expr for expr, _ in sales_projections]) or "g.WAREH_ID"
    kpi_group_exprs = [expr for expr, _ in _dimension_projection(intent["dimensions"], catalogs, "kpi")] + [expr for expr, _ in kpi_time_projections]
    kpi_group = ",\n        ".join(kpi_group_exprs) or "k.WAREH_ID"

    sales_cte_select = [f"{expr} AS [{label}]" for expr, label in sales_projections] + sales_metric_parts
    kpi_cte_select = [f"{expr} AS [{label}]" for expr, label in (_dimension_projection(intent["dimensions"], catalogs, "kpi") + kpi_time_projections)] + kpi_metric_parts

    join_conditions = " AND ".join([f"sales.[{label}] = kpi.[{label}]" for label in join_keys]) if join_keys else "1=1"
    select_list = [f"sales.[{label}]" for label in join_keys]
    if "sales_amount" in intent["metrics"] or "completion_rate" in intent["metrics"]:
        select_list.append("sales.[业绩]")
    if "kpi_amount" in intent["metrics"] or "completion_rate" in intent["metrics"]:
        select_list.append("kpi.[指标]")
    if "completion_rate" in intent["metrics"]:
        select_list.append(
            "CAST(CASE WHEN COALESCE(kpi.[指标], 0) = 0 THEN NULL ELSE sales.[业绩] * 1.0 / kpi.[指标] END AS decimal(18,4)) AS [完成率]"
        )

    order_clause = _build_order_clause(intent, catalogs)
    limit_clause = f"TOP {intent['limit']} " if intent.get("limit") else ""
    where_clause = _build_filter_sql(intent, "sales")
    sales_join_dim_date = f"\n    {sales_time_join}" if sales_time_join else ""
    kpi_join_dim_date = f"\n    {kpi_time_join}" if kpi_time_join else ""

    return f"""
WITH sales AS (
    SELECT
        {",\n        ".join(sales_cte_select)}
    FROM dbo.D_GSL g
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = g.WAREH_ID{sales_join_dim_date}
    WHERE g.FSCL_DATE >= '{resolved_dates['report_start_date']}'
      AND g.FSCL_DATE <= '{resolved_dates['report_end_date']}'
      AND {where_clause}
    GROUP BY
        {sales_group}
),
kpi AS (
    SELECT
        {",\n        ".join(kpi_cte_select)}
    FROM dbo.STORE_KPI k
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = k.WAREH_ID{kpi_join_dim_date}
    WHERE k.KPI_DATE >= '{resolved_dates['report_start_date']}'
      AND k.KPI_DATE <= '{resolved_dates['report_end_date']}'
      AND {where_clause}
    GROUP BY
        {kpi_group}
)
SELECT {limit_clause}
    {",\n    ".join(select_list)}
FROM sales
INNER JOIN kpi
    ON {join_conditions}
{order_clause};
"""


def _build_legacy_mixed_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    projections = _dimension_projection(intent["dimensions"], catalogs, "sales")
    join_keys = [label for _, label in projections]
    select_dims = ",\n    ".join([f"sales.[{label}]" for _, label in projections])

    sales_metric_parts = []
    if "sales_to_last_week" in intent["metrics"]:
        sales_metric_parts.append("SUM(COALESCE(g.SA, 0)) AS [截至上周累计业绩]")
    if "sales_amount" in intent["metrics"]:
        sales_metric_parts.append("SUM(COALESCE(g.SA, 0)) AS [业绩]")

    kpi_metric_parts = []
    if "kpi_to_last_week" in intent["metrics"]:
        kpi_metric_parts.append(
            "SUM(CASE WHEN k.KPI_DATE >= '{month_start}' AND k.KPI_DATE <= '{report_end}' THEN k.KPI_VAL ELSE 0 END) AS [截至上周累计指标]".format(
                month_start=resolved_dates["report_month_start"],
                report_end=resolved_dates["report_end_date"],
            )
        )
    if "month_total_kpi" in intent["metrics"] or "month_progress_rate" in intent["metrics"]:
        kpi_metric_parts.append(
            "SUM(CASE WHEN k.KPI_DATE >= '{month_start}' AND k.KPI_DATE <= '{month_end}' THEN k.KPI_VAL ELSE 0 END) AS [月总指标]".format(
                month_start=resolved_dates["report_month_start"],
                month_end=resolved_dates["report_month_end"],
            )
        )

    sales_group = ",\n        ".join([expr for expr, _ in projections]) or "g.WAREH_ID"
    kpi_group = ",\n        ".join([expr.replace("g.", "s.") for expr, _ in projections]) or "k.WAREH_ID"

    join_conditions = " AND ".join([f"sales.[{label}] = kpi.[{label}]" for label in join_keys]) if join_keys else "1=1"
    select_list = [part for part in [select_dims, "sales.[截至上周累计业绩]" if "sales_to_last_week" in intent["metrics"] else "", "kpi.[截至上周累计指标]" if "kpi_to_last_week" in intent["metrics"] else "", "kpi.[月总指标]" if "month_total_kpi" in intent["metrics"] or "month_progress_rate" in intent["metrics"] else ""] if part]

    if "month_progress_rate" in intent["metrics"]:
        select_list.append(
            "CAST(CASE WHEN COALESCE(kpi.[月总指标], 0) = 0 THEN NULL ELSE sales.[截至上周累计业绩] * 1.0 / kpi.[月总指标] END AS decimal(18,4)) AS [月指标达成进度]"
        )

    order_clause = _build_order_clause(intent, catalogs)
    limit_clause = f"TOP {intent['limit']} " if intent.get("limit") else ""
    where_clause = _build_filter_sql(intent, "sales")

    return f"""
WITH sales AS (
    SELECT
        {",\n        ".join([f"{expr} AS [{label}]" for expr, label in projections] + sales_metric_parts)}
    FROM dbo.D_GSL g
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = g.WAREH_ID
    WHERE g.FSCL_DATE >= '{resolved_dates['report_month_start']}'
      AND g.FSCL_DATE <= '{resolved_dates['report_end_date']}'
      AND {where_clause}
    GROUP BY
        {sales_group}
),
kpi AS (
    SELECT
        {",\n        ".join([f"s.{catalogs.dimensions[dimension_id]['field']} AS [{catalogs.dimensions[dimension_id]['label']}]" for dimension_id in intent['dimensions']] + kpi_metric_parts)}
    FROM dbo.STORE_KPI k
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = k.WAREH_ID
    WHERE k.KPI_DATE >= '{resolved_dates['report_month_start']}'
      AND k.KPI_DATE <= '{resolved_dates['report_month_end']}'
      AND {where_clause}
    GROUP BY
        {kpi_group}
)
SELECT {limit_clause}
    {",\n    ".join(select_list)}
FROM sales
INNER JOIN kpi
    ON {join_conditions}
{order_clause};
"""


def _metric_formula_with_alias(metric: dict[str, Any], alias: str) -> str:
    formula_sql = metric.get("formula_sql", "")
    return (
        formula_sql.replace("dbo.D_GSL.", f"{alias}.")
        .replace("D_GSL.", f"{alias}.")
        .replace("dbo.STORE_KPI.", f"{alias}.")
        .replace("STORE_KPI.", f"{alias}.")
        .replace("dbo.D_STK.", f"{alias}.")
        .replace("D_STK.", f"{alias}.")
        .replace("dbo.STK.", f"{alias}.")
        .replace("STK.", f"{alias}.")
    )


def _build_group_by_clause(group_dims: list[str]) -> str:
    if not group_dims:
        return ""
    return "\nGROUP BY\n        " + ",\n        ".join(group_dims)


def _build_current_inventory_sql(intent: dict[str, Any], catalogs: CatalogBundle) -> str:
    projections = _dimension_projection(intent["dimensions"], catalogs, "current_inventory")
    metric_sql = []
    for metric_id in intent["metrics"]:
        metric = catalogs.metrics[metric_id]
        if metric.get("source_table") != "dbo.STK":
            continue
        metric_sql.append(
            f"{_metric_formula_with_alias(metric, 'i')} AS [{metric['label']}]"
        )

    select_dims = ",\n    ".join([f"{expr} AS [{label}]" for expr, label in projections])
    group_dims = [expr for expr, _ in projections]
    select_labels = [label for _, label in projections] + [catalogs.metrics[metric_id]["label"] for metric_id in intent["metrics"] if catalogs.metrics[metric_id].get("source_table") == "dbo.STK"]
    select_parts = [part for part in [select_dims, ",\n    ".join(metric_sql)] if part]
    order_clause = _build_order_clause(intent, catalogs)
    where_clause = _build_filter_sql(intent, "current_inventory")
    inner_sql = f"""    SELECT
        {",\n        ".join(select_parts)}
    FROM dbo.STK i
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = i.WAREH_ID
    WHERE {where_clause}{_build_group_by_clause(group_dims)}"""

    ranking = intent.get("ranking")
    if not ranking and intent.get("limit") and not intent.get("order_by"):
        ranking = {"field": "current_available_inventory", "direction": "desc", "limit": intent["limit"]}

    if ranking and len(projections) <= 1:
        limit_clause = f"TOP {_ranking_limit(intent)} " if _ranking_limit(intent) else ""
        return f"""
SELECT {limit_clause}
    {",\n    ".join(select_parts)}
FROM dbo.STK i
INNER JOIN dbo.STORE_INFO s
    ON s.WAREH_ID = i.WAREH_ID
WHERE {where_clause}{_build_group_by_clause(group_dims)}
{order_clause};
"""

    return _build_ranking_wrapper(inner_sql, "base", select_labels, ranking, catalogs, order_clause)


def _build_snapshot_inventory_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    projections = _dimension_projection(intent["dimensions"], catalogs, "inventory")
    metric_sql = []
    for metric_id in intent["metrics"]:
        metric = catalogs.metrics[metric_id]
        if metric.get("source_table") != "dbo.D_STK":
            continue
        metric_sql.append(
            f"{_metric_formula_with_alias(metric, 'i')} AS [{metric['label']}]"
        )

    select_dims = ",\n    ".join([f"{expr} AS [{label}]" for expr, label in projections])
    group_dims = [expr for expr, _ in projections]
    select_labels = [label for _, label in projections] + [catalogs.metrics[metric_id]["label"] for metric_id in intent["metrics"] if catalogs.metrics[metric_id].get("source_table") == "dbo.D_STK"]
    select_parts = [part for part in [select_dims, ",\n    ".join(metric_sql)] if part]
    order_clause = _build_order_clause(intent, catalogs)
    where_clause = _build_filter_sql(intent, "inventory")
    snapshot_date = resolved_dates["report_end_date"]
    inner_sql = f"""    SELECT
        {",\n        ".join(select_parts)}
    FROM dbo.D_STK i
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = i.WAREH_ID
    WHERE i.STK_UPDATE_DATE = '{snapshot_date}'
      AND {where_clause}{_build_group_by_clause(group_dims)}"""

    ranking = intent.get("ranking")
    if not ranking and intent.get("limit") and not intent.get("order_by"):
        ranking = {"field": "available_inventory", "direction": "desc", "limit": intent["limit"]}

    if ranking and len(projections) <= 1:
        limit_clause = f"TOP {_ranking_limit(intent)} " if _ranking_limit(intent) else ""
        return f"""
SELECT {limit_clause}
    {",\n    ".join(select_parts)}
FROM dbo.D_STK i
INNER JOIN dbo.STORE_INFO s
    ON s.WAREH_ID = i.WAREH_ID
WHERE i.STK_UPDATE_DATE = '{snapshot_date}'
  AND {where_clause}{_build_group_by_clause(group_dims)}
{order_clause};
"""

    return _build_ranking_wrapper(inner_sql, "base", select_labels, ranking, catalogs, order_clause)


def _build_weekly_turnover_sql(intent: dict[str, Any], catalogs: CatalogBundle, resolved_dates: dict[str, str]) -> str:
    sales_projections = _dimension_projection(intent["dimensions"], catalogs, "sales")
    inventory_projections = _dimension_projection(intent["dimensions"], catalogs, "turnover_inventory")
    join_keys = [label for _, label in sales_projections]
    sales_group = [expr for expr, _ in sales_projections]
    inventory_group = [expr for expr, _ in inventory_projections]
    join_conditions = " AND ".join([f"sales.[{label}] = inventory.[{label}]" for label in join_keys]) if join_keys else "1=1"
    where_clause = _build_filter_sql(intent, "sales")
    order_clause = _build_order_clause(intent, catalogs)
    week_end_date = resolved_dates["report_end_date"]

    select_list = [f"sales.[{label}]" for label in join_keys]
    if "sales_qty" in intent["metrics"] or "weekly_turnover" in intent["metrics"]:
        select_list.append("sales.[销量]")
    if "ending_available_inventory" in intent["metrics"] or "weekly_turnover" in intent["metrics"]:
        select_list.append("inventory.[期末可用库存]")
    if "weekly_turnover" in intent["metrics"]:
        select_list.append(
            "CAST(CASE WHEN COALESCE(sales.[销量], 0) = 0 THEN NULL ELSE inventory.[期末可用库存] * 1.0 / sales.[销量] END AS decimal(18,4)) AS [周转]"
        )

    sales_select = [f"{expr} AS [{label}]" for expr, label in sales_projections]
    sales_select.append("SUM(COALESCE(g.SQTY, 0)) AS [销量]")
    inventory_select = [f"{expr} AS [{label}]" for expr, label in inventory_projections]
    inventory_select.append("SUM(COALESCE(i.STK_QTY_CMTD, 0)) AS [期末可用库存]")

    ranking = intent.get("ranking")
    joined_labels = join_keys + ["销量", "期末可用库存", "周转"]
    joined_select = [f"sales.[{label}]" for label in join_keys]
    joined_select.append("sales.[销量]")
    joined_select.append("inventory.[期末可用库存]")
    joined_select.append(
        "CAST(CASE WHEN COALESCE(sales.[销量], 0) = 0 THEN NULL ELSE inventory.[期末可用库存] * 1.0 / sales.[销量] END AS decimal(18,4)) AS [周转]"
    )

    if ranking:
        ranking_label = catalogs.metrics.get(ranking["field"], {}).get("label", ranking["field"])
        ranking_direction = ranking.get("direction", "desc").upper()
        partition_labels = join_keys[:-1] if len(join_keys) > 1 else []
        partition_sql = (
            "PARTITION BY " + ", ".join([f"joined.[{label}]" for label in partition_labels]) + " "
            if partition_labels
            else ""
        )
        return f"""
IF NOT EXISTS (
    SELECT 1
    FROM dbo.D_STK i
    WHERE i.STK_UPDATE_DATE = '{week_end_date}'
)
    THROW 50001, 'Missing week-end inventory snapshot for {week_end_date}.', 1;

WITH sales AS (
    SELECT
        {",\n        ".join(sales_select)}
    FROM dbo.D_GSL g
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = g.WAREH_ID
    WHERE g.FSCL_DATE >= '{resolved_dates['report_start_date']}'
      AND g.FSCL_DATE <= '{resolved_dates['report_end_date']}'
      AND {where_clause}
    GROUP BY
        {",\n        ".join(sales_group) if sales_group else "g.WAREH_ID"}
),
inventory AS (
    SELECT
        {",\n        ".join(inventory_select)}
    FROM dbo.D_STK i
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = i.WAREH_ID
    WHERE i.STK_UPDATE_DATE = '{week_end_date}'
      AND {where_clause}
    GROUP BY
        {",\n        ".join(inventory_group) if inventory_group else "i.WAREH_ID"}
),
joined AS (
    SELECT
        {",\n        ".join(joined_select)}
    FROM sales
    INNER JOIN inventory
        ON {join_conditions}
),
ranked AS (
    SELECT
        {",\n        ".join([f"joined.[{label}]" for label in joined_labels])},
        ROW_NUMBER() OVER ({partition_sql}ORDER BY joined.[{ranking_label}] {ranking_direction}) AS [_rank]
    FROM joined
)
SELECT
    {",\n    ".join([f"ranked.[{label}]" for label in joined_labels])}
FROM ranked
WHERE ranked.[_rank] <= {ranking.get("limit", intent.get("limit"))}
{order_clause};
"""

    limit_clause = f"TOP {intent['limit']} " if intent.get("limit") else ""
    return f"""
IF NOT EXISTS (
    SELECT 1
    FROM dbo.D_STK i
    WHERE i.STK_UPDATE_DATE = '{week_end_date}'
)
    THROW 50001, 'Missing week-end inventory snapshot for {week_end_date}.', 1;

WITH sales AS (
    SELECT
        {",\n        ".join(sales_select)}
    FROM dbo.D_GSL g
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = g.WAREH_ID
    WHERE g.FSCL_DATE >= '{resolved_dates['report_start_date']}'
      AND g.FSCL_DATE <= '{resolved_dates['report_end_date']}'
      AND {where_clause}
    GROUP BY
        {",\n        ".join(sales_group) if sales_group else "g.WAREH_ID"}
),
inventory AS (
    SELECT
        {",\n        ".join(inventory_select)}
    FROM dbo.D_STK i
    INNER JOIN dbo.STORE_INFO s
        ON s.WAREH_ID = i.WAREH_ID
    WHERE i.STK_UPDATE_DATE = '{week_end_date}'
      AND {where_clause}
    GROUP BY
        {",\n        ".join(inventory_group) if inventory_group else "i.WAREH_ID"}
)
SELECT {limit_clause}
    {",\n    ".join(select_list)}
FROM sales
INNER JOIN inventory
    ON {join_conditions}
{order_clause};
"""


def _format_sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        escaped = value.replace("'", "''")
        return f"N'{escaped}'"
    return str(value)


def _filter_field_sql(field: str, source: str) -> str:
    if "." not in field:
        return field
    table_name, column_name = field.split(".", 1)
    table_aliases = {
        "STORE_INFO": "s",
        "D_GSL": "g",
        "STORE_KPI": "k",
        "D_STK": "i",
        "STK": "i",
    }
    alias = table_aliases.get(table_name, table_name)
    return f"{alias}.{column_name}"


def _build_filter_sql(intent: dict[str, Any], source: str) -> str:
    filter_defs = intent.get("filters") or [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}]
    clauses = []
    for filter_def in filter_defs:
        field_sql = _filter_field_sql(filter_def["field"], source)
        value_sql = _format_sql_literal(filter_def["value"])
        clauses.append(f"{field_sql} {filter_def['op']} {value_sql}")
    return " AND ".join(clauses)


def _ranking_limit(intent: dict[str, Any]) -> int | None:
    ranking = intent.get("ranking")
    if ranking and ranking.get("limit"):
        return ranking["limit"]
    return intent.get("limit")


def _build_ranking_wrapper(
    inner_sql: str,
    base_name: str,
    selected_labels: list[str],
    ranking: dict[str, Any] | None,
    catalogs: CatalogBundle,
    order_clause: str,
) -> str:
    if not ranking:
        return f"""
WITH {base_name} AS (
{inner_sql}
)
SELECT
    {",\n    ".join([f"{base_name}.[{label}]" for label in selected_labels])}
FROM {base_name}
{order_clause};
"""

    ranking_label = catalogs.metrics.get(ranking["field"], {}).get("label", ranking["field"])
    ranking_direction = ranking.get("direction", "desc").upper()
    ranking_limit = ranking.get("limit")
    partition_labels = selected_labels[:-1] if len(selected_labels) > 1 else []
    partition_sql = (
        "PARTITION BY " + ", ".join([f"{base_name}.[{label}]" for label in partition_labels]) + " "
        if partition_labels
        else ""
    )
    ranked_select = ",\n        ".join(
        [f"{base_name}.[{label}]" for label in selected_labels]
        + [
            f"ROW_NUMBER() OVER ({partition_sql}ORDER BY {base_name}.[{ranking_label}] {ranking_direction}) AS [_rank]"
        ]
    )
    return f"""
WITH {base_name} AS (
{inner_sql}
),
ranked AS (
    SELECT
        {ranked_select}
    FROM {base_name}
)
SELECT
    {",\n    ".join([f"ranked.[{label}]" for label in selected_labels])}
FROM ranked
WHERE ranked.[_rank] <= {ranking_limit}
{order_clause};
"""


def _build_order_clause(intent: dict[str, Any], catalogs: CatalogBundle) -> str:
    if not intent.get("order_by"):
        return ""
    clauses = []
    for item in intent["order_by"]:
        field = item["field"]
        direction = item.get("direction", "asc").upper()
        label = catalogs.metrics.get(field, {}).get("label", field)
        clauses.append(f"[{label}] {direction}")
    return f"\nORDER BY {', '.join(clauses)}"


def render_markdown_report(
    title: str,
    scope_lines: list[str],
    rows: list[dict[str, Any]],
    summary_lines: list[str],
) -> str:
    parts = [f"**{title}**", "", "Scope:"]
    parts.extend([f"- {line}" for line in scope_lines])
    parts.append("")

    if rows:
        headers = list(rows[0].keys())
        parts.append("| " + " | ".join(headers) + " |")
        parts.append("|" + "|".join(["---:" if _is_numeric_column(rows, header) else "---" for header in headers]) + "|")
        for row in rows:
            parts.append("| " + " | ".join(_format_value(header, row.get(header)) for header in headers) + " |")
    else:
        parts.append("_No rows returned._")

    if summary_lines:
        parts.append("")
        parts.append("Summary:")
        parts.extend([f"- {line}" for line in summary_lines])

    return "\n".join(parts)


def build_scope_lines(
    intent: dict[str, Any],
    resolved_dates: dict[str, Any],
    language: str = "zh",
) -> list[str]:
    scope_lines: list[str] = []

    store_scope = "现有门店" if language == "zh" else "current stores"
    report_start = resolved_dates.get("report_start_date")
    report_end = resolved_dates.get("report_end_date")
    prev_week_start = resolved_dates.get("prev_week_start")
    prev_week_end = resolved_dates.get("prev_week_end")

    if language == "zh":
        scope_lines.append(f"店铺范围：{store_scope}")
        if report_start and report_end:
            scope_lines.append(f"日期范围：{report_start} 至 {report_end}")
        if intent.get("time_scope") == "month_to_last_completed_week" and prev_week_start and prev_week_end:
            scope_lines.append(f"上周范围：{prev_week_start} 至 {prev_week_end}")
        if "month_progress_rate" in intent.get("metrics", []):
            scope_lines.append("指标口径：月进度达成率 = 截至上周累计业绩 / 月总指标")
        if "share_within_parent" in intent.get("metrics", []):
            scope_lines.append("指标口径：组内销售占比 = 当前分组业绩 / 父级分组总业绩")
    else:
        scope_lines.append(f"store scope: {store_scope}")
        if report_start and report_end:
            scope_lines.append(f"date range: {report_start} to {report_end}")
        if intent.get("time_scope") == "month_to_last_completed_week" and prev_week_start and prev_week_end:
            scope_lines.append(f"last completed week: {prev_week_start} to {prev_week_end}")
        if "month_progress_rate" in intent.get("metrics", []):
            scope_lines.append("metric rule: sales through last week / full month KPI")
        if "share_within_parent" in intent.get("metrics", []):
            scope_lines.append("metric rule: group share = current segment sales / parent-group sales")

    return scope_lines


def _is_numeric_column(rows: list[dict[str, Any]], header: str) -> bool:
    for row in rows:
        value = row.get(header)
        if value is not None:
            return isinstance(value, (int, float))
    return False


def _format_value(header: str, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if "rate" in header.lower() or "达成" in header or "占比" in header:
            return f"{value * 100:.2f}%"
        return f"{value:.2f}"
    return str(value)


def build_title(intent: dict[str, Any], catalogs: CatalogBundle) -> str:
    metric_labels = [catalogs.metrics[metric_id]["label"] for metric_id in intent["metrics"] if metric_id in catalogs.metrics]
    dimension_labels = [catalogs.dimensions[dimension_id]["label"] for dimension_id in intent["dimensions"] if dimension_id in catalogs.dimensions]
    if dimension_labels:
        return f"{' / '.join(dimension_labels)} {' + '.join(metric_labels)}"
    return " + ".join(metric_labels)


def summarize_rows(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return ["No matching rows were returned."]
    return [f"Returned {len(rows)} rows."]


def build_request_plan(
    request: str,
    as_of_date: str,
    catalog_dir: Path,
    agent_semantic_plan: dict[str, Any] | None = None,
    semantic_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    catalogs = load_catalogs(catalog_dir)
    resolved_as_of_date, warnings = resolve_as_of_date(explicit_as_of_date=as_of_date)
    resolved_semantic_plan = _resolve_agent_semantic_plan(agent_semantic_plan, semantic_plan)
    intent = parse_request(
        request,
        catalogs,
        resolved_as_of_date,
        agent_semantic_plan=resolved_semantic_plan,
    )
    validate_intent(intent, catalogs)
    return {
        "intent": intent,
        "semantic_source": "agent" if resolved_semantic_plan is not None else "rules_fallback",
        "date_resolution_sql": build_date_resolution_sql(
            resolved_as_of_date,
            intent["time_scope"],
            intent.get("custom_start_date"),
            intent.get("custom_end_date"),
        ),
        "resolved_as_of_date": resolved_as_of_date,
        "warnings": warnings,
        "note": "Execute the generated SQL through the MSSQL MCP read tool. Do not use local DB drivers as the primary path.",
    }


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parse and validate semi-open reporting queries for MCP-based execution.")
    parser.add_argument("--request", required=True, help="Natural-language report request")
    parser.add_argument("--as-of-date", help="Explicit as-of date in YYYY-MM-DD format")
    parser.add_argument("--context-current-date", help="Execution-context current date in YYYY-MM-DD format")
    parser.add_argument("--db-current-date", help="Database current date in YYYY-MM-DD format")
    parser.add_argument("--agent-semantic-plan", help="Structured semantic plan produced by the current agent in JSON or YAML text")
    parser.add_argument("--agent-semantic-plan-file", help="Path to a JSON or YAML agent semantic plan file")
    parser.add_argument("--semantic-plan", help=argparse.SUPPRESS)
    parser.add_argument("--semantic-plan-file", help=argparse.SUPPRESS)
    parser.add_argument("--catalog-dir", default=str(Path(__file__).resolve().parents[1] / "references" / "catalog"))
    args = parser.parse_args(argv)

    resolved_as_of_date, warnings = resolve_as_of_date(
        explicit_as_of_date=args.as_of_date,
        context_current_date=args.context_current_date,
        db_current_date=args.db_current_date,
    )
    semantic_plan = _load_semantic_plan(
        args.agent_semantic_plan or args.semantic_plan,
        args.agent_semantic_plan_file or args.semantic_plan_file,
    )
    plan = build_request_plan(
        args.request,
        resolved_as_of_date,
        Path(args.catalog_dir),
        agent_semantic_plan=semantic_plan,
    )
    if warnings:
        plan["warnings"] = warnings
    print(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
