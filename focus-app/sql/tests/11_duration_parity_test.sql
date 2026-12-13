-- 11_duration_parity_test.sql — SQL Server recomputes the duration statistics from the admitted episodes and finds
-- every stored statistic that disagrees (prompt 09 §4.4, C09, A221). Episodes 10, 20, 30, 40 minutes (one more excluded):
-- count 4, mean 25, P50 25, P55 26.5, P75 32.5, P90 37 under the continuous (linear interpolation) definition.
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @p varchar(80) = 'POL-' + REPLICATE('d', 64), @r varchar(80) = 'RUN-' + REPLICATE('d', 64);
DECLARE @s1 varchar(80) = 'SNP-' + REPLICATE('1', 64), @s2 varchar(80) = 'SNP-' + REPLICATE('2', 64);
DECLARE @n int, @msg nvarchar(4000);
DECLARE @drift TABLE (DriftKind varchar(32), StatisticId varchar(80), PolicyId varchar(80), GroupLevel varchar(16),
                      ReworkClass varchar(4), Team nvarchar(80), MinorModel varchar(10), Crew smallint, StoredCount int,
                      SqlCount int, StoredMean decimal(19,6), SqlMean decimal(19,6), StoredP50 decimal(19,6),
                      SqlP50 decimal(19,6), StoredP55 decimal(19,6), SqlP55 decimal(19,6), StoredP75 decimal(19,6),
                      SqlP75 decimal(19,6), StoredP90 decimal(19,6), SqlP90 decimal(19,6));

INSERT focus.Policy (PolicyId, PolicyKey, Revision, ScopeKey, Purpose, Status, EffectiveFromUtc, ContentSha, SemanticSha, Payload)
VALUES (@p, 'rebuild-v1', 1, N'SITE=DEMO;PROGRAM=787', 'ALL', 'DEMONSTRATION', '2026-10-01', REPLICATE('a', 64), REPLICATE('b', 64), 0x7B7D);
INSERT focus.SourceRun (SourceRunId, ScopeKey, IdempotencyKey, Mode, Status, CutoffUtc, CaptureStartUtc, PolicyId, CodeRef, CreatedBy)
VALUES (@r, N'SITE=DEMO;PROGRAM=787', 'parity-1', 'FIXTURE', 'CAPTURING', '2026-10-26T10:00:00', '2026-10-26T10:00:01', @p, 'deadbeef', N'tester');
INSERT focus.Snapshot (SnapshotId, SourceRunId, PolicyId, Namespace, CensusAircraft, CensusJobs, AdmittedJobs, BlockedJobs,
                       QuarantinedJobs, ExcludedJobs, ContentSha, PayloadGzip)
VALUES (@s1, @r, @p, 'FIXTURE', 1, 1, 1, 0, 0, 0, REPLICATE('1', 64), 0x1F8B),
       (@s2, @r, @p, 'FIXTURE', 1, 1, 1, 0, 0, 0, REPLICATE('2', 64), 0x1F8B);

-- the same five episodes in both snapshots (four admitted, one excluded)
INSERT focus.SnapshotDurationEpisode (SnapshotId, EpisodeSeq, EpisodeKey, ReworkClass, Team, MinorModel, Crew,
       ActiveElapsedMinutesDisplay, SourceStatus, CompletedAtUtc, Admitted, ExclusionReason, SourceEvidenceRef)
SELECT s.SnapshotId, e.Seq, e.EpisodeKey, 'NC', N'PROD-A', '9', 2, e.X, e.Status, e.CompletedAt, e.Admitted, e.Reason, 'duration_episodes#' + CAST(e.Seq AS varchar(10))
FROM (VALUES (@s1), (@s2)) AS s(SnapshotId)
CROSS JOIN (VALUES (1, N'EP-1', CAST(10 AS decimal(19,6)), 'verified_complete', CAST('2026-09-01T10:00:00' AS datetime2(6)), CAST(1 AS bit), CAST(NULL AS varchar(32))),
                   (2, N'EP-2', 20, 'verified_complete', '2026-09-02T10:00:00', 1, NULL),
                   (3, N'EP-3', 30, 'verified_complete', '2026-09-03T10:00:00', 1, NULL),
                   (4, N'EP-4', 40, 'verified_complete', '2026-09-04T10:00:00', 1, NULL),
                   (5, N'EP-5', 99, 'reopened',          NULL,                  0, 'STATUS_REOPENED')) AS e(Seq, EpisodeKey, X, Status, CompletedAt, Admitted, Reason);

