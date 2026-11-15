-- 09_observations_scoring_test.sql — sql/programmability/05_observations.sql and 06_evaluation.sql on the real engine:
-- amendments, claims and decisions (A121, A125), payload transport (A122), job-record arithmetic (A123), observation
-- runs and heads (A124), GOAL revisions need their team-shift row (A126), recognition dedupe/reversal (A127).
-- Runs on a freshly verified database (tools/verify_sql_server.sh). Raises an error on the first failed expectation.
SET NOCOUNT ON; SET XACT_ABORT OFF;
DECLARE @h64 char(64) = REPLICATE('a', 64), @p varbinary(max) = CONVERT(varbinary(max), '{"x":1}');
DECLARE @now datetime2(6) = '2026-10-26T15:00:00';
DECLARE @plan varchar(80) = 'PLN-' + REPLICATE('7',64), @pol varchar(80) = 'POL-' + REPLICATE('1',64);
-- ---------------------------------------------------------------- prerequisites (as sa; normally written by other roles)
INSERT focus.Policy (PolicyId, PolicyKey, Revision, ScopeKey, Purpose, Status, EffectiveFromUtc, ContentSha, SemanticSha, Payload)
VALUES ('POL-' + REPLICATE('1',64), 'grading-demo-v1', 1, N'SITE=DEMO;PROGRAM=787', 'GRADING', 'DEMONSTRATION', '2026-01-01', @h64, @h64, @p);
IF NOT EXISTS (SELECT 1 FROM focus.SourceRun WHERE SourceRunId = 'RUN-' + REPLICATE('2',64))
INSERT focus.SourceRun (SourceRunId, ScopeKey, IdempotencyKey, Mode, Status, CutoffUtc, CaptureStartUtc, CaptureEndUtc, PolicyId, CodeRef, ManifestSha, ManifestPayload, CreatedBy)
VALUES ('RUN-' + REPLICATE('2',64), N'SITE=DEMO;PROGRAM=787', 'k1', 'FIXTURE', 'COMPLETE', '2026-10-26T09:40:00', '2026-10-26T09:40:00', '2026-10-26T09:45:00', 'POL-' + REPLICATE('1',64), 'abc', @h64, @p, N'test');
INSERT focus.Snapshot (SnapshotId, SourceRunId, PolicyId, Namespace, CensusAircraft, CensusJobs, AdmittedJobs, BlockedJobs, QuarantinedJobs, ExcludedJobs, ContentSha, PayloadGzip)
VALUES ('SNP-' + REPLICATE('3',64), 'RUN-' + REPLICATE('2',64), 'POL-' + REPLICATE('1',64), 'FIXTURE', 1, 2, 2, 0, 0, 0, @h64, COMPRESS(@p));
IF NOT EXISTS (SELECT 1 FROM focus.CandidatePlan WHERE CandidateId = 'CND-' + REPLICATE('4',64))
INSERT focus.CandidatePlan (CandidateId, SnapshotId, PolicyId, Purpose, Mode, AlgorithmVersion, StopReason, SolverStatus, GlobalOptimalityProven, Seed, BudgetSeconds, ElapsedMs, AircraftTotal, CostKnownAircraft, CostUnknownAircraft, NvaMinutes, OvertimeMinutes, CrewChanges, UnplacedForCapacity, DefendedCommitments, ExactCommitments, CostSteering, ContentSha, PayloadGzip)
VALUES ('CND-' + REPLICATE('4',64), 'SNP-' + REPLICATE('3',64), 'POL-' + REPLICATE('1',64), 'EXECUTABLE', 'FULL_SOLVE', 'v1', 'MOVE_LIMIT', 'DISABLED', 0, 2601027, 30, 1000, 1, 1, 0, 0, 0, 0, 0, 0, 0, 'full', @h64, COMPRESS(@p));
INSERT focus.PlanStage (StageId, CandidateId, SourceRunId, ScopeKey, Purpose, PolicySha, IdempotencyKey, ContentSha, PayloadGzip, CreatedAtUtc)
VALUES ('STG-' + REPLICATE('5',64), 'CND-' + REPLICATE('4',64), 'RUN-' + REPLICATE('2',64), N'SITE=DEMO;PROGRAM=787', 'EXECUTABLE', @h64, 'i1', @h64, COMPRESS(@p), @now);
IF NOT EXISTS (SELECT 1 FROM focus.ValidationReceipt WHERE ValidationId = 'VAL-' + REPLICATE('6',64))
INSERT focus.ValidationReceipt (ValidationId, CandidateId, StageId, Kind, SnapshotSha, PolicySha, ContentSha, ValidatorVersion, ChecksRun, ChecksVacuous, RequiredSkips, Violations, Valid, ReceiptPayload)
VALUES ('VAL-' + REPLICATE('6',64), 'CND-' + REPLICATE('4',64), 'STG-' + REPLICATE('5',64), 'READBACK', @h64, @h64, @h64, 'v1', 16, 0, 0, 0, 1, @p);
INSERT focus.PublishedPlan (PlanId, StageId, CandidateId, ReadbackValidationId, SnapshotId, SourceRunId, PolicyId, ScopeKey, Purpose, PlannedForShiftDate, PlannedForShiftNumber, ContentSha, SignatureDomain, KeyId, Signature, ProjectionManifestSha, AcceptedBy, AcceptedAtUtc, AcceptanceReceipt)
VALUES ('PLN-' + REPLICATE('7',64), 'STG-' + REPLICATE('5',64), 'CND-' + REPLICATE('4',64), 'VAL-' + REPLICATE('6',64), 'SNP-' + REPLICATE('3',64), 'RUN-' + REPLICATE('2',64), 'POL-' + REPLICATE('1',64), N'SITE=DEMO;PROGRAM=787', 'EXECUTABLE', '2026-10-26', 1, @h64, 'FOCUS_PLAN_V1', 'TEST-1', 0x01, @h64, N'signer', '2026-10-26T09:58:00', @p);
-- Goal of team PROD-A, S1 2026-10-26 (06:00–14:30 local = 10:00–18:30Z), OT to 19:30Z; two original units of 100 spm each.
INSERT focus.FrozenGoal (GoalId, PlanId, ScopeKey, Team, ShiftId, ShiftDate, ShiftNumber, WindowStartUtc, WindowEndUtc, OvertimeEndUtc, OriginalPersonMinutesDisplay, UnitCount, MembershipSha, Payload, CreatedAtUtc)
VALUES ('GOAL-A', 'PLN-' + REPLICATE('7',64), N'SITE=DEMO;PROGRAM=787', N'PROD-A', 'DEMO:2026-10-26:S1', '2026-10-26', 1, '2026-10-26T10:00:00', '2026-10-26T18:30:00', '2026-10-26T19:30:00', 200, 2, @h64, @p, '2026-10-26T09:58:00');
INSERT focus.GoalUnit (GoalId, UnitSeq, UnitId, JobId, PhaseId, PhaseKind, LineNumber, Soi, StandardPersonMinutesDisplay)
VALUES ('GOAL-A', 0, 'UNIT-A1', 'JOB-1', 'PHS-1', 'WORK', 1301, 'A1', 100), ('GOAL-A', 1, 'UNIT-A2', 'JOB-2', 'PHS-2', 'WORK', 1301, 'A2', 100);
PRINT 'setup ok';

