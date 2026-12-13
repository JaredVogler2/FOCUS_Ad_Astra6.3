-- 10_gridiron_test.sql — Gridiron schema, procedures and generated lifecycle triggers (C61–C64, A92–A94, A110 in-DB parts).
-- Self-contained: creates its own policy, league, season, franchises, players and runs (no requires line).
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @msg nvarchar(4000), @v bigint, @r bit, @n int;
DECLARE @actor char(64) = REPLICATE('a', 64), @now datetime2(6) = '2027-01-11T12:00:00';
DECLARE @scope nvarchar(128) = N'SITE=GRTEST;PROGRAM=787';
DECLARE @pol varchar(80) = 'GPO-' + REPLICATE('1', 64), @lg varchar(80) = 'GLG-' + REPLICATE('1', 64),
        @sn varchar(80) = 'GSN-' + REPLICATE('1', 64), @wk varchar(80) = 'GWK-' + REPLICATE('1', 64),
        @fa varchar(80) = 'GFR-' + REPLICATE('a', 64), @fb varchar(80) = 'GFR-' + REPLICATE('b', 64),
        @run1 varchar(80) = 'GRR-' + REPLICATE('1', 64), @run2 varchar(80) = 'GRR-' + REPLICATE('2', 64),
        @fx varchar(80) = 'GFX-' + REPLICATE('1', 64), @g1 varchar(80) = 'GGR-' + REPLICATE('1', 64),
        @g2 varchar(80) = 'GGR-' + REPLICATE('2', 64), @pp varchar(80) = 'GPL-' + REPLICATE('e', 64),
        @rid9 varchar(80) = 'GRS-' + REPLICATE('9', 64), @rid8 varchar(80) = 'GRS-' + REPLICATE('8', 64);

DECLARE @planning varchar(80)='POL-'+REPLICATE('a',64);
INSERT focus.Policy (PolicyId, PolicyKey, Revision, ScopeKey, Purpose, Status, EffectiveFromUtc, ContentSha, SemanticSha, Payload)
VALUES (@planning, 'gridiron-retention-test', 1, @scope, 'ALL', 'DEMONSTRATION', '2026-01-01', REPLICATE('a',64), REPLICATE('b',64), 0x7B7D);

INSERT gridiron.Policy (GridironPolicyId, PolicyKey, Revision, ScopeKey, Status, ApprovalRef, PlayerCardsEnabled,
                        PublicIndividualLeaderboards, EngineVersion, ContentSha, Payload, EffectiveFromUtc)
VALUES (@pol, 'gridiron-demo-v1', 1, @scope, 'DEMONSTRATION', NULL, 1, 0, 'gridiron-sim-2', REPLICATE('1', 64), 0x7B7D, '2027-01-01');
INSERT gridiron.League (LeagueId, ScopeKey, LeagueCode, Title, Mode, SiteTimezone, CreatedBy)
VALUES (@lg, @scope, 'DEMO-LEAGUE', N'Demo league', 'FIXTURE', 'America/New_York', N'test');
INSERT gridiron.Season (SeasonId, LeagueId, SeasonCode, Title, GridironPolicyId, StartIsoWeek, RegularWeeks, PlayoffFranchises, FranchiseCount)
VALUES (@sn, @lg, '2027-S1', N'Season 1', @pol, '2027-W02', 2, 2, 2);

-- 1. Franchise versioned head ------------------------------------------------------------------------------------------
EXEC gridiron.usp_UpsertFranchise @fa, @lg, 'RIV', N'PROD-A', N'Riveters', N'RIV', '#FF6900', '#000000', NULL, 1, 0, @actor, 'req-1', @now, @v OUTPUT;
EXEC gridiron.usp_UpsertFranchise @fb, @lg, 'FLX', N'PROD-B', N'Flightline Foxes', N'FLX', '#0652FF', '#FFFFFF', NULL, 1, 0, @actor, 'req-2', @now, @v OUTPUT;
BEGIN TRY
    EXEC gridiron.usp_UpsertFranchise @fa, @lg, 'RIV', N'PROD-C', N'Riveters', N'RIV', '#FF6900', '#000000', NULL, 1, 1, @actor, 'req-3', @now, @v OUTPUT;
    THROW 59901, 'TEST FAILED: franchise FOCUS team changed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52004 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52004, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59902, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC gridiron.usp_UpsertFranchise @fa, @lg, 'RIV', N'PROD-A', N'Riveters', N'RIV', '#FF6900', '#000000', NULL, 1, 7, @actor, 'req-4', @now, @v OUTPUT;
    THROW 59903, 'TEST FAILED: stale franchise version accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52003 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52003, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59904, @msg, 1; END;
