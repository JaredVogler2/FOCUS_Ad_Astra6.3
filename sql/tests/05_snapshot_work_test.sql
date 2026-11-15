-- 05_snapshot_work_test.sql — S05 snapshot-work constraints on the real engine (census reconciliation, reasons,
-- crew sizes, phase shapes, calendar decisions, milestone floors, duration statistics; A221–A237 storage side).
SET NOCOUNT ON;
DECLARE @fail nvarchar(400) = NULL;
DECLARE @p varchar(80) = 'POL-' + REPLICATE('a',64), @r varchar(80) = 'RUN-' + REPLICATE('b',64), @s varchar(80) = 'SNP-' + REPLICATE('c',64);
INSERT focus.Policy(PolicyId,PolicyKey,Revision,ScopeKey,Purpose,Status,EffectiveFromUtc,ContentSha,SemanticSha,Payload) VALUES (@p,'rebuild-v1',1,'SITE=DEMO;PROGRAM=787','ALL','DEMONSTRATION','2026-10-01',REPLICATE('a',64),REPLICATE('b',64),0x7B7D);
INSERT focus.SourceRun(SourceRunId,ScopeKey,IdempotencyKey,Mode,Status,CutoffUtc,CaptureStartUtc,PolicyId,CodeRef,CreatedBy) VALUES (@r,'SITE=DEMO;PROGRAM=787','k1','FIXTURE','CAPTURING','2026-10-26T10:00:00','2026-10-26T10:00:01',@p,'deadbeef','tester');
INSERT focus.Snapshot(SnapshotId,SourceRunId,PolicyId,Namespace,CensusAircraft,CensusJobs,AdmittedJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,ContentSha,PayloadGzip) VALUES (@s,@r,@p,'FIXTURE',1,3,2,1,0,0,REPLICATE('c',64),0x1F8B);
-- aircraft whose census reconciles: 3 jobs = 1 admitted open + 1 verified + 1 blocked
INSERT focus.SnapshotAircraft(SnapshotId,LineNumber,Site,Program,SourceRows,DuplicateSourceRows,CensusJobs,AdmittedOpenJobs,VerifiedCompleteJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,ExecutableOnlyJobs,ConditionalJobs,StatusCountsJson,ScopeAdmission,CalendarStatus,CalendarLoadId,CalendarMinDate,CalendarMaxDate,CalendarHoles,CalendarConflictDays,DueState,DueProxyDate,DueUtc,Cs744UnloadDate)
VALUES (@s,1301,N'DEMO',N'787',3,0,3,1,1,1,0,0,0,0,N'{"AVAILABLE":2,"COMPLETE":1}','ADMIT','ADMITTED',7001,'2026-10-24','2026-11-15',0,0,'KNOWN','2026-10-30','2026-10-31T04:00:00','2026-10-28');
PRINT 'aircraft ok';
BEGIN TRY  -- census does not reconcile -> must fail
  INSERT focus.SnapshotAircraft(SnapshotId,LineNumber,Site,Program,SourceRows,DuplicateSourceRows,CensusJobs,AdmittedOpenJobs,VerifiedCompleteJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs,ExecutableOnlyJobs,ConditionalJobs,StatusCountsJson,ScopeAdmission,CalendarStatus,CalendarHoles,CalendarConflictDays,DueState,DueUnknownReason)
  VALUES (@s,1302,N'DEMO',N'787',3,0,3,1,0,0,0,0,0,0,N'{}','ADMIT','MISSING',0,0,'UNKNOWN','DUE_UNKNOWN');
  SET @fail = N'FAIL: unreconciled census accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (census check rejects: ) ' + ERROR_MESSAGE(); PRINT 'census check rejects: ' + ERROR_MESSAGE(); END CATCH; IF @fail IS NOT NULL THROW 59501, @fail, 1;