-- ---------------------------------------------------------------- amendments
DECLARE @ap varbinary(max) = CONVERT(varbinary(max), '{"amendment":"AMD-1"}'), @as char(64);
SET @as = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @ap), 2));
EXEC focus.usp_RecordAmendment @AmendmentId = 'AMD-1', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A', @UnitId = 'UNIT-AM1',
     @JobId = 'JOB-3', @PhaseId = 'PHS-3', @LineNumber = 1302, @Soi = 'B1', @Basis = 'ASSIGNED_IN_ACCEPTED_PLAN',
     @AddedPersonMinutesDisplay = 50, @FeasibilityRef = N'ASSIGNED_IN_ACCEPTED_PLAN:ASG-9', @Authority = N'lead1',
     @DecisionAtUtc = '2026-10-26T12:00:00', @IngestedAtUtc = @now, @ContentSha = @as, @Payload = @ap;
EXEC focus.usp_RecordAmendment @AmendmentId = 'AMD-1', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A', @UnitId = 'UNIT-AM1',
     @JobId = 'JOB-3', @PhaseId = 'PHS-3', @LineNumber = 1302, @Soi = 'B1', @Basis = 'ASSIGNED_IN_ACCEPTED_PLAN',
     @AddedPersonMinutesDisplay = 50, @FeasibilityRef = N'ASSIGNED_IN_ACCEPTED_PLAN:ASG-9', @Authority = N'lead1',
     @DecisionAtUtc = '2026-10-26T12:00:00', @IngestedAtUtc = @now, @ContentSha = @as, @Payload = @ap;   -- replay: no-op
IF (SELECT COUNT(*) FROM focus.GoalAmendment WHERE ScopeKey = N'SITE=DEMO;PROGRAM=787' AND GoalId = 'GOAL-A') <> 1 THROW 50001, 'amendment replay duplicated', 1;
BEGIN TRY
    DECLARE @ap2 varbinary(max) = CONVERT(varbinary(max), '{"amendment":"AMD-2"}');
    DECLARE @as2 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @ap2), 2));
    EXEC focus.usp_RecordAmendment @AmendmentId = 'AMD-2', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A', @UnitId = 'UNIT-AM2',
         @JobId = 'JOB-4', @PhaseId = 'PHS-4', @LineNumber = 1302, @Soi = 'B2', @Basis = 'FEED', @AddedPersonMinutesDisplay = 30,
         @FeasibilityRef = N'feed', @Authority = N'lead1', @DecisionAtUtc = '2026-10-26T18:30:00', @IngestedAtUtc = @now,
         @ContentSha = @as2, @Payload = @ap2;
    THROW 50002, 'expected SHIFT_ENDED', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51532 THROW; PRINT 'amendment SHIFT_ENDED ok'; END CATCH;
