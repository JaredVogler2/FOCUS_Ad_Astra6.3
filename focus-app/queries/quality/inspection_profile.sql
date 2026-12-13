-- Counts are cross-checks only. The buyoff plan defines the need for sourced holds.
WITH InspectionCounts AS (
    SELECT c.[LINE_NUMBER], CONVERT(varbinary(50), c.[SHOP_ORDER_IDENTIFIER]) AS [SoiKey],
           COUNT_BIG(1) AS [CountRows],
           MIN(c.[FINAL_QUALITY_INSPECTIONS]) AS [MinFinal],
           MAX(c.[FINAL_QUALITY_INSPECTIONS]) AS [MaxFinal],
           MIN(c.[IN_PROCESS_QUALITY_INSPECTIONS]) AS [MinIp],
           MAX(c.[IN_PROCESS_QUALITY_INSPECTIONS]) AS [MaxIp],
           CASE WHEN MIN(c.[MANUFACTURING_INSPECTIONS]) <> MAX(c.[MANUFACTURING_INSPECTIONS])
                  OR MIN(c.[QUALITY_INSPECTIONS]) <> MAX(c.[QUALITY_INSPECTIONS])
                  OR MIN(c.[CC_INSPECTIONS]) <> MAX(c.[CC_INSPECTIONS])
                  OR MIN(c.[ODAUNITMEMBER_INSPECTIONS]) <> MAX(c.[ODAUNITMEMBER_INSPECTIONS])
                  OR MIN(c.[PARTNER_QT_INSPECTIONS]) <> MAX(c.[PARTNER_QT_INSPECTIONS])
                THEN 1 ELSE 0 END AS [OtherCountConflict],
           MAX(c.[LOAD_TIMESTAMP]) AS [LatestCount]
    FROM [WEB_APP].[FOCUS_INSPECTION_COUNTS] AS c
    WHERE c.[LINE_NUMBER] = @Line
    GROUP BY c.[LINE_NUMBER], CONVERT(varbinary(50), c.[SHOP_ORDER_IDENTIFIER])
)
SELECT b.[LINE_NUMBER], b.[SHOP_ORDER_IDENTIFIER], b.[FINAL_QUALITY_INSP],
       b.[IN_PROCESS_QUALITY_INSP], b.[LOAD_TIMESTAMP],
       ISNULL(i.[CountRows], 0) AS [COUNT_ROWS], i.[LatestCount] AS [LATEST_COUNT_LOAD],
       i.[MinFinal] AS [MIN_FINAL], i.[MaxFinal] AS [MAX_FINAL],
       i.[MinIp] AS [MIN_IP], i.[MaxIp] AS [MAX_IP],
       CASE WHEN i.[CountRows] IS NULL THEN 'NO_COUNTS'
            WHEN i.[MinFinal] <> i.[MaxFinal] OR i.[MinIp] <> i.[MaxIp] OR i.[OtherCountConflict] = 1
                THEN 'COUNT_ROWS_CONFLICT'
            WHEN i.[MinFinal] <> ISNULL(b.[FINAL_QUALITY_INSP], 0)
              OR i.[MinIp] <> ISNULL(b.[IN_PROCESS_QUALITY_INSP], 0) THEN 'COUNTS_DISAGREE'
            ELSE 'CONSISTENT' END AS [COUNT_CHECK],
       CASE WHEN b.[IN_PROCESS_QUALITY_INSP] > 0 THEN 'HOLD_LOCATIONS_REQUIRED'
            ELSE 'NONE' END AS [IP_HOLD_REQUIREMENT]
FROM [WEB_APP].[FOCUS_BUYOFF_PLAN] AS b
LEFT JOIN InspectionCounts AS i ON i.[LINE_NUMBER] = b.[LINE_NUMBER]
      AND i.[SoiKey] = CONVERT(varbinary(50), b.[SHOP_ORDER_IDENTIFIER])
WHERE b.[LINE_NUMBER] = @Line
ORDER BY CONVERT(varbinary(50), b.[SHOP_ORDER_IDENTIFIER])
OFFSET @Skip ROWS FETCH NEXT @Take ROWS ONLY;
