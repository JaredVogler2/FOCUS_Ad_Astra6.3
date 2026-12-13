-- Preserve the incumbent view's exact reviewed batch and limit the new reads to admission and READBACK.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- What the scheduler reads to defend commitments and the validator reads for E_COMMITMENT: the accepted incumbent with its exact signed bytes (worker roles per schema/roles.yaml; never the web reader).
CREATE OR ALTER VIEW focus.vIncumbentAtHead
AS
SELECT h.ScopeKey, h.Purpose, h.Version AS HeadVersion, p.PlanId, p.StageId, p.SnapshotId, p.SourceRunId, p.PolicyId, st.PolicySha,
       p.AcceptedAtUtc, p.ContentSha, p.KeyId, p.Signature, st.PayloadGzip
FROM focus.PlanHead AS h
JOIN focus.PublishedPlan AS p ON p.PlanId = h.PlanId
JOIN focus.PlanStage AS st ON st.StageId = p.StageId;
GO
GRANT SELECT ON [focus].[PlanHead] ([ScopeKey], [Purpose], [PlanId]) TO [focus_source_worker];
GRANT SELECT ON [focus].[vIncumbentAtHead] TO [focus_stager];
GO
EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = N'Lifecycle kinds STARTED, PROGRESS (verified segment units), COMPLETED (whole phase), REPORTED_COMPLETION (always a claim), CANCELLED, DETABBED, TERMINAL_STATUS, REOPENED, VOIDED, CORRECTION, SEQUENCE_VIOLATION, OOS_DISCRETIONARY; DISAPPEARED (derived by FOCUS only, never accepted from a feed); delivery-commitment events COMMITMENT_ESTABLISHED, COMMITMENT_CHANGED (a confirmed date change), COMMITMENT_BAD_NEWS, COMMITMENT_SAFETY_ALERT, COMMITMENT_COHORT_EXIT, COMMITMENT_COHORT_REENTRY.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'Event', @level2type = N'COLUMN', @level2name = N'EventType';
GO
