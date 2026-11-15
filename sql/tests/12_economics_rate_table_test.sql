-- 12_economics_rate_table_test.sql — the owner's airline rate table stored in SQL Server (D-31, A211):
--   Part A: the full repository table, loaded by sql/seed/01_airline_economic_proxy.sql, is stored byte for byte and
--           exposes the exact rate per operator airline and 787 minor model, with unpriced pairs listed (never filled).
--   Part B: usp_LoadEconomicRateTable / usp_ActivateEconomicRateTable guard hashes, rows, replays, conflicts and the head.
--   Part C: revisions are immutable; only the rate loader may load or activate; the web never reads the file bytes.
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @msg nvarchar(4000), @n int, @demo nvarchar(128) = N'SITE=DEMO;PROGRAM=787', @rtb varchar(80);

-- ---------------------------------------------------------------- Part A: the seeded repository table
SELECT @rtb = RateTableId FROM focus.EconomicRateTableHead WHERE ScopeKey = @demo AND Version = 1;
IF @rtb IS NULL THROW 59801, 'TEST FAILED: the seeded rate table is not the active revision (version 1)', 1;
IF NOT EXISTS (SELECT 1 FROM focus.EconomicRateTable
               WHERE RateTableId = @rtb AND RatesLoaded = 94 AND OperatorCount = 63 AND CustomerCodes = 12
                 AND MinDailyRateText = '39010.36' AND MaxDailyRateText = '84372.07'
                 AND RateColumn = 'daily_airline_economic_proxy_usd' AND Authority = 'ASSUMED' AND DecisionRef = 'D-31')
    THROW 59802, 'TEST FAILED: revision header does not describe the owner table (94 rates, 63 operators, 39010.36-84372.07)', 1;
IF (SELECT COUNT(*) FROM focus.EconomicRate WHERE RateTableId = @rtb) <> 94
    THROW 59803, 'TEST FAILED: not every rate row is stored', 1;
IF EXISTS (SELECT 1 FROM focus.EconomicRateTable
           WHERE RateTableId = @rtb AND (focus.ufn_Sha256Hex(DECOMPRESS(PayloadGzip)) <> FileSha
                                         OR focus.ufn_Sha256Hex(DECOMPRESS(CustomerPayloadGzip)) <> CustomerFileSha))
    THROW 59804, 'TEST FAILED: the stored file bytes do not hash to the recorded SHA-256', 1;
IF (SELECT DailyRateText FROM focus.vActiveEconomicRate WHERE ScopeKey = @demo AND OperatorName = N'British Airways' AND MinorModel = 10) <> '84372.07'
    THROW 59805, 'TEST FAILED: British Airways 787-10 must be 84372.07 per day', 1;
IF (SELECT COUNT(*) FROM focus.EconomicRate WHERE RateTableId = @rtb AND OperatorName = N'Aerom' + NCHAR(233) + N'xico') <> 2
    THROW 59806, 'TEST FAILED: Unicode operator names must survive exactly (Aeromexico with an accent, two models)', 1;
IF NOT EXISTS (SELECT 1 FROM focus.vActiveCustomerModelRate WHERE ScopeKey = @demo AND CustomerCode = 'QR' AND MinorModel = 10 AND PriceStatus = 'UNPRICED_OPERATOR_MODEL' AND DailyRate IS NULL)
   OR NOT EXISTS (SELECT 1 FROM focus.vActiveCustomerModelRate WHERE ScopeKey = @demo AND CustomerCode = 'TK' AND MinorModel = 10 AND PriceStatus = 'UNPRICED_OPERATOR_MODEL')
   OR (SELECT DailyRateText FROM focus.vActiveCustomerModelRate WHERE ScopeKey = @demo AND CustomerCode = 'QR' AND MinorModel = 9) <> '66907.91'
   OR (SELECT DailyRateText FROM focus.vActiveCustomerModelRate WHERE ScopeKey = @demo AND CustomerCode = 'SQ' AND MinorModel = 10) <> '55340.34'
    THROW 59807, 'TEST FAILED: customer x model coverage must price QR 787-9 and SQ 787-10 and list QR/TK 787-10 as unpriced', 1;
