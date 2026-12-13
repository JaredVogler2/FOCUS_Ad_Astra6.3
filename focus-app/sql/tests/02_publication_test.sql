-- 02_publication_test.sql — proves the acceptance protocol on the real engine (A48, A51, A52, A87-in-DB, A98-in-DB).
-- requires: 01_source_runs_test.sql
-- (uses its policy row and the COMPLETE fixture run RUN-111…)
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @asg1 varchar(80) = 'ASG-' + REPLICATE('1', 64);
DECLARE @cnd1 varchar(80) = 'CND-' + REPLICATE('1', 64);
DECLARE @cnd2 varchar(80) = 'CND-' + REPLICATE('2', 64);
DECLARE @cnd4 varchar(80) = 'CND-' + REPLICATE('4', 64);
DECLARE @ds6 varchar(80) = 'DS-' + REPLICATE('6', 64);
DECLARE @goal1 varchar(80) = 'GOAL-' + REPLICATE('1', 64);
DECLARE @job1 varchar(80) = 'JOB-' + REPLICATE('1', 64);
DECLARE @per1 varchar(80) = 'PER-' + REPLICATE('1', 64);
DECLARE @phs1 varchar(80) = 'PHS-' + REPLICATE('1', 64);
DECLARE @pln1 varchar(80) = 'PLN-' + REPLICATE('1', 64);
DECLARE @pln4 varchar(80) = 'PLN-' + REPLICATE('4', 64);
DECLARE @pola varchar(80) = 'POL-' + REPLICATE('a', 64);
DECLARE @run1 varchar(80) = 'RUN-' + REPLICATE('1', 64);
DECLARE @run4 varchar(80) = 'RUN-' + REPLICATE('4', 64);
DECLARE @snp1 varchar(80) = 'SNP-' + REPLICATE('1', 64);
DECLARE @snp4 varchar(80) = 'SNP-' + REPLICATE('4', 64);
DECLARE @stg1 varchar(80) = 'STG-' + REPLICATE('1', 64);
DECLARE @stg4 varchar(80) = 'STG-' + REPLICATE('4', 64);
DECLARE @stg9 varchar(80) = 'STG-' + REPLICATE('9', 64);
DECLARE @val1 varchar(80) = 'VAL-' + REPLICATE('1', 64);
DECLARE @val2 varchar(80) = 'VAL-' + REPLICATE('2', 64);
DECLARE @val3 varchar(80) = 'VAL-' + REPLICATE('3', 64);
DECLARE @val4 varchar(80) = 'VAL-' + REPLICATE('4', 64);
DECLARE @val5 varchar(80) = 'VAL-' + REPLICATE('5', 64);
DECLARE @val6 varchar(80) = 'VAL-' + REPLICATE('6', 64);
DECLARE @val9 varchar(80) = 'VAL-' + REPLICATE('9', 64);
DECLARE @h0 char(64) = REPLICATE('0', 64);
DECLARE @h1 char(64) = REPLICATE('1', 64);
DECLARE @h6 char(64) = REPLICATE('6', 64);
DECLARE @h7 char(64) = REPLICATE('7', 64);
DECLARE @h8 char(64) = REPLICATE('8', 64);
DECLARE @h9 char(64) = REPLICATE('9', 64);
DECLARE @ha char(64) = REPLICATE('a', 64);
DECLARE @hb char(64) = REPLICATE('b', 64);
DECLARE @hc char(64) = REPLICATE('c', 64);
DECLARE @hf char(64) = REPLICATE('f', 64);
DECLARE @tamperGz varbinary(max) = COMPRESS(CAST('{"tampered":true}' AS varbinary(max)));
DECLARE @scope nvarchar(128) = N'SITE=DEMO;PROGRAM=787', @pol varchar(80) = @pola;
DECLARE @snp varchar(80) = @snp1, @cnd varchar(80) = @cnd1;
DECLARE @stg varchar(80) = @stg1, @pln varchar(80) = @pln1;
DECLARE @payload varbinary(max) = CAST('{"assignments":[],"purpose":"EXECUTABLE"}' AS varbinary(max));
DECLARE @sha char(64) = focus.ufn_Sha256Hex(@payload), @gz varbinary(max) = COMPRESS(@payload);
DECLARE @r bit, @v bigint, @msg nvarchar(4000);

