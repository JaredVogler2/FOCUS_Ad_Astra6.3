-- 02_source_runs.sql — atomic source runs and the scoped source head (hand-written; S04)
-- Enforces in the database, not by an unverified caller flag:
--   * a run is created CAPTURING once per (ScopeKey, IdempotencyKey); a replay returns the same run;
--   * a run completes only from CAPTURING, only when every mandatory dataset is ROWS or CERTIFIED_EMPTY, and only when
--     the control-station windows (cs_windows) were captured IN THE SAME RUN;
--   * the head references only a COMPLETE run of the same scope, moves only forward in cutoff time, under an
--     application lock and an optimistic version; a failed or rejected run never moves it.
-- Error numbers 51101–51149 (51110 is the generated SourceDataset sealed trigger).
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

CREATE OR ALTER PROCEDURE focus.usp_BeginSourceRun
    @SourceRunId varchar(80), @ScopeKey nvarchar(128), @IdempotencyKey varchar(128), @Mode varchar(8),
    @CutoffUtc datetime2(6), @PolicyId varchar(80), @CodeRef varchar(80), @CreatedBy nvarchar(128),
    @Replayed bit OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'FOCUS_SOURCE:' + @ScopeKey;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 30000;
    IF @lock < 0 THROW 51101, 'SOURCE_LOCK_UNAVAILABLE: another acquisition holds the scope lock', 1;
    DECLARE @existing varchar(80) = (SELECT SourceRunId FROM focus.SourceRun WITH (UPDLOCK, HOLDLOCK)
                                     WHERE ScopeKey = @ScopeKey AND IdempotencyKey = @IdempotencyKey);
    IF @existing IS NOT NULL
    BEGIN
        IF @existing <> @SourceRunId THROW 51102, 'IDEMPOTENCY_CONFLICT: the key already names a different source run', 1;
        SET @Replayed = 1;
        COMMIT TRANSACTION;
        RETURN;
    END;
    INSERT focus.SourceRun (SourceRunId, ScopeKey, IdempotencyKey, Mode, Status, CutoffUtc, CaptureStartUtc, PolicyId, CodeRef, CreatedBy)
    VALUES (@SourceRunId, @ScopeKey, @IdempotencyKey, @Mode, 'CAPTURING', @CutoffUtc, SYSUTCDATETIME(), @PolicyId, @CodeRef, @CreatedBy);
    SET @Replayed = 0;
    COMMIT TRANSACTION;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_CompleteSourceRun
    @SourceRunId varchar(80), @ManifestSha char(64), @ManifestPayload varbinary(max), @MaxCaptureSkewMinutes decimal(9,2)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @status varchar(16) = (SELECT Status FROM focus.SourceRun WITH (UPDLOCK, HOLDLOCK) WHERE SourceRunId = @SourceRunId);
    IF @status IS NULL THROW 51103, 'SOURCE_RUN_NOT_FOUND', 1;
    IF @status = 'COMPLETE'
    BEGIN
        IF (SELECT ManifestSha FROM focus.SourceRun WHERE SourceRunId = @SourceRunId) <> @ManifestSha
            THROW 51104, 'SOURCE_RUN_ALREADY_COMPLETE_WITH_DIFFERENT_MANIFEST', 1;
        COMMIT TRANSACTION;                                  -- idempotent replay
        RETURN;
    END;
    IF @status <> 'CAPTURING' THROW 51105, 'ONLY_A_CAPTURING_RUN_CAN_COMPLETE', 1;
    IF EXISTS (SELECT 1 FROM focus.SourceDataset WHERE SourceRunId = @SourceRunId AND Mandatory = 1
               AND ReceiptStatus NOT IN ('ROWS', 'CERTIFIED_EMPTY'))
        THROW 51106, 'MANDATORY_DATASET_NOT_CAPTURED: a failed, unprobed or uncertified-empty mandatory dataset blocks completion', 1;
    IF NOT EXISTS (SELECT 1 FROM focus.SourceDataset WHERE SourceRunId = @SourceRunId AND DatasetName = 'cs_windows'
                   AND ReceiptStatus IN ('ROWS', 'CERTIFIED_EMPTY'))
        THROW 51107, 'CS_WINDOWS_NOT_IN_RUN: control-station windows must be captured in the same source run', 1;
    UPDATE focus.SourceRun
       SET Status = 'COMPLETE', CaptureEndUtc = SYSUTCDATETIME(), ManifestSha = @ManifestSha,
           ManifestPayload = @ManifestPayload, MaxCaptureSkewMinutes = @MaxCaptureSkewMinutes
     WHERE SourceRunId = @SourceRunId AND Status = 'CAPTURING';
    COMMIT TRANSACTION;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_RejectSourceRun
    @SourceRunId varchar(80), @RejectReasonCode varchar(64), @RejectPayload varbinary(max)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    UPDATE focus.SourceRun
       SET Status = 'REJECTED', CaptureEndUtc = SYSUTCDATETIME(), RejectReasonCode = @RejectReasonCode, RejectPayload = @RejectPayload
     WHERE SourceRunId = @SourceRunId AND Status = 'CAPTURING';
    IF @@ROWCOUNT = 0 AND NOT EXISTS (SELECT 1 FROM focus.SourceRun WHERE SourceRunId = @SourceRunId AND Status = 'REJECTED')
        THROW 51108, 'ONLY_A_CAPTURING_RUN_CAN_BE_REJECTED', 1;
