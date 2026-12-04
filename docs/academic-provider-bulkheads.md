# Academic provider bulkheads

Each API app owns independent OpenAlex and Crossref bulkheads, each allowing
four simultaneous provider operations. Admission and release are synchronous
state transitions on one event loop. A saturated bulkhead fails immediately
without a waiting queue, without creating an upstream request, and without
holding a circuit-breaker probe. Capacity is released in a finally block on
success, failure or cancellation.

The provider decorator applies the bulkhead outside the existing circuit
breaker. Local saturation is a distinct AcademicProviderBusy error, not
AcademicProviderError; it cannot contribute to provider failure thresholds.
The API returns HTTP 503 with a generic capacity message, Retry-After: 1
and Cache-Control: no-store. Retry-After is a hint, not a guarantee of free
capacity. No automatic retry is performed. OpenAlex saturation does not
consume Crossref capacity. A shared HTTP client and other process resources
remain shared.

These limits are initial policy choices, not measured provider quotas or
production capacity. They apply per process, not across replicas; they do
not bound all incoming requests, parsing, database work, Groq, or total
memory. No waiting queue, fairness, distributed admission or adaptive
capacity is implemented. Requests already in flight are not cancelled by
circuit trips. The existing request rate limiter, transport deadlines
and response guards remain in force.

Deterministic tests cover invalid capacity, rejection without invocation,
release after errors and cancellation, concurrent HTTP requests through
ASGI with mock upstreams, provider independence, retry hints, and successful
admission after saturation. Live load, deployment-level concurrency limits
and representative performance measurements remain production gates.