INSERT focus.Snapshot (SnapshotId, SourceRunId, PolicyId, Namespace, BaseSnapshotId, CensusAircraft, CensusJobs, AdmittedJobs, BlockedJobs,
                       QuarantinedJobs, ExcludedJobs, ContentSha, PayloadGzip)
VALUES (@snp, @run1, @pol, 'FIXTURE', NULL, 1, 3, 2, 1, 0, 0, @hf, COMPRESS(CAST('{"snapshot":1}' AS varbinary(max))));
INSERT focus.CandidatePlan (CandidateId, SnapshotId, PolicyId, Purpose, Mode, AlgorithmVersion, StopReason, SolverStatus, GlobalOptimalityProven,
                            Seed, BudgetSeconds, ElapsedMs, AircraftTotal, CostKnownAircraft, CostUnknownAircraft, NvaMinutes, OvertimeMinutes,
                            CrewChanges, UnplacedForCapacity, DefendedCommitments, ExactCommitments, CostSteering, ContentSha, PayloadGzip)
VALUES (@cnd, @snp, @pol, 'EXECUTABLE', 'FULL_SOLVE', 'test', 'MOVE_LIMIT', 'DISABLED', 0, 2601027, 30, 10, 1, 1, 0, 0, 0, 0, 0, 0, 0, 'full', @sha, @gz),
       (@cnd2, @snp, @pol, 'EXECUTABLE', 'FULL_SOLVE', 'test', 'MOVE_LIMIT', 'DISABLED', 0, 2601027, 30, 10, 1, 1, 0, 0, 0, 0, 0, 0, 0, 'full', @sha, @gz);

-- staging needs FINAL and DETACHED receipts for exactly these bytes
EXEC focus.usp_RecordValidation @val1, @cnd, NULL, 'FINAL', @hf, @ha, @sha, 'v-test', 9, 0, 0, 0, 0x7B7D, N'[]', '2026-10-26T09:45:00';
BEGIN TRY
    EXEC focus.usp_StagePlan @stg, @cnd, @scope, 'EXECUTABLE', @ha, 'S1:1', @sha, @gz, '2026-10-26T09:46:00', @r OUTPUT;
    THROW 59101, 'TEST FAILED: staged without a DETACHED receipt', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51607 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51607, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59102, @msg, 1; END;
END CATCH;
EXEC focus.usp_RecordValidation @val2, @cnd, NULL, 'DETACHED', @hf, @ha, @sha, 'v-test', 9, 0, 0, 0, 0x7B7D, N'[]', '2026-10-26T09:45:30';

-- a violation count that disagrees with the rows is refused
BEGIN TRY
    EXEC focus.usp_RecordValidation @val9, @cnd2, NULL, 'FINAL', @hf, @ha, @sha, 'v-test', 9, 0, 0, 2, 0x7B7D,
         N'[{"Seq":1,"CheckId":"V6","Code":"PERSON_OVERLAP","EntityKind":"PERSON","EntityId":"PER-x","Detail":"overlap"}]', '2026-10-26T09:45:00';
    THROW 59103, 'TEST FAILED: inconsistent violation count accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51603 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51603, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59104, @msg, 1; END;
END CATCH;

-- bytes that do not hash to the declared sha are refused
BEGIN TRY
    EXEC focus.usp_StagePlan @stg9, @cnd, @scope, 'EXECUTABLE', @ha, 'S1:bad', @sha,
         @tamperGz, '2026-10-26T09:46:00', @r OUTPUT;
    THROW 59105, 'TEST FAILED: tampered payload staged', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51611 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51611, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59106, @msg, 1; END;
END CATCH;

EXEC focus.usp_StagePlan @stg, @cnd, @scope, 'EXECUTABLE', @ha, 'S1:1', @sha, @gz, '2026-10-26T09:46:00', @r OUTPUT;
IF @r <> 0 THROW 59107, 'TEST FAILED: first stage reported as replay', 1;
EXEC focus.usp_StagePlan @stg, @cnd, @scope, 'EXECUTABLE', @ha, 'S1:1', @sha, @gz, '2026-10-26T09:46:00', @r OUTPUT;
IF @r <> 1 THROW 59108, 'TEST FAILED: identical stage must replay', 1;
PRINT 'PASS stage requires FINAL+DETACHED, exact sha, idempotent replay';

