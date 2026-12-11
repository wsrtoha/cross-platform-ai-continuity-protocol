# Cross-Platform AI Continuity Protocol

[![ci](https://github.com/wsrtoha/cross-platform-ai-continuity-protocol/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wsrtoha/cross-platform-ai-continuity-protocol/actions/workflows/ci.yml?query=branch%3Amain)

A small, offline reference implementation of one problem: **an AI assistant session ends, and a new session, possibly with a different provider, has to pick up the work without access to the old conversation.** The new session cannot rely on hidden chat memory. It has to rebuild its context from documents: what it is responsible for, which tasks are open, what has been decided, and what is still unknown. Those documents have to be the right ones, unchanged and current.

This repository models that recovery with immutable checkpoints, two custodians, digest-bound acknowledgments and a separate trusted anchor. It runs on the Python 3.11+ standard library only, with local files, no network and no real AI providers.

> **Scope and maturity.** This is a synthetic reference (v0.1.7). It is not a product and not a deployment, and the Python code here has never been run against a real AI provider. The protocol it models is used informally by the author between assistants, with document exchange and sha256 readback. Separately from this code, the author ran one manual exercise: a new ChatGPT session and a new Claude session, each limited to read-only input, reported that they had rebuilt the working state from the retrieved recovery documents. The reports supported a scoped operational pass; complete session isolation was not established, and no actual storage outage was tested. What that exercise does and does not show is in [docs/evidence-provenance.md](docs/evidence-provenance.md).

## Example in action

The demonstrations publish synthetic checkpoints to two local custodians and then try to break the recovery. They run offline:

```
python3 demo/run_demos.py
```

Excerpt (rows A-1, A-2, A-4, L-2) from the committed [`demo/results/summary.md`](demo/results/summary.md):

| ID | Check | Outcome |
|---|---|---|
| A-1 | normal publication: both custodians CREATED, ACKs accepted, READY | PASS |
| A-2 | changed content after publication: secondary copy MISMATCH, checkpoint NOT_READY | PASS |
| A-4 | properly signed ACK from an agent that is not an expected recipient is refused | PASS |
| L-2 | LIMITATION: anchor rollback to an older copy is not detected as rollback (v2 only shows as unverified) | LIMITATION |

Full run: 80 checks, 75 PASS, 5 documented LIMITATION, 0 FINDING, 0 FAIL.

## Architecture

```mermaid
flowchart LR
  P[Publisher session] -->|publish manifest + objects| S1[(Primary custodian)]
  P -->|publish manifest + objects| S2[(Secondary custodian)]
  R[Recipient] -->|verify copy| S1
  R -->|verify copy| S2
  R -->|signed ACK| G[Publisher registry]
  O[Owner] -->|endorse exact digest| A[[Trusted anchor]]
  F[Fresh process] -->|read| S1
  F -->|read| S2
  F -->|keys and endorsements| A
  F --> B[Briefing with citations]
  L[Owner-signed live record] --> C[Reconcile]
  B --> C --> N[Proposed next steps - never executed]
  C --> K[Checkpoint v+1]
```

Source: [`architecture/components.mmd`](architecture/components.mmd).

## What it does

| Step | Module | Guarantee in this reference |
|---|---|---|
| Publish | `continuity/manifest.py`, `store.py` | Write-once manifest plus content-addressed artifacts in each custodian. A crash leaves only an `INCOMPLETE` marker. A different payload for an existing version is a `COLLISION`. Reads are bounded, non-blocking and accept regular files only. |
| Acknowledge | `continuity/custody.py` | An ACK binds scope, version, the manifest digest, every artifact digest, the recipient and the custodian copy checked, and carries the recipient's MAC. `READY` only when every expected recipient verified both copies. |
| Endorse | `continuity/anchor.py` | The owner endorses an exact manifest digest in a trusted anchor kept outside the stores. Endorsement is monotonic: no older version and no second digest for the same version. |
| Recover | `continuity/recovery.py` | Authority comes from the endorsement, never from "latest timestamp". The result is `RECOVERED`, `DEGRADED` (with reasons) or `HOLD`. |
| Rebuild | `continuity/reconstruct.py` | A fresh process rebuilds responsibilities, tasks, repositories, approvals and facts, each with a citation. Anything not recorded is `UNKNOWN`. Instruction-like text is flagged as data. |
| Reconcile | `continuity/reconstruct.py` | Owner-authenticated, fresh live events after the checkpoint update status. Completed tasks are not replayed, contradictions are put on HOLD, and an approval authorizes only when it is active, unrevoked, unexpired, matches the task's action and target, and a current owner-signed live record confirms it. One validation policy covers tasks, approvals and repositories: any owner-signed event that cannot be used, or that contradicts the checkpoint, makes what it mentions uncertain (task held, approval suspended, ref unknown), and that is carried forward until the owner resolves it. Records without a valid owner MAC change nothing. Next steps are proposals only. |
| Re-checkpoint | `continuity/lifecycle.py` | The new version links to the recovered head. Unresolved items are carried as known gaps, and earlier bytes are untouched. |

## Run it

```bash
python3 -m unittest discover -s tests -v      # unit tests
python3 demo/run_demos.py                     # demonstrations A-H and limitations L (release gate)
python3 tests/privacy_scan.py --self-test && python3 tests/privacy_scan.py
python3 tests/credential_gate.py --self-test && python3 tests/credential_gate.py   # needs detect-secrets
```

Results below are from the v0.1.7 package, run from the exact archive as a non-root user. Its code and tests are those of v0.1.6, which passed the second-provider review and CI in a private repository; v0.1.7 changes only documentation and version metadata:

| Gate | Result |
|---|---|
| Unit tests | 84/84 distinct tests, including a table-driven policy matrix run as subtests (one permission test skips when run as root) |
| Demonstrations | 80/80 expectations met: 75 PASS, 5 documented LIMITATIONs, 0 FINDING, 0 FAIL |
| Network | 0 socket attempts recorded |
| Privacy scan | 0 findings in the public scan; the implementation author also reports 0 findings with a private denylist. Independent verification of that private list is outstanding. |
| `detect-secrets scan` (unfiltered) | 7 findings, all matching the reviewed baseline in `tests/credential_baseline.json` (digests and synthetic MACs, with fixed reason codes); 0 new. This covers what detect-secrets detects; it is not a claim of a comprehensive secret scan. |

The demonstrations cover:
- **A** – publication and custody ACKs;
- **B** – a clean-process restart with no hidden state;
- **C** – custodian loss, corruption, forks, rollback and untrusted manifests;
- **D** – reconciliation with live state;
- **E** – adversarial input;
- **F** – re-checkpointing after recovery;
- **G** – regressions for the defects found in the second-provider reviews of v0.1.0 to v0.1.4;
- **H** – directories and FIFOs in place of stored files (review of v0.1.5);
- **L** – the known limitations, shown rather than hidden.

The checklist is in [demo/results/summary.md](demo/results/summary.md). How each part of the specification is covered is in [docs/test-coverage.md](docs/test-coverage.md).

## Trust model in one paragraph

Custodian stores are untrusted storage: they can lose, corrupt, roll back or add files. The trusted anchor is the root of trust. It is a small local file holding per-agent HMAC keys and the owner's endorsements of exact manifest digests. A manifest that is present and self-consistent is only a candidate until the owner endorses its digest. Sender names and hashes alone authenticate nothing. The API is cooperative and not a sandbox, so tampering is detected afterwards rather than prevented. The keys are symmetric, and nothing here detects a rollback of the anchor file itself. The details are in [docs/threat-model.md](docs/threat-model.md) and [docs/known-limitations.md](docs/known-limitations.md).

## Documentation

- [Architecture](docs/architecture.md) and the [diagrams](architecture/)
- [Artifact schemas](docs/artifact-schema.md) and the [contracts](contracts/)
- [Lifecycle](docs/lifecycle.md)
- [Operational playbook](docs/operational-playbook.md)
- [Threat model](docs/threat-model.md)
- [Maturity matrix](docs/maturity-matrix.md)
- [Known limitations](docs/known-limitations.md)
- [Evidence and provenance](docs/evidence-provenance.md)
- [Review history](docs/review-history.md)

## How it was built

The protocol and architecture are the author's. The implementation is AI-assisted (Claude). The architecture review and adversarial QA come from a second provider (ChatGPT). The validator and privacy scan are adapted from the author's message-bus reference (Apache-2.0). That project covers the message transport, and this one covers continuity:

https://github.com/wsrtoha/cross-platform-ai-message-bus

## License

Copyright 2026 Anton Bortnyk

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE). This license applies to this repository only. Private systems and materials not included here are not licensed by this notice. No legal or patent clearance is claimed.
