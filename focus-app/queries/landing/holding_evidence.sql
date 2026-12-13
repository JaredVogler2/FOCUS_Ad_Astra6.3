SELECT s.[SourceEventKey] AS [SOURCE_EVENT_KEY],
       s.[PersonKey] AS [PERSON_KEY],
       s.[CertCode] AS [CERT_CODE],
       s.[EventKind] AS [EVENT],
       s.[EffectiveAtUtc] AS [EFFECTIVE_AT_UTC],
       s.[ObservedAtUtc] AS [OBSERVED_AT_UTC],
       s.[EvidenceRef] AS [EVIDENCE_REF]
FROM [focus_stage].[HoldingEvidence] AS s
WHERE s.[ObservedAtUtc] <= @CutoffUtc
ORDER BY CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[SourceEventKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[PersonKey])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[CertCode])),
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EventKind])),
         s.[EffectiveAtUtc],
         s.[ObservedAtUtc],
         CASE WHEN s.[EvidenceRef] IS NULL THEN 0 ELSE 1 END,
         CONVERT(varbinary(max),CONVERT(nvarchar(max),s.[EvidenceRef]));
