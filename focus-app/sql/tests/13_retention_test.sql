-- Q06-07, Q06-11, Q02-V01. Exercise the purge procedures with the actual role.
-- requires: 01_source_runs_test.sql 02_publication_test.sql
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @scope nvarchar(128)=N'SITE=DEMO;PROGRAM=787', @pol varchar(80)='POL-'+REPLICATE('a',64),
        @head varchar(80)='RUN-'+REPLICATE('1',64), @other varchar(80)='RUN-'+REPLICATE('2',64),
        @pln varchar(80)='PLN-'+REPLICATE('1',64),
        @now datetime2(6)=SYSUTCDATETIME(), @old datetime2(6)=DATEADD(day,-120,SYSUTCDATETIME()),
        @n bigint;

-- Build a small independent chain of expired plans and projections. Clone the
-- prerequisite's signed test rows only inside this disposable test database.
DECLARE @test TABLE (sid varchar(80), pid varchar(80), stamp datetime2(6), src varchar(80));
INSERT @test VALUES
('s-retired','p-retired',@old,@other),
('s-grace','p-grace',@old,@other),
('s-current','p-current',@old,@other),
('s-recent','p-recent',@now,@other),
('s-source',NULL,NULL,@head);

INSERT focus.Snapshot (SnapshotId,SourceRunId,PolicyId,Namespace,CensusAircraft,CensusJobs,AdmittedJobs,
    BlockedJobs,QuarantinedJobs,ExcludedJobs,ContentSha,PayloadGzip,ProjectionManifestSha,CreatedAtUtc)
SELECT sid,src,@pol,'FIXTURE',1,1,1,0,0,0,REPLICATE('1',64),0x0102,REPLICATE('2',64),@old FROM @test;

INSERT focus.SnapshotAircraft(SnapshotId,LineNumber,Site,Program,SourceRows,DuplicateSourceRows,
    CensusJobs,AdmittedOpenJobs,VerifiedCompleteJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,
    ExecutableOnlyJobs,ConditionalJobs,StatusCountsJson,ScopeAdmission,CalendarStatus,CalendarHoles,
    CalendarConflictDays,DueState,DueUnknownReason)
SELECT sid,1301,N'DEMO',N'787',1,0,1,1,0,0,0,0,0,0,N'{"AVAILABLE":1}','ADMIT','MISSING',0,0,'UNKNOWN','DUE_UNKNOWN' FROM @test;
INSERT focus.SnapshotJob(SnapshotId,JobId,Site,Program,LineNumber,Soi,SourceStatus,StatusClass,Team,
    FinalQaRequired,InProcessQaRequired,Disposition,ExecutableEligible,SourceEvidenceRef,CriticalFlowMinutes,
    TotalMechanics,CrewDemand,DurationBasis,ScheduledElapsedMinutes,StandardPersonMinutes)
SELECT sid,'JOB-'+REPLICATE('1',64),N'DEMO',N'787',1301,'DEMO-1301-A1','AVAILABLE','OPEN',N'PROD-A',
        0,0,'ADMITTED',1,'DS-x#1',120,2,2,'FLOW_CRITICAL_MINUTES',120,240 FROM @test;

INSERT focus.PlanStage (StageId,CandidateId,SourceRunId,ScopeKey,Purpose,PolicySha,IdempotencyKey,ContentSha,PayloadGzip,CreatedAtUtc)
SELECT t.pid,p.CandidateId,t.src,@scope,'FORECAST',REPLICATE('a',64),t.pid,p.ContentSha,0x0102,t.stamp
FROM @test t CROSS JOIN focus.PublishedPlan p WHERE p.PlanId=@pln AND t.pid IS NOT NULL;
INSERT focus.PublishedPlan (PlanId,StageId,CandidateId,ReadbackValidationId,SnapshotId,SourceRunId,PolicyId,ScopeKey,Purpose,
    ContentSha,SignatureDomain,KeyId,Signature,ProjectionManifestSha,AcceptedBy,AcceptedAtUtc,AcceptanceReceipt)
SELECT t.pid,t.pid,p.CandidateId,p.ReadbackValidationId,t.sid,t.src,@pol,@scope,'FORECAST',p.ContentSha,p.SignatureDomain,
       p.KeyId,p.Signature,p.ProjectionManifestSha,p.AcceptedBy,t.stamp,p.AcceptanceReceipt