END CATCH;
BEGIN TRY
    INSERT gridiron.Franchise (FranchiseId, LeagueId, FranchiseCode, FocusTeam, DisplayName, ShortName, ColorHex, InkHex, Motto, IsActive, Version, UpdatedAtUtc)
    VALUES ('GFR-' + REPLICATE('c', 64), @lg, 'BAD', N'PROD-Z', N'Bad', N'BAD', '#ff6900', '#10191B', NULL, 1, 1, @now);
    THROW 59905, 'TEST FAILED: lowercase color / non-black-white ink accepted', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 547 BEGIN SET @msg = CONCAT('TEST FAILED: expected CHECK 547, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59906, @msg, 1; END;
END CATCH;
PRINT 'PASS franchise is a versioned head with immutable identity and checked jersey colors';

INSERT gridiron.SeasonFranchise (SeasonId, FranchiseId, EntryOrdinal, EnteredAtUtc) VALUES (@sn, @fb, 1, @now), (@sn, @fa, 2, @now);
INSERT gridiron.Week (WeekId, SeasonId, WeekNumber, Phase, IsoWeek, WeekStartUtc, WeekEndUtc, EvidenceCutoffUtc, State, CurrentRatingRunId, Version, UpdatedAtUtc)
VALUES (@wk, @sn, 1, 'REGULAR', '2027-W02', '2027-01-11T05:00:00', '2027-01-18T05:00:00', '2027-01-20T05:00:00', 'UPCOMING', NULL, 1, @now);

-- 2. Rosters: 24 avatars per franchise; person rules; overlap; replay ------------------------------------------------------
DECLARE @positions TABLE (Ordinal int PRIMARY KEY, Pos varchar(4), Side varchar(8), Slot tinyint);
INSERT @positions VALUES (1,'QB','OFFENSE',1),(2,'RB','OFFENSE',1),(3,'WR','OFFENSE',1),(4,'WR','OFFENSE',2),(5,'WR','OFFENSE',3),(6,'TE','OFFENSE',1),
    (7,'OL','OFFENSE',1),(8,'OL','OFFENSE',2),(9,'OL','OFFENSE',3),(10,'OL','OFFENSE',4),(11,'OL','OFFENSE',5),
    (12,'DL','DEFENSE',1),(13,'DL','DEFENSE',2),(14,'DL','DEFENSE',3),(15,'DL','DEFENSE',4),(16,'LB','DEFENSE',1),(17,'LB','DEFENSE',2),(18,'LB','DEFENSE',3),
    (19,'DB','DEFENSE',1),(20,'DB','DEFENSE',2),(21,'DB','DEFENSE',3),(22,'DB','DEFENSE',4),(23,'K','SPECIAL',1),(24,'P','SPECIAL',1);
DECLARE @i int, @k int = 0, @pid varchar(80), @rid varchar(80), @pos varchar(4), @f varchar(80);
WHILE @k < 2
BEGIN
    SET @f = CASE @k WHEN 0 THEN @fa ELSE @fb END;
    SET @i = 1;
    WHILE @i <= 24
    BEGIN
        SET @pid = 'GPL-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(@f, '|', @i)), 2));
        SET @rid = 'GRS-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(@sn, '|', @f, '|', @pid, '|1')), 2));
        SELECT @pos = Pos FROM @positions WHERE Ordinal = @i;
        INSERT gridiron.Player (PlayerId, LeagueId, PlayerKind, IdentityTokenHash, Alias, JerseyNumber, PreferredPosition, IsSynthetic)
        VALUES (@pid, @lg, 'AVATAR', NULL, CONCAT(N'Avatar ', @k, N'-', @i), @i, @pos, 1);
        EXEC gridiron.usp_AddRosterEntry @rid, @sn, @f, @pid, @pos, 1, NULL, @actor, 'req-r', @now, @r OUTPUT;
        SET @i += 1;
    END;
    SET @k += 1;
END;
EXEC gridiron.usp_AddRosterEntry @rid, @sn, @fb, @pid, 'P', 1, NULL, @actor, 'req-r', @now, @r OUTPUT;
IF @r <> 1 THROW 59907, 'TEST FAILED: identical roster replay was not a no-op', 1;
BEGIN TRY
    EXEC gridiron.usp_AddRosterEntry @rid9, @sn, @fa, @pid, 'P', 1, NULL, @actor, 'req-r2', @now, @r OUTPUT;
    THROW 59908, 'TEST FAILED: overlapping roster entry (borrowing) accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52015 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52015, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59909, @msg, 1; END;
END CATCH;
INSERT gridiron.Player (PlayerId, LeagueId, PlayerKind, IdentityTokenHash, Alias, JerseyNumber, PreferredPosition, IsSynthetic)
VALUES (@pp, @lg, 'ENROLLED_PERSON', HASHBYTES('SHA2_256', 'hmac-token'), N'Person One', 77, 'QB', 0);
BEGIN TRY
    EXEC gridiron.usp_AddRosterEntry @rid8, @sn, @fa, @pp, 'QB', 1, NULL, @actor, 'req-p1', @now, @r OUTPUT;
    THROW 59910, 'TEST FAILED: person rostered without a membership receipt', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52013 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52013, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59911, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC gridiron.usp_AddRosterEntry @rid8, @sn, @fa, @pp, 'QB', 1, 'cdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcd', @actor, 'req-p2', @now, @r OUTPUT;
    THROW 59912, 'TEST FAILED: person rostered without an OPT_IN', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52014 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52014, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59913, @msg, 1; END;
END CATCH;
BEGIN TRY
    INSERT gridiron.Player (PlayerId, LeagueId, PlayerKind, IdentityTokenHash, Alias, JerseyNumber, PreferredPosition, IsSynthetic)
    VALUES ('GPL-' + REPLICATE('f', 64), @lg, 'AVATAR', HASHBYTES('SHA2_256', 'x'), N'Avatar with token', 5, 'QB', 1);
    THROW 59914, 'TEST FAILED: an avatar carried a person token', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 547 BEGIN SET @msg = CONCAT('TEST FAILED: expected CHECK 547, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59915, @msg, 1; END;
END CATCH;
-- P24-10. Synthetic people, like enrolled people, need effective consent. A future
-- OPT_IN is not enough. The 48 avatars above were rostered without consent rows.
DECLARE @synthetic varchar(80)='GPL-'+REPLICATE('c',64), @receipt char(64)=REPLICATE('b',64);
INSERT gridiron.Player (PlayerId, LeagueId, PlayerKind, IdentityTokenHash, Alias, JerseyNumber, PreferredPosition, IsSynthetic)
VALUES (@synthetic,@lg,'SYNTHETIC_PERSON',HASHBYTES('SHA2_256','fixture-token'),N'Synthetic One',78,'QB',1);
INSERT gridiron.Enrollment (EnrollmentId,SeasonId,PlayerId,Decision,Source,NoticeVersion,DecisionAtUtc,EffectiveAtUtc)
VALUES ('GEN-'+REPLICATE('4',64),@sn,@synthetic,'OPT_IN','SELF','fixture','2027-01-10',@now);
DECLARE @early datetime2(6)=DATEADD(microsecond,-1,@now);
BEGIN TRY
    EXEC gridiron.usp_AddRosterEntry @rid8,@sn,@fa,@synthetic,'QB',1,@receipt,@actor,'req-future',@early,@r OUTPUT;
    THROW 59971, 'TEST FAILED: synthetic player joined before OPT_IN', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT>0 ROLLBACK;
    IF ERROR_NUMBER()<>52014 THROW;
END CATCH;
EXEC gridiron.usp_AddRosterEntry @rid8,@sn,@fa,@synthetic,'QB',1,@receipt,@actor,'req-consent',@now,@r OUTPUT;
IF @r<>0 OR NOT EXISTS(SELECT 1 FROM gridiron.RosterEntry WHERE RosterEntryId=@rid8 AND PlayerId=@synthetic)
    THROW 59972, 'TEST FAILED: effective synthetic consent was not honored', 1;
PRINT 'PASS rosters: no borrowing, persons need membership and OPT_IN, avatars carry no identity, replay is a no-op';

-- 3. Week state machine and frozen ratings ---------------------------------------------------------------------------
BEGIN TRY
    EXEC gridiron.usp_AdvanceWeek @wk, 1, 'OPEN', NULL, @actor, 'req-w0', '2027-01-10T00:00:00', @v OUTPUT;
    THROW 59916, 'TEST FAILED: week opened before it started', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52022 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52022, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59917, @msg, 1; END;
END CATCH;
EXEC gridiron.usp_AdvanceWeek @wk, 1, 'OPEN', NULL, @actor, 'req-w1', @now, @v OUTPUT;
INSERT gridiron.RatingRun (RatingRunId, WeekId, Revision, SupersedesRatingRunId, GridironPolicyId, Outcome, AlgorithmVersion, EvidenceCutoffUtc, InputsSha, OutputsSha, ReasonCode, CreatedAtUtc)
VALUES (@run1, @wk, 1, NULL, @pol, 'FROZEN', 'gridiron-ratings-1', '2027-01-20T05:00:00', REPLICATE('1', 64), REPLICATE('2', 64), NULL, '2027-01-20T06:00:00');
INSERT gridiron.FranchiseRating (RatingRunId, FranchiseId, Status, OverallRating, OffenseRating, DefenseRating, CanonicalStatus, CanonicalPolicySha, EvaluationSetSha, ExpectedMinutesDisplay, ReasonCodes, ReconciliationSha, Payload)
VALUES (@run1, @fa, 'READY', 81.4, 83.0, 79.0, 'demonstration', REPLICATE('3', 64), REPLICATE('4', 64), 9000, NULL, REPLICATE('5', 64), 0x7B7D),
       (@run1, @fb, 'NEUTRAL', 70.0, 70.0, 70.0, 'neutral', NULL, REPLICATE('6', 64), 0, 'NO_PLANNED_WORK', REPLICATE('7', 64), 0x7B7D);
INSERT gridiron.FranchiseAttribute (RatingRunId, FranchiseId, AttributeCode, MeasureCode, Status, Weight, RawValueDisplay, SampleDisplay, SampleUnit, PriorRating, Rating, ReasonCode)
VALUES (@run1, @fa, 'PLAYBOOK', 'PLAN_ADHERENCE', 'READY', 0.30, 0.86, 9000, 'minutes', 70.0, 75.0, NULL),
       (@run1, @fa, 'SPEED', 'LABOR_EFFICIENCY', 'UNAVAILABLE', 0, NULL, NULL, NULL, NULL, NULL, 'OWNER_DECISION_DEC_32');
BEGIN TRY
    INSERT gridiron.FranchiseAttribute (RatingRunId, FranchiseId, AttributeCode, MeasureCode, Status, Weight, RawValueDisplay, SampleDisplay, SampleUnit, PriorRating, Rating, ReasonCode)
    VALUES (@run1, @fa, 'TEAMWORK', 'CREW_SUPPORT', 'UNAVAILABLE', 0.15, NULL, NULL, NULL, NULL, NULL, 'NO_PRODUCER');
    THROW 59918, 'TEST FAILED: an unavailable attribute carried weight', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 547 BEGIN SET @msg = CONCAT('TEST FAILED: expected CHECK 547, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59919, @msg, 1; END;
END CATCH;
BEGIN TRY
    INSERT gridiron.FranchiseRating (RatingRunId, FranchiseId, Status, OverallRating, OffenseRating, DefenseRating, CanonicalStatus, CanonicalPolicySha, EvaluationSetSha, ExpectedMinutesDisplay, ReasonCodes, ReconciliationSha, Payload)
    SELECT @run1, 'GFR-' + REPLICATE('d', 64), 'UNKNOWN', 0.0, NULL, NULL, 'unknown', NULL, REPLICATE('8', 64), NULL, 'TEAM_SHIFT_UNSCORED', REPLICATE('9', 64), 0x7B7D;
    THROW 59920, 'TEST FAILED: an UNKNOWN franchise rating stored a number (unknown must never be 0)', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() NOT IN (547) BEGIN SET @msg = CONCAT('TEST FAILED: expected 547, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59921, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC gridiron.usp_AdvanceWeek @wk, 2, 'RATING_FROZEN', @run1, @actor, 'req-w2', @now, @v OUTPUT;
    THROW 59922, 'TEST FAILED: ratings frozen before the evidence cutoff', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52023 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52023, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59923, @msg, 1; END;
END CATCH;
EXEC gridiron.usp_AdvanceWeek @wk, 2, 'RATING_FROZEN', @run1, @actor, 'req-w3', '2027-01-20T06:00:00', @v OUTPUT;
BEGIN TRY
    UPDATE gridiron.RatingRun SET Outcome = 'REJECTED', ReasonCode = 'X' WHERE RatingRunId = @run1;
    THROW 59924, 'TEST FAILED: a frozen rating run changed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52058 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52058, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59925, @msg, 1; END;
END CATCH;
PRINT 'PASS week freezes only after the evidence cutoff on a FROZEN run; ratings are immutable; unknown is never 0';

-- 4. A simulated game: lineups, plays, box score; DB consistency check ---------------------------------------------------
INSERT gridiron.Fixture (FixtureId, SeasonId, WeekId, Slot, Phase, HomeFranchiseId, AwayFranchiseId, HomeSeed, AwaySeed)
VALUES (@fx, @sn, @wk, 1, 'REGULAR', @fa, @fb, NULL, NULL);
INSERT gridiron.GameResult (GameResultId, FixtureId, Revision, SupersedesGameResultId, RatingRunId, Outcome, EngineVersion, Seed, HomePoints, AwayPoints,
                            WentToOvertime, WinnerFranchiseId, TiebreakRule, PlayCount, PlayLogSha, BoxScoreSha, LineupSha, ReasonCode, CreatedAtUtc)
VALUES (@g1, @fx, 1, NULL, @run1, 'SIMULATED', 'gridiron-sim-2', 9223372036854775807, 7, 3, 0, @fa, NULL, 3, REPLICATE('a', 64), REPLICATE('b', 64), REPLICATE('c', 64), NULL, '2027-01-20T07:00:00');
INSERT gridiron.LineupSlot (GameResultId, FranchiseId, Side, PositionCode, SlotNumber, PlayerId, SquadKind, IsTwoWay, FitRatingAtKickoff, SelectionRank)
SELECT @g1, f.FranchiseId, p.Side, p.Pos, p.Slot, 'GPL-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(f.FranchiseId, '|', p.Ordinal)), 2)),
       'AVATAR_SQUAD', 0, NULL, p.Ordinal
FROM @positions AS p CROSS JOIN (VALUES (@fa), (@fb)) AS f(FranchiseId);
DECLARE @qbA varchar(80) = 'GPL-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(@fa, '|1')), 2));
DECLARE @kB varchar(80) = 'GPL-' + LOWER(CONVERT(char(64), HASHBYTES('SHA2_256', CONCAT(@fb, '|23')), 2));
INSERT gridiron.Play (GameResultId, PlayNumber, Quarter, ClockSecondsRemaining, PossessionFranchiseId, DefenseFranchiseId, Down, DistanceToGo, YardLine, EndYardLine,
                      PlayType, Outcome, YardsGained, FirstDown, PointsScored, ScoringFranchiseId, HomePointsAfter, AwayPointsAfter, ActorPlayerId, TargetPlayerId,
                      DefenderPlayerId, RngDigest, Description, PlaySha)
VALUES (@g1, 1, 1, 870, @fa, @fb, 1, 10, 75, 100, 'RUN', 'TOUCHDOWN', 25, 1, 6, @fa, 6, 0, @qbA, NULL, NULL, '0123456789abcdef', N'Avatar 0-1 runs 25 yards for a touchdown', REPLICATE('1', 64)),
       (@g1, 2, 1, 866, @fa, @fb, NULL, NULL, 98, 100, 'PAT', 'PAT_GOOD', 0, 0, 1, @fa, 7, 0, NULL, NULL, NULL, '0123456789abcdee', N'Extra point is good', REPLICATE('2', 64)),
       (@g1, 3, 4, 0, @fb, @fa, 4, 7, 70, 70, 'FIELD_GOAL', 'FIELD_GOAL_GOOD', 0, 0, 3, @fb, 7, 3, @kB, NULL, NULL, '0123456789abcded', N'47-yard field goal is good', REPLICATE('3', 64));
INSERT gridiron.BoxStat (GameResultId, PlayerId, FranchiseId, StatCode, StatValue, DisplayOrder)
VALUES (@g1, @qbA, @fa, 'rush_att', 1, 1), (@g1, @qbA, @fa, 'rush_yds', 25, 2), (@g1, @qbA, @fa, 'rush_td', 1, 3), (@g1, @kB, @fb, 'fg_made', 1, 4), (@g1, @kB, @fb, 'fg_att', 1, 5);
EXEC gridiron.usp_CheckGameResult @g1;
BEGIN TRY
    INSERT gridiron.Play (GameResultId, PlayNumber, Quarter, ClockSecondsRemaining, PossessionFranchiseId, DefenseFranchiseId, Down, DistanceToGo, YardLine, EndYardLine,
                          PlayType, Outcome, YardsGained, FirstDown, PointsScored, ScoringFranchiseId, HomePointsAfter, AwayPointsAfter, ActorPlayerId, TargetPlayerId,
                          DefenderPlayerId, RngDigest, Description, PlaySha)
    VALUES (@g1, 4, 2, 600, @fa, @fb, 1, 0, 50, 61, 'RUN', 'GAIN', 11, 1, 0, NULL, 7, 3, NULL, NULL, NULL, '0123456789abcdec', N'bad first-down row', REPLICATE('4', 64));
    THROW 59926, 'TEST FAILED: a play stored distance 0 (prototype trace bug)', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 547 BEGIN SET @msg = CONCAT('TEST FAILED: expected CHECK 547, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59927, @msg, 1; END;
END CATCH;
-- a second revision whose points do not match its plays must fail the consistency check
INSERT gridiron.GameResult (GameResultId, FixtureId, Revision, SupersedesGameResultId, RatingRunId, Outcome, EngineVersion, Seed, HomePoints, AwayPoints,
                            WentToOvertime, WinnerFranchiseId, TiebreakRule, PlayCount, PlayLogSha, BoxScoreSha, LineupSha, ReasonCode, CreatedAtUtc)
VALUES (@g2, @fx, 2, @g1, @run1, 'SIMULATED', 'gridiron-sim-2', 42, 14, 3, 0, @fa, NULL, 3, REPLICATE('a', 64), REPLICATE('b', 64), REPLICATE('c', 64), NULL, '2027-01-20T07:00:00');
INSERT gridiron.LineupSlot (GameResultId, FranchiseId, Side, PositionCode, SlotNumber, PlayerId, SquadKind, IsTwoWay, FitRatingAtKickoff, SelectionRank)
SELECT @g2, FranchiseId, Side, PositionCode, SlotNumber, PlayerId, SquadKind, IsTwoWay, FitRatingAtKickoff, SelectionRank FROM gridiron.LineupSlot WHERE GameResultId = @g1;
INSERT gridiron.Play (GameResultId, PlayNumber, Quarter, ClockSecondsRemaining, PossessionFranchiseId, DefenseFranchiseId, Down, DistanceToGo, YardLine, EndYardLine,
                      PlayType, Outcome, YardsGained, FirstDown, PointsScored, ScoringFranchiseId, HomePointsAfter, AwayPointsAfter, ActorPlayerId, TargetPlayerId,
                      DefenderPlayerId, RngDigest, Description, PlaySha)
SELECT @g2, PlayNumber, Quarter, ClockSecondsRemaining, PossessionFranchiseId, DefenseFranchiseId, Down, DistanceToGo, YardLine, EndYardLine, PlayType, Outcome,
       YardsGained, FirstDown, PointsScored, ScoringFranchiseId, HomePointsAfter, AwayPointsAfter, ActorPlayerId, TargetPlayerId, DefenderPlayerId, RngDigest, Description, PlaySha
FROM gridiron.Play WHERE GameResultId = @g1;
INSERT gridiron.BoxStat (GameResultId, PlayerId, FranchiseId, StatCode, StatValue, DisplayOrder)
SELECT @g2, PlayerId, FranchiseId, StatCode, StatValue, DisplayOrder FROM gridiron.BoxStat WHERE GameResultId = @g1;
BEGIN TRY
    EXEC gridiron.usp_CheckGameResult @g2;
    THROW 59928, 'TEST FAILED: points that do not equal the scoring plays passed the check', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 52038 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52038, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59929, @msg, 1; END;
END CATCH;
IF (SELECT GameResultId FROM gridiron.vCurrentGameResult WHERE FixtureId = @fx) <> @g2 THROW 59930, 'TEST FAILED: current result is not the highest revision', 1;
PRINT 'PASS game results: lineup/roster/score/final-play/box checks; one row per play; current result = highest revision';

-- 5. Revision path and lifecycle triggers -------------------------------------------------------------------------------
INSERT gridiron.RatingRun (RatingRunId, WeekId, Revision, SupersedesRatingRunId, GridironPolicyId, Outcome, AlgorithmVersion, EvidenceCutoffUtc, InputsSha, OutputsSha, ReasonCode, CreatedAtUtc)
VALUES (@run2, @wk, 2, @run1, @pol, 'FROZEN', 'gridiron-ratings-1', '2027-01-20T05:00:00', REPLICATE('3', 64), REPLICATE('4', 64), 'LATE_CORRECTION', '2027-01-21T00:00:00');
EXEC gridiron.usp_ReviseWeekRatings @wk, 3, @run2, 'LATE_CORRECTION', @actor, 'req-rv', '2027-01-21T00:00:00', @v OUTPUT;
IF (SELECT CurrentRatingRunId FROM gridiron.Week WHERE WeekId = @wk) <> @run2 OR (SELECT State FROM gridiron.Week WHERE WeekId = @wk) <> 'RATING_FROZEN'
    THROW 59931, 'TEST FAILED: revision did not move the head back to RATING_FROZEN on the new run', 1;
BEGIN TRY
    EXEC gridiron.usp_AdvanceWeek @wk, 4, 'SIMULATED', NULL, @actor, 'req-w4', '2027-01-21T00:05:00', @v OUTPUT;
    THROW 59932, 'TEST FAILED: week simulated while its results use the superseded run', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52025 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52025, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59933, @msg, 1; END;
END CATCH;
EXEC gridiron.usp_EndRosterEntry @rid, 1, 'TRANSFERRED', @actor, 'req-e1', @now;
BEGIN TRY
    EXEC gridiron.usp_EndRosterEntry @rid, 1, 'RELEASED', @actor, 'req-e2', @now;
    THROW 59934, 'TEST FAILED: a roster entry ended twice', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52017 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52017, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59935, @msg, 1; END;
END CATCH;
BEGIN TRY
    UPDATE gridiron.RosterEntry SET PositionCode = 'QB' WHERE RosterEntryId = @rid;
    THROW 59936, 'TEST FAILED: a roster entry column other than the end fields changed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52056 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52056, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59937, @msg, 1; END;
END CATCH;
BEGIN TRY
    DELETE gridiron.Audit WHERE ScopeKey = @scope;
    THROW 59938, 'TEST FAILED: audit rows deleted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52071 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52071, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59939, @msg, 1; END;
END CATCH;
IF (SELECT COUNT(*) FROM gridiron.Audit WHERE ScopeKey = @scope AND EventKind IN ('WEEK_ADVANCED','RATINGS_REVISED','ROSTER_ADDED','ROSTER_ENDED','FRANCHISE_UPSERTED')) < 5
    THROW 59940, 'TEST FAILED: state changes were not audited', 1;
PRINT 'PASS revisions supersede the head; roster ends once; audit is append-only and complete';

-- 6. Retention: player evidence purge only through the procedure ---------------------------------------------------------
INSERT gridiron.PlayerRating (RatingRunId, PlayerId, FranchiseId, Status, OverallRating, EligibleShifts, SampleMinutesDisplay, ReasonCode, EvidenceSha)
VALUES (@run1, @pp, @fa, 'PROVISIONAL', NULL, 1, 60, 'BELOW_MIN_SAMPLE', NULL);
INSERT gridiron.MeasureReceipt (RatingRunId, SubjectKind, SubjectId, MeasureCode, AttributeCode, Status, NumeratorDisplay, DenominatorDisplay, NumeratorLabel, DenominatorLabel, Unit, SourceObject, SourceRows, SourceDigestSha, ExactPayload)
VALUES (@run1, 'PLAYER', @pp, 'PLAN_ADHERENCE', 'PLAYBOOK', 'READY', 50, 60, N'Planned minutes done', N'Expected minutes', 'minutes', 'focus.JobOutcome', 2, REPLICATE('5', 64), 0x7B7D),
       (@run1, 'FRANCHISE', @fa, 'PLAN_ADHERENCE', 'PLAYBOOK', 'READY', 7740, 9000, N'Planned minutes done', N'Expected minutes', 'minutes', 'focus.TeamShiftPerformance', 6, REPLICATE('6', 64), 0x7B7D);
BEGIN TRY
    DELETE gridiron.PlayerRating WHERE PlayerId = @pp;
    THROW 59941, 'TEST FAILED: ad-hoc delete of player evidence allowed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52062 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52062, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59942, @msg, 1; END;
END CATCH;
-- R12b-01. Exercise the actual principal. Every run has a receipt, dry runs have no
-- delete rights outside the procedure, and the same key never executes a second purge.
DECLARE @cut datetime2(6)='2030-01-01T00:00:00', @otherScope nvarchar(128)=@scope+N' ';
CREATE USER t_gr_retention WITHOUT LOGIN;
ALTER ROLE focus_retention ADD MEMBER t_gr_retention;
EXECUTE AS USER='t_gr_retention';
IF ISNULL(HAS_PERMS_BY_NAME('focus.RetentionRun','OBJECT','INSERT'),0)<>0
   OR ISNULL(HAS_PERMS_BY_NAME('gridiron.PlayerRating','OBJECT','DELETE'),0)<>0
    THROW 59973, 'TEST FAILED: retention can bypass the procedures', 1;
BEGIN TRY
    EXEC gridiron.usp_PurgePlayerEvidence 'ret-short',@planning,29,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
    THROW 59974, 'TEST FAILED: player purge accepted too short a retention period', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER()<>52042 THROW;
END CATCH;
BEGIN TRY
    EXEC gridiron.usp_PurgeGameReplays 'ret-short',@planning,10,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
    THROW 59945, 'TEST FAILED: replay purge accepted a too-short retention', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER()<>52043 THROW;
END CATCH;
BEGIN TRY
    EXEC gridiron.usp_PurgePlayerEvidence 'ret-live',@planning,400,1,N'test',@cut,@actor,@n OUTPUT,@scope,'LIVE',@pol;
    THROW 59975, 'TEST FAILED: live mode accepted', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER()<>51908 THROW;
END CATCH;
EXEC gridiron.usp_PurgePlayerEvidence 'ret-other',@planning,400,1,N'test',@cut,@actor,@n OUTPUT,@otherScope,'FIXTURE',@pol;
IF @n<>0 THROW 59976, 'TEST FAILED: retention crossed an exact scope boundary', 1;
EXEC gridiron.usp_PurgePlayerEvidence 'ret-exact',@planning,30,1,N'test','2027-02-19T06:00:00',@actor,@n OUTPUT,@scope;
IF @n<>0 THROW 59977, 'TEST FAILED: player evidence precisely at the cutoff was removed', 1;
EXEC gridiron.usp_PurgePlayerEvidence 'ret-preview',@planning,400,0,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
IF @n<>0 THROW 59978, 'TEST FAILED: preview deleted evidence', 1;
BEGIN TRY
    EXEC gridiron.usp_PurgePlayerEvidence 'ret-preview',@planning,400,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
    THROW 59979, 'TEST FAILED: reusing preview id for apply succeeded', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER()<>51909 THROW;
END CATCH;

-- The receipt FK fails after the deletes. Both deletes and the audit must roll back.
BEGIN TRY
    EXEC gridiron.usp_PurgePlayerEvidence 'ret-rollback','missing-policy',400,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
    THROW 59980, 'TEST FAILED: retention committed without a valid policy', 1;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER()<>547 THROW;
END CATCH;
REVERT;
IF NOT EXISTS (SELECT 1 FROM gridiron.PlayerRating WHERE PlayerId=@pp)
   OR EXISTS (SELECT 1 FROM gridiron.Audit WHERE RequestId='ret-rollback')
   OR SESSION_CONTEXT(N'focus_retention') IS NOT NULL
   OR NOT EXISTS (SELECT 1 FROM focus.RetentionRun WHERE RetentionRunId='ret-preview'
                  AND Kind='GRIDIRON_PLAYER_EVIDENCE' AND PolicyId=@planning AND Applied=0
                  AND CutoffUtc=DATEADD(day,-400,@cut) AND RowsEligible=2 AND RowsDeleted=0
                  AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.gridiron_policy_id')=@pol
                  AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.MeasureReceipt')='1')
    THROW 59981, 'TEST FAILED: preview or failed apply changed evidence or receipt', 1;
EXECUTE AS USER='t_gr_retention';
EXEC gridiron.usp_PurgePlayerEvidence 'ret-players',@planning,400,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
IF @n<>2 THROW 59982, 'TEST FAILED: wrong player purge count', 1;
EXEC gridiron.usp_PurgePlayerEvidence 'ret-players',@planning,400,1,N'test','2031-01-01',@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
IF @n<>2 THROW 59983, 'TEST FAILED: player purge retry did not replay original receipt', 1;
EXEC gridiron.usp_PurgeGameReplays 'ret-open',@planning,800,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
IF @n<>0 THROW 59947, 'TEST FAILED: replays of an open season were purged', 1;
REVERT;
IF EXISTS (SELECT 1 FROM gridiron.PlayerRating WHERE PlayerId=@pp)
   OR EXISTS (SELECT 1 FROM gridiron.MeasureReceipt WHERE SubjectKind='PLAYER' AND SubjectId=@pp)
   OR NOT EXISTS (SELECT 1 FROM focus.RetentionRun WHERE RetentionRunId='ret-players' AND Applied=1
                  AND RowsDeleted=2 AND RowsEligible=2 AND CutoffUtc=DATEADD(day,-400,@cut))
   OR (SELECT COUNT(*) FROM gridiron.Audit WHERE RequestId='ret-players' AND ScopeKey=@scope AND EventKind='EVIDENCE_PURGED')<>1
    THROW 59943, 'TEST FAILED: purge left player evidence or violated replay safety', 1;
IF NOT EXISTS (SELECT 1 FROM gridiron.MeasureReceipt WHERE SubjectKind='FRANCHISE' AND SubjectId=@fa)
   OR NOT EXISTS (SELECT 1 FROM focus.RetentionRun WHERE RetentionRunId='ret-open' AND Applied=1 AND RowsEligible=0)
    THROW 59944, 'TEST FAILED: purge removed franchise receipts or counted open-season replays', 1;
PRINT 'PASS player retention: scope, age, preview, rollback, request conflicts and replay preserve franchise receipts and open-season plays';

UPDATE gridiron.Season SET ClosedAtUtc='2027-02-10' WHERE SeasonId=@sn;
EXECUTE AS USER='t_gr_retention';
EXEC gridiron.usp_PurgeGameReplays 'ret-other-plays',@planning,800,1,N'test',@cut,@actor,@n OUTPUT,@otherScope,'FIXTURE',@pol;
IF @n<>0 THROW 59984, 'TEST FAILED: replay purge crossed scope boundary', 1;
EXEC gridiron.usp_PurgeGameReplays 'ret-preview-plays',@planning,800,0,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
IF @n<>0 THROW 59985, 'TEST FAILED: preview deleted plays', 1;
REVERT;
IF (SELECT COUNT(*) FROM gridiron.Play WHERE GameResultId IN (@g1,@g2))<>6
   OR NOT EXISTS (SELECT 1 FROM focus.RetentionRun WHERE RetentionRunId='ret-preview-plays'
                  AND Kind='GRIDIRON_REPLAY' AND Applied=0 AND RowsEligible=6 AND RowsDeleted=0
                  AND JSON_VALUE(CONVERT(varchar(max),ReceiptPayload),'$.Play')='6')
    THROW 59986, 'TEST FAILED: replay preview count or receipt', 1;
EXECUTE AS USER='t_gr_retention';
EXEC gridiron.usp_PurgeGameReplays 'ret-plays',@planning,800,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
IF @n<>6 THROW 59987, 'TEST FAILED: incorrect deleted play count', 1;
EXEC gridiron.usp_PurgeGameReplays 'ret-plays',@planning,800,1,N'test',@cut,@actor,@n OUTPUT,@scope,'FIXTURE',@pol;
IF @n<>6 THROW 59988, 'TEST FAILED: replay of play purge changed count', 1;
REVERT;
IF EXISTS (SELECT 1 FROM gridiron.Play WHERE GameResultId IN (@g1,@g2))
   OR (SELECT COUNT(*) FROM gridiron.GameResult WHERE GameResultId IN (@g1,@g2))<>2
   OR (SELECT COUNT(*) FROM gridiron.LineupSlot WHERE GameResultId IN (@g1,@g2))<>96
   OR (SELECT COUNT(*) FROM gridiron.BoxStat WHERE GameResultId IN (@g1,@g2))<>10
   OR NOT EXISTS (SELECT 1 FROM focus.RetentionRun WHERE RetentionRunId='ret-plays'
                  AND Kind='GRIDIRON_REPLAY' AND Applied=1 AND RowsEligible=6 AND RowsDeleted=6)
   OR (SELECT COUNT(*) FROM gridiron.Audit WHERE RequestId='ret-plays' AND ScopeKey=@scope AND EventKind='REPLAYS_PURGED')<>1
   OR SESSION_CONTEXT(N'focus_retention') IS NOT NULL
    THROW 59989, 'TEST FAILED: purge changed retained game evidence or replay receipt', 1;
PRINT 'PASS replay retention: only eligible closed-season plays expire, preserving results, lineups and box scores';

-- 7. Erasure: one person-player's evidence goes at once, whatever its age; avatars refuse ------------------------------
INSERT gridiron.PlayerRating (RatingRunId, PlayerId, FranchiseId, Status, OverallRating, EligibleShifts, SampleMinutesDisplay, ReasonCode, EvidenceSha)
VALUES (@run2, @pp, @fa, 'READY', 71.5, 4, 960, NULL, REPLICATE('7', 64));
INSERT gridiron.PlayerAttribute (RatingRunId, PlayerId, AttributeCode, Status, RawValueDisplay, SampleDisplay, Rating, ReasonCode)
VALUES (@run2, @pp, 'PLAYBOOK', 'READY', 0.9, 960, 71.5, NULL);
INSERT gridiron.MeasureReceipt (RatingRunId, SubjectKind, SubjectId, MeasureCode, AttributeCode, Status, NumeratorDisplay, DenominatorDisplay, NumeratorLabel, DenominatorLabel, Unit, SourceObject, SourceRows, SourceDigestSha, ExactPayload)
VALUES (@run2, 'PLAYER', @pp, 'PLAN_ADHERENCE', 'PLAYBOOK', 'READY', 864, 960, N'Planned minutes done', N'Expected minutes', 'minutes', 'focus.JobOutcome', 4, REPLICATE('8', 64), 0x7B7D);
EXEC gridiron.usp_ErasePlayerEvidence @pp, '2026-11-15T00:00:00', @actor, 'REQ-ERASE-1', @n OUTPUT;
IF @n <> 3 OR EXISTS (SELECT 1 FROM gridiron.PlayerRating WHERE PlayerId = @pp) OR EXISTS (SELECT 1 FROM gridiron.PlayerAttribute WHERE PlayerId = @pp)
   OR EXISTS (SELECT 1 FROM gridiron.MeasureReceipt WHERE SubjectKind = 'PLAYER' AND SubjectId = @pp)
    THROW 59948, 'TEST FAILED: erasure left player evidence', 1;
IF NOT EXISTS (SELECT 1 FROM gridiron.Player WHERE PlayerId = @pp) OR NOT EXISTS (SELECT 1 FROM gridiron.Audit WHERE EventKind = 'EVIDENCE_ERASED' AND EntityId = @pp)
    THROW 59949, 'TEST FAILED: erasure removed the pseudonymous player or was not audited', 1;
BEGIN TRY
    EXEC gridiron.usp_ErasePlayerEvidence @qbA, '2026-11-15T00:00:00', @actor, 'REQ-ERASE-2', @n OUTPUT;
    THROW 59950, 'TEST FAILED: erasure accepted an avatar', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 52045 BEGIN SET @msg = CONCAT('TEST FAILED: expected 52045, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59951, @msg, 1; END;
END CATCH;
PRINT 'PASS erasure removes one person-player''s evidence at once, keeps the pseudonymous player, refuses avatars';