INSERT focus.SnapshotJob(SnapshotId,JobId,Site,Program,LineNumber,Soi,SourceStatus,StatusClass,Team,FinalQaRequired,InProcessQaRequired,Disposition,ExecutableEligible,SourceEvidenceRef,CriticalFlowMinutes,TotalMechanics,CrewDemand,DurationBasis,ScheduledElapsedMinutes,StandardPersonMinutes)
VALUES (@s,'JOB-'+REPLICATE('1',64),N'DEMO',N'787',1301,'A1','AVAILABLE','OPEN',N'PROD-A',0,0,'ADMITTED',1,'DS-x#1',120,2,2,'FLOW_CRITICAL_MINUTES',120,240);
BEGIN TRY  -- blocked without a reason -> must fail
  INSERT focus.SnapshotJob(SnapshotId,JobId,Site,Program,LineNumber,Soi,SourceStatus,StatusClass,Team,FinalQaRequired,InProcessQaRequired,Disposition,ExecutableEligible,SourceEvidenceRef)
  VALUES (@s,'JOB-'+REPLICATE('2',64),N'DEMO',N'787',1301,'TST6B','AVAILABLE','OPEN',N'TST',0,0,'BLOCKED',0,'DS-x#2');
  SET @fail = N'FAIL: blocked without reason accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (reason check rejects: ) ' + ERROR_MESSAGE(); PRINT 'reason check rejects: ' + ERROR_MESSAGE(); END CATCH; IF @fail IS NOT NULL THROW 59502, @fail, 1;
BEGIN TRY  -- crew demand defaulted to 0 -> must fail (NULL = unavailable, never a fake value)
  INSERT focus.SnapshotJob(SnapshotId,JobId,Site,Program,LineNumber,Soi,SourceStatus,StatusClass,FinalQaRequired,InProcessQaRequired,Disposition,FirstReasonCode,ExecutableEligible,SourceEvidenceRef,CrewDemand)
  VALUES (@s,'JOB-'+REPLICATE('3',64),N'DEMO',N'787',1301,'X','AVAILABLE','OPEN',0,0,'BLOCKED','FLOW_CREW_INVALID',0,'DS-x#3',0);
  SET @fail = N'FAIL: crew 0 accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (crew check rejects: ) ' + ERROR_MESSAGE(); PRINT 'crew check rejects: ' + ERROR_MESSAGE(); END CATCH; IF @fail IS NOT NULL THROW 59503, @fail, 1;
-- phases: IP_QA with crew 2 must fail; WORK ok
INSERT focus.SnapshotPhase(SnapshotId,PhaseId,JobId,LineNumber,PhaseKind,Ordinal,SequenceInJob,IsParallelBranch,ElapsedMinutes,StandardPersonMinutes,ParentElapsedMinutes,CrewDemand,RoleCode,Status,Label)
VALUES (@s,'PHS-'+REPLICATE('4',64),'JOB-'+REPLICATE('1',64),1301,'WORK',0,0,0,120,240,120,2,'MECHANIC','OPEN',N'1301/A1 work');
BEGIN TRY
  INSERT focus.SnapshotPhase(SnapshotId,PhaseId,JobId,LineNumber,PhaseKind,Ordinal,SequenceInJob,IsParallelBranch,HoldAfterWorkMinutes,ElapsedMinutes,StandardPersonMinutes,ParentElapsedMinutes,CrewDemand,RoleCode,Status,Label)
  VALUES (@s,'PHS-'+REPLICATE('5',64),'JOB-'+REPLICATE('1',64),1301,'IP_QA',0,1,0,40,20,20,120,2,'INSPECTOR','OPEN',N'bad ip');
  SET @fail = N'FAIL: IP_QA crew 2 accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (phase shape rejects: ) ' + ERROR_MESSAGE(); PRINT 'phase shape rejects: ' + ERROR_MESSAGE(); END CATCH; IF @fail IS NOT NULL THROW 59504, @fail, 1;
