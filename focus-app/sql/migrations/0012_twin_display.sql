-- The pre-projection release did not build twins. Refuse an unexpected populated table.
IF EXISTS (SELECT 1 FROM [focus].[TwinBuild] WITH (UPDLOCK,HOLDLOCK))
    THROW 51929, 'TWIN_DISPLAY_BACKFILL_REQUIRED', 1;
ALTER TABLE [focus].[TwinBuild] ADD [DisplayPayload] varbinary(max) NOT NULL;
REVOKE INSERT ON [focus].[TwinCell] FROM [focus_signer];
GO
EXEC sys.sp_addextendedproperty @name = N'MS_Description', @value = N'Canonical display facts for GET /twin without full artifacts. Frozen recognition by team, shift and line including base, bonus and gate basis, inventory by line and layer, gate date, basis, grace days, effective date, date aging stopped and cap. Empty lists when no goal is available.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'TwinBuild', @level2type = N'COLUMN', @level2name = N'DisplayPayload';
GO