-- acceptance needs a clean READBACK receipt for exactly the staged bytes
DECLARE @goalPayload varbinary(max) = CAST('{"goal":"PROD-A S1"}' AS varbinary(max));
DECLARE @b64 varchar(max) = CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@goalPayload"))', 'varchar(max)');
DECLARE @goals nvarchar(max) = CONCAT(N'[{"GoalId":"GOAL-', @h1, N'","Team":"PROD-A","ShiftId":"DEMO:2026-10-26:S1","ShiftDate":"2026-10-26",',
    N'"ShiftNumber":1,"WindowStartUtc":"2026-10-26T10:00:00","WindowEndUtc":"2026-10-26T18:30:00","OvertimeEndUtc":"2026-10-26T19:30:00",',
    N'"OriginalPersonMinutesDisplay":200,"UnitCount":1,"MembershipSha":"', @h7, N'","PayloadB64":"', @b64, N'"}]');
DECLARE @units nvarchar(max) = CONCAT(N'[{"GoalId":"GOAL-', @h1, N'","UnitSeq":1,"UnitId":"UNIT-', @h1,
    N'","JobId":"JOB-', @h1, N'","PhaseId":"PHS-', @h1, N'","PhaseKind":"WORK","SegmentOrdinal":null,"LineNumber":1301,',
    N'"Soi":"DEMO-ORDER01","StandardPersonMinutesDisplay":200,"GateBasis":"already_grace_adjusted_proxy","EffectiveGateDate":null,"BehindFactorDisplay":null,"RecognitionValueDisplay":null}]');
BEGIN TRY
    EXEC focus.usp_AcceptPlan @pln, @stg, @val3, @scope, 'EXECUTABLE', @sha, 'FOCUS_PLAN_V1', 'TEST-fixture-1', 0x01,
         @h8, N'signer', 0x7B7D, '2026-10-26', 1, @goals, @units, '2026-10-26T09:50:00';
    THROW 59109, 'TEST FAILED: accepted without a READBACK receipt', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51622 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51622, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59110, @msg, 1; END;
END CATCH;
EXEC focus.usp_RecordValidation @val3, @cnd, @stg, 'READBACK', @hf, @ha, @sha, 'v-test', 9, 0, 0, 0, 0x7B7D, N'[]', '2026-10-26T09:47:00';
EXEC focus.usp_AcceptPlan @pln, @stg, @val3, @scope, 'EXECUTABLE', @sha, 'FOCUS_PLAN_V1', 'TEST-fixture-1', 0x01,
     @h8, N'signer', 0x7B7D, '2026-10-26', 1, @goals, @units, '2026-10-26T09:50:00';
EXEC focus.usp_AcceptPlan @pln, @stg, @val3, @scope, 'EXECUTABLE', @sha, 'FOCUS_PLAN_V1', 'TEST-fixture-1', 0x01,
     @h8, N'signer', 0x7B7D, '2026-10-26', 1, @goals, @units, '2026-10-26T09:50:00';            -- recovery replay
IF (SELECT focus.ufn_Sha256Hex(Payload) FROM focus.FrozenGoal WHERE GoalId = @goal1) <> focus.ufn_Sha256Hex(@goalPayload)
    THROW 59111, 'TEST FAILED: goal payload bytes changed in transit (base64 path)', 1;
IF NOT EXISTS (SELECT 1 FROM focus.GoalUnit WHERE GoalId = @goal1 AND GateBasis = 'already_grace_adjusted_proxy')
    THROW 59124, 'TEST FAILED: recognition basis did not survive acceptance', 1;
IF EXISTS (SELECT 1 FROM focus.PlanHead WHERE ScopeKey = @scope) THROW 59112, 'TEST FAILED: head moved before finalize', 1;
PRINT 'PASS accept requires clean READBACK; exact bytes; replay; head not moved';

-- finalize: the read model must match the manifest; head last with expected version
INSERT focus.PlanProjectionManifest (PlanId, ProjectionVersion, RowCountsJson, ManifestSha, SignatureDomain, KeyId, Signature, WrittenAtUtc)
VALUES (@pln, 1, N'{"PlanAssignment":1,"PlanCrewMember":1,"PlanDuty":1,"PlanJobDisposition":1,"PlanAircraftOutcome":1,"CommitmentResult":0}',
        @h8, 'FOCUS_DISPLAY_V1', 'TEST-fixture-1', 0x02, '2026-10-26T09:50:01');
