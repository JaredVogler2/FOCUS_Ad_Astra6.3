-- Preserve all recognition bases supported by the canonical unit contract.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
ALTER TABLE [focus].[GoalUnit] DROP CONSTRAINT [CK_GoalUnit_Basis];
GO
ALTER TABLE [focus].[GoalUnit] ALTER COLUMN [GateBasis] varchar(32) NULL;
GO
ALTER TABLE [focus].[GoalUnit] WITH CHECK ADD CONSTRAINT [CK_GoalUnit_Basis] CHECK (GateBasis IS NULL OR GateBasis IN ('actual_cs_gate','baseline_proxy','already_grace_adjusted_proxy'));
GO
EXEC sys.sp_refreshview N'gridiron.vCanonicalGoalUnit';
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
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Instant the target shift starts; a finalize after it makes the plan a proposal for that shift, or the stand-in plan of record when no earlier finalized plan covers the day (D-26, R-15).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PipelineRun', @level2type = N'COLUMN', @level2name = N'TargetShiftStartUtc';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'1 when the executable plan''s finalize commit (usp_FinalizePlanAcceptance, head moved) happened after TargetShiftStartUtc (late; D-26/R-15 score the shift against an earlier finalized plan covering the day, else this plan stands in). The column name is kept.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PipelineRun', @level2type = N'COLUMN', @level2name = N'AcceptedAfterShiftStart';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Acceptance instant (usp_AcceptPlan); not used to choose the plan of record - that is PlanHeadHistory.FinalizedAtUtc (R-15).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PublishedPlan', @level2type = N'COLUMN', @level2name = N'AcceptedAtUtc';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'+1 per head move (each successful usp_FinalizePlanAcceptance).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PlanHead', @level2type = N'COLUMN', @level2name = N'Version';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'The frozen obligation of one team on one shift under one accepted EXECUTABLE plan: the planned earning units and their standard person-minutes (B0). Written in the acceptance transaction (or, for a team-shift with B0 = 0, by usp_RecordAmendment at the first amendment); never updated. Which plan is a shift''s plan of record is decided at evaluation time from focus.PlanHeadHistory (D-26: the last EXECUTABLE plan finalized at or before the shift start; otherwise the first finalized plan covering the day).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'FrozenGoal';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Canonical goal: units, standard effort, due ownership, frozen recognition basis, and `grading_policy_id` (the grading revision whose keys froze the recognition values; the planning revision is PublishedPlan.PolicyId).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'FrozenGoal', @level2type = N'COLUMN', @level2name = N'Payload';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Acceptance time; for a zero-minute goal created by usp_RecordAmendment, the amendment''s ingestion time.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'FrozenGoal', @level2type = N'COLUMN', @level2name = N'CreatedAtUtc';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Hash manifest of an accepted plan''s read model (PlanAssignment, PlanCrewMember, PlanDuty, PlanJobDisposition, PlanAircraftOutcome) and its CommitmentResult rows. The signer computes it from the signed payload, signs it under its own domain (FOCUS_DISPLAY_V1) and writes it before the plan head moves, so the dashboard provably shows the signed plan.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PlanProjectionManifest';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'JSON object of row counts per projection table; keys PlanAssignment, PlanCrewMember, PlanDuty, PlanJobDisposition, PlanAircraftOutcome and CommitmentResult are all required (usp_FinalizePlanAcceptance, 51617).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PlanProjectionManifest', @level2type = N'COLUMN', @level2name = N'RowCountsJson';
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Outcome of the focus.CommitmentResult row whose NewAssignmentId is this assignment: KEPT, CREW_CHANGED or MOVED for a defended commitment, OUT_OF_HORIZON for a re-planned incumbent task outside the window; NULL when no incumbent task maps to this assignment (DEFERRED, UNSAFE, COMPLETED and PERFORMED have no assignment; a MERGED piece is shown by the outcome of the earlier piece).', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'PlanAssignment', @level2type = N'COLUMN', @level2name = N'CommitmentOutcome';
GO