FROM @test t CROSS JOIN focus.PublishedPlan p WHERE p.PlanId=@pln AND t.pid IS NOT NULL;
INSERT focus.PlanProjectionManifest (PlanId,ProjectionVersion,RowCountsJson,ManifestSha,SignatureDomain,KeyId,Signature,WrittenAtUtc)
SELECT t.pid,1,N'{}',p.ProjectionManifestSha,'FOCUS_DISPLAY_V1',p.KeyId,0x02,t.stamp FROM @test t JOIN focus.PublishedPlan p ON p.PlanId=t.pid;
INSERT focus.PlanJobDisposition(PlanId,JobId,LineNumber,Soi,Team,Disposition)
SELECT pid,'j',1301,'j','PROD-A','SCHEDULED' FROM @test WHERE pid IS NOT NULL;
INSERT focus.PlanHeadHistory(ScopeKey,Purpose,Version,PlanId,PreviousPlanId,AcceptedAtUtc,FinalizedAtUtc)
VALUES (@scope,'FORECAST',1,'p-retired',NULL,@old,@old),
       (@scope,'FORECAST',2,'p-grace','p-retired',@old,DATEADD(minute,-61,@now)),
       (@scope,'FORECAST',3,'p-current','p-grace',@old,DATEADD(minute,-5,@now));
INSERT focus.PlanHead(ScopeKey,Purpose,PlanId,Version,AcceptedAtUtc,UpdatedAtUtc)
VALUES (@scope,'FORECAST','p-current',3,@old,DATEADD(minute,-5,@now));

INSERT focus.TwinBuild(TwinKey,SourceRunId,PolicyId,EvaluationSetSha,Ok,ChecksPayload,BuiltAtUtc,DisplayPayload)
VALUES (REPLICATE('b',64),@head,@pol,REPLICATE('d',64),1,0x0102,@old,0x7B7D);
INSERT focus.TwinCell(TwinKey,Team,ShiftId,ShiftDate,ShiftNumber,LineNumber,Layer,PersonMinutesDisplay,DutyMinutes,Jobs,ReconciliationSha,BuiltAtUtc)
VALUES (REPLICATE('b',64),'PROD-A','s','2026-10-26',1,1301,'PLANNED',30,30,1,REPLICATE('d',64),@old);

CREATE USER t_keep WITHOUT LOGIN;
ALTER ROLE focus_retention ADD MEMBER t_keep;
EXECUTE AS USER='t_keep';
BEGIN TRY
    EXEC focus.usp_PurgePlanReadModel 'ret-invalid',@pol,30,-1,0,N'test',@n OUTPUT;
    THROW 59961, 'negative grace accepted', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER()<>51907 THROW;
END CATCH;
EXEC focus.usp_PurgePlanReadModel 'ret-preview',@pol,30,60,0,N'test',@n OUTPUT;
IF @n<>0 THROW 59962, 'preview changed rows', 1;
EXEC focus.usp_PurgePlanReadModel 'ret-plan',@pol,30,60,1,N'test',@n OUTPUT;
IF @n<>1 THROW 59963, 'unexpected plan delete count', 1;
EXEC focus.usp_PurgePlanReadModel 'ret-plan',@pol,30,60,1,N'test',@n OUTPUT;
IF @n<>1 THROW 59964, 'retention replay changed result', 1;
EXEC focus.usp_PurgeSnapshotProjections 'ret-snap',@pol,14,1,N'test',@n OUTPUT;
IF @n<>4 THROW 59965, 'unexpected snapshot delete count', 1;
EXEC focus.usp_PurgeTwinCells 'ret-twin',@pol,90,1,N'test',@n OUTPUT;
IF @n<>2 THROW 59966, 'unexpected twin delete count', 1;
EXEC focus.usp_PurgeEvaluationEvidence 'ret-eval',@pol,1,N'test',@n OUTPUT;
IF @n<>0 THROW 59967, 'unexpected evidence delete count', 1;
REVERT;

IF NOT EXISTS (SELECT 1 FROM focus.RetentionRun WHERE RetentionRunId='ret-preview' AND RowsEligible=1 AND RowsDeleted=0)
   OR NOT EXISTS (SELECT 1 FROM focus.RetentionRun WHERE RetentionRunId='ret-twin' AND RowsEligible=2 AND RowsDeleted=2)
   OR NOT EXISTS (SELECT 1 FROM focus.PlanProjectionManifest WHERE PlanId='p-retired' AND PurgedAtUtc IS NOT NULL)
   OR EXISTS (SELECT 1 FROM focus.PlanJobDisposition WHERE PlanId='p-retired')
   OR (SELECT COUNT_BIG(*) FROM focus.PlanJobDisposition WHERE PlanId IN ('p-grace','p-current','p-recent'))<>3
   OR (SELECT COUNT_BIG(*) FROM focus.SnapshotJob WHERE SnapshotId IN ('s-source','s-current','s-recent'))<>3
   OR (SELECT COUNT_BIG(*) FROM focus.Snapshot WHERE SnapshotId LIKE 's-%')<>5
   OR EXISTS (SELECT 1 FROM focus.TwinBuild WHERE TwinKey=REPLICATE('b',64))
    THROW 59968, 'retention damaged protected rows or receipt counts', 1;
PRINT 'PASS role-bound retention, preview and replay, replacement grace, heads, recent plans, FK order, twin counts';
GO
