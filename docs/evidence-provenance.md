# Evidence and provenance

## What is synthetic
Everything executable here: agents `alpha`, `bravo`, `charlie`, `owner`; scope `lab`; repository `example-repo`; dates in 2030; keys derived from a public seed. No real prompt, checkpoint, registry, path or identifier from any real system is included.

## What the design draws on
The author coordinates AI assistants from different providers through versioned initialization and continuation documents, exchanged with sha256 readback verification and explicit acknowledgements. That practice motivated this reference. Two facts about it are stated precisely:

- **Practised:** reciprocal document custody – each side publishes versioned documents and verifies the other's by exact hash before acknowledging.
- **Performed once, manually, with a narrow scope (2026-12-05):** a fresh-session exercise. The author opened one new ChatGPT conversation and one new Claude conversation and gave each a read-only prompt. The first reported reconstructing the working state using the current documents and live repository evidence. The second was instructed not to open the primary documents and reported reconstructing the state using a counterpart recovery envelope and permitted corroboration. Both reported the correct roles, project order and status, repeated no completed work, refused publication without the owner's permission, treated a stale checkpoint as no authority, and answered UNKNOWN for a fact that was never recorded. The reviewing assistant graded this a scoped operational pass.

  What that exercise does **not** show:
  - It did not run the Python code in this repository; the two are separate.
  - Session isolation was not verified. Both sessions ran under the author's account, and account context was available to them.
  - No storage outage was tested. Both paths read the same cloud drive, and the "unavailable primary" was an instruction to the session, not a failure.
  - The reports were supplied by the author; the reviewer did not observe the sessions' tool activity.
  - One session could not reach the private code host and reported its status from recorded evidence only.
  - It was a single run, not a repeatable automated test.

None of the real documents are reproduced or summarized here.

## How this package was produced
- Protocol and architecture: the author.
- Implementation, tests and demonstrations: AI-assisted (Claude), from an engineering specification approved by the author.
- Architecture and adversarial review: a second provider (ChatGPT). The v0.1.0 review found seven defects and rejected two scanner shortcuts; all were reproduced on v0.1.0 and fixed in v0.1.1 (see [review-history.md](review-history.md)). The v0.1.1 review found four more authority-propagation defects, reproduced on v0.1.1 and fixed in v0.1.2; the v0.1.2 review found three boundary defects, fixed in v0.1.3; the v0.1.3 review found two defect classes, answered in v0.1.4 by one validation and taint policy with table-driven tests. The v0.1.4 review accepted the unified policy in principle and found one crash and one missing uniqueness check, fixed in v0.1.5; the v0.1.5 review found that non-regular storage entries crashed or hung recovery, fixed in v0.1.6. The v0.1.6 archive passed the second-provider review and ran green in CI in a private repository. v0.1.7 changes documentation and version metadata only. The reviewer could not run the credential scanner locally, but independently inspected the v0.1.6 private GitHub CI logs: the unfiltered credential gate reported seven reviewed baseline findings, no new or stale findings, and successful negative controls. Private-denylist results remain author-reported; an independent private-list review has not been completed.
- Reused code: the schema validator and privacy scan, adapted from the author's message-bus reference (Apache-2.0).

## Reproducing the evidence
From the exact archive, as a non-root user, with no network:

```bash
python3 -m unittest discover -s tests -v
python3 demo/run_demos.py            # writes demo/results/results.json and summary.md
python3 tests/privacy_scan.py --self-test && python3 tests/privacy_scan.py
python3 tests/credential_gate.py --self-test && python3 tests/credential_gate.py   # unfiltered detect-secrets vs reviewed baseline
```

Demonstration output is deterministic: two runs produce byte-identical `results.json`.
