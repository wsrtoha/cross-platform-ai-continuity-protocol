# Maturity matrix

| Capability | In this repository | Evidence | Real-world status |
|---|---|---|---|
| Immutable manifests, write-once stores | Implemented (synthetic) | unit tests, A-1..A-11 | – |
| Two-custodian verification and bound ACKs | Implemented (synthetic) | A-2..A-7, E-6, E-7 | Practised informally between two assistants with sha256 readback; not automated |
| Owner endorsement anchor | Implemented (synthetic, symmetric keys) | C-11..C-13, F-6, L-1..L-3 | Not used in real operation |
| Deterministic recovery and HOLD rules | Implemented (synthetic) | C-1..C-13 | – |
| Clean-process reconstruction with citations | Implemented (synthetic) | B-1..B-6 | – |
| Live-state reconciliation, no replay | Implemented (synthetic) | D-1..D-10, F-4 | – |
| Manual document-based context reconstruction (ChatGPT / Claude) | **Not implemented in this code** | – | One manual exercise on 2026-12-05 with two new sessions, graded a scoped operational pass by the reviewing assistant; strict session isolation not established and actual storage failure not tested; see evidence-provenance |
| Provider authentication, network transport | Out of scope | – | – |

Maturity words: *Implemented (synthetic)* means code plus passing tests against synthetic fixtures in this repository, nothing more.
