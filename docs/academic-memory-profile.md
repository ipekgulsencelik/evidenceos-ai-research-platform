# Synthetic academic response allocation profile

Run from apps/api with locked dependencies:

```powershell
uv run pytest -s tests/test_academic_memory_profile.py
```

The fixture exercises the real academic search route, provider adapter,
schema conversion and ASGI response guard with a populated synthetic
OpenAlex response: 25 works, 10 authors per work, five waves of four
requests. A warm-up request precedes tracing; a recovery request after
tracing confirms the provider is still available. Only MockTransport and
ASGITransport are used. No actual provider keys, sockets, databases,
Redis or user data are required.

The test starts tracemalloc with one traceback frame after warm-up.
After each drained wave it drops task references, forces garbage
collection, and samples current traced allocation relative to baseline.
The JSON record EVIDENCEOS_SYNTHETIC_MEMORY reports peak traced allocation
above baseline, final delta, five per-wave deltas, fixture bytes and
total response bytes. No raw allocation traces or payloads are printed.
It checks response shape and successful completion, not a hardware-specific
allocation limit. The timing benchmark must run separately because tracing
and forced collection alter latency.

Tracemalloc tracks Python allocator activity, not process RSS, native
allocation, container memory, or pre-tracing fixture and application
allocations. Retained deltas include instrumentation and framework
caches; five waves cannot establish a memory leak or absence of one.
The synthetic provider is immediate: overlapping ASGI requests do not
prove four simultaneous upstream calls. This scenario is not worst-case
payload, stress, soak or production acceptance. The 30-second cooperative
deadline is not a process-level kill deadline.

A separate CI step prints the profile without coverage instrumentation.
If tracing is already enabled, the test skips rather than taking ownership
of unrelated tracing state. For comparable results use fresh processes,
identical dependency versions and fixtures, and record runner resources.
Deployment-level RSS/cgroup memory, repeated workload and long-running
staging tests remain required.