SET @n = (SELECT COUNT(*) FROM focus.vActiveCustomerModelRate WHERE ScopeKey = @demo);
IF @n <> 36 BEGIN SET @msg = CONCAT('TEST FAILED: expected 12 customers x 3 models = 36 coverage rows, got ', @n); THROW 59808, @msg, 1; END;
IF NOT EXISTS (SELECT 1 FROM focus.EconomicRateTableActivation WHERE ScopeKey = @demo AND Version = 1 AND RateTableId = @rtb AND PreviousRateTableId IS NULL AND DecisionRef = 'D-31')
    THROW 59809, 'TEST FAILED: the activation history must record version 1 under D-31', 1;
PRINT 'PASS the owner rate table is stored byte for byte: 94 rates, 63 operators, exact rates per airline and minor model, unpriced pairs listed';

-- ---------------------------------------------------------------- Part B: load and activation guards
DECLARE @test nvarchar(128) = N'SITE=TEST;PROGRAM=787', @replayed bit, @v bigint;
DECLARE @f varbinary(max) = CAST('operator,minor_model,daily_airline_economic_proxy_usd' + CHAR(10) + 'Test Air,787-9,50000.00' + CHAR(10) AS varbinary(max));
DECLARE @cf varbinary(max) = CAST('CustomerCode,RateCustomer' + CHAR(10) + 'TA,Test Air' + CHAR(10) AS varbinary(max));
DECLARE @fb64 varchar(max) = CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@f"))', 'varchar(max)');
DECLARE @cfb64 varchar(max) = CAST(N'' AS xml).value('xs:base64Binary(sql:variable("@cf"))', 'varchar(max)');
DECLARE @fsha char(64) = focus.ufn_Sha256Hex(@f), @cfsha char(64) = focus.ufn_Sha256Hex(@cf);
DECLARE @c1 char(64) = REPLICATE('1', 64), @c2 char(64) = REPLICATE('2', 64), @c3 char(64) = REPLICATE('3', 64), @c9 char(64) = REPLICATE('9', 64);
DECLARE @id1 varchar(80) = 'RTB-' + @c1, @id2 varchar(80) = 'RTB-' + @c2, @id3 varchar(80) = 'RTB-' + @c3, @id9 varchar(80) = 'RTB-' + @c9;
DECLARE @rates nvarchar(max) = N'[{"ordinal":1,"operator":"Test Air","minor_model":"787-9","daily_rate":"50000.00"}]';
DECLARE @customers nvarchar(max) = N'[{"ordinal":1,"customer_code":"TA","operator":"Test Air"}]';
DECLARE @badSha char(64) = REPLICATE('0', 64);

EXEC focus.usp_LoadEconomicRateTable @id1, @test, 'KEY-A', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-31', N'tester',
     '2026-11-11T00:00:00', @fsha, @cfsha, @c1, @fb64, @cfb64, @rates, @customers, @replayed OUTPUT;
IF @replayed <> 0 THROW 59810, 'TEST FAILED: first load must not be a replay', 1;
EXEC focus.usp_LoadEconomicRateTable @id1, @test, 'KEY-A', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-31', N'tester',
     '2026-11-11T00:00:00', @fsha, @cfsha, @c1, @fb64, @cfb64, @rates, @customers, @replayed OUTPUT;
IF @replayed <> 1 THROW 59811, 'TEST FAILED: the same revision with the same bytes must replay', 1;
BEGIN TRY
    EXEC focus.usp_LoadEconomicRateTable @id1, @test, 'KEY-B', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-31', N'tester',
         '2026-11-11T00:00:00', @fsha, @cfsha, @c1, @fb64, @cfb64, @rates, @customers, @replayed OUTPUT;
    THROW 59812, 'TEST FAILED: same revision id under another key accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51134 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51134, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59813, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC focus.usp_LoadEconomicRateTable @id9, @test, 'KEY-Z', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-31', N'tester',
         '2026-11-11T00:00:00', @badSha, @cfsha, @c9, @fb64, @cfb64, @rates, @customers, @replayed OUTPUT;
    THROW 59814, 'TEST FAILED: bytes that do not hash to FileSha accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51131 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51131, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59815, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC focus.usp_LoadEconomicRateTable @id9, @test, 'KEY-Z', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-31', N'tester',
         '2026-11-11T00:00:00', @fsha, @cfsha, @c1, @fb64, @cfb64, @rates, @customers, @replayed OUTPUT;
    THROW 59816, 'TEST FAILED: RateTableId that is not RTB-<CanonicalSha> accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51133 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51133, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59817, @msg, 1; END;
