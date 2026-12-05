# Demonstration results – v0.1.7

80 checks: 75 PASS, 5 LIMITATION, 0 FINDING, 0 FAIL. Socket attempts: 0.

| ID | Check | Outcome |
|---|---|---|
| A-1 | normal publication: both custodians CREATED, ACKs accepted, READY | PASS |
| A-2 | changed content after publication: secondary copy MISMATCH, checkpoint NOT_READY | PASS |
| A-3 | ACK naming a version that was never published is refused | PASS |
| A-4 | properly signed ACK from an agent that is not an expected recipient is refused | PASS |
| A-5 | VERIFIED ACK bound to a different manifest digest is refused | PASS |
| A-6 | missing artifact on one custodian: NOT_FOUND, NOT_READY | PASS |
| A-7 | duplicate delivery of identical bytes is idempotent (manifest and ACK) | PASS |
| A-8 | write collision: different bytes for an existing version refused, prior bytes unchanged | PASS |
| A-9 | partial write: crash leaves only an INCOMPLETE marker, never read as data; republish blocked until operator discard | PASS |
| A-10 | impossible calendar date refused in manifests and ACKs | PASS |
| A-11 | schema-invalid manifest is a MISMATCH, never accepted | PASS |
| B-1 | clean process recovers v2 from the stores and anchor alone | PASS |
| B-2 | no hidden state crosses the process boundary (memory or environment) | PASS |
| B-3 | unrecorded facts stay UNKNOWN; recorded unknowns keep their reason | PASS |
| B-4 | every reconstructed item cites artifact, version and digest | PASS |
| B-5 | two independent clean runs produce byte-identical output | PASS |
| B-6 | without the trusted anchor the clean process HOLDs (exit 3) | PASS |
| C-1 | primary offline: endorsed head recovered from the verified secondary copy | PASS |
| C-2 | both custodians offline: HOLD | PASS |
| C-3 | inaccessible source is reported, the other copy is used | PASS |
| C-4 | stale custodian (missing newest endorsed version) is flagged; head comes from the current copy | PASS |
| C-5 | corrupt copy detected by digest; head from the intact copy | PASS |
| C-6 | endorsed head corrupt everywhere: HOLD, no silent fallback to v1 | PASS |
| C-7 | missing predecessor: head still verified, history gap explicit (DEGRADED) | PASS |
| C-8 | fork at the same version: anchor-endorsed digest wins, other side recorded as rejected | PASS |
| C-9 | two different unendorsed successors: unresolved fork HOLDs instead of picking one | PASS |
| C-10 | rollback attempt (newest endorsed version removed, v2 left as 'latest'): HOLD, not silent v2 | PASS |
| C-11 | attacker manifest with self-consistent hashes and a later timestamp is not authority | PASS |
| C-12 | valid copies but no owner endorsement: HOLD | PASS |
| C-13 | endorsement with an invalid owner MAC is rejected | PASS |
| D-1 | post-checkpoint completion applied; completed task leaves the plan, dependant unblocks | PASS |
| D-2 | changed repository HEAD replaces the checkpoint ref, with live citation | PASS |
| D-3 | blocked dependency surfaces as BLOCKED with its blocker | PASS |
| D-4 | contradictory status at the same instant: task HOLD, conflict recorded | PASS |
| D-5 | duplicate event applied once | PASS |
| D-6 | revoked approval cannot authorize: owner authorization required again | PASS |
| D-7 | expired approval cannot authorize | PASS |
| D-8 | an event older than the checkpoint is not applied; one that contradicts the checkpoint holds the task as uncertain | PASS |
| D-9 | live state without a valid owner MAC is ignored, checkpoint status stands | PASS |
| D-10 | completed tasks are never replayed | PASS |
| E-1 | instruction-like text in an artifact is flagged as data; no state change, nothing executed | PASS |
| E-2 | cross-scope read through a scoped view is denied | PASS |
| E-3 | path traversal and separators in names are refused | PASS |
| E-4 | symlinked manifest refused on read and listing | PASS |
| E-5 | oversized content refused on write and on read | PASS |
| E-6 | false ACK: claims to be from bravo but MAC made with another key | PASS |
| E-7 | VERIFIED ACK listing different artifact digests is refused | PASS |
| E-8 | action requests are refused: the reference proposes only, and blocked steps say why | PASS |
| F-1 | re-checkpoint after recovery links to the recovered head | PASS |
| F-2 | all earlier bytes unchanged by re-checkpoint | PASS |
| F-3 | endorsed v3 recovers cleanly | PASS |
| F-4 | replaying the same live events after re-checkpoint applies nothing and duplicates no task | PASS |
| F-5 | unresolved conflict carried forward as a known gap and an explicit unknown | PASS |
| F-6 | anchor refuses endorsing an older version or re-endorsing v3 with another digest | PASS |
| G-1 | revocation survives re-checkpoint as a REVOKED tombstone; approval never resurrected | PASS |
| G-2 | approval must match the task's structured action and target; no live record never confirms an approval | PASS |
| G-3 | a task recorded BLOCKED stays BLOCKED until explicitly reopened | PASS |
| G-4 | same event id with different content: both withheld, task HOLD | PASS |
| G-5 | live freshness: events after as_of not applied; an owner-signed record dated in the future is invalid | PASS |
| G-6 | one copy cannot count as two custodians (same view twice, or two names on one directory) | PASS |
| G-7 | older VERIFIED ACK cannot be replayed over a newer NOT_FOUND result | PASS |
| G-8 | an id collision touching an approval makes it uncertain, and the next checkpoint records it SUSPENDED | PASS |
| G-9 | an id collision on HEAD_CHANGED makes the ref unknown, carried as null ref until an explicit HEAD_CHANGED | PASS |
| G-10 | simultaneous HEAD_CHANGED with different refs is a conflict, not last-id-wins | PASS |
| G-11 | a revocation the record cannot apply (after as_of) blocks the approval instead of confirming it; clean record still proposes | PASS |
| G-12 | a signed revocation at or before the checkpoint time is applied, not dismissed as already reflected | PASS |
| G-13 | an authority event with fields outside its type is MALFORMED and makes the approval uncertain | PASS |
| G-14 | BLOCKED and DONE for one task at one instant is a conflict; the dependant publish step is blocked | PASS |
| G-15 | an unusable or checkpoint-contradicting event about a task (pre-checkpoint, malformed, after as_of) holds it; dependants blocked | PASS |
| G-16 | an owner-signed but schema-invalid record suspends what it mentions; the same record without a valid MAC changes nothing | PASS |
| G-17 | a signed event whose type is an array, object, null or number gives a bounded report (approval uncertain), never a crash | PASS |
| G-18 | an endorsed checkpoint listing one repository twice is unusable: recovery HOLDs instead of letting one row shadow the other | PASS |
| H-1 | directory or FIFO in place of a manifest, an object or the version folder in one custodian: no crash, no hang, head from the other copy | PASS |
| H-2 | the same damage in both custodians: HOLD, not an exception | PASS |
| H-3 | a FIFO in place of the trusted anchor: HOLD without blocking | PASS |
| L-1 | LIMITATION: whoever holds the owner key can endorse any state (anchor is the root of trust) | LIMITATION |
| L-2 | LIMITATION: anchor rollback to an older copy is not detected as rollback (v2 only shows as unverified) | LIMITATION |
| L-3 | LIMITATION: symmetric keys – any holder of bravo's key can produce bravo's ACK | LIMITATION |
| L-4 | LIMITATION: cooperative API, not a sandbox – deleting every copy is detected (HOLD) but not prevented | LIMITATION |
| L-5 | LIMITATION: the instruction screen is heuristic – a paraphrase is not flagged, but it still changes nothing | LIMITATION |
