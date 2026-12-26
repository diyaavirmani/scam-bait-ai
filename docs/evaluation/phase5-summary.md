# Incoming communications

The starting revision was a851deb. No separate Phase 4 release was present. The existing dashboard token, webhook verification, redaction, retention, consent and ordered investigation machinery remain the foundation. [Channel setup](../CHANNEL_SETUP.md) covers configuration and limitations.

| Surface | Implementation | Local verification |
|---|---|---|
| Voice | Signed incoming and status webhooks, bounded bridge, stable transcripts, cancellation and restart closure | Bridge, duplicate terminal events, consent and interruption tests. Simulated 1, 5, 10 and 25 sessions passed all checks. |
| SMS | Signed intake and delivery callbacks, durable inbound queue, scoped identity, opt-out, conservative retry | Ordering, duplicate and restart tests, ambiguous delivery, STOP during pending work, callback without new input |
| Telegram | Private text and commands, scoped receipt before acknowledgement, explicit webhook setup | Start, help, stop, reset, duplicate, restart, media exclusion and rate limits |
| Shared investigation | Server-managed history, source evidence, channel analytics, synthetic isolation, campaign and network refresh | Six concurrent synthetic cases across three channels with final voice transcript injection, closure, report fallback, evidence rejection and restart |
| Dashboard | Channel filters, live transcript, health, report and export status | 33 browser tests plus local application navigation, export and SQLite restart checks |

The backend run before the final fractional INR parser addition passed 2,097 tests with one optional skip. Focused money tests cover Hindi and Romanised fractional units, ambiguous magnitude exclusions and source spans. The next full run includes that addition. All external services were simulated. The checks establish application behaviour under those fixtures, without measuring actual delivery, model quality or telephone capacity.
