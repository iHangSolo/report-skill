DECLARE @as_of_date date = '2026-03-17';

WITH current_day AS (
    SELECT DATE_ID, NATURAL_WEEK_NUM
    FROM dbo.DIM_DATE
    WHERE DATE_ID = @as_of_date
),
previous_week AS (
    SELECT DISTINCT d.NATURAL_WEEK_NUM, d.NATURAL_WEEK_START, d.NATURAL_WEEK_END
    FROM dbo.DIM_DATE d
    INNER JOIN current_day c
        ON d.NATURAL_WEEK_NUM = c.NATURAL_WEEK_NUM - 1
),
date_ctx AS (
    SELECT
        pw.NATURAL_WEEK_START AS prev_week_start,
        pw.NATURAL_WEEK_END AS prev_week_end,
        DATEFROMPARTS(YEAR(pw.NATURAL_WEEK_END), MONTH(pw.NATURAL_WEEK_END), 1) AS report_month_start,
        EOMONTH(pw.NATURAL_WEEK_END) AS report_month_end
    FROM previous_week pw
),
current_stores AS (
    SELECT
        WAREH_ID,
        WAREH_NAME,
        STORE_MANAGER,
        STORE_GROUPS,
        STORE_TYPE,
        STORE_TYPE_DTL,
        STORE_LEVEL,
        OPEN_DATE
    FROM dbo.STORE_INFO
    WHERE STORE_STATE = N'现有店铺'
),
sales_to_last_week AS (
    SELECT
        g.WAREH_ID,
        SUM(COALESCE(g.SA, 0)) AS sales_to_last_week
    FROM dbo.D_GSL g
    CROSS JOIN date_ctx d
    INNER JOIN current_stores s
        ON s.WAREH_ID = g.WAREH_ID
    WHERE g.FSCL_DATE >= d.report_month_start
      AND g.FSCL_DATE <= d.prev_week_end
    GROUP BY g.WAREH_ID
),
kpi_rollup AS (
    SELECT
        k.WAREH_ID,
        SUM(CASE
                WHEN k.KPI_DATE >= d.report_month_start
                 AND k.KPI_DATE <= d.prev_week_end
                THEN k.KPI_VAL
                ELSE 0
            END) AS kpi_to_last_week,
        SUM(CASE
                WHEN k.KPI_DATE >= d.report_month_start
                 AND k.KPI_DATE <= d.report_month_end
                THEN k.KPI_VAL
                ELSE 0
            END) AS month_total_kpi
    FROM dbo.STORE_KPI k
    CROSS JOIN date_ctx d
    INNER JOIN current_stores s
        ON s.WAREH_ID = k.WAREH_ID
    WHERE k.KPI_DATE >= d.report_month_start
      AND k.KPI_DATE <= d.report_month_end
    GROUP BY k.WAREH_ID
)
SELECT
    s.WAREH_ID,
    s.WAREH_NAME,
    s.STORE_MANAGER,
    s.STORE_GROUPS,
    CAST(COALESCE(stw.sales_to_last_week, 0) AS decimal(18, 2)) AS sales_to_last_week,
    COALESCE(k.kpi_to_last_week, 0) AS kpi_to_last_week,
    COALESCE(k.month_total_kpi, 0) AS month_total_kpi,
    CAST(
        CASE
            WHEN COALESCE(k.month_total_kpi, 0) = 0 THEN NULL
            ELSE COALESCE(stw.sales_to_last_week, 0) * 1.0 / k.month_total_kpi
        END AS decimal(18, 4)
    ) AS month_progress_rate
FROM current_stores s
LEFT JOIN sales_to_last_week stw
    ON stw.WAREH_ID = s.WAREH_ID
LEFT JOIN kpi_rollup k
    ON k.WAREH_ID = s.WAREH_ID
ORDER BY month_progress_rate DESC, sales_to_last_week DESC;
