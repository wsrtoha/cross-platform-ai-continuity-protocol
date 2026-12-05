# Lifecycle

```
initialization v1 ─▶ checkpoint v1 ─▶ ACKs ─▶ READY ─▶ endorse ─▶ ... ─▶ checkpoint vN
                                                                         │
            session ends ────────────────────────────────────────────────┤
                                                                         ▼
fresh process: recover ─▶ briefing ─▶ reconcile(live) ─▶ proposals ─▶ checkpoint vN+1 ─▶ ACKs ─▶ endorse
```

| Stage | Input | Output | Stops when |
|---|---|---|---|
| Publish | state, predecessor digest | manifest + objects in both stores | collision, oversize, store unavailable (per store) |
| Acknowledge | a custodian copy | signed ACK per recipient and copy | – (MISMATCH, NOT_FOUND, UNREADABLE are valid results) |
| Ready | accepted ACKs | READY / NOT_READY with missing and problem lists | any copy not VERIFIED by every recipient |
| Endorse | exact digest (owner) | anchor entry | older version (ROLLBACK), second digest (CONFLICT) |
| Recover | both stores + anchor | RECOVERED / DEGRADED / HOLD | see [recovery decision](../architecture/recovery-decision.mmd) |
| Rebuild | recovered state artifact | briefing with citations, UNKNOWN, untrusted-text flags | state artifact invalid (HOLD) |
| Reconcile | briefing + owner-signed live events | task status, repository refs, conflicts, proposals | live record unsigned or foreign (ignored, not applied) |
| Re-checkpoint | recovered head + reconciliation | vN+1 linked to vN, gaps carried | – |

## Status meanings

- **RECOVERED** – the anchor's newest endorsed digest was verified in both custodians and its chain is consistent.
- **DEGRADED** – the endorsed head is verified, with explicit reasons: `SINGLE_VERIFIED_COPY`, `NEWER_STATE_UNVERIFIED`, `HISTORY_INCOMPLETE`.
- **HOLD** – nothing is returned as current: `NO_CUSTODIAN_READABLE`, `NO_ENDORSED_STATE`, `ENDORSED_HEAD_UNAVAILABLE`, `CONFLICTING_ENDORSEMENTS`, `CHAIN_CONTRADICTS_ENDORSEMENT`, `UNRESOLVED_FORK`.