-- calendar: S3 decision on a NONWORKING day must be one of the exception codes
INSERT focus.SnapshotCalendarDay(SnapshotId,LineNumber,CalendarDate,DayStatus,RawDayStatus,LoadId,S12Decision,S3Decision) VALUES (@s,1301,'2026-10-25','NONWORKING',N'NONWORKING',7001,'NONWORKING_DAY','S3_EXCEPTION');
BEGIN TRY
  INSERT focus.SnapshotCalendarDay(SnapshotId,LineNumber,CalendarDate,DayStatus,RawDayStatus,LoadId,S12Decision,S3Decision) VALUES (@s,1301,'2026-10-26','WORKING',N'WORKING',7001,'WORKDAY','S3_EXCEPTION');
  SET @fail = N'FAIL: WORKING day with S3_EXCEPTION accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (calendar decision rejects: ) ' + ERROR_MESSAGE(); PRINT 'calendar decision rejects: ' + ERROR_MESSAGE(); END CATCH; IF @fail IS NOT NULL THROW 59505, @fail, 1;
-- release milestone: CONDITIONAL needs a floor; CONFIRMED needs ready time
BEGIN TRY
  INSERT focus.SnapshotReleaseMilestone(SnapshotId,MilestoneId,NativeKey,Kind,LineNumber,Label,ReleaseStatus,FloorPrecision,SourceRecordId,ScopeJobIdsJson,ReasonCodesJson,EvidenceRefsJson)
  VALUES (@s,'REL-'+REPLICATE('6',64),'R:PART:50501','PART',1301,N'Part X','CONDITIONAL','DATE',50501,N'[]',N'[]',N'[]');
  SET @fail = N'FAIL: conditional without floor accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (milestone floor rejects: ) ' + ERROR_MESSAGE(); PRINT 'milestone floor rejects: ' + ERROR_MESSAGE(); END CATCH; IF @fail IS NOT NULL THROW 59506, @fail, 1;
-- duration statistic: mean above P75 is legitimate; ordering of percentiles enforced
INSERT focus.SnapshotDurationStatistic(SnapshotId,StatisticId,PolicyId,GroupLevel,ReworkClass,Team,GroupKeySha,MeasurementBasis,RawCount,AdmittedCount,ExcludedCount,ExclusionsJson,MeanMinutes,P50Minutes,P55Minutes,P75Minutes,P90Minutes,ConfidenceLevel,Sufficient,Stale,Usable,SelectedStatistic,SelectedMinutes,ScheduledTicks,SourceSha,MethodSha)
VALUES (@s,'DUR-'+REPLICATE('7',64),@p,'CLASS_TEAM','NC',N'PROD-B',REPLICATE('d',64),'ELAPSED_ACTIVE',32,30,2,N'{"STATUS_REOPENED":1,"STATUS_UNVERIFIED":1}',60.0,44.5,45.95,51.75,56.1,0.900,1,0,1,'P75',51.75,52,REPLICATE('e',64),REPLICATE('f',64));
PRINT 'statistic with mean > P75 accepted (legitimate)';
BEGIN TRY
  INSERT focus.SnapshotDurationStatistic(SnapshotId,StatisticId,PolicyId,GroupLevel,ReworkClass,GroupKeySha,MeasurementBasis,RawCount,AdmittedCount,ExcludedCount,ExclusionsJson,MeanMinutes,P50Minutes,P55Minutes,P75Minutes,P90Minutes,ConfidenceLevel,Sufficient,Stale,Usable,SelectedStatistic,SelectedMinutes,ScheduledTicks,SourceSha,MethodSha)
  VALUES (@s,'DUR-'+REPLICATE('8',64),@p,'CLASS','NC',REPLICATE('9',64),'ELAPSED_ACTIVE',10,10,0,N'{}',44,44,45,40,56,0.9,0,0,1,'P75',40,40,REPLICATE('e',64),REPLICATE('f',64));
  SET @fail = N'FAIL: unordered percentiles / usable without sufficiency accepted';
END TRY BEGIN CATCH IF ERROR_NUMBER() NOT IN (547, 2627, 2601) SET @fail = N'WRONG ERROR (statistic checks reject: ) ' + ERROR_MESSAGE(); PRINT 'statistic checks reject: ' + ERROR_MESSAGE(); END CATCH; IF @fail IS NOT NULL THROW 59507, @fail, 1;
PRINT 'PASS S05 snapshot-work constraints';
