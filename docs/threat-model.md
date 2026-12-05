# Threat model

## Trust boundaries

| Zone | Contents | Assumption |
|---|---|---|
| Trusted anchor | agent keys, owner endorsements | Integrity and confidentiality of this file are assumed. It is the root of trust. |
| Publisher registry | expected digests, accepted ACKs | Local to the publisher and trusted by it. |
| Custodian stores | manifests, objects | Untrusted: may be offline, unreadable, stale, corrupt, forked, rolled back or extended by an attacker. |
| Artifact content | state statements, facts, notes | Untrusted data. It is never executed or followed. |
| Live state record | post-checkpoint events | Trusted only with a valid owner MAC and the matching scope. |

## Threats and responses

| Threat | Response in this reference | Demo |
|---|---|---|
| Changed content after publication | digest mismatch → `MISMATCH`, `NOT_READY` | A-2, C-5 |
| Missing file | `NOT_FOUND`, `NOT_READY` | A-6 |
| Write collision / duplicate delivery | `COLLISION` refused, identical bytes `DUPLICATE` | A-7, A-8 |
| Torn write | `.partial` then hard link, `INCOMPLETE` marker | A-9 |
| Forged ACK (wrong key, recipient, version, hash, artifacts) | refused with a specific reason | A-3..A-5, E-6, E-7 |
| Untrusted manifest with self-consistent hashes | candidate only, never authority | C-11 |
| Fork at a version | anchor decides at or below the head; above the head → HOLD | C-8, C-9 |
| Rollback by hiding newer versions | endorsed head missing → HOLD | C-10 |
| Custodian loss or corruption | second verified copy, explicit DEGRADED | C-1..C-6 |
| Instruction injection in documents | flagged, no state change, no execution | E-1 |
| Path traversal, symlinks, oversize, cross-scope reads | refused | E-2..E-5 |
| Unauthorized or replayed actions | no executor; requests refused with reason; completed tasks never proposed | D-10, E-8 |
| Stale or revoked authorization | owner authorization required again; revocation persisted as a tombstone across checkpoints | D-6, D-7, G-1 |
| Approval used for a different action, target or ref | structured scope binding; mismatch needs owner authorization | G-2 |
| Stale, future or missing live evidence | approvals not confirmed; future/older-than-checkpoint records ignored; events after `as_of` ignored | G-2, G-5 |
| Event-id reuse with different content | all events with that id withheld; task HOLD; dependants blocked | G-4 |
| One storage location presented as two custodians | duplicate names or backing directory → HOLD | G-6 |
| Replay of an older ACK | per-slot ordering by `verified_at`; older → STALE_ACK; same-time contradiction held | G-7 |
| Authority evidence that is present but unusable (collision, after `as_of`, malformed) | affected approval uncertain → SUSPENDED in the next checkpoint; affected repository ref UNKNOWN; no silent confirmation | G-8, G-9, G-11 |
| Simultaneous contradictory repository refs | CONTRADICTORY_REF conflict; ref UNKNOWN until an explicit later HEAD_CHANGED | G-10 |
| Revocation dated at or before the checkpoint | applied anyway (revocation never stale); persisted as REVOKED | G-12 |
| Authority event with extra semantic fields | MALFORMED, affected approval or repository uncertain | G-13 |
| Simultaneous incompatible task transitions (BLOCKED vs DONE vs REOPENED) | CONTRADICTORY_STATUS; task HOLD, dependants BLOCKED, persisted as BLOCKED | G-14 |
| Unusable or checkpoint-contradicting task events | task UNCERTAIN (HOLD), dependants BLOCKED, persisted as BLOCKED; a later valid event resolves | G-15, PolicyMatrixTests |
| Owner-signed but schema-invalid record | AUTHENTICATED_INVALID: mentioned items suspended/held; never applied; an unsigned or foreign-scope copy changes nothing | G-16, PolicyMatrixTests |
| Signed record with values of the wrong JSON type (for example an array as event type) | bounded AUTHENTICATED_INVALID report, never an exception; table test over every field and JSON value type | G-17 |
| One repository listed twice in a checkpoint, so one row shadows the other | state rejected (`DUPLICATE_REPOSITORIES_NAME`); recovery HOLD | G-18 |
| Directory, FIFO or other special entry in place of a stored file, the version folder or the anchor | non-blocking open, regular-file check on the opened descriptor, OS errors turned into codes; recovery continues from the other custodian (DEGRADED) or HOLDs | H-1..H-3 |
| Hidden state assumed by a new session | recovery reads only paths given to a fresh process | B-1..B-5 |

## Out of scope / not defended

Owner-key compromise, anchor rollback, symmetric-key forgery, direct filesystem deletion of every copy and paraphrased instructions are **demonstrated as limitations** (L-1..L-5). Network attackers, multi-host consistency, confidentiality of stores and real provider authentication are out of scope. See [known-limitations.md](known-limitations.md).