END;
GO

CREATE OR ALTER PROCEDURE focus.usp_PromoteSourceHead
    @ScopeKey nvarchar(128), @SourceRunId varchar(80), @ExpectedVersion bigint, @PromotedBy nvarchar(128), @NewVersion bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @lock int, @resource nvarchar(255) = N'FOCUS_SOURCE_HEAD:' + @ScopeKey;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 30000;
    IF @lock < 0 THROW 51109, 'SOURCE_HEAD_LOCK_UNAVAILABLE', 1;
    IF NOT EXISTS (SELECT 1 FROM focus.SourceRun WHERE SourceRunId = @SourceRunId AND ScopeKey = @ScopeKey AND Status = 'COMPLETE')
        THROW 51111, 'HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE', 1;
    DECLARE @currentVersion bigint, @currentRun varchar(80);
    SELECT @currentVersion = Version, @currentRun = SourceRunId FROM focus.SourceHead WITH (UPDLOCK, HOLDLOCK) WHERE ScopeKey = @ScopeKey;
    IF @currentRun = @SourceRunId
    BEGIN
        SET @NewVersion = @currentVersion;                   -- idempotent replay: already the head
        COMMIT TRANSACTION;
        RETURN;
    END;
    IF @ExpectedVersion IS NULL OR ISNULL(@currentVersion, 0) <> @ExpectedVersion THROW 51112, 'SOURCE_HEAD_VERSION_CONFLICT: re-read the head and retry', 1;
    IF @currentRun IS NOT NULL AND (SELECT CutoffUtc FROM focus.SourceRun WHERE SourceRunId = @currentRun)
                                   > (SELECT CutoffUtc FROM focus.SourceRun WHERE SourceRunId = @SourceRunId)
        THROW 51113, 'SOURCE_HEAD_ONLY_MOVES_FORWARD_IN_CUTOFF_TIME', 1;
    SET @NewVersion = ISNULL(@currentVersion, 0) + 1;
    IF @currentRun IS NULL
        INSERT focus.SourceHead (ScopeKey, SourceRunId, Version, PromotedBy, UpdatedAtUtc)
        VALUES (@ScopeKey, @SourceRunId, @NewVersion, @PromotedBy, SYSUTCDATETIME());
    ELSE
        UPDATE focus.SourceHead SET SourceRunId = @SourceRunId, Version = @NewVersion, PromotedBy = @PromotedBy, UpdatedAtUtc = SYSUTCDATETIME()
        WHERE ScopeKey = @ScopeKey AND Version = @ExpectedVersion;
    COMMIT TRANSACTION;
END;
GO

-- The admitted head per scope with its run facts (what readers and workers start from).
CREATE OR ALTER VIEW focus.vSourceHead
AS
SELECT h.ScopeKey, h.Version AS HeadVersion, h.UpdatedAtUtc AS PromotedAtUtc, r.SourceRunId, r.Mode, r.CutoffUtc,
       r.CaptureStartUtc, r.CaptureEndUtc, r.MaxCaptureSkewMinutes, r.PolicyId, r.CodeRef, r.ManifestSha
FROM focus.SourceHead AS h
JOIN focus.SourceRun AS r ON r.SourceRunId = h.SourceRunId AND r.Status = 'COMPLETE';
GO
