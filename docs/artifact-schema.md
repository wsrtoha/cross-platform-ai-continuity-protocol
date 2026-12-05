# Artifact schemas

All contracts are in [`contracts/`](../contracts) (JSON Schema subset, validated by `continuity/schema.py`) with examples in [`contracts/examples/`](../contracts/examples). Timestamps are strict UTC `YYYY-MM-DDTHH:MM:SSZ` and must exist on the calendar.

| Contract | Purpose | Key rules beyond the schema |
|---|---|---|
| `continuity.manifest.v1` | One immutable initialization or checkpoint version | Canonical bytes only; version 1 has no predecessor, version N names N-1 by digest; artifacts sorted and unique; max 32 KiB |
| `continuity.state.v1` | Recorded operational state (the `state.json` artifact) | Unique task and approval ids, repository names, fact ids and keys, and unknown keys (a duplicate makes the state unusable and recovery HOLDs); scope must match; approvals are structured (`action`, `target`, optional `ref`, `expires_at`, `status` ACTIVE, SUSPENDED or REVOKED) and tasks name the `action` and `target` they need; revoked approvals stay as tombstones; SUSPENDED marks an approval touched by unresolved evidence; a repository `ref` of null means UNKNOWN until an explicit HEAD_CHANGED |
| `continuity.ack.v1` | Custody acknowledgement | MAC by the recipient's key over all other fields; binds exact version, manifest digest and artifact digests, recipient and custodian |
| `continuity.anchor.v1` | Trusted anchor (keys and endorsements) | Every endorsement carries an owner MAC; bad MACs and conflicting endorsements are rejected; kept outside custodian stores |
| `continuity.live.v1` | Synthetic authoritative live state | Owner MAC; scope match; checkpoint time <= `as_of` <= now; events need their type's fields and must lie after the checkpoint and at or before `as_of`; events sharing an id must be identical; approvals are confirmed only by a record no older than the freshness window (default 60 minutes); an event about an approval or repository that cannot be applied (collision, after `as_of`, bad timestamp, malformed) makes that item uncertain, and simultaneous HEAD_CHANGED events with different refs are a conflict; each event must carry exactly its type's fields; a signed revocation at or before the checkpoint is still applied, and a pre-checkpoint HEAD_CHANGED that contradicts the checkpoint ref makes it uncertain; different task-state transitions for one task at one instant are a conflict. One policy applies to tasks, approvals and repositories: an owner-signed event that cannot be used (wrong fields, bad or late time, collision, unknown kind) or a pre-checkpoint event that contradicts the checkpoint makes the known items it mentions uncertain; an owner-signed record that fails the schema, or is dated after now, is `AUTHENTICATED_INVALID` and suspends what it mentions; a record without a valid owner MAC or for another scope has no effect |

## Storage layout (per custodian)

```
<root>/<scope>/checkpoint/v000001.json        manifest (write-once)
<root>/<scope>/checkpoint/v000002.json.partial  incomplete publication (never read as data)
<root>/<scope>/objects/<sha256>               artifact bytes (write-once, verified on read)
```

Only regular files are read: a directory, FIFO, socket or device in place of a manifest or object is refused as `NOT_REGULAR` without blocking, and is listed under `refused`. Names must match `^[a-z0-9][a-z0-9_-]{0,63}(\.[a-z0-9]{1,8})?$`; `..`, separators and symlinks are refused; reads are capped at 256 KiB.

## What a manifest must not contain

No secrets, raw chat transcripts, real identifiers, private paths or personal data. The state artifact records decisions and facts as short statements with their own keys, so that a briefing can cite them.
