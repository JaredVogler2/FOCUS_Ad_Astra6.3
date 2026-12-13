SELECT s.[BEMS_ID] AS [BEMS_ID],
       s.[CERT_CODE] AS [CERT_CODE],
       s.[STATUS] AS [STATUS],
       s.[LAST_CERT_DATE] AS [LAST_CERT_DATE],
       s.[CERT_EXP_DATE] AS [CERT_EXP_DATE],
       s.[SNAPSHOT_TS] AS [SNAPSHOT_TS]
FROM [WEB_APP].[FOCUS_MECHANIC_CERTS] AS s
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[BEMS_ID])),
         CASE WHEN s.[CERT_CODE] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CERT_CODE])),
         CASE WHEN s.[STATUS] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[STATUS])),
         CASE WHEN s.[LAST_CERT_DATE] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[LAST_CERT_DATE])),
         CASE WHEN s.[CERT_EXP_DATE] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CERT_EXP_DATE])),
         CASE WHEN s.[SNAPSHOT_TS] IS NULL THEN 0 ELSE 1 END,
         s.[SNAPSHOT_TS];