-- zero-minute goal creation for a B0 = 0 team-shift (PROD-B had no frozen units in the plan of record)
DECLARE @ap3 varbinary(max) = CONVERT(varbinary(max), '{"amendment":"AMD-3"}');
DECLARE @as3 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @ap3), 2));
EXEC focus.usp_RecordAmendment @AmendmentId = 'AMD-3', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-B', @UnitId = 'UNIT-BM1',
     @JobId = 'JOB-5', @PhaseId = 'PHS-5', @LineNumber = 1303, @Soi = 'C1', @Basis = 'QUALIFIED_POOL_HEADROOM',
     @AddedPersonMinutesDisplay = 40, @FeasibilityRef = N'QUALIFIED_POOL_HEADROOM:check', @Authority = N'lead2',
     @DecisionAtUtc = '2026-10-26T11:00:00', @IngestedAtUtc = @now, @ContentSha = @as3, @Payload = @ap3,
     @PlanId = @plan, @Team = N'PROD-B', @ShiftId = 'DEMO:2026-10-26:S1', @ShiftDate = '2026-10-26',
     @ShiftNumber = 1, @WindowStartUtc = '2026-10-26T10:00:00', @WindowEndUtc = '2026-10-26T18:30:00',
     @OvertimeEndUtc = '2026-10-26T19:30:00', @EmptyGoalMembershipSha = @h64, @EmptyGoalPayload = @p;
IF NOT EXISTS (SELECT 1 FROM focus.FrozenGoal WHERE GoalId = 'GOAL-B' AND OriginalPersonMinutesDisplay = 0) THROW 50003, 'zero-minute goal not created', 1;
PRINT 'amendments ok';

-- ---------------------------------------------------------------- claims
DECLARE @cp varbinary(max) = CONVERT(varbinary(max), '{"claim":"CLM-1"}'), @cs char(64);
SET @cs = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @cp), 2));
EXEC focus.usp_RecordClaim @ClaimId = 'CLM-1', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A', @Cause = 'CAPACITY_SHORTAGE',
     @Status = 'SUBMITTED', @Attribution = 'AUTO', @GoalTeam = N'PROD-A', @EvidenceRefCount = 1, @ReportedBy = N'focus-auto',
     @ReportedAtUtc = '2026-10-26T19:31:00', @IngestedAtUtc = @now, @ContentSha = @cs, @Payload = @cp,
     @UnitsJson = N'[{"unit_id":"UNIT-A2","origin":"ORIGINAL"},{"unit_id":"UNIT-AM1","origin":"AMENDMENT"}]';
IF (SELECT COUNT(*) FROM focus.ClaimUnit WHERE ClaimId = 'CLM-1') <> 2 THROW 50004, 'claim units missing', 1;
BEGIN TRY   -- a submitted SAME_TEAM_PREDECESSOR claim needs notes (CHECK constraint)
    DECLARE @cp2 varbinary(max) = CONVERT(varbinary(max), '{"claim":"CLM-2"}');
    DECLARE @cs2 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @cp2), 2));
    EXEC focus.usp_RecordClaim @ClaimId = 'CLM-2', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A', @Cause = 'SAME_TEAM_PREDECESSOR',
         @Status = 'SUBMITTED', @Attribution = 'MANUAL', @GoalTeam = N'PROD-A', @EvidenceRefCount = 0, @ReportedBy = N'lead1',
         @ReportedAtUtc = '2026-10-26T19:32:00', @IngestedAtUtc = @now, @ContentSha = @cs2, @Payload = @cp2, @Notes = N'short',
         @UnitsJson = N'[{"unit_id":"UNIT-A1","origin":"ORIGINAL"}]';
    THROW 50005, 'expected notes CHECK violation', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 547 THROW; PRINT 'claim NOTES rule ok'; END CATCH;
BEGIN TRY   -- a unit of another goal is refused
    DECLARE @cp3 varbinary(max) = CONVERT(varbinary(max), '{"claim":"CLM-3"}');
    DECLARE @cs3 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @cp3), 2));
    EXEC focus.usp_RecordClaim @ClaimId = 'CLM-3', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A', @Cause = 'LATE_PART',
         @Status = 'SUBMITTED', @Attribution = 'MANUAL', @GoalTeam = N'PROD-A', @EvidenceRefCount = 1, @ReportedBy = N'lead1',
         @ReportedAtUtc = '2026-10-26T19:33:00', @IngestedAtUtc = @now, @ContentSha = @cs3, @Payload = @cp3,
         @UnitsJson = N'[{"unit_id":"UNIT-BM1","origin":"AMENDMENT"}]';
    THROW 50006, 'expected UNIT_NOT_IN_GOAL', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51512 THROW; PRINT 'claim UNIT_NOT_IN_GOAL ok'; END CATCH;
PRINT 'claims ok';

-- ---------------------------------------------------------------- decisions
DECLARE @dp varbinary(max) = CONVERT(varbinary(max), '{"decision":"DEC-1"}'), @ds char(64);
SET @ds = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @dp), 2));
BEGIN TRY   -- the claimant cannot decide
    EXEC focus.usp_RecordExcusalDecision @DecisionId = 'DEC-0', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A',
         @Decision = 'APPROVED', @ReviewTrack = 'STANDARD', @AuthoritySubject = N'focus-auto', @AuthorityRole = 'excusal_decider',
         @IsException = 0, @Reason = N'approved', @DecisionAtUtc = '2026-10-26T20:00:00', @IngestedAtUtc = @now,
         @ContentSha = @ds, @Payload = @dp, @ClaimIdsJson = N'["CLM-1"]',
         @ApprovedUnitsJson = N'[{"unit_id":"UNIT-A2","claim_id":"CLM-1","origin":"ORIGINAL"}]';
    THROW 50007, 'expected SELF_REVIEW', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51522 THROW; PRINT 'decision SELF_REVIEW ok'; END CATCH;
