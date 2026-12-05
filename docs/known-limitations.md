# Known limitations

Demonstrated limitations are checked by the release gate as `LIMITATION` (expected and documented), not hidden.

| # | Limitation | Shown by |
|---|---|---|
| 1 | The anchor is the root of trust: anyone holding the owner key can endorse any state. | L-1 |
| 2 | Anchor rollback (restoring an older anchor file) is not detected as rollback; newer state only appears as unverified. An external monotonic counter would be needed. | L-2 |
| 3 | HMAC keys are symmetric: a holder of an agent's key can produce that agent's ACKs. Names and hashes alone never authenticate. | L-3 |
| 4 | The store API is cooperative, not a sandbox. Direct filesystem access can delete or alter copies; this is detected (MISMATCH, HOLD), not prevented. | L-4 |
| 5 | The instruction screen is heuristic. Paraphrased instructions are not flagged, but artifact text never changes state or triggers actions either way. | L-5 |
| 6 | This code has never been run against a real AI provider. Demonstrations use synthetic agents and a fresh local Python process. The one real fresh-session exercise was manual, separate from this code and narrow in scope (no verified isolation, no storage outage, single run). | maturity matrix, evidence-provenance |
| 7 | Single host, local filesystem. No multi-host consistency, no confidentiality of stores, no network transport. | – |
| 8 | Graceful handling, not race-proof security: the regular-file check is made on the opened descriptor, but path checks for parent folders happen before open; a concurrent attacker with write access to the store directory could race them (O_NOFOLLOW still blocks a final-component symlink). | – |
| 9 | READY is a historical attestation: the latest accepted ACK per recipient and custodian, ordered by `verified_at`. It says nothing about current accessibility; recovery re-verifies the copies itself. Re-verification after repair needs a strictly newer ACK. The registry is in-memory in this reference, and `verified_at` is supplied by the signer, so a key holder can date an ACK (see 3). | G-7, unit tests |
| 10 | The network guard in demonstrations counts connections in the demo process only; the child process in scenario B runs the same offline library with an empty environment. | – |
| 11 | The demonstration keys derive from a public seed. They exercise verification paths and protect nothing. | – |
| 12 | The live-record freshness window (60 minutes by default) is a policy parameter, not a proof of currency; the clock is injected and trusted. | G-5 |
| 13 | Custodian identity is checked by name and by the backing directory's device and inode on one host. Two different hosts serving the same data are not detected. | G-6 |
| 14 | The secret-scan baseline exempts exactly seven reviewed findings by file, detector, line and hashed value, each with a fixed reason code. The baseline file is excluded from the main scan, validated structurally and scanned separately with hashes blanked. The gate covers what detect-secrets detects, not every possible secret. | credential gate self-test |
| 15 | Fail-closed reconciliation can over-block. An event that names no item of its kind, or an owner-signed record that is unreadable, makes every task, approval or repository of that kind uncertain. A SUSPENDED approval comes back only when the owner records a new approval in a later checkpoint; there is no live re-activation event. A pre-checkpoint event that contradicts the checkpoint holds the item, even when the checkpoint was in fact newer. | G-8, G-15, G-16, PolicyMatrixTests |
