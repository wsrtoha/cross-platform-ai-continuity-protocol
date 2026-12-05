# Architecture

## Components

| Component | File | Role | Trusted? |
|---|---|---|---|
| Bounded file read | `continuity/safeio.py` | One helper for stores, anchor and CLI: no symlink follow, non-blocking open, regular files only, size cap, OS errors as codes | Logic |
| Custodian store (x2) | `continuity/store.py` | Write-once manifests and content-addressed artifacts per scope; bounded, link-refusing reads; scoped views | No – untrusted storage |
| Manifest | `continuity/manifest.py` | Canonical description of one initialization or checkpoint version: predecessor digest, artifact digests, watermark, tasks, provenance, known gaps | Only after endorsement |
| Trusted anchor | `continuity/anchor.py` | Per-agent HMAC keys; owner endorsements of exact manifest digests; monotonic | Yes – root of trust |
| Publisher registry | `continuity/custody.py` | What the publisher published and which ACKs it accepted; decides READY | Yes – publisher-local |
| Recovery | `continuity/recovery.py` | Scan both custodians, verify every copy, pick the endorsed head, check the chain, classify | Logic |
| Reconstruction | `continuity/reconstruct.py` | Briefing with citations, UNKNOWN for unrecorded facts, untrusted-text flags, reconciliation, proposals | Logic |
| Lifecycle | `continuity/lifecycle.py` | Next state and re-checkpoint linked to the recovered head | Logic |
| CLI | `continuity/cli.py` | Recovery in a fresh process from paths only | Entry point |

## Data flow

```
publisher ──publish──▶ primary store ──┐
          └─publish──▶ secondary store ─┤──verify──▶ recipient ──ACK (MAC)──▶ publisher registry ── READY?
owner ──endorse digest──▶ trusted anchor
fresh process ──read──▶ both stores + anchor ──▶ recovery report ──▶ briefing ──▶ reconcile(live, owner MAC) ──▶ proposals
                                                                                            └──▶ re-checkpoint v+1
```

## Design decisions

1. **Digest-bound everything.** Manifests are canonical JSON; their sha256 is the identity of a version. ACKs and endorsements name that digest, never just a version number.
2. **Authority is separate from storage.** Stores can be wrong in every way (missing, stale, corrupt, forked, rolled back, extended by an attacker). Only the anchor decides which digest is authoritative.
3. **Fail to HOLD, not to "something".** If the endorsed head cannot be verified anywhere, recovery holds instead of returning an older version as if it were current. Older-but-verified state is returned only when the newer state is merely unverified, and then marked DEGRADED with reasons.
4. **Determinism.** Same inputs give byte-identical outputs (demo B-5). No randomness, injected clock.
5. **Proposals, not actions.** The reference has no executor. Reconciliation produces next steps with blockers and the authority they need; action requests are refused with a reason.
6. **Reuse without coupling.** The schema validator and privacy scan are adapted from the message-bus reference; no transport code is reused.

Diagrams: [component view](../architecture/components.mmd), [recovery decision](../architecture/recovery-decision.mmd), [trust boundaries](../architecture/trust-boundaries.mmd).
