-- 12_economics.sql — the owner's airline economic proxy rate table stored in SQL Server (D-31; prompts 06 and 14).
--
-- The rate file (daily late-delivery cost per operator airline and 787 minor model, fixtures/economics/
-- airline_economic_proxy.csv) and the explicit customer-code → operator list are stored as immutable revisions:
--   focus.EconomicRateTable           the exact file bytes (gzip) + SHA-256, identity and counts
--   focus.EconomicRate                one row per (operator, minor model): the rate text exactly as read
--   focus.EconomicCustomerOperator    one row per customer code
--   focus.EconomicRateTableHead       the active revision per scope (versioned head, forward-only)
--   focus.EconomicRateTableActivation append-only history of activations
-- The Python loader (focus/economics/rate_file.py; tools/economics_seed.py for the repository file) parses the CSV; this
-- file hashes the received bytes, validates every row and keeps revisions immutable. Source runs capture the active
-- revision through the views below, and admission refuses to price an aircraft whose CUSTOMER_MODEL term differs from it
-- (RATE_TABLE_MISMATCH). Nothing here computes a cost. Error numbers 51130–51149.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- The active revision's rates (captured by every source run as dataset econ_rate_table).
CREATE OR ALTER VIEW focus.vActiveEconomicRate
AS
SELECT h.ScopeKey, h.RateTableId, h.Version AS HeadVersion, t.RateTableKey, t.FileSha, t.EffectiveFromUtc,
       r.OperatorName, r.MinorModel, r.MinorModelText, r.DailyRateText, r.DailyRate, r.SourceRowOrdinal
FROM focus.EconomicRateTableHead AS h
JOIN focus.EconomicRateTable AS t ON t.RateTableId = h.RateTableId
JOIN focus.EconomicRate AS r ON r.RateTableId = h.RateTableId;
GO

-- The active revision's customer list (captured as dataset econ_customer_operator).
CREATE OR ALTER VIEW focus.vActiveCustomerOperator
AS
SELECT h.ScopeKey, h.RateTableId, c.CustomerCode, c.OperatorName, c.SourceRowOrdinal
FROM focus.EconomicRateTableHead AS h
JOIN focus.EconomicCustomerOperator AS c ON c.RateTableId = h.RateTableId;
GO

-- Coverage of the active revision: every listed customer × each 787 minor model with its rate, or UNPRICED_OPERATOR_MODEL
-- when the operator has no row for that model (today: Qatar Airways 787-10, Turkish Airlines 787-8 and 787-10). Names
-- are compared byte for byte (BIN2): case and accents are significant. An unpriced pair is listed, never filled.
CREATE OR ALTER VIEW focus.vActiveCustomerModelRate
AS
SELECT h.ScopeKey, h.RateTableId, c.CustomerCode, c.OperatorName, m.MinorModel, m.MinorModelText,
       r.DailyRateText, r.DailyRate,
       CAST(CASE WHEN r.RateTableId IS NULL THEN 'UNPRICED_OPERATOR_MODEL' ELSE 'PRICED' END AS varchar(24)) AS PriceStatus
FROM focus.EconomicRateTableHead AS h
JOIN focus.EconomicCustomerOperator AS c ON c.RateTableId = h.RateTableId
CROSS JOIN (VALUES (CAST(8 AS tinyint), CAST('787-8' AS varchar(8))),
                   (CAST(9 AS tinyint), CAST('787-9' AS varchar(8))),
                   (CAST(10 AS tinyint), CAST('787-10' AS varchar(8)))) AS m (MinorModel, MinorModelText)
LEFT JOIN focus.EconomicRate AS r
  ON r.RateTableId = h.RateTableId AND r.MinorModel = m.MinorModel
 AND r.OperatorName COLLATE Latin1_General_100_BIN2 = c.OperatorName COLLATE Latin1_General_100_BIN2;
GO

