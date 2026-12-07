# Review history

## v0.1.0 – second-provider adversarial review – REWORK

The reviewer verified the exact archive and reran every gate as a non-root user (42/42 tests, 59/59 demonstrations, deterministic results), then found seven defects. Each was reproduced on unmodified v0.1.0 code before any change, fixed in v0.1.1, and pinned by a demonstration (G-1..G-7) and unit tests (`ReviewRegressionTests`).

| # | Defect in v0.1.0 | Fix in v0.1.1 |
|---|---|---|
| 1 | A live revocation applied once, then disappeared at the next checkpoint: the approval came back as valid. Missing or untrusted live state still reported approvals as valid. | Revoked approvals persist as `REVOKED` tombstones. An approval authorizes only when a current, owner-signed live record confirms it. |
| 2 | An approval for one action authorized a task with a different action. | Approvals and tasks carry structured `action` and `target` (plus an optional `ref`). A mismatch needs owner authorization, and a task with an action but no approval always does. |
| 3 | A task recorded `BLOCKED` was proposed once its dependencies were done. | `BLOCKED` is honoured until an explicit `TASK_REOPENED`; `DEPENDENCY_BLOCKED` is persisted across checkpoints. |
| 4 | Two signed events with the same id but different content: the first was applied and the second dropped as a duplicate. | Only byte-identical events deduplicate. Same id with different content withholds every event with that id, puts the task on HOLD and blocks its dependants. |
| 5 | Events after the record's `as_of` were applied, and records dated in the future were accepted. | Rules: checkpoint time <= `as_of` <= now, and each event at or before `as_of`. A freshness window applies to approval confirmation. |
| 6 | The same custodian passed twice counted as two verified copies. | Recovery HOLDs on duplicate custodian names, or on two names backed by the same directory (device and inode). |
| 7 | An older VERIFIED ACK could be replayed over a newer NOT_FOUND result and restore READY. | Per-slot ordering by `verified_at`. An older ACK is refused as `STALE_ACK`, and a same-time contradiction holds the slot. ACKs dated in the future are refused when the registry is given `now`. |

Scanner decisions (both v0.1.0 shortcuts rejected and replaced):

- **Privacy scan P-5.** The broad regex exemption for copyright lines and GitHub links let any identity or URL through. It is now an exact allowlist: three owner-approved lines, each pinned to one file by the sha256 of the whole line. The self-test proves that the same text in another file, an arbitrary GitHub link, and an edited line are all still detected.
- **Secret scan.** The global `--exclude-secrets '^[0-9a-f]{64}$'` would have hidden any 256-bit hex credential. detect-secrets now runs unfiltered on tracked files. Every finding must match a reviewed baseline entry (file, detector, line and hashed value), and stale entries fail. The self-test shows that a new synthetic hex credential and a changed fixture value are both caught.

A preliminary concern about conflicting anchor endorsements (A, B, A at one version) was not reproduced. The existing HOLD behaviour is kept under test.

Note: in CI the detect-secrets pin is written `pip install "detect-secrets==1.5.0"`. Unquoted, detect-secrets' own keyword detector reports the `secrets==` text as an assignment, and that would be the only finding outside the baseline.

## v0.1.1 – second-provider adversarial review – REWORK

The reviewer reran every gate on the exact archive (53/53 tests, 66 demonstration checks, deterministic results). It accepted the exact-line P-5 allowlist and the narrow detect-secrets baseline in principle, then found four defects in how authority evidence was reconciled. Each was reproduced on unmodified v0.1.1, fixed in v0.1.2 and pinned by G-8..G-11 and `SecondReviewRegressionTests`.

| # | Defect in v0.1.1 | Fix in v0.1.2 |
|---|---|---|
| 1 | Two events with the same id, one revoking approval A-001 and one completing a task. The collision withheld both, but only the task was marked; the approval stayed valid and the publish step was proposed. | Any unusable event that touches an approval makes it uncertain, and an uncertain approval authorizes nothing. The next checkpoint stores it as `SUSPENDED` with an explicit unknown. |
| 2 | Two HEAD_CHANGED events with the same id and different refs: the repository kept its old ref, and a ref-bound approval was proposed. | The repository ref becomes UNKNOWN (null) and approvals for that target are blocked. This is carried forward until a later, valid, owner-signed HEAD_CHANGED resolves it. |
| 3 | Two simultaneous HEAD_CHANGED events with distinct ids and different refs: the lexicographically last one won. | Recorded as a `CONTRADICTORY_REF` conflict and the ref is UNKNOWN. Identical refs are not a conflict, and a later valid HEAD_CHANGED resolves it. |
| 4 | A signed record holding a revocation after its own `as_of` ignored that event, yet still confirmed the approval as current. | Events about an approval or a repository that are ignored as `AFTER_AS_OF`, `BAD_TIMESTAMP`, `MALFORMED` or in an id collision make that item uncertain. A malformed event that names no item makes all items of its kind uncertain. Non-authority events, such as a late TASK_DONE, do not taint. |

