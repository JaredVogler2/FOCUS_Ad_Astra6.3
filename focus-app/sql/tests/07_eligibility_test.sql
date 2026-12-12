-- 07_eligibility_test.sql — S06 on the real engine:
--   Part A (A08, A09-in-DB, C07): SQL team inference inside a CAPTURING run — count plurality, code-point tie-break,
--     exact effort rounding, latest visible revision, voids, window bounds, department fallback (EFFDT, status,
--     ambiguity, trim), UNKNOWN, no invented team, UTF-8 payloads, replay, sealing after completion, head view.
--   Part B (A10–A14, A34, A37, A64, C05/C06/C17/C35): certs-to-jobs, certs-to-people and eligible-people views over a
--     hand-written projection (the Python authority's output) — only the individual superset qualifies; a union across
--     two people never does; UNKNOWN requirements never appear as eligible; affirmatively cert-free jobs still need the
--     crew; and the constraints reject wrong caps, unbounded unknown dates, synthetic executable members and double
--     pool membership.
-- Test failure numbers 59701–59799. Ids use the digit 7 so they never collide with other test files.
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @msg nvarchar(4000), @n int, @rows int, @rows2 int, @sha1 char(64), @sha2 char(64), @r bit, @v bigint;
DECLARE @scope nvarchar(128) = N'SITE=T07;PROGRAM=787', @pol varchar(80) = 'POL-' + REPLICATE('7', 64);
DECLARE @run varchar(80) = 'RUN-' + REPLICATE('7', 64), @run2 varchar(80) = 'RUN-7' + REPLICATE('8', 63);
DECLARE @scope2 nvarchar(128) = N'SITE=T07B;PROGRAM=787';

INSERT focus.Policy (PolicyId, PolicyKey, Revision, ScopeKey, Purpose, Status, EffectiveFromUtc, ContentSha, SemanticSha, Payload)
VALUES (@pol, 'rebuild-v1', 1, @scope, 'ALL', 'DEMONSTRATION', '2026-01-01', REPLICATE('7', 64), REPLICATE('b', 64), CAST('{}' AS varbinary(max)));
EXEC focus.usp_BeginSourceRun @run, @scope, 't07:inference', 'FIXTURE', '2026-10-26T00:00:00', @pol, 'test-ref', N'test', @r OUTPUT;

------------------------------------------------------------------------------------------------------------------------
-- Part A — team inference (window [2026-09-26T00:00Z, 2026-10-26T00:00Z), cutoff local date 2026-10-25)
------------------------------------------------------------------------------------------------------------------------
INSERT focus_stage.ClockObservation (SourceEventKey, SourceRevision, LineNumber, NativeSoi, PersonKey, Team, StartUtc, EndUtc, IsVoided, ObservedAtUtc)
VALUES
 -- 7100: E01/E02 overlap (union 10:00–11:30 = 90 min) on PROD-A; PROD-B 2 records; E05's latest revision is voided → tie 2:2 → PROD-A
 ('T07-E01', '1', 7001, 'T07-SOI', '7100', N'PROD-A', '2026-10-01T10:00:00', '2026-10-01T11:00:00', 0, '2026-10-25T12:00:00'),
 ('T07-E02', '1', 7001, 'T07-SOI', '7100', N'PROD-A', '2026-10-01T10:30:00', '2026-10-01T11:30:00', 0, '2026-10-25T12:00:00'),
 ('T07-E03', '1', 7001, 'T07-SOI', '7100', N'PROD-B', '2026-10-02T10:00:00', '2026-10-02T11:00:00', 0, '2026-10-25T12:00:00'),
 ('T07-E04', '1', 7001, 'T07-SOI', '7100', N'PROD-B', '2026-10-03T10:00:00', '2026-10-03T10:30:00', 0, '2026-10-25T12:00:00'),
 ('T07-E05', '1', 7001, 'T07-SOI', '7100', N'PROD-B', '2026-10-04T10:00:00', '2026-10-04T10:30:00', 0, '2026-10-25T12:00:00'),
 ('T07-E05', '2', 7001, 'T07-SOI', '7100', N'PROD-B', '2026-10-04T10:00:00', '2026-10-04T10:30:00', 1, '2026-10-25T12:00:00'),
 -- 7200: E07 revision 2 corrects PROD-C to PROD-D → PROD-D 3 of 4, effort 60
 ('T07-E06', '1', 7001, 'T07-SOI', '7200', N'PROD-D', '2026-10-05T08:00:00', '2026-10-05T08:20:00', 0, '2026-10-25T12:00:00'),
 ('T07-E07', '1', 7001, 'T07-SOI', '7200', N'PROD-C', '2026-10-05T09:00:00', '2026-10-05T09:20:00', 0, '2026-10-25T12:00:00'),
 ('T07-E07', '2', 7001, 'T07-SOI', '7200', N'PROD-D', '2026-10-05T09:00:00', '2026-10-05T09:20:00', 0, '2026-10-25T12:00:00'),
 ('T07-E08', '1', 7001, 'T07-SOI', '7200', N'PROD-D', '2026-10-05T10:00:00', '2026-10-05T10:20:00', 0, '2026-10-25T12:00:00'),
 ('T07-E09', '1', 7001, 'T07-SOI', '7200', N'PROD-C', '2026-10-06T08:00:00', '2026-10-06T08:30:00', 0, '2026-10-25T12:00:00'),
 -- 7300: start == window start counts; start == window end and one second before the window start do not
 ('T07-E10', '1', 7001, 'T07-SOI', '7300', N'PROD-A', '2026-09-26T00:00:00', '2026-09-26T00:30:00', 0, '2026-10-25T12:00:00'),
 ('T07-E11', '1', 7001, 'T07-SOI', '7300', N'PROD-A', '2026-10-26T00:00:00', '2026-10-26T00:30:00', 0, '2026-10-25T12:00:00'),
 ('T07-E12', '1', 7001, 'T07-SOI', '7300', N'PROD-A', '2026-09-25T23:59:59', '2026-09-26T00:29:59', 0, '2026-10-25T12:00:00'),
 -- 7400: only team-less evidence (NULL and blanks); department T7D9 is unmapped → UNKNOWN
 ('T07-E13', '1', 7001, 'T07-SOI', '7400', NULL,     '2026-10-07T08:00:00', '2026-10-07T09:00:00', 0, '2026-10-25T12:00:00'),
 ('T07-E14', '1', 7001, 'T07-SOI', '7400', N'   ',   '2026-10-07T10:00:00', '2026-10-07T11:00:00', 0, '2026-10-25T12:00:00'),
 -- 7700: three-way 1:1:1 tie → PROD-A by code point, runner-up PROD-B
 ('T07-E15', '1', 7001, 'T07-SOI', '7700', N'PROD-C', '2026-10-08T08:00:00', '2026-10-08T08:10:00', 0, '2026-10-25T12:00:00'),
 ('T07-E16', '1', 7001, 'T07-SOI', '7700', N'PROD-B', '2026-10-08T09:00:00', '2026-10-08T09:10:00', 0, '2026-10-25T12:00:00'),
 ('T07-E17', '1', 7001, 'T07-SOI', '7700', N'PROD-A', '2026-10-08T10:00:00', '2026-10-08T10:10:00', 0, '2026-10-25T12:00:00'),
 -- 7800: revision 10 outranks 9 numerically; revision 11 is observed after the cutoff and is invisible to this run
 ('T07-E18', '9',  7001, 'T07-SOI', '7800', N'PROD-A', '2026-10-09T08:00:00', '2026-10-09T08:45:00', 0, '2026-10-25T12:00:00'),
 ('T07-E18', '10', 7001, 'T07-SOI', '7800', N'PROD-B', '2026-10-09T08:00:00', '2026-10-09T08:45:00', 0, '2026-10-25T12:00:00'),
 ('T07-E18', '11', 7001, 'T07-SOI', '7800', N'PROD-A', '2026-10-09T08:00:00', '2026-10-09T08:45:00', 0, '2026-10-26T01:00:00'),
 -- 7801: a numeric revision outranks a text revision ('1' beats 'zz')
 ('T07-E22', 'zz', 7001, 'T07-SOI', '7801', N'PROD-B', '2026-10-09T08:00:00', '2026-10-09T08:15:00', 0, '2026-10-25T12:00:00'),
 ('T07-E22', '1',  7001, 'T07-SOI', '7801', N'PROD-A', '2026-10-09T08:00:00', '2026-10-09T08:15:00', 0, '2026-10-25T12:00:00'),
 -- 7900: 10 s = 0.1666… min → 0.166667; 7901: 30 µs = 0.0000005 min → 0.000001 (half away from zero, not half-even)
 ('T07-E19', '1', 7001, 'T07-SOI', '7900', N'PROD-A', '2026-10-10T08:00:00', '2026-10-10T08:00:10', 0, '2026-10-25T12:00:00'),
 ('T07-E20', '1', 7001, 'T07-SOI', '7901', N'PROD-A', '2026-10-10T08:00:00.000000', '2026-10-10T08:00:00.000030', 0, '2026-10-25T12:00:00');

INSERT WEB_APP.FOCUS_DEPT_TEAM_SKILL_REF (ACCTG_DEPT_CD, PRIMARY_TEAM, DOMINANT_SKILL, LABOR_RECORDS, LOAD_TIMESTAMP)
VALUES ('T7D1', 'PROD-A', NULL, 10, '2026-10-25T00:00:00'), ('T7D9', NULL, NULL, 0, '2026-10-25T00:00:00'),
       ('T7Q1', ' QA ', NULL, 5, '2026-10-25T00:00:00');
INSERT IE787.BERT_DAILY (BEMS_ID, ACCTG_DEPT_CD, EFFDT, EMPL_STAT_CD)
VALUES (7100, N'T7D1', '2026-01-01', N'A'), (7400, N'T7D9', '2026-01-01', N'A'), (7500, N'T7Q1', '2026-01-01', N'A'),
       (7600, N'T7D9', '2026-01-01', N'A'),                                          -- no evidence, unmapped → no row
       (7602, N'T7D1', '2026-10-01', N'A'), (7602, N'T7Q1', '2026-10-01', N'A'),     -- ambiguous latest → no row
       (7603, N'T7D1', '2026-10-01', N'T'),                                          -- not active → no row
       (7604, N'T7D1', '2026-09-01', N'A'), (7604, N'T7Q1', '2026-10-20', N'A'),     -- latest EFFDT wins → QA
       (7605, N'T7Q1', '2026-09-01', N'A'), (7605, N'T7D1', '2026-10-27', N'A');     -- effective after the cutoff date → QA
INSERT WEB_APP.FOCUS_MECH_TEAM_INFERRED (BEMS_ID, INFERRED_TEAM, SOURCE, LABOR_RECORDS, LOAD_TIMESTAMP)
VALUES (7100, 'PROD-B', 'LABOR', 50, '2026-10-25T00:00:00'), (7100, 'PROD-A', 'LABOR', 50, '2026-10-25T00:00:00');

-- guards
BEGIN TRY
    EXEC focus.usp_InferMechanicTeams @run, '2026-10-25', 0, 'S07-plurality-v2', @rows OUTPUT, @sha1 OUTPUT;
    THROW 59701, 'TEST FAILED: a zero-day window was accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51201 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51201, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59702, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC focus.usp_InferMechanicTeams 'RUN-unknown', '2026-10-25', 30, 'S07-plurality-v2', @rows OUTPUT, @sha1 OUTPUT;
    THROW 59703, 'TEST FAILED: an unknown run was accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51203 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51203, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59704, @msg, 1; END;
END CATCH;
PRINT 'PASS team inference guards (window, unknown run)';

DECLARE @readback TABLE (PersonKey varchar(64), InferredTeam nvarchar(80), Basis varchar(16), EvidenceCount int, TotalEvidenceCount int,
                         TeamlessEvidenceCount int, EffortMinutes decimal(19,6), TopShare decimal(9,8), IsTie bit, RunnerUpTeam nvarchar(80),
                         RunnerUpCount int, WindowStartUtc datetime2(6), WindowEndUtc datetime2(6), FirstEvidenceUtc datetime2(6),
                         LastEvidenceUtc datetime2(6), AcctgDeptCd varchar(10), EvidenceCoveredThroughUtc datetime2(6), LegacyTeam varchar(30),
                         LegacySource varchar(15), AlgorithmVersion varchar(64), EvidenceSha char(64));
INSERT @readback EXEC focus.usp_InferMechanicTeams @run, '2026-10-25', 30, 'S07-plurality-v2', @rows OUTPUT, @sha1 OUTPUT;
IF (SELECT COUNT(*) FROM @readback) <> @rows
   OR @rows <> (SELECT COUNT(*) FROM focus.TeamInference WHERE SourceRunId = @run)
   OR EXISTS (SELECT r.PersonKey FROM @readback AS r
              LEFT JOIN focus.TeamInference AS t ON t.SourceRunId = @run AND CAST(t.PersonKey AS varbinary(64)) = CAST(r.PersonKey AS varbinary(64))
              WHERE t.PersonKey IS NULL OR t.EvidenceSha <> r.EvidenceSha)
    THROW 59744, 'TEST FAILED: the procedure readback must return exactly the run''s stored rows', 1;
DECLARE @canon nvarchar(max) = (
    SELECT STRING_AGG(CAST(CONCAT(PersonKey, N'|', ISNULL(InferredTeam, N''), N'|', Basis, N'|', EvidenceCount, N'|', TotalEvidenceCount, N'|',
                                  TeamlessEvidenceCount, N'|', CONVERT(varchar(40), EffortMinutes), N'|', ISNULL(CONVERT(varchar(20), TopShare), ''), N'|',
                                  CONVERT(char(1), IsTie), N'|', ISNULL(RunnerUpTeam, N''), N'|', ISNULL(CONVERT(varchar(12), RunnerUpCount), ''), N'|',
                                  AlgorithmVersion) AS nvarchar(max)), NCHAR(10)) WITHIN GROUP (ORDER BY CAST(PersonKey AS varbinary(64)))
    FROM @readback);
IF focus.ufn_Sha256Hex(CONVERT(varbinary(max), CONVERT(varchar(max), ISNULL(@canon, N'') COLLATE Latin1_General_100_BIN2_UTF8))) <> @sha1
    THROW 59745, 'TEST FAILED: @ResultSha must equal SHA-256 of the documented canonical readback text', 1;

DECLARE @expected TABLE (PersonKey varchar(64), InferredTeam nvarchar(80), Basis varchar(16), EvidenceCount int, TotalEvidenceCount int,
                         TeamlessEvidenceCount int, EffortMinutes decimal(19,6), TopShare decimal(9,8), IsTie bit, RunnerUpTeam nvarchar(80),
                         RunnerUpCount int, AcctgDeptCd varchar(10));
INSERT @expected VALUES
 ('7100', N'PROD-A', 'LABOR_PLURALITY', 2, 4, 0, 90.000000, 0.50000000, 1, N'PROD-B', 2, 'T7D1'),
 ('7200', N'PROD-D', 'LABOR_PLURALITY', 3, 4, 0, 60.000000, 0.75000000, 0, N'PROD-C', 1, NULL),
 ('7300', N'PROD-A', 'LABOR_PLURALITY', 1, 1, 0, 30.000000, 1.00000000, 0, NULL, NULL, NULL),
 ('7400', NULL,      'UNKNOWN',         0, 0, 2,  0.000000, NULL,       0, NULL, NULL, 'T7D9'),
 ('7500', N'QA',     'DEPT_FALLBACK',   0, 0, 0,  0.000000, NULL,       0, NULL, NULL, 'T7Q1'),
 ('7604', N'QA',     'DEPT_FALLBACK',   0, 0, 0,  0.000000, NULL,       0, NULL, NULL, 'T7Q1'),
 ('7605', N'QA',     'DEPT_FALLBACK',   0, 0, 0,  0.000000, NULL,       0, NULL, NULL, 'T7Q1'),
 ('7700', N'PROD-A', 'LABOR_PLURALITY', 1, 3, 0, 10.000000, 0.33333333, 1, N'PROD-B', 1, NULL),
 ('7800', N'PROD-B', 'LABOR_PLURALITY', 1, 1, 0, 45.000000, 1.00000000, 0, NULL, NULL, NULL),
 ('7801', N'PROD-A', 'LABOR_PLURALITY', 1, 1, 0, 15.000000, 1.00000000, 0, NULL, NULL, NULL),
 ('7900', N'PROD-A', 'LABOR_PLURALITY', 1, 1, 0,  0.166667, 1.00000000, 0, NULL, NULL, NULL),
 ('7901', N'PROD-A', 'LABOR_PLURALITY', 1, 1, 0,  0.000001, 1.00000000, 0, NULL, NULL, NULL);
DECLARE @mine TABLE (PersonKey varchar(64));
INSERT @mine SELECT PersonKey FROM @expected UNION ALL SELECT '7600' UNION ALL SELECT '7602' UNION ALL SELECT '7603';

IF EXISTS (SELECT * FROM @expected
           EXCEPT
           SELECT PersonKey, InferredTeam, Basis, EvidenceCount, TotalEvidenceCount, TeamlessEvidenceCount, EffortMinutes, TopShare, IsTie,
                  RunnerUpTeam, RunnerUpCount, AcctgDeptCd
           FROM focus.TeamInference WHERE SourceRunId = @run)
   OR EXISTS (SELECT PersonKey, InferredTeam, Basis, EvidenceCount, TotalEvidenceCount, TeamlessEvidenceCount, EffortMinutes, TopShare, IsTie,
                     RunnerUpTeam, RunnerUpCount, AcctgDeptCd
              FROM focus.TeamInference WHERE SourceRunId = @run AND PersonKey IN (SELECT PersonKey FROM @mine)
              EXCEPT
              SELECT * FROM @expected)
BEGIN
    SELECT PersonKey, InferredTeam, Basis, EvidenceCount, TotalEvidenceCount, TeamlessEvidenceCount, EffortMinutes, TopShare, IsTie,
           RunnerUpTeam, RunnerUpCount, AcctgDeptCd
    FROM focus.TeamInference WHERE SourceRunId = @run ORDER BY PersonKey;
    THROW 59705, 'TEST FAILED: team inference rows differ from the hand-derived contract (no row expected for 7600, 7602, 7603)', 1;
END;
IF NOT EXISTS (SELECT 1 FROM focus.TeamInference WHERE SourceRunId = @run AND PersonKey = '7500'
               AND CAST(InferredTeam AS varbinary(160)) = CAST(N'QA' AS varbinary(160)))
    THROW 59706, 'TEST FAILED: the department primary team must be trimmed to exactly QA', 1;
IF EXISTS (SELECT 1 FROM focus.TeamInference WHERE SourceRunId = @run
           AND (CHARINDEX(0x00, EvidencePayload) > 0 OR ISJSON(CONVERT(varchar(max), EvidencePayload)) <> 1
                OR EvidenceSha <> focus.ufn_Sha256Hex(EvidencePayload)))
    THROW 59707, 'TEST FAILED: evidence payloads must be UTF-8 JSON whose stored SHA-256 matches the bytes', 1;
IF (SELECT JSON_VALUE(CONVERT(varchar(max), EvidencePayload), '$.legacy_team') FROM focus.TeamInference
    WHERE SourceRunId = @run AND PersonKey = '7100') <> 'PROD-A'
   OR (SELECT JSON_VALUE(CONVERT(varchar(max), EvidencePayload), '$.method') FROM focus.TeamInference
       WHERE SourceRunId = @run AND PersonKey = '7400') <> 'UNKNOWN:NO_TEAM_EVIDENCE_NO_DEPARTMENT_MAPPING'
    THROW 59708, 'TEST FAILED: payload method/legacy evidence wrong (legacy tie breaks by team code point; legacy never decides)', 1;
IF EXISTS (SELECT 1 FROM focus.TeamInference WHERE SourceRunId = @run AND PersonKey IN (SELECT PersonKey FROM @expected)
           AND (WindowStartUtc <> '2026-09-26T00:00:00' OR WindowEndUtc <> '2026-10-26T00:00:00' OR AlgorithmVersion <> 'S07-plurality-v2'))
    THROW 59709, 'TEST FAILED: the window must end at the run cutoff and span workforce.inference_window_days', 1;
PRINT 'PASS team inference contract: plurality, tie-break, effort rounding, revisions, voids, window, fallback, UNKNOWN, no invented team';

DELETE @readback;
INSERT @readback EXEC focus.usp_InferMechanicTeams @run, '2026-10-25', 30, 'S07-plurality-v2', @rows2 OUTPUT, @sha2 OUTPUT;
IF @rows2 <> @rows OR @sha2 <> @sha1 THROW 59710, 'TEST FAILED: recomputing inference inside the same CAPTURING run is not idempotent', 1;
PRINT 'PASS team inference recomputation is run-isolated and idempotent';

-- ambiguity: keys differing only by a trailing space (exact bytes differ, SQL '=' does not) fail loudly, writing nothing
EXEC focus.usp_BeginSourceRun @run2, @scope2, 't07:ambiguous', 'FIXTURE', '2026-12-26T00:00:00', @pol, 'test-ref', N'test', @r OUTPUT;
INSERT focus_stage.ClockObservation (SourceEventKey, SourceRevision, LineNumber, NativeSoi, PersonKey, Team, StartUtc, EndUtc, IsVoided, ObservedAtUtc)
VALUES ('T07-E30', '1', 7001, 'T07-SOI', '7950', N'PROD-A', '2026-12-01T08:00:00', '2026-12-01T09:00:00', 0, '2026-12-02T00:00:00'),
       ('T07-E31', '1', 7001, 'T07-SOI', '7950 ', N'PROD-B', '2026-12-01T10:00:00', '2026-12-01T11:00:00', 0, '2026-12-02T00:00:00');
BEGIN TRY
    EXEC focus.usp_InferMechanicTeams @run2, '2026-12-25', 30, 'S07-plurality-v2', @rows2 OUTPUT, @sha2 OUTPUT;
    THROW 59711, 'TEST FAILED: ambiguous person keys were merged silently', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51206 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51206, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59712, @msg, 1; END;
END CATCH;
IF EXISTS (SELECT 1 FROM focus.TeamInference WHERE SourceRunId = @run2) THROW 59713, 'TEST FAILED: a failed inference left rows behind', 1;
PRINT 'PASS ambiguous person keys fail loudly and atomically';

-- sealing: once the run completes, inference cannot be recomputed or changed (generated trigger 51250)
INSERT focus.SourceDataset (SourceDatasetId, SourceRunId, DatasetName, SourceObject, Mandatory, ReceiptStatus, RowsCaptured, QuerySha, SchemaSha,
                            ContentSha, CapturedAtUtc, CompleteReceipt, PayloadGzip)
VALUES ('DS-' + REPLICATE('7', 64), @run, 'cs_windows', N'WEB_APP.FOCUS_CS_WINDOWS', 1, 'CERTIFIED_EMPTY', 0, REPLICATE('7', 64), REPLICATE('7', 64),
        REPLICATE('0', 64), '2026-10-26T00:01:00', CAST('{"certified":true}' AS varbinary(max)), NULL);
EXEC focus.usp_CompleteSourceRun @run, '7777777777777777777777777777777777777777777777777777777777777777', 0x7B7D, 1.0;
BEGIN TRY
    EXEC focus.usp_InferMechanicTeams @run, '2026-10-25', 30, 'S07-plurality-v2', @rows2 OUTPUT, @sha2 OUTPUT;
    THROW 59714, 'TEST FAILED: inference was recomputed for a COMPLETE run', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51204 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51204, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59715, @msg, 1; END;
END CATCH;
BEGIN TRY
    DELETE focus.TeamInference WHERE SourceRunId = @run AND PersonKey = '7100';
    THROW 59716, 'TEST FAILED: a sealed inference row was deleted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51250 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51250, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59717, @msg, 1; END;
END CATCH;
BEGIN TRY
    UPDATE focus.TeamInference SET InferredTeam = N'PROD-B' WHERE SourceRunId = @run AND PersonKey = '7100';
    THROW 59718, 'TEST FAILED: a sealed inference row was changed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51250 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51250, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59719, @msg, 1; END;
END CATCH;
EXEC focus.usp_PromoteSourceHead @scope, @run, 0, N'test', @v OUTPUT;
IF (SELECT COUNT(*) FROM focus.vTeamInferenceAtHead WHERE ScopeKey = @scope AND PersonKey IN (SELECT PersonKey FROM @expected)) <> 12
    THROW 59720, 'TEST FAILED: the head view must show the head run''s own inference', 1;
PRINT 'PASS inference is sealed with its run and read through the head view';

------------------------------------------------------------------------------------------------------------------------
-- Part B — certs-to-jobs, certs-to-people and eligible people per job over a hand-written projection
------------------------------------------------------------------------------------------------------------------------
DECLARE @snp varchar(80) = 'SNP-' + REPLICATE('7', 64);
DECLARE @j1 varchar(80) = 'JOB-71' + REPLICATE('0', 62), @j2 varchar(80) = 'JOB-72' + REPLICATE('0', 62), @j3 varchar(80) = 'JOB-73' + REPLICATE('0', 62);
DECLARE @p1 varchar(80) = 'PHS-71' + REPLICATE('0', 62), @p2 varchar(80) = 'PHS-72' + REPLICATE('0', 62), @p3 varchar(80) = 'PHS-73' + REPLICATE('0', 62);
DECLARE @shift varchar(48) = 'T07:2026-10-26:S1';
DECLARE @pool varchar(80) = 'POOL-71' + REPLICATE('0', 61), @poolOther varchar(80) = 'POOL-72' + REPLICATE('0', 61), @poolBad varchar(80) = 'POOL-73' + REPLICATE('0', 61);
DECLARE @pa varchar(80) = 'PER-7a' + REPLICATE('0', 62), @pb varchar(80) = 'PER-7b' + REPLICATE('0', 62),
        @pc varchar(80) = 'PER-7c' + REPLICATE('0', 62), @pv varchar(80) = 'PER-7f' + REPLICATE('0', 62);
DECLARE @ca varchar(80) = 'CRT-7a' + REPLICATE('0', 62), @cb varchar(80) = 'CRT-7b' + REPLICATE('0', 62), @cc varchar(80) = 'CRT-7c' + REPLICATE('0', 62);
DECLARE @bab varchar(80) = 'BND-7ab' + REPLICATE('0', 61), @bnone varchar(80) = 'BND-700' + REPLICATE('0', 61);
DECLARE @ws datetime2(6) = '2026-10-26T10:00:00', @we datetime2(6) = '2026-10-26T19:30:00';

INSERT focus.Snapshot (SnapshotId, SourceRunId, PolicyId, Namespace, CensusAircraft, CensusJobs, AdmittedJobs, BlockedJobs, QuarantinedJobs,
                       ExcludedJobs, ContentSha, PayloadGzip)
VALUES (@snp, @run, @pol, 'FIXTURE', 1, 3, 2, 1, 0, 0, REPLICATE('7', 64), COMPRESS(CAST('{}' AS varbinary(max))));
INSERT focus.SnapshotAircraft (SnapshotId, LineNumber, Site, Program, SourceRows, DuplicateSourceRows, CensusJobs, AdmittedOpenJobs,
                               VerifiedCompleteJobs, BlockedJobs, QuarantinedJobs, ExcludedJobs, ExecutableOnlyJobs, ConditionalJobs,
                               StatusCountsJson, ScopeAdmission, CalendarStatus, CalendarHoles, CalendarConflictDays, DueState, DueUnknownReason)
VALUES (@snp, 7001, N'T07', N'787', 3, 0, 3, 2, 0, 1, 0, 0, 0, 0, N'{}', 'ADMIT', 'MISSING', 0, 0, 'UNKNOWN', 'TEST_FIXTURE');
INSERT focus.SnapshotJob (SnapshotId, JobId, Site, Program, LineNumber, Soi, SourceStatus, StatusClass, Team, CrewDemand, FinalQaRequired,
                          InProcessQaRequired, Disposition, FirstReasonCode, ExecutableEligible, SourceEvidenceRef)
VALUES (@snp, @j1, N'T07', N'787', 7001, 'T07-J1', 'AVAILABLE', 'OPEN', N'T07-PROD', 2, 0, 0, 'ADMITTED', NULL, 1, 'test'),
       (@snp, @j2, N'T07', N'787', 7001, 'T07-J2', 'AVAILABLE', 'OPEN', N'T07-PROD', 2, 0, 0, 'BLOCKED', 'REQUIREMENTS_UNKNOWN', 0, 'test'),
       (@snp, @j3, N'T07', N'787', 7001, 'T07-J3', 'AVAILABLE', 'OPEN', N'T07-PROD', 1, 0, 0, 'ADMITTED', NULL, 1, 'test');
INSERT focus.SnapshotPhase (SnapshotId, PhaseId, JobId, LineNumber, PhaseKind, Ordinal, SequenceInJob, IsParallelBranch, ElapsedMinutes,
                            StandardPersonMinutes, ParentElapsedMinutes, CrewDemand, RoleCode, DemandTeam, Status, Label)
VALUES (@snp, @p1, @j1, 7001, 'WORK', 0, 0, 0, 120, 240, 120, 2, 'MECHANIC', N'T07-PROD', 'OPEN', N'J1 work'),
       (@snp, @p2, @j2, 7001, 'WORK', 0, 0, 0, 120, 240, 120, 2, 'MECHANIC', N'T07-PROD', 'OPEN', N'J2 work'),
       (@snp, @p3, @j3, 7001, 'WORK', 0, 0, 0, 60, 60, 60, 1, 'MECHANIC', N'T07-PROD', 'OPEN', N'J3 work');
INSERT focus.SnapshotShift (SnapshotId, ShiftId, Site, ShiftDate, ShiftNumber, TimeZone, StartLocal, StartUtc, EndUtc, WallMinutes,
                            NominalRegularMinutes, OpenRegularMinutes, RegularCapMinutes, NoStartCutoffCoord, NoStartCutoffUtc,
                            RegularWindowsJson, ProtectedWindowsJson, OtWindowStartUtc, OtWindowEndUtc, OtMaxMinutes, DstAdjusted)
VALUES (@snp, @shift, N'T07', '2026-10-26', 1, 'America/New_York', '2026-10-26T06:00:00', '2026-10-26T10:00:00', '2026-10-26T18:30:00', 510,
        480, 450, 450, 420, '2026-10-26T17:30:00', N'[]', N'[]', '2026-10-26T18:30:00', '2026-10-26T19:30:00', 60, 0);

INSERT focus.SnapshotPerson (SnapshotId, PersonId, Namespace, BemsId, Origin, IsSynthetic, PurposeScope, InRoster, InAssignment, InInference,
                             InAttendance, IsConflicted)
VALUES (@snp, @pa, 'fixture-demo', 'T07-A',   'FIXTURE_DEMO', 0, 'ANY', 1, 1, 0, 0, 0),
       (@snp, @pb, 'fixture-demo', 'T07-B',   'FIXTURE_DEMO', 0, 'ANY', 1, 1, 0, 0, 0),
       (@snp, @pc, 'fixture-demo', 'T07-ABC', 'FIXTURE_DEMO', 0, 'ANY', 1, 1, 0, 0, 0),
       (@snp, @pv, 'virtual:T07', 'VIRTUAL-T07-S1-01', 'SYNTHETIC_VIRTUAL', 1, 'FORECAST_ONLY', 0, 0, 0, 0, 0);
INSERT focus.SnapshotPool (SnapshotId, PoolId, Site, Team, ShiftId, ShiftDate, ShiftNumber, IsProductionDay, NExecutable, NForecast,
                           ActivationNumerator, ActivationDenominator, CapExecutable, CapForecast, UnknownAvailabilityCount, ExcludedCount,
                           Basis, IsSynthetic, EligibilityProjected)
VALUES (@snp, @pool,      N'T07', N'T07-PROD',  @shift, '2026-10-26', 1, 0, 3, 3, 85, 100, 2, 2, 0, 0, 'ROSTER', 0, 1),
       (@snp, @poolOther, N'T07', N'T07-OTHER', @shift, '2026-10-26', 1, 0, 0, 0, 85, 100, 0, 0, 0, 0, 'ROSTER', 0, 1);
INSERT focus.SnapshotPoolMember (SnapshotId, PoolId, PersonId, ShiftDate, ShiftNumber, AvailabilityId, MembershipHow, AvailabilityBasis,
                                 AdmittedPresence, IsExecutable, IsForecast, RegularCapMinutes, OtCapMinutes, OtStartUtc, OtEndUtc)
VALUES (@snp, @pool, @pa, '2026-10-26', 1, 'AVL-7a' + REPLICATE('0', 62), 'ASSIGNED', 'SCHEDULED_ROSTER', 0, 1, 1, 450, 60, '2026-10-26T18:30:00', '2026-10-26T19:30:00'),
       (@snp, @pool, @pb, '2026-10-26', 1, 'AVL-7b' + REPLICATE('0', 62), 'ASSIGNED', 'SCHEDULED_ROSTER', 0, 1, 1, 450, 60, '2026-10-26T18:30:00', '2026-10-26T19:30:00'),
       (@snp, @pool, @pc, '2026-10-26', 1, 'AVL-7c' + REPLICATE('0', 62), 'ASSIGNED', 'SCHEDULED_ROSTER', 0, 1, 1, 450, 60, '2026-10-26T18:30:00', '2026-10-26T19:30:00');

INSERT focus.SnapshotCertification (SnapshotId, CertId, CertCode, CertType, InRequirements, InAlternatives, InHoldings, InCourseMap, InQaPolicy, IsHoldable)
VALUES (@snp, @ca, 'A', NULL, 1, 0, 1, 0, 0, 1), (@snp, @cb, 'B', NULL, 1, 0, 1, 0, 0, 1), (@snp, @cc, 'C', NULL, 0, 0, 1, 0, 0, 1);
INSERT focus.SnapshotRequirementBundle (SnapshotId, BundleId, Origin, GroupCount, CanonicalText)
VALUES (@snp, @bab, 'JOB_REQUIREMENT', 2, N'(A) AND (B)'), (@snp, @bnone, 'AFFIRMATIVELY_NONE', 0, N'');
INSERT focus.SnapshotRequirementGroup (SnapshotId, BundleId, GroupOrdinal, GroupOrigin, AlternativeGroupId, ApprovalRef, OptionCount)
VALUES (@snp, @bab, 1, 'POSITIVE_CODE', NULL, NULL, 1), (@snp, @bab, 2, 'POSITIVE_CODE', NULL, NULL, 1);
INSERT focus.SnapshotRequirementOption (SnapshotId, BundleId, GroupOrdinal, OptionOrdinal, CertId)
VALUES (@snp, @bab, 1, 1, @ca), (@snp, @bab, 2, 1, @cb);
INSERT focus.SnapshotJobRequirement (SnapshotId, JobId, LineNumber, Soi, CensusState, BundleId, Basis, PositiveRowsKept, PositiveRowsDropped,
                                     DistinctPositiveCodes, ApprovedGroups, UnapprovedAlternativeRows, HasAffirmativeCensus, CensusEvidenceRef,
                                     ReworkClass, RequirementText)
VALUES (@snp, @j1, 7001, 'T07-J1', 'REQUIRED', @bab, 'NEO_SOI_CERT_REQUIREMENTS+APPROVED_ALTERNATIVES', 2, 0, 2, 0, 0, 0, NULL, NULL, N'(A) AND (B)'),
       (@snp, @j2, 7001, 'T07-J2', 'UNKNOWN', NULL, 'NO_POSITIVE_ROWS_AND_NO_AFFIRMATIVE_CENSUS', 0, 0, 0, 0, 0, 0, NULL, 'NC', NULL),
       (@snp, @j3, 7001, 'T07-J3', 'AFFIRMATIVELY_NONE', @bnone, 'REQUIREMENT_CENSUS_AFFIRMATIVELY_NONE', 0, 0, 0, 0, 0, 1, N'CENSUS-T07-J3', NULL, N'');
INSERT focus.SnapshotRoleDemand (SnapshotId, PhaseId, SlotOrdinal, JobId, RoleCode, CrewCount, DemandTeam, BundleId, CensusState, DemandBasis, BlockedReason)
VALUES (@snp, @p1, 1, @j1, 'MECHANIC', 2, N'T07-PROD', @bab,   'REQUIRED',           'FOCUS_FLOW_BUDGET.TOTAL_MECHANICS_SIMULTANEOUS', NULL),
       (@snp, @p2, 1, @j2, 'MECHANIC', 2, N'T07-PROD', NULL,   'UNKNOWN',            'FOCUS_FLOW_BUDGET.TOTAL_MECHANICS_SIMULTANEOUS', 'REQUIREMENTS_UNKNOWN'),
       (@snp, @p3, 1, @j3, 'MECHANIC', 1, N'T07-PROD', @bnone, 'AFFIRMATIVELY_NONE', 'FOCUS_FLOW_BUDGET.TOTAL_MECHANICS_SIMULTANEOUS', NULL);
INSERT focus.SnapshotPersonHolding (SnapshotId, HoldingId, PersonId, CertId, SourceOrdinal, RawStatus, RawLastCertDate, RawCertExpDate, Status,
                                    StartForm, StartProblem, ExpiryForm, ExpiryProblem, Validity, ValidFromUtc, ValidToUtc, DateTimezone,
                                    Applicability, RevokedAtUtc, RevocationWindows)
VALUES (@snp, 'HLD-71' + REPLICATE('0', 62), @pa, @ca, 1, 'ACTIVE', '2026/01/01', '2027/12/31', 'ACTIVE', 'SLASH', NULL, 'SLASH', NULL, 'BOUNDED',
        '2026-01-01T05:00:00', '2028-01-01T05:00:00', 'America/New_York', 'ALL_JOBS_REQUIRING_CODE', NULL, 0),
       (@snp, 'HLD-72' + REPLICATE('0', 62), @pb, @cb, 2, 'ACTIVE', '2026/01/01', '2027/12/31', 'ACTIVE', 'SLASH', NULL, 'SLASH', NULL, 'BOUNDED',
        '2026-01-01T05:00:00', '2028-01-01T05:00:00', 'America/New_York', 'ALL_JOBS_REQUIRING_CODE', NULL, 0),
       (@snp, 'HLD-73' + REPLICATE('0', 62), @pc, @ca, 3, 'ACTIVE', '2026-01-01', '2027-12-31', 'ACTIVE', 'ISO', NULL, 'ISO', NULL, 'BOUNDED',
        '2026-01-01T05:00:00', '2028-01-01T05:00:00', 'America/New_York', 'ALL_JOBS_REQUIRING_CODE', NULL, 0),
       (@snp, 'HLD-74' + REPLICATE('0', 62), @pc, @cb, 4, 'CURRENT', '20260101', '20271231', 'ACTIVE', 'COMPACT', NULL, 'COMPACT', NULL, 'BOUNDED',
        '2026-01-01T05:00:00', '2028-01-01T05:00:00', 'America/New_York', 'ALL_JOBS_REQUIRING_CODE', NULL, 0),
       (@snp, 'HLD-75' + REPLICATE('0', 62), @pc, @cc, 5, 'VALID', '2026/01/01', '9999/12/31', 'ACTIVE', 'SLASH', NULL, 'SENTINEL', NULL, 'PERPETUAL',
        '2026-01-01T05:00:00', NULL, 'America/New_York', 'ALL_JOBS_REQUIRING_CODE', NULL, 0);
INSERT focus.SnapshotQualification (SnapshotId, PoolId, BundleId, PersonId, WindowStartUtc, WindowEndUtc, Decision, DecisionCode,
                                    QualifiedFromUtc, QualifiedToUtc, QualifiedPieces, QualifiedIntervalsJson, MissingDetail)
VALUES (@snp, @pool, @bab, @pa, @ws, @we, 'NOT_QUALIFIED', 'CERT_BUNDLE_NOT_HELD', NULL, NULL, 0, NULL, N'missing (B:NOT_HELD)'),
       (@snp, @pool, @bab, @pb, @ws, @we, 'NOT_QUALIFIED', 'CERT_BUNDLE_NOT_HELD', NULL, NULL, 0, NULL, N'missing (A:NOT_HELD)'),
       (@snp, @pool, @bab, @pc, @ws, @we, 'QUALIFIED_WHOLE_WINDOW', 'CERT_BUNDLE_HELD', @ws, @we, 1, NULL, NULL),
       (@snp, @pool, @bnone, @pa, @ws, @we, 'NO_REQUIREMENTS', 'AFFIRMATIVELY_NONE', @ws, @we, 1, NULL, NULL),
       (@snp, @pool, @bnone, @pb, @ws, @we, 'NO_REQUIREMENTS', 'AFFIRMATIVELY_NONE', @ws, @we, 1, NULL, NULL),
       (@snp, @pool, @bnone, @pc, @ws, @we, 'NO_REQUIREMENTS', 'AFFIRMATIVELY_NONE', @ws, @we, 1, NULL, NULL);
INSERT focus.SnapshotQualificationReason (SnapshotId, PoolId, BundleId, PersonId, GroupOrdinal, OptionOrdinal, Reason, HoldingId)
VALUES (@snp, @pool, @bab, @pa, 1, 1, 'VALID', 'HLD-71' + REPLICATE('0', 62)), (@snp, @pool, @bab, @pa, 2, 1, 'NOT_HELD', NULL),
       (@snp, @pool, @bab, @pb, 1, 1, 'NOT_HELD', NULL), (@snp, @pool, @bab, @pb, 2, 1, 'VALID', 'HLD-72' + REPLICATE('0', 62)),
       (@snp, @pool, @bab, @pc, 1, 1, 'VALID', 'HLD-73' + REPLICATE('0', 62)), (@snp, @pool, @bab, @pc, 2, 1, 'VALID', 'HLD-74' + REPLICATE('0', 62));

-- A12/A34: the job needs A AND B from each of 2 people; A-only and B-only together cover {A, B}, but only ABC qualifies
IF (SELECT COUNT(*) FROM focus.vEligiblePersonJobShift WHERE SnapshotId = @snp AND JobId = @j1) <> 1
   OR NOT EXISTS (SELECT 1 FROM focus.vEligiblePersonJobShift WHERE SnapshotId = @snp AND JobId = @j1 AND PersonId = @pc
                  AND Decision = 'QUALIFIED_WHOLE_WINDOW' AND EligibleExecutable = 1 AND EligibleForecast = 1 AND PoolId = @pool)
    THROW 59721, 'TEST FAILED: vEligiblePersonJobShift must return only the individual superset person', 1;
IF (SELECT COUNT(*) FROM focus.vEligiblePersonJob WHERE SnapshotId = @snp AND JobId = @j1) <> 1
   OR (SELECT PersonId FROM focus.vEligiblePersonJob WHERE SnapshotId = @snp AND JobId = @j1) <> @pc
   OR (SELECT ExecutableShifts FROM focus.vEligiblePersonJob WHERE SnapshotId = @snp AND JobId = @j1) <> 1
    THROW 59722, 'TEST FAILED: vEligiblePersonJob must return only the individual superset person', 1;
IF NOT EXISTS (SELECT 1 FROM focus.vRoleSlotCoverage WHERE SnapshotId = @snp AND JobId = @j1 AND PoolId = @pool
               AND QualifiedExecutableWhole = 1 AND ExecutableShortfall = 1 AND ExecutableCheck = 'CREW_UNQUALIFIED')
    THROW 59723, 'TEST FAILED: a crew of 2 with one qualified person must wait (CREW_UNQUALIFIED), never borrow or pool certificates', 1;
IF EXISTS (SELECT 1 FROM focus.vRoleSlotCoverage WHERE SnapshotId = @snp AND JobId = @j1 AND PoolId <> @pool)
    THROW 59724, 'TEST FAILED: another team''s pool was offered for the job (borrowing)', 1;
PRINT 'PASS only the individual superset qualifies; a union across two people never does; no borrowing (A11, A12, A34)';

-- A14: UNKNOWN requirements are blocked, never cert-free; an affirmed no-cert job still needs its crew
IF EXISTS (SELECT 1 FROM focus.vEligiblePersonJobShift WHERE SnapshotId = @snp AND JobId = @j2)
   OR EXISTS (SELECT 1 FROM focus.vRoleSlotCoverage WHERE SnapshotId = @snp AND JobId = @j2)
    THROW 59725, 'TEST FAILED: a job with UNKNOWN requirements appeared as staffable', 1;
IF (SELECT COUNT(*) FROM focus.vCertsToJobs WHERE SnapshotId = @snp AND JobId = @j2 AND CensusState = 'UNKNOWN' AND BundleId IS NULL AND GroupOrdinal IS NULL) <> 1
    THROW 59726, 'TEST FAILED: vCertsToJobs must show the UNKNOWN job once with no groups', 1;
IF (SELECT COUNT(*) FROM focus.vEligiblePersonJobShift WHERE SnapshotId = @snp AND JobId = @j3 AND Decision = 'NO_REQUIREMENTS') <> 3
   OR NOT EXISTS (SELECT 1 FROM focus.vRoleSlotCoverage WHERE SnapshotId = @snp AND JobId = @j3 AND CrewCount = 1 AND ExecutableCheck = 'QUALIFIED_AND_CAP_OK')
    THROW 59727, 'TEST FAILED: an affirmatively cert-free job must waive only the certificate check, not the crew', 1;
BEGIN TRY
    UPDATE focus.SnapshotJobRequirement SET BundleId = @bnone WHERE SnapshotId = @snp AND JobId = @j2;
    THROW 59728, 'TEST FAILED: an UNKNOWN requirement was given a bundle', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 547 OR ERROR_MESSAGE() NOT LIKE '%CK_SnapshotJobRequirement_State%'
    BEGIN SET @msg = CONCAT('TEST FAILED: expected CK_SnapshotJobRequirement_State, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59729, @msg, 1; END;
END CATCH;
PRINT 'PASS UNKNOWN requirements never qualify anyone; affirmative no-cert waives only certificates (A14)';

-- certs-to-jobs and certs-to-people
IF (SELECT COUNT(*) FROM focus.vCertsToJobs WHERE SnapshotId = @snp AND JobId = @j1) <> 2
   OR NOT EXISTS (SELECT 1 FROM focus.vCertsToJobs WHERE SnapshotId = @snp AND JobId = @j1 AND GroupOrdinal = 1 AND CAST(CertCode AS varbinary(100)) = CAST('A' AS varbinary(100)))
   OR NOT EXISTS (SELECT 1 FROM focus.vCertsToJobs WHERE SnapshotId = @snp AND JobId = @j1 AND GroupOrdinal = 2 AND CAST(CertCode AS varbinary(100)) = CAST('B' AS varbinary(100)))
    THROW 59730, 'TEST FAILED: vCertsToJobs must list (A) AND (B) for job 1', 1;
IF (SELECT COUNT(*) FROM focus.vCertsToPeople WHERE SnapshotId = @snp) <> 5
   OR (SELECT COUNT(*) FROM focus.vCertsToPeople WHERE SnapshotId = @snp AND PersonId = @pc AND UsableStatusAndDates = 1) <> 3
    THROW 59731, 'TEST FAILED: vCertsToPeople must list every holding (equivalent date encodings agree)', 1;
PRINT 'PASS certs-to-jobs and certs-to-people views';

-- constraints that keep the projection honest
BEGIN TRY   -- A37: floor(85 x 1 / 100) = 0, never a minimum of one
    INSERT focus.SnapshotPool (SnapshotId, PoolId, Site, Team, ShiftId, ShiftDate, ShiftNumber, IsProductionDay, NExecutable, NForecast,
                               ActivationNumerator, ActivationDenominator, CapExecutable, CapForecast, UnknownAvailabilityCount, ExcludedCount,
                               Basis, IsSynthetic, EligibilityProjected)
    VALUES (@snp, @poolBad, N'T07', N'T07-BAD', @shift, '2026-10-26', 1, 0, 1, 1, 85, 100, 1, 1, 0, 0, 'ROSTER', 0, 0);
    THROW 59732, 'TEST FAILED: a pool of 1 was given cap 1', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 547 OR ERROR_MESSAGE() NOT LIKE '%CK_SnapshotPool_Caps%'
    BEGIN SET @msg = CONCAT('TEST FAILED: expected CK_SnapshotPool_Caps, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59733, @msg, 1; END;
END CATCH;
BEGIN TRY   -- A10: one person, one pool per shift
    INSERT focus.SnapshotPoolMember (SnapshotId, PoolId, PersonId, ShiftDate, ShiftNumber, AvailabilityId, MembershipHow, AvailabilityBasis,
                                     AdmittedPresence, IsExecutable, IsForecast, RegularCapMinutes, OtCapMinutes, OtStartUtc, OtEndUtc)
    VALUES (@snp, @poolOther, @pc, '2026-10-26', 1, 'AVL-7d' + REPLICATE('0', 62), 'ASSIGNED', 'SCHEDULED_ROSTER', 0, 1, 1, 450, 0, NULL, NULL);
    THROW 59734, 'TEST FAILED: a person was admitted to two pools of the same shift', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 2627 OR ERROR_MESSAGE() NOT LIKE '%UX_SnapshotPoolMember_OnePoolPerShift%'
    BEGIN SET @msg = CONCAT('TEST FAILED: expected UX_SnapshotPoolMember_OnePoolPerShift, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59735, @msg, 1; END;
END CATCH;
BEGIN TRY   -- A64: a synthetic person can never be an executable member
    INSERT focus.SnapshotPoolMember (SnapshotId, PoolId, PersonId, ShiftDate, ShiftNumber, AvailabilityId, MembershipHow, AvailabilityBasis,
                                     AdmittedPresence, IsExecutable, IsForecast, RegularCapMinutes, OtCapMinutes, OtStartUtc, OtEndUtc)
    VALUES (@snp, @pool, @pv, '2026-10-26', 1, 'AVL-7f' + REPLICATE('0', 62), 'SYNTHETIC', 'SYNTHETIC', 0, 1, 1, 450, 0, NULL, NULL);
    THROW 59736, 'TEST FAILED: a synthetic person was admitted as an executable member', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 547 OR (ERROR_MESSAGE() NOT LIKE '%CK_SnapshotPoolMember_Basis%' AND ERROR_MESSAGE() NOT LIKE '%CK_SnapshotPoolMember_Exec%')
    BEGIN SET @msg = CONCAT('TEST FAILED: expected CK_SnapshotPoolMember_Basis/Exec, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59737, @msg, 1; END;
END CATCH;
BEGIN TRY   -- A13: an unknown expiry is never unlimited validity
    INSERT focus.SnapshotPersonHolding (SnapshotId, HoldingId, PersonId, CertId, SourceOrdinal, RawStatus, RawLastCertDate, RawCertExpDate, Status,
                                        StartForm, StartProblem, ExpiryForm, ExpiryProblem, Validity, ValidFromUtc, ValidToUtc, DateTimezone,
                                        Applicability, RevokedAtUtc, RevocationWindows)
    VALUES (@snp, 'HLD-76' + REPLICATE('0', 62), @pa, @cb, 6, 'ACTIVE', '2026/01/01', '', 'ACTIVE', 'SLASH', NULL, NULL, 'BLANK', 'BOUNDED',
            '2026-01-01T05:00:00', NULL, 'America/New_York', 'ALL_JOBS_REQUIRING_CODE', NULL, 0);
    THROW 59738, 'TEST FAILED: a blank expiry was stored as bounded validity', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 547 OR ERROR_MESSAGE() NOT LIKE '%CK_SnapshotPersonHolding_Validity%'
    BEGIN SET @msg = CONCAT('TEST FAILED: expected CK_SnapshotPersonHolding_Validity, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59739, @msg, 1; END;
END CATCH;
BEGIN TRY   -- whole-window decisions must cover the whole window exactly
    UPDATE focus.SnapshotQualification SET QualifiedFromUtc = DATEADD(minute, 30, @ws)
    WHERE SnapshotId = @snp AND PoolId = @pool AND BundleId = @bab AND PersonId = @pc;
    THROW 59740, 'TEST FAILED: a partial interval was labelled QUALIFIED_WHOLE_WINDOW', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 547 OR ERROR_MESSAGE() NOT LIKE '%CK_SnapshotQualification_Decision%'
    BEGIN SET @msg = CONCAT('TEST FAILED: expected CK_SnapshotQualification_Decision, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59741, @msg, 1; END;
END CATCH;
BEGIN TRY   -- a VALID reason must cite the covering holding (the evidence id a crew role quotes; V5 CERT_EVIDENCE_FORGED)
    UPDATE focus.SnapshotQualificationReason SET HoldingId = NULL
    WHERE SnapshotId = @snp AND PoolId = @pool AND BundleId = @bab AND PersonId = @pc AND GroupOrdinal = 1 AND OptionOrdinal = 1;
    THROW 59742, 'TEST FAILED: a VALID reason without its holding was stored', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 547 OR ERROR_MESSAGE() NOT LIKE '%CK_SnapshotQualificationReason_Reason%'
    BEGIN SET @msg = CONCAT('TEST FAILED: expected CK_SnapshotQualificationReason_Reason, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59743, @msg, 1; END;
END CATCH;
PRINT 'PASS projection constraints: floor(85N/100) caps, one pool per shift, synthetic never executable, unknown dates never unlimited, exact windows';
