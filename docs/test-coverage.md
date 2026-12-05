# Test coverage against the engineering specification

Demonstration IDs refer to `demo/run_demos.py`; unit tests are in `tests/test_continuity.py`. Coverage means the behaviour is exercised against synthetic fixtures – not that real AI sessions were recovered.

| Specification item | Demonstrations | Unit tests |
|---|---|---|
| 1 Immutable artifacts, canonical manifest, bounded reads, no traversal/symlink/overwrite, atomic publication, incomplete state | A-1, A-7..A-11, E-3..E-5 | StoreTests, ManifestTests |
| 2 Custody registry, two copies, bound ACKs, no READY on mismatch, identity not from names, trusted anchor | A-2..A-6, E-6, E-7, C-13, L-3 | CustodyTests, AnchorTests |
| 3 Deterministic recovery, forks, missing predecessors, never latest-timestamp, DEGRADED vs HOLD | C-4..C-12, B-5 | RecoveryTests |
| 4 Fresh process, citations, UNKNOWN, reconciliation, no replay, revoked/expired approval, proposals only | B-1..B-6, D-1..D-10 | ReconstructTests, CliTests |
| 5 One custodian unavailable, both unavailable, untrusted instructions, cross-scope | C-1..C-3, E-1, E-2, E-8 | StoreTests.test_faults_and_scope |
| 6 CLI, README, diagrams, schema, lifecycle, playbook, maturity, threat model, limitations, license | B-1 (CLI) | CliTests |

## Acceptance scenarios

| Scenario | Checks |
|---|---|
| A normal publication/ACK; changed content, wrong version/recipient/hash, missing file, duplicate, collision, partial write, invalid calendar, schema | A-1..A-11 |
| B clean-process restart, no hidden state, unknown stays unknown | B-1..B-6 |
| C primary offline, both offline, inaccessible, stale, corrupt, missing chain, fork, rollback, untrusted self-consistent manifest | C-1..C-13 |
| D completion, changed HEAD, blocked dependency, contradiction, duplicate event, revoked/expired authorization, stale event, untrusted live record, no replay | D-1..D-10 |
| E malicious instructions, cross-scope, traversal, symlink, oversize, false ACK, artifact mismatch, unauthorized action | E-1..E-8 |
| F re-checkpoint, prior bytes unchanged, replay without duplicates, gaps carried, anchor monotonicity | F-1..F-6 |
| G regressions from the v0.1.0 review: revocation persistence, approval scope binding, recorded BLOCKED, event-id collision, live freshness, duplicate custodian identity, stale ACK replay | G-1..G-7 (and ReviewRegressionTests) |
| G regressions from the v0.1.1 review: collisions and invalid events touching approvals or repositories, simultaneous contradictory refs, persistence across re-checkpoint | G-8..G-11 (and SecondReviewRegressionTests) |
| G regressions from the v0.1.2 review: pre-checkpoint revocation and ref, exact event fields, simultaneous task-state transitions | G-12..G-14 (and ThirdReviewRegressionTests) |
| G regressions from the v0.1.3 review, plus the table-driven policy matrix (each event kind × unusable, pre-checkpoint, unknown-reference, authenticated-invalid and bad-MAC variants) | G-15..G-16 (and PolicyMatrixTests) |
| G regressions from the v0.1.4 review: non-string event type, any JSON value in any live-record field, duplicate identities in every indexed state collection | G-17..G-18 (and FifthReviewRegressionTests) |
| H special storage entries: directory or FIFO at manifest, object, version-folder and anchor paths; one custodian and both; separate process with timeout | H-1..H-3 (and SixthReviewRegressionTests) |
| L documented limitations | L-1..L-5 |

Process isolation: scenario B runs recovery with `python3 -I` in a child process with an empty environment, passing only store and anchor paths; a marker held in the parent's memory and environment must not appear in the output, and two runs must be byte-identical.