Credential baseline hardening: reasons are now fixed codes, not free text. Keys, detector types, paths and line numbers are validated, and a copy of the baseline with hashes blanked is scanned separately. The self-test shows that a free-text reason carrying a secret-like assignment, and a path outside the repository, are both rejected.

## v0.1.2 – second-provider adversarial review – REWORK

The reviewer reran the gates on the exact archive: 60/60 tests, 70 demonstration checks and deterministic results. The earlier regression suites all passed. It inspected the fixed baseline reason codes and the separate scan of the baseline with hashes blanked, but could not run detect-secrets or the private denylist itself. It then found three boundary defects. Each was reproduced on unmodified v0.1.2, fixed in v0.1.3 and pinned by G-12..G-14 and `ThirdReviewRegressionTests`.

| # | Defect in v0.1.2 | Fix in v0.1.3 |
|---|---|---|
| 1 | A signed revocation dated exactly at the checkpoint time was ignored as `BEFORE_CHECKPOINT`, although the checkpoint still recorded the approval ACTIVE. | A signed `APPROVAL_REVOKED` for a known approval is applied whatever its date, because a revocation is never stale and the checkpoint carries no proof that it was consumed. A pre-checkpoint `HEAD_CHANGED` that contradicts the checkpoint ref makes the ref uncertain. Other pre-checkpoint events are still ignored. |
| 2 | A revocation that also carried `task: T-999` was ignored as `UNKNOWN_TASK`, and the approval stayed valid. | Every event must carry exactly its type's fields, otherwise it is `MALFORMED`. Any ignored event that concerns an approval or repository now taints it, whatever the reason (exact duplicates excepted). |
| 3 | `DEPENDENCY_BLOCKED` and `TASK_DONE` for the same task at the same instant: id order decided, the task became DONE and its dependant was proposed. | Any two different task-state transitions (DONE, REOPENED, BLOCKED) for one task at one instant are `CONTRADICTORY_STATUS`. The task is put on HOLD and its dependants are BLOCKED, and it is carried forward as BLOCKED with an explicit unknown. The same transition twice, or transitions at different times, are not conflicts. |

## v0.1.3 – second-provider adversarial review – REWORK

All earlier regressions passed again on the exact archive. The reviewer noted that 74 tests included inherited duplicates, and found two defect classes. Both were reproduced on unmodified v0.1.3. The reviewer asked for one common policy rather than more point fixes, so v0.1.4 replaces the event handling with a single validation and taint policy, covered by a table-driven matrix.

| Class | Defect in v0.1.3 | v0.1.4 |
|---|---|---|
| A | Task events were not treated as authority-relevant. `DEPENDENCY_BLOCKED` for a task recorded DONE was dropped when it came before the checkpoint, had an extra field, or came after `as_of`. The dependant publish step was still proposed. | Tasks, approvals and repositories follow one rule. An owner-signed event that cannot be used, or a pre-checkpoint event that contradicts the checkpoint, makes the known items it mentions uncertain: the task is held and its dependants are blocked, and it is carried forward as BLOCKED. A later valid event for the same task or repository resolves it. Consistent historical events and unrelated tasks have no effect. |
| B | An owner-signed record that failed the schema was treated like an unsigned one. The revocation it carried was discarded, the approval stayed ACTIVE in the next checkpoint, and an empty record later re-confirmed it. | Authentication is checked first. A signed record that fails the schema, or is dated after now, is `AUTHENTICATED_INVALID`: nothing in it is applied, but every known item it mentions becomes uncertain and persists (approval SUSPENDED, task BLOCKED). A record without a valid MAC, or for another scope, changes nothing (negative control). An unreadable signed record taints every item, which is bounded to that scope. |