EXEC focus.usp_RecordExcusalDecision @DecisionId = 'DEC-1', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A',
     @Decision = 'APPROVED', @ReviewTrack = 'STANDARD', @AuthoritySubject = N'supervisor1', @AuthorityRole = 'excusal_decider',
     @IsException = 0, @Reason = N'call-off confirmed', @DecisionAtUtc = '2026-10-26T20:00:00', @IngestedAtUtc = @now,
     @ContentSha = @ds, @Payload = @dp, @ClaimIdsJson = N'["CLM-1"]',
     @ApprovedUnitsJson = N'[{"unit_id":"UNIT-A2","claim_id":"CLM-1","origin":"ORIGINAL"}]';
BEGIN TRY   -- approved units must come from the reviewed claims
    DECLARE @dp2 varbinary(max) = CONVERT(varbinary(max), '{"decision":"DEC-2"}');
    DECLARE @ds2 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @dp2), 2));
    EXEC focus.usp_RecordExcusalDecision @DecisionId = 'DEC-2', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A',
         @Decision = 'APPROVED', @ReviewTrack = 'STANDARD', @AuthoritySubject = N'supervisor1', @AuthorityRole = 'excusal_decider',
         @IsException = 0, @Reason = N'approved', @DecisionAtUtc = '2026-10-26T20:05:00', @IngestedAtUtc = @now,
         @ContentSha = @ds2, @Payload = @dp2, @ClaimIdsJson = N'["CLM-1"]',
         @ApprovedUnitsJson = N'[{"unit_id":"UNIT-A1","claim_id":"CLM-1","origin":"ORIGINAL"}]';
    THROW 50008, 'expected UNIT_NOT_IN_REVIEWED_CLAIMS', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51526 THROW; PRINT 'decision UNIT_NOT_IN_REVIEWED_CLAIMS ok'; END CATCH;
IF EXISTS (SELECT 1 FROM focus.vClaimReviewQueue WHERE ClaimId = 'CLM-1') THROW 50009, 'decided claim still in review queue', 1;
-- a second, independent original decision (SupersedesDecisionId NULL) must be accepted: "superseded once" may not
-- be a UNIQUE constraint on a NULL-able column (SQL Server allows one NULL per UNIQUE constraint)
DECLARE @cp4 varbinary(max) = CONVERT(varbinary(max), '{"claim":"CLM-4"}');
DECLARE @cs4 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @cp4), 2));
EXEC focus.usp_RecordClaim @ClaimId = 'CLM-4', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A', @Cause = 'LATE_PART',
     @Status = 'SUBMITTED', @Attribution = 'MANUAL', @GoalTeam = N'PROD-A', @EvidenceRefCount = 1, @ReportedBy = N'lead1',
     @ReportedAtUtc = '2026-10-26T19:34:00', @IngestedAtUtc = @now, @ContentSha = @cs4, @Payload = @cp4,
     @UnitsJson = N'[{"unit_id":"UNIT-A1","origin":"ORIGINAL"}]';
DECLARE @dp4 varbinary(max) = CONVERT(varbinary(max), '{"decision":"DEC-4"}');
DECLARE @ds4 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @dp4), 2));
EXEC focus.usp_RecordExcusalDecision @DecisionId = 'DEC-4', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @GoalId = 'GOAL-A',
     @Decision = 'REJECTED', @ReviewTrack = 'STANDARD', @AuthoritySubject = N'supervisor2', @AuthorityRole = 'excusal_decider',
     @IsException = 0, @Reason = N'part arrived before the shift', @DecisionAtUtc = '2026-10-26T20:10:00', @IngestedAtUtc = @now,
     @ContentSha = @ds4, @Payload = @dp4, @ClaimIdsJson = N'["CLM-4"]', @ApprovedUnitsJson = N'[]';
IF (SELECT COUNT(*) FROM focus.ExcusalDecision WHERE GoalId = 'GOAL-A' AND SupersedesDecisionId IS NULL) <> 2
    THROW 50027, 'a second original decision was not stored', 1;
PRINT 'decision second original ok';
PRINT 'decisions ok';

-- ---------------------------------------------------------------- events (base64 transport, dedupe, conflicts)
DECLARE @e1 varbinary(max) = CONVERT(varbinary(max), '{"kind":"COMPLETED","phase":"PHS-1"}');
DECLARE @b64 varchar(max) = CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@e1"))', 'varchar(max)');
DECLARE @s1 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @e1), 2));
DECLARE @ej nvarchar(max) = N'[{"event_id":"EVT-1","dedupe_key":"lifecycle_events:K1#1","feed":"lifecycle_events","origin":"SOURCE",'
  + N'"event_type":"COMPLETED","line_number":1301,"job_id":"JOB-1","phase_id":"PHS-1","verified":true,'
  + N'"effective_at_utc":"2026-10-26T12:00:00","recorded_at_utc":"2026-10-26T12:01:00","observed_at_utc":"2026-10-26T12:05:00",'
  + N'"ingested_at_utc":"2026-10-26T20:00:00","source_sequence":1,"source_revision":"1","content_sha":"' + @s1 + N'","payload_b64":"' + @b64 + N'"}]';