END CATCH;

-- every malformed row list is refused with its own number, and nothing is stored
DECLARE @cases TABLE (Seq int IDENTITY, RatesJson nvarchar(max), CustomersJson nvarchar(max), Expected int, Label varchar(60));
INSERT @cases (RatesJson, CustomersJson, Expected, Label) VALUES
 (N'[]', @customers, 51135, 'empty rate list'),
 (N'[{"ordinal":1,"operator":"Test Air","minor_model":"787-7","daily_rate":"50000.00"}]', @customers, 51136, 'unknown minor model'),
 (N'[{"ordinal":1,"operator":"Test Air","minor_model":"787-9","daily_rate":"0"}]', @customers, 51137, 'zero rate'),
 (N'[{"ordinal":1,"operator":"Test Air","minor_model":"787-9","daily_rate":"1.23456"}]', @customers, 51137, 'five decimals'),
 (N'[{"ordinal":1,"operator":"Test Air","minor_model":"787-9","daily_rate":"12,5"}]', @customers, 51137, 'comma decimal'),
 (N'[{"ordinal":1,"operator":" Test Air","minor_model":"787-9","daily_rate":"50000.00"}]', @customers, 51138, 'untrimmed operator'),
 (N'[{"ordinal":1,"operator":"Test Air","minor_model":"787-9","daily_rate":"50000.00"},{"ordinal":2,"operator":"Test Air","minor_model":"787-9","daily_rate":"51000.00"}]', @customers, 51139, 'conflicting duplicate'),
 (@rates, N'[{"ordinal":1,"customer_code":"ABCDEFGH","operator":"Test Air"}]', 51140, 'customer code too long'),
 (@rates, N'[{"ordinal":1,"customer_code":"TA","operator":"Test Air"},{"ordinal":2,"customer_code":"TA","operator":"Other Air"}]', 51141, 'two operators for one code');
