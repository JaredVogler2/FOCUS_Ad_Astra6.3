# Full synthetic staging read

This diagnostic exercises the typed subset of a V3 snapshot used by the independent readback checker. It uses the [47-frame source](../snapshot50/README.md), verifies both wire hashes during assembly and checks V3 again on input. It does not supply a manifest seal, simulate an accepted plan or grant access to a dashboard.

The [initial read](before.jsonl) exhausted its 4 GiB process address space in the original block verifier during qualification requirements on frame 32. It stopped at 607.993 seconds with peak RSS 4,122,220 KiB, having verified 3,120,562,176 logical bytes. The source hashes in the first record identify the implementation loaded at startup. Each diagnostic line includes wall time and cumulative process CPU. The final line preserves the failure location. No failed read is eligible for sign-off.

The revised reader converts census jobs to immutable typed rows in bounded batches. It binds aircraft and job identity after the site and program arrive, checks the census against the manifest in the sealed path and releases individual temporary rows during indexing. It shares exact strings by value and reuses only validated equal regular windows and inspection counts. Distinct individual authorization and evidence remain separate. See [batch tests](../../../tests/unit/test_stager_batches.py) and [proof comparison](../../../tests/integration/test_dense_staging.py). The [block verifier](../blocks/README.md) also reduces temporary allocations.

## Reproduce

Run in a disposable Linux environment. Use [snapshot generation](../snapshot50/README.md#reproduce) with a fresh `folder=/tmp/measure30` to generate the 47 frames. Ensure the destination `/tmp/ownerV350.wire` does not exist. The script refuses to overwrite an existing destination. Use the application directory as the working directory.

```bash
PYTHONPATH=. python -B evidence/30/staging50/ownerV350.py
(ulimit -v 4194304 && PYTHONPATH=. python -B evidence/30/staging50/typed50.py /tmp/ownerV350.wire)
```

To replay the original failure use `PYTHONPATH` set to the absolute path of the application in a worktree at commit `1968100`. Run from that worktree and invoke the script by absolute path so that the hashes recorded match the imported source.