EXEC focus.usp_AppendEvents @ScopeKey = N'SITE=DEMO;PROGRAM=787', @EventsJson = @ej;
EXEC focus.usp_AppendEvents @ScopeKey = N'SITE=DEMO;PROGRAM=787', @EventsJson = @ej;          -- replay: duplicate
IF (SELECT COUNT(*) FROM focus.Event WHERE Feed = 'lifecycle_events') <> 1 THROW 50010, 'event replay duplicated', 1;
IF (SELECT Payload FROM focus.Event WHERE EventId = 'EVT-1') <> @e1 THROW 50011, 'event payload bytes changed in transport', 1;
PRINT 'events ok';

-- ---------------------------------------------------------------- observation run + head
DECLARE @op varbinary(max) = CONVERT(varbinary(max), '{"run":"OBR-1"}');
DECLARE @os char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @op), 2));
DECLARE @rj nvarchar(max) = N'[' +
 N'{"feed":"lifecycle_events","required":true,"status":"ROWS","complete":true,"rows_seen":1,"admitted":1,"duplicates":0,"quarantined":0,"covered_through_utc":"2026-10-26T21:00:00","content_sha":"' + @h64 + N'"},' +
 N'{"feed":"actual_intervals","required":true,"status":"CERTIFIED_EMPTY","complete":true,"rows_seen":0,"admitted":0,"duplicates":0,"quarantined":0,"covered_through_utc":"2026-10-26T20:00:00","content_sha":"' + @h64 + N'"},' +
 N'{"feed":"goal_amendments","required":true,"status":"ROWS","complete":true,"rows_seen":1,"admitted":1,"duplicates":0,"quarantined":0,"covered_through_utc":"2026-10-26T20:00:00","content_sha":"' + @h64 + N'"},' +
 N'{"feed":"disruption_claims","required":true,"status":"ROWS","complete":true,"rows_seen":1,"admitted":1,"duplicates":0,"quarantined":0,"covered_through_utc":"2026-10-26T20:00:00","content_sha":"' + @h64 + N'"},' +
 N'{"feed":"excusal_decisions","required":true,"status":"ROWS","complete":true,"rows_seen":1,"admitted":1,"duplicates":0,"quarantined":0,"covered_through_utc":"2026-10-26T20:00:00","content_sha":"' + @h64 + N'"},' +
 N'{"feed":"defect_evidence","required":false,"status":"NOT_PROBED","complete":false,"rows_seen":0,"admitted":0,"duplicates":0,"quarantined":0,"content_sha":"' + @h64 + N'","reason":"NOT_INSTALLED"},' +
 N'{"feed":"attendance_evidence","required":false,"status":"EMPTY_UNCERTIFIED","complete":true,"rows_seen":0,"admitted":0,"duplicates":0,"quarantined":0,"content_sha":"' + @h64 + N'"},' +
 N'{"feed":"holding_evidence","required":false,"status":"FAILED","complete":false,"rows_seen":0,"admitted":0,"duplicates":0,"quarantined":0,"content_sha":"' + @h64 + N'","reason":"RECEIPT_INCOMPLETE"}]';
EXEC focus.usp_RecordObservationRun @ObservationRunId = 'OBR-1', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @AsOfUtc = '2026-10-26T20:00:00',
     @Mode = 'FIXTURE', @ContentSha = @os, @Payload = @op, @FeedReceiptsJson = @rj, @ExpectedHeadVersion = 0, @NowUtc = @now,
     @QuarantineJson = N'[{"feed":"lifecycle_events","source_key":"K9","source_revision":"2","code":"NAIVE_DATETIME","detail":"no offset"}]';
IF (SELECT CoveredThroughUtc FROM focus.ObservationFeedReceipt WHERE Feed = 'lifecycle_events') <> '2026-10-26T20:00:00'
    THROW 50012, 'watermark not capped at the as-of', 1;
IF (SELECT COUNT(*) FROM focus.vObservationCoverage WHERE Usable = 1) <> 5 THROW 50013, 'coverage view wrong', 1;
BEGIN TRY
    DECLARE @op2 varbinary(max) = CONVERT(varbinary(max), '{"run":"OBR-0"}');
    DECLARE @os2 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @op2), 2));
    EXEC focus.usp_RecordObservationRun @ObservationRunId = 'OBR-0', @ScopeKey = N'SITE=DEMO;PROGRAM=787', @AsOfUtc = '2026-10-26T19:00:00',
         @Mode = 'FIXTURE', @ContentSha = @os2, @Payload = @op2, @FeedReceiptsJson = @rj, @ExpectedHeadVersion = 1, @NowUtc = @now;
    THROW 50014, 'expected forward-only head', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51503 THROW; PRINT 'observation head forward-only ok'; END CATCH;
PRINT 'observation run ok';