Test structure: the shared setup moved into `AuthorityFixture`, so no test class re-runs another's tests. There are now 73 distinct tests. `PolicyMatrixTests` cover every event kind against these variants: malformed, after `as_of`, impossible date, id collision, pre-checkpoint consistent or contradicting, unknown reference, authenticated-invalid and bad MAC. Policy changes in expectations: D-8 (a contradicting pre-checkpoint event now holds the task), G-5 and the freshness test (a signed record dated in the future is `AUTHENTICATED_INVALID`), and `OLDER_THAN_CHECKPOINT`, whose events now go through the pre-checkpoint rules.

## v0.1.4 – second-provider adversarial review – REWORK

The reviewer reran the gates on the exact archive (73 distinct tests, 75 demonstration checks) and accepted the unified validation policy in principle. It found two defects, both reproduced on unmodified v0.1.4 and fixed in v0.1.5 with G-17, G-18 and `FifthReviewRegressionTests`.

| # | Defect in v0.1.4 | Fix in v0.1.5 |
|---|---|---|
| 1 | A signed record whose event `type` was an array or an object raised `TypeError` inside the taint step instead of producing a report. | The type is checked to be a string before it is looked up, and event ids in the report are bounded. A table test puts every JSON value type into every field of the record and of an event, signed and unsigned: the result is always a serializable report, and a record without a valid MAC never changes anything. |
| 2 | A checkpoint that listed the same repository name twice was accepted. The later row silently replaced the earlier one, so a ref-bound approval could be proposed against the wrong row. | Repository names must be unique, like task and approval ids. A state with a duplicate (identical or conflicting, either order) is rejected, and recovery reports HOLD with `STATE_UNUSABLE`. All identity-indexed state collections were reviewed and are covered by one test. |

The same value-type table was also run by the author against ACK acceptance, state parsing, manifest parsing and the anchor: no exception in any of them (not part of the shipped suite beyond the live-record table).

## v0.1.5 – second-provider adversarial review – REWORK

All earlier regressions passed on the exact archive (79 tests, 77 demonstration checks). The reviewer found one storage-availability class, reproduced on unmodified v0.1.5 as a non-root user: a directory in place of a manifest or object raised `IsADirectoryError`; a FIFO with no writer hung the reader until killed; a file or FIFO in place of the version folder raised `NotADirectoryError`. In every case the second custodian was intact, so recovery should have continued.

Fix in v0.1.6: one helper, `continuity/safeio.py`, now does every file read for the stores, the trusted anchor and the CLI's live-record file. It opens without following a final symlink and without blocking, requires the opened descriptor to be a regular file, caps the size, and reports every OS error as a short code. Listings report version-shaped entries that are not regular files as `NOT_REGULAR`, and a version folder that is not a directory makes that custodian unavailable. Recovery then returns the endorsed head from the other custodian as DEGRADED, or HOLD when both are damaged.

Pinned by H-1..H-3 (run through the CLI in a separate process with a timeout, so a hang fails the gate) and `SixthReviewRegressionTests`, with regular-file positive controls. This is graceful handling of damaged storage. It is not a sandbox and does not claim to be race-proof (limitations 4 and 8).

## v0.1.6 – second-provider adversarial review – PASS (scoped)

The reviewer verified the exact archive and reran the unit tests, demonstrations and public privacy scan (84 tests, 80 demonstration checks). It added its own matrix on unmodified code: 24 storage cases (socket, oversize, invalid bytes, symlink, FIFO and directory at manifest and object paths, one custodian and both) and 6 anchor cases. All behaved as specified, and no new blocking defect was reproduced. The scope was frozen, and the archive ran green in CI in a private repository. The reviewer subsequently inspected the private GitHub CI logs and verified the credential gate: seven reviewed baseline findings, zero new and zero stale. The private-denylist scan remains author-reported.

## v0.1.7 – documentation only

No code, test, contract or demonstration logic changed. README, evidence-provenance, the maturity matrix and limitation 6 now record the manual fresh-session exercise of 2026-12-05 with its limits, in place of "not yet performed". The version string changed, so the committed demonstration results were regenerated; they differ from v0.1.6 only in that string.

## Test hygiene after v0.1.7 – tests only

Found by the author while preparing a README-only change: the two `test_w1_special_entry_*` tests call `setUp()` once per case inside a loop, so each new case replaced the previous temporary directory without cleaning it up. Python then removed the directories implicitly at exit and printed 32 `ResourceWarning` lines (16 warnings) on CPython 3.11, 3.12 and 3.13. Results were not affected. Each loop now calls `tearDown()` before `setUp()`. No code, contract, demonstration or version string changed; the test count is unchanged.
