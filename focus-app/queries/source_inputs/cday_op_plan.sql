SELECT s.[LINE_NUMBER] AS [LINE_NUMBER],
       s.[LINE] AS [LINE],
       s.[CALENDAR_DATE] AS [CALENDAR_DATE],
       s.[POSITION] AS [POSITION],
       s.[DAY_STATUS] AS [DAY_STATUS],
       s.[LAST_MODIFIED_DT] AS [LAST_MODIFIED_DT],
       s.[LOAD_ID] AS [LOAD_ID],
       s.[LOAD_TS] AS [LOAD_TS],
       s.[IS_ACTIVE] AS [IS_ACTIVE]
FROM [WEB_APP].[FOCUS_CDAY_OP_PLAN] AS s
WHERE s.[IS_ACTIVE] = 1
ORDER BY s.[LINE_NUMBER],
         s.[CALENDAR_DATE],
         s.[LOAD_ID],
         CASE WHEN s.[LINE] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[LINE])),
         CASE WHEN s.[POSITION] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[POSITION])),
         CASE WHEN s.[DAY_STATUS] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[DAY_STATUS])),
         s.[LAST_MODIFIED_DT],
         s.[LOAD_TS],
         s.[IS_ACTIVE];
