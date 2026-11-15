-- 06_snapshot_work_milestones_test.sql — S05 native keys, duplicate-key jobs, REVOKED/UNKNOWN milestones and the
-- CS744 due on a GAP fact (DC-04, DC-10, DC-14) on the real engine.
SET NOCOUNT ON;
DECLARE @fail nvarchar(400) = NULL;
DECLARE @p varchar(80) = 'POL-' + REPLICATE('a',64), @r varchar(80) = 'RUN-' + REPLICATE('b',64), @s varchar(80) = 'SNP-' + REPLICATE('c',64), @d varchar(80) = 'DS-' + REPLICATE('d',64);
IF NOT EXISTS (SELECT 1 FROM focus.Policy WHERE PolicyId = @p) INSERT focus.Policy(PolicyId,PolicyKey,Revision,ScopeKey,Purpose,Status,EffectiveFromUtc,ContentSha,SemanticSha,Payload) VALUES (@p,'rebuild-v1',1,'SITE=DEMO;PROGRAM=787','ALL','DEMONSTRATION','2026-10-01',REPLICATE('a',64),REPLICATE('a',64),0x7B7D);
INSERT focus.SourceRun(SourceRunId,ScopeKey,IdempotencyKey,Mode,Status,CutoffUtc,CaptureStartUtc,PolicyId,CodeRef,CreatedBy) VALUES (@r,'SITE=DEMO;PROGRAM=787','k1','FIXTURE','CAPTURING','2026-10-26T10:00:00','2026-10-26T10:00:01',@p,'deadbeef','tester');
INSERT focus.SourceDataset(SourceDatasetId,SourceRunId,DatasetName,SourceObject,Mandatory,ReceiptStatus,RowsCaptured,QuerySha,SchemaSha,ContentSha,CapturedAtUtc,CompleteReceipt,PayloadGzip) VALUES (@d,@r,'cs_windows',N'WEB_APP.FOCUS_CS_WINDOWS',1,'ROWS',1,REPLICATE('1',64),REPLICATE('2',64),REPLICATE('3',64),'2026-10-26T10:00:02',0x7B7D,0x1F8B);
INSERT focus.Snapshot(SnapshotId,SourceRunId,PolicyId,Namespace,CensusAircraft,CensusJobs,AdmittedJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,ContentSha,PayloadGzip) VALUES (@s,@r,@p,'FIXTURE',1,3,2,1,0,0,REPLICATE('c',64),0x1F8B);
INSERT focus.SnapshotAircraft(SnapshotId,LineNumber,Site,Program,SourceRows,DuplicateSourceRows,CensusJobs,AdmittedOpenJobs,VerifiedCompleteJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,ExecutableOnlyJobs,ConditionalJobs,StatusCountsJson,ScopeAdmission,CalendarStatus,CalendarLoadId,CalendarMinDate,CalendarMaxDate,CalendarHoles,CalendarConflictDays,DueState,DueProxyDate,DueUtc,Cs744UnloadDate)
VALUES (@s,1301,N'DEMO',N'787',4,1,3,1,1,0,1,0,0,0,N'{"AVAILABLE":3,"COMPLETE":1}','ADMIT','ADMITTED',7001,'2026-10-24','2026-11-15',0,0,'KNOWN','2026-10-30','2026-10-31T04:00:00','2026-10-28');
PRINT 'ok 1: aircraft with a duplicate source row reconciles (4 rows = 3 jobs + 1 duplicate)';
-- duplicate-key job: no row values (SourceStatus NULL, StatusClass UNKNOWN), quarantined
INSERT focus.SnapshotJob(SnapshotId,JobId,Site,Program,LineNumber,Soi,SourceStatus,StatusClass,FinalQaRequired,InProcessQaRequired,Disposition,FirstReasonCode,ExecutableEligible,SourceEvidenceRef)
VALUES (@s,'JOB-'+REPLICATE('1',64),N'DEMO',N'787',1301,'A1',NULL,'UNKNOWN',0,0,'QUARANTINED','DUPLICATE_SOURCE_KEY',0,'DS-x#1,2');
PRINT 'ok 2: DUPLICATE_SOURCE_KEY job without row values accepted';
BEGIN TRY  -- same native key, NULL revision/operation -> must collide (one job per native key)
  INSERT focus.SnapshotJob(SnapshotId,JobId,Site,Program,LineNumber,Soi,SourceStatus,StatusClass,FinalQaRequired,InProcessQaRequired,Disposition,ExecutableEligible,SourceEvidenceRef)
  VALUES (@s,'JOB-'+REPLICATE('2',64),N'DEMO',N'787',1301,'A1','AVAILABLE','OPEN',0,0,'ADMITTED',1,'DS-x#3');
  SET @fail = N'FAIL 3: second row with the same native key accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (ok 3: native key with NULL revision/operation collides: ) ' + ERROR_MESSAGE(); PRINT 'ok 3: native key with NULL revision/operation collides: ' + LEFT(ERROR_MESSAGE(),90); END CATCH; IF @fail IS NOT NULL THROW 59521, @fail, 1;