-- Store one revision. Files cross as base64 of their exact bytes (never nvarchar → varbinary, which would hash UTF-16);
-- the procedure hashes them and stores COMPRESS() of the bytes. @RatesJson: [{"ordinal":1,"operator":"…","minor_model":"787-9","daily_rate":"65247.86"}, …] — one entry per
-- distinct (operator, minor model), identical duplicates already collapsed by the loader. @CustomersJson:
-- [{"ordinal":1,"customer_code":"AA","operator":"American Airlines"}, …]. A replay with the same id and the same bytes
-- is a no-op (@Replayed = 1); the same id with different bytes or key is refused.
CREATE OR ALTER PROCEDURE focus.usp_LoadEconomicRateTable
    @RateTableId varchar(80), @ScopeKey nvarchar(128), @RateTableKey varchar(64),
    @SourceFileName nvarchar(260), @CustomerFileName nvarchar(260), @RateColumn varchar(64),
    @DecisionRef varchar(64), @OwnerSubject nvarchar(128), @EffectiveFromUtc datetime2(6),
    @FileSha char(64), @CustomerFileSha char(64), @CanonicalSha char(64),
    @FileB64 varchar(max), @CustomerFileB64 varchar(max),
    @RatesJson nvarchar(max), @CustomersJson nvarchar(max),
    @Replayed bit OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @file varbinary(max) = focus.ufn_Base64ToBinary(@FileB64),
            @cfile varbinary(max) = focus.ufn_Base64ToBinary(@CustomerFileB64);
    IF @file IS NULL OR @cfile IS NULL OR @RatesJson IS NULL OR @CustomersJson IS NULL
        THROW 51130, 'RATE_TABLE_PAYLOAD_MISSING: both files and both row lists are required', 1;
    IF focus.ufn_Sha256Hex(@file) <> @FileSha
        THROW 51131, 'RATE_TABLE_FILE_SHA_MISMATCH: the stored rate-file bytes must be exactly the hashed file', 1;
    IF focus.ufn_Sha256Hex(@cfile) <> @CustomerFileSha
        THROW 51132, 'RATE_TABLE_CUSTOMER_FILE_SHA_MISMATCH: the stored customer-list bytes must be exactly the hashed file', 1;
    IF @RateTableId IS NULL OR @RateTableId <> 'RTB-' + @CanonicalSha
        THROW 51133, 'RATE_TABLE_ID_MISMATCH: RateTableId must be RTB-<CanonicalSha>', 1;

    IF EXISTS (SELECT 1 FROM focus.EconomicRateTable WHERE RateTableId = @RateTableId)
    BEGIN
        IF EXISTS (SELECT 1 FROM focus.EconomicRateTable
                   WHERE RateTableId = @RateTableId AND ScopeKey = @ScopeKey AND RateTableKey = @RateTableKey
                     AND FileSha = @FileSha AND CustomerFileSha = @CustomerFileSha)
        BEGIN
            SET @Replayed = 1;
            RETURN;
        END;
        THROW 51134, 'RATE_TABLE_CONFLICT: this revision id is already stored with different file bytes, scope or key', 1;
    END;

    DECLARE @r TABLE (Ordinal int NOT NULL, OperatorName nvarchar(128) NOT NULL, MinorModelText varchar(8) NOT NULL,
                      MinorModel tinyint NULL, DailyRateText varchar(40) NOT NULL, DailyRate decimal(19,4) NULL);
    INSERT INTO @r (Ordinal, OperatorName, MinorModelText, DailyRateText)
    SELECT j.ordinal, j.[operator], j.minor_model, j.daily_rate
    FROM OPENJSON(@RatesJson) WITH (ordinal int, [operator] nvarchar(128), minor_model varchar(8), daily_rate varchar(40)) AS j;
    IF NOT EXISTS (SELECT 1 FROM @r)
        THROW 51135, 'RATE_TABLE_EMPTY: a rate table needs at least one row', 1;
    UPDATE @r SET MinorModel = CASE MinorModelText WHEN '787-8' THEN 8 WHEN '787-9' THEN 9 WHEN '787-10' THEN 10 END,
                  DailyRate = TRY_CONVERT(decimal(19,4), DailyRateText);
    IF EXISTS (SELECT 1 FROM @r WHERE MinorModel IS NULL)
        THROW 51136, 'RATE_MODEL_INVALID: minor_model must be exactly 787-8, 787-9 or 787-10', 1;
    IF EXISTS (SELECT 1 FROM @r WHERE DailyRate IS NULL OR DailyRate <= 0 OR DailyRateText LIKE '%[^0-9.]%'
                                   OR (CHARINDEX('.', DailyRateText) > 0 AND LEN(DailyRateText) - CHARINDEX('.', DailyRateText) > 4))
        THROW 51137, 'RATE_VALUE_INVALID: a daily rate is decimal text, greater than zero, with at most 4 decimals', 1;
    IF EXISTS (SELECT 1 FROM @r WHERE LEN(OperatorName) = 0 OR DATALENGTH(OperatorName) <> DATALENGTH(LTRIM(RTRIM(OperatorName))))
        THROW 51138, 'RATE_OPERATOR_INVALID: operator names are non-empty and already trimmed', 1;
    IF EXISTS (SELECT 1 FROM @r GROUP BY OperatorName COLLATE Latin1_General_100_BIN2, MinorModel HAVING COUNT(*) > 1)
        THROW 51139, 'RATE_CONFLICT: one row per (operator, minor model); the loader collapses identical duplicates and refuses different ones', 1;

    DECLARE @c TABLE (Ordinal int NOT NULL, CustomerCode varchar(16) NOT NULL, OperatorName nvarchar(128) NOT NULL);
    INSERT INTO @c (Ordinal, CustomerCode, OperatorName)
    SELECT j.ordinal, j.customer_code, j.[operator]
    FROM OPENJSON(@CustomersJson) WITH (ordinal int, customer_code varchar(16), [operator] nvarchar(128)) AS j;
    IF EXISTS (SELECT 1 FROM @c WHERE LEN(CustomerCode) = 0 OR LEN(CustomerCode) > 7
                                   OR DATALENGTH(CustomerCode) <> DATALENGTH(LTRIM(RTRIM(CustomerCode))))
        THROW 51140, 'CUSTOMER_CODE_INVALID: customer codes are 1 to 7 characters, already trimmed', 1;
    IF EXISTS (SELECT 1 FROM @c GROUP BY CustomerCode COLLATE Latin1_General_100_BIN2 HAVING COUNT(*) > 1)
        THROW 51141, 'CUSTOMER_MAP_CONFLICT: one operator per customer code', 1;

    DECLARE @minText varchar(40), @maxText varchar(40);
    SELECT TOP (1) @minText = DailyRateText FROM @r ORDER BY DailyRate ASC, Ordinal ASC;
    SELECT TOP (1) @maxText = DailyRateText FROM @r ORDER BY DailyRate DESC, Ordinal ASC;

    BEGIN TRANSACTION;
    INSERT INTO focus.EconomicRateTable (RateTableId, ScopeKey, RateTableKey, SourceFileName, CustomerFileName, RateColumn,
                                         Currency, Authority, DecisionRef, OwnerSubject, RatesLoaded, OperatorCount,
                                         CustomerCodes, MinDailyRateText, MaxDailyRateText, FileSha, CustomerFileSha,
                                         CanonicalSha, PayloadGzip, CustomerPayloadGzip, EffectiveFromUtc, LoadedAtUtc, LoadedBy)
    VALUES (@RateTableId, @ScopeKey, @RateTableKey, @SourceFileName, @CustomerFileName, @RateColumn, 'USD', 'ASSUMED',
            @DecisionRef, @OwnerSubject, (SELECT COUNT(*) FROM @r),
            (SELECT COUNT(DISTINCT OperatorName COLLATE Latin1_General_100_BIN2) FROM @r),
            (SELECT COUNT(*) FROM @c), @minText, @maxText, @FileSha, @CustomerFileSha, @CanonicalSha, COMPRESS(@file), COMPRESS(@cfile),
            @EffectiveFromUtc, SYSUTCDATETIME(), ORIGINAL_LOGIN());
    INSERT INTO focus.EconomicRate (RateTableId, OperatorName, MinorModel, MinorModelText, DailyRateText, DailyRate, SourceRowOrdinal)
    SELECT @RateTableId, OperatorName, MinorModel, MinorModelText, DailyRateText, DailyRate, Ordinal FROM @r;
    INSERT INTO focus.EconomicCustomerOperator (RateTableId, CustomerCode, OperatorName, SourceRowOrdinal)
    SELECT @RateTableId, CustomerCode, OperatorName, Ordinal FROM @c;
    COMMIT TRANSACTION;
    SET @Replayed = 0;