INSERT focus.PlanAssignment (PlanId, AssignmentId, JobId, PhaseId, PhaseKind, SegmentOrdinal, LineNumber, Soi, Team, ShiftId, ShiftDate, ShiftNumber,
                             StartUtc, EndUtc, ElapsedMinutes, StandardPersonMinutesDisplay, DurationBasis, CrewSize, Conditional)
VALUES (@pln, @asg1, @job1, @phs1, 'WORK', 1, 1301, 'DEMO-ORDER01', N'PROD-A',
        'DEMO:2026-10-26:S1', '2026-10-26', 1, '2026-10-26T10:15:00', '2026-10-26T12:15:00', 120, 240, 'FLOW_STANDARD', 2, 0);
INSERT focus.PlanCrewMember (PlanId, AssignmentId, PersonId, RoleCode, IsSynthetic, QualificationSha)
VALUES (@pln, @asg1, @per1, 'MECHANIC', 0, @h6);
INSERT focus.PlanDuty (PlanId, PersonId, DutySeq, Kind, StartUtc, EndUtc, ShiftId, AssignmentId, RegularMinutes, OvertimeMinutes)
VALUES (@pln, @per1, 1, 'WORK', '2026-10-26T10:15:00', '2026-10-26T12:15:00', 'DEMO:2026-10-26:S1', @asg1, 120, 0);
INSERT focus.PlanJobDisposition (PlanId, JobId, LineNumber, Soi, Team, Disposition, ReleaseUtc)
VALUES (@pln, @job1, 1301, 'DEMO-ORDER01', N'PROD-A', 'SCHEDULED', '2026-10-26T12:15:00');
BEGIN TRY
    EXEC focus.usp_FinalizePlanAcceptance @pln, 0, '2026-10-26T09:50:02', @v OUTPUT;
    THROW 59113, 'TEST FAILED: finalized with a missing read-model row', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51617 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51617, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59114, @msg, 1; END;
END CATCH;
INSERT focus.PlanAircraftOutcome (PlanId, LineNumber, CustomerCode, MinorModel, DueUtc, FinishUtc, FinishState, MinutesLate, RateAuthority,
                                  DailyRateCentsDisplay, CostState, CriticalityState, CriticalityDisplay, OpenJobs, UnplannedOpenJobs)
VALUES (@pln, 1301, 'DEMO', '9', '2026-10-31T04:00:00', '2026-10-26T12:15:00', 'KNOWN', 0, 'ASSUMED', 6524786.00, 'KNOWN', 'ON_TIME', 0, 1, 0);
BEGIN TRY
    EXEC focus.usp_FinalizePlanAcceptance @pln, 5, '2026-10-26T09:50:02', @v OUTPUT;
    THROW 59115, 'TEST FAILED: stale expected head version accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51623 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51623, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59116, @msg, 1; END;
END CATCH;
EXEC focus.usp_FinalizePlanAcceptance @pln, 0, '2026-10-26T09:50:02', @v OUTPUT;
IF @v <> 1 OR (SELECT PlanId FROM focus.vCurrentPlan WHERE ScopeKey = @scope AND Purpose = 'EXECUTABLE') <> @pln
    THROW 59117, 'TEST FAILED: head not at the accepted plan', 1;
PRINT 'PASS finalize checks the read model and moves the head last';

