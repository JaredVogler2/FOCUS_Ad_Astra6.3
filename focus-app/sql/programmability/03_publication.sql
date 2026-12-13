-- 03_publication.sql — the canonical acceptance protocol (hand-written; S08/S09)
--
--   1-3  final validation, canonical serialization, detached decode + validation        application (FINAL, DETACHED receipts)
--   4    private unsigned stage of the exact bytes                                       usp_StagePlan        (stager)
--   5    exact byte readback while the previous head is unchanged                        usp_ReadPlanStage    (stager)
--   6    independent readback validation from source                                     usp_RecordValidation (stager, READBACK)
--   7-8  sign exactly the readback-validated bytes; verify the signature                 application signer boundary (never SQL)
--   9    PublishedPlan + FrozenGoal + GoalUnit, no head move                             usp_AcceptPlan       (signer)
--   10   plan read model rows + signed projection manifest (bulk inserts)                signer (direct INSERT grants)
--   11   verify manifest and row counts, append PlanHeadHistory, move PlanHead LAST     usp_FinalizePlanAcceptance (signer)
--
-- The database enforces the order: a stage needs valid FINAL and DETACHED receipts for exactly its bytes; acceptance
-- needs a clean READBACK receipt for exactly the staged bytes; the head moves only after the read model matches its
-- manifest. A TEST- key can never accept a LIVE executable plan. Payloads cross the wire as base64 of the exact
-- canonical UTF-8 bytes (converting nvarchar JSON to varbinary would store UTF-16 and break every hash).
-- Error numbers 51601–51649 (51610/51611/51620–51623 are referenced by the reference docs).
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

CREATE OR ALTER FUNCTION focus.ufn_Base64ToBinary (@b64 varchar(max))
RETURNS varbinary(max)
WITH SCHEMABINDING
AS
BEGIN
    RETURN CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@b64"))', 'varbinary(max)');
END;
GO

CREATE OR ALTER FUNCTION focus.ufn_Sha256Hex (@bytes varbinary(max))
RETURNS char(64)
WITH SCHEMABINDING
AS
BEGIN
    RETURN LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', @bytes), 2));
END;
GO

-- Durable validation receipt + normalized violations. READBACK may only be recorded by the stager.
CREATE OR ALTER PROCEDURE focus.usp_RecordValidation
    @ValidationId varchar(80), @CandidateId varchar(80), @StageId varchar(80), @Kind varchar(16), @SnapshotSha char(64),
    @PolicySha char(64), @ContentSha char(64), @ValidatorVersion varchar(64), @ChecksRun int, @ChecksVacuous int,
    @RequiredSkips int, @Violations int, @ReceiptPayload varbinary(max), @ViolationsJson nvarchar(max), @NowUtc datetime2(6)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @Kind = 'READBACK' AND IS_ROLEMEMBER('focus_stager') = 0 AND IS_MEMBER('db_owner') = 0
        THROW 51601, 'READBACK_RECEIPT_REQUIRES_STAGER', 1;
    IF EXISTS (SELECT 1 FROM focus.ValidationReceipt WHERE ValidationId = @ValidationId)
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM focus.ValidationReceipt WHERE ValidationId = @ValidationId AND ContentSha = @ContentSha AND Kind = @Kind)
            THROW 51602, 'VALIDATION_ID_REUSED_WITH_DIFFERENT_CONTENT', 1;
        RETURN;                                              -- idempotent replay
    END;
    BEGIN TRANSACTION;
    INSERT focus.ValidationReceipt (ValidationId, CandidateId, StageId, Kind, SnapshotSha, PolicySha, ContentSha, ValidatorVersion,
                                    ChecksRun, ChecksVacuous, RequiredSkips, Violations, Valid, ReceiptPayload, CreatedAtUtc)
    VALUES (@ValidationId, @CandidateId, @StageId, @Kind, @SnapshotSha, @PolicySha, @ContentSha, @ValidatorVersion,
            @ChecksRun, @ChecksVacuous, @RequiredSkips, @Violations,
            CASE WHEN @Violations = 0 AND @RequiredSkips = 0 THEN 1 ELSE 0 END, @ReceiptPayload, @NowUtc);
    INSERT focus.ValidationViolation (ValidationId, Seq, CheckId, Code, EntityKind, EntityId, Detail)
    SELECT @ValidationId, v.Seq, v.CheckId, v.Code, v.EntityKind, v.EntityId, v.Detail
    FROM OPENJSON(ISNULL(@ViolationsJson, N'[]'))
         WITH (Seq int, CheckId varchar(16), Code varchar(64), EntityKind varchar(16), EntityId varchar(80), Detail nvarchar(400)) AS v;
    IF (SELECT COUNT(*) FROM focus.ValidationViolation WHERE ValidationId = @ValidationId) <> @Violations
        THROW 51603, 'VIOLATION_COUNT_MISMATCH: the receipt count and the violation rows disagree', 1;
    COMMIT TRANSACTION;