-- snapshot 1: all three group levels stored with the exact statistics → parity
INSERT focus.SnapshotDurationStatistic (SnapshotId, StatisticId, PolicyId, GroupLevel, ReworkClass, Team, MinorModel, Crew,
       GroupKeySha, MeasurementBasis, RawCount, AdmittedCount, ExcludedCount, ExclusionsJson, MeanMinutes, P50Minutes,
       P55Minutes, P75Minutes, P90Minutes, ConfidenceLevel, SampleStartUtc, SampleEndUtc, Sufficient, Stale, Usable,
       SelectedStatistic, SelectedMinutes, ScheduledTicks, SourceSha, MethodSha)
VALUES (@s1, 'DUR-' + REPLICATE('1', 64), @p, 'EXACT', 'NC', N'PROD-A', '9', 2, REPLICATE('1', 64), 'ELAPSED_ACTIVE', 5, 4, 1,
        N'{"STATUS_REOPENED":1}', 25, 25, 26.5, 32.5, 37, 0.900, '2026-09-01T10:00:00', '2026-09-04T10:00:00', 0, 0, 0, 'P75', 32.5, NULL,
        REPLICATE('e', 64), REPLICATE('f', 64)),
       (@s1, 'DUR-' + REPLICATE('2', 64), @p, 'CLASS_TEAM', 'NC', N'PROD-A', NULL, NULL, REPLICATE('2', 64), 'ELAPSED_ACTIVE', 5, 4, 1,
        N'{"STATUS_REOPENED":1}', 25, 25, 26.5, 32.5, 37, 0.900, '2026-09-01T10:00:00', '2026-09-04T10:00:00', 0, 0, 0, 'P75', 32.5, NULL,
        REPLICATE('e', 64), REPLICATE('f', 64)),
       (@s1, 'DUR-' + REPLICATE('3', 64), @p, 'CLASS', 'NC', NULL, NULL, NULL, REPLICATE('3', 64), 'ELAPSED_ACTIVE', 5, 4, 1,
        N'{"STATUS_REOPENED":1}', 25, 25, 26.5, 32.5, 37, 0.900, '2026-09-01T10:00:00', '2026-09-04T10:00:00', 0, 0, 0, 'P75', 32.5, NULL,
        REPLICATE('e', 64), REPLICATE('f', 64));
INSERT @drift EXEC focus.usp_CheckDurationParity @s1;
SET @n = (SELECT COUNT(*) FROM @drift);
IF @n <> 0 BEGIN SET @msg = CONCAT('TEST FAILED: parity snapshot reported ', @n, ' drift rows'); THROW 59701, @msg, 1; END;
PRINT 'PASS stored statistics equal the SQL recomputation (PERCENTILE_CONT, mean, counts)';

-- snapshot 2: CLASS P75 off by 0.1 minute and the CLASS_TEAM group missing → exactly those two drifts
INSERT focus.SnapshotDurationStatistic (SnapshotId, StatisticId, PolicyId, GroupLevel, ReworkClass, Team, MinorModel, Crew,
       GroupKeySha, MeasurementBasis, RawCount, AdmittedCount, ExcludedCount, ExclusionsJson, MeanMinutes, P50Minutes,
       P55Minutes, P75Minutes, P90Minutes, ConfidenceLevel, SampleStartUtc, SampleEndUtc, Sufficient, Stale, Usable,
       SelectedStatistic, SelectedMinutes, ScheduledTicks, SourceSha, MethodSha)
VALUES (@s2, 'DUR-' + REPLICATE('4', 64), @p, 'EXACT', 'NC', N'PROD-A', '9', 2, REPLICATE('1', 64), 'ELAPSED_ACTIVE', 5, 4, 1,
        N'{"STATUS_REOPENED":1}', 25, 25, 26.5, 32.5, 37, 0.900, '2026-09-01T10:00:00', '2026-09-04T10:00:00', 0, 0, 0, 'P75', 32.5, NULL,
        REPLICATE('e', 64), REPLICATE('f', 64)),
       (@s2, 'DUR-' + REPLICATE('5', 64), @p, 'CLASS', 'NC', NULL, NULL, NULL, REPLICATE('3', 64), 'ELAPSED_ACTIVE', 5, 4, 1,
        N'{"STATUS_REOPENED":1}', 25, 25, 26.5, 32.6, 37, 0.900, '2026-09-01T10:00:00', '2026-09-04T10:00:00', 0, 0, 0, 'P75', 32.6, NULL,
        REPLICATE('e', 64), REPLICATE('f', 64));
