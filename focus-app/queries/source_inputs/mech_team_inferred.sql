SELECT s.[BEMS_ID] AS [BEMS_ID],
       s.[INFERRED_TEAM] AS [INFERRED_TEAM],
       s.[SOURCE] AS [SOURCE],
       s.[LABOR_RECORDS] AS [LABOR_RECORDS],
       s.[LOAD_TIMESTAMP] AS [LOAD_TIMESTAMP]
FROM [WEB_APP].[FOCUS_MECH_TEAM_INFERRED] AS s
ORDER BY s.[BEMS_ID],
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[INFERRED_TEAM])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SOURCE])),
         s.[LABOR_RECORDS],
         s.[LOAD_TIMESTAMP];
