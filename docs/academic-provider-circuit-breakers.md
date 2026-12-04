# Academic provider circuit breakers

OpenAlex search and Crossref DOI lookup have independent process-local circuit
state. All normal API dependency wiring for each provider shares its app-level
breaker. Provider decorators preserve the existing academic domain ports;
the application and domain do not depend on the transport implementation.

- **Closed:** admit normal requests. Three consecutive completed
  AcademicProviderError outcomes open the circuit. Successful completion
  resets the count. A valid empty search or Crossref 404 counts as success.
- **Open:** reject new provider calls for 30 seconds using a monotonic clock.
  The API returns generic HTTP 503, Cache-Control: no-store and Retry-After
  (rounded up to seconds). The failure that trips the breaker remains 502.
- **Half-open:** after cooldown, admit just one real caller's probe. Other
  callers receive 503. Success closes the circuit; provider failure or
  abandoned probe reopens it for the full cooldown. No background probe
  or automatic retry is made.

State transitions contain no await; one instance belongs to a single event
loop. Generation checks prevent older in-flight requests from resetting or
reopening a newer generation. In-flight calls are not cancelled on a trip.
Non-provider exceptions and cancellations do not count as closed-state
provider failures. Missing configuration is not a provider failure.

The initial threshold and cooldown are code defaults (3 and 30 seconds),
not tuned from production measurements. This is not a distributed circuit,
bulkhead, rate limiter, request coalescer, retry policy, or provider SLA.
Separate workers or replicas have separate state and process restart resets
it. Request rate limits and transport deadlines still apply. A provider
failure induced by a particular malformed or oversized upstream record may
contribute to the shared failure count. No new user data is persisted.

Deterministic tests cover consecutive failures, success reset, retry hints,
single half-open probe, cancellation, failed probes, stale completions and
independent providers through the actual API composition boundary. Live
outage drills, multi-replica coordination, metrics and capacity tests remain
separate production gates.
