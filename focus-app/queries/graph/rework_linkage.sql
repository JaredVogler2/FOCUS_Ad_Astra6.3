-- Direct pair conflicts only. The graph authority checks longer chains and cycles.
SELECT r.[LINE_NUMBER], r.[PARENT_SOI], r.[CHILD_SOI], r.[CHILD_STATUS],
       CONVERT(bit, CASE WHEN p.[LINE_NUMBER] IS NULL THEN 1 ELSE 0 END) AS [PARENT_NOT_IN_MASTER],
       p.[IS_REWORK] AS [PARENT_IS_ITSELF_REWORK],
       CONVERT(bit, CASE WHEN CONVERT(varbinary(30), p.[PARENT_SOI]) =
                              CONVERT(varbinary(30), r.[CHILD_SOI])
                           OR reverse_link.[LINE_NUMBER] IS NOT NULL THEN 1 ELSE 0 END) AS [REVERSED_PAIR],
       r.[SNAPSHOT_TS]
FROM [WEB_APP].[NEO_GRAPH_REWORK] AS r
LEFT JOIN [WEB_APP].[FOCUS_MASTER_TASK_LIST] AS p
       ON p.[LINE_NUMBER] = r.[LINE_NUMBER]
      AND CONVERT(varbinary(30), p.[SHOP_ORDER_IDENTIFIER]) = CONVERT(varbinary(30), r.[PARENT_SOI])
LEFT JOIN [WEB_APP].[NEO_GRAPH_REWORK] AS reverse_link
       ON reverse_link.[LINE_NUMBER] = r.[LINE_NUMBER]
      AND CONVERT(varbinary(30), reverse_link.[CHILD_SOI]) = CONVERT(varbinary(30), r.[PARENT_SOI])
      AND CONVERT(varbinary(30), reverse_link.[PARENT_SOI]) = CONVERT(varbinary(30), r.[CHILD_SOI])
WHERE r.[LINE_NUMBER] = @Line
ORDER BY CONVERT(varbinary(30), r.[CHILD_SOI])
OFFSET @Skip ROWS FETCH NEXT @Take ROWS ONLY;