-- accepted history is immutable
BEGIN TRY
    UPDATE focus.PublishedPlan SET AcceptedBy = N'someone else' WHERE PlanId = @pln;
    THROW 59118, 'TEST FAILED: PublishedPlan was updated', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() NOT BETWEEN 51650 AND 51699 BEGIN SET @msg = CONCAT('TEST FAILED: expected an immutability error, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59119, @msg, 1; END;
END CATCH;
BEGIN TRY
    DELETE focus.GoalUnit WHERE GoalId IN (SELECT GoalId FROM focus.FrozenGoal WHERE PlanId = @pln);
    THROW 59120, 'TEST FAILED: a frozen earning unit was deleted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() NOT BETWEEN 51650 AND 51699 BEGIN SET @msg = CONCAT('TEST FAILED: expected an immutability error, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59121, @msg, 1; END;
END CATCH;
PRINT 'PASS accepted plans and frozen goal units are immutable (and FKs protect goal rows)';

-- a TEST- key can never accept a LIVE executable plan
DECLARE @liveRun varchar(80) = @run4, @liveSnp varchar(80) = @snp4, @liveCnd varchar(80) = @cnd4;
DECLARE @liveStg varchar(80) = @stg4;
EXEC focus.usp_BeginSourceRun @liveRun, @scope, 'live:2026-10-26:S2', 'LIVE', '2026-10-26T18:10:00', @pol, 'test-ref', N'test', @r OUTPUT;
INSERT focus.SourceDataset (SourceDatasetId, SourceRunId, DatasetName, SourceObject, Mandatory, ReceiptStatus, RowsCaptured, QuerySha, SchemaSha,
                            ContentSha, CapturedAtUtc, CompleteReceipt, PayloadGzip)
VALUES (@ds6, @liveRun, 'cs_windows', N'WEB_APP.FOCUS_CS_WINDOWS', 1, 'CERTIFIED_EMPTY', 0, @hb, @hc,
        @h0, '2026-10-26T18:11:00', 0x7B7D, NULL);
EXEC focus.usp_CompleteSourceRun @liveRun, 'e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4', 0x7B7D, 0.2;
INSERT focus.Snapshot (SnapshotId, SourceRunId, PolicyId, Namespace, BaseSnapshotId, CensusAircraft, CensusJobs, AdmittedJobs, BlockedJobs,
                       QuarantinedJobs, ExcludedJobs, ContentSha, PayloadGzip)
VALUES (@liveSnp, @liveRun, @pol, 'LIVE', NULL, 1, 1, 1, 0, 0, 0, @hf, COMPRESS(CAST('{"snapshot":4}' AS varbinary(max))));
INSERT focus.CandidatePlan (CandidateId, SnapshotId, PolicyId, Purpose, Mode, AlgorithmVersion, StopReason, SolverStatus, GlobalOptimalityProven,
                            Seed, BudgetSeconds, ElapsedMs, AircraftTotal, CostKnownAircraft, CostUnknownAircraft, NvaMinutes, OvertimeMinutes,
                            CrewChanges, UnplacedForCapacity, DefendedCommitments, ExactCommitments, CostSteering, ContentSha, PayloadGzip)
VALUES (@liveCnd, @liveSnp, @pol, 'EXECUTABLE', 'FULL_SOLVE', 'test', 'MOVE_LIMIT', 'DISABLED', 0, 1, 30, 10, 1, 1, 0, 0, 0, 0, 0, 0, 0, 'full', @sha, @gz);
EXEC focus.usp_RecordValidation @val4, @liveCnd, NULL, 'FINAL', @hf, @ha, @sha, 'v-test', 9, 0, 0, 0, 0x7B7D, N'[]', '2026-10-26T18:15:00';
EXEC focus.usp_RecordValidation @val5, @liveCnd, NULL, 'DETACHED', @hf, @ha, @sha, 'v-test', 9, 0, 0, 0, 0x7B7D, N'[]', '2026-10-26T18:15:00';
EXEC focus.usp_StagePlan @liveStg, @liveCnd, @scope, 'EXECUTABLE', @ha, 'live-S2', @sha, @gz, '2026-10-26T18:16:00', @r OUTPUT;
EXEC focus.usp_RecordValidation @val6, @liveCnd, @liveStg, 'READBACK', @hf, @ha, @sha, 'v-test', 9, 0, 0, 0, 0x7B7D, N'[]', '2026-10-26T18:17:00';
BEGIN TRY
    EXEC focus.usp_AcceptPlan @pln4, @liveStg, @val6, @scope, 'EXECUTABLE', @sha, 'FOCUS_PLAN_V1',
         'TEST-fixture-1', 0x01, @h9, N'signer', 0x7B7D, '2026-10-26', 2, N'[]', N'[]', '2026-10-26T18:18:00';
    THROW 59122, 'TEST FAILED: a TEST- key accepted a LIVE executable plan', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51612 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51612, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59123, @msg, 1; END;
END CATCH;
PRINT 'PASS fixture keys cannot accept live executable plans';