DELETE @drift;
INSERT @drift EXEC focus.usp_CheckDurationParity @s2;
IF (SELECT COUNT(*) FROM @drift) <> 2
   OR NOT EXISTS (SELECT 1 FROM @drift WHERE DriftKind = 'STATISTIC_DIFFERS' AND GroupLevel = 'CLASS' AND SqlP75 = 32.5 AND StoredP75 = 32.6)
   OR NOT EXISTS (SELECT 1 FROM @drift WHERE DriftKind = 'STATISTIC_MISSING' AND GroupLevel = 'CLASS_TEAM' AND SqlCount = 4)
BEGIN
    SET @msg = CONCAT('TEST FAILED: expected exactly the CLASS P75 drift and the missing CLASS_TEAM group, got ', (SELECT COUNT(*) FROM @drift), ' rows');
    THROW 59702, @msg, 1;
END;
PRINT 'PASS a wrong percentile and a missing group are both reported (DURATION_SQL_PARITY_DRIFT)';

BEGIN TRY
    EXEC focus.usp_CheckDurationParity 'SNP-unknown';
    THROW 59703, 'TEST FAILED: unknown snapshot accepted', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 51301 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51301, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59704, @msg, 1; END;
END CATCH;
PRINT 'PASS unknown snapshot refused (51301)';

-- Identical distributions for names differing only by case or trailing spaces.
-- Byte-exact partitions, DISTINCT and parity joins must all preserve these groups.
INSERT focus.SnapshotDurationEpisode (SnapshotId, EpisodeSeq, EpisodeKey, ReworkClass, Team, MinorModel, Crew,
       ActiveElapsedMinutesDisplay, SourceStatus, CompletedAtUtc, Admitted, SourceEvidenceRef)
SELECT @s1, v.SeqBase + e.EpisodeSeq, CONCAT(N'EP-', v.SeqBase + e.EpisodeSeq), e.ReworkClass,
       v.Team, v.MinorModel, e.Crew, e.ActiveElapsedMinutesDisplay, e.SourceStatus, e.CompletedAtUtc, 1,
       CONCAT('duration_episodes#', v.SeqBase + e.EpisodeSeq)
FROM focus.SnapshotDurationEpisode AS e
CROSS JOIN (VALUES (10, N'prod-a', '9'), (20, N'PROD-A ', '9'), (30, N'PROD-A', '9 ')) AS v(SeqBase, Team, MinorModel)
WHERE e.SnapshotId = @s1 AND e.EpisodeSeq BETWEEN 1 AND 4;
IF (SELECT COUNT(*) FROM focus.vDurationStatisticSql WHERE SnapshotId = @s1 AND GroupLevel = 'EXACT'
    AND AdmittedCount = 4 AND MeanMinutes = 25 AND P75Minutes = 32.5) <> 4
    THROW 59705, 'TEST FAILED: exact duration groups were merged', 1;
DELETE @drift;
INSERT @drift EXEC focus.usp_CheckDurationParity @s1;
IF (SELECT COUNT(*) FROM @drift) <> 7
   OR (SELECT COUNT(*) FROM @drift WHERE DriftKind = 'STATISTIC_MISSING' AND GroupLevel = 'EXACT') <> 3
   OR (SELECT COUNT(*) FROM @drift WHERE DriftKind = 'STATISTIC_MISSING' AND GroupLevel = 'CLASS_TEAM') <> 2
   OR NOT EXISTS (SELECT 1 FROM @drift WHERE DriftKind = 'COUNT_DIFFERS' AND GroupLevel = 'CLASS_TEAM' AND SqlCount = 8)
   OR NOT EXISTS (SELECT 1 FROM @drift WHERE DriftKind = 'COUNT_DIFFERS' AND GroupLevel = 'CLASS' AND SqlCount = 16)
    THROW 59706, 'TEST FAILED: duration parity joined different teams or models', 1;
PRINT 'PASS duration group keys preserve case and trailing spaces even with identical statistics';