END;
GO

-- 4. Private unsigned stage. Idempotent per (ScopeKey, IdempotencyKey): identical bytes replay; different bytes conflict.
CREATE OR ALTER PROCEDURE focus.usp_StagePlan
    @StageId varchar(80), @CandidateId varchar(80), @ScopeKey nvarchar(128), @Purpose varchar(16), @PolicySha char(64),
    @IdempotencyKey varchar(128), @ContentSha char(64), @PayloadGzip varbinary(max), @NowUtc datetime2(6), @Replayed bit OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @existingId varchar(80), @existingSha char(64);
    SELECT @existingId = StageId, @existingSha = ContentSha FROM focus.PlanStage WITH (UPDLOCK, HOLDLOCK)
    WHERE ScopeKey = @ScopeKey AND IdempotencyKey = @IdempotencyKey;
    IF @existingId IS NOT NULL
    BEGIN
        IF @existingSha <> LOWER(@ContentSha) OR @existingId <> @StageId
            THROW 51610, 'STAGE_IDEMPOTENCY_CONFLICT: the key already holds different bytes', 1;
        SET @Replayed = 1;
        COMMIT TRANSACTION;
        RETURN;
    END;
    DECLARE @candidatePurpose varchar(16), @sourceRunId varchar(80);
    SELECT @candidatePurpose = c.Purpose, @sourceRunId = s.SourceRunId
    FROM focus.CandidatePlan AS c JOIN focus.Snapshot AS s ON s.SnapshotId = c.SnapshotId
    WHERE c.CandidateId = @CandidateId;
    IF @candidatePurpose IS NULL THROW 51604, 'CANDIDATE_NOT_FOUND', 1;
    IF @candidatePurpose NOT IN ('EXECUTABLE', 'FORECAST') OR @candidatePurpose <> @Purpose
        THROW 51605, 'PURPOSE_NOT_PUBLISHABLE: only EXECUTABLE or FORECAST candidates of the stated purpose can be staged', 1;
    IF NOT EXISTS (SELECT 1 FROM focus.ValidationReceipt WHERE CandidateId = @CandidateId AND Kind = 'FINAL' AND Valid = 1 AND ContentSha = LOWER(@ContentSha))
        THROW 51606, 'NO_VALID_FINAL_VALIDATION_FOR_THESE_BYTES', 1;
    IF NOT EXISTS (SELECT 1 FROM focus.ValidationReceipt WHERE CandidateId = @CandidateId AND Kind = 'DETACHED' AND Valid = 1 AND ContentSha = LOWER(@ContentSha))
        THROW 51607, 'NO_VALID_DETACHED_VALIDATION_FOR_THESE_BYTES', 1;
    IF focus.ufn_Sha256Hex(DECOMPRESS(@PayloadGzip)) <> LOWER(@ContentSha)
        THROW 51611, 'STAGE_PAYLOAD_SHA_MISMATCH: the decompressed payload does not hash to the declared sha', 1;
    INSERT focus.PlanStage (StageId, CandidateId, SourceRunId, ScopeKey, Purpose, PolicySha, IdempotencyKey, ContentSha, PayloadGzip, CreatedAtUtc)
    VALUES (@StageId, @CandidateId, @sourceRunId, @ScopeKey, @Purpose, @PolicySha, @IdempotencyKey, LOWER(@ContentSha), @PayloadGzip, @NowUtc);
    SET @Replayed = 0;
    COMMIT TRANSACTION;
END;
GO

-- 5. Exact readback of the staged bytes. The application decompresses, compares byte for byte and revalidates from source.
CREATE OR ALTER PROCEDURE focus.usp_ReadPlanStage @StageId varchar(80)
AS
BEGIN
    SET NOCOUNT ON;
    SELECT StageId, CandidateId, SourceRunId, ScopeKey, Purpose, PolicySha, ContentSha, PayloadGzip, CreatedAtUtc
    FROM focus.PlanStage WHERE StageId = @StageId;
END;
GO