-- ---------------------------------------------------------------- evaluation append + team-shift row + job record
-- D-27: B0 200, amendment 50 -> B 250; E 100 (UNIT-A2) -> D 150; Cp 100 (UNIT-A1) ; AM1 missed? (excused only A2)
-- Here: done A1 (100), excused A2 (100), AM1 missed (50) -> planned 250 = B, done 100 = Cp, excused 100 = E, U = 0.
DECLARE @ev varbinary(max) = CONVERT(varbinary(max), '{"evidence":"E1"}');
DECLARE @evs char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @ev), 2));
DECLARE @evz varbinary(max) = COMPRESS(@ev);
DECLARE @pl varbinary(max) = CONVERT(varbinary(max), '{"evaluation":"EVL-1"}');
DECLARE @pls char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @pl), 2));
DECLARE @comp varbinary(max) = CONVERT(varbinary(max), '{"B":{"num":250,"den":1}}');
DECLARE @compb64 varchar(max) = CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@comp"))', 'varchar(max)');
DECLARE @row nvarchar(max) = N'{"scope_key":"SITE=DEMO;PROGRAM=787","team":"PROD-A","shift_id":"DEMO:2026-10-26:S1","production_day":"2026-10-26",'
  + N'"shift_number":1,"window_start_utc":"2026-10-26T10:00:00","window_end_utc":"2026-10-26T18:30:00","superintendent":"Supt-1",'
  + N'"business_unit":"DEMO-787","status":"demonstration","evaluation_id":"EVL-1","revision":1,"goal_id":"GOAL-A",'
  + N'"plan_of_record_id":"PLN-' + REPLICATE('7',64) + N'","plan_finalized_after_shift_start":false,"policy_sha":"' + @h64 + N'",'
  + N'"b0":200,"b":250,"e":100,"d":150,"cp":100,"u":0,"uc":0,"o":0,"score":66.7,"grade":"F","components_b64":"' + @compb64 + N'",'
  + N'"evaluated_at_utc":"2026-10-26T20:00:00"}';
DECLARE @jobs nvarchar(max) = N'[{"seq":0,"soi":"A1","job_id":"JOB-1","line_number":1301,"phase_kind":"WORK","phase_ordinal":0,"minutes":100,"outcome":"done","origin":"planned","out_of_sequence":false},'
  + N'{"seq":1,"soi":"A2","job_id":"JOB-2","line_number":1301,"phase_kind":"WORK","phase_ordinal":0,"minutes":100,"outcome":"excused","origin":"planned","out_of_sequence":false,"causes":"CAPACITY_SHORTAGE"},'
  + N'{"seq":2,"soi":"B1","job_id":"JOB-3","line_number":1302,"phase_kind":"WORK","phase_ordinal":0,"minutes":50,"outcome":"missed","origin":"added","out_of_sequence":false,"causes":"NO_REASON_ON_RECORD"}]';
DECLARE @bad nvarchar(max) = REPLACE(@jobs, N'"minutes":50', N'"minutes":49');
BEGIN TRY   -- a job record that does not add up to B/Cp/E/U is refused and nothing is written
    EXEC focus.usp_AppendEvaluation @ScopeKey = N'SITE=DEMO;PROGRAM=787', @SeriesKey = 'GOAL:PROD-A:DEMO:2026-10-26:S1', @ExpectedVersion = 0,
         @EvaluationId = 'EVL-1', @Kind = 'GOAL', @Revision = 1, @GoalId = 'GOAL-A', @Team = N'PROD-A', @ShiftId = 'DEMO:2026-10-26:S1',
         @CutoffUtc = '2026-10-26T20:00:00', @KnowledgeTimeUtc = '2026-10-26T20:00:00', @PolicyId = @pol,
         @PolicySha = @h64, @PolicyStatus = 'DEMONSTRATION', @GoalSetSha = @h64, @EvidenceSha = @evs, @EvidencePayloadGzip = @evz,
         @EvidenceRetentionDays = 90, @Status = 'demonstration', @Score = 66.7, @Grade = 'F', @B0Display = 200, @BDisplay = 250,
         @EDisplay = 100, @DDisplay = 150, @CpDisplay = 100, @UDisplay = 0, @UcDisplay = 0, @ODisplay = 0, @ContentSha = @pls,
         @Payload = @pl, @NowUtc = @now, @TeamShiftRowJson = @row, @JobOutcomesJson = @bad;
    THROW 50015, 'expected JOB_RECORD_DOES_NOT_ADD_UP', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51812 THROW; PRINT 'job record add-up rule ok'; END CATCH;
IF EXISTS (SELECT 1 FROM focus.Evaluation) THROW 50016, 'failed append left rows behind', 1;
EXEC focus.usp_AppendEvaluation @ScopeKey = N'SITE=DEMO;PROGRAM=787', @SeriesKey = 'GOAL:PROD-A:DEMO:2026-10-26:S1', @ExpectedVersion = 0,
     @EvaluationId = 'EVL-1', @Kind = 'GOAL', @Revision = 1, @GoalId = 'GOAL-A', @Team = N'PROD-A', @ShiftId = 'DEMO:2026-10-26:S1',
     @CutoffUtc = '2026-10-26T20:00:00', @KnowledgeTimeUtc = '2026-10-26T20:00:00', @PolicyId = @pol,
     @PolicySha = @h64, @PolicyStatus = 'DEMONSTRATION', @GoalSetSha = @h64, @EvidenceSha = @evs, @EvidencePayloadGzip = @evz,
     @EvidenceRetentionDays = 90, @Status = 'demonstration', @Score = 66.7, @Grade = 'F', @B0Display = 200, @BDisplay = 250,
     @EDisplay = 100, @DDisplay = 150, @CpDisplay = 100, @UDisplay = 0, @UcDisplay = 0, @ODisplay = 0, @ContentSha = @pls,
     @Payload = @pl, @NowUtc = @now, @TeamShiftRowJson = @row, @JobOutcomesJson = @jobs;
