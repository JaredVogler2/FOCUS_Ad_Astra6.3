-- 10_analytics.sql — scenario snapshot insertion (hand-written; S04/S13)
-- The pipeline (compute) role may create snapshots ONLY in the SCENARIO namespace, copied from an existing immutable
-- base snapshot. LIVE/FIXTURE snapshots are written by the source worker during admission. A scenario snapshot can never
-- be staged or published (usp_StagePlan refuses SCENARIO candidates), so no head, goal, commitment, actual or official
-- evaluation can change through this path.
-- Error numbers 51701–51749.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

CREATE OR ALTER PROCEDURE focus.usp_InsertScenarioSnapshot
    @SnapshotId varchar(80), @BaseSnapshotId varchar(80), @PolicyId varchar(80), @CensusAircraft int, @CensusJobs int,
    @AdmittedJobs int, @BlockedJobs int, @QuarantinedJobs int, @ExcludedJobs int, @ContentSha char(64), @PayloadGzip varbinary(max)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    DECLARE @sourceRun varchar(80) = (SELECT SourceRunId FROM focus.Snapshot WHERE SnapshotId = @BaseSnapshotId);
    IF @sourceRun IS NULL THROW 51701, 'SCENARIO_BASE_SNAPSHOT_NOT_FOUND', 1;
    IF focus.ufn_Sha256Hex(DECOMPRESS(@PayloadGzip)) <> LOWER(@ContentSha)
        THROW 51702, 'SCENARIO_SNAPSHOT_SHA_MISMATCH', 1;
    IF EXISTS (SELECT 1 FROM focus.Snapshot WHERE SnapshotId = @SnapshotId)
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM focus.Snapshot WHERE SnapshotId = @SnapshotId AND Namespace = 'SCENARIO' AND ContentSha = LOWER(@ContentSha))
            THROW 51703, 'SCENARIO_SNAPSHOT_ID_REUSED_WITH_DIFFERENT_CONTENT', 1;
        RETURN;                                              -- idempotent replay
    END;
    INSERT focus.Snapshot (SnapshotId, SourceRunId, PolicyId, Namespace, BaseSnapshotId, CensusAircraft, CensusJobs, AdmittedJobs,
                           BlockedJobs, QuarantinedJobs, ExcludedJobs, ContentSha, PayloadGzip)
    VALUES (@SnapshotId, @sourceRun, @PolicyId, 'SCENARIO', @BaseSnapshotId, @CensusAircraft, @CensusJobs, @AdmittedJobs,
            @BlockedJobs, @QuarantinedJobs, @ExcludedJobs, LOWER(@ContentSha), @PayloadGzip);
END;
GO