-- 9. Accept: PublishedPlan + frozen goals + earning units in one transaction. The head does NOT move here.
--    @GoalsJson: [{"GoalId","Team","ShiftId","ShiftDate","ShiftNumber","WindowStartUtc","WindowEndUtc","OvertimeEndUtc",
--                  "OriginalPersonMinutesDisplay","UnitCount","MembershipSha","PayloadB64"}]
--    @UnitsJson: [{"GoalId","UnitSeq","UnitId","JobId","PhaseId","PhaseKind","SegmentOrdinal","LineNumber","Soi",
--                  "StandardPersonMinutesDisplay","GateBasis","EffectiveGateDate","BehindFactorDisplay","RecognitionValueDisplay"}]
CREATE OR ALTER PROCEDURE focus.usp_AcceptPlan
    @PlanId varchar(80), @StageId varchar(80), @ReadbackValidationId varchar(80), @ScopeKey nvarchar(128), @Purpose varchar(16),
    @ContentSha char(64), @SignatureDomain varchar(32), @KeyId varchar(64), @Signature varbinary(512), @ProjectionManifestSha char(64),
    @AcceptedBy nvarchar(128), @AcceptanceReceipt varbinary(max), @PlannedForShiftDate date, @PlannedForShiftNumber tinyint,
    @GoalsJson nvarchar(max), @UnitsJson nvarchar(max), @NowUtc datetime2(6)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'FOCUS_PUBLISH:' + @ScopeKey + N':' + @Purpose;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 51620, 'PUBLICATION_LOCK_UNAVAILABLE', 1;
    IF EXISTS (SELECT 1 FROM focus.PublishedPlan WHERE PlanId = @PlanId)
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM focus.PublishedPlan WHERE PlanId = @PlanId AND StageId = @StageId AND ContentSha = LOWER(@ContentSha))
            THROW 51608, 'PLAN_ID_REUSED_WITH_DIFFERENT_CONTENT', 1;
        COMMIT TRANSACTION;                                  -- recovery: the acceptance already committed
        RETURN;
    END;
    DECLARE @candidateId varchar(80), @sourceRunId varchar(80), @snapshotId varchar(80), @policyId varchar(80), @mode varchar(8);
    SELECT @candidateId = st.CandidateId, @sourceRunId = st.SourceRunId, @snapshotId = c.SnapshotId, @policyId = c.PolicyId, @mode = r.Mode
    FROM focus.PlanStage AS st
    JOIN focus.CandidatePlan AS c ON c.CandidateId = st.CandidateId
    JOIN focus.SourceRun AS r ON r.SourceRunId = st.SourceRunId
    WHERE st.StageId = @StageId AND st.ScopeKey = @ScopeKey AND st.Purpose = @Purpose AND st.ContentSha = LOWER(@ContentSha);
    IF @candidateId IS NULL THROW 51621, 'NO_STAGE_WITH_EXACTLY_THESE_BYTES', 1;
    IF NOT EXISTS (SELECT 1 FROM focus.ValidationReceipt WHERE ValidationId = @ReadbackValidationId AND StageId = @StageId
                   AND Kind = 'READBACK' AND ContentSha = LOWER(@ContentSha) AND Valid = 1)
        THROW 51622, 'NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES', 1;
    IF @SignatureDomain <> 'FOCUS_PLAN_V1' THROW 51609, 'SIGNATURE_DOMAIN_INVALID', 1;
    IF @KeyId LIKE 'TEST-%' AND @mode = 'LIVE' AND @Purpose = 'EXECUTABLE'
        THROW 51612, 'TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN', 1;
    IF @Purpose <> 'EXECUTABLE' AND EXISTS (SELECT 1 FROM OPENJSON(ISNULL(@GoalsJson, N'[]')))
        THROW 51613, 'GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS', 1;
    INSERT focus.PublishedPlan (PlanId, StageId, CandidateId, ReadbackValidationId, SnapshotId, SourceRunId, PolicyId, ScopeKey, Purpose,
                                PlannedForShiftDate, PlannedForShiftNumber, ContentSha, SignatureDomain, KeyId, Signature,
                                ProjectionManifestSha, AcceptedBy, AcceptedAtUtc, AcceptanceReceipt)
    VALUES (@PlanId, @StageId, @candidateId, @ReadbackValidationId, @snapshotId, @sourceRunId, @policyId, @ScopeKey, @Purpose,
            @PlannedForShiftDate, @PlannedForShiftNumber, LOWER(@ContentSha), @SignatureDomain, @KeyId, @Signature,
            LOWER(@ProjectionManifestSha), @AcceptedBy, @NowUtc, @AcceptanceReceipt);
    INSERT focus.FrozenGoal (GoalId, PlanId, ScopeKey, Team, ShiftId, ShiftDate, ShiftNumber, WindowStartUtc, WindowEndUtc, OvertimeEndUtc,
                             OriginalPersonMinutesDisplay, UnitCount, MembershipSha, Payload, CreatedAtUtc)
    SELECT g.GoalId, @PlanId, @ScopeKey, g.Team, g.ShiftId, g.ShiftDate, g.ShiftNumber, g.WindowStartUtc, g.WindowEndUtc, g.OvertimeEndUtc,
           g.OriginalPersonMinutesDisplay, g.UnitCount, g.MembershipSha, focus.ufn_Base64ToBinary(g.PayloadB64), @NowUtc
    FROM OPENJSON(ISNULL(@GoalsJson, N'[]'))
         WITH (GoalId varchar(80), Team nvarchar(80), ShiftId varchar(48), ShiftDate date, ShiftNumber tinyint, WindowStartUtc datetime2(6),
               WindowEndUtc datetime2(6), OvertimeEndUtc datetime2(6), OriginalPersonMinutesDisplay decimal(19,6), UnitCount int,
               MembershipSha char(64), PayloadB64 varchar(max)) AS g;
    INSERT focus.GoalUnit (GoalId, UnitSeq, UnitId, JobId, PhaseId, PhaseKind, SegmentOrdinal, LineNumber, Soi, StandardPersonMinutesDisplay,
                           GateBasis, EffectiveGateDate, BehindFactorDisplay, RecognitionValueDisplay)
    SELECT u.GoalId, u.UnitSeq, u.UnitId, u.JobId, u.PhaseId, u.PhaseKind, u.SegmentOrdinal, u.LineNumber, u.Soi, u.StandardPersonMinutesDisplay,
           u.GateBasis, u.EffectiveGateDate, u.BehindFactorDisplay, u.RecognitionValueDisplay
    FROM OPENJSON(ISNULL(@UnitsJson, N'[]'))
         WITH (GoalId varchar(80), UnitSeq int, UnitId varchar(80), JobId varchar(80), PhaseId varchar(80), PhaseKind varchar(16),
               SegmentOrdinal int, LineNumber int, Soi varchar(40), StandardPersonMinutesDisplay decimal(19,6), GateBasis varchar(32),
               EffectiveGateDate date, BehindFactorDisplay decimal(9,6), RecognitionValueDisplay decimal(19,6)) AS u;
    IF EXISTS (SELECT 1 FROM focus.FrozenGoal AS g WHERE g.PlanId = @PlanId
               AND g.UnitCount <> (SELECT COUNT(*) FROM focus.GoalUnit AS u WHERE u.GoalId = g.GoalId))
        THROW 51614, 'GOAL_UNIT_COUNT_MISMATCH', 1;
    COMMIT TRANSACTION;
