SELECT s.[LINE_NUMBER] AS [LINE_NUMBER],
       s.[PARENT_SOI] AS [PARENT_SOI],
       s.[CHILD_SOI] AS [CHILD_SOI],
       s.[CHILD_STATUS] AS [CHILD_STATUS],
       s.[SNAPSHOT_TS] AS [SNAPSHOT_TS]
FROM [WEB_APP].[NEO_GRAPH_REWORK] AS s
ORDER BY s.[LINE_NUMBER],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CHILD_SOI])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PARENT_SOI])),
         CASE WHEN s.[CHILD_STATUS] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CHILD_STATUS])),
         CASE WHEN s.[SNAPSHOT_TS] IS NULL THEN 0 ELSE 1 END,
         s.[SNAPSHOT_TS];
