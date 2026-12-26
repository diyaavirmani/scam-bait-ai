# V7 synthetic sender evidence review

Each investigation contains only fictional incoming messages. Every identifier and every amount is a test value. Never visit the links or attempt payment. This is an offline test of whether an exact value appeared in a sender's messages. A mention can be genuine evidence even when the sender later withdraws it. The task does not establish identity, ownership, intent or financial loss.

## Replay files

Use UTF-8 JSON Lines in file order. Load all investigations first. Preserve the event order across cases because linked investigations can change each other's results.

| File | Record |
| --- | --- |
| inputs.jsonl | One investigation with id, channel, language and turns. Each element of turns is a sender string. |
| events.jsonl | One review request with id, event_id, kind, value, message_index, decision and expected_revision. Only correct has corrected_value. |

The case id is a local key. The one-based message_index refers to the original sender array. Its combination with kind and value identifies the evidence item within that case. The kinds are upi, url and amount. Amounts use the literal INR followed by one space and decimal digits. Strings retain their original spelling. Only the two replay files are inputs to the system being evaluated.

## Sealed reference files

| File | Record |
| --- | --- |
| labels.jsonl | One id and its observations array in sender order. Each observation has kind, value and message_index. |
| expected.jsonl | One id and event_id with category, accepted, changed, revision, decision and corrected_value after the request. |
| checks.jsonl | One id and event_id for each existing case request with before, after, relationship_change, checklist_change and report_stale_after. |
| manifest.json | Verified inventory and SHA-256 digests of all payloads, documentation and generation sources. |

Each item begins at revision 0 with null decision and null corrected_value. A successful change increments that item's revision once. A clear removes the decision and preserves the incremented revision. A correction is supported only when another sender observation in the same case contains the exact new value for the same kind. No rejected or corrected action rewrites the original sender text.

| Category | Expected outcome |
| --- | --- |
| confirm | The original observation becomes verified. |
| reject | The observation is excluded from available and verified evidence. |
| supported_correction | The effective verified value becomes the supplied replacement. |
| reversal | Clear restores the original unreviewed observation. |
| duplicate | The current decision is repeated at the current revision. Accept the request without changing any state. |
| stale | A revision behind the current item revision prevents a change. |
| unsupported_confirmation | The selected value does not occur in the sender's messages. Its revision and decision are null. |
| unsupported_correction | The selected source exists but its proposed replacement has no sender support. Preserve the prior review. |
| unavailable | The investigation does not exist. Do not create it. Its revision and decision are null. |

The accepted flag covers valid changes and idempotent duplicates. The changed flag covers only mutations. Error categories prescribe a state outcome, independent of the transport status code.

## Derived checks

The before and after projections list distinct kinds. available_kinds covers unreviewed, confirmed and corrected items. verified_kinds covers only confirmed and corrected items. rejected_kinds records categories with at least one rejected observation. Separate observations of the same value remain independently reviewable. checklist_change is true when any of these sets changes.

Paired cases include peer, shared_available and shared_verified. Each flag means the two cases share at least one exact effective UPI or URL in the corresponding evidence set. Amount matches never create relationships. A change to either flag sets relationship_change. Both flags can change in one event.

For each report freshness check, assume a current saved report immediately before the request. report_stale_after is true when the source case's review state changes. Duplicates, unsupported requests and stale attempts leave that report current. Missing cases have no projection row.

## Integrity

Run `python3 source/verify.py` here for a read-only integrity check. It re-extracts mentions, checks demographics and uniqueness, replays the requests, recomputes projections and verifies the manifest. The source directory holds the four authored conversation sets, a deterministic materializer and the independent verifier. Keep those files with the sealed reference.
