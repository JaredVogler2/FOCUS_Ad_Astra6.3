-- 07_workforce_eligibility.sql — SQL team inference (C07) and the workforce / certification / eligibility read views
-- over the S06 snapshot projections (hand-written; S06). Normative rules: docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md.
--
-- What lives here and why:
--   * focus.usp_InferMechanicTeams — the ONLY place team inference is computed. It runs inside the source run being
--     captured (Status = 'CAPTURING'), so the snapshot of run R carries R's own inference. Count plurality decides;
--     effort is a separate, exactly rounded interval union; ties break by team-name code point; department fallback
--     comes only from WEB_APP.FOCUS_DEPT_TEAM_SKILL_REF; payloads are UTF-8. Callers need EXECUTE only (ownership
--     chaining covers the reads of WEB_APP, IE787 and focus_stage and the writes to focus.TeamInference).
--   * Read views (certs-to-jobs, certs-to-people, eligible people per job and per job-shift, role-slot coverage, team
--     inference at the head). They JOIN what the Python authority (focus/eligibility.py, focus/data/workforce.py) wrote
--     into the snapshot projections. Nothing here re-derives a qualification decision.
--   * Exact text: every predicate on native text compares bytes (CAST(... AS varbinary(n))), because SQL Server '='
--     ignores trailing spaces under every collation and letter case under the default CI collation.
-- Error numbers 51201–51249 (51250 and up are the generated S06 lifecycle triggers, e.g. 51250 = TeamInference sealed).
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- Team inference for one CAPTURING source run (algorithm S07-plurality-v2).
--   @SourceRunId       the run being captured
--   @CutoffLocalDate   the run cutoff's site-local calendar date (policy shift.timezone), computed by the caller
--   @WindowDays        policy workforce.inference_window_days (30)
--   @AlgorithmVersion  recorded on every row, e.g. 'S07-plurality-v2'
--   @RowsWritten       rows of this run after the call
--   @ResultSha         SHA-256 (lowercase hex) of the canonical readback text (format in docs/reference/07 §5.6)
CREATE OR ALTER PROCEDURE focus.usp_InferMechanicTeams
    @SourceRunId varchar(80), @CutoffLocalDate date, @WindowDays int, @AlgorithmVersion varchar(64),
    @RowsWritten int OUTPUT, @ResultSha char(64) OUTPUT
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @WindowDays IS NULL OR @WindowDays < 1 OR @WindowDays > 366
        THROW 51201, 'TEAM_INFERENCE_WINDOW_INVALID: workforce.inference_window_days must be between 1 and 366', 1;
    IF @AlgorithmVersion IS NULL OR LEN(@AlgorithmVersion) = 0
        THROW 51202, 'TEAM_INFERENCE_ALGORITHM_VERSION_MISSING', 1;
    IF @CutoffLocalDate IS NULL
        THROW 51207, 'TEAM_INFERENCE_LOCAL_DATE_INVALID: the cutoff site-local date is required', 1;

    BEGIN TRANSACTION;
    DECLARE @status varchar(16), @cutoff datetime2(6), @scope nvarchar(128);
    SELECT @status = Status, @cutoff = CutoffUtc, @scope = ScopeKey
      FROM focus.SourceRun WITH (UPDLOCK, HOLDLOCK) WHERE SourceRunId = @SourceRunId;   -- blocks a concurrent completion
    IF @status IS NULL THROW 51203, 'TEAM_INFERENCE_RUN_NOT_FOUND', 1;
    IF @status <> 'CAPTURING'
        THROW 51204, 'TEAM_INFERENCE_RUN_NOT_CAPTURING: inference is computed only inside the run being captured', 1;
    IF ABS(DATEDIFF(day, CONVERT(date, @cutoff), @CutoffLocalDate)) > 1
        THROW 51207, 'TEAM_INFERENCE_LOCAL_DATE_INVALID: the cutoff site-local date must be within one day of the UTC cutoff date', 1;
    DECLARE @lock int, @resource nvarchar(255) = N'FOCUS_TEAM_INFERENCE:' + @scope;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 30000;
    IF @lock < 0 THROW 51205, 'TEAM_INFERENCE_LOCK_UNAVAILABLE: another inference holds the scope lock', 1;

    DECLARE @windowStart datetime2(6) = DATEADD(day, -@WindowDays, @cutoff), @windowEnd datetime2(6) = @cutoff;
    DECLARE @covered datetime2(6) = (SELECT CoveredThroughUtc FROM focus_stage.ProducerReceipt
                                     WHERE CAST(Feed AS varbinary(32)) = CAST('clock_observations' AS varbinary(32)));

    DELETE FROM focus.TeamInference WHERE SourceRunId = @SourceRunId;   -- run-isolated: a recomputation replaces only this run's rows

    -- 1. Admitted evidence: latest VISIBLE revision per event (ObservedAtUtc <= cutoff; numeric revisions outrank text,
    --    10 beats 9), voided latest removes the event, interval start inside [window start, window end).
    CREATE TABLE #Admitted (
        PersonBin varbinary(64) NOT NULL,
        PersonKey varchar(64) COLLATE DATABASE_DEFAULT NOT NULL,
        Team nvarchar(80) COLLATE Latin1_General_BIN2 NULL,
        StartUtc datetime2(6) NOT NULL,
        EndUtc datetime2(6) NOT NULL);
    INSERT #Admitted (PersonBin, PersonKey, Team, StartUtc, EndUtc)
    SELECT CAST(x.PersonKey AS varbinary(64)), x.PersonKey,
           NULLIF(LTRIM(RTRIM(x.Team)), N'') COLLATE Latin1_General_BIN2, x.StartUtc, x.EndUtc
    FROM (SELECT c.PersonKey, c.Team, c.StartUtc, c.EndUtc, c.IsVoided,
                 ROW_NUMBER() OVER (PARTITION BY CAST(c.SourceEventKey AS varbinary(256))
                                    ORDER BY TRY_CONVERT(bigint, c.SourceRevision) DESC,
                                             CAST(c.SourceRevision AS varbinary(64)) DESC) AS rn
          FROM focus_stage.ClockObservation AS c
          WHERE c.ObservedAtUtc <= @cutoff) AS x
    WHERE x.rn = 1 AND x.IsVoided = 0 AND x.StartUtc >= @windowStart AND x.StartUtc < @windowEnd;

    IF EXISTS (SELECT 1 FROM #Admitted GROUP BY PersonKey HAVING COUNT(DISTINCT PersonBin) > 1)
        THROW 51206, 'TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS: two clock person keys differ only by letter case or trailing spaces', 1;

    CREATE TABLE #People (PersonBin varbinary(64) NOT NULL PRIMARY KEY, PersonKey varchar(64) NOT NULL, Teamless int NOT NULL);
    INSERT #People (PersonBin, PersonKey, Teamless)
    SELECT PersonBin, MAX(PersonKey), SUM(CASE WHEN Team IS NULL THEN 1 ELSE 0 END) FROM #Admitted GROUP BY PersonBin;

    -- 2 + 3. Count and effort per (person, team). Effort = running-max island union (touching intervals merge),
    --        microseconds summed once, rounded half away from zero to 6 dp. The COUNT decides; effort never does.
    CREATE TABLE #TeamStats (
        PersonBin varbinary(64) NOT NULL, Team nvarchar(80) COLLATE Latin1_General_BIN2 NOT NULL,
        n bigint NOT NULL, FirstUtc datetime2(6) NOT NULL, LastUtc datetime2(6) NOT NULL, EffortMinutes decimal(19,6) NOT NULL,
        PRIMARY KEY (PersonBin, Team));
    WITH marked AS (
        SELECT PersonBin, Team, StartUtc, EndUtc,
               MAX(EndUtc) OVER (PARTITION BY PersonBin, Team ORDER BY StartUtc, EndUtc
                                 ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS PriorMaxEnd
        FROM #Admitted WHERE Team IS NOT NULL),
    islands AS (
        SELECT PersonBin, Team, StartUtc, EndUtc,
               SUM(CASE WHEN PriorMaxEnd IS NULL OR StartUtc > PriorMaxEnd THEN 1 ELSE 0 END)
                   OVER (PARTITION BY PersonBin, Team ORDER BY StartUtc, EndUtc ROWS UNBOUNDED PRECEDING) AS IslandNo
        FROM marked),
    spans AS (
        SELECT PersonBin, Team, MIN(StartUtc) AS S, MAX(EndUtc) AS E, COUNT_BIG(*) AS Records
        FROM islands GROUP BY PersonBin, Team, IslandNo)
    INSERT #TeamStats (PersonBin, Team, n, FirstUtc, LastUtc, EffortMinutes)
    SELECT PersonBin, Team, SUM(Records), MIN(S), MAX(E),
           CONVERT(decimal(19,6), ROUND(CONVERT(decimal(38,12), SUM(DATEDIFF_BIG(microsecond, S, E))) / 60000000, 6))
    FROM spans GROUP BY PersonBin, Team;

    -- 4. Rank: count desc, team name code point asc (BIN2). Runner-up = next in the same order.
    CREATE TABLE #Plurality (
        PersonBin varbinary(64) NOT NULL PRIMARY KEY, Team nvarchar(80) COLLATE Latin1_General_BIN2 NOT NULL,
        n bigint NOT NULL, total_n bigint NOT NULL, second_n bigint NULL, second_team nvarchar(80) COLLATE Latin1_General_BIN2 NULL,
        first_utc datetime2(6) NOT NULL, last_utc datetime2(6) NOT NULL, EffortMinutes decimal(19,6) NOT NULL);
    INSERT #Plurality (PersonBin, Team, n, total_n, second_n, second_team, first_utc, last_utc, EffortMinutes)
    SELECT PersonBin, Team, n, total_n, second_n, second_team, first_utc, last_utc, EffortMinutes
    FROM (SELECT s.PersonBin, s.Team, s.n, s.EffortMinutes,
                 ROW_NUMBER() OVER (PARTITION BY s.PersonBin ORDER BY s.n DESC, s.Team ASC) AS rn,
                 SUM(s.n) OVER (PARTITION BY s.PersonBin) AS total_n,
                 LEAD(s.n) OVER (PARTITION BY s.PersonBin ORDER BY s.n DESC, s.Team ASC) AS second_n,
                 LEAD(s.Team) OVER (PARTITION BY s.PersonBin ORDER BY s.n DESC, s.Team ASC) AS second_team,
                 MIN(s.FirstUtc) OVER (PARTITION BY s.PersonBin) AS first_utc,
                 MAX(s.LastUtc) OVER (PARTITION BY s.PersonBin) AS last_utc
          FROM #TeamStats AS s) AS r
    WHERE r.rn = 1;

    -- Legacy evidence (never decides): top FOCUS_MECH_TEAM_INFERRED row by LABOR_RECORDS desc, team code point asc.
    CREATE TABLE #Legacy (PersonBin varbinary(64) NOT NULL PRIMARY KEY, LegacyTeam varchar(30) NULL, LegacySource varchar(15) NULL, LegacyRecords int NULL);
    INSERT #Legacy (PersonBin, LegacyTeam, LegacySource, LegacyRecords)
    SELECT x.PersonBin, x.INFERRED_TEAM, x.SOURCE, x.LABOR_RECORDS
    FROM (SELECT CAST(CONVERT(varchar(64), l.BEMS_ID) AS varbinary(64)) AS PersonBin, l.INFERRED_TEAM, l.SOURCE, l.LABOR_RECORDS,
                 ROW_NUMBER() OVER (PARTITION BY l.BEMS_ID ORDER BY l.LABOR_RECORDS DESC, CAST(l.INFERRED_TEAM AS varbinary(30)) ASC) AS rn
          FROM WEB_APP.FOCUS_MECH_TEAM_INFERRED AS l) AS x
    WHERE x.rn = 1;

    -- Department: the person's IE787.BERT_DAILY rows effective on or before the cutoff's site-local date; the latest EFFDT
    -- wins (an undated row only when no dated row exists); several different (department, status) values at that rank
    -- are ambiguous and give no department. Mapped = active ('A', exact) and a non-blank PRIMARY_TEAM (exact dept match).
    CREATE TABLE #Dept (PersonBin varbinary(64) NOT NULL PRIMARY KEY, PersonKey varchar(64) NOT NULL, AcctgDeptCd varchar(10) NULL,
                        PrimaryTeam nvarchar(80) NULL, Mapped bit NOT NULL);
    WITH hr AS (
        SELECT b.BEMS_ID, b.ACCTG_DEPT_CD, b.EMPL_STAT_CD,
               DENSE_RANK() OVER (PARTITION BY b.BEMS_ID ORDER BY CASE WHEN b.EFFDT IS NULL THEN 1 ELSE 0 END, b.EFFDT DESC) AS dr
        FROM IE787.BERT_DAILY AS b
        WHERE b.EFFDT IS NULL OR b.EFFDT <= @CutoffLocalDate),
    latest AS (
        SELECT BEMS_ID,
               COUNT(DISTINCT CONCAT(CONVERT(varchar(20), CAST(ACCTG_DEPT_CD AS varbinary(8)), 2), '|',
                                     CONVERT(varchar(8), CAST(EMPL_STAT_CD AS varbinary(2)), 2))) AS Variants,
               MAX(ACCTG_DEPT_CD) AS AcctgDeptCd, MAX(EMPL_STAT_CD) AS EmplStatCd
        FROM hr WHERE dr = 1 GROUP BY BEMS_ID)
    INSERT #Dept (PersonBin, PersonKey, AcctgDeptCd, PrimaryTeam, Mapped)
    SELECT CAST(CONVERT(varchar(64), l.BEMS_ID) AS varbinary(64)), CONVERT(varchar(64), l.BEMS_ID),
           CASE WHEN l.Variants = 1 THEN CONVERT(varchar(10), l.AcctgDeptCd) END,
           CASE WHEN l.Variants = 1 THEN CONVERT(nvarchar(80), NULLIF(LTRIM(RTRIM(r.PRIMARY_TEAM)), '')) END,
           CASE WHEN l.Variants = 1 AND CAST(l.EmplStatCd AS varbinary(2)) = CAST(N'A' AS varbinary(2))
                     AND NULLIF(LTRIM(RTRIM(r.PRIMARY_TEAM)), '') IS NOT NULL THEN 1 ELSE 0 END
    FROM latest AS l
    LEFT JOIN WEB_APP.FOCUS_DEPT_TEAM_SKILL_REF AS r
           ON l.Variants = 1
          AND CAST(CONVERT(nvarchar(10), r.ACCTG_DEPT_CD) AS varbinary(20)) = CAST(CONVERT(nvarchar(10), l.AcctgDeptCd) AS varbinary(20));

    -- 5. LABOR_PLURALITY rows (any team evidence decides by count alone).
    INSERT focus.TeamInference (SourceRunId, PersonKey, InferredTeam, Basis, WindowStartUtc, WindowEndUtc, EvidenceCount, TotalEvidenceCount,
                                TeamlessEvidenceCount, EffortMinutes, TopShare, RunnerUpTeam, RunnerUpCount, IsTie, FirstEvidenceUtc,
                                LastEvidenceUtc, AcctgDeptCd, EvidenceCoveredThroughUtc, LegacyTeam, LegacySource, AlgorithmVersion,
                                EvidenceSha, EvidencePayload)
    SELECT @SourceRunId, pe.PersonKey, p.Team, 'LABOR_PLURALITY', @windowStart, @windowEnd, CONVERT(int, p.n), CONVERT(int, p.total_n),
           pe.Teamless, p.EffortMinutes, CONVERT(decimal(9,8), ROUND(CONVERT(decimal(38,20), p.n) / p.total_n, 8)),
           p.second_team, CONVERT(int, p.second_n), CASE WHEN p.n = p.second_n THEN 1 ELSE 0 END, p.first_utc, p.last_utc,
           d.AcctgDeptCd, @covered, lg.LegacyTeam, lg.LegacySource, @AlgorithmVersion, focus.ufn_Sha256Hex(j.Payload), j.Payload
    FROM #Plurality AS p
    JOIN #People AS pe ON pe.PersonBin = p.PersonBin
    LEFT JOIN #Legacy AS lg ON lg.PersonBin = p.PersonBin
    LEFT JOIN #Dept AS d ON d.PersonBin = p.PersonBin
    CROSS APPLY (SELECT CONVERT(varbinary(max), CONVERT(varchar(max), (
                     SELECT 'COUNT_PLURALITY;TIE=TEAM_NAME_CODE_POINT_ASC;EFFORT=OWNER_TEAM_UNION' AS method,
                            p.total_n AS total_count, pe.Teamless AS teamless_count,
                            p.second_team AS runner_up_team, p.second_n AS runner_up_count,
                            CONVERT(varchar(30), p.first_utc, 126) + 'Z' AS first_evidence_utc,
                            CONVERT(varchar(30), p.last_utc, 126) + 'Z' AS last_evidence_utc,
                            CONVERT(varchar(30), @windowStart, 126) + 'Z' AS window_start_utc,
                            CONVERT(varchar(30), @windowEnd, 126) + 'Z' AS window_end_utc,
                            d.AcctgDeptCd AS acctg_dept_cd,
                            lg.LegacyTeam AS legacy_team, lg.LegacySource AS legacy_source, lg.LegacyRecords AS legacy_labor_records,
                            CONVERT(varchar(30), @covered, 126) + 'Z' AS clock_covered_through_utc
                     FOR JSON PATH, WITHOUT_ARRAY_WRAPPER, INCLUDE_NULL_VALUES) COLLATE Latin1_General_100_BIN2_UTF8)) AS Payload) AS j;

    -- 6. Department fallback and UNKNOWN (never for a person with team evidence):
    --    team-less evidence + mapped department → DEPT_FALLBACK; team-less evidence + no mapping → UNKNOWN (no team);
    --    no evidence + mapped department → DEPT_FALLBACK; no evidence + no mapping → no row (no team is invented).
    INSERT focus.TeamInference (SourceRunId, PersonKey, InferredTeam, Basis, WindowStartUtc, WindowEndUtc, EvidenceCount, TotalEvidenceCount,
                                TeamlessEvidenceCount, EffortMinutes, TopShare, RunnerUpTeam, RunnerUpCount, IsTie, FirstEvidenceUtc,
                                LastEvidenceUtc, AcctgDeptCd, EvidenceCoveredThroughUtc, LegacyTeam, LegacySource, AlgorithmVersion,
                                EvidenceSha, EvidencePayload)
    SELECT @SourceRunId, c.PersonKey, CASE WHEN c.Mapped = 1 THEN c.PrimaryTeam END,
           CASE WHEN c.Mapped = 1 THEN 'DEPT_FALLBACK' ELSE 'UNKNOWN' END,
           @windowStart, @windowEnd, 0, 0, c.Teamless, 0, NULL, NULL, NULL, 0, NULL, NULL,
           c.AcctgDeptCd, @covered, lg.LegacyTeam, lg.LegacySource, @AlgorithmVersion, focus.ufn_Sha256Hex(j.Payload), j.Payload
    FROM (SELECT pe.PersonBin, pe.PersonKey, pe.Teamless, d.AcctgDeptCd, d.PrimaryTeam, ISNULL(d.Mapped, 0) AS Mapped
          FROM #People AS pe
          LEFT JOIN #Dept AS d ON d.PersonBin = pe.PersonBin
          WHERE pe.Teamless > 0 AND NOT EXISTS (SELECT 1 FROM #Plurality AS p WHERE p.PersonBin = pe.PersonBin)
          UNION ALL
          SELECT d.PersonBin, d.PersonKey, 0, d.AcctgDeptCd, d.PrimaryTeam, d.Mapped
          FROM #Dept AS d
          WHERE d.Mapped = 1 AND NOT EXISTS (SELECT 1 FROM #People AS pe WHERE pe.PersonBin = d.PersonBin)) AS c
    LEFT JOIN #Legacy AS lg ON lg.PersonBin = c.PersonBin
    CROSS APPLY (SELECT CONVERT(varbinary(max), CONVERT(varchar(max), (
                     SELECT CASE WHEN c.Mapped = 1 THEN 'DEPT_FALLBACK:FOCUS_DEPT_TEAM_SKILL_REF'
                                 ELSE 'UNKNOWN:NO_TEAM_EVIDENCE_NO_DEPARTMENT_MAPPING' END AS method,
                            c.Teamless AS teamless_count,
                            CONVERT(varchar(30), @windowStart, 126) + 'Z' AS window_start_utc,
                            CONVERT(varchar(30), @windowEnd, 126) + 'Z' AS window_end_utc,
                            c.AcctgDeptCd AS acctg_dept_cd,
                            lg.LegacyTeam AS legacy_team, lg.LegacySource AS legacy_source, lg.LegacyRecords AS legacy_labor_records,
                            CONVERT(varchar(30), @covered, 126) + 'Z' AS clock_covered_through_utc
                     FOR JSON PATH, WITHOUT_ARRAY_WRAPPER, INCLUDE_NULL_VALUES) COLLATE Latin1_General_100_BIN2_UTF8)) AS Payload) AS j;

    -- 7. Readback digest: one line per row ordered by person-key bytes, fields joined by '|', lines by LF, UTF-8.
    SELECT @RowsWritten = COUNT(*) FROM focus.TeamInference WHERE SourceRunId = @SourceRunId;
    DECLARE @canon nvarchar(max) = (
        SELECT STRING_AGG(CAST(CONCAT(t.PersonKey, N'|', ISNULL(t.InferredTeam, N''), N'|', t.Basis, N'|', t.EvidenceCount, N'|',
                                      t.TotalEvidenceCount, N'|', t.TeamlessEvidenceCount, N'|', CONVERT(varchar(40), t.EffortMinutes), N'|',
                                      ISNULL(CONVERT(varchar(20), t.TopShare), ''), N'|', CONVERT(char(1), t.IsTie), N'|',
                                      ISNULL(t.RunnerUpTeam, N''), N'|', ISNULL(CONVERT(varchar(12), t.RunnerUpCount), ''), N'|',
                                      t.AlgorithmVersion) AS nvarchar(max)), NCHAR(10))
               WITHIN GROUP (ORDER BY CAST(t.PersonKey AS varbinary(64)))
        FROM focus.TeamInference AS t WHERE t.SourceRunId = @SourceRunId);
    SET @ResultSha = focus.ufn_Sha256Hex(CONVERT(varbinary(max), CONVERT(varchar(max), ISNULL(@canon, N'') COLLATE Latin1_General_100_BIN2_UTF8)));

    -- 8. Readback: the run's rows as the procedure's only result set (same transaction as @ResultSha). The source worker
    --    stores them as dataset team_inference and recomputes the canonical text to check @ResultSha; it needs no SELECT
    --    grant on focus.TeamInference.
    SELECT t.PersonKey, t.InferredTeam, t.Basis, t.EvidenceCount, t.TotalEvidenceCount, t.TeamlessEvidenceCount, t.EffortMinutes,
           t.TopShare, t.IsTie, t.RunnerUpTeam, t.RunnerUpCount, t.WindowStartUtc, t.WindowEndUtc, t.FirstEvidenceUtc,
           t.LastEvidenceUtc, t.AcctgDeptCd, t.EvidenceCoveredThroughUtc, t.LegacyTeam, t.LegacySource, t.AlgorithmVersion,
           t.EvidenceSha
    FROM focus.TeamInference AS t
    WHERE t.SourceRunId = @SourceRunId
    ORDER BY CAST(t.PersonKey AS varbinary(64));
    COMMIT TRANSACTION;
END;
GO

-- Team inference of the admitted head run per scope (what the app's Standards/Staffing views read; COMPLETE runs only).
CREATE OR ALTER VIEW focus.vTeamInferenceAtHead
AS
SELECT h.ScopeKey, h.SourceRunId, h.CutoffUtc, t.PersonKey, t.InferredTeam, t.Basis, t.EvidenceCount, t.TotalEvidenceCount,
       t.TeamlessEvidenceCount, t.EffortMinutes, t.TopShare, t.RunnerUpTeam, t.RunnerUpCount, t.IsTie, t.WindowStartUtc,
       t.WindowEndUtc, t.FirstEvidenceUtc, t.LastEvidenceUtc, t.AcctgDeptCd, t.EvidenceCoveredThroughUtc, t.LegacyTeam,
       t.LegacySource, t.AlgorithmVersion, t.EvidenceSha
FROM focus.vSourceHead AS h
JOIN focus.TeamInference AS t ON t.SourceRunId = h.SourceRunId;
GO

-- CERTS-TO-JOBS: per census job, its census state and every AND group / OR option of its requirement bundle.
-- AFFIRMATIVELY_NONE and UNKNOWN jobs appear once with NULL group columns (UNKNOWN = blocked, never cert-free).
CREATE OR ALTER VIEW focus.vCertsToJobs
AS
SELECT r.SnapshotId, r.JobId, j.Site, j.Program, r.LineNumber, r.Soi, j.Team AS JobTeam, j.Disposition, j.ExecutableEligible,
       r.CensusState, r.Basis, r.BundleId, r.RequirementText, r.ReworkClass, r.PositiveRowsKept, r.PositiveRowsDropped,
       r.ApprovedGroups, r.UnapprovedAlternativeRows, r.HasAffirmativeCensus, r.CensusEvidenceRef,
       g.GroupOrdinal, g.GroupOrigin, g.AlternativeGroupId, g.ApprovalRef, g.OptionCount,
       o.OptionOrdinal, c.CertId, c.CertCode, c.CertType, c.IsHoldable
FROM focus.SnapshotJobRequirement AS r
JOIN focus.SnapshotJob AS j ON j.SnapshotId = r.SnapshotId AND j.JobId = r.JobId
LEFT JOIN focus.SnapshotRequirementGroup AS g ON g.SnapshotId = r.SnapshotId AND g.BundleId = r.BundleId
LEFT JOIN focus.SnapshotRequirementOption AS o
       ON o.SnapshotId = g.SnapshotId AND o.BundleId = g.BundleId AND o.GroupOrdinal = g.GroupOrdinal
LEFT JOIN focus.SnapshotCertification AS c ON c.SnapshotId = o.SnapshotId AND c.CertId = o.CertId;
GO

-- CERTS-TO-PEOPLE: every normalized holding with its parsed dates, status, validity and revocation facts.
-- UsableStatusAndDates is a necessary condition only (ACTIVE and known validity); whether a holding covers an
-- interval is decided by focus/eligibility.py and stored in focus.SnapshotQualification(Reason).
CREATE OR ALTER VIEW focus.vCertsToPeople
AS
SELECT h.SnapshotId, h.PersonId, p.Namespace, p.BemsId, p.Origin, p.IsSynthetic, h.HoldingId, h.CertId, c.CertCode, c.IsHoldable,
       h.Status, h.Validity, h.ValidFromUtc, h.ValidToUtc, h.DateTimezone, h.StartForm, h.StartProblem, h.ExpiryForm,
       h.ExpiryProblem, h.RawStatus, h.RawLastCertDate, h.RawCertExpDate, h.Applicability, h.RevokedAtUtc, h.RevocationWindows,
       h.SourceOrdinal,
       CASE WHEN h.Status = 'ACTIVE' AND h.Validity IN ('BOUNDED', 'PERPETUAL') THEN 1 ELSE 0 END AS UsableStatusAndDates
FROM focus.SnapshotPersonHolding AS h
JOIN focus.SnapshotPerson AS p ON p.SnapshotId = h.SnapshotId AND p.PersonId = h.PersonId
JOIN focus.SnapshotCertification AS c ON c.SnapshotId = h.SnapshotId AND c.CertId = h.CertId;
GO

-- ELIGIBLE PEOPLE PER JOB PER SHIFT: for every placeable role slot of an open phase of an admitted job, the members of
-- the demand team's pool for each projected shift who hold the slot's full bundle individually (whole window or the
-- listed part). Only the pool whose team text equals the demand team byte for byte is joined: no borrowing.
CREATE OR ALTER VIEW focus.vEligiblePersonJobShift
AS
SELECT d.SnapshotId, d.JobId, j.LineNumber, j.Soi, j.Team AS JobTeam, j.ExecutableEligible AS JobExecutableEligible,
       d.PhaseId, ph.PhaseKind, ph.Ordinal AS PhaseOrdinal, d.SlotOrdinal, d.RoleCode, d.CrewCount, d.DemandTeam, d.BundleId,
       d.CensusState, b.CanonicalText AS RequirementText,
       pl.PoolId, pl.ShiftId, pl.ShiftDate, pl.ShiftNumber, pl.CapExecutable, pl.CapForecast,
       m.PersonId, pe.BemsId, pe.Namespace, pe.IsSynthetic, m.AvailabilityId, m.MembershipHow, m.AvailabilityBasis,
       m.AdmittedPresence, m.IsExecutable AS IsExecutableMember, m.IsForecast AS IsForecastMember,
       CASE WHEN j.ExecutableEligible = 1 AND m.IsExecutable = 1 AND pe.IsSynthetic = 0 THEN 1 ELSE 0 END AS EligibleExecutable,
       CASE WHEN m.IsForecast = 1 THEN 1 ELSE 0 END AS EligibleForecast,
       q.Decision, q.DecisionCode, q.WindowStartUtc, q.WindowEndUtc, q.QualifiedFromUtc, q.QualifiedToUtc, q.QualifiedPieces,
       q.QualifiedIntervalsJson
FROM focus.SnapshotRoleDemand AS d
JOIN focus.SnapshotJob AS j ON j.SnapshotId = d.SnapshotId AND j.JobId = d.JobId
JOIN focus.SnapshotPhase AS ph ON ph.SnapshotId = d.SnapshotId AND ph.PhaseId = d.PhaseId
JOIN focus.SnapshotRequirementBundle AS b ON b.SnapshotId = d.SnapshotId AND b.BundleId = d.BundleId
JOIN focus.SnapshotQualification AS q ON q.SnapshotId = d.SnapshotId AND q.BundleId = d.BundleId
JOIN focus.SnapshotPool AS pl
     ON pl.SnapshotId = q.SnapshotId AND pl.PoolId = q.PoolId
    AND CAST(pl.Team AS varbinary(160)) = CAST(d.DemandTeam AS varbinary(160))
JOIN focus.SnapshotPoolMember AS m ON m.SnapshotId = q.SnapshotId AND m.PoolId = q.PoolId AND m.PersonId = q.PersonId
JOIN focus.SnapshotPerson AS pe ON pe.SnapshotId = m.SnapshotId AND pe.PersonId = m.PersonId
WHERE d.BlockedReason IS NULL
  AND j.Disposition = 'ADMITTED'
  AND ph.Status = 'OPEN'
  AND q.Decision <> 'NOT_QUALIFIED';
GO

-- ELIGIBLE PEOPLE PER JOB: one row per (job phase role slot, person) over every projected shift of the demand team.
CREATE OR ALTER VIEW focus.vEligiblePersonJob
AS
SELECT SnapshotId, JobId, LineNumber, Soi, PhaseId, PhaseKind, SlotOrdinal, RoleCode, CrewCount, DemandTeam, BundleId,
       RequirementText, PersonId, BemsId, IsSynthetic,
       COUNT(*) AS QualifiedShifts,
       SUM(CASE WHEN Decision IN ('QUALIFIED_WHOLE_WINDOW', 'NO_REQUIREMENTS') THEN 1 ELSE 0 END) AS WholeWindowShifts,
       SUM(EligibleExecutable) AS ExecutableShifts,
       SUM(EligibleForecast) AS ForecastShifts,
       MIN(QualifiedFromUtc) AS FirstQualifiedFromUtc,
       MAX(QualifiedToUtc) AS LastQualifiedToUtc
FROM focus.vEligiblePersonJobShift
GROUP BY SnapshotId, JobId, LineNumber, Soi, PhaseId, PhaseKind, SlotOrdinal, RoleCode, CrewCount, DemandTeam, BundleId,
         RequirementText, PersonId, BemsId, IsSynthetic;
GO

-- ROLE-SLOT COVERAGE: for every placeable slot and every projected pool of its demand team, how many members hold the
-- bundle for the whole window versus the demanded crew, and whether the pool's activation cap can ever admit a crew
-- of that size. These are NECESSARY conditions (the duty ledger still decides); a pool that cannot field the crew makes
-- the work wait with this reason — it never borrows from another team, shift or day.
CREATE OR ALTER VIEW focus.vRoleSlotCoverage
AS
SELECT d.SnapshotId, d.JobId, j.LineNumber, j.Soi, d.PhaseId, ph.PhaseKind, d.SlotOrdinal, d.RoleCode, d.CrewCount, d.DemandTeam,
       d.BundleId, pl.PoolId, pl.ShiftId, pl.ShiftDate, pl.ShiftNumber, pl.NExecutable, pl.CapExecutable, pl.NForecast, pl.CapForecast,
       ISNULL(qc.ExecutableWhole, 0) AS QualifiedExecutableWhole,
       ISNULL(qc.ForecastWhole, 0) AS QualifiedForecastWhole,
       ISNULL(qc.PartWindow, 0) AS QualifiedPartWindow,
       CASE WHEN d.CrewCount > ISNULL(qc.ExecutableWhole, 0) THEN d.CrewCount - ISNULL(qc.ExecutableWhole, 0) ELSE 0 END AS ExecutableShortfall,
       CASE WHEN d.CrewCount > ISNULL(qc.ForecastWhole, 0) THEN d.CrewCount - ISNULL(qc.ForecastWhole, 0) ELSE 0 END AS ForecastShortfall,
       CASE WHEN j.ExecutableEligible = 0 THEN 'JOB_NOT_EXECUTABLE'
            WHEN ISNULL(qc.ExecutableWhole, 0) < d.CrewCount THEN 'CREW_UNQUALIFIED'
            WHEN pl.CapExecutable < d.CrewCount THEN 'ACTIVATION_CAP_BELOW_CREW'
            ELSE 'QUALIFIED_AND_CAP_OK' END AS ExecutableCheck,
       CASE WHEN ISNULL(qc.ForecastWhole, 0) < d.CrewCount THEN 'CREW_UNQUALIFIED'
            WHEN pl.CapForecast < d.CrewCount THEN 'ACTIVATION_CAP_BELOW_CREW'
            ELSE 'QUALIFIED_AND_CAP_OK' END AS ForecastCheck
FROM focus.SnapshotRoleDemand AS d
JOIN focus.SnapshotJob AS j ON j.SnapshotId = d.SnapshotId AND j.JobId = d.JobId
JOIN focus.SnapshotPhase AS ph ON ph.SnapshotId = d.SnapshotId AND ph.PhaseId = d.PhaseId
JOIN focus.SnapshotPool AS pl
     ON pl.SnapshotId = d.SnapshotId AND pl.EligibilityProjected = 1
    AND CAST(pl.Team AS varbinary(160)) = CAST(d.DemandTeam AS varbinary(160))
OUTER APPLY (SELECT SUM(CASE WHEN q.Decision IN ('QUALIFIED_WHOLE_WINDOW', 'NO_REQUIREMENTS') AND m.IsExecutable = 1 THEN 1 ELSE 0 END) AS ExecutableWhole,
                    SUM(CASE WHEN q.Decision IN ('QUALIFIED_WHOLE_WINDOW', 'NO_REQUIREMENTS') AND m.IsForecast = 1 THEN 1 ELSE 0 END) AS ForecastWhole,
                    SUM(CASE WHEN q.Decision = 'QUALIFIED_PART_WINDOW' THEN 1 ELSE 0 END) AS PartWindow
             FROM focus.SnapshotQualification AS q
             JOIN focus.SnapshotPoolMember AS m ON m.SnapshotId = q.SnapshotId AND m.PoolId = q.PoolId AND m.PersonId = q.PersonId
             WHERE q.SnapshotId = d.SnapshotId AND q.PoolId = pl.PoolId AND q.BundleId = d.BundleId) AS qc
WHERE d.BlockedReason IS NULL
  AND j.Disposition = 'ADMITTED'
  AND ph.Status = 'OPEN';
GO
