# Extended synthetic allocation diagnostics

The 20-cycle profile in PR #109 reported 363,655 net traced bytes after
the measured region. Its checkpoints increased throughout the short run.
This observation does not identify a memory leak or its owner.

The extended diagnostics repeat the same 200-cycle workload twice in
separate pytest processes. One uses the normal pytest logging plugin and
the other disables only that plugin. Both use -s, so stdout/stderr capture
is disabled. The application completion logger and production logging
configuration are unchanged. The experiment tests whether pytest's
logging instrumentation contributes to retention; it does not assume that
it is the root cause.

Set EVIDENCEOS_PROFILE_ALLOCATIONS=1 to collect a before/after tracemalloc
snapshot, in addition to the existing aggregate metrics. Snapshot diffs
are grouped into a fixed package vocabulary by allocation filename.
The report emits signed net byte counts, not absolute paths, stack traces,
source lines, messages or payloads. The "other" bucket is unattributed.
An allocation location is not proof of an object retention chain or
ownership. Snapshot processing happens after the final current/peak
measurement; the baseline snapshot itself can affect instrumentation.

From apps/api (PowerShell, locked dependencies):

```powershell
$env:EVIDENCEOS_RUN_EXTENDED_SOAK = "1"
$env:EVIDENCEOS_PROFILE_ALLOCATIONS = "1"
try {
    uv run pytest -s 'tests/test_academic_resilience_cycles.py::test_repeated_resilience_cycles[200]'
    uv run pytest -p no:logging -s 'tests/test_academic_resilience_cycles.py::test_repeated_resilience_cycles[200]'
} finally {
    Remove-Item Env:EVIDENCEOS_RUN_EXTENDED_SOAK
    Remove-Item Env:EVIDENCEOS_PROFILE_ALLOCATIONS
}
```

CI explicitly opts into both isolated synthetic runs, with the existing
180-second cooperative deadline per run and exact workload assertions.
Compare net deltas and allocation buckets, not latency across different
instrumentation modes. No memory threshold is asserted. A reproducible
difference is evidence of instrumentation influence, not proof of leak
absence. Native memory/RSS, allocation ownership, long-duration deployed
workloads and container resource limits require separate validation.
No network or paid provider calls are made.
