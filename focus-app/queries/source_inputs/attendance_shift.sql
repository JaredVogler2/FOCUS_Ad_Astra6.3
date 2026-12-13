SELECT s.[PRODUCTION_DAY] AS [PRODUCTION_DAY],
       s.[SHIFT_NUMBER] AS [SHIFT_NUMBER],
       s.[BEMS_ID] AS [BEMS_ID],
       s.[PRESENT] AS [PRESENT],
       s.[HOURS] AS [HOURS],
       s.[SOURCE] AS [SOURCE],
       s.[LOAD_TIMESTAMP] AS [LOAD_TIMESTAMP]
FROM [WEB_APP].[FOCUS_ATTENDANCE_SHIFT] AS s
WHERE s.[LOAD_TIMESTAMP] <= @CutoffUtc
ORDER BY s.[PRODUCTION_DAY],
         s.[SHIFT_NUMBER],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[BEMS_ID])),
         s.[PRESENT],
         CASE WHEN s.[HOURS] IS NULL THEN 0 ELSE 1 END,
         s.[HOURS],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SOURCE])),
         s.[LOAD_TIMESTAMP];