-- identical inputs again: no-op (no second revision)
EXEC focus.usp_AppendEvaluation @ScopeKey = N'SITE=DEMO;PROGRAM=787', @SeriesKey = 'GOAL:PROD-A:DEMO:2026-10-26:S1', @ExpectedVersion = 1,
     @EvaluationId = 'EVL-1b', @Kind = 'GOAL', @Revision = 2, @SupersedesEvaluationId = 'EVL-1', @GoalId = 'GOAL-A', @Team = N'PROD-A',
     @ShiftId = 'DEMO:2026-10-26:S1', @CutoffUtc = '2026-10-26T21:00:00', @KnowledgeTimeUtc = '2026-10-26T21:00:00',
     @PolicyId = @pol, @PolicySha = @h64, @PolicyStatus = 'DEMONSTRATION', @GoalSetSha = @h64, @EvidenceSha = @evs,
     @EvidencePayloadGzip = @evz, @EvidenceRetentionDays = 90, @Status = 'demonstration', @Score = 66.7, @Grade = 'F',
     @ContentSha = @pls, @Payload = @pl, @NowUtc = @now;
IF (SELECT COUNT(*) FROM focus.Evaluation) <> 1 THROW 50017, 'unchanged evidence appended a revision', 1;
IF (SELECT COUNT(*) FROM focus.JobOutcome) <> 3 THROW 50018, 'job record not written', 1;
IF (SELECT Superintendent FROM focus.TeamShiftPerformance WHERE Team = N'PROD-A') <> N'Supt-1' THROW 50019, 'row not written', 1;
BEGIN TRY   -- a stale head version is refused
    DECLARE @ev2 varbinary(max) = CONVERT(varbinary(max), '{"evidence":"E2"}');
    DECLARE @evs2 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @ev2), 2));
    DECLARE @evz2 varbinary(max) = COMPRESS(@ev2);
    EXEC focus.usp_AppendEvaluation @ScopeKey = N'SITE=DEMO;PROGRAM=787', @SeriesKey = 'GOAL:PROD-A:DEMO:2026-10-26:S1', @ExpectedVersion = 0,
         @EvaluationId = 'EVL-2', @Kind = 'GOAL', @Revision = 2, @SupersedesEvaluationId = 'EVL-1', @GoalId = 'GOAL-A', @Team = N'PROD-A',
         @ShiftId = 'DEMO:2026-10-26:S1', @CutoffUtc = '2026-10-26T22:00:00', @KnowledgeTimeUtc = '2026-10-26T22:00:00',
         @PolicyId = @pol, @PolicySha = @h64, @PolicyStatus = 'DEMONSTRATION', @GoalSetSha = @h64, @EvidenceSha = @evs2,
         @EvidencePayloadGzip = @evz2, @EvidenceRetentionDays = 90, @Status = 'demonstration', @Score = 70.0, @Grade = 'C',
         @ContentSha = @pls, @Payload = @pl, @NowUtc = @now;
    THROW 50020, 'expected HEAD_MOVED', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51801 THROW; PRINT 'evaluation HEAD_MOVED ok'; END CATCH;
BEGIN TRY   -- a new GOAL revision without its team-shift row is refused
    DECLARE @ev3 varbinary(max) = CONVERT(varbinary(max), '{"evidence":"E3"}');
    DECLARE @evs3 char(64) = LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @ev3), 2));
    DECLARE @evz3 varbinary(max) = COMPRESS(@ev3);
    EXEC focus.usp_AppendEvaluation @ScopeKey = N'SITE=DEMO;PROGRAM=787', @SeriesKey = 'GOAL:PROD-A:DEMO:2026-10-26:S1', @ExpectedVersion = 1,
         @EvaluationId = 'EVL-3', @Kind = 'GOAL', @Revision = 2, @SupersedesEvaluationId = 'EVL-1', @GoalId = 'GOAL-A', @Team = N'PROD-A',
         @ShiftId = 'DEMO:2026-10-26:S1', @CutoffUtc = '2026-10-26T22:00:00', @KnowledgeTimeUtc = '2026-10-26T22:00:00',
         @PolicyId = @pol, @PolicySha = @h64, @PolicyStatus = 'DEMONSTRATION', @GoalSetSha = @h64, @EvidenceSha = @evs3,
         @EvidencePayloadGzip = @evz3, @EvidenceRetentionDays = 90, @Status = 'demonstration', @Score = 70.0, @Grade = 'C',
         @ContentSha = @pls, @Payload = @pl, @NowUtc = @now;
    THROW 50025, 'expected ROW_REQUIRED', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51809 THROW; PRINT 'evaluation ROW_REQUIRED ok'; END CATCH;
IF (SELECT Version FROM focus.EvaluationHead WHERE SeriesKey = 'GOAL:PROD-A:DEMO:2026-10-26:S1') <> 1 THROW 50026, 'refused revision moved the head', 1;
BEGIN TRY   -- evaluations are immutable (generated trigger)
    UPDATE focus.Evaluation SET Score = 100 WHERE EvaluationId = 'EVL-1';
    THROW 50021, 'expected immutability trigger', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() BETWEEN 51850 AND 51899 PRINT 'evaluation immutable ok' ELSE THROW; END CATCH;
