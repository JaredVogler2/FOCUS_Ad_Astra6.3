#!/usr/bin/env bash
# Entry point for protected, isolated acceptance runners. No scheduler is installed here.
set -euo pipefail
set +x
umask 077

deny() {
    printf '%s\n' "$1" >&2
    exit 1
}

[[ ${ASTRA_NONPRODUCTION:-} == owner-enabled && ${ASTRA_ISOLATED_RUNNER:-} == nonproduction ]] ||
    deny NONPRODUCTION_AUTHORIZATION_REQUIRED
case "${GITLAB_CI:-}:${GITHUB_ACTIONS:-}" in
    true:)
        [[ ${CI_PIPELINE_SOURCE:-} == schedule && ${CI_COMMIT_REF_PROTECTED:-} == true &&
            ${CI_COMMIT_BRANCH:-} == "${CI_DEFAULT_BRANCH:?}" ]] || deny UNPROTECTED_CODE_REF
        key="gitlab-${CI_PIPELINE_ID:?}"
        revision=${CI_COMMIT_SHA:?}
        ;;
    :true)
        [[ ${GITHUB_EVENT_NAME:-} == workflow_dispatch && ${GITHUB_REF_PROTECTED:-} == true &&
            ${GITHUB_REF:-} == "refs/heads/${DEFAULT_BRANCH:?}" ]] || deny UNPROTECTED_CODE_REF
        key="github-${GITHUB_RUN_ID:?}"
        revision=${GITHUB_SHA:?}
        ;;
    *) deny PROVIDER_REQUIRED ;;
esac
[[ $key =~ ^(gitlab|github)-[0-9]+$ && $revision =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ &&
    $revision == "${ASTRA_INSTALLED_REVISION:-}" ]] || deny RUNNER_REVISION_MISMATCH
[[ ${FOCUS_MODE:-} == live && ${FOCUS_SQL_DATABASE:-} == FOCUS_VERIFY &&
    -n ${FOCUS_SCOPE_KEY:-} && ${FOCUS_AUTO_ACCEPT:-false} == false ]] || deny ISOLATED_TARGET_REQUIRED

part=${FOCUS_PIPELINE_PART:?}
step=${1:?}
if (( $# > 1 )); then
    [[ $# == 2 && $2 == --through-validation &&
        ( $step == schedule_executable || $step == schedule_forecast ) ]] || deny INVALID_ARGUMENTS
fi
case "$part:$step" in
    plan:stage_sql|evaluate:stage_sql) role=staging ;;
    plan:acquire_admit) role=source ;;
    plan:schedule_*|plan:validate_*|plan:project_*|plan:late_risk) role=app ;;
    plan:stage_readback_*) role=stager ;;
    plan:sign_accept_*) role=signer ;;
    plan:retention) role=retention ;;
    evaluate:collect_observations|evaluate:evaluate) role=evaluator ;;
    evaluate:gridiron_week) role=gridiron ;;
    *) deny STEP_PART_MISMATCH ;;
esac
[[ $role == "${ASTRA_RUNNER_ROLE:-}" ]] || deny ROLE_MISMATCH
if [[ $role != signer && ( -n ${FOCUS_SIGN_KEY_REF:-} || -n ${FOCUS_SIGN_KEY_ID:-} ) ]]; then
    deny ROLE_MISMATCH
fi

receipt="/var/opt/focus/receipts/$key-$part.json"
if [[ $step == stage_sql ]]; then
    # Owner-supplied external producer. Atomically publish the cut only after
    # the staged-schema check. 2 means optional gaps, 1/3 stop the cycle.
    loader=/opt/focus/bin/stage-nonproduction
    if [[ ! -x $loader ]]; then echo STAGE_COMMAND_MISSING >&2; exit 3; fi
    result=0
    "$loader" --check-schema --key "$key" --part "$part" --receipt "$receipt" || result=$?
    [[ $result == 0 || $result == 2 ]] || exit "$result"
    [[ -s $receipt && ! -L $receipt ]] || deny STAGE_RECEIPT_MISSING
    exit 0
fi

export FOCUS_ROLE="$role"
python -I -c 'import focus.cli, pymssql'
python -I -m focus.cli preflight --role "$role" >/dev/null
pipeline=(python -I -m focus.cli pipeline --key "$key")
if [[ $step == late_risk ]]; then
    # Independent app runner. Anchor polls to elapsed time to avoid clock drift.
    start=$SECONDS
    for ((tick=0; tick<=20; tick++)); do
        delay=$((start + 60 * tick - SECONDS))
        if (( delay > 0 )); then sleep "$delay"; fi
        "${pipeline[@]}" --late-risk-check
    done
    exit 0
fi

# GitLab schedules downstream jobs after an allowed exit 3. Resume intake
# under the original key and receipt before asking for evaluation. A completed
# collection is a replay. A still-unavailable store propagates exit 3 directly.
if [[ $step == evaluate && ${GITLAB_CI:-} == true ]]; then
    "${pipeline[@]}" --part "$part" --role "$role" --step collect_observations \
        --stage-receipt "$receipt"
fi

args=(--part "$part" --role "$role" --step "$step")
if (( $# == 2 )); then
    args+=(--through-validation)
fi
if [[ $step == acquire_admit || $step == collect_observations ]]; then
    [[ -s $receipt && ! -L $receipt ]] || deny STAGE_RECEIPT_MISSING
    args+=(--stage-receipt "$receipt")
elif [[ $role == signer ]]; then
    # This broker verifies provider approval of this exact job. The original
    # scheduler owner or automated trigger is never the human signer by default.
    approver=$(/opt/focus/bin/approved-actor --key "$key" --step "$step" --revision "$revision")
    [[ $approver =~ ^[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,95}$ ]] || deny HUMAN_APPROVAL_REQUIRED
    args+=(--accepted-by "$approver")
fi
result=0
"${pipeline[@]}" "${args[@]}" || result=$?
if [[ $result == 3 && $role == evaluator && ${GITHUB_ACTIONS:-} == true ]]; then
    echo "::warning::Observation store unavailable. Evaluation was not completed."
    echo "unavailable=true" >> "${GITHUB_OUTPUT:?}"
    exit 0
fi
exit "$result"
