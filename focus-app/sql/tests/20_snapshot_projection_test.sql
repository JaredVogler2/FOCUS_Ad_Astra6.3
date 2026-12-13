-- 20_snapshot_projection_test.sql — A07. The engine must preserve the evidence behind a snapshot.
-- requires: 01_source_runs_test.sql 02_publication_test.sql
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @scope nvarchar(128) = N'SITE=DEMO;PROGRAM=787',
        @policy varchar(80) = 'POL-' + REPLICATE('a',64),
        @run varchar(80) = 'RUN-' + REPLICATE('1',64),
        @earlier varchar(80) = 'RUN-' + REPLICATE('2',64),
        @version bigint;
DECLARE @raw varbinary(max) = CAST('{"fixture":"A07"}' AS varbinary(max)),
        @manifest varchar(max) = '{"tables":[{"rows":1,"table":"focus.SnapshotAircraft"},{"rows":1,"table":"focus.SnapshotJob"}]}';
DECLARE @sha char(64) = focus.ufn_Sha256Hex(@raw),
        @projection char(64) = focus.ufn_Sha256Hex(CAST(@manifest AS varbinary(max)));
DECLARE @sid varchar(80) = 'SNP-' + @sha;
INSERT focus.Snapshot(SnapshotId,SourceRunId,PolicyId,Namespace,CensusAircraft,CensusJobs,
                      AdmittedJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,ContentSha,PayloadGzip,ProjectionManifestSha)
VALUES (@sid,@run,@policy,'FIXTURE',1,1,1,0,0,0,@sha,COMPRESS(@raw),@projection);

BEGIN TRY
    UPDATE focus.Snapshot SET CensusAircraft=2 WHERE SnapshotId=@sid;
    THROW 59901, 'A07 snapshot accepted UPDATE', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51153 THROW;
END CATCH;

INSERT focus.SnapshotAircraft(SnapshotId,LineNumber,Site,Program,SourceRows,DuplicateSourceRows,
    CensusJobs,AdmittedOpenJobs,VerifiedCompleteJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,
    ExecutableOnlyJobs,ConditionalJobs,StatusCountsJson,ScopeAdmission,CalendarStatus,CalendarHoles,
    CalendarConflictDays,DueState,DueUnknownReason)
VALUES (@sid,1301,N'DEMO',N'787',1,0,1,1,0,0,0,0,0,0,N'{"AVAILABLE":1}','ADMIT','MISSING',0,0,'UNKNOWN','DUE_UNKNOWN');

BEGIN TRY
    INSERT focus.SnapshotAircraft(SnapshotId,LineNumber,Site,Program,SourceRows,DuplicateSourceRows,
        CensusJobs,AdmittedOpenJobs,VerifiedCompleteJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,
        ExecutableOnlyJobs,ConditionalJobs,StatusCountsJson,ScopeAdmission,CalendarStatus,CalendarHoles,
        CalendarConflictDays,DueState,DueUnknownReason)
    SELECT 'SNP-'+REPLICATE('0',64),LineNumber,Site,Program,SourceRows,DuplicateSourceRows,
        CensusJobs,AdmittedOpenJobs,VerifiedCompleteJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,
        ExecutableOnlyJobs,ConditionalJobs,StatusCountsJson,ScopeAdmission,CalendarStatus,CalendarHoles,
        CalendarConflictDays,DueState,DueUnknownReason
    FROM focus.SnapshotAircraft WHERE SnapshotId=@sid;
    THROW 59902, 'A07 projection accepted missing parent', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 547 THROW;
END CATCH;

INSERT focus.SnapshotJob(SnapshotId,JobId,Site,Program,LineNumber,Soi,SourceStatus,StatusClass,Team,
    FinalQaRequired,InProcessQaRequired,Disposition,ExecutableEligible,SourceEvidenceRef,CriticalFlowMinutes,
    TotalMechanics,CrewDemand,DurationBasis,ScheduledElapsedMinutes,StandardPersonMinutes)
VALUES (@sid,'JOB-'+REPLICATE('1',64),N'DEMO',N'787',1301,'DEMO-1301-A1','AVAILABLE','OPEN',N'PROD-A',
        0,0,'ADMITTED',1,'DS-x#1',120,2,2,'FLOW_CRITICAL_MINUTES',120,240);

IF NOT EXISTS (SELECT 1 FROM focus.Snapshot
               WHERE SnapshotId=@sid AND ContentSha=focus.ufn_Sha256Hex(DECOMPRESS(PayloadGzip))
                 AND ProjectionManifestSha=@projection AND CensusAircraft=1)
    OR (SELECT COUNT_BIG(*) FROM focus.SnapshotAircraft WHERE SnapshotId=@sid) <> JSON_VALUE(@manifest,'$.tables[0].rows')
    OR (SELECT COUNT_BIG(*) FROM focus.SnapshotJob WHERE SnapshotId=@sid) <> JSON_VALUE(@manifest,'$.tables[1].rows')
    THROW 59903, 'A07 projection or snapshot readback mismatch', 1;

BEGIN TRY
    UPDATE focus.SourceDataset SET RowsCaptured=RowsCaptured WHERE SourceRunId=@run;
    THROW 59904, 'A07 COMPLETE run accepted dataset change', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51110 THROW;
END CATCH;

BEGIN TRY
    INSERT focus.ReadinessGap(SourceRunId,GapSeq,GapCode,Scope,Effect,Detail)
    VALUES (@run,9876,'DATASET_NOT_PROBED','DATASET','INFO',N'Late test gap');
    THROW 59905, 'A07 COMPLETE run accepted gap', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51150 THROW;
END CATCH;

BEGIN TRY
    EXEC focus.usp_PromoteSourceHead @scope,@earlier,1,N'test',@version OUTPUT;
    THROW 59906, 'A07 head moved to an older run', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51113 THROW;
END CATCH;
IF NOT EXISTS (SELECT 1 FROM focus.vSourceHead WHERE ScopeKey=@scope AND SourceRunId=@run)
    THROW 59907, 'A07 head changed after failed promotion', 1;
PRINT 'PASS A07 snapshot, projection counts, sealed inputs and forward-only source head';