BEGIN TRY   -- evidence cannot be deleted outside a retention purge
    DELETE focus.EvaluationEvidence;
    THROW 50022, 'expected evidence guard', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 51821 THROW; PRINT 'evidence guard ok'; END CATCH;
IF (SELECT DetailsExpired FROM focus.vCurrentEvaluation WHERE EvaluationId = 'EVL-1') <> 0 THROW 50023, 'details flag wrong', 1;
PRINT 'evaluation ok';
-- ---------------------------------------------------------------- recognition stream and badges (stage 23 storage rules)
DECLARE @rp varbinary(max) = CONVERT(varbinary(max), '{"units":["UNIT-A1"]}');
INSERT focus.RecognitionEvent (RecognitionEventId, ScopeKey, DedupeKey, BaseKey, EventType, Team, GoalId, ValueDisplay, Revision, PolicyId, CreatedAtUtc, Payload)
VALUES ('REC-1', N'SITE=DEMO;PROGRAM=787', 'completion:UNIT-A1#r1', 'completion:UNIT-A1', 'completion_credited', N'PROD-A', 'GOAL-A', 60, 1, @pol, @now, @rp);
INSERT focus.RecognitionEvent (RecognitionEventId, ScopeKey, DedupeKey, BaseKey, EventType, Team, GoalId, ValueDisplay, Revision, SupersedesRecognitionEventId, PolicyId, CreatedAtUtc, Payload)
VALUES ('REC-2', N'SITE=DEMO;PROGRAM=787', 'correction:completion:UNIT-A1#r1', 'correction:completion:UNIT-A1#r1', 'correction_applied', N'PROD-A', 'GOAL-A', -60, 1, 'REC-1', @pol, @now, @rp);
BEGIN TRY   -- an award is reversed at most once
    INSERT focus.RecognitionEvent (RecognitionEventId, ScopeKey, DedupeKey, BaseKey, EventType, Team, GoalId, ValueDisplay, Revision, SupersedesRecognitionEventId, PolicyId, CreatedAtUtc, Payload)
    VALUES ('REC-3', N'SITE=DEMO;PROGRAM=787', 'correction:completion:UNIT-A1#r1x', 'correction:completion:UNIT-A1#r1', 'correction_applied', N'PROD-A', 'GOAL-A', -60, 1, 'REC-1', @pol, @now, @rp);
    THROW 50030, 'expected reversed-once violation', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() NOT IN (2601, 2627) THROW; PRINT 'recognition reversed once ok'; END CATCH;
BEGIN TRY   -- the same dedupe key twice
    INSERT focus.RecognitionEvent (RecognitionEventId, ScopeKey, DedupeKey, BaseKey, EventType, Team, GoalId, ValueDisplay, Revision, PolicyId, CreatedAtUtc, Payload)
    VALUES ('REC-4', N'SITE=DEMO;PROGRAM=787', 'completion:UNIT-A1#r1', 'completion:UNIT-A1', 'completion_credited', N'PROD-A', 'GOAL-A', 60, 1, @pol, @now, @rp);
    THROW 50031, 'expected dedupe violation', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() NOT IN (2601, 2627) THROW; PRINT 'recognition dedupe ok'; END CATCH;
BEGIN TRY   -- negative values only on corrections
    INSERT focus.RecognitionEvent (RecognitionEventId, ScopeKey, DedupeKey, BaseKey, EventType, Team, GoalId, ValueDisplay, Revision, PolicyId, CreatedAtUtc, Payload)
    VALUES ('REC-5', N'SITE=DEMO;PROGRAM=787', 'gate:UNIT-A1#r1', 'gate:UNIT-A1', 'gate_recovery', N'PROD-A', 'GOAL-A', -1, 1, @pol, @now, @rp);
    THROW 50032, 'expected positive-value CHECK', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 547 THROW; PRINT 'recognition positive ok'; END CATCH;
IF (SELECT XpDisplay FROM focus.vTeamXp WHERE ScopeKey = N'SITE=DEMO;PROGRAM=787' AND Team = N'PROD-A') <> 0 THROW 50033, 'team XP after reversal is not 0', 1;
BEGIN TRY   -- a revocation is a later revision that supersedes the award
    INSERT focus.BadgeAward (BadgeAwardId, ScopeKey, DedupeKey, Badge, Team, Period, Revision, Revoked, AwardedAtUtc, Payload)
    VALUES ('BDG-1', N'SITE=DEMO;PROGRAM=787', 'badge:Recovery:PROD-A:DEMO:2026-10-26:S1#r1', 'Recovery', N'PROD-A', 'DEMO:2026-10-26:S1', 1, 1, @now, @rp);
    THROW 50034, 'expected revocation CHECK', 1;
END TRY BEGIN CATCH IF XACT_STATE() <> 0 ROLLBACK; IF ERROR_NUMBER() <> 547 THROW; PRINT 'badge revocation rule ok'; END CATCH;
PRINT 'recognition ok';
PRINT 'ALL SCORING SMOKE TESTS PASSED';