END;
GO

-- 11. Finalize: the read model must match its manifest exactly; then the head moves LAST, forward only, by expected version.
CREATE OR ALTER PROCEDURE focus.usp_FinalizePlanAcceptance
    @PlanId varchar(80), @ExpectedHeadVersion bigint, @NowUtc datetime2(6), @NewVersion bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @scope nvarchar(128), @purpose varchar(16), @acceptedAt datetime2(6), @manifestSha char(64);
    SELECT @scope = ScopeKey, @purpose = Purpose, @acceptedAt = AcceptedAtUtc, @manifestSha = ProjectionManifestSha
    FROM focus.PublishedPlan WHERE PlanId = @PlanId;
    IF @scope IS NULL THROW 51615, 'PLAN_NOT_ACCEPTED', 1;
    DECLARE @lock int, @resource nvarchar(255) = N'FOCUS_PUBLISH:' + @scope + N':' + @purpose;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 51624, 'PUBLICATION_LOCK_UNAVAILABLE', 1;
    DECLARE @counts nvarchar(1000) = (SELECT RowCountsJson FROM focus.PlanProjectionManifest WHERE PlanId = @PlanId AND ManifestSha = @manifestSha);
    IF @counts IS NULL THROW 51616, 'PROJECTION_MANIFEST_MISSING_OR_MISMATCHED', 1;
    IF ISNULL(TRY_CONVERT(int, JSON_VALUE(@counts, '$.PlanAssignment')), -1)      <> (SELECT COUNT(*) FROM focus.PlanAssignment      WHERE PlanId = @PlanId)
    OR ISNULL(TRY_CONVERT(int, JSON_VALUE(@counts, '$.PlanCrewMember')), -1)      <> (SELECT COUNT(*) FROM focus.PlanCrewMember      WHERE PlanId = @PlanId)
    OR ISNULL(TRY_CONVERT(int, JSON_VALUE(@counts, '$.PlanDuty')), -1)            <> (SELECT COUNT(*) FROM focus.PlanDuty            WHERE PlanId = @PlanId)
    OR ISNULL(TRY_CONVERT(int, JSON_VALUE(@counts, '$.PlanJobDisposition')), -1)  <> (SELECT COUNT(*) FROM focus.PlanJobDisposition  WHERE PlanId = @PlanId)
    OR ISNULL(TRY_CONVERT(int, JSON_VALUE(@counts, '$.PlanAircraftOutcome')), -1) <> (SELECT COUNT(*) FROM focus.PlanAircraftOutcome WHERE PlanId = @PlanId)
    OR ISNULL(TRY_CONVERT(int, JSON_VALUE(@counts, '$.CommitmentResult')), -1)    <> (SELECT COUNT(*) FROM focus.CommitmentResult    WHERE PlanId = @PlanId)
        THROW 51617, 'READ_MODEL_ROW_COUNTS_DO_NOT_MATCH_THE_MANIFEST', 1;
    DECLARE @currentPlan varchar(80), @currentVersion bigint, @currentAcceptedAt datetime2(6);
    SELECT @currentPlan = PlanId, @currentVersion = Version, @currentAcceptedAt = AcceptedAtUtc
    FROM focus.PlanHead WITH (UPDLOCK, HOLDLOCK) WHERE ScopeKey = @scope AND Purpose = @purpose;
    IF @currentPlan = @PlanId
    BEGIN
        SET @NewVersion = @currentVersion;                   -- recovery: already current
        COMMIT TRANSACTION;
        RETURN;
    END;
    IF @ExpectedHeadVersion IS NULL OR ISNULL(@currentVersion, 0) <> @ExpectedHeadVersion THROW 51623, 'PLAN_HEAD_MOVED: the previous head stays; re-read and retry', 1;
    IF @currentAcceptedAt IS NOT NULL AND @currentAcceptedAt > @acceptedAt
        THROW 51618, 'PLAN_HEAD_ONLY_MOVES_FORWARD_IN_ACCEPTANCE_TIME', 1;
    SET @NewVersion = ISNULL(@currentVersion, 0) + 1;
    INSERT focus.PlanHeadHistory (ScopeKey, Purpose, Version, PlanId, PreviousPlanId, AcceptedAtUtc, FinalizedAtUtc)
    VALUES (@scope, @purpose, @NewVersion, @PlanId, @currentPlan, @acceptedAt, @NowUtc);
    IF @currentPlan IS NULL
        INSERT focus.PlanHead (ScopeKey, Purpose, PlanId, Version, AcceptedAtUtc, UpdatedAtUtc)
        VALUES (@scope, @purpose, @PlanId, @NewVersion, @acceptedAt, @NowUtc);
    ELSE
        UPDATE focus.PlanHead SET PlanId = @PlanId, Version = @NewVersion, AcceptedAtUtc = @acceptedAt, UpdatedAtUtc = @NowUtc
        WHERE ScopeKey = @scope AND Purpose = @purpose AND Version = @ExpectedHeadVersion;   -- LAST
    COMMIT TRANSACTION;
