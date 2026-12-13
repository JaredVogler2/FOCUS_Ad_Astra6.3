-- The two missing counts exclude blank references. Only the exact match can admit work.
WITH Shortages AS (
    SELECT a.[LINE_NUMBER], a.[ETRAC_ECD], a.[LOAD_TIMESTAMP],
           CONVERT(varbinary(50), a.[USED_ON]) AS [RawKey],
           CONVERT(varbinary(50), TRIM(CHAR(9) + CHAR(10) + CHAR(11) + CHAR(12) + CHAR(13)
                                      + CHAR(32) + CHAR(160) FROM a.[USED_ON])) AS [TrimKey]
    FROM [WEB_APP].[FOCUS_ETRACS_ACTIVE] AS a
    WHERE a.[LINE_NUMBER] = @Line
)
SELECT s.[LINE_NUMBER],
       COUNT_BIG(1) AS [ACTIVE_SHORTAGES],
       COUNT_BIG(CASE WHEN s.[ETRAC_ECD] IS NULL THEN 1 END) AS [NULL_ECD],
       COUNT_BIG(CASE WHEN ISNULL(DATALENGTH(s.[TrimKey]), 0) = 0 THEN 1 END) AS [BLANK_USED_ON],
       COUNT_BIG(CASE WHEN DATALENGTH(s.[TrimKey]) > 0 AND exact_job.[LINE_NUMBER] IS NULL
                      THEN 1 END) AS [USED_ON_MISSING_EXACT],
       COUNT_BIG(CASE WHEN DATALENGTH(s.[TrimKey]) > 0 AND trimmed_job.[LINE_NUMBER] IS NULL
                      THEN 1 END) AS [USED_ON_MISSING_TRIMMED],
       COUNT_BIG(CASE WHEN s.[ETRAC_ECD] < CONVERT(date, @SiteDate, 23) THEN 1 END) AS [PAST_ECD],
       MAX(s.[LOAD_TIMESTAMP]) AS [LATEST_LOAD]
FROM Shortages AS s
LEFT JOIN [WEB_APP].[FOCUS_MASTER_TASK_LIST] AS exact_job
       ON exact_job.[LINE_NUMBER] = s.[LINE_NUMBER]
      AND CONVERT(varbinary(50), exact_job.[SHOP_ORDER_IDENTIFIER]) = s.[RawKey]
LEFT JOIN [WEB_APP].[FOCUS_MASTER_TASK_LIST] AS trimmed_job
       ON trimmed_job.[LINE_NUMBER] = s.[LINE_NUMBER]
      AND CONVERT(varbinary(50), trimmed_job.[SHOP_ORDER_IDENTIFIER]) = s.[TrimKey]
GROUP BY s.[LINE_NUMBER]
ORDER BY s.[LINE_NUMBER]
OFFSET @Skip ROWS FETCH NEXT @Take ROWS ONLY;