END;
GO

-- Make a stored revision the active one for its scope: expected version, forward-only in effective time, one history
-- row per move, head moved last. Re-activating the active revision is an idempotent replay.
CREATE OR ALTER PROCEDURE focus.usp_ActivateEconomicRateTable
    @ScopeKey nvarchar(128), @RateTableId varchar(80), @ExpectedVersion bigint, @DecisionRef varchar(64),
    @ActivatedBy nvarchar(128), @NewVersion bigint OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @eff datetime2(6), @tableScope nvarchar(128);
    SELECT @eff = EffectiveFromUtc, @tableScope = ScopeKey FROM focus.EconomicRateTable WHERE RateTableId = @RateTableId;
    IF @eff IS NULL THROW 51142, 'RATE_TABLE_NOT_FOUND', 1;
    IF @tableScope <> @ScopeKey THROW 51143, 'RATE_TABLE_SCOPE_MISMATCH: a revision prices only its own scope', 1;
    IF @DecisionRef IS NULL OR LEN(@DecisionRef) = 0 THROW 51144, 'RATE_TABLE_DECISION_REQUIRED: activation names the owner decision', 1;

    DECLARE @resource nvarchar(255) = CONCAT(N'focus.EconomicRateTableHead:', @ScopeKey), @lock int;
    BEGIN TRANSACTION;
    EXEC @lock = sp_getapplock @Resource = @resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock < 0 THROW 51145, 'RATE_TABLE_HEAD_LOCK_UNAVAILABLE', 1;
    DECLARE @current varchar(80), @version bigint, @currentEff datetime2(6);
    SELECT @current = RateTableId, @version = Version, @currentEff = EffectiveFromUtc
    FROM focus.EconomicRateTableHead WITH (UPDLOCK, HOLDLOCK) WHERE ScopeKey = @ScopeKey;
    IF @current = @RateTableId
    BEGIN
        SET @NewVersion = @version;
        COMMIT TRANSACTION;
        RETURN;
    END;
    IF @ExpectedVersion IS NULL OR ISNULL(@version, 0) <> @ExpectedVersion
        THROW 51146, 'RATE_TABLE_HEAD_MOVED: the expected version is stale', 1;
    IF @currentEff IS NOT NULL AND @eff < @currentEff
        THROW 51147, 'RATE_TABLE_HEAD_ONLY_MOVES_FORWARD_IN_EFFECTIVE_TIME', 1;
    SET @NewVersion = ISNULL(@version, 0) + 1;
    INSERT INTO focus.EconomicRateTableActivation (ScopeKey, Version, RateTableId, PreviousRateTableId, DecisionRef, ActivatedBy, ActivatedAtUtc)
    VALUES (@ScopeKey, @NewVersion, @RateTableId, @current, @DecisionRef, @ActivatedBy, SYSUTCDATETIME());
    IF @current IS NULL
        INSERT INTO focus.EconomicRateTableHead (ScopeKey, RateTableId, Version, EffectiveFromUtc, UpdatedAtUtc)
        VALUES (@ScopeKey, @RateTableId, @NewVersion, @eff, SYSUTCDATETIME());
    ELSE
        UPDATE focus.EconomicRateTableHead
        SET RateTableId = @RateTableId, Version = @NewVersion, EffectiveFromUtc = @eff, UpdatedAtUtc = SYSUTCDATETIME()
        WHERE ScopeKey = @ScopeKey AND Version = @ExpectedVersion;                                    -- LAST
    COMMIT TRANSACTION;
END;
GO
