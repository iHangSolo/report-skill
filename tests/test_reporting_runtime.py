import sys
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "reporting-agent" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from reporting_runtime import (  # type: ignore
    ReportingError,
    build_date_resolution_sql,
    build_request_plan,
    build_sql,
    build_scope_lines,
    load_catalogs,
    parse_request,
    render_markdown_report,
    resolve_as_of_date,
    validate_intent,
)


class ReportingRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.catalogs = load_catalogs(
            root / "skills" / "reporting-agent" / "references" / "catalog"
        )

    def test_parse_store_progress_request(self):
        intent = parse_request(
            "看截至上周各区经按门店的月指标达成进度，按达成率倒序",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(
            intent["metrics"],
            ["sales_to_last_week", "month_total_kpi", "month_progress_rate"],
        )
        self.assertEqual(intent["dimensions"], ["region_manager", "store"])
        self.assertEqual(intent["time_scope"], "month_to_last_completed_week")
        self.assertEqual(intent["order_by"][0]["field"], "month_progress_rate")
        self.assertEqual(intent["order_by"][0]["direction"], "desc")
        self.assertIn(
            {"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"},
            intent["filters"],
        )

    def test_parse_request_prefers_agent_semantic_plan(self):
        agent_semantic_plan = {
            "schema_version": 1,
            "metrics": ["month_progress_rate"],
            "dimensions": ["region_manager", "store"],
            "time_scope": "month_to_last_completed_week",
            "time_grain": "total",
            "presentation": {
                "split_by": "region_manager",
                "table_per_group": True,
                "show_columns": [
                    "region_manager",
                    "store",
                    "sales_to_last_week",
                    "month_total_kpi",
                    "month_progress_rate",
                ],
            },
        }

        intent = parse_request(
            "本月截至上周末的。各区经各店铺的业绩指标达成情况。按区经展示，一个区经一个表，达成",
            self.catalogs,
            "2026-03-17",
            agent_semantic_plan=agent_semantic_plan,
        )

        self.assertEqual(
            intent["metrics"],
            ["sales_to_last_week", "month_total_kpi", "month_progress_rate"],
        )
        self.assertEqual(intent["dimensions"], ["region_manager", "store"])
        self.assertEqual(intent["time_scope"], "month_to_last_completed_week")
        self.assertEqual(
            intent["presentation"],
            {
                "split_by": "region_manager",
                "table_per_group": True,
                "show_columns": [
                    "region_manager",
                    "store",
                    "sales_to_last_week",
                    "month_total_kpi",
                    "month_progress_rate",
                ],
            },
        )

    def test_build_request_plan_marks_agent_semantic_source(self):
        root = Path(__file__).resolve().parents[1]
        agent_semantic_plan = {
            "schema_version": 1,
            "metrics": ["month_progress_rate"],
            "dimensions": ["region_manager", "store"],
            "time_scope": "month_to_last_completed_week",
            "time_grain": "total",
            "presentation": {
                "split_by": "region_manager",
                "table_per_group": True,
                "show_columns": [
                    "region_manager",
                    "store",
                    "sales_to_last_week",
                    "month_total_kpi",
                    "month_progress_rate",
                ],
            },
        }

        plan = build_request_plan(
            "本月截至上周末的。各区经各店铺的业绩指标达成情况。按区经展示，一个区经一个表，达成",
            "2026-03-17",
            root / "skills" / "reporting-agent" / "references" / "catalog",
            agent_semantic_plan=agent_semantic_plan,
        )

        self.assertEqual(plan["semantic_source"], "agent")
        self.assertEqual(plan["intent"]["presentation"]["split_by"], "region_manager")
        self.assertTrue(plan["intent"]["presentation"]["table_per_group"])
        self.assertEqual(
            plan["intent"]["presentation"]["show_columns"],
            [
                "region_manager",
                "store",
                "sales_to_last_week",
                "month_total_kpi",
                "month_progress_rate",
            ],
        )

    def test_parse_request_rejects_agent_semantic_plan_without_schema_version(self):
        with self.assertRaises(ReportingError) as ctx:
            parse_request(
                "本月截至上周末的。各区经各店铺的业绩指标达成情况。按区经展示，一个区经一个表，达成",
                self.catalogs,
                "2026-03-17",
                agent_semantic_plan={
                    "metrics": ["month_progress_rate"],
                    "dimensions": ["region_manager", "store"],
                    "time_scope": "month_to_last_completed_week",
                    "time_grain": "total",
                },
            )

        self.assertIn("schema_version", str(ctx.exception))

    def test_build_request_plan_marks_rules_fallback_semantic_source(self):
        root = Path(__file__).resolve().parents[1]

        plan = build_request_plan(
            "看上周各品类销售占比，按占比倒序，显示前10",
            "2026-03-17",
            root / "skills" / "reporting-agent" / "references" / "catalog",
        )

        self.assertEqual(plan["semantic_source"], "rules_fallback")

    def test_parse_semantic_month_progress_request(self):
        intent = parse_request(
            "我要查询各区经的店铺，截至上周末的月进度达成情况。低于38%是问题店铺，高于48%是优秀店铺，一个区级一个表",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(
            intent["metrics"],
            ["sales_to_last_week", "month_total_kpi", "month_progress_rate"],
        )
        self.assertEqual(intent["dimensions"], ["region_manager", "store"])
        self.assertEqual(intent["time_scope"], "month_to_last_completed_week")

    def test_validate_rejects_product_dimension_for_progress_metric(self):
        intent = {
            "metrics": ["month_progress_rate"],
            "dimensions": ["prod_cat2"],
            "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
            "time_scope": "month_to_last_completed_week",
            "as_of_date": "2026-03-17",
            "order_by": [],
            "limit": None,
        }

        with self.assertRaises(ReportingError) as ctx:
            validate_intent(intent, self.catalogs)

        self.assertIn("month_progress_rate", str(ctx.exception))
        self.assertIn("prod_cat2", str(ctx.exception))

    def test_render_markdown_report(self):
        markdown = render_markdown_report(
            title="Current Store Month Progress Through Last Completed Week",
            scope_lines=[
                "store scope: current stores",
                "date range: 2026-03-01 to 2026-03-15",
            ],
            rows=[
                {
                    "Region Manager": "Li Hongrong",
                    "Store": "Chengdu Shanshan",
                    "Sales Through Last Week": 20068.64,
                    "Month Total KPI": 21000,
                    "Month Progress Rate": 0.9556,
                }
            ],
            summary_lines=["Chengdu Shanshan currently has the highest progress rate."],
        )

        self.assertIn("**Current Store Month Progress Through Last Completed Week**", markdown)
        self.assertIn("| Region Manager | Store | Sales Through Last Week | Month Total KPI | Month Progress Rate |", markdown)
        self.assertIn("95.56%", markdown)
        self.assertIn("Chengdu Shanshan currently has the highest progress rate.", markdown)

    def test_build_scope_lines_uses_report_end_date_not_prev_week_start(self):
        scope_lines = build_scope_lines(
            intent={
                "metrics": ["sales_to_last_week", "month_total_kpi", "month_progress_rate"],
                "time_scope": "month_to_last_completed_week",
            },
            resolved_dates={
                "report_start_date": "2026-03-01",
                "report_end_date": "2026-03-15",
                "prev_week_start": "2026-03-09",
                "prev_week_end": "2026-03-15",
            },
            language="zh",
        )

        self.assertIn("日期范围：2026-03-01 至 2026-03-15", scope_lines)
        self.assertIn("上周范围：2026-03-09 至 2026-03-15", scope_lines)
        self.assertNotIn("日期范围：2026-03-01 至 2026-03-09", scope_lines)

    def test_parse_sales_share_request(self):
        intent = parse_request(
            "看上周各品类销售占比，按占比倒序，显示前10",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount", "sales_share"])
        self.assertEqual(intent["dimensions"], ["prod_cat2"])
        self.assertEqual(intent["time_scope"], "last_natural_week")
        self.assertEqual(intent["order_by"][0]["field"], "sales_share")
        self.assertEqual(intent["order_by"][0]["direction"], "desc")
        self.assertEqual(intent["limit"], 10)

    def test_parse_share_within_parent_request(self):
        intent = parse_request(
            "看上周各地理区域按波段的业绩占比，波段横向，地理区域纵向",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount", "share_within_parent"])
        self.assertEqual(intent["dimensions"], ["geographic_area", "prod_wave"])
        self.assertEqual(intent["time_scope"], "last_natural_week")

    def test_parse_last_weekend_request_as_natural_week(self):
        intent = parse_request(
            "看上周末各品类业绩",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount"])
        self.assertEqual(intent["dimensions"], ["prod_cat2"])
        self.assertEqual(intent["time_scope"], "last_natural_week")

    def test_parse_through_last_weekend_request_as_month_to_last_completed_week(self):
        intent = parse_request(
            "截至上周末各区经按门店的月进度达成情况",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(
            intent["metrics"],
            ["sales_to_last_week", "month_total_kpi", "month_progress_rate"],
        )
        self.assertEqual(intent["time_scope"], "month_to_last_completed_week")

    def test_build_sales_share_sql_uses_scope_total_denominator(self):
        intent = {
            "metrics": ["sales_amount", "sales_share"],
            "dimensions": ["prod_cat2"],
            "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
            "time_scope": "last_natural_week",
            "as_of_date": "2026-03-17",
            "order_by": [{"field": "sales_share", "direction": "desc"}],
            "limit": 10,
        }

        sql = build_sql(
            intent,
            self.catalogs,
            {
                "report_start_date": "2026-03-09",
                "report_end_date": "2026-03-15",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("AS [销售占比]", sql)
        self.assertIn("SUM([业绩]) OVER ()", sql)
        self.assertIn("ORDER BY [销售占比] DESC", sql)

    def test_build_share_within_parent_sql_uses_parent_partition(self):
        intent = {
            "metrics": ["sales_amount", "share_within_parent"],
            "dimensions": ["geographic_area", "prod_wave"],
            "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
            "time_scope": "last_natural_week",
            "time_grain": "total",
            "as_of_date": "2026-03-17",
            "order_by": [],
            "limit": None,
        }

        sql = build_sql(
            intent,
            self.catalogs,
            {
                "report_start_date": "2026-03-09",
                "report_end_date": "2026-03-15",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("AS [组内销售占比]", sql)
        self.assertIn("PARTITION BY base.[地理区域]", sql)
        self.assertNotIn("SUM([业绩]) OVER ()", sql)

    def test_parse_wave_dimension_request(self):
        intent = parse_request(
            "看上周各波段业绩，按业绩倒序",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount"])
        self.assertEqual(intent["dimensions"], ["prod_wave"])
        self.assertEqual(intent["time_scope"], "last_natural_week")
        self.assertEqual(intent["order_by"][0]["field"], "sales_amount")

    def test_parse_current_inventory_request(self):
        intent = parse_request(
            "看某个款在某区域的当前库存",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["current_available_inventory"])
        self.assertEqual(intent["time_scope"], "current_snapshot")

    def test_parse_single_day_inventory_request(self):
        intent = parse_request(
            "查询2025年3月8日各款号可用库存",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["available_inventory"])
        self.assertEqual(intent["dimensions"], ["prod_no"])
        self.assertEqual(intent["time_scope"], "custom_date_range")
        self.assertEqual(intent["custom_start_date"], "2025-03-08")
        self.assertEqual(intent["custom_end_date"], "2025-03-08")

    def test_parse_weekly_turnover_request(self):
        intent = parse_request(
            "看上周各地理区域TOP10款周转，按周转倒序",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(
            intent["metrics"],
            ["sales_qty", "ending_available_inventory", "weekly_turnover"],
        )
        self.assertEqual(intent["dimensions"], ["geographic_area", "prod_no"])
        self.assertEqual(intent["time_scope"], "last_natural_week")
        self.assertEqual(intent["order_by"][0]["field"], "weekly_turnover")

    def test_parse_top_turnover_request_defaults_top_to_sales_qty(self):
        intent = parse_request(
            "上周浙江江苏安徽这个地理区的TOP10款的周转数是多少",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(
            intent["metrics"],
            ["sales_qty", "ending_available_inventory", "weekly_turnover"],
        )
        self.assertEqual(intent["dimensions"], ["prod_no"])
        self.assertEqual(intent["time_scope"], "last_natural_week")
        self.assertEqual(intent["limit"], 10)
        self.assertEqual(intent["ranking"]["field"], "sales_qty")
        self.assertEqual(intent["ranking"]["direction"], "desc")
        self.assertEqual(intent["ranking"]["limit"], 10)
        self.assertEqual(intent["order_by"][0]["field"], "sales_qty")
        self.assertEqual(intent["order_by"][0]["direction"], "desc")
        self.assertIn(
            {"field": "STORE_INFO.BUDGET_AREA", "op": "=", "value": "浙江江苏安徽"},
            intent["filters"],
        )

    def test_parse_inventory_top_request_orders_by_inventory(self):
        intent = parse_request(
            "看各地理区域库存TOP10款的当前库存",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["current_available_inventory"])
        self.assertEqual(intent["dimensions"], ["geographic_area", "prod_no"])
        self.assertEqual(intent["time_scope"], "current_snapshot")
        self.assertEqual(intent["limit"], 10)
        self.assertEqual(intent["ranking"]["field"], "current_available_inventory")
        self.assertEqual(intent["ranking"]["direction"], "desc")
        self.assertEqual(intent["order_by"][0]["field"], "current_available_inventory")
        self.assertEqual(intent["order_by"][0]["direction"], "desc")

    def test_parse_inventory_top_turnover_request_orders_by_ending_inventory(self):
        intent = parse_request(
            "上周浙江江苏安徽这个地理区的库存TOP10款的周转数是多少？",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(
            intent["metrics"],
            ["sales_qty", "ending_available_inventory", "weekly_turnover"],
        )
        self.assertEqual(intent["dimensions"], ["prod_no"])
        self.assertEqual(intent["time_scope"], "last_natural_week")
        self.assertEqual(intent["limit"], 10)
        self.assertEqual(intent["ranking"]["field"], "ending_available_inventory")
        self.assertEqual(intent["order_by"][0]["field"], "ending_available_inventory")
        self.assertIn(
            {"field": "STORE_INFO.BUDGET_AREA", "op": "=", "value": "浙江江苏安徽"},
            intent["filters"],
        )

    def test_parse_specific_area_inventory_request_adds_area_filter(self):
        intent = parse_request(
            "查询2025年3月8日浙江江苏安徽这个地理区各款号可用库存，显示前10",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["available_inventory"])
        self.assertEqual(intent["dimensions"], ["prod_no"])
        self.assertEqual(intent["time_scope"], "custom_date_range")
        self.assertEqual(intent["custom_start_date"], "2025-03-08")
        self.assertEqual(intent["custom_end_date"], "2025-03-08")
        self.assertEqual(intent["ranking"]["field"], "available_inventory")
        self.assertEqual(intent["limit"], 10)
        self.assertIn(
            {"field": "STORE_INFO.BUDGET_AREA", "op": "=", "value": "浙江江苏安徽"},
            intent["filters"],
        )

    def test_parse_order_by_turnover_does_not_force_week_grain(self):
        intent = parse_request(
            "看上周各地理区域按品类的周转，按周转倒序",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_qty", "ending_available_inventory", "weekly_turnover"])
        self.assertEqual(intent["dimensions"], ["geographic_area", "prod_cat2"])
        self.assertEqual(intent["time_scope"], "last_natural_week")
        self.assertEqual(intent["time_grain"], "total")
        self.assertEqual(intent["order_by"][0]["field"], "weekly_turnover")

    def test_build_current_inventory_sql_uses_stk_table(self):
        sql = build_sql(
            {
                "metrics": ["current_available_inventory"],
                "dimensions": ["prod_no"],
                "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
                "time_scope": "current_snapshot",
                "time_grain": "total",
                "as_of_date": "2026-03-17",
                "order_by": [],
                "limit": None,
            },
            self.catalogs,
            {
                "report_start_date": "2026-03-17",
                "report_end_date": "2026-03-17",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("FROM dbo.STK i", sql)
        self.assertIn("SUM(COALESCE(i.STK_QTY_CMTD, 0)) AS [当前可用库存]", sql)
        self.assertIn("i.PROD_NO AS [款号]", sql)

    def test_build_single_day_inventory_sql_uses_d_stk_snapshot(self):
        sql = build_sql(
            {
                "metrics": ["available_inventory"],
                "dimensions": ["prod_no"],
                "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
                "time_scope": "custom_date_range",
                "time_grain": "total",
                "as_of_date": "2026-03-17",
                "custom_start_date": "2025-03-08",
                "custom_end_date": "2025-03-08",
                "order_by": [],
                "limit": None,
            },
            self.catalogs,
            {
                "report_start_date": "2025-03-08",
                "report_end_date": "2025-03-08",
                "report_month_start": "2025-03-01",
                "report_month_end": "2025-03-31",
            },
        )

        self.assertIn("FROM dbo.D_STK i", sql)
        self.assertIn("i.STK_UPDATE_DATE = '2025-03-08'", sql)
        self.assertIn("SUM(COALESCE(i.STK_QTY_CMTD, 0)) AS [可用库存]", sql)

    def test_build_weekly_turnover_sql_uses_sales_qty_and_week_end_inventory(self):
        sql = build_sql(
            {
                "metrics": ["sales_qty", "ending_available_inventory", "weekly_turnover"],
                "dimensions": ["geographic_area", "prod_no"],
                "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
                "time_scope": "last_natural_week",
                "time_grain": "total",
                "as_of_date": "2026-03-17",
                "order_by": [{"field": "weekly_turnover", "direction": "desc"}],
                "limit": 10,
            },
            self.catalogs,
            {
                "report_start_date": "2026-03-09",
                "report_end_date": "2026-03-15",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("SUM(COALESCE(g.SQTY, 0)) AS [销量]", sql)
        self.assertIn("SUM(COALESCE(i.STK_QTY_CMTD, 0)) AS [期末可用库存]", sql)
        self.assertIn("i.STK_UPDATE_DATE = '2026-03-15'", sql)
        self.assertIn("AS [周转]", sql)
        self.assertIn("inventory.[期末可用库存] * 1.0 / sales.[销量]", sql)
        self.assertIn("ORDER BY [周转] DESC", sql)

    def test_build_top_turnover_sql_defaults_to_sales_qty_order(self):
        sql = build_sql(
            {
                "metrics": ["sales_qty", "ending_available_inventory", "weekly_turnover"],
                "dimensions": ["prod_no"],
                "filters": [
                    {"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"},
                    {"field": "STORE_INFO.BUDGET_AREA", "op": "=", "value": "浙江江苏安徽"},
                ],
                "time_scope": "last_natural_week",
                "time_grain": "total",
                "as_of_date": "2026-03-17",
                "order_by": [{"field": "sales_qty", "direction": "desc"}],
                "limit": 10,
                "ranking": {"field": "sales_qty", "direction": "desc", "limit": 10},
            },
            self.catalogs,
            {
                "report_start_date": "2026-03-09",
                "report_end_date": "2026-03-15",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("WHERE ranked.[_rank] <= 10", sql)
        self.assertIn("ORDER BY [销量] DESC", sql)
        self.assertIn("inventory.[期末可用库存] * 1.0 / sales.[销量]", sql)
        self.assertIn("s.BUDGET_AREA = N'浙江江苏安徽'", sql)

    def test_build_grouped_top_turnover_sql_partitions_by_parent_dimension(self):
        sql = build_sql(
            {
                "metrics": ["sales_qty", "ending_available_inventory", "weekly_turnover"],
                "dimensions": ["geographic_area", "prod_no"],
                "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
                "time_scope": "last_natural_week",
                "time_grain": "total",
                "as_of_date": "2026-03-17",
                "order_by": [{"field": "sales_qty", "direction": "desc"}],
                "limit": 10,
                "ranking": {"field": "sales_qty", "direction": "desc", "limit": 10},
            },
            self.catalogs,
            {
                "report_start_date": "2026-03-09",
                "report_end_date": "2026-03-15",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("ROW_NUMBER() OVER (PARTITION BY joined.[地理区域] ORDER BY joined.[销量] DESC) AS [_rank]", sql)
        self.assertIn("WHERE ranked.[_rank] <= 10", sql)

    def test_parse_new_store_dimensions_request(self):
        intent = parse_request(
            "看上月各地理区域按新老店的完成率，按完成率倒序",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount", "kpi_amount", "completion_rate"])
        self.assertEqual(intent["dimensions"], ["geographic_area", "store_new_or_old"])
        self.assertEqual(intent["time_scope"], "last_month")
        self.assertEqual(intent["order_by"][0]["field"], "completion_rate")

    def test_store_format_dimension_maps_to_store_type_detail(self):
        sql = build_sql(
            {
                "metrics": ["sales_amount"],
                "dimensions": ["store_format"],
                "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
                "time_scope": "last_natural_week",
                "time_grain": "total",
                "as_of_date": "2026-03-17",
                "order_by": [],
                "limit": None,
            },
            self.catalogs,
            {
                "report_start_date": "2026-03-09",
                "report_end_date": "2026-03-15",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("s.STORE_TYPE_DTL AS [店铺业态]", sql)

    def test_metric_catalog_marks_internal_helper_metrics(self):
        self.assertEqual(self.catalogs.metrics["sales_amount"]["exposure"], "public")
        self.assertEqual(self.catalogs.metrics["completion_rate"]["exposure"], "public")
        self.assertEqual(self.catalogs.metrics["share_within_parent"]["exposure"], "public")
        self.assertEqual(self.catalogs.metrics["sales_to_last_week"]["exposure"], "internal")
        self.assertEqual(self.catalogs.metrics["month_total_kpi"]["exposure"], "internal")

    def test_build_sales_sql_uses_prod_wave_dimension(self):
        intent = {
            "metrics": ["sales_amount"],
            "dimensions": ["prod_wave"],
            "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
            "time_scope": "last_natural_week",
            "as_of_date": "2026-03-17",
            "order_by": [{"field": "sales_amount", "direction": "desc"}],
            "limit": None,
        }

        sql = build_sql(
            intent,
            self.catalogs,
            {
                "report_start_date": "2026-03-09",
                "report_end_date": "2026-03-15",
                "report_month_start": "2026-03-01",
                "report_month_end": "2026-03-31",
            },
        )

        self.assertIn("g.PROD_WAVE AS [波段]", sql)
        self.assertIn("GROUP BY", sql)
        self.assertIn("g.PROD_WAVE", sql)

    def test_parse_custom_date_range_request(self):
        intent = parse_request(
            "查询2025年3月1日到2025年3月8日的各波段销售占比",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount", "sales_share"])
        self.assertEqual(intent["dimensions"], ["prod_wave"])
        self.assertEqual(intent["time_scope"], "custom_date_range")
        self.assertEqual(intent["custom_start_date"], "2025-03-01")
        self.assertEqual(intent["custom_end_date"], "2025-03-08")

    def test_build_custom_date_range_resolution_sql(self):
        sql = build_date_resolution_sql(
            "2026-03-17",
            "custom_date_range",
            "2025-03-01",
            "2025-03-08",
        )

        self.assertIn("CAST('2025-03-01' AS date) AS report_start_date", sql)
        self.assertIn("CAST('2025-03-08' AS date) AS report_end_date", sql)
        self.assertIn("EOMONTH('2025-03-08')", sql)

    def test_parse_last_month_request(self):
        intent = parse_request(
            "看上月各品类业绩，按业绩倒序",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount"])
        self.assertEqual(intent["dimensions"], ["prod_cat2"])
        self.assertEqual(intent["time_scope"], "last_month")
        self.assertEqual(intent["order_by"][0]["field"], "sales_amount")

    def test_build_last_month_resolution_sql(self):
        sql = build_date_resolution_sql("2026-03-17", "last_month")

        self.assertIn("DATEADD(month, -1, CAST('2026-03-17' AS date))", sql)
        self.assertIn("AS report_start_date", sql)
        self.assertIn("AS report_end_date", sql)

    def test_parse_weekly_completion_rate_request(self):
        intent = parse_request(
            "查询2025年2月1日到2025年2月28日每周完成率",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount", "kpi_amount", "completion_rate"])
        self.assertEqual(intent["dimensions"], [])
        self.assertEqual(intent["time_scope"], "custom_date_range")
        self.assertEqual(intent["time_grain"], "week")
        self.assertEqual(intent["custom_start_date"], "2025-02-01")
        self.assertEqual(intent["custom_end_date"], "2025-02-28")

    def test_parse_last_week_completion_rate_request(self):
        intent = parse_request(
            "上周各门店的业绩完成率各是多少",
            self.catalogs,
            "2026-03-17",
        )

        self.assertEqual(intent["metrics"], ["sales_amount", "kpi_amount", "completion_rate"])
        self.assertEqual(intent["dimensions"], ["store"])
        self.assertEqual(intent["time_scope"], "last_natural_week")

    def test_parse_ambiguous_completion_rate_requires_clarification(self):
        with self.assertRaises(ReportingError) as ctx:
            parse_request(
                "看各区经完成率",
                self.catalogs,
                "2026-03-17",
            )

        self.assertIn("完成率", str(ctx.exception))
        self.assertIn("月进度达成率", str(ctx.exception))

    def test_build_weekly_completion_rate_sql_uses_natural_week_buckets(self):
        intent = {
            "metrics": ["sales_amount", "kpi_amount", "completion_rate"],
            "dimensions": [],
            "filters": [{"field": "STORE_INFO.STORE_STATE", "op": "=", "value": "现有店铺"}],
            "time_scope": "custom_date_range",
            "time_grain": "week",
            "as_of_date": "2026-03-17",
            "custom_start_date": "2025-02-01",
            "custom_end_date": "2025-02-28",
            "order_by": [],
            "limit": None,
        }

        sql = build_sql(
            intent,
            self.catalogs,
            {
                "report_start_date": "2025-02-01",
                "report_end_date": "2025-02-28",
                "report_month_start": "2025-02-01",
                "report_month_end": "2025-02-28",
            },
        )

        self.assertIn("NATURAL_WEEK_START", sql)
        self.assertIn("NATURAL_WEEK_END", sql)
        self.assertIn("AS [完成率]", sql)
        self.assertIn("sales.[业绩] * 1.0 / kpi.[指标]", sql)

    def test_resolve_as_of_date_prefers_explicit_value(self):
        resolved, warnings = resolve_as_of_date(
            explicit_as_of_date="2026-03-17",
            context_current_date="2026-03-16",
            db_current_date="2026-03-15",
            local_current_date="2026-03-14",
        )

        self.assertEqual(resolved, "2026-03-17")
        self.assertEqual(warnings, [])

    def test_resolve_as_of_date_uses_context_when_database_matches(self):
        resolved, warnings = resolve_as_of_date(
            explicit_as_of_date=None,
            context_current_date="2026-03-16",
            db_current_date="2026-03-16",
            local_current_date="2026-03-14",
        )

        self.assertEqual(resolved, "2026-03-16")
        self.assertEqual(warnings, [])

    def test_resolve_as_of_date_uses_database_when_context_mismatches(self):
        resolved, warnings = resolve_as_of_date(
            explicit_as_of_date=None,
            context_current_date="2026-03-16",
            db_current_date="2026-03-15",
            local_current_date="2026-03-14",
        )

        self.assertEqual(resolved, "2026-03-15")
        self.assertEqual(len(warnings), 1)
        self.assertIn("does not match", warnings[0])

    def test_resolve_as_of_date_prefers_database_before_local(self):
        resolved, warnings = resolve_as_of_date(
            explicit_as_of_date=None,
            context_current_date=None,
            db_current_date="2026-03-15",
            local_current_date="2026-03-14",
        )

        self.assertEqual(resolved, "2026-03-15")
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
