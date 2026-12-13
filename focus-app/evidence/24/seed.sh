#!/usr/bin/env bash
# Fresh disposable SQL Server only. Optional Python hooks consume the installed
# views before the head advances, then an optional final command runs on W12.
# bash evidence/24/seed.sh [--week-1 module] [--week-5 module] [--before-correction module] [-- command args...]
# bash evidence/24/seed.sh --empty -- python -m my_test_module
# With --empty the test module owns seeding and can pass an on_plan callback.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../.."
week1="" week5="" original="" empty=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --empty) empty=1; shift ;;
        --week-1) week1="${2:?Python module required}"; shift 2 ;;
        --week-5) week5="${2:?Python module required}"; shift 2 ;;
        --before-correction) original="${2:?Python module required}"; shift 2 ;;
        --) shift; break ;;
        *) break ;;
    esac
done
for module in "$week1" "$week5" "$original"; do
    [[ -z "$module" || "$module" =~ ^[a-zA-Z0-9_.]+$ ]] || exit 2
done
if [[ "$empty" == 1 && ( $# == 0 || -n "$week1$week5$original" ) ]]; then
    echo "--empty requires a final command and cannot use staged hooks." >&2
    exit 2
fi
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh
# Last DDL smoke test populated the database. Restore the empty schema this
# exact container just wrote. The only reference data is the installed catalog.
$SQLCMD -S localhost -U sa -P "$password" -C -b -I -d master -Q "
ALTER DATABASE [FOCUS_VERIFY] SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;
ALTER DATABASE [FOCUS_VERIFY] SET MULTI_USER;"
export FOCUS_MODE=fixture FOCUS_CONTRACT_SQL=1
if [[ "$empty" == 1 ]]; then
    FOCUS_GRIDIRON_SEED_STAGE=empty "$@"
    exit 0
fi
seed_gridiron_history() {
    python tools/build_gridiron_demo.py --seed 2601027 --emit-sql-seed "$@"
}
if [[ -n "$week1" ]]; then
    seed_gridiron_history --through-week 1
    FOCUS_GRIDIRON_SEED_STAGE=1 python -m "$week1"
fi
if [[ -n "$week5" ]]; then
    seed_gridiron_history --through-week 5
    FOCUS_GRIDIRON_SEED_STAGE=5 python -m "$week5"
fi
if [[ -n "$original" ]]; then
    seed_gridiron_history --before-correction
    FOCUS_GRIDIRON_SEED_STAGE=original python -m "$original"
fi
seed_gridiron_history
if [[ $# -gt 0 ]]; then
    FOCUS_GRIDIRON_SEED_STAGE=corrected "$@"
fi