DECLARE @seq int = 1, @max int = (SELECT MAX(Seq) FROM @cases), @rj nvarchar(max), @cj nvarchar(max), @exp int, @label varchar(60);
WHILE @seq <= @max
BEGIN
    SELECT @rj = RatesJson, @cj = CustomersJson, @exp = Expected, @label = Label FROM @cases WHERE Seq = @seq;
    BEGIN TRY
        EXEC focus.usp_LoadEconomicRateTable @id9, @test, 'KEY-Z', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-31', N'tester',
             '2026-11-11T00:00:00', @fsha, @cfsha, @c9, @fb64, @cfb64, @rj, @cj, @replayed OUTPUT;
        SET @msg = CONCAT('TEST FAILED: ', @label, ' accepted');
        THROW 59818, @msg, 1;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK;
        IF ERROR_NUMBER() <> @exp BEGIN SET @msg = CONCAT('TEST FAILED: ', @label, ': expected ', @exp, ', got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59819, @msg, 1; END;
    END CATCH;
    SET @seq += 1;
END;
IF EXISTS (SELECT 1 FROM focus.EconomicRateTable WHERE RateTableId = @id9) THROW 59820, 'TEST FAILED: a refused load left a revision behind', 1;
PRINT 'PASS loads hash the exact bytes, replay idempotently, refuse conflicts and every malformed row';

-- activation: first, replay, stale version, forward-only in effective time, scope, unknown revision
EXEC focus.usp_ActivateEconomicRateTable @test, @id1, 0, 'D-31', N'tester', @v OUTPUT;
IF @v <> 1 THROW 59821, 'TEST FAILED: first activation must give version 1', 1;
EXEC focus.usp_ActivateEconomicRateTable @test, @id1, 0, 'D-31', N'tester', @v OUTPUT;
IF @v <> 1 THROW 59822, 'TEST FAILED: re-activating the active revision is an idempotent replay', 1;
EXEC focus.usp_LoadEconomicRateTable @id2, @test, 'KEY-C', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-40', N'tester',
     '2026-12-01T00:00:00', @fsha, @cfsha, @c2, @fb64, @cfb64, @rates, @customers, @replayed OUTPUT;
EXEC focus.usp_LoadEconomicRateTable @id3, @test, 'KEY-D', N'a.csv', N'c.csv', 'daily_airline_economic_proxy_usd', 'D-41', N'tester',
     '2026-10-01T00:00:00', @fsha, @cfsha, @c3, @fb64, @cfb64, @rates, @customers, @replayed OUTPUT;
BEGIN TRY
    EXEC focus.usp_ActivateEconomicRateTable @test, @id2, 0, 'D-40', N'tester', @v OUTPUT;
    THROW 59823, 'TEST FAILED: stale expected version accepted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51146 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51146, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59824, @msg, 1; END;
END CATCH;
EXEC focus.usp_ActivateEconomicRateTable @test, @id2, 1, 'D-40', N'tester', @v OUTPUT;
IF @v <> 2 OR NOT EXISTS (SELECT 1 FROM focus.EconomicRateTableActivation WHERE ScopeKey = @test AND Version = 2 AND RateTableId = @id2 AND PreviousRateTableId = @id1)
    THROW 59825, 'TEST FAILED: second activation must give version 2 with its history row', 1;
BEGIN TRY
    EXEC focus.usp_ActivateEconomicRateTable @test, @id3, 2, 'D-41', N'tester', @v OUTPUT;
    THROW 59826, 'TEST FAILED: head moved backwards in effective time', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51147 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51147, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59827, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC focus.usp_ActivateEconomicRateTable @test, @rtb, 2, 'D-31', N'tester', @v OUTPUT;
    THROW 59828, 'TEST FAILED: a revision of another scope was activated', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51143 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51143, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59829, @msg, 1; END;
END CATCH;
BEGIN TRY
    EXEC focus.usp_ActivateEconomicRateTable @test, 'RTB-unknown', 2, 'D-31', N'tester', @v OUTPUT;
    THROW 59830, 'TEST FAILED: unknown revision activated', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() <> 51142 BEGIN SET @msg = CONCAT('TEST FAILED: expected 51142, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59831, @msg, 1; END;
END CATCH;
IF (SELECT RateTableId FROM focus.EconomicRateTableHead WHERE ScopeKey = @test) <> @id2 THROW 59832, 'TEST FAILED: head changed after refused activations', 1;
PRINT 'PASS activation: expected version, idempotent replay, history, forward-only in effective time, own scope only';

-- ---------------------------------------------------------------- Part C: immutability and grants
BEGIN TRY
    UPDATE focus.EconomicRate SET DailyRate = 1, DailyRateText = '1' WHERE RateTableId = @rtb AND OperatorName = N'British Airways' AND MinorModel = 10;
    THROW 59833, 'TEST FAILED: a stored rate was changed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() NOT BETWEEN 51150 AND 51199 BEGIN SET @msg = CONCAT('TEST FAILED: expected the immutability trigger, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59834, @msg, 1; END;
END CATCH;
BEGIN TRY
    DELETE focus.EconomicCustomerOperator WHERE RateTableId = @rtb AND CustomerCode = 'QR';
    THROW 59835, 'TEST FAILED: a stored customer mapping was deleted', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() NOT BETWEEN 51150 AND 51199 BEGIN SET @msg = CONCAT('TEST FAILED: expected the immutability trigger, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59836, @msg, 1; END;
END CATCH;
BEGIN TRY
    UPDATE focus.EconomicRateTable SET MaxDailyRateText = '99999.99' WHERE RateTableId = @rtb;
    THROW 59837, 'TEST FAILED: a stored revision header was changed', 1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;
    IF ERROR_NUMBER() NOT BETWEEN 51150 AND 51199 BEGIN SET @msg = CONCAT('TEST FAILED: expected the immutability trigger, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59838, @msg, 1; END;
END CATCH;

IF USER_ID(N't_rate_loader') IS NULL CREATE USER t_rate_loader WITHOUT LOGIN;
IF USER_ID(N't_rate_reader') IS NULL CREATE USER t_rate_reader WITHOUT LOGIN;
IF USER_ID(N't_rate_source') IS NULL CREATE USER t_rate_source WITHOUT LOGIN;
ALTER ROLE focus_rate_loader ADD MEMBER t_rate_loader;
ALTER ROLE focus_app_reader ADD MEMBER t_rate_reader;
ALTER ROLE focus_source_worker ADD MEMBER t_rate_source;
DECLARE @perm TABLE (Seq int IDENTITY, UserName sysname, ObjectName nvarchar(256), Expected bit);
INSERT @perm (UserName, ObjectName, Expected) VALUES
 (N't_rate_loader', N'focus.usp_LoadEconomicRateTable', 1), (N't_rate_loader', N'focus.usp_ActivateEconomicRateTable', 1),
 (N't_rate_loader', N'focus.usp_AcceptPlan', 0), (N't_rate_loader', N'focus.usp_BeginSourceRun', 0),
 (N't_rate_source', N'focus.usp_LoadEconomicRateTable', 0), (N't_rate_source', N'focus.usp_ActivateEconomicRateTable', 0),
 (N't_rate_reader', N'focus.usp_LoadEconomicRateTable', 0), (N't_rate_reader', N'focus.usp_ActivateEconomicRateTable', 0);
DECLARE @pseq int = 1, @pmax int = (SELECT MAX(Seq) FROM @perm), @u sysname, @o nvarchar(256), @pexp bit, @has int;
WHILE @pseq <= @pmax
BEGIN
    SELECT @u = UserName, @o = ObjectName, @pexp = Expected FROM @perm WHERE Seq = @pseq;
    EXECUTE AS USER = @u;
    SET @has = HAS_PERMS_BY_NAME(@o, 'OBJECT', 'EXECUTE');
    REVERT;
    IF ISNULL(@has, 0) <> @pexp BEGIN SET @msg = CONCAT('TEST FAILED: ', @u, ' EXECUTE ', @o, ' expected ', @pexp, ' got ', ISNULL(@has, 0)); THROW 59839, @msg, 1; END;
    SET @pseq += 1;
END;
EXECUTE AS USER = N't_rate_reader';
SET @n = (SELECT COUNT(*) FROM focus.EconomicRate WHERE RateTableId = @rtb AND DailyRate > 0);
REVERT;
IF @n <> 94 THROW 59840, 'TEST FAILED: the app reader must read the rates', 1;
BEGIN TRY
    EXECUTE AS USER = N't_rate_reader';
    SELECT @n = DATALENGTH(PayloadGzip) FROM focus.EconomicRateTable WHERE RateTableId = @rtb;
    REVERT;
    THROW 59841, 'TEST FAILED: the app reader read the stored file bytes', 1;
END TRY
BEGIN CATCH
    IF USER_NAME() <> N'dbo' REVERT;
    IF ERROR_NUMBER() <> 230 BEGIN SET @msg = CONCAT('TEST FAILED: expected 230, got ', ERROR_NUMBER(), ' ', ERROR_MESSAGE()); THROW 59842, @msg, 1; END;
END CATCH;
EXECUTE AS USER = N't_rate_source';
SET @n = (SELECT COUNT(*) FROM focus.vActiveEconomicRate WHERE ScopeKey = @demo);
REVERT;
IF @n <> 94 THROW 59843, 'TEST FAILED: the source worker must capture the active rate table through the view', 1;
PRINT 'PASS revisions are immutable; only the rate loader loads or activates; the web reads rates but never the file bytes';