END;
GO

-- What the web reads: the current accepted plan per scope and purpose (no payload — the web never decodes plans).
CREATE OR ALTER VIEW focus.vCurrentPlan
AS
SELECT h.ScopeKey, h.Purpose, h.Version AS HeadVersion, h.UpdatedAtUtc AS HeadMovedAtUtc, p.PlanId, p.AcceptedAtUtc, p.AcceptedBy,
       p.SnapshotId, p.SourceRunId, p.PolicyId, p.PlannedForShiftDate, p.PlannedForShiftNumber, p.ContentSha, p.KeyId,
       p.ProjectionManifestSha, m.RowCountsJson, m.WrittenAtUtc AS ProjectionWrittenAtUtc
FROM focus.PlanHead AS h
JOIN focus.PublishedPlan AS p ON p.PlanId = h.PlanId
JOIN focus.PlanProjectionManifest AS m ON m.PlanId = p.PlanId;
GO

-- What the scheduler reads to defend commitments and the validator reads for E_COMMITMENT: the accepted incumbent with its exact signed bytes (worker roles per schema/roles.yaml; never the web reader).
CREATE OR ALTER VIEW focus.vIncumbentAtHead
AS
SELECT h.ScopeKey, h.Purpose, h.Version AS HeadVersion, p.PlanId, p.StageId, p.SnapshotId, p.SourceRunId, p.PolicyId, st.PolicySha,
       p.AcceptedAtUtc, p.ContentSha, p.KeyId, p.Signature, st.PayloadGzip
FROM focus.PlanHead AS h
JOIN focus.PublishedPlan AS p ON p.PlanId = h.PlanId
JOIN focus.PlanStage AS st ON st.StageId = p.StageId;
GO