-- release milestones
INSERT focus.SnapshotReleaseMilestone(SnapshotId,MilestoneId,NativeKey,Kind,LineNumber,Label,ReleaseStatus,FloorPrecision,ForecastFloorUtc,ReopenedAtUtc,SourceRecordId,ScopeJobIdsJson,ReasonCodesJson,EvidenceRefsJson)
VALUES (@s,'REL-'+REPLICATE('6',64),'R:PART:50501','PART',1301,N'Part X','REVOKED','DATE','2026-10-28T04:00:00','2026-10-25T20:00:00',50501,N'[]',N'["REOPENED","DATE_ONLY_ECD_FLOOR"]',N'[]');
PRINT 'ok 4: REVOKED milestone with floor and reopen accepted';
INSERT focus.SnapshotReleaseMilestone(SnapshotId,MilestoneId,NativeKey,Kind,LineNumber,Label,ReleaseStatus,FloorPrecision,ReopenedAtUtc,SourceRecordId,ScopeJobIdsJson,ReasonCodesJson,EvidenceRefsJson)
VALUES (@s,'REL-'+REPLICATE('7',64),'R:PART:50503','PART',1301,N'Part Y','UNKNOWN','NONE','2026-10-25T20:00:00',50503,N'[]',N'["REOPENED","UNKNOWN_ECD"]',N'[]');
PRINT 'ok 5: UNKNOWN milestone after a reopen (no ETA/ECD) accepted';
BEGIN TRY
  INSERT focus.SnapshotReleaseMilestone(SnapshotId,MilestoneId,NativeKey,Kind,LineNumber,Label,ReleaseStatus,FloorPrecision,ReopenedAtUtc,SourceRecordId,ScopeJobIdsJson,ReasonCodesJson,EvidenceRefsJson)
  VALUES (@s,'REL-'+REPLICATE('8',64),'R:PART:50504','PART',1301,N'Part Z','REVOKED','NONE','2026-10-25T20:00:00',50504,N'[]',N'[]',N'[]');
  SET @fail = N'FAIL 6: REVOKED without floor accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (ok 6: REVOKED without floor rejected: ) ' + ERROR_MESSAGE(); PRINT 'ok 6: REVOKED without floor rejected: ' + LEFT(ERROR_MESSAGE(),80); END CATCH; IF @fail IS NOT NULL THROW 59522, @fail, 1;
BEGIN TRY
  INSERT focus.SnapshotReleaseMilestone(SnapshotId,MilestoneId,NativeKey,Kind,LineNumber,Label,ReleaseStatus,FloorPrecision,ForecastFloorUtc,ReadyAtUtc,ReopenedAtUtc,SourceRecordId,ScopeJobIdsJson,ReasonCodesJson,EvidenceRefsJson)
  VALUES (@s,'REL-'+REPLICATE('9',64),'R:PART:50505','PART',1301,N'Part W','CONFIRMED','TIMESTAMP','2026-10-25T15:01:00','2026-10-25T15:01:00','2026-10-25T20:00:00',50505,N'[]',N'[]',N'[]');
  SET @fail = N'FAIL 7: CONFIRMED with a reopen accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (ok 7: CONFIRMED with a reopen rejected: ) ' + ERROR_MESSAGE(); PRINT 'ok 7: CONFIRMED with a reopen rejected: ' + LEFT(ERROR_MESSAGE(),80); END CATCH; IF @fail IS NOT NULL THROW 59523, @fail, 1;
BEGIN TRY
  INSERT focus.SnapshotReleaseMilestone(SnapshotId,MilestoneId,NativeKey,Kind,LineNumber,Label,ReleaseStatus,FloorPrecision,ForecastFloorUtc,SourceRecordId,ScopeJobIdsJson,ReasonCodesJson,EvidenceRefsJson)
  VALUES (@s,'REL-'+REPLICATE('a',64),'R:PART:50501','PART',1301,N'Part X again','CONDITIONAL','DATE','2026-10-28T04:00:00',50501,N'[]',N'[]',N'[]');
  SET @fail = N'FAIL 8: duplicate native key accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (ok 8: duplicate milestone native key rejected: ) ' + ERROR_MESSAGE(); PRINT 'ok 8: duplicate milestone native key rejected: ' + LEFT(ERROR_MESSAGE(),70); END CATCH; IF @fail IS NOT NULL THROW 59524, @fail, 1;
-- CS facts: due survives a missing CS_OP_LOAD (DC-10); a conflicting fact cannot carry a due
INSERT focus.SnapshotControlStationFact(SnapshotId,LineNumber,StationText,ControlStation,IsDueStation,LoadId,CsOpUnloadDate,DateMode,DateSemanticsStatus,FactStatus,ReasonCode,GateDate,DueProxyDate,DueUtc,SourceDatasetId)
VALUES (@s,1301,'744',744,1,7001,'2026-10-28','RESOLVED','CONFIRMED','GAP','CS_EARLIEST_MISSING','2026-10-28','2026-10-30','2026-10-31T04:00:00',@d);
PRINT 'ok 9: CS744 GAP CS_EARLIEST_MISSING keeps its due';
BEGIN TRY
  INSERT focus.SnapshotControlStationFact(SnapshotId,LineNumber,StationText,ControlStation,IsDueStation,ActiveLoadIdsJson,DateMode,DateSemanticsStatus,FactStatus,ReasonCode,DueProxyDate,DueUtc,SourceDatasetId)
  VALUES (@s,1301,'0744',744,1,N'[7001,7002]','RESOLVED','CONFIRMED','CONFLICT','CS_LOAD_CONFLICT','2026-10-30','2026-10-31T04:00:00',@d);
  SET @fail = N'FAIL 10: CONFLICT fact with a due accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (ok 10: CONFLICT fact with a due rejected: ) ' + ERROR_MESSAGE(); PRINT 'ok 10: CONFLICT fact with a due rejected: ' + LEFT(ERROR_MESSAGE(),80); END CATCH; IF @fail IS NOT NULL THROW 59525, @fail, 1;
PRINT 'PASS S05 native keys, milestones and CS744 due rules';
